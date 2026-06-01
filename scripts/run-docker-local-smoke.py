#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
"""Run the local Docker/NATS/file-sink smoke test.

The script intentionally keeps orchestration in Python instead of shell glue so
inputs can be bounded, subprocesses can be called without a shell, and command
failures can be reported with clear operator-facing messages. It is a developer
smoke test, not a production deployment tool.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import nats

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_COMPOSE_FILE = REPO_ROOT / "examples" / "docker-local" / "compose.json"
DEFAULT_NATS_DOCKERFILE = REPO_ROOT / "examples" / "nats-jetstream-fips-test" / "Dockerfile"
DEFAULT_OUTPUT_DIR = REPO_ROOT / ".local" / "docker-file-sink"
DEFAULT_FIRST_PARTY_NATS_IMAGE_TAG = "nats-sinks-nats-jetstream-fips-test:local"
MIN_MESSAGE_COUNT = 1
MAX_MESSAGE_COUNT = 10_000
MIN_TIMEOUT_SECONDS = 5
MAX_TIMEOUT_SECONDS = 600
MIN_BUILD_TIMEOUT_SECONDS = 30
MAX_BUILD_TIMEOUT_SECONDS = 1800
FAILED_OUTPUT_TAIL_CHARS = 4000
IMAGE_REFERENCE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
CONNECT_HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


class SmokeTestError(RuntimeError):
    """Raised when the local Docker smoke test cannot complete safely."""


async def ignore_transient_nats_error(_exc: Exception) -> None:
    """Suppress expected retry noise while the temporary NATS container starts."""

    return None


def parse_args() -> argparse.Namespace:
    """Parse bounded command-line arguments for the smoke test."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--message-count",
        type=int,
        default=8,
        help="Number of test messages to publish before starting the sink.",
    )
    parser.add_argument(
        "--image-tag",
        default="nats-sinks:local",
        help="Local Docker image tag used by the Compose stack.",
    )
    parser.add_argument(
        "--compose-file",
        type=Path,
        default=DEFAULT_COMPOSE_FILE,
        help="Compose JSON file to use for the local stack.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Host directory where the file sink writes test output.",
    )
    parser.add_argument(
        "--project-name",
        default="nats-sinks-local-smoke",
        help="Docker Compose project name used to isolate this test run.",
    )
    parser.add_argument(
        "--nats-image",
        default=None,
        help=(
            "Optional NATS service image override. By default the Compose stack "
            "uses the public nats:2.10 image."
        ),
    )
    parser.add_argument(
        "--build-first-party-nats-image",
        action="store_true",
        help=(
            "Build and run the repository-owned Oracle Linux 9 slim FIPS NATS "
            "JetStream test-service image."
        ),
    )
    parser.add_argument(
        "--skip-project-image-build",
        action="store_true",
        help=(
            "Use an already-built nats-sinks image tag instead of rebuilding the "
            "project image before starting the Compose stack."
        ),
    )
    parser.add_argument(
        "--first-party-nats-image-tag",
        default=DEFAULT_FIRST_PARTY_NATS_IMAGE_TAG,
        help="Local image tag to use when building the first-party NATS test service.",
    )
    parser.add_argument(
        "--nats-dockerfile",
        type=Path,
        default=DEFAULT_NATS_DOCKERFILE,
        help="Dockerfile for the first-party NATS test-service image.",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=45.0,
        help="Maximum time to wait for NATS and sink output.",
    )
    parser.add_argument(
        "--build-timeout-seconds",
        type=float,
        default=600.0,
        help="Maximum time to wait for each local Docker image build.",
    )
    parser.add_argument(
        "--keep-running",
        action="store_true",
        help="Leave the Compose stack running for manual inspection.",
    )
    parser.add_argument(
        "--keep-output",
        action="store_true",
        help="Preserve generated file-sink output after a successful run.",
    )
    parser.add_argument(
        "--nats-connect-host",
        default=os.environ.get("NATS_SINKS_DOCKER_NATS_CONNECT_HOST", "127.0.0.1"),
        help=(
            "Host name or IP address used by this smoke runner to connect to the "
            "temporary NATS container. Containerized validations use "
            "host.docker.internal."
        ),
    )
    return parser.parse_args()


def validate_image_reference(value: str, *, label: str) -> None:
    """Validate bounded local Docker image references used by the smoke test."""

    if value != value.strip() or not value:
        raise SmokeTestError(f"{label} must be a non-empty Docker image reference.")
    if not IMAGE_REFERENCE_RE.fullmatch(value):
        raise SmokeTestError(
            f"{label} must contain only Docker image reference characters and be at most "
            "128 characters."
        )
    if ".." in value or "//" in value:
        raise SmokeTestError(f"{label} must not contain ambiguous path segments.")


def validate_args(args: argparse.Namespace) -> None:
    """Reject unsafe or unbounded smoke-test inputs before doing work."""

    if args.message_count < MIN_MESSAGE_COUNT or args.message_count > MAX_MESSAGE_COUNT:
        raise SmokeTestError("--message-count must be between 1 and 10000.")
    if args.timeout_seconds < MIN_TIMEOUT_SECONDS or args.timeout_seconds > MAX_TIMEOUT_SECONDS:
        raise SmokeTestError("--timeout-seconds must be between 5 and 600.")
    if (
        args.build_timeout_seconds < MIN_BUILD_TIMEOUT_SECONDS
        or args.build_timeout_seconds > MAX_BUILD_TIMEOUT_SECONDS
    ):
        raise SmokeTestError(
            "--build-timeout-seconds must be between "
            f"{MIN_BUILD_TIMEOUT_SECONDS} and {MAX_BUILD_TIMEOUT_SECONDS}."
        )

    compose_file = args.compose_file.resolve()
    if not compose_file.is_file():
        raise SmokeTestError(f"Compose file does not exist: {compose_file}")

    output_dir = args.output_dir.resolve()
    try:
        output_dir.relative_to(REPO_ROOT)
    except ValueError as exc:
        raise SmokeTestError("Output directory must stay inside the repository.") from exc

    validate_image_reference(args.image_tag, label="--image-tag")
    if args.nats_image is not None:
        validate_image_reference(args.nats_image, label="--nats-image")
    validate_image_reference(
        args.first_party_nats_image_tag,
        label="--first-party-nats-image-tag",
    )

    nats_dockerfile = args.nats_dockerfile.resolve()
    if not nats_dockerfile.is_file():
        raise SmokeTestError(f"NATS Dockerfile does not exist: {nats_dockerfile}")
    try:
        nats_dockerfile.relative_to(REPO_ROOT)
    except ValueError as exc:
        raise SmokeTestError("NATS Dockerfile must stay inside the repository.") from exc
    if args.build_first_party_nats_image and args.nats_image is not None:
        raise SmokeTestError("Use either --build-first-party-nats-image or --nats-image, not both.")
    if not CONNECT_HOST_RE.fullmatch(args.nats_connect_host):
        raise SmokeTestError("--nats-connect-host contains unsupported characters.")


def run_command(
    args: list[str],
    *,
    env: dict[str, str] | None = None,
    timeout: float = 120.0,
) -> subprocess.CompletedProcess[str]:
    """Run a subprocess with shell disabled and bounded output capture."""

    try:
        completed = subprocess.run(  # noqa: S603 - fixed Docker argv lists are assembled by this script.
            args,
            check=False,
            cwd=REPO_ROOT,
            env=env,
            text=True,
            capture_output=True,
            timeout=timeout,
            shell=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise SmokeTestError(
            f"Command timed out after {timeout:.0f} seconds: {' '.join(args)}"
        ) from exc
    if completed.returncode != 0:
        stderr = completed.stderr[-FAILED_OUTPUT_TAIL_CHARS:]
        stdout = completed.stdout[-FAILED_OUTPUT_TAIL_CHARS:]
        raise SmokeTestError(
            f"Command failed with exit code {completed.returncode}: {' '.join(args)}\n"
            f"stdout:\n{stdout}\n"
            f"stderr:\n{stderr}"
        )
    return completed


def find_free_port() -> int:
    """Ask the OS for a free localhost port to avoid developer collisions."""

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])
    except OSError as exc:
        raise SmokeTestError(
            "Unable to allocate a local loopback port for the Docker smoke test. "
            "Check local sandbox, firewall, or operating-system socket restrictions."
        ) from exc


async def wait_for_nats(url: str, timeout_seconds: float) -> None:
    """Wait until the temporary NATS server accepts client connections."""

    deadline = time.monotonic() + timeout_seconds
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            nc = await nats.connect(
                servers=[url],
                connect_timeout=1,
                error_cb=ignore_transient_nats_error,
            )
            await nc.close()
            return
        except Exception as exc:
            last_error = exc
            await asyncio.sleep(0.5)
    raise SmokeTestError(f"NATS did not become ready at {url}: {last_error}") from last_error


async def seed_stream(url: str, message_count: int) -> None:
    """Create a clean ORDERS stream and publish deterministic test messages."""

    try:
        nc = await nats.connect(
            servers=[url],
            connect_timeout=3,
            error_cb=ignore_transient_nats_error,
        )
    except Exception as exc:
        raise SmokeTestError(f"Unable to seed NATS stream at {url}: {exc}") from exc
    try:
        js = nc.jetstream()
        with contextlib.suppress(Exception):
            await js.delete_stream("ORDERS")
        await js.add_stream(name="ORDERS", subjects=["orders.*"])
        for sequence in range(1, message_count + 1):
            payload: dict[str, Any] = {
                "order_id": f"DOCKER-{sequence:05d}",
                "amount": sequence,
                "source": "docker-local-smoke",
            }
            headers = {
                "Nats-Msg-Id": f"docker-local-smoke-{sequence:05d}",
                "Nats-Sinks-Priority": "normal",
                "Nats-Sinks-Classification": "NATO UNCLASSIFIED",
                "Nats-Sinks-Labels": "docker-local;smoke-test",
            }
            await js.publish(
                "orders.created",
                json.dumps(payload).encode("utf-8"),
                headers=headers,
            )
    except Exception as exc:
        raise SmokeTestError(f"Unable to seed NATS stream at {url}: {exc}") from exc
    finally:
        await nc.drain()


def count_output_files(output_dir: Path) -> int:
    """Count JSON files emitted by the file sink in the mounted output tree."""

    if not output_dir.exists():
        return 0
    return sum(1 for path in output_dir.rglob("*.json") if path.is_file())


def wait_for_output(output_dir: Path, expected_count: int, timeout_seconds: float) -> None:
    """Wait until the file sink has persisted the expected number of files."""

    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if count_output_files(output_dir) >= expected_count:
            return
        time.sleep(0.5)
    raise SmokeTestError(
        f"Timed out waiting for {expected_count} file-sink output file(s); "
        f"found {count_output_files(output_dir)}."
    )


def compose_env(
    args: argparse.Namespace,
    nats_port: int,
    monitor_port: int,
    *,
    nats_image: str | None,
) -> dict[str, str]:
    """Build the sanitized environment passed to Docker Compose."""

    env = os.environ.copy()
    env["NATS_SINKS_IMAGE"] = args.image_tag
    if nats_image is not None:
        env["NATS_SINKS_NATS_IMAGE"] = nats_image
    env["NATS_SINKS_NATS_PORT"] = str(nats_port)
    env["NATS_SINKS_NATS_MONITOR_PORT"] = str(monitor_port)
    env["NATS_SINKS_DOCKER_OUTPUT_DIR"] = str(args.output_dir.resolve())
    return env


def main() -> int:
    """Execute the local Docker smoke test and print a concise result."""

    args = parse_args()
    try:
        validate_args(args)
        output_dir = args.output_dir.resolve()
        if output_dir.exists() and not args.keep_output:
            shutil.rmtree(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        nats_port = find_free_port()
        monitor_port = find_free_port()
        nats_url = f"nats://{args.nats_connect_host}:{nats_port}"
        nats_image = args.nats_image
        if args.build_first_party_nats_image:
            nats_image = args.first_party_nats_image_tag
        env = compose_env(args, nats_port, monitor_port, nats_image=nats_image)
        compose = [
            "docker",
            "compose",
            "-f",
            str(args.compose_file.resolve()),
            "-p",
            args.project_name,
        ]

        run_command(["docker", "version"], timeout=30)
        if not args.skip_project_image_build:
            run_command(
                ["docker", "build", "-t", args.image_tag, "."],
                timeout=args.build_timeout_seconds,
            )
        if args.build_first_party_nats_image:
            run_command(
                [
                    "docker",
                    "build",
                    "--pull",
                    "-f",
                    str(args.nats_dockerfile.resolve()),
                    "-t",
                    args.first_party_nats_image_tag,
                    str(args.nats_dockerfile.resolve().parent),
                ],
                timeout=args.build_timeout_seconds,
            )
        try:
            run_command([*compose, "up", "-d", "nats"], env=env, timeout=120)
            asyncio.run(wait_for_nats(nats_url, args.timeout_seconds))
            asyncio.run(seed_stream(nats_url, args.message_count))
            run_command([*compose, "up", "-d", "nats-sink"], env=env, timeout=120)
            wait_for_output(output_dir, args.message_count, args.timeout_seconds)
        finally:
            if not args.keep_running:
                with contextlib.suppress(SmokeTestError):
                    run_command([*compose, "down", "--volumes"], env=env, timeout=120)

        sys.stdout.write(
            f"Local Docker smoke test passed: persisted {args.message_count} "
            f"message(s) under {output_dir}.\n"
        )
        if output_dir.exists() and not args.keep_output:
            shutil.rmtree(output_dir)
        return 0
    except SmokeTestError as exc:
        sys.stderr.write(f"Local Docker smoke test failed: {exc}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
