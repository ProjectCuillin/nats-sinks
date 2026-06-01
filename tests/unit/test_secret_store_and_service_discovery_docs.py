# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>

"""Documentation guardrails for secret-store and discovery blueprints."""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _read(path: str) -> str:
    return (REPO_ROOT / path).read_text(encoding="utf-8")


def test_secret_store_blueprint_keeps_lookup_out_of_ack_path() -> None:
    doc = _read("docs/secret-store-credential-management.md")

    assert "keep the `nats-sinks` runner free of mandatory secret-store SDKs" in doc
    assert "fail closed" in doc
    assert "early ACK" in doc
    assert "Vault Agent rendered files" in doc
    assert "Dynamic database credentials" in doc
    assert "NATS credentials file or NKEY seed file" in doc


def test_service_discovery_blueprint_preserves_durable_success_boundary() -> None:
    doc = _read("docs/service-discovery.md")

    assert "A catalog entry, DNS result, sidecar route, or healthy service" in doc
    assert "is not a durable sink write" in doc
    assert "The only delivery success boundary is still durable sink success" in doc
    assert "Consul service registration" in doc
    assert "Kubernetes Service DNS" in doc
    assert "Pre-rendered configuration" in doc


def test_defence_use_cases_link_to_secret_store_and_discovery_guidance() -> None:
    link16 = _read("docs/use-cases/defence/link16-j-series-oracle.md")
    logfas = _read("docs/use-cases/defence/logfas-logistics-oracle.md")

    for doc in (link16, logfas):
        assert "../../secret-store-credential-management.md" in doc
        assert "../../service-discovery.md" in doc


def test_security_and_configuration_docs_link_to_new_blueprints() -> None:
    config = _read("docs/configuration.md")
    security = _read("docs/security.md")
    service_deployment = _read("docs/service-deployment.md")

    for doc in (config, security, service_deployment):
        assert "secret-store-credential-management.md" in doc
        assert "service-discovery.md" in doc
