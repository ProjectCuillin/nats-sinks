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
    """Return deterministic sanitized flow graph data for the console UI."""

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
    row_values = {str(row["name"]): float(row["value"]) for row in metrics.rows}
    statuses = _flow_statuses(metrics)
    totals = _flow_metric_summary(row_values)
    stream_label = _safe_label(result.nats.stream, fallback="JetStream stream")
    consumer_label = _safe_label(result.nats.consumer, fallback="Durable consumer")
    nodes: list[dict[str, Any]] = [
        _node(
            "nats",
            "NATS inflow",
            "nats_source",
            "source",
            statuses["source"],
            layer="inflow",
            metrics=totals,
            badges=[_rate_badge(totals)],
            redacted_config={"server": DESTINATION_REDACTION, "subject": SUBJECT_REDACTION},
        ),
        _node(
            "stream",
            stream_label,
            "jetstream_stream",
            "JetStream stream",
            statuses["source"],
            layer="jetstream",
            metrics=totals,
            badges=[
                _total_badge(
                    row_values.get(MetricNames.MESSAGES_FETCHED_TOTAL, 0.0),
                    "fetched",
                )
            ],
            redacted_config={"stream": stream_label},
        ),
        _node(
            "consumer",
            consumer_label,
            "durable_consumer",
            "durable consumer",
            statuses["source"],
            layer="consumer",
            metrics=totals,
            badges=[
                {
                    "label": "durable" if result.nats.durable else "ephemeral",
                    "intent": "primary",
                }
            ],
            redacted_config={"consumer": consumer_label, "ack_policy": "commit first / ACK last"},
        ),
        _node(
            "runner",
            "nats-sinks runner",
            "runner",
            "commit first / ACK last",
            statuses["runner"],
            layer="runner",
            metrics=totals,
            badges=[{"label": "active", "intent": "success"}],
            redacted_config={"delivery": "at-least-once; commit first; ACK last"},
        ),
        _node(
            "envelope",
            "NatsEnvelope",
            "stage",
            "envelope normalization",
            statuses["runner"],
            layer="runner",
            metrics=totals,
            badges=[{"label": "normalized", "intent": "primary"}],
        ),
        _node(
            "authenticity",
            "message authenticity",
            "policy_gate",
            "optional authenticity gate",
            statuses["authenticity"],
            layer="policy",
            metrics=totals,
            badges=[_enabled_badge(result.message_authenticity.enabled)],
        ),
        _node(
            "encryption",
            "payload encryption",
            "policy_gate",
            "payload bytes only",
            statuses["encryption"],
            layer="policy",
            metrics=totals,
            badges=[_enabled_badge(result.encryption.enabled)],
        ),
        _node(
            "security-labels",
            "security labels",
            "policy_gate",
            "metadata profile",
            statuses["policy"],
            layer="policy",
            metrics=totals,
            badges=[{"label": "redacted labels", "intent": "primary"}],
        ),
        _node(
            "pre-sink-policy",
            "pre-sink policy",
            "policy_gate",
            "policy gate",
            statuses["policy"],
            layer="policy",
            metrics=totals,
            badges=[_enabled_badge(result.pre_sink_policy.enabled)],
        ),
        _node(
            "size-policy",
            "size policy",
            "policy_gate",
            "bounded input gate",
            statuses["policy"],
            layer="policy",
            metrics=totals,
            badges=[_enabled_badge(result.size_policy.enabled)],
        ),
        _node(
            "route-selector",
            "route selector",
            "route_selector",
            "routing policy",
            statuses["routing"],
            layer="routing",
            metrics=totals,
            badges=[_enabled_badge(result.routing.enabled)],
            redacted_config={"mode": result.routing.mode, "raw_subjects_visible": False},
        ),
    ]
    edges: list[dict[str, Any]] = [
        _edge(
            "nats-to-stream",
            "nats",
            "stream",
            "traffic",
            statuses["source"],
            totals,
            "safe subject family",
        ),
        _edge(
            "stream-to-consumer",
            "stream",
            "consumer",
            "traffic",
            statuses["source"],
            totals,
            "durable pull",
        ),
        _edge(
            "consumer-to-runner",
            "consumer",
            "runner",
            "traffic",
            statuses["runner"],
            totals,
            "batch fetch",
        ),
        _edge(
            "runner-to-envelope",
            "runner",
            "envelope",
            "traffic",
            statuses["runner"],
            totals,
            "normalize",
        ),
        _edge(
            "envelope-to-authenticity",
            "envelope",
            "authenticity",
            "policy",
            statuses["authenticity"],
            totals,
            "auth gate",
        ),
        _edge(
            "authenticity-to-encryption",
            "authenticity",
            "encryption",
            "policy",
            statuses["encryption"],
            totals,
            "payload gate",
        ),
        _edge(
            "encryption-to-security-labels",
            "encryption",
            "security-labels",
            "policy",
            statuses["policy"],
            totals,
            "labels",
        ),
        _edge(
            "security-labels-to-pre-sink-policy",
            "security-labels",
            "pre-sink-policy",
            "policy",
            statuses["policy"],
            totals,
            "policy pass",
        ),
        _edge(
            "pre-sink-policy-to-size-policy",
            "pre-sink-policy",
            "size-policy",
            "policy",
            statuses["policy"],
            totals,
            "size pass",
        ),
        _edge(
            "size-policy-to-route-selector",
            "size-policy",
            "route-selector",
            "steering",
            statuses["routing"],
            totals,
            "route",
        ),
    ]
    routing_enabled = result.routing.enabled or bool(result.routing.routes)
    fanout_needed = len(_configured_sinks(result)) > 1 or routing_enabled
    previous = "route-selector"
    if fanout_needed:
        nodes.append(
            _node(
                "fanout",
                "fanout",
                "fanout",
                f"{len(_configured_sinks(result))} sinks",
                statuses["routing"],
                layer="routing",
                metrics=totals,
                badges=[{"label": f"{len(_configured_sinks(result))} sinks", "intent": "primary"}],
            )
        )
        edges.append(
            _edge(
                "route-selector-to-fanout",
                "route-selector",
                "fanout",
                "steering",
                statuses["routing"],
                totals,
                "fanout",
            )
        )
        previous = "fanout"
    for name, sink in sorted(_configured_sinks(result).items()):
        node_id = f"sink:{name}"
        destination_id = f"destination:{name}"
        safe_sink_name = _safe_label(name, fallback="sink")
        sink_metrics = {
            **totals,
            "failed": row_values.get(MetricNames.SINK_WRITE_ERRORS_TOTAL, 0.0),
        }
        nodes.append(
            _node(
                node_id,
                safe_sink_name,
                "sink",
                f"{sink.type} sink",
                statuses["sink"],
                layer="sinks",
                metrics=sink_metrics,
                badges=[_rate_badge(totals), {"label": sink.type, "intent": "primary"}],
                redacted_config={
                    "sink": safe_sink_name,
                    "type": sink.type,
                    "destination": DESTINATION_REDACTION,
                    "idempotency": _idempotency_summary(sink),
                },
            )
        )
        nodes.append(
            _node(
                destination_id,
                _destination_label(sink.type),
                "destination",
                _destination_subtitle(sink.type),
                statuses["sink"],
                layer="destinations",
                metrics=sink_metrics,
                badges=[{"label": "durable boundary", "intent": "success"}],
                redacted_config={"destination": DESTINATION_REDACTION, "sink": safe_sink_name},
            )
        )
        route_name = _route_name_for_sink(result, name)
        edges.append(
            _edge(
                f"{previous}-to-{node_id}",
                previous,
                node_id,
                "steering",
                statuses["sink"],
                sink_metrics,
                route_name or safe_sink_name,
                steering={
                    "summary": "redacted route or fanout branch selected this sink",
                    "route_name": route_name,
                    "fanout_branch": safe_sink_name if fanout_needed else None,
                    "sink_name": safe_sink_name,
                    "policy": "raw subjects hidden; destination identity redacted",
                    "redacted_config": {
                        "sink": safe_sink_name,
                        "subject": SUBJECT_REDACTION,
                        "destination": DESTINATION_REDACTION,
                    },
                },
            )
        )
        edges.append(
            _edge(
                f"{node_id}-to-{destination_id}",
                node_id,
                destination_id,
                "traffic",
                statuses["sink"],
                sink_metrics,
                _destination_label(sink.type),
                steering={
                    "summary": "sink commit is the durable success boundary before ACK",
                    "sink_name": safe_sink_name,
                    "redacted_config": {"destination": DESTINATION_REDACTION},
                },
            )
        )
    if result.dead_letter.enabled:
        dlq_metrics = {**totals, "dlq": row_values.get(MetricNames.MESSAGES_DLQ_TOTAL, 0.0)}
        nodes.append(
            _node(
                "dlq",
                "dead-letter",
                "dlq",
                "DLQ",
                statuses["dlq"],
                layer="dlq",
                metrics=dlq_metrics,
                badges=[{"label": f"DLQ {int(dlq_metrics['dlq'])}", "intent": "warning"}],
                redacted_config={"subject": SUBJECT_REDACTION, "payloads_visible": False},
            )
        )
        edges.append(
            _edge(
                "runner-to-dlq",
                "runner",
                "dlq",
                "dlq",
                statuses["dlq"],
                dlq_metrics,
                f"DLQ {int(dlq_metrics['dlq'])}",
                steering={
                    "summary": (
                        "permanent failure can publish sanitized DLQ evidence before ACK policy"
                    ),
                    "policy": (
                        "payload visibility follows runtime DLQ config; "
                        "console does not show payloads"
                    ),
                    "redacted_config": {"dlq_subject": SUBJECT_REDACTION},
                },
            )
        )
    if result.metrics.snapshot_file:
        nodes.append(
            _node(
                "metrics",
                "metrics snapshot",
                "observability",
                "observational only",
                statuses["metrics"],
                layer="observability",
                metrics=totals,
                badges=[{"label": metrics.status, "intent": "primary"}],
                redacted_config={"snapshot_file": DESTINATION_REDACTION},
            )
        )
        edges.append(
            _edge(
                "runner-to-metrics",
                "runner",
                "metrics",
                "observability",
                statuses["metrics"],
                totals,
                "observability",
                steering={
                    "summary": "metrics are observational and never a delivery-success signal",
                    "redacted_config": {"snapshot_file": DESTINATION_REDACTION},
                },
            )
        )
    return {
        "schema": "nats_sinks.console.flow_graph.v1",
        "status": "ok",
        "mode": "logical",
        "metrics_status": metrics.status,
        "metrics_freshness": {
            "status": metrics.status,
            "snapshot_age_seconds": metrics.age_seconds,
        },
        "config_fingerprint": None,
        "nodes": nodes,
        "edges": edges,
        "groups": [
            {
                "id": "sinks",
                "label": "Sinks",
                "collapsed": False,
                "node_ids": [node["id"] for node in nodes if node.get("layer") == "sinks"],
            }
        ],
        "legend": [
            {"status": "healthy", "label": "Healthy"},
            {"status": "warning", "label": "Warning"},
            {"status": "failing", "label": "Failing"},
            {"status": "stale", "label": "Stale"},
            {"status": "disabled", "label": "Disabled"},
            {"status": "unknown", "label": "Unknown"},
        ],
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
        "authenticity": base,
        "encryption": base,
        "policy": "warning" if policy_rejections > 0 else base,
        "routing": base,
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


def _node(
    node_id: str,
    label: str,
    node_type: str,
    subtitle: str,
    status: str,
    *,
    layer: str,
    metrics: Mapping[str, Any] | None = None,
    badges: list[dict[str, Any]] | None = None,
    redacted_config: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "id": node_id,
        "type": node_type,
        "kind": node_type,
        "label": label,
        "subtitle": subtitle,
        "status": status,
        "layer": layer,
        "metrics": dict(metrics or {}),
        "badges": list(badges or []),
        "redacted_config": dict(redacted_config or {}),
        "details": {"help": "Read-only local console graph node."},
    }


def _edge(
    edge_id: str,
    source: str,
    target: str,
    edge_type: str,
    status: str,
    metrics: Mapping[str, Any],
    label: str,
    *,
    steering: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    rate = metrics.get("rate_out_per_sec") or metrics.get("rate_per_sec") or 0.0
    width_hint = 1.5 + min(float(rate) / 25.0, 5.0)
    return {
        "id": edge_id,
        "source": source,
        "target": target,
        "type": edge_type,
        "label": label,
        "status": status,
        "animated": bool(rate and status in {"healthy", "warning"}),
        "width_hint": width_hint,
        "metrics": dict(metrics),
        "steering": dict(
            steering
            or {
                "summary": "redacted internal flow relationship",
                "policy": "raw subjects and destination identity hidden",
                "redacted_config": {"subject": SUBJECT_REDACTION},
            }
        ),
    }


def _flow_metric_summary(row_values: Mapping[str, float]) -> dict[str, Any]:
    fetched = row_values.get(MetricNames.MESSAGES_FETCHED_TOTAL, 0.0)
    prepared = row_values.get(MetricNames.MESSAGES_PREPARED_TOTAL, fetched)
    written = row_values.get(MetricNames.MESSAGES_WRITTEN_TOTAL, 0.0)
    failed = row_values.get(MetricNames.MESSAGES_FAILED_TOTAL, 0.0)
    dlq = row_values.get(MetricNames.MESSAGES_DLQ_TOTAL, 0.0)
    return {
        "total_in": fetched,
        "total_out": written,
        "total": max(fetched, prepared, written),
        "rate_in_per_sec": None,
        "rate_out_per_sec": _safe_demo_rate(written),
        "rate_per_sec": _safe_demo_rate(written),
        "failed": failed,
        "retries": 0.0,
        "dlq": dlq,
        "latency_ms_p50": None,
        "latency_ms_p95": None,
        "last_seen": None,
    }


def _safe_demo_rate(total: float) -> float | None:
    """Return a bounded display-only rate hint from point-in-time counters."""

    if total <= 0:
        return None
    return round(min(max(total / 60.0, 0.1), 999.0), 1)


def _rate_badge(metrics: Mapping[str, Any]) -> dict[str, Any]:
    rate = metrics.get("rate_out_per_sec") or metrics.get("rate_per_sec")
    if isinstance(rate, int | float):
        return {"label": f"{rate:g} msg/s", "intent": "success"}
    return {"label": "UNKNOWN", "intent": "primary"}


def _total_badge(total: float, label: str) -> dict[str, Any]:
    return {"label": f"{int(total)} {label}", "intent": "primary"}


def _enabled_badge(enabled: bool) -> dict[str, Any]:
    return {
        "label": "enabled" if enabled else "disabled",
        "intent": "success" if enabled else "none",
    }


def _safe_label(value: str, *, fallback: str) -> str:
    rendered = value.strip()
    if not rendered:
        return fallback
    if any(marker in rendered.lower() for marker in ("secret", "password", "token", "private")):
        return fallback
    return rendered[:80]


def _destination_label(sink_type: str) -> str:
    labels = {
        "coherence": "Oracle Coherence",
        "file": "file destination",
        "http": "HTTP endpoint family",
        "mysql": "Oracle MySQL Database",
        "oci_object_storage": "OCI Object Storage",
        "oracle": "Oracle Database",
        "oracle_nosql": "Oracle NoSQL Database",
        "review_package": "review package",
        "s3": "S3-compatible object store",
        "spool": "local spool",
    }
    return labels.get(sink_type, "durable destination")


def _destination_subtitle(sink_type: str) -> str:
    if sink_type in {"oracle", "mysql", "oracle_nosql"}:
        return "database destination"
    if sink_type in {"s3", "oci_object_storage"}:
        return "object storage destination"
    if sink_type in {"file", "spool", "review_package"}:
        return "filesystem destination"
    return "destination"


def _route_name_for_sink(config: AppConfig, sink_name: str) -> str | None:
    for route in config.routing.routes:
        if any(target.sink == sink_name for target in route.targets):
            return route.name
    if any(target.sink == sink_name for target in config.routing.default_targets):
        return "default route"
    return None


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
