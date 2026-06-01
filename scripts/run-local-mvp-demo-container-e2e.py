#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
"""Run the Five-Minute Local MVP Demo inside distro containers.

The runner validates the documented one-command helper from a Debian and/or
Oracle Linux container while using the local checkout as the cloned source. It
is intentionally opt-in because it needs local Docker access and may build test
images before running the nested Docker/NATS/file-sink smoke flow.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import shutil
import socket
import subprocess
import sys
import threading
import uuid
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Self

REPO_ROOT = Path(__file__).resolve().parents[1]
ARTIFACT_ROOT = REPO_ROOT / ".local" / "local-mvp-demo-container-e2e"
CONTAINER_DOCKER_SOCKET = Path("/var/run/docker.sock")
CONTAINER_DOCKER_HOST_GATEWAY = "host.docker.internal"
MIN_TIMEOUT_SECONDS = 120.0
MAX_TIMEOUT_SECONDS = 3600.0
MIN_MESSAGE_COUNT = 1
MAX_MESSAGE_COUNT = 1000
FAILED_OUTPUT_TAIL_CHARS = 5000
DOCKER_CLI_VERSION = "28.5.1"
DOCKER_COMPOSE_VERSION = "v2.40.3"


class LocalMvpDemoContainerError(RuntimeError):
    """Raised when distro-container demo validation cannot run safely."""


@dataclass(frozen=True)
class DistroTarget:
    """One supported Linux-family demo validation target."""

    name: str
    image_tag: str
    dockerfile: str


@dataclass(frozen=True)
class ContainerDockerAccess:
    """Docker daemon access details for the distro validation container."""

    docker_host: str
    volume_args: tuple[str, ...]
    host_args: tuple[str, ...] = ()


class UnixSocketTcpProxy:
    """Short-lived local TCP bridge to a Unix Docker socket.

    Rancher Desktop and Docker Desktop sockets on macOS are usually reachable
    by host tools but not by Linux processes through a direct bind mount. The
    proxy keeps the test local while allowing the containerized Docker client
    to talk to the host daemon through ``host.docker.internal``.
    """

    def __init__(self, docker_socket: Path) -> None:
        self._docker_socket = docker_socket
        self._stop = threading.Event()
        self._server: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self.port: int | None = None

    def __enter__(self) -> Self:
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("", 0))
        server.listen()
        server.settimeout(0.2)
        self._server = server
        self.port = int(server.getsockname()[1])
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self._stop.set()
        if self._server is not None:
            with contextlib.suppress(OSError):
                self._server.close()
        if self._thread is not None:
            self._thread.join(timeout=1)

    def _accept_loop(self) -> None:
        while not self._stop.is_set():
            if self._server is None:
                return
            try:
                client, _ = self._server.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            threading.Thread(target=self._handle_client, args=(client,), daemon=True).start()

    def _handle_client(self, client: socket.socket) -> None:
        upstream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            upstream.connect(str(self._docker_socket))
        except OSError:
            client.close()
            upstream.close()
            return

        with client, upstream:
            client_to_upstream = threading.Thread(
                target=self._copy,
                args=(client, upstream),
                daemon=True,
            )
            upstream_to_client = threading.Thread(
                target=self._copy,
                args=(upstream, client),
                daemon=True,
            )
            client_to_upstream.start()
            upstream_to_client.start()
            client_to_upstream.join()
            upstream_to_client.join()

    @staticmethod
    def _copy(source: socket.socket, destination: socket.socket) -> None:
        try:
            while True:
                data = source.recv(65536)
                if not data:
                    return
                destination.sendall(data)
        except OSError:
            return
        finally:
            with contextlib.suppress(OSError):
                destination.shutdown(socket.SHUT_WR)


DOCKER_CLIENT_INSTALL_LINES: tuple[str, ...] = (
    'RUN set -eux; \\',
    '    case "${TARGETARCH:-amd64}" in \\',
    '        "amd64") docker_arch="x86_64" ;; \\',
    '        "arm64") docker_arch="aarch64" ;; \\',
    '        *) echo "Unsupported target architecture: ${TARGETARCH}" >&2; exit 1 ;; \\',
    "    esac; \\",
    '    docker_url="https://download.docker.com/linux/static/stable/"; \\',
    '    docker_url="${docker_url}${docker_arch}/docker-${DOCKER_CLI_VERSION}.tgz"; \\',
    '    curl -fsSL "${docker_url}" -o /tmp/docker.tgz; \\',
    "    tar -xzf /tmp/docker.tgz -C /tmp; \\",
    "    install -m 0755 /tmp/docker/docker /usr/local/bin/docker; \\",
    "    mkdir -p /usr/local/lib/docker/cli-plugins; \\",
    '    compose_url="https://github.com/docker/compose/releases/download/"; \\',
    '    compose_url="${compose_url}${DOCKER_COMPOSE_VERSION}/"; \\',
    '    compose_url="${compose_url}docker-compose-linux-${docker_arch}"; \\',
    '    curl -fsSL "${compose_url}" -o /usr/local/lib/docker/cli-plugins/docker-compose; \\',
    "    chmod 0755 /usr/local/lib/docker/cli-plugins/docker-compose; \\",
    "    rm -rf /tmp/docker /tmp/docker.tgz",
)


DEBIAN_DOCKERFILE = "\n".join(
    [
        "FROM debian:bookworm-slim",
        "",
        "ARG TARGETARCH",
        f'ARG DOCKER_CLI_VERSION="{DOCKER_CLI_VERSION}"',
        f'ARG DOCKER_COMPOSE_VERSION="{DOCKER_COMPOSE_VERSION}"',
        "",
        "ENV DEBIAN_FRONTEND=noninteractive",
        "",
        "RUN apt-get update \\",
        "    && apt-get install -y --no-install-recommends \\",
        "        ca-certificates \\",
        "        curl \\",
        "        git \\",
        "        gzip \\",
        "        python3 \\",
        "        python3-pip \\",
        "        python3-venv \\",
        "        tar \\",
        "    && rm -rf /var/lib/apt/lists/*",
        "",
        "RUN git config --system --add safe.directory /workspace/source \\",
        "    && git config --system --add safe.directory /workspace/source/.git",
        "",
        *DOCKER_CLIENT_INSTALL_LINES,
        "",
        "WORKDIR /workspace",
    ]
)

ORACLE_LINUX_DOCKERFILE = "\n".join(
    [
        "FROM container-registry.oracle.com/os/oraclelinux:9-slim-fips",
        "",
        "ARG TARGETARCH",
        f'ARG DOCKER_CLI_VERSION="{DOCKER_CLI_VERSION}"',
        f'ARG DOCKER_COMPOSE_VERSION="{DOCKER_COMPOSE_VERSION}"',
        "",
        "RUN microdnf install -y --setopt=install_weak_deps=0 \\",
        "        ca-certificates \\",
        "        curl \\",
        "        git \\",
        "        gzip \\",
        "        python3.11 \\",
        "        python3.11-pip \\",
        "        tar \\",
        "    && microdnf clean all \\",
        "    && rm -rf /var/cache/dnf /var/cache/yum",
        "",
        "RUN git config --system --add safe.directory /workspace/source \\",
        "    && git config --system --add safe.directory /workspace/source/.git",
        "",
        "RUN ln -sf /usr/bin/python3.11 /usr/local/bin/python3",
        "",
        *DOCKER_CLIENT_INSTALL_LINES,
        "",
        "WORKDIR /workspace",
    ]
)

TARGETS: dict[str, DistroTarget] = {
    "debian": DistroTarget(
        name="Debian",
        image_tag="nats-sinks-local-mvp-demo-debian:local",
        dockerfile=DEBIAN_DOCKERFILE + "\n",
    ),
    "oracle-linux": DistroTarget(
        name="Oracle Linux",
        image_tag="nats-sinks-local-mvp-demo-oracle-linux:local",
        dockerfile=ORACLE_LINUX_DOCKERFILE + "\n",
    ),
}


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse bounded runner arguments."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--target",
        choices=["all", *TARGETS],
        default="all",
        help="Distro target to validate.",
    )
    parser.add_argument(
        "--message-count",
        type=int,
        default=3,
        help="Message count passed to the MVP demo helper.",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=900.0,
        help="Maximum time for each image build or demo container run.",
    )
    parser.add_argument(
        "--preserve-artifacts",
        action="store_true",
        help="Keep generated Dockerfiles and demo workspaces for debugging.",
    )
    parser.add_argument(
        "--git-ref",
        default=None,
        help="Git branch or tag to clone inside the demo container.",
    )
    parser.add_argument(
        "--docker-socket",
        type=Path,
        default=None,
        help="Unix Docker socket to mount into the distro container.",
    )
    parser.add_argument(
        "--docker-access",
        choices=["auto", "mount", "tcp-proxy"],
        default="auto",
        help="How the distro container should reach the local Docker daemon.",
    )
    return parser.parse_args(argv)


def validate_args(args: argparse.Namespace) -> None:
    """Reject unsafe or unbounded options before Docker is invoked."""

    if args.message_count < MIN_MESSAGE_COUNT or args.message_count > MAX_MESSAGE_COUNT:
        raise LocalMvpDemoContainerError("--message-count must be between 1 and 1000.")
    if args.timeout_seconds < MIN_TIMEOUT_SECONDS or args.timeout_seconds > MAX_TIMEOUT_SECONDS:
        raise LocalMvpDemoContainerError("--timeout-seconds must be between 120 and 3600.")


def selected_targets(target: str) -> tuple[DistroTarget, ...]:
    """Return selected distro targets in stable order."""

    if target == "all":
        return tuple(TARGETS.values())
    return (TARGETS[target],)


def docker_socket_path(explicit: Path | None = None) -> Path:
    """Resolve the local Unix Docker socket used by the container test."""

    if explicit is not None:
        return explicit.expanduser().resolve()

    override = os.environ.get("NATS_SINKS_DEMO_DOCKER_SOCKET")
    if override:
        return Path(override).expanduser().resolve()

    docker_host = os.environ.get("DOCKER_HOST", "")
    if docker_host.startswith("unix://"):
        return Path(docker_host.removeprefix("unix://")).expanduser().resolve()
    if docker_host and not docker_host.startswith("unix://"):
        raise LocalMvpDemoContainerError(
            "Only Unix Docker sockets are supported for distro-container MVP demo tests."
        )
    return Path("/var/run/docker.sock")


def validate_docker_socket(path: Path) -> None:
    """Ensure Docker socket mounting will be explicit and local-only."""

    if not path.exists():
        raise LocalMvpDemoContainerError(f"Docker socket does not exist: {path}")
    if path.is_dir():
        raise LocalMvpDemoContainerError(f"Docker socket path is a directory: {path}")


def docker_access_mode(requested: str) -> str:
    """Select a Docker access mode that works across Linux and macOS hosts."""

    if requested != "auto":
        return requested
    if sys.platform == "linux":
        return "mount"
    return "tcp-proxy"


@contextlib.contextmanager
def container_docker_access(
    docker_socket: Path,
    *,
    mode: str,
) -> Iterator[ContainerDockerAccess]:
    """Yield Docker access details for the validation container."""

    if mode == "mount":
        yield ContainerDockerAccess(
            docker_host="unix://" + str(CONTAINER_DOCKER_SOCKET),
            volume_args=("-v", f"{docker_socket}:{CONTAINER_DOCKER_SOCKET}"),
            host_args=("--add-host", f"{CONTAINER_DOCKER_HOST_GATEWAY}:host-gateway"),
        )
        return

    if mode != "tcp-proxy":
        raise LocalMvpDemoContainerError(f"Unsupported Docker access mode: {mode}")

    with UnixSocketTcpProxy(docker_socket) as proxy:
        if proxy.port is None:
            raise LocalMvpDemoContainerError("Docker socket TCP proxy did not start.")
        yield ContainerDockerAccess(
            docker_host=f"tcp://{CONTAINER_DOCKER_HOST_GATEWAY}:{proxy.port}",
            volume_args=(),
        )


def current_git_ref(explicit: str | None = None) -> str:
    """Return the branch or tag that the demo helper should clone."""

    if explicit:
        return explicit
    completed = run_command(
        ["git", "branch", "--show-current"],
        cwd=REPO_ROOT,
        timeout=30,
    )
    branch = completed.stdout.strip()
    if branch:
        return branch
    raise LocalMvpDemoContainerError(
        "Unable to infer a branch for the local demo clone; pass --git-ref explicitly."
    )


def run_command(
    command: list[str],
    *,
    cwd: Path,
    timeout: float,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a bounded subprocess with shell disabled."""

    try:
        completed = subprocess.run(  # noqa: S603 - fixed argv lists assembled by this script.
            command,
            cwd=cwd,
            env=env,
            text=True,
            capture_output=True,
            shell=False,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise LocalMvpDemoContainerError(
            f"Command timed out after {timeout:.0f} seconds: {' '.join(command)}"
        ) from exc
    if completed.returncode != 0:
        stdout = completed.stdout[-FAILED_OUTPUT_TAIL_CHARS:]
        stderr = completed.stderr[-FAILED_OUTPUT_TAIL_CHARS:]
        raise LocalMvpDemoContainerError(
            f"Command failed with exit code {completed.returncode}: {' '.join(command)}\n"
            f"stdout:\n{stdout}\n"
            f"stderr:\n{stderr}"
        )
    return completed


def write_dockerfile(target: DistroTarget, build_dir: Path) -> Path:
    """Write the generated distro test Dockerfile."""

    build_dir.mkdir(parents=True, exist_ok=True)
    dockerfile = build_dir / "Dockerfile"
    dockerfile.write_text(target.dockerfile, encoding="utf-8")
    return dockerfile


def build_image(target: DistroTarget, dockerfile: Path, timeout_seconds: float) -> None:
    """Build one distro validation image."""

    sys.stdout.write(f"Building {target.name} MVP demo validation image...\n")
    run_command(
        ["docker", "build", "-t", target.image_tag, "-f", str(dockerfile), str(dockerfile.parent)],
        cwd=REPO_ROOT,
        timeout=timeout_seconds,
    )


def demo_root_for(target: DistroTarget, run_id: str) -> Path:
    """Return a host-visible demo root for Docker bind mounts created by the demo."""

    return ARTIFACT_ROOT / f"{target.image_tag.split(':', maxsplit=1)[0]}-{run_id}" / "demo"


def docker_run_command(
    target: DistroTarget,
    *,
    docker_access: ContainerDockerAccess,
    demo_root: Path,
    git_ref: str,
    message_count: int,
) -> list[str]:
    """Build the fixed docker run command for one distro validation target."""

    project_name = f"nats-sinks-mvp-{target.name.lower().replace(' ', '-')}-{uuid.uuid4().hex[:10]}"
    return [
        "docker",
        "run",
        "--rm",
        "--name",
        project_name,
        *docker_access.host_args,
        "-e",
        "DOCKER_HOST=" + docker_access.docker_host,
        "-e",
        f"NATS_SINKS_DOCKER_NATS_CONNECT_HOST={CONTAINER_DOCKER_HOST_GATEWAY}",
        "-e",
        "NATS_SINKS_DEMO_REPO_URL=/workspace/source",
        "-e",
        f"NATS_SINKS_DEMO_REF={git_ref}",
        "-e",
        "NATS_SINKS_DEMO_KEEP_RUNNING=0",
        "-e",
        f"NATS_SINKS_DEMO_MESSAGE_COUNT={message_count}",
        "-e",
        f"NATS_SINKS_DEMO_PROJECT_NAME={project_name}",
        "-e",
        f"NATS_SINKS_DEMO_ROOT={demo_root}",
        "-v",
        f"{REPO_ROOT}:/workspace/source:ro",
        *docker_access.volume_args,
        "-v",
        f"{demo_root}:{demo_root}",
        target.image_tag,
        "sh",
        "/workspace/source/scripts/run-local-mvp-demo.sh",
    ]


def run_target(
    target: DistroTarget,
    *,
    docker_socket: Path,
    docker_access_mode_name: str,
    git_ref: str,
    message_count: int,
    timeout_seconds: float,
    preserve_artifacts: bool,
) -> None:
    """Build and run one distro container validation target."""

    run_id = uuid.uuid4().hex[:12]
    build_dir = ARTIFACT_ROOT / "build" / target.name.lower().replace(" ", "-")
    demo_root = demo_root_for(target, run_id)
    demo_root.mkdir(parents=True, exist_ok=True)
    dockerfile = write_dockerfile(target, build_dir)
    try:
        build_image(target, dockerfile, timeout_seconds)
        sys.stdout.write(f"Running {target.name} Five-Minute Local MVP Demo validation...\n")
        with container_docker_access(docker_socket, mode=docker_access_mode_name) as docker_access:
            run_command(
                docker_run_command(
                    target,
                    docker_access=docker_access,
                    demo_root=demo_root,
                    git_ref=git_ref,
                    message_count=message_count,
                ),
                cwd=REPO_ROOT,
                timeout=timeout_seconds,
            )
        sys.stdout.write(f"{target.name} Five-Minute Local MVP Demo validation passed.\n")
    finally:
        if not preserve_artifacts:
            shutil.rmtree(demo_root.parent, ignore_errors=True)


def main(argv: Sequence[str] | None = None) -> int:
    """Run selected distro-container MVP demo validation targets."""

    args = parse_args(argv)
    try:
        validate_args(args)
        socket_path = docker_socket_path(args.docker_socket)
        validate_docker_socket(socket_path)
        access_mode = docker_access_mode(str(args.docker_access))
        git_ref = current_git_ref(args.git_ref)
        for target in selected_targets(args.target):
            run_target(
                target,
                docker_socket=socket_path,
                docker_access_mode_name=access_mode,
                git_ref=git_ref,
                message_count=int(args.message_count),
                timeout_seconds=float(args.timeout_seconds),
                preserve_artifacts=bool(args.preserve_artifacts),
            )
        sys.stdout.write("Five-Minute Local MVP Demo distro-container validation passed.\n")
        return 0
    except (LocalMvpDemoContainerError, subprocess.SubprocessError, OSError) as exc:
        sys.stderr.write(f"Five-Minute Local MVP Demo distro-container validation failed: {exc}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
