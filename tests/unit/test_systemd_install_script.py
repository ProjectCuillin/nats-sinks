# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""Tests for the documented Linux systemd installer scripts.

The installer cannot be executed in unit tests because it needs root, package
manager access, and systemd.  These tests still protect the public operator
contract: there is one real installer, it detects supported Linux families, and
the legacy distribution-specific entry points remain thin compatibility
wrappers.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LATEST_INSTALL_TAG = "v0.4.3"
LATEST_INSTALL_VERSION = "0.4.3"


def _read(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8")


def test_unified_systemd_installer_detects_supported_linux_families() -> None:
    script = _read("scripts/install-systemd.sh")

    assert "/etc/os-release" in script
    assert "NATS_SINKS_INSTALL_REF" in script
    assert "NATS_SINKS_PACKAGE_SPEC" in script
    assert "LOCAL_ASSETS_AVAILABLE=false" in script
    assert "grep -q 'name = \"nats-sinks\"'" in script
    assert "raw.githubusercontent.com/ProjectCuillin/nats-sinks" in script
    assert "install_project_file" in script
    assert "curl -fsSL" in script
    assert "nats-sinks==${NATS_SINKS_INSTALL_REF#v}" in script
    assert 'pip install "$NATS_SINKS_PACKAGE_SPEC"' in script
    assert "apt-get install -y python3 python3-venv python3-pip curl" in script
    assert "dnf install -y python3.11 python3.11-pip curl" in script
    assert "OS_VERSION_ID" in script
    assert "Supported family is Oracle Linux 9." in script
    assert "install -d /etc/systemd/system" in script
    assert "Unsupported Linux distribution" in script
    assert "nats-sink-prometheus-textfile.timer" in script
    assert "examples/systemd/console.json" in script
    assert "nats-sink-console.service" in script
    assert "nats-sink-prometheus-http.service" in script
    assert "nats-sink-otlp.service" in script
    assert "nats-sink-otlp.timer" in script
    assert "nats-sink-nats-monitoring.service" in script
    assert "nats-sink-nats-monitoring.timer" in script
    assert "systemctl enable nats-sink" in script
    assert "systemctl enable --now nats-sink-console.service" in script
    assert "systemctl enable --now nats-sink-prometheus-textfile.timer" in script
    assert "systemctl enable --now nats-sink-prometheus-http.service" in script
    assert "systemctl enable --now nats-sink-otlp.timer" in script
    assert "systemctl enable --now nats-sink-nats-monitoring.timer" in script
    assert "Installed service assets from ref" in script
    assert "Local Admin Console service is installed but disabled" in script


def test_unified_systemd_installer_supports_oracle_linux_slim_microdnf() -> None:
    script = _read("scripts/install-systemd.sh")

    assert "microdnf" in script
    assert "python3.11" in script
    assert "PACKAGE_INSTALL_COMMAND" in script
    assert "PYTHON_COMMAND" in script
    assert "Unsupported Oracle Linux 9 package manager" in script


def test_legacy_systemd_installers_delegate_to_unified_script() -> None:
    debian = _read("scripts/install-systemd-debian.sh")
    oracle = _read("scripts/install-systemd-oracle-linux.sh")

    assert 'exec "$SCRIPT_DIR/install-systemd.sh"' in debian
    assert "deprecated" in debian
    assert 'exec "$SCRIPT_DIR/install-systemd.sh"' in oracle
    assert "deprecated" in oracle


def test_service_deployment_docs_use_concrete_latest_install_commands() -> None:
    service_docs = _read("docs/service-deployment.md")
    prometheus_docs = _read("docs/prometheus.md")
    release_docs = _read("docs/release.md")

    assert "vX.Y.Z" not in service_docs
    assert "X.Y.Z" not in service_docs
    assert "vX.Y.Z" not in prometheus_docs
    assert "X.Y.Z" not in prometheus_docs
    assert f"NATS_SINKS_INSTALL_REF={LATEST_INSTALL_TAG}" in service_docs
    assert f"NATS_SINKS_PACKAGE_SPEC='nats-sinks[oracle]=={LATEST_INSTALL_VERSION}'" in service_docs
    assert (
        f"NATS_SINKS_PACKAGE_SPEC='nats-sinks[console]=={LATEST_INSTALL_VERSION}'" in service_docs
    )
    assert "Generic Single-Command Install From GitHub" in service_docs
    assert "Debian Single-Command Install From GitHub" in service_docs
    assert "Oracle Linux 9 Single-Command Install From GitHub" in service_docs
    assert service_docs.index("Generic Single-Command Install From GitHub") < service_docs.index(
        "Layout"
    )
    assert service_docs.index("Debian Single-Command Install From GitHub") < service_docs.index(
        "Layout"
    )
    assert service_docs.index(
        "Oracle Linux 9 Single-Command Install From GitHub"
    ) < service_docs.index("Layout")
    assert "the pinned `NATS_SINKS_INSTALL_REF` tag" in release_docs
    assert "`NATS_SINKS_PACKAGE_SPEC` version" in release_docs


def test_console_systemd_assets_are_installed_disabled_and_loopback() -> None:
    service = _read("examples/systemd/nats-sink-console.service")
    config = json.loads(_read("examples/systemd/console.json"))

    assert "nats-sink-console serve --config /etc/nats-sinks/console.json" in service
    assert "User=nats-sink" in service
    assert "ProtectSystem=strict" in service
    assert "ReadWritePaths=/var/lib/nats-sink" in service
    assert config["schema"] == "nats_sinks.console.config.v1"
    assert config["bind_host"] == "127.0.0.1"
    assert config["allow_non_loopback_bind"] is False
    assert config["database_path"] == "/var/lib/nats-sink/console.db"
    assert config["active_nats_sinks_config_path"] == "/etc/nats-sinks/config.json"


def test_service_installer_container_validation_is_documented_and_opt_in() -> None:
    helper = _read("scripts/run-systemd-install-container-e2e.py")
    check_sinks = _read("scripts/check-sinks.sh")
    service_docs = _read("docs/service-deployment.md")
    testing_docs = _read("docs/testing.md")

    assert 'DEFAULT_DEBIAN_IMAGE = "debian:bookworm-slim"' in helper
    assert 'DEFAULT_ORACLE_IMAGE = "container-registry.oracle.com/os/oraclelinux:9-slim"' in helper
    assert "NATS_SINKS_PACKAGE_SPEC=/workspace[console]" in helper
    assert "nats-sink-console user create-admin" in helper
    assert "test -f /etc/systemd/system/nats-sink-console.service" in helper
    assert "grep -q 'enable nats-sink' /tmp/systemctl.calls" in helper
    assert "NATS_SINKS_RUN_SYSTEMD_INSTALL_CONTAINER_E2E" in check_sinks
    assert "python scripts/run-systemd-install-container-e2e.py" in check_sinks
    assert "Installer Container Validation" in service_docs
    assert "Service Installer Container Validation" in testing_docs
