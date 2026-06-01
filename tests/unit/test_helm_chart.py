# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>

"""Tests for the first-party Helm chart assets."""

from __future__ import annotations

import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CHART_DIR = REPO_ROOT / "charts" / "nats-sinks"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_helm_chart_file_set_is_present() -> None:
    expected = {
        "Chart.yaml",
        "values.yaml",
        "values.schema.json",
        ".helmignore",
        "templates/_helpers.tpl",
        "templates/serviceaccount.yaml",
        "templates/configmap.yaml",
        "templates/deployment.yaml",
        "templates/networkpolicy.yaml",
    }
    actual = {str(path.relative_to(CHART_DIR)) for path in CHART_DIR.rglob("*") if path.is_file()}

    assert expected <= actual


def test_helm_values_schema_bounds_sensitive_configuration() -> None:
    schema = json.loads((CHART_DIR / "values.schema.json").read_text(encoding="utf-8"))
    worker = schema["properties"]["worker"]
    secret_env = worker["properties"]["secretEnv"]["items"]["properties"]

    assert schema["properties"]["replicaCount"]["minimum"] == 1
    assert schema["properties"]["replicaCount"]["maximum"] == 20
    assert worker["properties"]["configJson"]["maxLength"] == 131072
    assert secret_env["name"]["pattern"] == "^[A-Z][A-Z0-9_]{0,79}$"
    assert "secretName" in secret_env
    assert "secretKey" in secret_env


def test_helm_chart_defaults_keep_secure_worker_posture() -> None:
    values = _read(CHART_DIR / "values.yaml")
    deployment = _read(CHART_DIR / "templates" / "deployment.yaml")
    service_account = _read(CHART_DIR / "templates" / "serviceaccount.yaml")

    assert "runAsNonRoot: true" in values
    assert "readOnlyRootFilesystem: true" in values
    assert "allowPrivilegeEscalation: false" in values
    assert "- ALL" in values
    assert "terminationGracePeriodSeconds: 90" in values
    assert "ack_policy" in values
    assert "after_sink_commit" in values
    assert "automountServiceAccountToken" in service_account
    assert "nats-sink\n" in deployment
    assert "nats-sink\n                - validate" in deployment


def test_helm_chart_does_not_embed_secret_values() -> None:
    combined = "\n".join(_read(path) for path in CHART_DIR.rglob("*") if path.is_file())

    assert "REPLACE_IN_PRODUCTION" not in combined
    assert "BEGIN PRIVATE KEY" not in combined
    assert "ghp_" not in combined
    assert "github_pat" not in combined
    lowered = combined.lower()
    assert "password:" not in lowered
    assert "bearer:" not in lowered
    assert "api_key:" not in lowered


def test_helm_documentation_is_linked() -> None:
    mkdocs = _read(REPO_ROOT / "mkdocs.yml")
    operations = _read(REPO_ROOT / "docs" / "operations.md")
    kubernetes = _read(REPO_ROOT / "docs" / "kubernetes.md")
    readme = _read(REPO_ROOT / "README.md")

    assert "Helm Chart: helm.md" in mkdocs
    assert "(helm.md)" in operations
    assert "(helm.md)" in kubernetes
    assert "https://nats-sinks.readthedocs.io/en/latest/helm/" in readme
