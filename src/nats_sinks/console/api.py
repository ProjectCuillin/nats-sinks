# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""Read-only local API skeleton for the optional admin console."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast
from urllib.parse import unquote, urlsplit

from nats_sinks import __version__
from nats_sinks.console.adapters import (
    active_config_view,
    alerts_view,
    current_metrics_view,
    dlq_summary_view,
    flow_graph_view,
    metric_history_view,
    metrics_descriptions_view,
    observability_policy_view,
    operational_snapshot_report,
    record_metric_history,
    sink_inventory_view,
)
from nats_sinks.console.auth import (
    ROLE_OPERATOR,
    ROLE_SECURITY_ADMIN,
    SESSION_COOKIE_NAME,
    ConsoleAuthError,
    ConsoleAuthStore,
    ConsoleSession,
    audit_public_dict,
    constant_time_token_match,
    role_at_least,
    session_public_dict,
    user_public_dict,
)
from nats_sinks.console.classification import (
    CLASSIFICATION_ACTIVE_SCHEMA,
    CLASSIFICATION_CATALOG_RESPONSE_SCHEMA,
    active_classification_banner,
    classification_catalog_public_dict,
    safe_public_banner_dict,
)
from nats_sinks.console.config import (
    ConsoleConfig,
    console_config_public_dict,
)

API_PREFIX = "/api/v1"
HEALTH_SCHEMA = "nats_sinks.console.health.v1"
BOOTSTRAP_SCHEMA = "nats_sinks.console.bootstrap.v1"
CLASSIFICATION_SCHEMA = "nats_sinks.console.classification.v1"
ERROR_SCHEMA = "nats_sinks.console.error.v1"
SESSION_SCHEMA = "nats_sinks.console.session.v1"
MAX_JSON_BODY_BYTES = 16_384
MAX_LOCAL_NOTE_LENGTH = 512
ASCII_CONTROL_BOUNDARY = 32
ASCII_DELETE = 127
CSRF_HEADER = "x-csrf-token"
MAX_STATIC_ASSET_BYTES = 8_388_608
PACKAGED_STATIC_ASSETS = Path(__file__).resolve().parent / "static"
STATIC_CONTENT_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".eot": "application/vnd.ms-fontobject",
    ".html": "text/html; charset=utf-8",
    ".ico": "image/x-icon",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml; charset=utf-8",
    ".ttf": "font/ttf",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
}


@dataclass(frozen=True)
class ConsoleApiState:
    """State shared by the local console API handler."""

    config: ConsoleConfig
    config_path: Path
    auth_store: ConsoleAuthStore | None = None
    started_at_epoch_seconds: float = field(default_factory=time.time)


@dataclass(frozen=True)
class ConsoleApiResult:
    """Deterministic API result used by the local handler and tests."""

    status: HTTPStatus
    payload: dict[str, Any]
    headers: dict[str, str] = field(default_factory=dict)


def security_headers() -> dict[str, str]:
    """Return strict local API security headers."""

    return {
        "Cache-Control": "no-store",
        "Content-Security-Policy": (
            "default-src 'self'; "
            "base-uri 'none'; "
            "frame-ancestors 'none'; "
            "form-action 'self'; "
            "object-src 'none'"
        ),
        "Pragma": "no-cache",
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
    }


def _classification_payload(config: ConsoleConfig) -> dict[str, Any]:
    banner = active_classification_banner(config)
    return {
        "schema": CLASSIFICATION_SCHEMA,
        "configured": config.classification is not None,
        "banner": safe_public_banner_dict(banner),
    }


def health_response(state: ConsoleApiState) -> dict[str, Any]:
    """Build the unauthenticated local health response."""

    return {
        "schema": HEALTH_SCHEMA,
        "status": "ok",
        "version": __version__,
        "read_only": True,
        "delivery_controls_enabled": False,
        "console_enabled": state.config.enabled,
    }


def bootstrap_response(state: ConsoleApiState) -> dict[str, Any]:
    """Build the initial UI bootstrap response."""

    return {
        "schema": BOOTSTRAP_SCHEMA,
        "version": __version__,
        "api_prefix": API_PREFIX,
        "phase": "phase-1-backend-skeleton",
        "read_only": True,
        "delivery_controls_enabled": False,
        "authentication": {
            "required": True,
            "implemented": state.auth_store is not None,
        },
        "bind": {
            "host": state.config.bind_host,
            "port": state.config.port,
            "loopback_only": not state.config.allow_non_loopback_bind,
        },
        "config": {
            "path_configured": bool(str(state.config_path)),
            "schema": state.config.schema_name,
            "fingerprint_available": False,
        },
        "classification": _classification_payload(state.config),
    }


def api_response_for_path(
    state: ConsoleApiState,
    raw_path: str,
    *,
    method: str = "GET",
) -> tuple[HTTPStatus, dict[str, Any]]:
    """Return the deterministic JSON response for a local API path."""

    result = api_response_for_request(state, raw_path, method=method)
    return result.status, result.payload


def api_response_for_request(  # noqa: PLR0911, PLR0912
    state: ConsoleApiState,
    raw_path: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body: bytes = b"",
) -> ConsoleApiResult:
    """Return the deterministic JSON response for a local API request."""

    parsed = urlsplit(raw_path)
    path = parsed.path.rstrip("/") or "/"
    normalized_method = method.upper()
    public_get_paths = {
        f"{API_PREFIX}/healthz",
        f"{API_PREFIX}/bootstrap",
        f"{API_PREFIX}/classification",
        f"{API_PREFIX}/classification/banner",
        f"{API_PREFIX}/config/public",
    }

    if path in public_get_paths and normalized_method != "GET":
        return _error(
            HTTPStatus.METHOD_NOT_ALLOWED,
            "method_not_allowed",
            "This console endpoint is read-only in phase 1.",
        )

    if normalized_method == "GET" and path == f"{API_PREFIX}/healthz":
        return _result(HTTPStatus.OK, health_response(state))
    if normalized_method == "GET" and path == f"{API_PREFIX}/bootstrap":
        return _result(HTTPStatus.OK, bootstrap_response(state))
    if normalized_method == "GET" and path == f"{API_PREFIX}/classification":
        return _result(HTTPStatus.OK, _classification_payload(state.config))
    if normalized_method == "GET" and path == f"{API_PREFIX}/classification/banner":
        return _result(
            HTTPStatus.OK,
            safe_public_banner_dict(active_classification_banner(state.config)),
        )
    if normalized_method == "GET" and path == f"{API_PREFIX}/config/public":
        return _result(
            HTTPStatus.OK,
            {
                "schema": "nats_sinks.console.config_public.v1",
                "config": console_config_public_dict(state.config),
            },
        )

    if path.startswith(f"{API_PREFIX}/auth/") or path == f"{API_PREFIX}/session":
        return _auth_response(state, path, method=normalized_method, headers=headers, body=body)
    if path in {
        f"{API_PREFIX}/classification/active",
        f"{API_PREFIX}/classification/catalog",
    }:
        return _classification_secure_response(
            state,
            path,
            method=normalized_method,
            headers=headers,
        )
    if path == f"{API_PREFIX}/audit":
        return _audit_response(state, method=normalized_method, headers=headers)
    if path.startswith(f"{API_PREFIX}/alerts/"):
        return _alerts_action_response(
            state,
            path,
            method=normalized_method,
            headers=headers,
            body=body,
        )
    if path == f"{API_PREFIX}/reports/audit":
        return _audit_report_response(state, method=normalized_method, headers=headers)
    if path == f"{API_PREFIX}/admin/users" or path.startswith(f"{API_PREFIX}/admin/users/"):
        return _admin_users_response(
            state,
            path,
            method=normalized_method,
            headers=headers,
            body=body,
        )
    if path in _ADAPTER_GET_ENDPOINTS or path.startswith(f"{API_PREFIX}/reports/"):
        return _adapter_response(state, path, method=normalized_method, headers=headers)

    return _result(
        HTTPStatus.NOT_FOUND,
        {
            "schema": ERROR_SCHEMA,
            "error": "not_found",
            "message": "Console API endpoint not found.",
        },
    )


def _result(
    status: HTTPStatus,
    payload: dict[str, Any],
    *,
    headers: dict[str, str] | None = None,
) -> ConsoleApiResult:
    return ConsoleApiResult(status=status, payload=payload, headers=headers or {})


def _error(status: HTTPStatus, error: str, message: str) -> ConsoleApiResult:
    return _result(
        status,
        {
            "schema": ERROR_SCHEMA,
            "error": error,
            "message": message,
        },
    )


def _auth_store(state: ConsoleApiState) -> ConsoleAuthStore | None:
    return state.auth_store


def _json_request_body(body: bytes) -> dict[str, Any]:
    if len(body) > MAX_JSON_BODY_BYTES:
        raise ValueError("request body too large")
    if not body:
        return {}
    parsed = json.loads(body.decode("utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError("request body must be a JSON object")
    return parsed


def _header_value(headers: dict[str, str] | None, name: str) -> str | None:
    if headers is None:
        return None
    lower_name = name.lower()
    for key, value in headers.items():
        if key.lower() == lower_name:
            return value
    return None


def _session_id_from_headers(headers: dict[str, str] | None) -> str | None:
    cookie_header = _header_value(headers, "cookie")
    if not cookie_header:
        return None
    cookie = SimpleCookie()
    cookie.load(cookie_header)
    morsel = cookie.get(SESSION_COOKIE_NAME)
    if morsel is None:
        return None
    return morsel.value


def _current_session(
    state: ConsoleApiState,
    headers: dict[str, str] | None,
    *,
    allow_locked: bool = True,
) -> ConsoleSession | None:
    store = _auth_store(state)
    if store is None:
        return None
    session_id = _session_id_from_headers(headers)
    if session_id is None:
        return None
    return store.session_for_id(session_id, allow_locked=allow_locked)


def _require_session(
    state: ConsoleApiState,
    headers: dict[str, str] | None,
    *,
    allow_locked: bool = False,
) -> ConsoleSession | ConsoleApiResult:
    session = _current_session(state, headers, allow_locked=allow_locked)
    if session is None:
        return _error(HTTPStatus.UNAUTHORIZED, "unauthorized", "Authentication is required.")
    if session.locked and not allow_locked:
        return _error(HTTPStatus.LOCKED, "session_locked", "Session is locked.")
    return session


def _require_csrf(
    headers: dict[str, str] | None,
    session: ConsoleSession,
) -> ConsoleApiResult | None:
    if constant_time_token_match(_header_value(headers, CSRF_HEADER), session.csrf_token):
        return None
    return _error(HTTPStatus.FORBIDDEN, "csrf_required", "Valid CSRF token is required.")


def _require_role(session: ConsoleSession, role: str) -> ConsoleApiResult | None:
    if role_at_least(session.user.role, role):
        return None
    return _error(HTTPStatus.FORBIDDEN, "forbidden", "The current role cannot perform this action.")


def _login_headers(session: ConsoleSession) -> dict[str, str]:
    return {
        "Set-Cookie": (
            f"{SESSION_COOKIE_NAME}={session.session_id}; HttpOnly; SameSite=Strict; Path=/api/v1"
        ),
        "X-CSRF-Token": session.csrf_token,
    }


def _logout_headers() -> dict[str, str]:
    return {
        "Set-Cookie": (
            f"{SESSION_COOKIE_NAME}=; HttpOnly; SameSite=Strict; Path=/api/v1; Max-Age=0"
        )
    }


def _auth_response(  # noqa: PLR0911, PLR0912
    state: ConsoleApiState,
    path: str,
    *,
    method: str,
    headers: dict[str, str] | None,
    body: bytes,
) -> ConsoleApiResult:
    # Route dispatch stays explicit so each auth boundary is easy to audit.
    store = _auth_store(state)
    if store is None:
        return _error(
            HTTPStatus.SERVICE_UNAVAILABLE,
            "auth_unavailable",
            "Authentication is not initialized.",
        )
    if path == f"{API_PREFIX}/session" and method == "GET":
        current_session = _current_session(state, headers, allow_locked=True)
        if current_session is None:
            return _result(
                HTTPStatus.OK,
                {
                    "schema": SESSION_SCHEMA,
                    "authenticated": False,
                    "locked": False,
                    "user": None,
                },
            )
        return _result(HTTPStatus.OK, session_public_dict(current_session))
    if path == f"{API_PREFIX}/auth/login" and method == "POST":
        try:
            payload = _json_request_body(body)
            username = str(payload.get("username", ""))
            password = str(payload.get("password", ""))
            login_session = store.login(username=username, password=password)
        except (ConsoleAuthError, ValueError, json.JSONDecodeError, UnicodeDecodeError):
            return _error(HTTPStatus.UNAUTHORIZED, "invalid_credentials", "Invalid credentials.")
        return _result(
            HTTPStatus.OK,
            {
                "schema": SESSION_SCHEMA,
                "authenticated": True,
                "csrf_token": login_session.csrf_token,
                "session": session_public_dict(login_session),
            },
            headers=_login_headers(login_session),
        )
    if path == f"{API_PREFIX}/auth/logout" and method == "POST":
        logout_session = _require_session(state, headers, allow_locked=True)
        if isinstance(logout_session, ConsoleApiResult):
            return logout_session
        csrf_error = _require_csrf(headers, logout_session)
        if csrf_error is not None:
            return csrf_error
        store.logout(logout_session.session_id)
        return _result(
            HTTPStatus.OK,
            {"schema": SESSION_SCHEMA, "authenticated": False},
            headers=_logout_headers(),
        )
    if path == f"{API_PREFIX}/auth/lock" and method == "POST":
        lock_session = _require_session(state, headers, allow_locked=True)
        if isinstance(lock_session, ConsoleApiResult):
            return lock_session
        csrf_error = _require_csrf(headers, lock_session)
        if csrf_error is not None:
            return csrf_error
        store.lock_session(lock_session.session_id)
        return _result(HTTPStatus.OK, {"schema": SESSION_SCHEMA, "locked": True})
    if path == f"{API_PREFIX}/auth/unlock" and method == "POST":
        locked_session = _require_session(state, headers, allow_locked=True)
        if isinstance(locked_session, ConsoleApiResult):
            return locked_session
        csrf_error = _require_csrf(headers, locked_session)
        if csrf_error is not None:
            return csrf_error
        try:
            payload = _json_request_body(body)
            unlocked = store.unlock_session(
                locked_session.session_id,
                password=str(payload.get("password", "")),
            )
        except (ConsoleAuthError, ValueError, json.JSONDecodeError, UnicodeDecodeError):
            return _error(HTTPStatus.UNAUTHORIZED, "invalid_credentials", "Invalid credentials.")
        return _result(HTTPStatus.OK, session_public_dict(unlocked))
    if path == f"{API_PREFIX}/auth/change-password" and method == "POST":
        password_session = _require_session(state, headers)
        if isinstance(password_session, ConsoleApiResult):
            return password_session
        csrf_error = _require_csrf(headers, password_session)
        if csrf_error is not None:
            return csrf_error
        try:
            payload = _json_request_body(body)
            store.change_password(
                password_session.session_id,
                current_password=str(payload.get("current_password", "")),
                new_password=str(payload.get("new_password", "")),
            )
        except (ConsoleAuthError, ValueError, json.JSONDecodeError, UnicodeDecodeError):
            return _error(
                HTTPStatus.BAD_REQUEST,
                "password_change_failed",
                "Password change failed.",
            )
        return _result(
            HTTPStatus.OK,
            {
                "schema": SESSION_SCHEMA,
                "changed": True,
            },
        )
    return _error(HTTPStatus.METHOD_NOT_ALLOWED, "method_not_allowed", "Unsupported auth route.")


def _classification_secure_response(
    state: ConsoleApiState,
    path: str,
    *,
    method: str,
    headers: dict[str, str] | None,
) -> ConsoleApiResult:
    """Return authenticated classification profile and catalog responses."""

    if method != "GET":
        return _error(
            HTTPStatus.METHOD_NOT_ALLOWED,
            "method_not_allowed",
            "Unsupported classification route.",
        )
    session = _require_session(state, headers)
    if isinstance(session, ConsoleApiResult):
        return session
    if path == f"{API_PREFIX}/classification/active":
        return _result(
            HTTPStatus.OK,
            {
                "schema": CLASSIFICATION_ACTIVE_SCHEMA,
                "configured": state.config.classification is not None,
                "banner": safe_public_banner_dict(active_classification_banner(state.config)),
                "catalog_review_endpoint": "/classification/catalog",
                "active_change_model": "startup_config_env_cli",
            },
        )
    role_error = _require_role(session, ROLE_SECURITY_ADMIN)
    if role_error is not None:
        return role_error
    return _result(
        HTTPStatus.OK,
        {
            "schema": CLASSIFICATION_CATALOG_RESPONSE_SCHEMA,
            "catalog": classification_catalog_public_dict(
                state.config.classification.catalog_path
                if state.config.classification is not None
                else None
            ),
        },
    )


def _audit_response(
    state: ConsoleApiState,
    *,
    method: str,
    headers: dict[str, str] | None,
) -> ConsoleApiResult:
    store = _auth_store(state)
    if store is None:
        return _error(
            HTTPStatus.SERVICE_UNAVAILABLE,
            "auth_unavailable",
            "Authentication is not initialized.",
        )
    if method != "GET":
        return _error(
            HTTPStatus.METHOD_NOT_ALLOWED,
            "method_not_allowed",
            "Unsupported audit route.",
        )
    audit_session = _require_session(state, headers)
    if isinstance(audit_session, ConsoleApiResult):
        return audit_session
    role_error = _require_role(audit_session, ROLE_SECURITY_ADMIN)
    if role_error is not None:
        return role_error
    return _result(HTTPStatus.OK, audit_public_dict(store.list_audit_entries()))


def _audit_report_response(
    state: ConsoleApiState,
    *,
    method: str,
    headers: dict[str, str] | None,
) -> ConsoleApiResult:
    store = _auth_store(state)
    if store is None:
        return _error(
            HTTPStatus.SERVICE_UNAVAILABLE,
            "auth_unavailable",
            "Authentication is not initialized.",
        )
    if method != "GET":
        return _error(
            HTTPStatus.METHOD_NOT_ALLOWED,
            "method_not_allowed",
            "Unsupported audit report route.",
        )
    report_session = _require_session(state, headers)
    if isinstance(report_session, ConsoleApiResult):
        return report_session
    role_error = _require_role(report_session, ROLE_SECURITY_ADMIN)
    if role_error is not None:
        return role_error
    store.record_audit_event(
        session=report_session,
        action="report_exported",
        detail="audit report exported",
    )
    return _result(
        HTTPStatus.OK,
        _report_payload(
            state.config,
            report_name="audit",
            user=report_session.user.username,
            content=audit_public_dict(store.list_audit_entries()),
        ),
    )


def _alerts_action_response(  # noqa: PLR0911
    state: ConsoleApiState,
    path: str,
    *,
    method: str,
    headers: dict[str, str] | None,
    body: bytes,
) -> ConsoleApiResult:
    store = _auth_store(state)
    if store is None:
        return _error(
            HTTPStatus.SERVICE_UNAVAILABLE,
            "auth_unavailable",
            "Authentication is not initialized.",
        )
    session = _require_session(state, headers)
    if isinstance(session, ConsoleApiResult):
        return session
    role_error = _require_role(session, ROLE_OPERATOR)
    if role_error is not None:
        return role_error
    csrf_error = _require_csrf(headers, session)
    if csrf_error is not None:
        return csrf_error
    alert_id, action = _alert_action_from_path(path)
    if alert_id is None or action is None or method != "POST":
        return _error(
            HTTPStatus.METHOD_NOT_ALLOWED,
            "method_not_allowed",
            "Unsupported alert route.",
        )
    try:
        payload = _json_request_body(body)
    except (ValueError, json.JSONDecodeError, UnicodeDecodeError):
        return _error(HTTPStatus.BAD_REQUEST, "invalid_request", "Invalid alert request.")
    try:
        note = _safe_local_note(str(payload.get("note", ""))) if action == "notes" else None
    except ValueError:
        return _error(HTTPStatus.BAD_REQUEST, "invalid_note", "Invalid local note.")
    audit_action = "alert_note_added" if action == "notes" else "alert_acknowledged"
    detail = f"{audit_action}: {alert_id}"
    store.record_audit_event(session=session, action=audit_action, detail=detail)
    return _result(
        HTTPStatus.OK,
        {
            "schema": "nats_sinks.console.alert_action.v1",
            "alert_id": alert_id,
            "action": action,
            "status": "recorded",
            "note_recorded": note is not None,
        },
    )


def _admin_users_response(  # noqa: PLR0911
    state: ConsoleApiState,
    path: str,
    *,
    method: str,
    headers: dict[str, str] | None,
    body: bytes,
) -> ConsoleApiResult:
    # Route dispatch stays explicit so admin mutations share one authorization gate.
    store = _auth_store(state)
    if store is None:
        return _error(
            HTTPStatus.SERVICE_UNAVAILABLE,
            "auth_unavailable",
            "Authentication is not initialized.",
        )
    admin_session = _require_session(state, headers)
    if isinstance(admin_session, ConsoleApiResult):
        return admin_session
    role_error = _require_role(admin_session, ROLE_SECURITY_ADMIN)
    if role_error is not None:
        return role_error
    if path == f"{API_PREFIX}/admin/users" and method == "GET":
        return _result(
            HTTPStatus.OK,
            {
                "schema": "nats_sinks.console.users.v1",
                "users": [user_public_dict(user) for user in store.list_users()],
            },
        )
    csrf_error = _require_csrf(headers, admin_session)
    if csrf_error is not None:
        return csrf_error
    if path == f"{API_PREFIX}/admin/users" and method == "POST":
        try:
            payload = _json_request_body(body)
            user = store.create_user(
                username=str(payload.get("username", "")),
                password=str(payload.get("password", "")),
                role=str(payload.get("role", ROLE_OPERATOR)),
            )
        except (ConsoleAuthError, ValueError, json.JSONDecodeError, UnicodeDecodeError):
            return _error(HTTPStatus.BAD_REQUEST, "user_create_failed", "User creation failed.")
        return _result(
            HTTPStatus.CREATED,
            {"schema": "nats_sinks.console.users.v1", "user": user_public_dict(user)},
        )
    suffix = path.removeprefix(f"{API_PREFIX}/admin/users/")
    if suffix.endswith("/disable") and method == "POST":
        raw_user_id = suffix.removesuffix("/disable")
        try:
            store.disable_user(int(raw_user_id), actor=admin_session)
        except (ConsoleAuthError, ValueError):
            return _error(HTTPStatus.NOT_FOUND, "user_not_found", "User was not found.")
        return _result(HTTPStatus.OK, {"schema": "nats_sinks.console.users.v1", "disabled": True})
    return _error(HTTPStatus.METHOD_NOT_ALLOWED, "method_not_allowed", "Unsupported admin route.")


AdapterGetHandler = Callable[[ConsoleConfig], dict[str, Any]]


def _status_adapter_payload(config: ConsoleConfig) -> dict[str, Any]:
    metrics = current_metrics_view(config)
    return {
        "schema": "nats_sinks.console.status.v1",
        "version": __version__,
        "read_only": True,
        "delivery_controls_enabled": False,
        "metrics_status": metrics.status,
        "metrics_age_seconds": metrics.age_seconds,
        "config_status": active_config_view(config).status,
    }


def _active_config_adapter_payload(config: ConsoleConfig) -> dict[str, Any]:
    active = active_config_view(config)
    return {
        "schema": "nats_sinks.console.active_config.v1",
        "status": active.status,
        "config": active.payload,
        "fingerprint": active.fingerprint,
        "redacted_fingerprint": active.redacted_fingerprint,
        "source_path_name": active.source_path_name,
        "error": active.error,
        "raw_subjects_visible": False,
    }


def _metrics_current_adapter_payload(config: ConsoleConfig) -> dict[str, Any]:
    metrics = current_metrics_view(config)
    record_metric_history(config, metrics)
    return {
        "schema": "nats_sinks.console.metrics_current.v1",
        "status": metrics.status,
        "generated_at_epoch_seconds": metrics.generated_at_epoch_seconds,
        "age_seconds": metrics.age_seconds,
        "rows": list(metrics.rows),
        "error": metrics.error,
    }


def _report_payload(
    config: ConsoleConfig,
    *,
    report_name: str,
    user: str | None = None,
    content: dict[str, Any],
) -> dict[str, Any]:
    banner = safe_public_banner_dict(active_classification_banner(config))
    return {
        "schema": "nats_sinks.console.report.v1",
        "report": report_name,
        "generated_at_epoch_seconds": int(time.time()),
        "classification": banner,
        "environment_name": banner.get("environment_name"),
        "system_name": banner.get("system_name"),
        "generated_by": user,
        "content": content,
    }


def _config_report_payload(config: ConsoleConfig) -> dict[str, Any]:
    return _report_payload(
        config,
        report_name="config",
        content=_active_config_adapter_payload(config),
    )


def _metrics_report_payload(config: ConsoleConfig) -> dict[str, Any]:
    metrics = _metrics_current_adapter_payload(config)
    return _report_payload(
        config,
        report_name="metrics",
        content={"current": metrics, "history": metric_history_view(config)},
    )


def _alerts_report_payload(config: ConsoleConfig) -> dict[str, Any]:
    return _report_payload(config, report_name="alerts", content=alerts_view(config))


def _sinks_report_payload(config: ConsoleConfig) -> dict[str, Any]:
    return _report_payload(config, report_name="sinks", content=sink_inventory_view(config))


def _dlq_report_payload(config: ConsoleConfig) -> dict[str, Any]:
    return _report_payload(config, report_name="dlq", content=dlq_summary_view(config))


_ADAPTER_GET_ENDPOINTS: dict[str, AdapterGetHandler] = {
    f"{API_PREFIX}/status": _status_adapter_payload,
    f"{API_PREFIX}/config/active": _active_config_adapter_payload,
    f"{API_PREFIX}/metrics/current": _metrics_current_adapter_payload,
    f"{API_PREFIX}/metrics/history": metric_history_view,
    f"{API_PREFIX}/metrics/descriptions": lambda config: metrics_descriptions_view(),
    f"{API_PREFIX}/flows/graph": flow_graph_view,
    f"{API_PREFIX}/sinks": sink_inventory_view,
    f"{API_PREFIX}/alerts": alerts_view,
    f"{API_PREFIX}/dlq/summary": dlq_summary_view,
    f"{API_PREFIX}/observability/policy": observability_policy_view,
    f"{API_PREFIX}/reports/operational-snapshot": operational_snapshot_report,
    f"{API_PREFIX}/reports/config": _config_report_payload,
    f"{API_PREFIX}/reports/metrics": _metrics_report_payload,
    f"{API_PREFIX}/reports/alerts": _alerts_report_payload,
    f"{API_PREFIX}/reports/sinks": _sinks_report_payload,
    f"{API_PREFIX}/reports/dlq": _dlq_report_payload,
}


def _adapter_response(
    state: ConsoleApiState,
    path: str,
    *,
    method: str,
    headers: dict[str, str] | None,
) -> ConsoleApiResult:
    """Return authenticated read-only adapter responses."""

    if method != "GET":
        return _error(
            HTTPStatus.METHOD_NOT_ALLOWED,
            "method_not_allowed",
            "This console adapter endpoint is read-only in phase 1.",
        )
    session = _require_session(state, headers)
    if isinstance(session, ConsoleApiResult):
        return session
    handler = _ADAPTER_GET_ENDPOINTS.get(path)
    if handler is None:
        return _error(HTTPStatus.NOT_FOUND, "not_found", "Console API endpoint not found.")
    if path.startswith(f"{API_PREFIX}/reports/"):
        store = _auth_store(state)
        if store is not None:
            report_name = path.removeprefix(f"{API_PREFIX}/reports/")
            store.record_audit_event(
                session=session,
                action="report_exported",
                detail=f"{report_name} report exported",
            )
    return _result(HTTPStatus.OK, handler(state.config))


class ConsoleHttpServer(ThreadingHTTPServer):
    """Threaded local HTTP server that carries immutable API state."""

    daemon_threads = True

    def __init__(self, server_address: tuple[str, int], state: ConsoleApiState) -> None:
        self.state = state
        super().__init__(server_address, ConsoleRequestHandler)


class ConsoleRequestHandler(BaseHTTPRequestHandler):
    """Minimal JSON handler for the read-only phase-1 API skeleton."""

    server_version = "nats-sinks-console"
    sys_version = ""

    def do_GET(self) -> None:
        static_file = static_asset_for_path(self._state().config, self.path)
        if static_file is not None:
            self._send_static(static_file)
            return
        result = api_response_for_request(
            self._state(),
            self.path,
            method="GET",
            headers=dict(self.headers.items()),
        )
        self._send_json(result)

    def do_HEAD(self) -> None:
        static_file = static_asset_for_path(self._state().config, self.path)
        if static_file is not None:
            self._send_static_headers(static_file)
            return
        result = api_response_for_request(
            self._state(),
            self.path,
            method="GET",
            headers=dict(self.headers.items()),
        )
        body = _json_bytes(result.payload)
        self._send_headers(result.status, body_length=len(body), extra_headers=result.headers)

    def do_POST(self) -> None:
        content_length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(min(content_length, MAX_JSON_BODY_BYTES + 1))
        result = api_response_for_request(
            self._state(),
            self.path,
            method="POST",
            headers=dict(self.headers.items()),
            body=body,
        )
        self._send_json(result)

    def log_message(self, format_string: str, *args: object) -> None:
        """Suppress default request logs so local paths and query text stay quiet."""

    def _state(self) -> ConsoleApiState:
        server = cast(ConsoleHttpServer, self.server)
        return server.state

    def _send_headers(
        self,
        status: HTTPStatus,
        *,
        body_length: int,
        extra_headers: dict[str, str] | None = None,
        content_type: str = "application/json; charset=utf-8",
    ) -> None:
        self.send_response(status.value)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(body_length))
        for key, value in security_headers().items():
            self.send_header(key, value)
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.end_headers()

    def _send_json(self, result: ConsoleApiResult) -> None:
        body = _json_bytes(result.payload)
        self._send_headers(result.status, body_length=len(body), extra_headers=result.headers)
        self.wfile.write(body)

    def _send_static_headers(self, path: Path) -> None:
        if path.stat().st_size > MAX_STATIC_ASSET_BYTES:
            self._send_json(
                _error(
                    HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                    "static_asset_too_large",
                    "Static asset exceeds the local console size limit.",
                )
            )
            return
        self._send_headers(
            HTTPStatus.OK,
            body_length=path.stat().st_size,
            content_type=_static_content_type(path),
        )

    def _send_static(self, path: Path) -> None:
        if path.stat().st_size > MAX_STATIC_ASSET_BYTES:
            self._send_json(
                _error(
                    HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                    "static_asset_too_large",
                    "Static asset exceeds the local console size limit.",
                )
            )
            return
        body = path.read_bytes()
        self._send_headers(
            HTTPStatus.OK,
            body_length=len(body),
            content_type=_static_content_type(path),
        )
        self.wfile.write(body)


def _json_bytes(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def static_asset_for_path(config: ConsoleConfig, raw_path: str) -> Path | None:
    """Resolve a safe local frontend asset path for same-origin SPA hosting."""

    root = static_assets_root(config)
    if root is None:
        return None
    parsed = urlsplit(raw_path)
    request_path = unquote(parsed.path)
    if request_path == API_PREFIX or request_path.startswith(f"{API_PREFIX}/"):
        return None
    if ".." in Path(request_path.lstrip("/")).parts:
        return None

    root_resolved = root.resolve()
    candidate = _static_candidate(root_resolved, request_path)
    if candidate is not None:
        return candidate
    if Path(request_path).suffix:
        return None
    index = root_resolved / "index.html"
    return index if index.is_file() else None


def static_assets_root(config: ConsoleConfig) -> Path | None:
    """Return configured or packaged console assets without requiring Node.js."""

    if config.static_assets_path is not None:
        return config.static_assets_path
    return packaged_static_assets_path()


def packaged_static_assets_path() -> Path | None:
    """Return the installed console frontend bundle when the package carries one."""

    index = PACKAGED_STATIC_ASSETS / "index.html"
    return PACKAGED_STATIC_ASSETS if index.is_file() else None


def _static_candidate(root: Path, request_path: str) -> Path | None:
    relative = request_path.lstrip("/") or "index.html"
    parts = Path(relative).parts
    if any(part in {"", ".", ".."} for part in parts):
        return None
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def _static_content_type(path: Path) -> str:
    return STATIC_CONTENT_TYPES.get(path.suffix.lower(), "application/octet-stream")


def _alert_action_from_path(path: str) -> tuple[str | None, str | None]:
    suffix = path.removeprefix(f"{API_PREFIX}/alerts/")
    if suffix.endswith("/ack"):
        alert_id = suffix.removesuffix("/ack").strip("/")
        return (alert_id or None, "ack")
    if suffix.endswith("/notes"):
        alert_id = suffix.removesuffix("/notes").strip("/")
        return (alert_id or None, "notes")
    return None, None


def _safe_local_note(note: str) -> str:
    rendered = "".join(
        " " if ord(char) < ASCII_CONTROL_BOUNDARY or ord(char) == ASCII_DELETE else char
        for char in note
    )
    if not rendered.strip():
        raise ValueError("local note must not be empty")
    return rendered[:MAX_LOCAL_NOTE_LENGTH]


def serve_console_api(config: ConsoleConfig, *, config_path: Path) -> None:
    """Serve the local API until the process receives an interrupt."""

    auth_store = ConsoleAuthStore(config)
    auth_store.initialize()
    state = ConsoleApiState(config=config, config_path=config_path, auth_store=auth_store)
    server = ConsoleHttpServer((config.bind_host, config.port), state)
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()
