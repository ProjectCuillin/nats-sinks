# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""Tests for the distro-container Five-Minute Local MVP Demo runner."""

from __future__ import annotations

import argparse
import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNNER = REPO_ROOT / "scripts" / "run-local-mvp-demo-container-e2e.py"


def _load_runner() -> ModuleType:
    """Load the runner script as a module for deterministic unit tests."""

    spec = importlib.util.spec_from_file_location("run_local_mvp_demo_container_e2e", RUNNER)
    if spec is None or spec.loader is None:
        raise AssertionError("Unable to load local MVP demo container runner.")
    module = importlib.util.module_from_spec(spec)
    sys.modules["run_local_mvp_demo_container_e2e"] = module
    spec.loader.exec_module(module)
    return module


def test_runner_declares_debian_and_oracle_linux_targets() -> None:
    """The documented Linux-family demo targets should both be present."""

    module = _load_runner()

    assert list(module.TARGETS) == ["debian", "oracle-linux"]
    assert module.TARGETS["debian"].name == "Debian"
    assert module.TARGETS["oracle-linux"].name == "Oracle Linux"


def test_runner_dockerfiles_include_required_demo_prerequisites() -> None:
    """Generated distro images should contain the demo helper prerequisites."""

    module = _load_runner()
    debian = module.TARGETS["debian"].dockerfile
    oracle_linux = module.TARGETS["oracle-linux"].dockerfile

    assert "FROM debian:bookworm-slim" in debian
    assert "FROM container-registry.oracle.com/os/oraclelinux:9-slim-fips" in oracle_linux
    for dockerfile in (debian, oracle_linux):
        assert "git" in dockerfile
        assert "python3" in dockerfile
        assert "docker-compose" in dockerfile
        assert "download.docker.com/linux/static/stable" in dockerfile
        assert "sudo " not in dockerfile
        assert "docker login" not in dockerfile


@pytest.mark.parametrize("target", ["all", "debian", "oracle-linux"])
def test_runner_accepts_expected_targets(target: str) -> None:
    """Target selection should be explicit and bounded."""

    module = _load_runner()
    parsed = module.parse_args(["--target", target])

    assert parsed.target == target


@pytest.mark.parametrize("timeout_seconds", [119.0, 3601.0])
def test_runner_bounds_timeout(timeout_seconds: float) -> None:
    """Live container validation must not accept unbounded timeouts."""

    module = _load_runner()
    args = argparse.Namespace(message_count=3, timeout_seconds=timeout_seconds)

    with pytest.raises(module.LocalMvpDemoContainerError, match="between 120 and 3600"):
        module.validate_args(args)


@pytest.mark.parametrize("message_count", [0, 1001])
def test_runner_bounds_message_count(message_count: int) -> None:
    """The demo message count should stay small enough for release smoke tests."""

    module = _load_runner()
    args = argparse.Namespace(message_count=message_count, timeout_seconds=900.0)

    with pytest.raises(module.LocalMvpDemoContainerError, match="between 1 and 1000"):
        module.validate_args(args)


def test_runner_resolves_unix_docker_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """DOCKER_HOST should be accepted only for local Unix sockets."""

    module = _load_runner()
    socket_path = Path.cwd() / ".local" / "unit-test-docker.sock"
    monkeypatch.setenv("DOCKER_HOST", f"unix://{socket_path}")

    assert module.docker_socket_path() == socket_path.resolve()


def test_runner_rejects_non_unix_docker_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remote Docker hosts should not be used for this local demo validation."""

    module = _load_runner()
    monkeypatch.setenv("DOCKER_HOST", "tcp://example.invalid:2375")

    with pytest.raises(module.LocalMvpDemoContainerError, match="Unix Docker sockets"):
        module.docker_socket_path()


def test_runner_validates_socket_path(tmp_path: Path) -> None:
    """Socket validation should fail closed when a directory is provided."""

    module = _load_runner()

    with pytest.raises(module.LocalMvpDemoContainerError, match="directory"):
        module.validate_docker_socket(tmp_path)


def test_runner_accepts_existing_socket_path(tmp_path: Path) -> None:
    """Socket validation should accept an explicit existing socket path."""

    module = _load_runner()
    socket_path = tmp_path / "docker.sock"
    socket_path.write_text("", encoding="utf-8")

    module.validate_docker_socket(socket_path)


def test_runner_builds_fixed_docker_run_command(tmp_path: Path) -> None:
    """The live demo container should be launched without shell interpolation."""

    module = _load_runner()
    docker_access = module.ContainerDockerAccess(
        docker_host="unix:///var/run/docker.sock",
        volume_args=("-v", "/var/run/docker.sock:/var/run/docker.sock"),
        host_args=("--add-host", "host.docker.internal:host-gateway"),
    )
    command = module.docker_run_command(
        module.TARGETS["debian"],
        docker_access=docker_access,
        demo_root=tmp_path / "demo",
        git_ref="release-v0.4.4",
        message_count=3,
    )

    assert command[:3] == ["docker", "run", "--rm"]
    assert "DOCKER_HOST=unix:///var/run/docker.sock" in command
    assert "--add-host" in command
    assert "host.docker.internal:host-gateway" in command
    assert "NATS_SINKS_DOCKER_NATS_CONNECT_HOST=host.docker.internal" in command
    assert "NATS_SINKS_DEMO_REPO_URL=/workspace/source" in command
    assert "NATS_SINKS_DEMO_REF=release-v0.4.4" in command
    assert "NATS_SINKS_DEMO_KEEP_RUNNING=0" in command
    assert "NATS_SINKS_DEMO_MESSAGE_COUNT=3" in command
    assert "sh" in command
    assert "/workspace/source/scripts/run-local-mvp-demo.sh" in command
    assert "-v" in command


def test_runner_uses_mount_access_on_linux_auto(monkeypatch: pytest.MonkeyPatch) -> None:
    """Linux hosts should keep the direct Docker socket mount path."""

    module = _load_runner()
    monkeypatch.setattr(module.sys, "platform", "linux")

    assert module.docker_access_mode("auto") == "mount"


def test_runner_uses_tcp_proxy_access_off_linux_auto(monkeypatch: pytest.MonkeyPatch) -> None:
    """macOS-style hosts should use the local proxy instead of socket bind mounts."""

    module = _load_runner()
    monkeypatch.setattr(module.sys, "platform", "darwin")

    assert module.docker_access_mode("auto") == "tcp-proxy"


def test_runner_builds_tcp_proxy_docker_run_command(tmp_path: Path) -> None:
    """Proxy mode should not mount host socket paths into the validation container."""

    module = _load_runner()
    docker_access = module.ContainerDockerAccess(
        docker_host="tcp://host.docker.internal:12345",
        volume_args=(),
    )
    command = module.docker_run_command(
        module.TARGETS["oracle-linux"],
        docker_access=docker_access,
        demo_root=tmp_path / "demo",
        git_ref="release-v0.4.4",
        message_count=3,
    )

    assert "DOCKER_HOST=tcp://host.docker.internal:12345" in command
    assert "--add-host" not in command
    assert "/var/run/docker.sock:/var/run/docker.sock" not in command


def test_runner_executes_subprocess_without_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    """Subprocess calls should use fixed argv and shell=False."""

    module = _load_runner()
    calls: list[dict[str, object]] = []

    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append({"command": command, **kwargs})
        return subprocess.CompletedProcess(args=command, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(module.subprocess, "run", fake_run)

    module.run_command(["docker", "version"], cwd=REPO_ROOT, timeout=30)

    assert calls == [
        {
            "command": ["docker", "version"],
            "cwd": REPO_ROOT,
            "env": None,
            "text": True,
            "capture_output": True,
            "shell": False,
            "timeout": 30,
            "check": False,
        }
    ]
