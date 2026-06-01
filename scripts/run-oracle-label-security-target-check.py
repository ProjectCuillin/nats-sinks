#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0
"""Check an explicitly configured Oracle Label Security test target.

The helper is intentionally local and opt-in.  It does not create Oracle Label
Security policies, users, authorizations, or database objects.  A database
security administrator must prepare a synthetic test table and runtime user
before this script can run a live write probe.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from nats_sinks.core.errors import ConfigurationError
from nats_sinks.oracle.config import OracleSinkConfig
from nats_sinks.oracle.connection import build_oracle_pool_options
from nats_sinks.oracle.sql import validate_identifier

SCHEMA = "nats_sinks.oracle_label_security_target_check.v1"
GATE_ENV = "NATS_SINKS_OLS_INTEGRATION"
DEFAULT_PASSWORD_ENV = "ORACLE_PASSWORD"  # noqa: S105 - this is an environment variable name.
DEFAULT_TABLE = "NATS_SINKS_OLS_CERT_EVENTS"
DEFAULT_ID_COLUMN = "EVENT_ID"
DEFAULT_LABEL_COLUMN = "OLS_ROW_LABEL"
DEFAULT_PAYLOAD_COLUMN = "PAYLOAD_JSON"
DEFAULT_LABEL_VALUE = "SYNTHETIC_UNCLASSIFIED"
EXPECTED_PROBE_COLUMN_COUNT = 3
MAX_SYNTHETIC_LABEL_LENGTH = 256


class OlsTargetCheckError(RuntimeError):
    """Raised when the OLS target check request is invalid or fails safely."""


@dataclass(frozen=True, slots=True)
class OlsTargetConfig:
    """Validated environment-derived configuration for the target check."""

    dsn: str
    user: str
    password_env: str
    table: str
    id_column: str
    label_column: str
    payload_column: str
    label_value: str
    config_dir: str | None
    wallet_location: str | None
    wallet_password_env: str | None
    ssl_server_dn_match: bool | None
    ssl_server_cert_dn: str | None
    tcp_connect_timeout: float | None
    retry_count: int | None
    retry_delay: int | None

    def to_oracle_config(self) -> OracleSinkConfig:
        """Build the shared Oracle config model without logging secrets."""

        return OracleSinkConfig(
            dsn=self.dsn,
            user=self.user,
            password_env=self.password_env,
            config_dir=self.config_dir,
            wallet_location=self.wallet_location,
            wallet_password_env=self.wallet_password_env,
            ssl_server_dn_match=self.ssl_server_dn_match,
            ssl_server_cert_dn=self.ssl_server_cert_dn,
            tcp_connect_timeout=self.tcp_connect_timeout,
            retry_count=self.retry_count,
            retry_delay=self.retry_delay,
            table=self.table,
        )


def _json_result(status: str, *, message: str, write_probe: bool = False) -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "status": status,
        "message": message,
        "ols_integration_enabled": status != "skipped",
        "write_probe": write_probe,
    }


def _required_env(environ: Mapping[str, str], name: str) -> str:
    value = environ.get(name)
    if value is None or not value.strip():
        raise OlsTargetCheckError(f"{name} must be configured when {GATE_ENV}=1")
    return value.strip()


def _optional_env(environ: Mapping[str, str], name: str) -> str | None:
    value = environ.get(name)
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _optional_bool(environ: Mapping[str, str], name: str) -> bool | None:
    value = _optional_env(environ, name)
    if value is None:
        return None
    lowered = value.lower()
    if lowered in {"1", "true", "yes", "on"}:
        return True
    if lowered in {"0", "false", "no", "off"}:
        return False
    raise OlsTargetCheckError(f"{name} must be a boolean value")


def _optional_float(environ: Mapping[str, str], name: str) -> float | None:
    value = _optional_env(environ, name)
    if value is None:
        return None
    try:
        parsed = float(value)
    except ValueError as exc:
        raise OlsTargetCheckError(f"{name} must be a positive number") from exc
    if parsed <= 0:
        raise OlsTargetCheckError(f"{name} must be a positive number")
    return parsed


def _optional_int(environ: Mapping[str, str], name: str) -> int | None:
    value = _optional_env(environ, name)
    if value is None:
        return None
    try:
        parsed = int(value)
    except ValueError as exc:
        raise OlsTargetCheckError(f"{name} must be a non-negative integer") from exc
    if parsed < 0:
        raise OlsTargetCheckError(f"{name} must be a non-negative integer")
    return parsed


def load_target_config(environ: Mapping[str, str] = os.environ) -> OlsTargetConfig | None:
    """Load and validate an OLS target config from environment variables.

    Returning `None` means the integration target is deliberately disabled.
    """

    if environ.get(GATE_ENV) != "1":
        return None

    password_env = environ.get("NATS_SINKS_OLS_PASSWORD_ENV", DEFAULT_PASSWORD_ENV).strip()
    if not password_env:
        raise OlsTargetCheckError("NATS_SINKS_OLS_PASSWORD_ENV must not be empty")
    if password_env not in environ or environ[password_env] == "":
        raise OlsTargetCheckError(f"password environment variable {password_env} is not set")

    wallet_password_env = _optional_env(environ, "NATS_SINKS_OLS_WALLET_PASSWORD_ENV")
    if wallet_password_env is not None and (
        wallet_password_env not in environ or environ[wallet_password_env] == ""
    ):
        raise OlsTargetCheckError(
            f"wallet password environment variable {wallet_password_env} is not set"
        )

    table = validate_identifier(environ.get("NATS_SINKS_OLS_TABLE", DEFAULT_TABLE))
    id_column = validate_identifier(environ.get("NATS_SINKS_OLS_ID_COLUMN", DEFAULT_ID_COLUMN))
    label_column = validate_identifier(
        environ.get("NATS_SINKS_OLS_LABEL_COLUMN", DEFAULT_LABEL_COLUMN)
    )
    payload_column = validate_identifier(
        environ.get("NATS_SINKS_OLS_PAYLOAD_COLUMN", DEFAULT_PAYLOAD_COLUMN)
    )
    if len({id_column, label_column, payload_column}) != EXPECTED_PROBE_COLUMN_COUNT:
        raise OlsTargetCheckError("OLS target probe columns must be distinct")

    label_value = environ.get("NATS_SINKS_OLS_SYNTHETIC_LABEL_VALUE", DEFAULT_LABEL_VALUE).strip()
    if not label_value:
        raise OlsTargetCheckError("NATS_SINKS_OLS_SYNTHETIC_LABEL_VALUE must not be empty")
    if len(label_value) > MAX_SYNTHETIC_LABEL_LENGTH:
        raise OlsTargetCheckError("NATS_SINKS_OLS_SYNTHETIC_LABEL_VALUE is too long")

    return OlsTargetConfig(
        dsn=_required_env(environ, "NATS_SINKS_OLS_DSN"),
        user=_required_env(environ, "NATS_SINKS_OLS_USER"),
        password_env=password_env,
        table=table,
        id_column=id_column,
        label_column=label_column,
        payload_column=payload_column,
        label_value=label_value,
        config_dir=_optional_env(environ, "NATS_SINKS_OLS_CONFIG_DIR"),
        wallet_location=_optional_env(environ, "NATS_SINKS_OLS_WALLET_LOCATION"),
        wallet_password_env=wallet_password_env,
        ssl_server_dn_match=_optional_bool(environ, "NATS_SINKS_OLS_SSL_SERVER_DN_MATCH"),
        ssl_server_cert_dn=_optional_env(environ, "NATS_SINKS_OLS_SSL_SERVER_CERT_DN"),
        tcp_connect_timeout=_optional_float(environ, "NATS_SINKS_OLS_TCP_CONNECT_TIMEOUT"),
        retry_count=_optional_int(environ, "NATS_SINKS_OLS_RETRY_COUNT"),
        retry_delay=_optional_int(environ, "NATS_SINKS_OLS_RETRY_DELAY"),
    )


def _build_probe_sql(config: OlsTargetConfig) -> tuple[str, str, str]:
    insert_sql = (
        f"insert into {config.table} "  # noqa: S608  # nosec B608
        f"({config.id_column}, {config.label_column}, {config.payload_column}) "
        "values (:event_id, :label_value, :payload_json)"
    )
    count_sql = (
        f"select count(*) from {config.table} "  # noqa: S608  # nosec B608
        f"where {config.id_column} = :event_id"
    )
    delete_sql = (
        f"delete from {config.table} "  # noqa: S608  # nosec B608
        f"where {config.id_column} = :event_id"
    )
    return insert_sql, count_sql, delete_sql


def run_write_probe(config: OlsTargetConfig) -> dict[str, Any]:
    """Run a synthetic insert/read/delete probe against a prepared OLS target."""

    try:
        import oracledb  # noqa: PLC0415  # type: ignore[import-not-found]
    except ModuleNotFoundError as exc:  # pragma: no cover - exercised without Oracle client.
        raise OlsTargetCheckError(
            "python-oracledb is required for a live OLS target check"
        ) from exc

    event_id = f"SYN-OLS-PROBE-{secrets.token_hex(12).upper()}"
    payload_json = json.dumps(
        {
            "schema": "nats_sinks.synthetic_ols_probe.v1",
            "synthetic": True,
            "purpose": "oracle-label-security-target-check",
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    insert_sql, count_sql, delete_sql = _build_probe_sql(config)
    pool_options = build_oracle_pool_options(config.to_oracle_config())

    try:
        pool = oracledb.create_pool(**pool_options)
        try:
            with pool.acquire() as connection:
                with connection.cursor() as cursor:
                    binds = {
                        "event_id": event_id,
                        "label_value": config.label_value,
                        "payload_json": payload_json,
                    }
                    cursor.execute(insert_sql, binds)
                    cursor.execute(count_sql, {"event_id": event_id})
                    count_row = cursor.fetchone()
                    if not count_row or int(count_row[0]) != 1:
                        raise OlsTargetCheckError("synthetic OLS probe row was not visible")
                    cursor.execute(delete_sql, {"event_id": event_id})
                connection.commit()
        finally:
            pool.close()
    except OlsTargetCheckError:
        raise
    except Exception as exc:
        raise OlsTargetCheckError(
            "live OLS target probe failed; review local database diagnostics"
        ) from exc

    return _json_result(
        "passed",
        message="live OLS target write probe completed",
        write_probe=True,
    )


def run(argv: list[str] | None = None, environ: Mapping[str, str] = os.environ) -> int:
    parser = argparse.ArgumentParser(
        description="Validate an explicitly configured Oracle Label Security test target."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="validate the OLS target environment without connecting to Oracle Database",
    )
    parser.add_argument(
        "--allow-write-probe",
        action="store_true",
        help="insert, read, and delete one synthetic row in the prepared OLS target",
    )
    args = parser.parse_args(argv)

    try:
        config = load_target_config(environ)
        if config is None:
            sys.stdout.write(
                json.dumps(
                    _json_result(
                        "skipped",
                        message=f"set {GATE_ENV}=1 to enable the OLS target check",
                    ),
                    sort_keys=True,
                )
                + "\n"
            )
            return 0
        if args.dry_run or not args.allow_write_probe:
            sys.stdout.write(
                json.dumps(
                    _json_result(
                        "configured",
                        message=(
                            "OLS target environment is configured; use "
                            "--allow-write-probe for the live synthetic row check"
                        ),
                    ),
                    sort_keys=True,
                )
                + "\n"
            )
            return 0

        sys.stdout.write(json.dumps(run_write_probe(config), sort_keys=True) + "\n")
        return 0
    except (ConfigurationError, OlsTargetCheckError) as exc:
        sys.stderr.write(
            json.dumps(
                _json_result("failed", message=str(exc), write_probe=args.allow_write_probe),
                sort_keys=True,
            )
            + "\n"
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(run())
