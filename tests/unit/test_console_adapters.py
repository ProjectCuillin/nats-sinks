# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import json
import time
from http import HTTPStatus
from pathlib import Path

from nats_sinks.console.adapters import (
    SUBJECT_REDACTION,
    active_config_view,
    alerts_view,
    current_metrics_view,
    flow_graph_view,
    metric_history_view,
    record_metric_history,
    sink_inventory_view,
)
from nats_sinks.console.api import CSRF_HEADER, ConsoleApiState, api_response_for_request
from nats_sinks.console.auth import SESSION_COOKIE_NAME, ConsoleAuthStore
from nats_sinks.console.config import CONSOLE_CONFIG_SCHEMA, ConsoleConfig
from nats_sinks.core.metrics import (
    InMemoryMetrics,
    MetricNames,
    increment_metric,
    metrics_snapshot,
    set_metric_value,
    write_metrics_snapshot,
)

SECRET_SENTINELS = (
    "SECRET_SENTINEL_PASSWORD",
    "SECRET_SENTINEL_TOKEN",
    "SECRET_SENTINEL_PRIVATE_KEY",
    "SECRET_SENTINEL_PAYLOAD",
    "SECRET_SENTINEL_DSN",
    "SECRET_SENTINEL_RAW_SUBJECT",
)
TEST_PASSWORD = "correct horse battery"  # noqa: S105 - local test credential.


def _runtime_config(path: Path) -> None:
    path.write_text(
        json.dumps(
            {
                "nats": {
                    "url": "nats://localhost:4222",
                    "stream": "ORDERS",
                    "consumer": "console-test",
                    "subject": "orders.SECRET_SENTINEL_TOKEN",
                    "user": "console-test",
                    "password": "SECRET_SENTINEL_PASSWORD",
                },
                "dead_letter": {
                    "enabled": True,
                    "subject": "orders.dlq.SECRET_SENTINEL_PAYLOAD",
                },
                "sink": {
                    "type": "file",
                    "directory": ".local/SECRET_SENTINEL_PRIVATE_KEY",
                    "duplicate_policy": "skip_existing",
                },
            }
        ),
        encoding="utf-8",
    )


def _console_config(tmp_path: Path, *, metrics_path: Path | None = None) -> ConsoleConfig:
    config_path = tmp_path / "config.json"
    _runtime_config(config_path)
    return ConsoleConfig(
        schema=CONSOLE_CONFIG_SCHEMA,
        database_path=tmp_path / "console.db",
        active_nats_sinks_config_path=config_path,
        metrics_snapshot_path=metrics_path,
        metrics_stale_after_seconds=30,
    )


def _metrics_file(path: Path, *, generated_at: float = 100.0) -> None:
    metrics = InMemoryMetrics()
    increment_metric(metrics, MetricNames.MESSAGES_FETCHED_TOTAL, 7)
    increment_metric(metrics, MetricNames.MESSAGES_WRITTEN_TOTAL, 6)
    increment_metric(metrics, MetricNames.MESSAGES_DLQ_TOTAL, 1)
    set_metric_value(metrics, MetricNames.LAST_SINK_SUCCESS_EPOCH_SECONDS, generated_at)
    snapshot = metrics_snapshot(
        counters=metrics.counters,
        observations=metrics.observations,
        gauges=metrics.gauges,
        namespace=metrics.namespace,
    )
    snapshot["generated_at_epoch_seconds"] = generated_at
    write_metrics_snapshot(snapshot, path)


def _auth_headers(config: ConsoleConfig) -> dict[str, str]:
    store = ConsoleAuthStore(config)
    user = store.create_first_admin(
        username="admin",
        password=TEST_PASSWORD,
    )
    assert user.username == "admin"
    session = store.login(
        username="admin",
        password=TEST_PASSWORD,
    )
    return {
        "Cookie": f"{SESSION_COOKIE_NAME}={session.session_id}",
        CSRF_HEADER: session.csrf_token,
    }


def test_active_config_view_redacts_secrets_subjects_and_destinations(tmp_path: Path) -> None:
    view = active_config_view(_console_config(tmp_path))
    rendered = json.dumps(view.payload, sort_keys=True)

    assert view.status == "ok"
    assert SUBJECT_REDACTION in rendered
    for sentinel in SECRET_SENTINELS:
        assert sentinel not in rendered


def test_metrics_view_handles_ok_stale_missing_and_invalid_snapshots(tmp_path: Path) -> None:
    metrics_path = tmp_path / "metrics.json"
    _metrics_file(metrics_path, generated_at=100.0)

    ok = current_metrics_view(_console_config(tmp_path, metrics_path=metrics_path), now=110.0)
    assert ok.status == "ok"
    assert any(row["name"] == MetricNames.MESSAGES_FETCHED_TOTAL for row in ok.rows)

    stale = current_metrics_view(_console_config(tmp_path, metrics_path=metrics_path), now=200.0)
    assert stale.status == "stale"

    missing = current_metrics_view(
        _console_config(tmp_path, metrics_path=tmp_path / "missing.json"), now=100.0
    )
    assert missing.status == "unavailable"

    metrics_path.write_text("{not-json", encoding="utf-8")
    invalid = current_metrics_view(_console_config(tmp_path, metrics_path=metrics_path))
    assert invalid.status == "invalid"


def test_metric_history_is_bounded_by_retention(tmp_path: Path) -> None:
    metrics_path = tmp_path / "metrics.json"
    _metrics_file(metrics_path, generated_at=100.0)
    config = _console_config(tmp_path, metrics_path=metrics_path)
    current = current_metrics_view(config, now=100.0)

    record_metric_history(config, current, now=100.0)
    record_metric_history(config, current, now=100.0 + config.metrics_history_retention_seconds + 1)

    history = metric_history_view(config)
    rows = history["rows"]
    assert rows
    assert all(
        row["recorded_at_epoch_seconds"] >= 100.0 + config.metrics_history_retention_seconds + 1
        for row in rows
    )


def test_flow_graph_and_sink_inventory_are_deterministic_and_safe(tmp_path: Path) -> None:
    config = _console_config(tmp_path)
    graph = flow_graph_view(config)
    inventory = sink_inventory_view(config)

    assert graph["status"] == "ok"
    assert graph["raw_subjects_visible"] is False
    assert {node["id"] for node in graph["nodes"]} >= {
        "nats",
        "stream",
        "consumer",
        "runner",
        "route-selector",
        "sink:active",
        "destination:active",
        "dlq",
    }
    assert all("layer" in node for node in graph["nodes"])
    assert all("metrics" in node for node in graph["nodes"])
    assert any(edge["type"] == "steering" for edge in graph["edges"])
    assert any(edge["target"] == "dlq" for edge in graph["edges"])
    assert all("steering" in edge for edge in graph["edges"])
    assert inventory["status"] == "ok"
    assert inventory["sinks"][0]["name"] == "active"
    assert inventory["sinks"][0]["type"] == "file"
    rendered = json.dumps({"graph": graph, "inventory": inventory}, sort_keys=True)
    for sentinel in SECRET_SENTINELS:
        assert sentinel not in rendered


def test_flow_graph_reflects_safe_aggregate_metric_status(tmp_path: Path) -> None:
    """Graph nodes should become visibly active from safe aggregate metrics."""

    metrics_path = tmp_path / "metrics.json"
    _metrics_file(metrics_path, generated_at=time.time())

    graph = flow_graph_view(_console_config(tmp_path, metrics_path=metrics_path))
    statuses = {node["id"]: node["status"] for node in graph["nodes"]}

    assert graph["metrics_status"] == "ok"
    assert statuses["nats"] == "healthy"
    assert statuses["runner"] == "healthy"
    assert statuses["dlq"] == "warning"


def test_alerts_are_derived_from_safe_aggregate_metrics(tmp_path: Path) -> None:
    metrics_path = tmp_path / "metrics.json"
    _metrics_file(metrics_path, generated_at=100.0)

    payload = alerts_view(_console_config(tmp_path, metrics_path=metrics_path), now=110.0)

    assert any(
        alert["id"] == f"metric-{MetricNames.MESSAGES_DLQ_TOTAL}" for alert in payload["alerts"]
    )


def test_console_adapter_api_requires_auth_and_never_leaks_sentinel_values(tmp_path: Path) -> None:
    metrics_path = tmp_path / "metrics.json"
    _metrics_file(metrics_path, generated_at=100.0)
    config = _console_config(tmp_path, metrics_path=metrics_path)
    state = ConsoleApiState(
        config=config,
        config_path=tmp_path / "console.json",
        auth_store=ConsoleAuthStore(config),
    )

    unauthorized = api_response_for_request(state, "/api/v1/config/active")
    assert unauthorized.status is HTTPStatus.UNAUTHORIZED

    headers = _auth_headers(config)
    for path in (
        "/api/v1/status",
        "/api/v1/config/active",
        "/api/v1/metrics/current",
        "/api/v1/metrics/history",
        "/api/v1/flows/graph",
        "/api/v1/sinks",
        "/api/v1/alerts",
        "/api/v1/dlq/summary",
        "/api/v1/observability/policy",
        "/api/v1/reports/operational-snapshot",
    ):
        response = api_response_for_request(state, path, headers=headers)
        assert response.status is HTTPStatus.OK, path
        rendered = json.dumps(response.payload, sort_keys=True)
        for sentinel in SECRET_SENTINELS:
            assert sentinel not in rendered


def test_alert_actions_and_reports_are_audited_and_safe(tmp_path: Path) -> None:
    metrics_path = tmp_path / "metrics.json"
    _metrics_file(metrics_path, generated_at=100.0)
    config = _console_config(tmp_path, metrics_path=metrics_path)
    store = ConsoleAuthStore(config)
    state = ConsoleApiState(
        config=config,
        config_path=tmp_path / "console.json",
        auth_store=store,
    )
    headers = _auth_headers(config)

    ack = api_response_for_request(
        state,
        "/api/v1/alerts/metric-messages_dlq_total/ack",
        method="POST",
        headers=headers,
        body=b"{}",
    )
    assert ack.status is HTTPStatus.OK
    assert ack.payload["status"] == "recorded"

    note = api_response_for_request(
        state,
        "/api/v1/alerts/metric-messages_dlq_total/notes",
        method="POST",
        headers=headers,
        body=b'{"note":"reviewed locally"}',
    )
    assert note.status is HTTPStatus.OK
    assert note.payload["note_recorded"] is True

    for path in (
        "/api/v1/reports/config",
        "/api/v1/reports/metrics",
        "/api/v1/reports/alerts",
        "/api/v1/reports/sinks",
        "/api/v1/reports/dlq",
        "/api/v1/reports/audit",
    ):
        response = api_response_for_request(state, path, headers=headers)
        assert response.status is HTTPStatus.OK, path
        rendered = json.dumps(response.payload, sort_keys=True)
        assert "classification" in response.payload
        for sentinel in SECRET_SENTINELS:
            assert sentinel not in rendered

    audit = api_response_for_request(state, "/api/v1/audit", headers=headers)
    actions = {entry["action"] for entry in audit.payload["entries"]}
    assert {"alert_acknowledged", "alert_note_added", "report_exported"} <= actions
