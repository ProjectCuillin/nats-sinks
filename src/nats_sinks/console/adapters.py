# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""Read-only data adapters for the optional local admin console.

The adapters in this module read local, documented artifacts such as the
metrics snapshot and JSON runtime configuration. They do not connect to NATS,
do not open destination sinks, do not call ``sink.write_batch``, and never
influence ACK, NAK, retry, replay, or DLQ behavior.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast

from nats_sinks.console.config import ConsoleConfig, classification_banner_or_default
from nats_sinks.core.config import (
    AppConfig,
    load_config,
    load_json,
    redact_mapping,
    redacted_config,
)
from nats_sinks.core.errors import ConfigurationError
from nats_sinks.core.metrics import MetricNames, load_metrics_snapshot, metric_rows_from_snapshot

ConsoleDataStatus = Literal["ok", "stale", "unconfigured", "unavailable", "invalid"]
MAX_CONSOLE_ROWS = 1_000
MAX_CONSOLE_ALERTS = 100
MAX_REPORT_SECTION_ROWS = 250
SUBJECT_REDACTION = "<redacted subject>"
DESTINATION_REDACTION = "<redacted destination>"
CONSOLE_METRIC_HISTORY_SCHEMA = "nats_sinks.console.metric_history.v1"

SUBJECT_KEYS = {
    "subject",
    "subjects",
    "subject_filter",
    "subject_filters",
    "filter_subject",
    "filter_subjects",
    "dlq_subject",
}
DESTINATION_KEYS = {
    "directory",
    "dsn",
    "endpoint",
    "endpoint_url",
    "url",
    "bucket",
    "namespace",
    "table",
    "wallet_location",
}


@dataclass(frozen=True)
class ConfigAdapterResult:
    """Redacted active configuration view."""

    status: ConsoleDataStatus
    payload: dict[str, Any] | None
    fingerprint: str | None = None
    redacted_fingerprint: str | None = None
    source_path_name: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class MetricsAdapterResult:
    """Validated current metrics snapshot view."""

    status: ConsoleDataStatus
    generated_at_epoch_seconds: float | None
    age_seconds: float | None
    rows: tuple[dict[str, Any], ...]
    error: str | None = None


def now_epoch_seconds() -> float:
    """Return current epoch seconds for adapters that need freshness checks."""

    return time.time()


def console_safe_redact(value: Any) -> Any:
    """Redact secrets, raw subjects, and sensitive destination identity for the UI."""

    redacted = redact_mapping(value)
    return _redact_console_metadata(redacted)


def active_config_view(config: ConsoleConfig) -> ConfigAdapterResult:
    """Load the configured nats-sinks runtime config and return a UI-safe view."""

    source = config.active_nats_sinks_config_path
    if source is None:
        return ConfigAdapterResult(status="unconfigured", payload=None)
    try:
        raw = load_json(source)
        loaded = load_config(source)
    except (ConfigurationError, ValueError, OSError) as exc:
        return ConfigAdapterResult(
            status="invalid",
            payload=None,
            source_path_name=source.name,
            error=_safe_error(exc),
        )
    raw_fingerprint = _stable_fingerprint(raw)
    redacted = console_safe_redact(redacted_config(loaded))
    return ConfigAdapterResult(
        status="ok",
        payload=cast("dict[str, Any]", redacted),
        fingerprint=raw_fingerprint,
        redacted_fingerprint=_stable_fingerprint(redacted),
        source_path_name=source.name,
    )


def current_metrics_view(
    config: ConsoleConfig,
    *,
    now: float | None = None,
) -> MetricsAdapterResult:
    """Load the current metrics snapshot and classify its freshness."""

    source = config.metrics_snapshot_path
    if source is None:
        return MetricsAdapterResult(
            status="unconfigured",
            generated_at_epoch_seconds=None,
            age_seconds=None,
            rows=(),
        )
    if not source.exists():
        return MetricsAdapterResult(
            status="unavailable",
            generated_at_epoch_seconds=None,
            age_seconds=None,
            rows=(),
            error="metrics snapshot is not available",
        )
    try:
        snapshot = load_metrics_snapshot(source)
        generated = _finite_number(
            snapshot.get("generated_at_epoch_seconds"),
            field="generated_at_epoch_seconds",
        )
        current_time = now_epoch_seconds() if now is None else now
        age = max(0.0, current_time - generated)
        rows = tuple(_metric_row_dict(row) for row in metric_rows_from_snapshot(snapshot))[
            :MAX_CONSOLE_ROWS
        ]
    except (ValueError, OSError) as exc:
        return MetricsAdapterResult(
            status="invalid",
            generated_at_epoch_seconds=None,
            age_seconds=None,
            rows=(),
            error=_safe_error(exc),
        )
    return MetricsAdapterResult(
        status="stale" if age > config.metrics_stale_after_seconds else "ok",
        generated_at_epoch_seconds=generated,
        age_seconds=age,
        rows=rows,
    )


def record_metric_history(
    config: ConsoleConfig,
    metrics: MetricsAdapterResult,
    *,
    now: float | None = None,
) -> None:
    """Record bounded metric history for charting when safe rows are available."""

    if not metrics.rows:
        return
    recorded_at = now_epoch_seconds() if now is None else now
    cutoff = recorded_at - config.metrics_history_retention_seconds
    _initialize_metric_history(config.database_path)
    with _connect(config.database_path) as connection:
        connection.execute("delete from metric_history where recorded_at < ?", (cutoff,))
        connection.executemany(
            """
            insert into metric_history (recorded_at, metric_name, kind, value)
            values (?, ?, ?, ?)
            """,
            (
                (
                    recorded_at,
                    str(row["name"]),
                    str(row["kind"]),
                    float(row["value"]),
                )
                for row in metrics.rows[:MAX_CONSOLE_ROWS]
            ),
        )


def metric_history_view(config: ConsoleConfig, *, limit: int = 500) -> dict[str, Any]:
    """Return bounded metric history rows from the console database."""

    _initialize_metric_history(config.database_path)
    bounded_limit = min(max(limit, 1), MAX_CONSOLE_ROWS)
    with _connect(config.database_path) as connection:
        rows = connection.execute(
            """
            select recorded_at, metric_name, kind, value
            from metric_history
            order by id desc
            limit ?
            """,
            (bounded_limit,),
        ).fetchall()
    return {
        "schema": CONSOLE_METRIC_HISTORY_SCHEMA,
        "rows": [
            {
                "recorded_at_epoch_seconds": float(row["recorded_at"]),
                "name": str(row["metric_name"]),
                "kind": str(row["kind"]),
                "value": float(row["value"]),
            }
            for row in rows
        ],
    }


def metrics_descriptions_view() -> dict[str, Any]:
    """Return descriptions for metrics currently known through the snapshot rows."""

    current_names = (
        MetricNames.MESSAGES_FETCHED_TOTAL,
        MetricNames.MESSAGES_PREPARED_TOTAL,
        MetricNames.MESSAGES_WRITTEN_TOTAL,
        MetricNames.MESSAGES_ACKED_TOTAL,
        MetricNames.MESSAGES_NACKED_TOTAL,
        MetricNames.MESSAGES_FAILED_TOTAL,
        MetricNames.MESSAGES_DLQ_TOTAL,
        MetricNames.SINK_BATCH_WRITE_SECONDS,
        MetricNames.SINK_WRITE_ERRORS_TOTAL,
        MetricNames.DLQ_PUBLISH_ERRORS_TOTAL,
        MetricNames.ACK_ERRORS_TOTAL,
        MetricNames.LAST_SINK_SUCCESS_EPOCH_SECONDS,
    )
    return {
        "schema": "nats_sinks.console.metrics_descriptions.v1",
        "metrics": [
            {
                "name": name,
                "description": _METRIC_DESCRIPTIONS.get(name, ""),
            }
            for name in current_names
        ],
    }


def sink_inventory_view(config: ConsoleConfig) -> dict[str, Any]:
    """Return a UI-safe inventory of configured sinks."""

    result = _load_app_config(config)
    if isinstance(result, ConfigAdapterResult):
        return {
            "schema": "nats_sinks.console.sinks.v1",
            "status": result.status,
            "sinks": [],
            "error": result.error,
        }
    sinks = _configured_sinks(result)
    route_usage = _route_usage_by_sink(result)
    return {
        "schema": "nats_sinks.console.sinks.v1",
        "status": "ok",
        "sinks": [
            {
                "name": name,
                "type": sink.type,
                "enabled": True,
                "route_usage": sorted(route_usage.get(name, set())),
                "durable_success_boundary": _durable_boundary_for_sink(sink.type),
                "idempotency": _idempotency_summary(sink),
                "destination": DESTINATION_REDACTION,
            }
            for name, sink in sorted(sinks.items())
        ],
    }


def flow_graph_view(config: ConsoleConfig) -> dict[str, Any]:
    """Return deterministic logical flow graph data for the console UI."""

    result = _load_app_config(config)
    if isinstance(result, ConfigAdapterResult):
        return {
            "schema": "nats_sinks.console.flow_graph.v1",
            "status": result.status,
            "nodes": [],
            "edges": [],
            "error": result.error,
        }
    metrics = current_metrics_view(config)
    statuses = _flow_statuses(metrics)
    nodes: list[dict[str, Any]] = [
        _node("nats", "NATS connection", "source", statuses["source"]),
        _node("stream", "JetStream stream", "stream", statuses["source"]),
        _node("consumer", "Durable consumer", "consumer", statuses["source"]),
        _node("runner", "JetStreamSinkRunner", "runner", statuses["runner"]),
        _node("envelope", "NatsEnvelope", "stage", statuses["runner"]),
        _node("policy", "Policy gates", "stage", statuses["policy"]),
    ]
    edges: list[dict[str, str]] = [
        _edge("nats", "stream"),
        _edge("stream", "consumer"),
        _edge("consumer", "runner"),
        _edge("runner", "envelope"),
        _edge("envelope", "policy"),
    ]
    previous = "policy"
    for name, sink in sorted(_configured_sinks(result).items()):
        node_id = f"sink:{name}"
        nodes.append(_node(node_id, name, f"sink:{sink.type}", statuses["sink"]))
        edges.append(_edge(previous, node_id))
        previous = node_id
    if result.dead_letter.enabled:
        nodes.append(_node("dlq", "Dead-letter path", "dlq", statuses["dlq"]))
        edges.append(_edge("runner", "dlq"))
    if result.metrics.snapshot_file:
        nodes.append(_node("metrics", "Metrics snapshot", "observability", statuses["metrics"]))
        edges.append(_edge("runner", "metrics"))
    return {
        "schema": "nats_sinks.console.flow_graph.v1",
        "status": "ok",
        "mode": "logical",
        "metrics_status": metrics.status,
        "nodes": nodes,
        "edges": edges,
        "raw_subjects_visible": False,
    }


def _flow_statuses(metrics: MetricsAdapterResult) -> dict[str, str]:
    """Map safe aggregate metrics to graph node status labels."""

    if metrics.status == "ok":
        base = "healthy"
    elif metrics.status == "stale":
        base = "stale"
    elif metrics.status in {"unconfigured", "unavailable"}:
        base = "unknown"
    else:
        base = "warning"
    row_values = {str(row["name"]): float(row["value"]) for row in metrics.rows}
    failure_count = row_values.get(MetricNames.MESSAGES_FAILED_TOTAL, 0.0)
    dlq_count = row_values.get(MetricNames.MESSAGES_DLQ_TOTAL, 0.0)
    sink_errors = row_values.get(MetricNames.SINK_WRITE_ERRORS_TOTAL, 0.0)
    ack_errors = row_values.get(MetricNames.ACK_ERRORS_TOTAL, 0.0)
    policy_rejections = row_values.get(MetricNames.POLICY_MESSAGES_REJECTED_TOTAL, 0.0)
    return {
        "source": base,
        "runner": "warning" if failure_count > 0 or ack_errors > 0 else base,
        "policy": "warning" if policy_rejections > 0 else base,
        "sink": "warning" if sink_errors > 0 else base,
        "dlq": "warning" if dlq_count > 0 else base,
        "metrics": base,
    }


def alerts_view(
    config: ConsoleConfig,
    *,
    now: float | None = None,
) -> dict[str, Any]:
    """Derive local console alerts from safe observable adapter states."""

    current = current_metrics_view(config, now=now)
    alerts: list[dict[str, Any]] = []
    if current.status in {"unconfigured", "unavailable", "invalid", "stale"}:
        alerts.append(
            {
                "id": f"metrics-{current.status}",
                "severity": "warning" if current.status == "stale" else "info",
                "title": f"Metrics snapshot {current.status}",
                "reason": current.error or f"metrics snapshot state is {current.status}",
                "source": "metrics",
                "status": "open",
            }
        )
    row_values = {str(row["name"]): float(row["value"]) for row in current.rows}
    for metric_name, title in (
        (MetricNames.MESSAGES_DLQ_TOTAL, "DLQ count is non-zero"),
        (MetricNames.MESSAGES_FAILED_TOTAL, "Message failure count is non-zero"),
        (MetricNames.SINK_WRITE_ERRORS_TOTAL, "Sink write errors are non-zero"),
        (MetricNames.ACK_ERRORS_TOTAL, "ACK errors are non-zero"),
    ):
        if row_values.get(metric_name, 0.0) > 0:
            alerts.append(
                {
                    "id": f"metric-{metric_name}",
                    "severity": "warning",
                    "title": title,
                    "reason": "safe aggregate metric is above zero",
                    "source": "metrics",
                    "status": "open",
                }
            )
    return {
        "schema": "nats_sinks.console.alerts.v1",
        "alerts": alerts[:MAX_CONSOLE_ALERTS],
    }


def dlq_summary_view(
    config: ConsoleConfig,
    *,
    now: float | None = None,
) -> dict[str, Any]:
    """Return a safe DLQ summary from aggregate metrics only."""

    current = current_metrics_view(config, now=now)
    row_values = {str(row["name"]): float(row["value"]) for row in current.rows}
    return {
        "schema": "nats_sinks.console.dlq_summary.v1",
        "status": current.status,
        "messages_dlq_total": row_values.get(MetricNames.MESSAGES_DLQ_TOTAL, 0.0),
        "dlq_publish_errors_total": row_values.get(MetricNames.DLQ_PUBLISH_ERRORS_TOTAL, 0.0),
        "payloads_visible": False,
        "replay_supported": False,
    }


def observability_policy_view(config: ConsoleConfig) -> dict[str, Any]:
    """Return a conservative observability policy summary for phase 1."""

    result = _load_app_config(config)
    if isinstance(result, ConfigAdapterResult):
        return {
            "schema": "nats_sinks.console.observability_policy.v1",
            "status": result.status,
            "external_export_enabled": False,
            "raw_subjects_visible": False,
            "warnings": [],
            "error": result.error,
        }
    warnings: list[str] = []
    if result.metrics.snapshot_file:
        warnings.append("Local metrics snapshot is enabled.")
    return {
        "schema": "nats_sinks.console.observability_policy.v1",
        "status": "ok",
        "external_export_enabled": False,
        "raw_subjects_visible": False,
        "subject_aware_metrics_enabled": False,
        "warnings": warnings,
    }


def operational_snapshot_report(
    config: ConsoleConfig,
    *,
    now: float | None = None,
) -> dict[str, Any]:
    """Build a redacted local operational snapshot report."""

    generated = int(now_epoch_seconds() if now is None else now)
    banner = classification_banner_or_default(config).model_dump(mode="json")
    metrics = current_metrics_view(config, now=now)
    sinks = sink_inventory_view(config)
    alerts = alerts_view(config, now=now)
    return {
        "schema": "nats_sinks.console.report.operational_snapshot.v1",
        "generated_at_epoch_seconds": generated,
        "classification": banner,
        "sections": {
            "metrics": {
                "status": metrics.status,
                "rows": list(metrics.rows[:MAX_REPORT_SECTION_ROWS]),
            },
            "sinks": sinks.get("sinks", [])[:MAX_REPORT_SECTION_ROWS],
            "alerts": alerts.get("alerts", [])[:MAX_REPORT_SECTION_ROWS],
        },
    }


def _initialize_metric_history(database_path: Path) -> None:
    database_path.parent.mkdir(parents=True, exist_ok=True)
    with _connect(database_path) as connection:
        connection.execute(
            """
            create table if not exists metric_history (
                id integer primary key autoincrement,
                recorded_at real not null,
                metric_name text not null,
                kind text not null,
                value real not null
            )
            """
        )
        connection.execute(
            """
            create index if not exists idx_metric_history_recorded_at
            on metric_history(recorded_at)
            """
        )
    if os.name == "posix" and database_path.exists():
        database_path.chmod(0o600)


def _connect(database_path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    return connection


def _load_app_config(config: ConsoleConfig) -> AppConfig | ConfigAdapterResult:
    source = config.active_nats_sinks_config_path
    if source is None:
        return ConfigAdapterResult(status="unconfigured", payload=None)
    try:
        return load_config(source)
    except (ConfigurationError, ValueError, OSError) as exc:
        return ConfigAdapterResult(
            status="invalid",
            payload=None,
            source_path_name=source.name,
            error=_safe_error(exc),
        )


def _configured_sinks(config: AppConfig) -> dict[str, Any]:
    if config.sinks:
        return dict(config.sinks)
    return {"active": config.sink}


def _route_usage_by_sink(config: AppConfig) -> dict[str, set[str]]:
    usage: dict[str, set[str]] = {}
    for route in config.routing.routes:
        for target in route.targets:
            usage.setdefault(target.sink, set()).add(route.name)
    return usage


def _durable_boundary_for_sink(sink_type: str) -> str:
    if sink_type == "fanout":
        return "required child sinks commit before ACK"
    return "sink commit before ACK"


def _idempotency_summary(sink: Any) -> str:
    duplicate_policy = getattr(sink, "duplicate_policy", None)
    mode = getattr(sink, "mode", None)
    if duplicate_policy:
        return f"duplicate policy: {duplicate_policy}"
    if mode:
        return f"mode: {mode}"
    return "configure deterministic message identity for redelivery safety"


def _metric_row_dict(row: Any) -> dict[str, Any]:
    return {
        "kind": row.kind,
        "name": row.name,
        "value": row.value,
        "description": row.description,
        "stat": row.stat,
        "labels": dict(row.labels),
    }


def _node(node_id: str, label: str, kind: str, status: str) -> dict[str, str]:
    return {"id": node_id, "label": label, "kind": kind, "status": status}


def _edge(source: str, target: str) -> dict[str, str]:
    return {"source": source, "target": target}


def _stable_fingerprint(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _finite_number(value: object, *, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"{field} must be numeric")
    rendered = float(value)
    if not math.isfinite(rendered):
        raise ValueError(f"{field} must be finite")
    return rendered


def _safe_error(exc: BaseException) -> str:
    message = str(exc).splitlines()[0]
    for marker in ("password", "token", "secret", "private", "payload", "dsn"):
        if marker in message.lower():
            return "adapter input was rejected"
    return message[:256]


def _redact_console_metadata(value: Any) -> Any:
    if isinstance(value, Mapping):
        rendered: dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key)
            lowered = key_text.lower()
            if lowered in SUBJECT_KEYS:
                rendered[key_text] = _redact_subject_value(item)
            elif lowered in DESTINATION_KEYS:
                rendered[key_text] = DESTINATION_REDACTION
            else:
                rendered[key_text] = _redact_console_metadata(item)
        return rendered
    if isinstance(value, list):
        return [_redact_console_metadata(item) for item in value]
    return value


def _redact_subject_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, list | tuple):
        return [SUBJECT_REDACTION for _ in value]
    return SUBJECT_REDACTION


_METRIC_DESCRIPTIONS = {
    MetricNames.MESSAGES_FETCHED_TOTAL: "Raw JetStream messages fetched by the pull consumer.",
    MetricNames.MESSAGES_PREPARED_TOTAL: "Messages prepared by core policies.",
    MetricNames.MESSAGES_WRITTEN_TOTAL: "Messages reported durable by the sink.",
    MetricNames.MESSAGES_ACKED_TOTAL: "Messages acknowledged after durable success.",
    MetricNames.MESSAGES_NACKED_TOTAL: "Messages negatively acknowledged for retry.",
    MetricNames.MESSAGES_FAILED_TOTAL: "Messages that entered a failure path before ACK.",
    MetricNames.MESSAGES_DLQ_TOTAL: "Messages published to a configured DLQ subject.",
    MetricNames.SINK_BATCH_WRITE_SECONDS: "Elapsed seconds spent in sink batch writes.",
    MetricNames.SINK_WRITE_ERRORS_TOTAL: "Sink write errors before ACK.",
    MetricNames.DLQ_PUBLISH_ERRORS_TOTAL: "DLQ publish errors before terminal ACK.",
    MetricNames.ACK_ERRORS_TOTAL: "ACK errors reported by JetStream.",
    MetricNames.LAST_SINK_SUCCESS_EPOCH_SECONDS: "Last successful durable sink write timestamp.",
}
