# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""Tests for the public Operations deployment-shape guidance."""

from __future__ import annotations

from pathlib import Path

OPERATIONS_DOC = Path("docs/operations.md")


def _read_operations() -> str:
    return OPERATIONS_DOC.read_text(encoding="utf-8")


def test_operations_deployment_shape_lists_cli_first_and_scopes_it_to_dev() -> None:
    operations = _read_operations()
    section = operations.split("## Deployment Shape", maxsplit=1)[1]
    normalized = " ".join(section.split())
    before_table = section.split("| Shape | Intended use |", maxsplit=1)[0]

    assert "- a CLI command for local testing and development work," in before_table
    assert before_table.index("CLI command") < before_table.index("systemd service")
    assert "not a production service model" in normalized
    assert "nats-sink run ./config.json" in section


def test_operations_deployment_shape_links_each_supported_runtime_shape() -> None:
    operations = _read_operations()
    section = operations.split("## Deployment Shape", maxsplit=1)[1]

    for expected in (
        "[Getting Started](getting-started.md)",
        "[Configuration](configuration.md)",
        "[CLI Reference](cli.md)",
        "[Running nats-sink As A Service](service-deployment.md)",
        "[Local Docker Image And NATS Test Stack](docker.md)",
        "[Production Container Hardening](container-hardening.md)",
        "[Kubernetes Deployment](kubernetes.md)",
        "[Helm Chart](helm.md)",
        "[Python Usage](python-usage.md)",
    ):
        assert expected in section


def test_operations_deployment_shape_keeps_production_supervision_guidance() -> None:
    operations = _read_operations()
    section = operations.split("## Deployment Shape", maxsplit=1)[1]

    assert "systemd" in section
    assert "Kubernetes" in section
    assert "inject secrets safely" in section
    assert "stop the process gracefully" in section
