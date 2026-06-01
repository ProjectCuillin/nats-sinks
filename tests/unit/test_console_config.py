# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

from nats_sinks.console.config import (
    CLASSIFICATION_NOT_CONFIGURED_LABEL,
    CONSOLE_CONFIG_SCHEMA,
    ClassificationBannerConfig,
    ConsoleConfig,
    classification_banner_or_default,
    load_console_config,
)
from nats_sinks.core.errors import ConfigurationError

NON_LOOPBACK_BIND = "0.0.0.0"  # noqa: S104 - deliberate unsafe bind value for validation tests.


def _write_config(tmp_path: Path, payload: dict[str, object]) -> Path:
    path = tmp_path / "console.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_console_config_defaults_to_loopback_and_safe_classification(tmp_path: Path) -> None:
    config = load_console_config(_write_config(tmp_path, {"schema": CONSOLE_CONFIG_SCHEMA}))

    assert config.enabled is True
    assert config.bind_host == "127.0.0.1"
    assert config.port == 8765
    assert classification_banner_or_default(config).label == CLASSIFICATION_NOT_CONFIGURED_LABEL


def test_console_config_accepts_explicit_classification_banner(tmp_path: Path) -> None:
    path = _write_config(
        tmp_path,
        {
            "schema": CONSOLE_CONFIG_SCHEMA,
            "classification": {
                "label": "LOCAL TEST",
                "short_label": "LT",
                "environment_name": "DEV",
                "system_name": "nats-sinks",
                "foreground_color": "#FFFFFF",
                "background_color": "#112233",
                "border_color": "#445566",
            },
        },
    )

    config = load_console_config(path)

    banner = classification_banner_or_default(config)
    assert banner.label == "LOCAL TEST"
    assert banner.foreground_color == "#ffffff"
    assert banner.background_color == "#112233"


def test_console_config_rejects_non_loopback_bind_without_explicit_opt_in(
    tmp_path: Path,
) -> None:
    path = _write_config(
        tmp_path,
        {"schema": CONSOLE_CONFIG_SCHEMA, "bind_host": NON_LOOPBACK_BIND},
    )

    with pytest.raises(ConfigurationError, match="bind_host must be loopback"):
        load_console_config(path)


def test_console_config_accepts_non_loopback_only_with_explicit_opt_in(
    tmp_path: Path,
) -> None:
    path = _write_config(
        tmp_path,
        {
            "schema": CONSOLE_CONFIG_SCHEMA,
            "bind_host": NON_LOOPBACK_BIND,
            "allow_non_loopback_bind": True,
        },
    )

    config = load_console_config(path)

    assert config.bind_host == NON_LOOPBACK_BIND
    assert config.allow_non_loopback_bind is True


def test_console_config_rejects_duplicate_keys(tmp_path: Path) -> None:
    path = tmp_path / "console.json"
    path.write_text(
        '{"schema":"nats_sinks.console.config.v1","schema":"duplicate"}',
        encoding="utf-8",
    )

    with pytest.raises(ConfigurationError, match="duplicate JSON object key"):
        load_console_config(path)


def test_console_config_rejects_invalid_classification_color() -> None:
    with pytest.raises(ValueError, match="#RRGGBB"):
        ClassificationBannerConfig(label="LOCAL", background_color="red")


def test_main_worker_cli_import_does_not_import_console_api() -> None:
    saved: dict[str, ModuleType] = {}
    for module_name in (
        "nats_sinks.cli.main",
        "nats_sinks.console",
        "nats_sinks.console.api",
        "nats_sinks.console.cli",
    ):
        module = sys.modules.pop(module_name, None)
        if module is not None:
            saved[module_name] = module
    try:
        importlib.import_module("nats_sinks.cli.main")
        assert "nats_sinks.console.api" not in sys.modules
        assert "nats_sinks.console.cli" not in sys.modules
    finally:
        for module_name in (
            "nats_sinks.cli.main",
            "nats_sinks.console",
            "nats_sinks.console.api",
            "nats_sinks.console.cli",
        ):
            sys.modules.pop(module_name, None)
        sys.modules.update(saved)


def test_console_config_model_rejects_control_characters() -> None:
    with pytest.raises(ValueError, match="control characters"):
        ConsoleConfig(schema=CONSOLE_CONFIG_SCHEMA, bind_host="127.0.0.1\n")
