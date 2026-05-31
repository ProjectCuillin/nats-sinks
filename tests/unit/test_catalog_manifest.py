# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from nats_sinks.cli.main import app
from nats_sinks.core.catalog_manifest import CATALOG_MANIFEST_SCHEMA, build_catalog_manifest
from nats_sinks.core.config import load_config


def _config_file(tmp_path: Path) -> Path:
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "nats": {
                    "url": "nats://localhost:4222",
                    "stream": "ORDERS",
                    "consumer": "file-orders-sink",
                    "subject": "orders.*",
                    "token_env": "NATS_TOKEN",
                },
                "message_metadata": {
                    "priority": {"default": "normal"},
                    "classification": {"default": "internal"},
                    "labels": {"default": ["catalogue", "audit"]},
                },
                "mission_metadata": {
                    "enabled": True,
                    "allowed_profiles": ["nats-sinks.data-quality.v1"],
                    "default": {
                        "profile": "nats-sinks.data-quality.v1",
                        "confidence": 0.9,
                        "quality_source": "unit-test",
                        "schema_profile": "orders-event",
                        "schema_version": "1",
                        "retention_category": "audit",
                    },
                },
                "sink": {
                    "type": "file",
                    "directory": str(tmp_path / "events"),
                    "fsync": False,
                },
            }
        ),
        encoding="utf-8",
    )
    return path


def test_catalog_manifest_exports_redacted_config(tmp_path: Path) -> None:
    config = load_config(_config_file(tmp_path))

    manifest = build_catalog_manifest(config, dataset_name="orders-dataset")

    assert manifest["schema"] == CATALOG_MANIFEST_SCHEMA
    assert manifest["dataset"]["name"] == "orders-dataset"
    assert manifest["dataset"]["stream"] == "ORDERS"
    assert manifest["sinks"]["active"] == "file"
    assert manifest["metadata"]["mission_metadata_allowed_profiles"] == [
        "nats-sinks.data-quality.v1"
    ]
    assert manifest["governance"]["retention_category"] == "audit"
    assert manifest["redacted_config"]["nats"]["token_env"] == "*" * 8
    assert "order_id" not in json.dumps(manifest).lower()


def test_catalogue_manifest_cli_prints_json(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        app,
        [
            "export-catalogue-manifest",
            str(_config_file(tmp_path)),
            "--dataset-name",
            "orders-dataset",
        ],
    )

    assert result.exit_code == 0
    manifest = json.loads(result.output)
    assert manifest["dataset"]["name"] == "orders-dataset"
    assert manifest["redacted_config"]["nats"]["token_env"] == "*" * 8


def test_catalogue_manifest_cli_refuses_overwrite_without_flag(tmp_path: Path) -> None:
    output = tmp_path / "manifest.json"
    output.write_text("existing\n", encoding="utf-8")

    result = CliRunner().invoke(
        app,
        ["export-catalogue-manifest", str(_config_file(tmp_path)), "--output", str(output)],
    )

    assert result.exit_code == 2
    assert output.read_text(encoding="utf-8") == "existing\n"
