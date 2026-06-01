# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import json
from http import HTTPStatus
from pathlib import Path

from typer.testing import CliRunner

from nats_sinks.console.api import (
    ConsoleApiState,
    api_response_for_path,
    packaged_static_assets_path,
    security_headers,
    static_asset_for_path,
    static_assets_root,
)
from nats_sinks.console.cli import app
from nats_sinks.console.config import (
    CONSOLE_CONFIG_SCHEMA,
    ClassificationBannerConfig,
    ConsoleConfig,
)


def _state(config: ConsoleConfig | None = None) -> ConsoleApiState:
    return ConsoleApiState(
        config=config or ConsoleConfig(schema=CONSOLE_CONFIG_SCHEMA),
        config_path=Path("console.json"),
        started_at_epoch_seconds=0,
    )


def test_health_endpoint_is_read_only_and_does_not_expose_delivery_controls() -> None:
    status, payload = api_response_for_path(_state(), "/api/v1/healthz")

    assert status is HTTPStatus.OK
    assert payload["schema"] == "nats_sinks.console.health.v1"
    assert payload["status"] == "ok"
    assert payload["read_only"] is True
    assert payload["delivery_controls_enabled"] is False


def test_bootstrap_endpoint_reports_local_loopback_and_pending_auth_slice() -> None:
    status, payload = api_response_for_path(_state(), "/api/v1/bootstrap?ignored=true")

    assert status is HTTPStatus.OK
    assert payload["schema"] == "nats_sinks.console.bootstrap.v1"
    assert payload["api_prefix"] == "/api/v1"
    assert payload["bind"] == {"host": "127.0.0.1", "port": 8765, "loopback_only": True}
    assert payload["authentication"] == {
        "required": True,
        "implemented": False,
    }
    assert payload["delivery_controls_enabled"] is False


def test_classification_endpoint_uses_configured_safe_banner() -> None:
    config = ConsoleConfig(
        schema=CONSOLE_CONFIG_SCHEMA,
        classification=ClassificationBannerConfig(
            label="LOCAL TEST",
            short_label="LT",
            environment_name="DEV",
            system_name="nats-sinks",
        ),
    )

    status, payload = api_response_for_path(_state(config), "/api/v1/classification")

    assert status is HTTPStatus.OK
    assert payload["configured"] is True
    assert payload["banner"]["label"] == "LOCAL TEST"
    assert payload["banner"]["short_label"] == "LT"


def test_unknown_endpoint_returns_sanitized_not_found() -> None:
    status, payload = api_response_for_path(_state(), "/api/v1/unknown")

    assert status is HTTPStatus.NOT_FOUND
    assert payload == {
        "schema": "nats_sinks.console.error.v1",
        "error": "not_found",
        "message": "Console API endpoint not found.",
    }


def test_static_asset_resolution_serves_spa_without_touching_api(tmp_path: Path) -> None:
    static_root = tmp_path / "dist"
    static_root.mkdir()
    (static_root / "index.html").write_text("<main>console</main>", encoding="utf-8")
    assets = static_root / "assets"
    assets.mkdir()
    script = assets / "index.js"
    script.write_text("console.log('local')", encoding="utf-8")
    config = ConsoleConfig(schema=CONSOLE_CONFIG_SCHEMA, static_assets_path=static_root)

    assert static_asset_for_path(config, "/") == static_root.resolve() / "index.html"
    assert static_asset_for_path(config, "/assets/index.js") == script.resolve()
    assert static_asset_for_path(config, "/flows") == static_root.resolve() / "index.html"
    assert static_asset_for_path(config, "/api/v1/healthz") is None
    assert static_asset_for_path(config, "/assets/../index.js") is None
    assert static_asset_for_path(config, "/missing.js") is None


def test_packaged_static_assets_are_available_without_local_frontend_build() -> None:
    config = ConsoleConfig(schema=CONSOLE_CONFIG_SCHEMA)
    packaged = packaged_static_assets_path()

    assert packaged is not None
    assert static_assets_root(config) == packaged
    assert static_asset_for_path(config, "/") == packaged / "index.html"
    assert static_asset_for_path(config, "/flows") == packaged / "index.html"
    assert static_asset_for_path(config, "/api/v1/healthz") is None


def test_configured_static_assets_override_packaged_bundle(tmp_path: Path) -> None:
    static_root = tmp_path / "dist"
    static_root.mkdir()
    (static_root / "index.html").write_text("<main>custom console</main>", encoding="utf-8")
    config = ConsoleConfig(schema=CONSOLE_CONFIG_SCHEMA, static_assets_path=static_root)

    assert static_assets_root(config) == static_root
    assert static_asset_for_path(config, "/") == static_root.resolve() / "index.html"


def test_state_changing_method_is_blocked_in_backend_skeleton() -> None:
    status, payload = api_response_for_path(_state(), "/api/v1/healthz", method="POST")

    assert status is HTTPStatus.METHOD_NOT_ALLOWED
    assert payload["error"] == "method_not_allowed"
    assert "read-only" in payload["message"]


def test_security_headers_are_strict_for_local_api() -> None:
    headers = security_headers()

    assert headers["Cache-Control"] == "no-store"
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    assert "object-src 'none'" in headers["Content-Security-Policy"]


def test_check_config_cli_validates_console_config(tmp_path: Path) -> None:
    path = tmp_path / "console.json"
    path.write_text(json.dumps({"schema": CONSOLE_CONFIG_SCHEMA}), encoding="utf-8")

    result = CliRunner().invoke(app, ["check-config", "--config", str(path)])

    assert result.exit_code == 0, result.output
    assert "Console config OK" in result.output
    assert "bind=127.0.0.1:8765" in result.output


def test_disabled_console_config_refuses_serve_before_binding(tmp_path: Path) -> None:
    path = tmp_path / "console.json"
    path.write_text(
        json.dumps({"schema": CONSOLE_CONFIG_SCHEMA, "enabled": False}),
        encoding="utf-8",
    )

    result = CliRunner().invoke(app, ["serve", "--config", str(path)])

    assert result.exit_code == 2
    assert "console is disabled" in result.output
