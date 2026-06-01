# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""Read-only local API skeleton for the optional admin console."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit

from nats_sinks import __version__
from nats_sinks.console.config import (
    ConsoleConfig,
    classification_banner_or_default,
    console_config_public_dict,
)

API_PREFIX = "/api/v1"
HEALTH_SCHEMA = "nats_sinks.console.health.v1"
BOOTSTRAP_SCHEMA = "nats_sinks.console.bootstrap.v1"
CLASSIFICATION_SCHEMA = "nats_sinks.console.classification.v1"
ERROR_SCHEMA = "nats_sinks.console.error.v1"


@dataclass(frozen=True)
class ConsoleApiState:
    """State shared by the local console API handler."""

    config: ConsoleConfig
    config_path: Path
    started_at_epoch_seconds: float = field(default_factory=time.time)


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
    banner = classification_banner_or_default(config)
    return {
        "schema": CLASSIFICATION_SCHEMA,
        "configured": config.classification is not None,
        "banner": banner.model_dump(mode="json"),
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
            "implemented": False,
            "implementation_issue": 436,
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

    parsed = urlsplit(raw_path)
    path = parsed.path.rstrip("/") or "/"
    if method != "GET":
        return (
            HTTPStatus.METHOD_NOT_ALLOWED,
            {
                "schema": ERROR_SCHEMA,
                "error": "method_not_allowed",
                "message": "This console endpoint is read-only in phase 1.",
            },
        )
    if path == f"{API_PREFIX}/healthz":
        return HTTPStatus.OK, health_response(state)
    if path == f"{API_PREFIX}/bootstrap":
        return HTTPStatus.OK, bootstrap_response(state)
    if path == f"{API_PREFIX}/classification":
        return HTTPStatus.OK, _classification_payload(state.config)
    if path == f"{API_PREFIX}/config/public":
        return HTTPStatus.OK, {
            "schema": "nats_sinks.console.config_public.v1",
            "config": console_config_public_dict(state.config),
        }
    return (
        HTTPStatus.NOT_FOUND,
        {
            "schema": ERROR_SCHEMA,
            "error": "not_found",
            "message": "Console API endpoint not found.",
        },
    )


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
        status, payload = api_response_for_path(self._state(), self.path, method="GET")
        self._send_json(status, payload)

    def do_HEAD(self) -> None:
        status, payload = api_response_for_path(self._state(), self.path, method="GET")
        body = _json_bytes(payload)
        self._send_headers(status, body_length=len(body))

    def do_POST(self) -> None:
        status, payload = api_response_for_path(self._state(), self.path, method="POST")
        self._send_json(status, payload)

    def log_message(self, format_string: str, *args: object) -> None:
        """Suppress default request logs so local paths and query text stay quiet."""

    def _state(self) -> ConsoleApiState:
        server = cast(ConsoleHttpServer, self.server)
        return server.state

    def _send_headers(self, status: HTTPStatus, *, body_length: int) -> None:
        self.send_response(status.value)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(body_length))
        for key, value in security_headers().items():
            self.send_header(key, value)
        self.end_headers()

    def _send_json(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
        body = _json_bytes(payload)
        self._send_headers(status, body_length=len(body))
        self.wfile.write(body)


def _json_bytes(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def serve_console_api(config: ConsoleConfig, *, config_path: Path) -> None:
    """Serve the local API until the process receives an interrupt."""

    state = ConsoleApiState(config=config, config_path=config_path)
    server = ConsoleHttpServer((config.bind_host, config.port), state)
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()
