# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""Tests for the local Docker image and Compose smoke-test assets.

These tests deliberately inspect files instead of starting Docker.  The actual
container build and runtime flow are covered by `scripts/run-docker-local-smoke.py`
when Docker is available on a developer machine or release workstation.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import socket
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

from nats_sinks.core.config import load_config

REPO_ROOT = Path(__file__).resolve().parents[2]
SMOKE_SCRIPT = REPO_ROOT / "scripts" / "run-docker-local-smoke.py"


def _load_smoke_script() -> ModuleType:
    """Load the smoke-test script as a module for focused unit tests."""

    spec = importlib.util.spec_from_file_location("run_docker_local_smoke", SMOKE_SCRIPT)
    if spec is None or spec.loader is None:
        raise AssertionError("Unable to load Docker smoke-test script.")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


FIPS_BASE_IMAGE = "container-registry.oracle.com/os/oraclelinux:9-slim-fips"


def test_first_party_dockerfiles_use_oracle_linux_9_slim_fips_base() -> None:
    """First-party images should stay on the reviewed Oracle Linux 9 FIPS base."""

    dockerfiles = (
        REPO_ROOT / "Dockerfile",
        REPO_ROOT / "examples" / "oracle-mysql-test" / "Dockerfile",
        REPO_ROOT / "examples" / "oracle-coherence-ce-test" / "Dockerfile",
        REPO_ROOT / "examples" / "http-nginx-fips-test" / "Dockerfile",
        REPO_ROOT / "examples" / "nats-jetstream-fips-test" / "Dockerfile",
    )

    for dockerfile_path in dockerfiles:
        dockerfile = dockerfile_path.read_text(encoding="utf-8")
        from_lines = [
            line.strip() for line in dockerfile.splitlines() if line.strip().startswith("FROM ")
        ]
        assert FIPS_BASE_IMAGE in dockerfile
        assert 'oraclelinux:9-slim"' not in dockerfile
        assert (
            f"FROM {FIPS_BASE_IMAGE}" in from_lines
            or ('ARG ORACLE_LINUX_BASE_IMAGE="' + FIPS_BASE_IMAGE + '"') in dockerfile
        )


def test_dockerfile_uses_oracle_linux_slim_fips_base_image() -> None:
    """The local image should stay aligned with the Oracle Linux 9 FIPS policy."""

    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    from_lines = [
        line.strip() for line in dockerfile.splitlines() if line.strip().startswith("FROM ")
    ]

    assert "SPDX-License-Identifier: Apache-2.0" in dockerfile
    assert from_lines == [f"FROM {FIPS_BASE_IMAGE}"]
    assert "python:3.12-slim" not in dockerfile
    assert "debian:" not in dockerfile
    assert "ubuntu:" not in dockerfile
    assert "alpine:" not in dockerfile


def test_dockerfile_uses_project_entrypoint_and_non_root_user() -> None:
    """The local image should run `nats-sink` without root privileges."""

    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert "python3.11 -m pip install" in dockerfile
    assert "microdnf install -y --setopt=install_weak_deps=0" in dockerfile
    assert "useradd --uid 10001 --gid 10001" in dockerfile
    assert "USER 10001:10001" in dockerfile
    assert 'ENTRYPOINT ["nats-sink"]' in dockerfile


def test_dockerfile_declares_hardening_runtime_invariants() -> None:
    """The production image should advertise stable hardening boundaries."""

    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert "org.opencontainers.image.documentation" in dockerfile
    assert "org.opencontainers.image.version" in dockerfile
    assert "org.opencontainers.image.revision" in dockerfile
    assert "org.opencontainers.image.created" in dockerfile
    assert (
        'org.opencontainers.image.base.name="container-registry.oracle.com/os/oraclelinux:9-slim-fips"'
        in dockerfile
    )
    assert "PIP_NO_CACHE_DIR=1" in dockerfile
    assert "XDG_CACHE_HOME=/tmp/nats-sinks-cache" in dockerfile
    assert "chmod -R go-w /opt/nats-sinks" in dockerfile
    assert "STOPSIGNAL SIGTERM" in dockerfile
    assert "HEALTHCHECK NONE" in dockerfile


def test_docker_documentation_declares_third_party_image_boundary() -> None:
    """Docs should distinguish first-party FIPS images from external services."""

    docker_docs = (REPO_ROOT / "docs" / "docker.md").read_text(encoding="utf-8")
    service_review = (REPO_ROOT / "docs" / "third-party-service-images.md").read_text(
        encoding="utf-8"
    )

    assert FIPS_BASE_IMAGE in docker_docs
    assert "third-party service images" in docker_docs
    assert "Third-Party Test Service Image Review" in docker_docs
    assert "external test" in docker_docs
    assert "public `nats` image" in docker_docs
    assert "`ghcr.io/oracle/nosql`" in docker_docs
    assert "developer" in docker_docs
    assert "Oracle Database image" in docker_docs

    assert "`nats:2.10`" in service_review
    assert "`ghcr.io/oracle/nosql:latest-ce`" in service_review
    assert "`gvenzl/oracle-free:23-slim`" in service_review
    assert "Issue #379" in service_review
    assert "Issue #377" in service_review


def test_dockerignore_excludes_private_and_generated_paths() -> None:
    """Build context must not include local secrets, wallets, caches, or docs output."""

    ignored = {
        line.strip()
        for line in (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }

    assert ".local" in ignored
    assert ".env" in ignored
    assert ".git" in ignored
    assert "dist" in ignored
    assert "site" in ignored
    assert "*.log" in ignored
    assert "*.key" in ignored
    assert "*.p12" in ignored


def test_container_image_artifacts_are_never_version_controlled() -> None:
    """Generated image archives and OCI layouts must stay outside Git.

    Dockerfiles, Compose files, and scripts are source artifacts. Built
    containers are deployment artifacts and can contain operating-system layers,
    dependency caches, generated state, or sensitive runtime files. The project
    therefore ignores common image export formats both for Git and Docker build
    contexts.
    """

    git_ignored = {
        line.strip()
        for line in (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }
    docker_ignored = {
        line.strip()
        for line in (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }
    required_git_patterns = {
        "*.docker.tar",
        "*.image.tar",
        "*.oci.tar",
        "*.container.tar",
        "container-exports/",
        "container-images/",
        "docker-exports/",
        "docker-images/",
        "image-archives/",
        "oci-layout/",
        "oci-layouts/",
        "oci-images/",
    }
    required_docker_patterns = {pattern.rstrip("/") for pattern in required_git_patterns}

    assert required_git_patterns <= git_ignored
    assert required_docker_patterns <= docker_ignored


def test_docker_compose_stack_declares_nats_and_sink_services() -> None:
    """The local Compose example should connect the image to a NATS service."""

    compose = json.loads(
        (REPO_ROOT / "examples" / "docker-local" / "compose.json").read_text(encoding="utf-8")
    )

    services = compose["services"]
    assert services["nats"]["image"] == "${NATS_SINKS_NATS_IMAGE:-nats:2.10}"
    assert services["nats"]["command"] == ["-js", "-m", "8222"]
    assert services["nats-sink"]["image"] == "${NATS_SINKS_IMAGE:-nats-sinks:local}"
    assert services["nats-sink"]["depends_on"] == ["nats"]
    assert services["nats-sink"]["command"] == ["run", "/etc/nats-sinks/config.json"]
    assert services["nats-sink"]["read_only"] is True
    assert services["nats-sink"]["tmpfs"] == ["/tmp:rw,noexec,nosuid,nodev"]  # noqa: S108
    assert services["nats-sink"]["cap_drop"] == ["ALL"]
    assert services["nats-sink"]["security_opt"] == ["no-new-privileges:true"]
    assert any(
        mount.endswith(":/etc/nats-sinks/config.json:ro")
        for mount in services["nats-sink"]["volumes"]
    )
    assert any(
        "NATS_SINKS_DOCKER_OUTPUT_DIR" in mount for mount in services["nats-sink"]["volumes"]
    )


def test_nats_jetstream_fips_test_image_is_pinned_and_checksum_verified() -> None:
    """The optional first-party NATS image should verify upstream release bytes."""

    dockerfile = (REPO_ROOT / "examples" / "nats-jetstream-fips-test" / "Dockerfile").read_text(
        encoding="utf-8"
    )
    config = (REPO_ROOT / "examples" / "nats-jetstream-fips-test" / "nats-server.conf").read_text(
        encoding="utf-8"
    )

    assert "SPDX-License-Identifier: Apache-2.0" in dockerfile
    assert 'ARG NATS_SERVER_VERSION="2.14.1"' in dockerfile
    assert "NATS_SERVER_LINUX_AMD64_SHA256" in dockerfile
    assert "4638c389af67d4c747f5b3e6a9d363bfe8f6b86de37d7c4ee3a36b283a5c2ce2" in dockerfile
    assert "NATS_SERVER_LINUX_ARM64_SHA256" in dockerfile
    assert "0bdd20ad850e66a484dcb126f6ce610079520b56d9e8518d099e0864ab8171a1" in dockerfile
    assert "curl -fsSL" in dockerfile
    assert "curl-minimal" not in dockerfile
    assert "sha256sum -c -" in dockerfile
    assert "nats-server-v${NATS_SERVER_VERSION}-linux-${nats_arch}.tar.gz" in dockerfile
    assert "USER 10001:10001" in dockerfile
    assert 'ENTRYPOINT ["nats-server"]' in dockerfile
    assert 'CMD ["-c", "/etc/nats/nats-server.conf"]' in dockerfile
    assert "python:" not in dockerfile
    assert "debian:" not in dockerfile
    assert "ubuntu:" not in dockerfile
    assert "alpine:" not in dockerfile

    assert "jetstream" in config
    assert 'store_dir: "/var/lib/nats/jetstream"' in config
    assert "http_port: 8222" in config


def test_docker_smoke_script_can_select_first_party_nats_image() -> None:
    """The local smoke runner should keep the public fallback while allowing FIPS NATS."""

    module = _load_smoke_script()
    args = argparse.Namespace(
        message_count=3,
        image_tag="nats-sinks:test",
        compose_file=module.DEFAULT_COMPOSE_FILE,
        output_dir=module.DEFAULT_OUTPUT_DIR,
        project_name="nats-sinks-test",
        nats_image=None,
        build_first_party_nats_image=True,
        skip_project_image_build=False,
        first_party_nats_image_tag=module.DEFAULT_FIRST_PARTY_NATS_IMAGE_TAG,
        nats_dockerfile=module.DEFAULT_NATS_DOCKERFILE,
        timeout_seconds=45.0,
        build_timeout_seconds=600.0,
        keep_running=False,
        keep_output=False,
        nats_connect_host="127.0.0.1",
    )

    module.validate_args(args)
    env = module.compose_env(args, 14222, 18222, nats_image=args.first_party_nats_image_tag)

    assert module.DEFAULT_NATS_DOCKERFILE == (
        REPO_ROOT / "examples" / "nats-jetstream-fips-test" / "Dockerfile"
    )
    assert module.DEFAULT_FIRST_PARTY_NATS_IMAGE_TAG == (
        "nats-sinks-nats-jetstream-fips-test:local"
    )
    assert env["NATS_SINKS_NATS_IMAGE"] == "nats-sinks-nats-jetstream-fips-test:local"
    assert env["NATS_SINKS_NATS_PORT"] == "14222"
    assert env["NATS_SINKS_NATS_MONITOR_PORT"] == "18222"


def test_docker_smoke_script_rejects_ambiguous_nats_image_options() -> None:
    """NATS image overrides should be explicit and bounded."""

    module = _load_smoke_script()
    args = argparse.Namespace(
        message_count=3,
        image_tag="nats-sinks:test",
        compose_file=module.DEFAULT_COMPOSE_FILE,
        output_dir=module.DEFAULT_OUTPUT_DIR,
        project_name="nats-sinks-test",
        nats_image="nats:2.10",
        build_first_party_nats_image=True,
        skip_project_image_build=False,
        first_party_nats_image_tag=module.DEFAULT_FIRST_PARTY_NATS_IMAGE_TAG,
        nats_dockerfile=module.DEFAULT_NATS_DOCKERFILE,
        timeout_seconds=45.0,
        build_timeout_seconds=600.0,
        keep_running=False,
        keep_output=False,
        nats_connect_host="127.0.0.1",
    )

    with pytest.raises(module.SmokeTestError, match="Use either"):
        module.validate_args(args)

    args.build_first_party_nats_image = False
    args.nats_image = "bad image tag"
    with pytest.raises(module.SmokeTestError, match="--nats-image"):
        module.validate_args(args)

    args.nats_image = None
    args.nats_connect_host = "bad host name"
    with pytest.raises(module.SmokeTestError, match="--nats-connect-host"):
        module.validate_args(args)


def test_docker_smoke_script_wraps_subprocess_timeouts(monkeypatch: pytest.MonkeyPatch) -> None:
    """Docker timeouts should become concise smoke-test failures, not tracebacks."""

    module = _load_smoke_script()

    def raise_timeout(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(cmd=["docker", "build"], timeout=30)

    monkeypatch.setattr(module.subprocess, "run", raise_timeout)

    with pytest.raises(module.SmokeTestError, match="Command timed out after 30 seconds"):
        module.run_command(["docker", "build"], timeout=30)


def test_docker_local_config_is_valid_file_sink_config() -> None:
    """The Docker config should validate through the production JSON loader."""

    config = load_config(
        REPO_ROOT / "examples" / "docker-local" / "config.json",
        env_overrides=False,
    )

    assert config.nats.url == "nats://nats:4222"
    assert config.nats.stream == "ORDERS"
    assert config.nats.subject == "orders.*"
    assert config.delivery.batch_size == 8
    assert config.delivery.batch_timeout_ms == 500
    assert config.message_metadata.priority.default == "normal"
    assert config.message_metadata.classification.default == "NATO UNCLASSIFIED"
    assert config.message_metadata.labels.default == ("docker-local", "smoke-test")
    assert config.sink.type == "file"


def test_docker_smoke_script_uses_safe_subprocess_style() -> None:
    """The Docker smoke runner should avoid shell command construction."""

    script = (REPO_ROOT / "scripts" / "run-docker-local-smoke.py").read_text(encoding="utf-8")

    assert "shell=False" in script
    assert "docker" in script
    assert "compose" in script
    assert "--message-count" in script
    assert "shell=True" not in script


def test_docker_smoke_script_reports_port_allocation_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The smoke script should not expose a traceback when local sockets are blocked."""

    module = _load_smoke_script()

    class DeniedSocket:
        def __enter__(self) -> DeniedSocket:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def bind(self, address: tuple[str, int]) -> None:
            raise PermissionError("denied")

    monkeypatch.setattr(socket, "socket", lambda *args, **kwargs: DeniedSocket())

    with pytest.raises(module.SmokeTestError, match="Unable to allocate a local loopback port"):
        module.find_free_port()


@pytest.mark.asyncio
async def test_docker_smoke_script_uses_quiet_nats_readiness_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Expected NATS startup retries should not use the noisy default error callback."""

    module = _load_smoke_script()
    callbacks: list[object] = []
    monotonic_values = iter([0.0, 0.0, 1.0])

    async def fake_connect(
        *,
        servers: list[str],
        connect_timeout: int,
        error_cb: object | None = None,
    ) -> object:
        callbacks.append(error_cb)
        raise ConnectionRefusedError("not ready")

    async def fake_sleep(delay: float) -> None:
        return None

    monkeypatch.setattr(module.nats, "connect", fake_connect)
    monkeypatch.setattr(module.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(module.time, "monotonic", lambda: next(monotonic_values, 1.0))

    with pytest.raises(module.SmokeTestError, match="NATS did not become ready"):
        await module.wait_for_nats("nats://127.0.0.1:1", 0.5)

    assert callbacks
    assert all(callable(callback) for callback in callbacks)


@pytest.mark.asyncio
async def test_docker_smoke_script_reports_seed_failures_without_traceback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """NATS seeding failures should be converted into a concise smoke-test error."""

    module = _load_smoke_script()

    async def fake_connect(*args: object, **kwargs: object) -> object:
        raise ConnectionRefusedError("not ready")

    monkeypatch.setattr(module.nats, "connect", fake_connect)

    with pytest.raises(module.SmokeTestError, match="Unable to seed NATS stream"):
        await module.seed_stream("nats://127.0.0.1:1", 1)
