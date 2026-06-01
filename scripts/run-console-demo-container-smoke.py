#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
"""Run the local Local Admin Console demo container smoke test.

The helper is intentionally local-only. It builds the optional frontend assets,
builds a disposable Oracle Linux 9 slim FIPS based demo image, publishes the
container only on the host loopback interface, verifies the local API and static
SPA entry point, and removes the container by default.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
DEMO_DIR = REPO_ROOT / "examples" / "local-admin-console-demo"
DEMO_DOCKERFILE = DEMO_DIR / "Dockerfile"
FRONTEND_DIR = REPO_ROOT / "web" / "console"
FRONTEND_DIST = FRONTEND_DIR / "dist"
DEFAULT_IMAGE_TAG = "nats-sinks-console-demo:local"
DEFAULT_PASSWORD = "nats-sinks-local-demo-only"  # noqa: S105 - disposable local demo only.
MIN_TIMEOUT_SECONDS = 5.0
MAX_TIMEOUT_SECONDS = 600.0
MIN_BUILD_TIMEOUT_SECONDS = 30.0
MAX_BUILD_TIMEOUT_SECONDS = 1800.0
OUTPUT_TAIL_CHARS = 4000
MAX_HTTP_RESPONSE_BYTES = 1_048_576
MAX_TCP_PORT = 65535
HTTP_OK = 200
MIN_DYNAMIC_INTERVAL_SECONDS = 0.5
MAX_DYNAMIC_INTERVAL_SECONDS = 30.0
IMAGE_REFERENCE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
SENTINELS = (
    "SECRET_SENTINEL_PASSWORD",
    "SECRET_SENTINEL_TOKEN",
    "SECRET_SENTINEL_PRIVATE_KEY",
    "SECRET_SENTINEL_PAYLOAD",
    "SECRET_SENTINEL_DSN",
)


class ConsoleDemoSmokeError(RuntimeError):
    """Raised when the local console demo smoke test cannot complete safely."""


@dataclass(frozen=True)
class HttpResponse:
    """Small bounded HTTP response wrapper for local demo checks."""

    status: int
    headers: dict[str, str]
    body: bytes

    def json(self) -> dict[str, Any]:
        parsed = json.loads(self.body.decode("utf-8"))
        if not isinstance(parsed, dict):
            raise ConsoleDemoSmokeError("Local console API returned a non-object JSON payload.")
        return parsed


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse bounded local demo smoke-test arguments."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image-tag", default=DEFAULT_IMAGE_TAG)
    parser.add_argument(
        "--container-name",
        default=f"nats-sinks-console-demo-{uuid.uuid4().hex[:12]}",
    )
    parser.add_argument("--host-port", type=int, default=0)
    parser.add_argument("--timeout-seconds", type=float, default=60.0)
    parser.add_argument("--build-timeout-seconds", type=float, default=900.0)
    parser.add_argument(
        "--skip-frontend-build",
        action="store_true",
        help="Use the existing web/console/dist assets instead of rebuilding them first.",
    )
    parser.add_argument(
        "--skip-image-build",
        action="store_true",
        help="Use an existing demo image tag instead of rebuilding it.",
    )
    parser.add_argument(
        "--keep-running",
        action="store_true",
        help="Leave the container running for manual browser inspection.",
    )
    parser.add_argument(
        "--preserve-image",
        action="store_true",
        help="Keep the local demo image after the smoke test completes.",
    )
    parser.add_argument(
        "--preserve-artifacts",
        action="store_true",
        help="Compatibility alias for the full container e2e suite; keeps the container and image.",
    )
    return parser.parse_args(argv)


def validate_args(args: argparse.Namespace) -> None:
    """Reject unsafe or unbounded demo parameters."""

    validate_image_reference(str(args.image_tag), label="--image-tag")
    validate_name(str(args.container_name), label="--container-name")
    if args.host_port < 0 or args.host_port > MAX_TCP_PORT:
        raise ConsoleDemoSmokeError("--host-port must be between 0 and 65535.")
    if args.timeout_seconds < MIN_TIMEOUT_SECONDS or args.timeout_seconds > MAX_TIMEOUT_SECONDS:
        raise ConsoleDemoSmokeError("--timeout-seconds must be between 5 and 600.")
    if (
        args.build_timeout_seconds < MIN_BUILD_TIMEOUT_SECONDS
        or args.build_timeout_seconds > MAX_BUILD_TIMEOUT_SECONDS
    ):
        raise ConsoleDemoSmokeError("--build-timeout-seconds must be between 30 and 1800.")


def validate_image_reference(value: str, *, label: str) -> None:
    """Validate bounded local Docker image references."""

    if value != value.strip() or not value:
        raise ConsoleDemoSmokeError(f"{label} must be a non-empty image reference.")
    if not IMAGE_REFERENCE_RE.fullmatch(value) or ".." in value or "//" in value:
        raise ConsoleDemoSmokeError(f"{label} contains unsupported Docker image characters.")


def validate_name(value: str, *, label: str) -> None:
    """Validate bounded Docker object names used by the smoke test."""

    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", value):
        raise ConsoleDemoSmokeError(f"{label} contains unsupported Docker name characters.")


def frontend_build_command() -> list[str]:
    """Return the fixed frontend build command."""

    return ["npm", "run", "build"]


def docker_build_command(image_tag: str) -> list[str]:
    """Return the fixed demo image build command."""

    return [
        "docker",
        "build",
        "-f",
        str(DEMO_DOCKERFILE),
        "-t",
        image_tag,
        ".",
    ]


def docker_run_command(
    *,
    image_tag: str,
    container_name: str,
    host_port: int,
    password: str,
    dynamic_enabled: str = "true",
    dynamic_interval_seconds: str = "1",
) -> list[str]:
    """Return the fixed Docker run command with host-loopback publishing."""

    return [
        "docker",
        "run",
        "-d",
        "--name",
        container_name,
        "-p",
        f"127.0.0.1:{host_port}:8765",
        "-e",
        f"NATS_SINKS_CONSOLE_DEMO_PASSWORD={password}",
        "-e",
        f"NATS_SINKS_CONSOLE_DEMO_DYNAMIC={dynamic_enabled}",
        "-e",
        f"NATS_SINKS_CONSOLE_DEMO_DYNAMIC_INTERVAL_SECONDS={dynamic_interval_seconds}",
        image_tag,
    ]


def demo_dynamic_environment() -> tuple[str, str]:
    """Return validated dynamic-backend settings for the demo container."""

    enabled = os.environ.get("NATS_SINKS_CONSOLE_DEMO_DYNAMIC", "true").strip().lower()
    if enabled not in {"true", "false"}:
        raise ConsoleDemoSmokeError("NATS_SINKS_CONSOLE_DEMO_DYNAMIC must be true or false.")
    interval = os.environ.get("NATS_SINKS_CONSOLE_DEMO_DYNAMIC_INTERVAL_SECONDS", "1").strip()
    try:
        parsed_interval = float(interval)
    except ValueError as exc:
        raise ConsoleDemoSmokeError(
            "NATS_SINKS_CONSOLE_DEMO_DYNAMIC_INTERVAL_SECONDS must be numeric."
        ) from exc
    if (
        parsed_interval < MIN_DYNAMIC_INTERVAL_SECONDS
        or parsed_interval > MAX_DYNAMIC_INTERVAL_SECONDS
    ):
        raise ConsoleDemoSmokeError(
            "NATS_SINKS_CONSOLE_DEMO_DYNAMIC_INTERVAL_SECONDS must be between 0.5 and 30."
        )
    return enabled, interval


def run_command(
    command: list[str],
    *,
    cwd: Path = REPO_ROOT,
    timeout: float = 120.0,
) -> subprocess.CompletedProcess[str]:
    """Run a subprocess with shell disabled and bounded captured output."""

    completed = subprocess.run(  # noqa: S603 - fixed argv lists are assembled by this script.
        command,
        check=False,
        cwd=cwd,
        shell=False,
        text=True,
        capture_output=True,
        timeout=timeout,
    )
    if completed.returncode != 0:
        raise ConsoleDemoSmokeError(
            f"Command failed with exit code {completed.returncode}: {command[0]} "
            f"{_tail(completed.stdout)} {_tail(completed.stderr)}"
        )
    return completed


def _tail(value: str) -> str:
    return value[-OUTPUT_TAIL_CHARS:]


def available_local_port() -> int:
    """Return an available host loopback port for the disposable demo."""

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def http_request(
    *,
    port: int,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> HttpResponse:
    """Perform one bounded local HTTP request against the demo container."""

    encoded = b"" if body is None else json.dumps(body).encode("utf-8")
    request_headers = dict(headers or {})
    if body is not None:
        request_headers["Content-Type"] = "application/json"
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request(method, path, body=encoded, headers=request_headers)
        response = connection.getresponse()
        payload = response.read(MAX_HTTP_RESPONSE_BYTES + 1)
    finally:
        connection.close()
    if len(payload) > MAX_HTTP_RESPONSE_BYTES:
        raise ConsoleDemoSmokeError("Local console API response exceeded the smoke-test limit.")
    return HttpResponse(
        status=response.status,
        headers={key.lower(): value for key, value in response.getheaders()},
        body=payload,
    )


def wait_for_health(port: int, *, timeout_seconds: float) -> None:
    """Wait until the disposable console API reports healthy."""

    deadline = time.monotonic() + timeout_seconds
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            response = http_request(port=port, method="GET", path="/api/v1/healthz")
            if response.status == HTTP_OK and response.json().get("status") == "ok":
                return
        except (ConsoleDemoSmokeError, OSError, http.client.HTTPException) as exc:
            last_error = exc
        time.sleep(1)
    raise ConsoleDemoSmokeError(f"Local console demo did not become healthy: {last_error}")


def assert_json_ok(response: HttpResponse, *, path: str) -> dict[str, Any]:
    """Return a JSON object after asserting a successful local API response."""

    if response.status != HTTP_OK:
        raise ConsoleDemoSmokeError(f"{path} returned HTTP {response.status}.")
    return response.json()


def assert_no_sentinels(payloads: list[Any]) -> None:
    """Fail if any secret sentinel leaks into API or report payloads."""

    rendered = json.dumps(payloads, sort_keys=True, default=str)
    for sentinel in SENTINELS:
        if sentinel in rendered:
            raise ConsoleDemoSmokeError(
                f"Sentinel leaked into local console demo output: {sentinel}"
            )


def verify_demo(port: int, *, password: str, expect_dynamic: bool = True) -> None:
    """Exercise the local demo API and static frontend entry point."""

    static_index = http_request(port=port, method="GET", path="/")
    if static_index.status != HTTP_OK or b'id="root"' not in static_index.body:
        raise ConsoleDemoSmokeError("Static console frontend entry point was not served.")

    bootstrap = assert_json_ok(
        http_request(port=port, method="GET", path="/api/v1/bootstrap"),
        path="/api/v1/bootstrap",
    )
    login_response = http_request(
        port=port,
        method="POST",
        path="/api/v1/auth/login",
        body={"username": "admin", "password": password},
    )
    login = assert_json_ok(login_response, path="/api/v1/auth/login")
    cookie = http_request_cookie(login_response)
    csrf_token = str(login.get("csrf_token", ""))
    auth_headers = {"Cookie": cookie, "x-csrf-token": csrf_token}

    payloads: list[Any] = [bootstrap, login]
    for path in (
        "/api/v1/status",
        "/api/v1/config/active",
        "/api/v1/metrics/current",
        "/api/v1/metrics/history",
        "/api/v1/flows/graph",
        "/api/v1/sinks",
        "/api/v1/alerts",
        "/api/v1/dlq/summary",
        "/api/v1/observability/policy",
        "/api/v1/reports/operational-snapshot",
        "/api/v1/reports/config",
        "/api/v1/reports/metrics",
    ):
        payloads.append(
            assert_json_ok(
                http_request(port=port, method="GET", path=path, headers=auth_headers),
                path=path,
            )
        )
    if expect_dynamic:
        payloads.extend(assert_dynamic_metrics(port, headers=auth_headers))

    alerts = payloads[8]
    first_alert = next(iter(alerts.get("alerts", [])), None) if isinstance(alerts, dict) else None
    if isinstance(first_alert, dict):
        alert_id = str(first_alert.get("id", ""))
        assert_json_ok(
            http_request(
                port=port,
                method="POST",
                path=f"/api/v1/alerts/{alert_id}/ack",
                body={},
                headers=auth_headers,
            ),
            path=f"/api/v1/alerts/{alert_id}/ack",
        )

    audit = assert_json_ok(
        http_request(port=port, method="GET", path="/api/v1/audit", headers=auth_headers),
        path="/api/v1/audit",
    )
    payloads.append(audit)
    actions = {
        str(entry.get("action")) for entry in audit.get("entries", []) if isinstance(entry, dict)
    }
    if "local console login succeeded" not in actions and "login_success" not in actions:
        raise ConsoleDemoSmokeError("Audit log did not include login evidence.")
    assert_no_sentinels(payloads)


def assert_dynamic_metrics(port: int, *, headers: dict[str, str]) -> list[dict[str, Any]]:
    """Verify that the local synthetic backend is updating the metrics snapshot."""

    first = assert_json_ok(
        http_request(port=port, method="GET", path="/api/v1/metrics/current", headers=headers),
        path="/api/v1/metrics/current",
    )
    time.sleep(2.2)
    second = assert_json_ok(
        http_request(port=port, method="GET", path="/api/v1/metrics/current", headers=headers),
        path="/api/v1/metrics/current",
    )
    first_written = metric_value(first, "messages_written_total")
    second_written = metric_value(second, "messages_written_total")
    first_generated = float(first.get("generated_at_epoch_seconds", 0.0))
    second_generated = float(second.get("generated_at_epoch_seconds", 0.0))
    if second_generated <= first_generated or second_written <= first_written:
        raise ConsoleDemoSmokeError("Synthetic console backend did not produce changing metrics.")
    history = assert_json_ok(
        http_request(port=port, method="GET", path="/api/v1/metrics/history", headers=headers),
        path="/api/v1/metrics/history",
    )
    if not history.get("rows"):
        raise ConsoleDemoSmokeError("Synthetic console demo did not record metric history.")
    return [first, second, history]


def metric_value(payload: dict[str, Any], name: str) -> float:
    """Extract one metric value from a local console metrics response."""

    rows = payload.get("rows", [])
    if not isinstance(rows, list):
        return 0.0
    for row in rows:
        if isinstance(row, dict) and row.get("name") == name:
            return float(row.get("value", 0.0))
    return 0.0


def http_request_cookie(response: HttpResponse) -> str:
    """Extract the HttpOnly session cookie from a local login response."""

    cookie = response.headers.get("set-cookie")
    if not cookie:
        raise ConsoleDemoSmokeError("Login response did not include a session cookie.")
    return cookie.split(";", maxsplit=1)[0]


def docker_rm(container_name: str) -> None:
    """Remove the disposable container if it exists."""

    docker = shutil.which("docker")
    if docker is None:
        return
    subprocess.run(  # noqa: S603 - fixed Docker argv list, shell disabled.
        [docker, "rm", "-f", container_name],
        check=False,
        cwd=REPO_ROOT,
        shell=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def docker_rmi(image_tag: str) -> None:
    """Remove the disposable image if it exists."""

    docker = shutil.which("docker")
    if docker is None:
        return
    subprocess.run(  # noqa: S603 - fixed Docker argv list, shell disabled.
        [docker, "rmi", "-f", image_tag],
        check=False,
        cwd=REPO_ROOT,
        shell=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the complete local demo container smoke flow."""

    args = parse_args(argv)
    container_started = False
    host_port = int(args.host_port) or available_local_port()
    keep_running = bool(args.keep_running or args.preserve_artifacts)
    preserve_image = bool(args.preserve_image or args.preserve_artifacts)
    try:
        validate_args(args)
        if shutil.which("docker") is None:
            raise ConsoleDemoSmokeError("Docker is required to run the console demo smoke test.")
        if not args.skip_frontend_build:
            run_command(
                frontend_build_command(),
                cwd=FRONTEND_DIR,
                timeout=float(args.build_timeout_seconds),
            )
        if not FRONTEND_DIST.is_dir():
            raise ConsoleDemoSmokeError(
                "web/console/dist is missing; run the frontend build first."
            )
        if not args.skip_image_build:
            run_command(
                docker_build_command(str(args.image_tag)),
                timeout=float(args.build_timeout_seconds),
            )
        password = os.environ.get("NATS_SINKS_CONSOLE_DEMO_PASSWORD", DEFAULT_PASSWORD)
        dynamic_enabled, dynamic_interval_seconds = demo_dynamic_environment()
        docker_rm(str(args.container_name))
        run_command(
            docker_run_command(
                image_tag=str(args.image_tag),
                container_name=str(args.container_name),
                host_port=host_port,
                password=password,
                dynamic_enabled=dynamic_enabled,
                dynamic_interval_seconds=dynamic_interval_seconds,
            ),
            timeout=30.0,
        )
        container_started = True
        wait_for_health(host_port, timeout_seconds=float(args.timeout_seconds))
        verify_demo(host_port, password=password, expect_dynamic=dynamic_enabled == "true")
        sys.stdout.write(
            f"Local Admin Console demo smoke passed. URL=http://127.0.0.1:{host_port}\n"
        )
        if keep_running:
            sys.stdout.write(
                "Container kept running for manual inspection. "
                "User=admin password=demo default unless overridden by environment.\n"
            )
        return 0
    except (ConsoleDemoSmokeError, subprocess.SubprocessError, OSError) as exc:
        sys.stderr.write(f"Local Admin Console demo smoke failed: {exc}\n")
        return 1
    finally:
        if container_started and not keep_running:
            docker_rm(str(args.container_name))
        if not keep_running and not preserve_image:
            docker_rmi(str(args.image_tag))


if __name__ == "__main__":
    raise SystemExit(main())
