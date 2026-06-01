# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>

"""Tests for offline rendered service-discovery config validation."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from typer.testing import CliRunner

from nats_sinks.cli.main import app


def _write_file_sink_config(path: Path) -> None:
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
                "sink": {
                    "type": "file",
                    "directory": str(path.parent / "events"),
                    "fsync": False,
                },
            }
        ),
        encoding="utf-8",
    )


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_metadata(path: Path, *, config_path: Path, **overrides: object) -> None:
    metadata = {
        "schema": "nats_sinks.rendered_config_review.v1",
        "renderer": "consul-template",
        "rendered_at": "2026-06-01T10:00:00Z",
        "discovery_mode": "pre-rendered",
        "service_registry": "consul",
        "review_status": "reviewed",
        "change_control": "review-424",
        "owner": "platform-team",
        "config_sha256": _sha256(config_path),
        "notes": ["offline review only"],
    }
    metadata.update(overrides)
    path.write_text(json.dumps(metadata), encoding="utf-8")


def test_validate_rendered_config_accepts_config_without_metadata(tmp_path: Path) -> None:
    config = tmp_path / "config.json"
    _write_file_sink_config(config)

    result = CliRunner().invoke(app, ["validate-rendered-config", str(config)])

    assert result.exit_code == 0
    assert "Rendered configuration is valid." in result.output
    assert "Active sink: file" in result.output
    assert "Rendered metadata: not provided" in result.output
    assert "NATS_TOKEN" not in result.output


def test_validate_rendered_config_accepts_matching_metadata(tmp_path: Path) -> None:
    config = tmp_path / "config.json"
    metadata = tmp_path / "rendered-config.metadata.json"
    _write_file_sink_config(config)
    _write_metadata(metadata, config_path=config)

    result = CliRunner().invoke(
        app,
        ["validate-rendered-config", str(config), "--metadata", str(metadata)],
    )

    assert result.exit_code == 0
    assert "Rendered metadata: valid" in result.output
    assert "Renderer: consul-template" in result.output
    assert "Config digest: matched" in result.output
    assert _sha256(config) not in result.output


def test_validate_rendered_config_json_output_is_public_safe(tmp_path: Path) -> None:
    config = tmp_path / "config.json"
    metadata = tmp_path / "rendered-config.metadata.json"
    _write_file_sink_config(config)
    _write_metadata(metadata, config_path=config)

    result = CliRunner().invoke(
        app,
        [
            "validate-rendered-config",
            str(config),
            "--metadata",
            str(metadata),
            "--format",
            "json",
        ],
    )

    assert result.exit_code == 0
    report = json.loads(result.output)
    assert report["metadata_present"] is True
    assert report["metadata"]["config_sha256_matches"] is True
    assert report["active_sink"] == "file"
    assert "NATS_TOKEN" not in result.output
    assert str(tmp_path) not in result.output


def test_validate_rendered_config_requires_metadata_when_requested(tmp_path: Path) -> None:
    config = tmp_path / "config.json"
    _write_file_sink_config(config)

    result = CliRunner().invoke(
        app,
        ["validate-rendered-config", str(config), "--require-metadata"],
    )

    assert result.exit_code == 2
    assert "metadata is required" in result.output


def test_validate_rendered_config_rejects_metadata_missing_required_fields(
    tmp_path: Path,
) -> None:
    config = tmp_path / "config.json"
    metadata = tmp_path / "rendered-config.metadata.json"
    _write_file_sink_config(config)
    metadata.write_text(
        json.dumps(
            {
                "schema": "nats_sinks.rendered_config_review.v1",
                "rendered_at": "2026-06-01T10:00:00Z",
                "discovery_mode": "pre-rendered",
                "config_sha256": _sha256(config),
            }
        ),
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        app,
        ["validate-rendered-config", str(config), "--metadata", str(metadata)],
    )

    assert result.exit_code == 2
    assert "renderer" in result.output


def test_validate_rendered_config_rejects_secret_looking_metadata(tmp_path: Path) -> None:
    config = tmp_path / "config.json"
    metadata = tmp_path / "rendered-config.metadata.json"
    _write_file_sink_config(config)
    _write_metadata(metadata, config_path=config, notes=["contains token value"])

    result = CliRunner().invoke(
        app,
        ["validate-rendered-config", str(config), "--metadata", str(metadata)],
    )

    assert result.exit_code == 2
    assert "secret-looking" in result.output


def test_validate_rendered_config_rejects_endpoint_metadata(tmp_path: Path) -> None:
    config = tmp_path / "config.json"
    metadata = tmp_path / "rendered-config.metadata.json"
    _write_file_sink_config(config)
    _write_metadata(metadata, config_path=config, change_control="https://service.local/review")

    result = CliRunner().invoke(
        app,
        ["validate-rendered-config", str(config), "--metadata", str(metadata)],
    )

    assert result.exit_code == 2
    assert "locator" in result.output


def test_validate_rendered_config_rejects_digest_mismatch(tmp_path: Path) -> None:
    config = tmp_path / "config.json"
    metadata = tmp_path / "rendered-config.metadata.json"
    _write_file_sink_config(config)
    _write_metadata(metadata, config_path=config, config_sha256="0" * 64)

    result = CliRunner().invoke(
        app,
        ["validate-rendered-config", str(config), "--metadata", str(metadata)],
    )

    assert result.exit_code == 2
    assert "does not match" in result.output


def test_validate_rendered_config_reuses_normal_config_validation(tmp_path: Path) -> None:
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps(
            {
                "nats": {
                    "url": "nats://localhost:4222",
                    "stream": "ORDERS",
                    "consumer": "file-orders-sink",
                    "subject": "orders.*",
                },
                "sink": {"type": "file"},
            }
        ),
        encoding="utf-8",
    )

    result = CliRunner().invoke(app, ["validate-rendered-config", str(config)])

    assert result.exit_code == 2
    assert "Configuration error:" in result.output
