# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>

"""Tests for reviewable service registration examples."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_DIR = REPO_ROOT / "examples" / "service-registration"
VALIDATOR = REPO_ROOT / "scripts" / "validate-service-registration-assets.py"


def _load_validator():
    spec = importlib.util.spec_from_file_location("validate_service_registration_assets", VALIDATOR)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["validate_service_registration_assets"] = module
    spec.loader.exec_module(module)
    return module


def test_service_registration_examples_are_present() -> None:
    expected = {
        "README.md",
        "consul-systemd-service.json",
        "consul-container-service.json",
        "kubernetes-service.yaml",
    }

    assert expected <= {path.name for path in EXAMPLE_DIR.iterdir()}


def test_consul_examples_validate_with_local_helper() -> None:
    module = _load_validator()

    for path in EXAMPLE_DIR.glob("consul-*.json"):
        module.validate_service_definition(path)


def test_consul_examples_keep_metadata_low_sensitivity() -> None:
    for path in EXAMPLE_DIR.glob("consul-*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        service = data["service"]

        assert service["name"] == "nats-sink-worker"
        assert len(service["tags"]) <= 12
        assert "durable_success_boundary" in service["meta"]
        assert service["meta"]["durable_success_boundary"] == "sink-commit-before-ack"
        assert "password" not in json.dumps(data).lower()
        assert "token" not in json.dumps(data).lower()
        assert "192.168." not in json.dumps(data)
        assert "127.0.0.1" not in json.dumps(data)


def test_validator_rejects_secret_looking_metadata(tmp_path: Path) -> None:
    module = _load_validator()
    unsafe = tmp_path / "consul-unsafe.json"
    unsafe.write_text(
        json.dumps(
            {
                "service": {
                    "name": "nats-sink-worker",
                    "id": "nats-sink-worker-test",
                    "tags": ["nats-sinks"],
                    "meta": {"password": "not-for-docs"},
                    "checks": [
                        {
                            "id": "check",
                            "name": "check",
                            "args": ["nats-sink", "validate", "/etc/nats-sinks/config.json"],
                            "interval": "30s",
                            "timeout": "5s",
                        }
                    ],
                }
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(module.ValidationError, match="not an allowed metadata key"):
        module.validate_service_definition(unsafe)


def test_kubernetes_service_registration_example_uses_safe_annotations() -> None:
    manifest = (EXAMPLE_DIR / "kubernetes-service.yaml").read_text(encoding="utf-8")

    assert "kind: Service" in manifest
    assert "nats-sinks.projectcuillin.dev/durable-success-boundary" in manifest
    assert "sink-commit-before-ack" in manifest
    assert "password" not in manifest.lower()
    assert "token" not in manifest.lower()
    assert "192.168." not in manifest


def test_service_registration_documentation_is_linked() -> None:
    mkdocs = (REPO_ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    operations = (REPO_ROOT / "docs" / "operations.md").read_text(encoding="utf-8")
    kubernetes = (REPO_ROOT / "docs" / "kubernetes.md").read_text(encoding="utf-8")
    service_deployment = (REPO_ROOT / "docs" / "service-deployment.md").read_text(encoding="utf-8")

    assert "Service Registration And Discovery: service-discovery.md" in mkdocs
    assert "(service-discovery.md)" in operations
    assert "(service-discovery.md)" in kubernetes
    assert "(service-discovery.md)" in service_deployment
