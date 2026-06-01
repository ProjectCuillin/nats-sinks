# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

SCRIPT = Path("scripts/run-oracle-label-security-target-check.py")
SECRET_VALUE = "_".join(("SECRET", "SENTINEL", "PASSWORD"))


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ols_target_check", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _valid_env() -> dict[str, str]:
    return {
        "NATS_SINKS_OLS_INTEGRATION": "1",
        "NATS_SINKS_OLS_DSN": "example_low",
        "NATS_SINKS_OLS_USER": "NATS_SINK_RUNTIME",
        "NATS_SINKS_OLS_PASSWORD_ENV": "ORACLE_PASSWORD",
        "ORACLE_PASSWORD": SECRET_VALUE,
        "NATS_SINKS_OLS_TABLE": "NATS_SINKS_OLS_CERT_EVENTS",
        "NATS_SINKS_OLS_ID_COLUMN": "EVENT_ID",
        "NATS_SINKS_OLS_LABEL_COLUMN": "OLS_ROW_LABEL",
        "NATS_SINKS_OLS_PAYLOAD_COLUMN": "PAYLOAD_JSON",
        "NATS_SINKS_OLS_SYNTHETIC_LABEL_VALUE": "SYNTHETIC_UNCLASSIFIED",
    }


def test_ols_target_check_skips_without_gate(capsys) -> None:
    module = _load_script()

    assert module.run([], {}) == 0

    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "skipped"
    assert output["ols_integration_enabled"] is False


def test_ols_target_check_dry_run_validates_without_printing_secret(capsys) -> None:
    module = _load_script()

    assert module.run(["--dry-run"], _valid_env()) == 0

    captured = capsys.readouterr()
    output = json.loads(captured.out)
    assert output["status"] == "configured"
    assert output["write_probe"] is False
    assert SECRET_VALUE not in captured.out
    assert SECRET_VALUE not in captured.err


def test_ols_target_check_rejects_unsafe_identifier_without_secret(capsys) -> None:
    module = _load_script()
    env = _valid_env()
    env["NATS_SINKS_OLS_TABLE"] = "EVENTS;DROP_TABLE"

    assert module.run(["--dry-run"], env) == 2

    captured = capsys.readouterr()
    assert "invalid Oracle identifier" in captured.err
    assert SECRET_VALUE not in captured.out
    assert SECRET_VALUE not in captured.err


def test_ols_target_check_requires_password_environment_value(capsys) -> None:
    module = _load_script()
    env = _valid_env()
    del env["ORACLE_PASSWORD"]

    assert module.run(["--dry-run"], env) == 2

    captured = capsys.readouterr()
    assert "password environment variable ORACLE_PASSWORD is not set" in captured.err
    assert SECRET_VALUE not in captured.out
    assert SECRET_VALUE not in captured.err


def test_ols_target_check_sql_uses_validated_identifiers_and_binds() -> None:
    module = _load_script()
    config = module.load_target_config(_valid_env())
    assert config is not None

    insert_sql, count_sql, delete_sql = module._build_probe_sql(config)

    assert "NATS_SINKS_OLS_CERT_EVENTS" in insert_sql
    assert ":event_id" in insert_sql
    assert ":label_value" in insert_sql
    assert ":payload_json" in insert_sql
    assert ":event_id" in count_sql
    assert ":event_id" in delete_sql
