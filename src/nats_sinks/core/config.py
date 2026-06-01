# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""JSON configuration models and safe loading helpers.

The configuration module is the single entry point for converting user-provided
configuration files into validated runtime objects.  Runtime configuration is
intentionally JSON-only: JSON has a small parsing surface, maps directly to the
Pydantic model tree, and avoids parser features that can surprise operators
during deployment.

The loader performs three tasks in a strict order.  First, it reads a UTF-8 JSON
document and verifies that the root value is an object.  Second, it applies a
small allow-list of environment variable overrides for values commonly injected
by deployment platforms.  Third, it validates the final structure with Pydantic
models using `extra="forbid"` on the core sections so misspelled keys fail fast.

This module also owns redaction for CLI output and logs.  It never resolves sink
passwords while rendering an effective configuration and it treats fields with
names such as password, token, secret, credentials, and private_key as sensitive.
"""

from __future__ import annotations

import base64
import binascii
import copy
import json
import math
import os
import re
from pathlib import Path
from typing import Any, Literal, cast
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic import ValidationError as PydanticValidationError

from nats_sinks.core.advisory import (
    DEFAULT_ADVISORY_MAX_PAYLOAD_BYTES,
    DEFAULT_ADVISORY_SUBJECTS,
    MAX_ADVISORY_PAYLOAD_BYTES,
    MAX_ADVISORY_SUBJECTS,
    validate_advisory_subject,
)
from nats_sinks.core.custody import (
    CUSTODY_SUPPORTED_ALGORITHMS,
    MAX_CUSTODY_KEY_ID_LENGTH,
    validate_custody_algorithm,
    validate_custody_key_id,
)
from nats_sinks.core.errors import ConfigurationError
from nats_sinks.core.errors import ValidationError as FrameworkValidationError
from nats_sinks.core.message_metadata import (
    DEFAULT_CLASSIFICATION_HEADER,
    DEFAULT_LABELS_HEADER,
    DEFAULT_PRIORITY_HEADER,
    LABEL_SEPARATOR,
    contains_ascii_control_characters,
    normalise_labels_value,
    normalise_metadata_value,
)
from nats_sinks.core.metadata_profiles import (
    MAX_OPERATOR_METADATA_PROFILE_ARRAY_ITEMS,
    MAX_OPERATOR_METADATA_PROFILE_DEPTH,
    MAX_OPERATOR_METADATA_PROFILE_ENUM_VALUES,
    MAX_OPERATOR_METADATA_PROFILE_FIELDS,
    MAX_OPERATOR_METADATA_PROFILE_OBJECT_FIELDS,
    MAX_OPERATOR_METADATA_PROFILE_STRING_LENGTH,
    MAX_OPERATOR_METADATA_PROFILES,
    OPERATOR_PROFILE_FIELD_TYPES,
    MetadataProfileFieldSpec,
    MetadataProfileRegistry,
    MetadataProfileSpec,
    validate_metadata_profile_field_name,
    validate_metadata_profile_name,
)
from nats_sinks.core.mission_metadata import (
    DEFAULT_MAX_MISSION_METADATA_BYTES,
    DEFAULT_MISSION_METADATA_HEADER,
    MAX_MISSION_METADATA_BYTES,
    normalize_mission_metadata_object,
)
from nats_sinks.core.security_labels import (
    DEFAULT_MAX_SECURITY_LABEL_BYTES,
    DEFAULT_SECURITY_LABELS_HEADER,
    MAX_SECURITY_LABEL_BYTES,
    normalize_security_label_profile,
)
from nats_sinks.core.subjects import matches_subject, validate_subject_pattern

SENSITIVE_KEY_PARTS = (
    "password",
    "token",
    "secret",
    "private_key",
    "credentials",
    "creds",
    "cert_file",
    "key_file",
    "nkey_seed",
    "key_b64",
    "key_material",
)
AES_256_KEY_BYTES = 32
MAX_ENCRYPTION_KEY_ID_LENGTH = 128
MAX_AUTHENTICITY_KEY_ID_LENGTH = 128
MAX_AUTHENTICITY_SIGNATURE_LENGTH = 1024
MIN_HMAC_SHA256_KEY_BYTES = 32
MAX_HMAC_SHA256_KEY_BYTES = 1024
ED25519_PUBLIC_KEY_BYTES = 32
AUTHENTICITY_SIGNED_FIELDS = frozenset(
    {
        "subject",
        "message_id",
        "priority",
        "classification",
        "labels",
        "mission_metadata",
        "security_labels",
    }
)
DEFAULT_AUTHENTICITY_SIGNED_FIELDS = ("subject", "message_id")
MAX_CONFIG_BYTES = 1_048_576
NATS_ALLOWED_URL_SCHEMES = frozenset({"nats", "tls", "ws", "wss"})
NATS_WEBSOCKET_URL_SCHEMES = frozenset({"ws", "wss"})
NATS_NON_WEBSOCKET_URL_SCHEMES = frozenset({"nats", "tls"})
MAX_CONSUMER_FILTER_SUBJECTS = 64
MAX_CONSUMER_BACKOFF_ENTRIES = 128
MAX_CONSUMER_BACKOFF_SECONDS = 604_800
MAX_CONSUMER_METADATA_KEYS = 32
MAX_CONSUMER_METADATA_KEY_LENGTH = 128
MAX_CONSUMER_METADATA_VALUE_LENGTH = 512
MAX_PUSH_PENDING_MESSAGES = 1_000_000
DEFAULT_PUSH_PENDING_MESSAGES = 1024
MAX_PUSH_PENDING_BYTES = 268_435_456
DEFAULT_PUSH_PENDING_BYTES = 67_108_864
MAX_PUSH_IDLE_HEARTBEAT_SECONDS = 3600
MAX_PUSH_DRAIN_TIMEOUT_MS = 600_000
MAX_IN_PROGRESS_INTERVAL_MS = 3_600_000
MAX_IN_PROGRESS_HEARTBEATS = 10_000
MAX_IN_PROGRESS_SHUTDOWN_TIMEOUT_MS = 60_000
MAX_MISSION_METADATA_PROFILE_VERSION_LENGTH = 64
IN_PROGRESS_ACK_WAIT_SAFETY_RATIO = 0.8
CONSUMER_METADATA_KEY_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.:/-]{0,127}$")
PUSH_DELIVER_GROUP_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}$")
PRIORITY_LANE_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
PRE_SINK_POLICY_MISSION_KEY_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]{0,127}$")
WEBSOCKET_HEADER_NAME_RE = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]{1,128}$")
WEBSOCKET_HEADER_ENV_RE = re.compile(r"^[A-Z_][A-Z0-9_]{0,127}$")
ASCII_CONTROL_MAX = 31
ASCII_DELETE = 127
MAX_WEBSOCKET_HEADERS = 32
MAX_WEBSOCKET_HEADER_VALUE_LENGTH = 2048
WEBSOCKET_DANGEROUS_HEADERS = frozenset(
    {
        "connection",
        "content-length",
        "host",
        "sec-websocket-accept",
        "sec-websocket-extensions",
        "sec-websocket-key",
        "sec-websocket-protocol",
        "sec-websocket-version",
        "transfer-encoding",
        "upgrade",
    }
)
WEBSOCKET_ENV_ONLY_HEADERS = frozenset(
    {
        "authorization",
        "cookie",
        "proxy-authorization",
        "x-api-key",
        "x-auth-token",
    }
)
ROUTING_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]{0,127}$")
FanoutAckGateSinkType = Literal[
    "coherence",
    "file",
    "http",
    "mysql",
    "oci_object_storage",
    "oracle",
    "oracle_nosql",
    "s3",
    "spool",
]
MAX_ROUTING_ROUTES = 128
MAX_ROUTING_TARGETS = 64
MAX_ROUTING_MATCH_VALUES = 64
MAX_ROUTING_HEADERS = 16
MAX_ROUTING_VALUE_LENGTH = 512
MAX_FANOUT_OPTIONAL_WAIT_MS = 60_000
MAX_FANOUT_OPTIONAL_TIMEOUT_MS = 300_000
FANOUT_ACK_GATE_SINK_TYPES = frozenset(
    {
        "coherence",
        "file",
        "http",
        "mysql",
        "oci_object_storage",
        "oracle",
        "oracle_nosql",
        "s3",
        "spool",
    }
)
FANOUT_OPTIONAL_ACK_DEFAULTS: dict[str, dict[str, int]] = {
    "coherence": {"minimum_wait_ms": 1_000, "timeout_ms": 5_000},
    "file": {"minimum_wait_ms": 100, "timeout_ms": 1_000},
    "http": {"minimum_wait_ms": 1_000, "timeout_ms": 5_000},
    "mysql": {"minimum_wait_ms": 1_000, "timeout_ms": 5_000},
    "oci_object_storage": {"minimum_wait_ms": 1_000, "timeout_ms": 5_000},
    "oracle": {"minimum_wait_ms": 1_000, "timeout_ms": 5_000},
    "oracle_nosql": {"minimum_wait_ms": 1_000, "timeout_ms": 5_000},
    "s3": {"minimum_wait_ms": 1_000, "timeout_ms": 5_000},
    "spool": {"minimum_wait_ms": 100, "timeout_ms": 1_000},
}
ROUTING_SENSITIVE_HEADER_NAMES = frozenset(
    {
        "authorization",
        "cookie",
        "proxy-authorization",
        "x-api-key",
        "x-auth-token",
    }
)
MAX_NAMED_SINKS = 64
MAX_POLICY_LABEL_LENGTH = 128
MAX_POLICY_PAYLOAD_BYTES = 1_073_741_824
DEFAULT_SIZE_POLICY_MAX_PAYLOAD_BYTES = 16_777_216
DEFAULT_SIZE_POLICY_MAX_HEADERS_BYTES = 65_536
DEFAULT_SIZE_POLICY_MAX_STANDARD_METADATA_BYTES = 262_144
DEFAULT_SIZE_POLICY_MAX_NORMALIZED_RECORD_BYTES = 20_971_520
MAX_SIZE_POLICY_BYTES = 1_073_741_824
MAX_SIZE_POLICY_COUNT = 1_000_000
SINK_PLUGIN_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
MAX_SINK_PLUGIN_NAMES = 32
POLICY_SECRET_KEY_PARTS = (
    "password",
    "passwd",
    "pwd",
    "token",
    "secret",
    "private_key",
    "credential",
    "api_key",
    "key_material",
)


def _validate_nats_server_url(value: str, *, field: str) -> str:
    """Validate a NATS client URL with an explicit transport allow list."""

    rendered = value.strip()
    if not rendered:
        raise ValueError(f"{field} must not be empty")
    if "\x00" in rendered or "\n" in rendered or "\r" in rendered:
        raise ValueError(f"{field} must not contain control characters")
    parsed = urlsplit(rendered)
    if parsed.scheme not in NATS_ALLOWED_URL_SCHEMES:
        allowed = ", ".join(sorted(NATS_ALLOWED_URL_SCHEMES))
        raise ValueError(f"{field} must use one of these schemes: {allowed}")
    if not parsed.netloc:
        raise ValueError(f"{field} must include a host")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError(
            f"{field} must not include credentials; use nats.user, nats.password_env, "
            "nats.token_env, nats.creds_file, or nats.nkey_seed_file instead"
        )
    return rendered


def _validate_nats_identity_path(value: str | None, *, field: str) -> str | None:
    """Validate file path fields that point at NATS identity or TLS material.

    The configuration loader intentionally does not require these files to
    exist.  In Kubernetes, systemd, and container deployments the files may be
    mounted only at runtime.  The boundary still validates the string shape so
    control characters, invisible whitespace, and empty paths cannot flow into
    TLS or authentication setup.
    """

    if value is None:
        return None
    rendered = value.strip()
    if not rendered:
        raise ValueError(f"{field} must not be empty")
    if rendered != value:
        raise ValueError(f"{field} must not have surrounding whitespace")
    if any(
        ord(character) <= ASCII_CONTROL_MAX or ord(character) == ASCII_DELETE
        for character in rendered
    ):
        raise ValueError(f"{field} must not contain control characters")
    return rendered


def _nats_url_scheme(value: str) -> str:
    """Return the already-validated NATS URL scheme."""

    return urlsplit(value).scheme


def _validate_websocket_transport_mix(urls: list[str]) -> None:
    """Reject seed lists that mix WebSocket and non-WebSocket transports.

    `nats-py` selects different transport implementations for WebSocket and
    normal TCP/TLS connections.  Rejecting mixed seed lists before connection
    setup gives operators a deterministic error instead of a late transport
    failure after startup begins.
    """

    schemes = {_nats_url_scheme(url) for url in urls}
    if schemes & NATS_WEBSOCKET_URL_SCHEMES and schemes & NATS_NON_WEBSOCKET_URL_SCHEMES:
        raise ValueError(
            "nats.urls must not mix WebSocket transports (ws or wss) with "
            "non-WebSocket transports (nats or tls)"
        )


def _is_websocket_transport(urls: list[str]) -> bool:
    """Return true when the effective NATS seed list uses WebSocket transport."""

    return any(_nats_url_scheme(url) in NATS_WEBSOCKET_URL_SCHEMES for url in urls)


def _validate_websocket_header_name(name: str, *, source: str) -> str:
    """Validate one WebSocket connection header name.

    The value is sent during the WebSocket handshake and may be logged by
    proxies outside this process, so the project keeps the accepted grammar
    intentionally narrow and rejects protocol-owned headers.
    """

    rendered = name.strip()
    if rendered != name or not WEBSOCKET_HEADER_NAME_RE.fullmatch(rendered):
        raise ValueError(
            f"{source} header names must be HTTP token names without surrounding whitespace"
        )
    if rendered.casefold() in WEBSOCKET_DANGEROUS_HEADERS:
        raise ValueError(f"{source} must not configure WebSocket protocol header {rendered!r}")
    return rendered


def _validate_websocket_header_value(value: str, *, source: str) -> str:
    """Validate one WebSocket connection header value."""

    if len(value) > MAX_WEBSOCKET_HEADER_VALUE_LENGTH:
        raise ValueError(
            f"{source} values must be at most {MAX_WEBSOCKET_HEADER_VALUE_LENGTH} characters"
        )
    if any(ord(char) <= ASCII_CONTROL_MAX or ord(char) == ASCII_DELETE for char in value):
        raise ValueError(f"{source} values must not contain control characters")
    if value.strip() != value:
        raise ValueError(f"{source} values must not have surrounding whitespace")
    return value


def _validate_metadata_header_name(value: str, *, source: str) -> str:
    """Validate an operator-configured metadata header name.

    Metadata header names are user-controlled configuration. The runtime keeps
    the accepted grammar deliberately simple: trim surrounding whitespace,
    reject empty names, and reject every ASCII control character so extraction
    remains predictable and safe to audit.
    """

    rendered = value.strip()
    if not rendered:
        raise ValueError(f"{source} must not be empty")
    if contains_ascii_control_characters(rendered):
        raise ValueError(f"{source} must not contain control characters")
    return rendered


def _normalize_metadata_default(value: object, *, source: str) -> str | None:
    """Normalize and validate one configured scalar message metadata default."""

    normalized = normalise_metadata_value(value)
    if normalized is None:
        return None
    if contains_ascii_control_characters(normalized):
        raise ValueError(f"{source} must not contain control characters")
    return normalized


def _normalize_configured_labels(value: object, *, source: str) -> tuple[str, ...]:
    """Normalize configured labels while rejecting ambiguous list items.

    Strings may use the documented semicolon-separated form.  When an operator
    supplies labels as a JSON array, each array item already represents one
    label, so accepting a semicolon inside an item would make scalar storage
    ambiguous.  The check is therefore stricter for array input while preserving
    the documented string shorthand.
    """

    if isinstance(value, (list, tuple, set, frozenset)):
        for item in value:
            rendered = normalise_metadata_value(item)
            if rendered is None:
                continue
            if LABEL_SEPARATOR in rendered:
                raise ValueError(f"{source} list items must not contain the semicolon separator")

    labels = normalise_labels_value(value)
    for label in labels:
        if contains_ascii_control_characters(label):
            raise ValueError(f"{source} must not contain control characters")
    return labels


def _normalize_route_scalar_values(value: object, *, source: str) -> tuple[str, ...]:
    """Normalize exact-match routing values and reject ambiguous input.

    Route policies are evaluated for every message in the hot path.  Keeping
    values as bounded exact strings makes the policy easy to audit and avoids
    the denial-of-service risks of user-provided regular expressions.
    """

    if value is None:
        return ()
    if isinstance(value, str):
        raw_values = [value]
    elif isinstance(value, (list, tuple, set, frozenset)):
        raw_values = list(value)
    else:
        raise ValueError(f"{source} must be a string or a list of strings")

    normalized: list[str] = []
    seen: set[str] = set()
    for item in raw_values:
        rendered = normalise_metadata_value(item)
        if rendered is None:
            raise ValueError(f"{source} entries must not be empty")
        if contains_ascii_control_characters(rendered):
            raise ValueError(f"{source} entries must not contain control characters")
        if len(rendered) > MAX_ROUTING_VALUE_LENGTH:
            raise ValueError(
                f"{source} entries must be at most {MAX_ROUTING_VALUE_LENGTH} characters"
            )
        if rendered in seen:
            continue
        seen.add(rendered)
        normalized.append(rendered)

    if len(normalized) > MAX_ROUTING_MATCH_VALUES:
        raise ValueError(f"{source} supports at most {MAX_ROUTING_MATCH_VALUES} values")
    return tuple(normalized)


def _normalize_route_labels(value: object, *, source: str) -> tuple[str, ...]:
    """Normalize configured routing labels with route-specific value limits."""

    labels = _normalize_configured_labels(value, source=source)
    for label in labels:
        if len(label) > MAX_POLICY_LABEL_LENGTH:
            raise ValueError(
                f"{source} entries must be at most {MAX_POLICY_LABEL_LENGTH} characters"
            )
    if len(labels) > MAX_ROUTING_MATCH_VALUES:
        raise ValueError(f"{source} supports at most {MAX_ROUTING_MATCH_VALUES} values")
    return labels


def _normalize_routing_name(value: object, *, source: str) -> str:
    """Validate route and target identifiers without treating them as secrets."""

    if not isinstance(value, str):
        raise ValueError(f"{source} must be a string")
    rendered = value.strip()
    if rendered != value or not ROUTING_NAME_RE.fullmatch(rendered):
        raise ValueError(
            f"{source} must start with a letter and contain only letters, digits, "
            "'.', '_', ':', or '-'"
        )
    if contains_ascii_control_characters(rendered):
        raise ValueError(f"{source} must not contain control characters")
    return rendered


def _normalize_sink_instance_name(value: object, *, source: str) -> str:
    """Validate one named sink instance used by route targets.

    Named sinks intentionally share the route-target grammar. That keeps
    operator-facing references stable across config validation, route reports,
    and fan-out execution without letting path-like or expression-like values
    into the runtime model.
    """

    return _normalize_routing_name(value, source=source)


def _normalize_route_target_configs(
    value: object,
    *,
    source: str,
) -> tuple[RouteTargetConfig, ...]:
    """Normalize one route's logical sink target policy list."""

    raw_targets: list[object]
    if isinstance(value, str):
        raw_targets = [value]
    elif isinstance(value, dict):
        raw_targets = [value]
    elif isinstance(value, (list, tuple, set, frozenset)):
        raw_targets = list(value)
    else:
        raise ValueError(f"{source} must be a string, object, or list of targets")
    if not raw_targets:
        raise ValueError(f"{source} must contain at least one target")
    if len(raw_targets) > MAX_ROUTING_TARGETS:
        raise ValueError(f"{source} supports at most {MAX_ROUTING_TARGETS} names")

    normalized: list[RouteTargetConfig] = []
    seen: set[str] = set()
    for item in raw_targets:
        if isinstance(item, str):
            target = RouteTargetConfig(sink=item)
        elif isinstance(item, dict):
            target = RouteTargetConfig.model_validate(item)
        else:
            raise ValueError(f"{source} entries must be strings or target objects")
        if target.sink in seen:
            raise ValueError(f"{source} contains duplicate target {target.sink!r}")
        seen.add(target.sink)
        normalized.append(target)
    return tuple(normalized)


def _raw_route_target_names(value: object) -> tuple[str, ...]:
    """Extract target names from raw JSON routing config before Pydantic routing validation."""

    raw_targets: list[object]
    if value is None:
        return ()
    if isinstance(value, str):
        raw_targets = [value]
    elif isinstance(value, dict):
        raw_targets = [value]
    elif isinstance(value, list | tuple):
        raw_targets = list(value)
    else:
        return ()

    names: list[str] = []
    for item in raw_targets:
        if isinstance(item, str):
            names.append(item)
        elif isinstance(item, dict):
            raw_name = item.get("sink")
            if isinstance(raw_name, str):
                names.append(raw_name)
    return tuple(names)


def _raw_routing_target_names(raw_routing: object) -> tuple[str, ...]:
    """Collect raw target names for AppConfig-level named-sink enrichment."""

    if not isinstance(raw_routing, dict):
        return ()
    names: list[str] = list(_raw_route_target_names(raw_routing.get("default_targets")))
    raw_routes = raw_routing.get("routes")
    if isinstance(raw_routes, list | tuple):
        for route in raw_routes:
            if isinstance(route, dict):
                names.extend(_raw_route_target_names(route.get("targets")))
    return tuple(names)


def _inline_fanout_routing_from_sink(
    prepared_sink: dict[str, object],
    raw_sinks: object,
) -> dict[str, object] | None:
    """Pop compact fan-out route fields from `sink` into a routing section."""

    inline_fields = {
        "routes": prepared_sink.pop("routes", None),
        "route_match_mode": prepared_sink.pop("route_match_mode", None),
        "no_match": prepared_sink.pop("no_match", None),
        "default_targets": prepared_sink.pop("default_targets", None),
        "target_sink_types": prepared_sink.pop("target_sink_types", None),
    }
    if not any(value is not None for value in inline_fields.values()):
        return None

    inline_routing: dict[str, object] = {"enabled": True}
    field_map = {
        "route_match_mode": "mode",
        "no_match": "no_match",
        "default_targets": "default_targets",
        "target_sink_types": "target_sink_types",
        "routes": "routes",
    }
    for source, target in field_map.items():
        value = inline_fields[source]
        if value is not None:
            inline_routing[target] = value

    if inline_fields["target_sink_types"] is None:
        inferred = _infer_inline_fanout_target_sink_types(raw_sinks, inline_routing)
        if inferred:
            inline_routing["target_sink_types"] = inferred
    return inline_routing


def _infer_inline_fanout_target_sink_types(
    raw_sinks: object,
    raw_routing: object,
) -> dict[str, str]:
    """Infer ACK-gate sink types for compact fan-out configs."""

    if not isinstance(raw_sinks, dict):
        return {}
    inferred_types: dict[str, str] = {}
    for raw_name, raw_child_sink in raw_sinks.items():
        if not isinstance(raw_name, str) or not isinstance(raw_child_sink, dict):
            continue
        raw_child_type = raw_child_sink.get("type")
        if not isinstance(raw_child_type, str):
            continue
        child_type = raw_child_type.strip().lower()
        if child_type in FANOUT_ACK_GATE_SINK_TYPES:
            inferred_types[raw_name] = child_type
    return {
        target_name: inferred_types[target_name]
        for target_name in _raw_routing_target_names(raw_routing)
        if target_name in inferred_types
    }


def _validate_fanout_wait_ms(value: object, *, source: str, maximum: int) -> int | None:
    """Validate bounded wait settings without accepting implicit coercion."""

    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{source} must be an integer number of milliseconds")
    if value < 0:
        raise ValueError(f"{source} must not be negative")
    if value > maximum:
        raise ValueError(f"{source} must not exceed {maximum} milliseconds")
    return value


def _validate_routing_header_name(value: object, *, source: str) -> str:
    """Validate one route-match header name.

    Route matching can look at explicitly configured headers, but it must not
    encourage policy decisions based on secret-bearing headers.  Operators who
    need a sensitive signal should publish a separate non-secret routing hint.
    """

    if not isinstance(value, str):
        raise ValueError(f"{source} header name must be a string")
    rendered = value.strip()
    if rendered != value or not WEBSOCKET_HEADER_NAME_RE.fullmatch(rendered):
        raise ValueError(f"{source} header name must be an HTTP token name")
    lowered = rendered.casefold()
    if lowered in WEBSOCKET_DANGEROUS_HEADERS:
        raise ValueError(f"{source} must not match protocol-owned header {rendered!r}")
    if lowered in ROUTING_SENSITIVE_HEADER_NAMES:
        raise ValueError(
            f"{source} must not match secret-bearing header {rendered!r}; "
            "publish a non-secret routing hint instead"
        )
    return rendered


def _validate_websocket_header_env_name(value: str, *, source: str) -> str:
    """Validate an environment variable name used as a header value source."""

    rendered = value.strip()
    if rendered != value or not WEBSOCKET_HEADER_ENV_RE.fullmatch(rendered):
        raise ValueError(
            f"{source} environment variable names must use uppercase letters, digits, or '_'"
        )
    return rendered


def _validate_websocket_header_mapping(
    value: object,
    *,
    source: str,
    env_values: bool,
) -> dict[str, str]:
    """Validate direct or environment-sourced WebSocket header configuration."""

    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{source} must be an object with header names as keys")
    if len(value) > MAX_WEBSOCKET_HEADERS:
        raise ValueError(f"{source} supports at most {MAX_WEBSOCKET_HEADERS} headers")

    rendered: dict[str, str] = {}
    seen: set[str] = set()
    for raw_name, raw_value in value.items():
        if not isinstance(raw_name, str) or not isinstance(raw_value, str):
            raise ValueError(f"{source} header names and values must be strings")
        name = _validate_websocket_header_name(raw_name, source=source)
        lowered_name = name.casefold()
        if lowered_name in seen:
            raise ValueError(f"{source} must not contain duplicate header names")
        if not env_values and lowered_name in WEBSOCKET_ENV_ONLY_HEADERS:
            raise ValueError(
                f"{source}.{name} must use nats.websocket_headers_env so the value "
                "comes from the runtime environment and is redacted everywhere"
            )
        seen.add(lowered_name)
        rendered[name] = (
            _validate_websocket_header_env_name(raw_value, source=f"{source}.{name}")
            if env_values
            else _validate_websocket_header_value(raw_value, source=f"{source}.{name}")
        )
    return rendered


def _decode_aes_256_key(value: str, *, source: str) -> bytes:
    """Decode base64 AES key material and require a 256-bit key.

    The runtime stores crypto material outside normal configuration whenever
    possible.  Direct key values are still supported for tests and controlled
    environments, but they are validated eagerly so malformed material fails
    before the runner begins processing JetStream messages.
    """

    try:
        decoded = base64.b64decode(value.encode("ascii"), validate=True)
    except (UnicodeEncodeError, binascii.Error) as exc:
        raise ConfigurationError(f"{source} must be base64 encoded") from exc
    if len(decoded) != AES_256_KEY_BYTES:
        raise ConfigurationError(f"{source} must decode to exactly 32 bytes for AES-256")
    return decoded


def _decode_authenticity_key(
    value: str,
    *,
    algorithm: str,
    source: str,
) -> bytes:
    """Decode and bound message-authenticity verification key material.

    HMAC-SHA256 uses a shared secret and Ed25519 uses a public verification
    key.  Both values cross the configuration trust boundary as base64 text, so
    they are validated before the runner starts.  The decoded material is never
    logged or included in public issue comments.
    """

    try:
        decoded = base64.b64decode(value.encode("ascii"), validate=True)
    except (UnicodeEncodeError, binascii.Error) as exc:
        raise ConfigurationError(f"{source} must be base64 encoded") from exc
    if algorithm == "hmac-sha256":
        if not MIN_HMAC_SHA256_KEY_BYTES <= len(decoded) <= MAX_HMAC_SHA256_KEY_BYTES:
            raise ConfigurationError(
                f"{source} must decode to {MIN_HMAC_SHA256_KEY_BYTES}-"
                f"{MAX_HMAC_SHA256_KEY_BYTES} bytes for HMAC-SHA256"
            )
    elif algorithm == "ed25519":
        if len(decoded) != ED25519_PUBLIC_KEY_BYTES:
            raise ConfigurationError(
                f"{source} must decode to exactly {ED25519_PUBLIC_KEY_BYTES} bytes "
                "for Ed25519 public keys"
            )
    else:
        raise ConfigurationError("message_authenticity algorithm is not supported")
    return decoded


class NatsConfig(BaseModel):
    """NATS and JetStream connection configuration.

    Authentication fields map directly to supported `nats-py` connection
    options.  The preferred production shape keeps secret values out of the JSON
    file by using `password_env` or `token_env`; the process resolves those
    variables only when constructing a live NATS connection.  Redacted
    configuration output therefore shows the variable names without printing
    resolved secret values.

    Bcrypted passwords and tokens are a NATS server-side storage detail.  A
    client still authenticates with the clear-text value, ideally read from a
    secret manager or environment variable and always protected in transit with
    TLS.
    """

    model_config = ConfigDict(extra="forbid")

    url: str = "nats://localhost:4222"
    urls: list[str] = Field(default_factory=list)
    stream: str
    consumer: str
    subject: str
    durable: bool = True
    name: str | None = None
    user: str | None = None
    password: str | None = None
    password_env: str | None = None
    token: str | None = None
    token_env: str | None = None
    creds_file: str | None = None
    nkey_seed_file: str | None = None
    tls_ca_file: str | None = None
    tls_cert_file: str | None = None
    tls_key_file: str | None = None
    tls_verify: bool = True
    websocket_headers: dict[str, str] = Field(default_factory=dict)
    websocket_headers_env: dict[str, str] = Field(default_factory=dict)
    # Keep server-side echo suppression opt-in so ordinary JetStream pull
    # consumers preserve the same connection behavior unless an operator has a
    # specific same-connection publish/subscribe reason to enable it.
    no_echo: bool = False
    allow_reconnect: bool = True
    connect_timeout_seconds: int = Field(default=2, ge=1, le=300)
    reconnect_time_wait_seconds: int = Field(default=2, ge=0, le=3600)
    max_reconnect_attempts: int = Field(default=60, ge=-1, le=1_000_000)
    ping_interval_seconds: int = Field(default=120, ge=1, le=3600)
    max_outstanding_pings: int = Field(default=2, ge=1, le=100)
    pending_size_bytes: int = Field(default=2_097_152, ge=1024, le=1_073_741_824)
    drain_timeout_seconds: int = Field(default=30, ge=1, le=3600)

    @model_validator(mode="after")
    def validate_secret_sources(self) -> NatsConfig:
        """Reject ambiguous secret sources and incomplete TLS key settings."""

        if self.password is not None and self.password_env is not None:
            raise ValueError("configure either nats.password or nats.password_env, not both")
        if self.token is not None and self.token_env is not None:
            raise ValueError("configure either nats.token or nats.token_env, not both")
        has_password_source = self.password is not None or self.password_env is not None
        has_user_password_auth = self.user is not None or has_password_source
        if has_password_source and self.user is None:
            raise ValueError("nats.user is required when nats.password or nats.password_env is set")
        if self.user is not None and not has_password_source:
            raise ValueError("nats.password or nats.password_env is required when nats.user is set")
        auth_modes = [
            has_user_password_auth,
            self.token is not None or self.token_env is not None,
            self.creds_file is not None,
            self.nkey_seed_file is not None,
        ]
        if sum(1 for enabled in auth_modes if enabled) > 1:
            raise ValueError("configure a single NATS authentication method")
        if self.tls_key_file is not None and self.tls_cert_file is None:
            raise ValueError("nats.tls_key_file requires nats.tls_cert_file")
        effective_urls = self.urls or [self.url]
        _validate_websocket_transport_mix(effective_urls)
        if (self.websocket_headers or self.websocket_headers_env) and not _is_websocket_transport(
            effective_urls
        ):
            raise ValueError(
                "nats.websocket_headers and nats.websocket_headers_env require ws:// "
                "or wss:// transport"
            )
        header_names = {name.casefold() for name in self.websocket_headers}
        header_env_names = {name.casefold() for name in self.websocket_headers_env}
        duplicates = sorted(header_names & header_env_names)
        if duplicates:
            joined = ", ".join(duplicates)
            raise ValueError(
                "nats.websocket_headers and nats.websocket_headers_env must not "
                f"configure the same header twice: {joined}"
            )
        return self

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        """Reject empty or control-character NATS URLs before connection setup."""

        return _validate_nats_server_url(value, field="nats.url")

    @field_validator("urls")
    @classmethod
    def validate_urls(cls, value: list[str]) -> list[str]:
        """Validate optional NATS seed URLs while preserving configured order."""

        rendered_urls: list[str] = []
        for item in value:
            rendered_urls.append(_validate_nats_server_url(item, field="nats.urls"))
        return rendered_urls

    @field_validator(
        "creds_file",
        "nkey_seed_file",
        "tls_ca_file",
        "tls_cert_file",
        "tls_key_file",
    )
    @classmethod
    def validate_identity_file_path(cls, value: str | None, info: Any) -> str | None:
        """Validate optional paths to NATS identity and TLS files.

        File existence is checked later by `nats-py` or `ssl` when a live
        connection is opened.  Keeping path validation here still gives users a
        deterministic configuration error for malformed values while allowing
        runtime-mounted secret files.
        """

        return _validate_nats_identity_path(value, field=f"nats.{info.field_name}")

    @field_validator("websocket_headers", mode="before")
    @classmethod
    def validate_websocket_headers(cls, value: object) -> dict[str, str]:
        """Validate non-sensitive WebSocket headers declared directly in JSON."""

        return _validate_websocket_header_mapping(
            value,
            source="nats.websocket_headers",
            env_values=False,
        )

    @field_validator("websocket_headers_env", mode="before")
    @classmethod
    def validate_websocket_headers_env(cls, value: object) -> dict[str, str]:
        """Validate WebSocket headers whose values are resolved from env vars."""

        return _validate_websocket_header_mapping(
            value,
            source="nats.websocket_headers_env",
            env_values=True,
        )

    def resolve_password(self) -> str | None:
        """Resolve the NATS password only when opening a connection."""

        if self.password is not None:
            return self.password
        if self.password_env is None:
            return None
        password = os.getenv(self.password_env)
        if password is None:
            raise ConfigurationError(f"environment variable {self.password_env} is not set")
        return password

    def resolve_token(self) -> str | None:
        """Resolve the NATS token only when opening a connection."""

        if self.token is not None:
            return self.token
        if self.token_env is None:
            return None
        token = os.getenv(self.token_env)
        if token is None:
            raise ConfigurationError(f"environment variable {self.token_env} is not set")
        return token

    def resolve_websocket_headers(self) -> dict[str, str]:
        """Resolve and validate optional WebSocket connection headers.

        Direct headers are intended for non-sensitive routing hints.  Sensitive
        values, such as authorization material expected by a reverse proxy,
        should use `websocket_headers_env` so the JSON configuration and
        redacted effective configuration never contain the value.
        """

        headers = dict(self.websocket_headers)
        for name, env_name in self.websocket_headers_env.items():
            value = os.getenv(env_name)
            if value is None:
                raise ConfigurationError(f"environment variable {env_name} is not set")
            headers[name] = _validate_websocket_header_value(
                value,
                source=f"environment variable {env_name}",
            )
        return headers


class ConsumerManagementConfig(BaseModel):
    """How the runner prepares the durable JetStream pull consumer.

    Consumer configuration is part of the delivery contract.  The default mode
    preserves the existing "create the durable consumer when it is missing"
    behavior, but it now makes that behavior explicit and validates compatible
    existing consumers before fetching messages.  Operators that pre-create
    consumers with a separate administrative identity can choose `bind_only`.
    """

    model_config = ConfigDict(extra="forbid")

    mode: Literal["bind_only", "create_if_missing", "reconcile"] = "create_if_missing"
    filter_subjects: tuple[str, ...] = Field(default_factory=tuple)
    deliver_policy: Literal["all", "last", "new", "last_per_subject"] = "all"
    replay_policy: Literal["instant", "original"] = "instant"
    ack_wait_seconds: float | None = Field(default=None, gt=0, le=86_400)
    max_deliver: int | None = Field(default=None, ge=1, le=1_000_000)
    backoff_seconds: tuple[float, ...] | None = None
    max_ack_pending: int | None = Field(default=None, ge=1, le=1_000_000)
    max_waiting: int | None = Field(default=None, ge=1, le=1_000_000)
    headers_only: bool | None = None
    num_replicas: int | None = Field(default=None, ge=0, le=5)
    memory_storage: bool | None = None
    metadata: dict[str, str] = Field(default_factory=dict)

    @field_validator("filter_subjects", mode="before")
    @classmethod
    def normalize_filter_subjects(cls, value: object) -> tuple[str, ...]:
        """Validate optional multi-filter subject lists before startup."""

        if value is None:
            return ()
        if not isinstance(value, (list, tuple)):
            raise ValueError("consumer_management.filter_subjects must be a list of NATS subjects")
        if len(value) > MAX_CONSUMER_FILTER_SUBJECTS:
            raise ValueError(
                "consumer_management.filter_subjects supports at most "
                f"{MAX_CONSUMER_FILTER_SUBJECTS} entries"
            )
        rendered: list[str] = []
        seen: set[str] = set()
        for item in value:
            subject = validate_subject_pattern(item)
            if subject in seen:
                raise ValueError(f"duplicate consumer_management.filter_subjects entry {subject!r}")
            rendered.append(subject)
            seen.add(subject)
        return tuple(rendered)

    @field_validator("backoff_seconds", mode="before")
    @classmethod
    def normalize_backoff_seconds(cls, value: object) -> tuple[float, ...] | None:
        """Validate server-side BackOff values as bounded positive seconds."""

        if value is None:
            return None
        if not isinstance(value, (list, tuple)):
            raise ValueError(
                "consumer_management.backoff_seconds must be a list of positive seconds"
            )
        if not value:
            raise ValueError(
                "consumer_management.backoff_seconds must not be empty when configured"
            )
        if len(value) > MAX_CONSUMER_BACKOFF_ENTRIES:
            raise ValueError(
                "consumer_management.backoff_seconds supports at most "
                f"{MAX_CONSUMER_BACKOFF_ENTRIES} entries"
            )
        rendered: list[float] = []
        for item in value:
            if isinstance(item, bool) or not isinstance(item, (int, float)):
                raise ValueError("consumer_management.backoff_seconds entries must be numeric")
            seconds = float(item)
            if seconds <= 0 or seconds > MAX_CONSUMER_BACKOFF_SECONDS:
                raise ValueError(
                    "consumer_management.backoff_seconds entries must be greater than 0 "
                    f"and at most {MAX_CONSUMER_BACKOFF_SECONDS}"
                )
            rendered.append(seconds)
        return tuple(rendered)

    @field_validator("metadata", mode="before")
    @classmethod
    def validate_metadata(cls, value: object) -> dict[str, str]:
        """Validate optional consumer metadata before it reaches JetStream."""

        if value is None:
            return {}
        if not isinstance(value, dict):
            raise ValueError(
                "consumer_management.metadata must be an object with string keys and values"
            )
        if len(value) > MAX_CONSUMER_METADATA_KEYS:
            raise ValueError(
                "consumer_management.metadata supports at most "
                f"{MAX_CONSUMER_METADATA_KEYS} entries"
            )
        rendered: dict[str, str] = {}
        for raw_key, raw_value in value.items():
            if not isinstance(raw_key, str) or not isinstance(raw_value, str):
                raise ValueError("consumer_management.metadata keys and values must be strings")
            key = raw_key.strip()
            if key != raw_key or not CONSUMER_METADATA_KEY_RE.fullmatch(key):
                raise ValueError(
                    "consumer_management.metadata keys must start with a letter and contain "
                    "only letters, digits, '.', '_', ':', '/', or '-'"
                )
            lowered_key = key.lower()
            if any(secret_part in lowered_key for secret_part in SENSITIVE_KEY_PARTS):
                raise ValueError(
                    "consumer_management.metadata keys must not describe secret material"
                )
            if raw_value.strip() != raw_value:
                raise ValueError(
                    "consumer_management.metadata values must not have surrounding whitespace"
                )
            if len(raw_value) > MAX_CONSUMER_METADATA_VALUE_LENGTH:
                raise ValueError(
                    "consumer_management.metadata values must be at most "
                    f"{MAX_CONSUMER_METADATA_VALUE_LENGTH} characters"
                )
            if any(
                ord(character) <= ASCII_CONTROL_MAX or ord(character) == ASCII_DELETE
                for character in raw_value
            ):
                raise ValueError(
                    "consumer_management.metadata values must not contain control characters"
                )
            rendered[key] = raw_value
        return rendered

    @model_validator(mode="after")
    def validate_policy_combinations(self) -> ConsumerManagementConfig:
        """Reject JetStream policy combinations that are ambiguous for sinks."""

        if self.backoff_seconds is not None:
            if self.ack_wait_seconds is not None:
                raise ValueError(
                    "consumer_management.backoff_seconds overrides AckWait; "
                    "configure backoff_seconds or ack_wait_seconds, not both"
                )
            if self.max_deliver is None:
                raise ValueError(
                    "consumer_management.max_deliver is required when backoff_seconds is set"
                )
            if len(self.backoff_seconds) > self.max_deliver:
                raise ValueError(
                    "consumer_management.backoff_seconds length must be less than or equal "
                    "to max_deliver"
                )
        return self


class PushConsumerConfig(BaseModel):
    """Explicit opt-in settings for JetStream push-consumer delivery.

    Push delivery runs callbacks from the NATS client, so it has a different
    risk profile than the default pull loop.  The framework therefore keeps it
    disabled by default and validates every delivery-sensitive setting before
    the runner subscribes.  Manual ACK is mandatory because ACK decisions must
    remain in the core commit-then-acknowledge pipeline.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    deliver_subject: str | None = None
    deliver_group: str | None = None
    manual_ack: bool = True
    pending_msgs_limit: int = Field(
        default=DEFAULT_PUSH_PENDING_MESSAGES,
        ge=1,
        le=MAX_PUSH_PENDING_MESSAGES,
    )
    pending_bytes_limit: int = Field(
        default=DEFAULT_PUSH_PENDING_BYTES,
        ge=1024,
        le=MAX_PUSH_PENDING_BYTES,
    )
    queue_overflow_action: Literal["nak", "leave_unacked"] = "nak"
    flow_control: bool = False
    idle_heartbeat_seconds: float | None = Field(
        default=None,
        gt=0,
        le=MAX_PUSH_IDLE_HEARTBEAT_SECONDS,
    )
    drain_timeout_ms: int = Field(default=30_000, ge=0, le=MAX_PUSH_DRAIN_TIMEOUT_MS)

    @field_validator("deliver_subject", mode="before")
    @classmethod
    def validate_deliver_subject(cls, value: object) -> str | None:
        """Validate the private NATS subject used for push delivery."""

        if value is None:
            return None
        try:
            subject = validate_subject_pattern(value)
        except ConfigurationError as exc:
            raise ValueError("push_consumer.deliver_subject must be a valid NATS subject") from exc
        if "*" in subject or ">" in subject:
            raise ValueError("push_consumer.deliver_subject must not contain wildcards")
        return subject

    @field_validator("deliver_group", mode="before")
    @classmethod
    def validate_deliver_group(cls, value: object) -> str | None:
        """Validate the optional queue-style delivery group name."""

        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("push_consumer.deliver_group must be a string")
        group = value.strip()
        if group != value or not PUSH_DELIVER_GROUP_RE.fullmatch(group):
            raise ValueError(
                "push_consumer.deliver_group must start with a letter or digit and contain "
                "only letters, digits, '.', '_', ':', '/', or '-'"
            )
        return group

    @model_validator(mode="after")
    def validate_push_mode_safety(self) -> PushConsumerConfig:
        """Fail closed for any push setting that could weaken ACK safety."""

        if self.enabled:
            if not self.manual_ack:
                raise ValueError("push_consumer.manual_ack must be true when push mode is enabled")
            if self.deliver_subject is None:
                raise ValueError(
                    "push_consumer.deliver_subject is required when push mode is enabled"
                )
        return self


class PriorityLaneConfig(BaseModel):
    """One weighted processing lane used for in-batch priority scheduling.

    A lane maps one or more normalized priority values, such as `urgent` or
    `routine`, to a lane name and a small positive weight.  The runner uses
    these weights only after messages have already been fetched into a bounded
    batch.  They do not change JetStream server-side delivery order and they do
    not weaken commit-then-acknowledge processing.
    """

    model_config = ConfigDict(extra="forbid")

    name: str
    priorities: tuple[str, ...] = Field(default_factory=tuple)
    weight: int = Field(default=1, ge=1, le=100)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        """Validate lane names before they can appear in policy or metrics."""

        rendered = value.strip().lower()
        if not PRIORITY_LANE_NAME_RE.fullmatch(rendered):
            raise ValueError(
                "priority lane names must start with a lowercase letter and may contain "
                "only lowercase letters, digits, underscores, or hyphens"
            )
        return rendered

    @field_validator("priorities", mode="before")
    @classmethod
    def normalize_priorities(cls, value: object) -> tuple[str, ...]:
        """Normalize configured priority values into a case-insensitive tuple."""

        if value is None:
            return ()
        raw_values: list[object]
        if isinstance(value, str):
            raw_values = [value]
        elif isinstance(value, (list, tuple, set, frozenset)):
            raw_values = list(value)
        else:
            raise ValueError("priority lane priorities must be a string or list of strings")

        priorities: list[str] = []
        seen: set[str] = set()
        for item in raw_values:
            rendered = normalise_metadata_value(item)
            if rendered is None:
                raise ValueError("priority lane priorities must not contain empty values")
            normalized = rendered.casefold()
            if any(
                ord(character) <= ASCII_CONTROL_MAX or ord(character) == ASCII_DELETE
                for character in normalized
            ):
                raise ValueError("priority lane priorities must not contain control characters")
            if normalized in seen:
                continue
            priorities.append(normalized)
            seen.add(normalized)
        return tuple(priorities)


class PriorityLanesConfig(BaseModel):
    """Optional priority-aware processing policy for already-fetched batches.

    Priority lanes are disabled by default so existing deployments keep exact
    arrival-order sink delivery.  When enabled, the runner maps each envelope's
    normalized `priority` metadata to a configured lane, orders the current
    batch with weighted round-robin, then calls the sink once with that ordered
    batch.  ACK behavior remains unchanged: ACK is still sent only after sink
    durable success.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    default_lane: str = "default"
    unknown_priority_action: Literal["default_lane", "reject"] = "default_lane"
    max_priority_value_length: int = Field(default=64, ge=1, le=256)
    lanes: list[PriorityLaneConfig] = Field(
        default_factory=lambda: [PriorityLaneConfig(name="default", priorities=(), weight=1)]
    )

    @field_validator("default_lane")
    @classmethod
    def validate_default_lane(cls, value: str) -> str:
        """Validate the lane name used for missing or unknown priority values."""

        rendered = value.strip().lower()
        if not PRIORITY_LANE_NAME_RE.fullmatch(rendered):
            raise ValueError("delivery.priority_lanes.default_lane must be a valid lane name")
        return rendered

    @model_validator(mode="after")
    def validate_lane_policy(self) -> PriorityLanesConfig:
        """Reject ambiguous lane policies before any messages are fetched."""

        lane_names: set[str] = set()
        priority_to_lane: dict[str, str] = {}
        for lane in self.lanes:
            if lane.name in lane_names:
                raise ValueError(f"duplicate priority lane name: {lane.name}")
            lane_names.add(lane.name)
            for priority in lane.priorities:
                if len(priority) > self.max_priority_value_length:
                    raise ValueError(
                        "priority lane priority values must not exceed "
                        f"{self.max_priority_value_length} characters"
                    )
                existing_lane = priority_to_lane.get(priority)
                if existing_lane is not None:
                    raise ValueError(
                        f"priority value {priority!r} is assigned to both "
                        f"{existing_lane!r} and {lane.name!r}"
                    )
                priority_to_lane[priority] = lane.name

        if self.default_lane not in lane_names:
            raise ValueError(
                f"delivery.priority_lanes.default_lane {self.default_lane!r} "
                "must match one configured lane"
            )
        return self


class InProgressConfig(BaseModel):
    """Optional JetStream progress heartbeat for long-running sink writes.

    Progress heartbeats are disabled by default.  When enabled, the top-level
    configuration and runner require either an explicit AckWait policy or a
    bind-only durable consumer whose effective AckWait can be inspected before
    any message is fetched.  BackOff timing is rejected until it has dedicated
    guardrails because it changes the effective acknowledgement window.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    interval_ms: int = Field(default=5000, ge=1, le=MAX_IN_PROGRESS_INTERVAL_MS)
    max_heartbeats: int = Field(default=12, ge=1, le=MAX_IN_PROGRESS_HEARTBEATS)
    shutdown_timeout_ms: int = Field(
        default=5000,
        ge=0,
        le=MAX_IN_PROGRESS_SHUTDOWN_TIMEOUT_MS,
    )


class AckConfirmationConfig(BaseModel):
    """Optional server-confirmed JetStream acknowledgement behavior."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    timeout_ms: int = Field(default=1000, ge=1, le=60_000)
    unsupported_action: Literal["fail", "standard_ack"] = "fail"


class DeliveryConfig(BaseModel):
    """Delivery behavior. ACK policy is intentionally fixed to commit-then-ack.

    Retry settings control only active delayed NAK behavior after retryable
    failures.  They never permit early ACK.  When the active retry budget is
    exhausted, the runner leaves messages redeliverable so JetStream
    `AckWait`, `MaxDeliver`, and advisory policy remain the final authority.
    """

    model_config = ConfigDict(extra="forbid")

    batch_size: int = Field(default=100, ge=1, le=10_000)
    batch_timeout_ms: int = Field(default=1000, ge=1)
    max_in_flight_batches: int = Field(default=1, ge=1, le=64)
    ack_policy: Literal["after_sink_commit"] = "after_sink_commit"
    max_retries: int = Field(default=5, ge=0, le=1_000_000)
    retry_backoff_ms: int = Field(default=1000, ge=0, le=3_600_000)
    retry_backoff_max_ms: int = Field(default=60_000, ge=0, le=3_600_000)
    retry_backoff_mode: Literal["fixed", "linear", "exponential"] = "exponential"
    retry_backoff_multiplier: float = Field(default=2.0, ge=1.0, le=10.0)
    retry_jitter: Literal["none", "full", "equal"] = "full"
    temporary_failure_action: Literal["nak", "leave_unacked"] = "nak"
    prefer_safe_duplication: bool = True
    priority_lanes: PriorityLanesConfig = Field(default_factory=PriorityLanesConfig)
    in_progress: InProgressConfig = Field(default_factory=InProgressConfig)
    ack_confirmation: AckConfirmationConfig = Field(default_factory=AckConfirmationConfig)

    @model_validator(mode="after")
    def validate_retry_backoff_cap(self) -> DeliveryConfig:
        """Reject retry policies whose cap is lower than the base delay.

        Allowing a cap below the base delay is technically possible, but it is
        easy for operators to misread in production.  Requiring the cap to be
        equal to or above the base delay keeps the policy reviewable.
        """

        if self.retry_backoff_max_ms < self.retry_backoff_ms:
            raise ValueError(
                "delivery.retry_backoff_max_ms must be greater than or equal to "
                "delivery.retry_backoff_ms"
            )
        return self


def validate_in_progress_consumer_policy(
    *,
    delivery: DeliveryConfig,
    consumer_management: ConsumerManagementConfig,
    durable: bool | None = None,
) -> None:
    """Fail closed when InProgress cannot be tied to safe consumer timing."""

    if not delivery.in_progress.enabled:
        return
    if durable is False:
        raise ConfigurationError(
            "delivery.in_progress.enabled requires nats.durable=true so the "
            "effective JetStream consumer policy can be verified before startup"
        )
    if consumer_management.backoff_seconds is not None:
        raise ConfigurationError(
            "delivery.in_progress.enabled does not yet support "
            "consumer_management.backoff_seconds; configure AckWait-only timing "
            "or keep InProgress disabled"
        )
    if consumer_management.ack_wait_seconds is None:
        if consumer_management.mode == "bind_only":
            return
        raise ConfigurationError(
            "delivery.in_progress.enabled requires consumer_management.ack_wait_seconds "
            "unless consumer_management.mode='bind_only' verifies an existing durable "
            "consumer before startup"
        )

    ack_wait_ms = consumer_management.ack_wait_seconds * 1000
    safe_interval_ms = ack_wait_ms * IN_PROGRESS_ACK_WAIT_SAFETY_RATIO
    if delivery.in_progress.interval_ms >= safe_interval_ms:
        raise ConfigurationError(
            "delivery.in_progress.interval_ms must be meaningfully lower than "
            "consumer_management.ack_wait_seconds; use an interval below 80% of "
            "the effective AckWait window"
        )


class DeadLetterConfig(BaseModel):
    """Dead-letter queue publication settings.

    `ack_term_after_publish` is deliberately disabled by default.  When it is
    enabled, the runner sends JetStream `AckTerm` only after the DLQ publish has
    succeeded.  It is never a sink-success acknowledgement and must not be used
    as a shortcut around commit-then-acknowledge processing.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    subject: str | None = None
    include_payload: bool = True
    include_headers: bool = True
    include_error: bool = True
    ack_term_after_publish: bool = False


class PreSinkPolicyRuleConfig(BaseModel):
    """One allow-listed pre-sink policy rule.

    Rules are data-only configuration, not executable expressions. Every
    enabled rule is evaluated against matching subjects before any sink sees
    the message. If a rule fails, the message follows the permanent-failure
    path and can be published to DLQ before ACK.
    """

    model_config = ConfigDict(extra="forbid")

    subject: str = ">"
    require_priority: bool = False
    require_classification: bool = False
    required_labels: tuple[str, ...] = Field(default_factory=tuple)
    require_mission_metadata: bool = False
    require_encrypted_payload: bool = False
    max_payload_bytes: int | None = Field(default=None, ge=0, le=MAX_POLICY_PAYLOAD_BYTES)
    allowed_mission_metadata_keys: tuple[str, ...] | None = None

    @field_validator("subject")
    @classmethod
    def validate_subject(cls, value: str) -> str:
        """Validate policy subject patterns with the same NATS syntax as routing."""

        return validate_subject_pattern(value)

    @field_validator("required_labels", mode="before")
    @classmethod
    def normalize_required_labels(cls, value: object) -> tuple[str, ...]:
        """Normalize and bound required labels before runtime policy checks."""

        labels = normalise_labels_value(value)
        for label in labels:
            if len(label) > MAX_POLICY_LABEL_LENGTH:
                raise ValueError(
                    f"policy required labels must not exceed {MAX_POLICY_LABEL_LENGTH} characters"
                )
            if any(
                ord(character) <= ASCII_CONTROL_MAX or ord(character) == ASCII_DELETE
                for character in label
            ):
                raise ValueError("policy required labels must not contain control characters")
        return labels

    @field_validator("allowed_mission_metadata_keys", mode="before")
    @classmethod
    def normalize_allowed_mission_metadata_keys(
        cls,
        value: object,
    ) -> tuple[str, ...] | None:
        """Validate root mission-metadata keys used by the policy allow list."""

        if value is None:
            return None
        if isinstance(value, str):
            raw_values = [value]
        elif isinstance(value, (list, tuple, set, frozenset)):
            raw_values = list(value)
        else:
            raise ValueError("policy allowed_mission_metadata_keys must be a string or list")

        keys: list[str] = []
        seen: set[str] = set()
        for item in raw_values:
            if not isinstance(item, str):
                raise ValueError("policy allowed_mission_metadata_keys must contain strings")
            key = item.strip()
            if not key:
                raise ValueError("policy allowed_mission_metadata_keys must not contain blanks")
            if "\n" in key or "\r" in key or "\x00" in key:
                raise ValueError(
                    "policy allowed_mission_metadata_keys must not contain control characters"
                )
            if PRE_SINK_POLICY_MISSION_KEY_RE.fullmatch(key) is None:
                raise ValueError(
                    "policy allowed_mission_metadata_keys must start with a letter and contain "
                    "only letters, numbers, underscores, dots, colons, or hyphens"
                )
            key_lower = key.lower()
            if any(part in key_lower for part in POLICY_SECRET_KEY_PARTS):
                raise ValueError(
                    "policy allowed_mission_metadata_keys must not contain secret-like names"
                )
            if key in seen:
                continue
            keys.append(key)
            seen.add(key)
        return tuple(keys)

    @model_validator(mode="after")
    def validate_rule_has_check(self) -> PreSinkPolicyRuleConfig:
        """Reject no-op policy rules that would make reviews misleading."""

        has_allowed_keys_check = "allowed_mission_metadata_keys" in self.model_fields_set
        if not (
            self.require_priority
            or self.require_classification
            or self.required_labels
            or self.require_mission_metadata
            or self.require_encrypted_payload
            or self.max_payload_bytes is not None
            or has_allowed_keys_check
        ):
            raise ValueError("pre-sink policy rule must configure at least one check")
        return self


class PreSinkPolicyConfig(BaseModel):
    """Destination-neutral policy gate evaluated before sink writes.

    The gate is disabled by default. Once enabled, configuration intentionally
    fails closed: at least one explicit rule is required, and unmatched subjects
    are rejected unless the operator opts into `unmatched_subject_action=allow`.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    unmatched_subject_action: Literal["allow", "reject"] = "reject"
    rules: list[PreSinkPolicyRuleConfig] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_enabled_policy_has_rules(self) -> PreSinkPolicyConfig:
        """Require explicit rules before enabling the pre-sink gate."""

        if self.enabled and not self.rules:
            raise ValueError("pre_sink_policy.enabled requires at least one rule")
        return self


class SizePolicyConfig(BaseModel):
    """Optional destination-neutral payload and metadata size policy.

    The policy is disabled by default to preserve compatibility with existing
    deployments.  When enabled, it fails closed before any sink receives a
    message.  Violations are permanent validation failures, so the runner can
    publish them to DLQ before ACK according to the normal commit-then-ACK
    rules.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    max_payload_bytes: int = Field(
        default=DEFAULT_SIZE_POLICY_MAX_PAYLOAD_BYTES,
        ge=0,
        le=MAX_SIZE_POLICY_BYTES,
    )
    max_header_count: int = Field(default=128, ge=0, le=MAX_SIZE_POLICY_COUNT)
    max_header_name_bytes: int = Field(default=256, ge=1, le=65_536)
    max_header_value_bytes: int = Field(default=8192, ge=0, le=MAX_SIZE_POLICY_BYTES)
    max_headers_bytes: int = Field(
        default=DEFAULT_SIZE_POLICY_MAX_HEADERS_BYTES,
        ge=0,
        le=MAX_SIZE_POLICY_BYTES,
    )
    max_label_count: int = Field(default=64, ge=0, le=MAX_SIZE_POLICY_COUNT)
    max_label_bytes: int = Field(default=128, ge=1, le=65_536)
    max_labels_bytes: int = Field(default=4096, ge=0, le=MAX_SIZE_POLICY_BYTES)
    max_mission_metadata_bytes: int = Field(
        default=DEFAULT_MAX_MISSION_METADATA_BYTES,
        ge=0,
        le=MAX_SIZE_POLICY_BYTES,
    )
    max_standard_metadata_bytes: int = Field(
        default=DEFAULT_SIZE_POLICY_MAX_STANDARD_METADATA_BYTES,
        ge=0,
        le=MAX_SIZE_POLICY_BYTES,
    )
    max_normalized_record_bytes: int = Field(
        default=DEFAULT_SIZE_POLICY_MAX_NORMALIZED_RECORD_BYTES,
        ge=0,
        le=MAX_SIZE_POLICY_BYTES,
    )
    max_batch_messages: int = Field(default=10_000, ge=1, le=MAX_SIZE_POLICY_COUNT)

    @model_validator(mode="after")
    def validate_aggregate_limits(self) -> SizePolicyConfig:
        """Reject aggregate limits that are lower than their component limits."""

        if self.max_headers_bytes < self.max_header_name_bytes:
            raise ValueError(
                "size_policy.max_headers_bytes must be greater than or equal to "
                "size_policy.max_header_name_bytes"
            )
        if self.max_headers_bytes < self.max_header_value_bytes:
            raise ValueError(
                "size_policy.max_headers_bytes must be greater than or equal to "
                "size_policy.max_header_value_bytes"
            )
        if self.max_labels_bytes < self.max_label_bytes:
            raise ValueError(
                "size_policy.max_labels_bytes must be greater than or equal to "
                "size_policy.max_label_bytes"
            )
        if self.max_normalized_record_bytes < self.max_payload_bytes:
            raise ValueError(
                "size_policy.max_normalized_record_bytes must be greater than or equal to "
                "size_policy.max_payload_bytes"
            )
        return self


class LoggingConfig(BaseModel):
    """Logging settings."""

    model_config = ConfigDict(extra="forbid")

    level: str = "INFO"
    payload_logging: bool = False

    @field_validator("level")
    @classmethod
    def validate_level(cls, value: str) -> str:
        """Fail closed when an unknown logging policy is configured."""

        from nats_sinks.core.logging import normalize_log_level  # noqa: PLC0415

        return normalize_log_level(value)


class MetricsConfig(BaseModel):
    """Metrics settings.

    Runtime metrics are local operational evidence by default.  Snapshot and
    freshness settings deliberately avoid subject or source labels because those
    values can expose mission, tenant, or topology information when exported to
    observability systems.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    namespace: str = "nats_sinks"
    snapshot_file: str | None = None
    event_freshness_enabled: bool = True
    event_stale_after_seconds: float | None = Field(default=300.0, ge=0, le=31_536_000)
    event_future_skew_tolerance_seconds: float = Field(default=5.0, ge=0, le=86_400)

    @field_validator("namespace")
    @classmethod
    def validate_namespace(cls, value: str) -> str:
        """Require a namespace that exporters can safely use as a metric prefix."""

        from nats_sinks.core.metrics import validate_metric_namespace  # noqa: PLC0415

        return validate_metric_namespace(value)

    @field_validator("snapshot_file")
    @classmethod
    def validate_snapshot_file(cls, value: str | None) -> str | None:
        """Reject ambiguous metrics snapshot paths before the runner starts."""

        if value is None:
            return None
        rendered = value.strip()
        if not rendered:
            raise ValueError("metrics.snapshot_file must not be empty")
        if "\x00" in rendered or "\n" in rendered or "\r" in rendered:
            raise ValueError("metrics.snapshot_file must not contain control characters")
        return rendered


class JetStreamAdvisoryConfig(BaseModel):
    """Optional observation of selected JetStream server advisories.

    NATS publishes JetStream advisories as ordinary NATS messages below
    ``$JS.EVENT.ADVISORY.>``.  This configuration controls a separate,
    disabled-by-default observer that can subscribe to selected advisory
    subjects and increment sanitized, low-cardinality counters.  It does not
    read sink payloads, does not write to any destination, and does not make
    ACK/NAK decisions for source messages.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    subjects: tuple[str, ...] = Field(default_factory=lambda: DEFAULT_ADVISORY_SUBJECTS)
    max_payload_bytes: int = Field(
        default=DEFAULT_ADVISORY_MAX_PAYLOAD_BYTES,
        ge=0,
        le=MAX_ADVISORY_PAYLOAD_BYTES,
    )
    log_events: bool = False

    @field_validator("subjects", mode="before")
    @classmethod
    def normalize_subjects(cls, value: object) -> object:
        """Validate advisory subscription subjects before runtime startup."""

        if value is None:
            return DEFAULT_ADVISORY_SUBJECTS
        if isinstance(value, str):
            raise ValueError("advisories.subjects must be a list of advisory subject patterns")
        if not isinstance(value, list | tuple):
            raise ValueError("advisories.subjects must be a list of advisory subject patterns")
        if not value:
            raise ValueError("advisories.subjects must contain at least one subject")
        if len(value) > MAX_ADVISORY_SUBJECTS:
            raise ValueError(
                f"advisories.subjects must not contain more than {MAX_ADVISORY_SUBJECTS} entries"
            )
        rendered: list[str] = []
        for subject in value:
            try:
                rendered.append(validate_advisory_subject(subject))
            except FrameworkValidationError as exc:
                raise ValueError(str(exc)) from exc
        if len(rendered) != len(set(rendered)):
            raise ValueError("advisories.subjects must not contain duplicate subjects")
        return tuple(rendered)

    @model_validator(mode="after")
    def validate_enabled_subjects(self) -> JetStreamAdvisoryConfig:
        """Fail closed when advisory observation is enabled without subjects."""

        if self.enabled and not self.subjects:
            raise ValueError("advisories.enabled requires at least one advisory subject")
        return self


class MessageMetadataFieldConfig(BaseModel):
    """How the core resolves one application-level metadata field.

    A field can be supplied by a NATS header or by a deployment default.  If the
    header is present but empty, nats-sinks stores a null value for that message
    rather than applying the default.  This lets publishers explicitly say "no
    priority" or "no classification" when needed.
    """

    model_config = ConfigDict(extra="forbid")

    header: str
    default: str | None = None

    @field_validator("header")
    @classmethod
    def validate_header(cls, value: str) -> str:
        """Require a usable header name for runtime extraction."""

        return _validate_metadata_header_name(value, source="message metadata header")

    @field_validator("default", mode="before")
    @classmethod
    def normalize_default(cls, value: object) -> object:
        """Treat blank defaults as null so config output is predictable."""

        return _normalize_metadata_default(value, source="message metadata default")


class MessageMetadataLabelsConfig(BaseModel):
    """How the core resolves zero or more labels for one message.

    Labels can be supplied as semicolon-separated text in headers and JSON
    config, or as a JSON array in config.  They are normalized into an immutable
    tuple before a sink receives the envelope.
    """

    model_config = ConfigDict(extra="forbid")

    header: str
    default: tuple[str, ...] = Field(default_factory=tuple)

    @field_validator("header")
    @classmethod
    def validate_header(cls, value: str) -> str:
        """Require a usable header name for runtime extraction."""

        return _validate_metadata_header_name(value, source="message metadata labels header")

    @field_validator("default", mode="before")
    @classmethod
    def normalize_default(cls, value: object) -> tuple[str, ...]:
        """Accept semicolon-separated text or JSON arrays for label defaults."""

        return _normalize_configured_labels(value, source="message metadata labels default")


class MessageMetadataRuleConfig(BaseModel):
    """Subject-specific defaults for application message metadata.

    A rule does not change which headers are read.  Headers remain global so
    publishers and operators can reason about one stable metadata contract.
    Rules only provide subject-specific defaults when the relevant header is
    absent.  If a publisher sends the configured header, including an empty
    value, that header remains authoritative.
    """

    model_config = ConfigDict(extra="forbid")

    subject: str
    priority: str | None = None
    classification: str | None = None
    labels: tuple[str, ...] = Field(default_factory=tuple)

    @field_validator("subject")
    @classmethod
    def validate_subject(cls, value: str) -> str:
        """Validate rule subjects with the same syntax as NATS wildcards."""

        return validate_subject_pattern(value)

    @field_validator("priority", "classification", mode="before")
    @classmethod
    def normalize_default(cls, value: object) -> object:
        """Normalize rule defaults exactly like global metadata defaults."""

        return _normalize_metadata_default(value, source="message metadata rule default")

    @field_validator("labels", mode="before")
    @classmethod
    def normalize_labels_default(cls, value: object) -> tuple[str, ...]:
        """Accept semicolon-separated text or JSON arrays for rule labels."""

        return _normalize_configured_labels(value, source="message metadata rule labels")

    @model_validator(mode="after")
    def validate_rule_has_default(self) -> MessageMetadataRuleConfig:
        """Reject no-op rules that match a subject but set no defaults."""

        if (
            "priority" not in self.model_fields_set
            and "classification" not in self.model_fields_set
            and "labels" not in self.model_fields_set
        ):
            raise ValueError(
                "message metadata subject rule must set priority, classification, labels, "
                "or a combination of those fields"
            )
        return self

    def has_priority_default(self) -> bool:
        """Return whether this rule explicitly controls priority defaults."""

        return "priority" in self.model_fields_set

    def has_classification_default(self) -> bool:
        """Return whether this rule explicitly controls classification defaults."""

        return "classification" in self.model_fields_set

    def has_labels_default(self) -> bool:
        """Return whether this rule explicitly controls label defaults."""

        return "labels" in self.model_fields_set


class MessageMetadataConfig(BaseModel):
    """Application metadata fields normalized onto every `NatsEnvelope`.

    The fields are optional and sink-neutral.  Oracle persists them in dedicated
    columns, file sink persists them in every JSON record, and future sinks
    should carry the same normalized values unless their destination contract
    explicitly says otherwise.  Optional subject rules let operators apply
    different defaults to different subject families while preserving one
    global header contract.
    """

    model_config = ConfigDict(extra="forbid")

    priority: MessageMetadataFieldConfig = Field(
        default_factory=lambda: MessageMetadataFieldConfig(header=DEFAULT_PRIORITY_HEADER)
    )
    classification: MessageMetadataFieldConfig = Field(
        default_factory=lambda: MessageMetadataFieldConfig(header=DEFAULT_CLASSIFICATION_HEADER)
    )
    labels: MessageMetadataLabelsConfig = Field(
        default_factory=lambda: MessageMetadataLabelsConfig(header=DEFAULT_LABELS_HEADER)
    )
    rules: list[MessageMetadataRuleConfig] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def fill_default_headers(cls, value: object) -> object:
        """Allow env overrides to set only defaults while headers stay standard."""

        if not isinstance(value, dict):
            return value
        prepared = dict(value)
        priority = prepared.get("priority")
        if isinstance(priority, dict) and "header" not in priority:
            prepared["priority"] = {**priority, "header": DEFAULT_PRIORITY_HEADER}
        classification = prepared.get("classification")
        if isinstance(classification, dict) and "header" not in classification:
            prepared["classification"] = {
                **classification,
                "header": DEFAULT_CLASSIFICATION_HEADER,
            }
        labels = prepared.get("labels")
        if isinstance(labels, dict) and "header" not in labels:
            prepared["labels"] = {**labels, "header": DEFAULT_LABELS_HEADER}
        return prepared

    def priority_default_for_subject(self, subject: str) -> str | None:
        """Return the priority default for a subject after ordered rules."""

        for rule in self.rules:
            if rule.has_priority_default() and matches_subject(rule.subject, subject):
                return rule.priority
        return self.priority.default

    def classification_default_for_subject(self, subject: str) -> str | None:
        """Return the classification default for a subject after ordered rules."""

        for rule in self.rules:
            if rule.has_classification_default() and matches_subject(rule.subject, subject):
                return rule.classification
        return self.classification.default

    def labels_default_for_subject(self, subject: str) -> tuple[str, ...]:
        """Return label defaults for a subject after ordered rules."""

        for rule in self.rules:
            if rule.has_labels_default() and matches_subject(rule.subject, subject):
                return rule.labels
        return self.labels.default


class MetadataProfileFieldConfig(BaseModel):
    """Operator-defined validation rule for one mission metadata field."""

    model_config = ConfigDict(extra="forbid")

    name: str
    type: Literal["array", "boolean", "integer", "null", "number", "object", "string"]
    max_length: int | None = Field(
        default=None,
        ge=0,
        le=MAX_OPERATOR_METADATA_PROFILE_STRING_LENGTH,
    )
    enum: tuple[Any, ...] = Field(default_factory=tuple)
    max_items: int | None = Field(
        default=None,
        ge=0,
        le=MAX_OPERATOR_METADATA_PROFILE_ARRAY_ITEMS,
    )
    max_depth: int | None = Field(
        default=None,
        ge=0,
        le=MAX_OPERATOR_METADATA_PROFILE_DEPTH,
    )
    max_fields: int | None = Field(
        default=None,
        ge=0,
        le=MAX_OPERATOR_METADATA_PROFILE_OBJECT_FIELDS,
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        """Validate a safe root field name for profile checks."""

        return validate_metadata_profile_field_name(value, field="mission_metadata.profiles.field")

    @field_validator("enum", mode="before")
    @classmethod
    def validate_enum(cls, value: object) -> tuple[Any, ...]:
        """Normalize bounded enum values for exact comparisons."""

        if value is None:
            return ()
        if not isinstance(value, (list, tuple, set, frozenset)):
            raise ValueError("metadata profile field enum must be a list")
        values = tuple(value)
        if len(values) > MAX_OPERATOR_METADATA_PROFILE_ENUM_VALUES:
            raise ValueError(
                "metadata profile field enum exceeds "
                f"{MAX_OPERATOR_METADATA_PROFILE_ENUM_VALUES} values"
            )
        for item in values:
            if isinstance(item, float) and math.isnan(item):
                raise ValueError("metadata profile field enum must not contain NaN")
            if not (
                item is None
                or isinstance(item, str)
                or isinstance(item, bool)
                or (isinstance(item, int) and not isinstance(item, bool))
                or (isinstance(item, float) and not isinstance(item, bool))
            ):
                raise ValueError("metadata profile field enum values must be JSON scalar values")
        return values

    @model_validator(mode="after")
    def validate_constraints_match_type(self) -> MetadataProfileFieldConfig:
        """Reject constraints that cannot apply to the configured field type."""

        if self.type not in OPERATOR_PROFILE_FIELD_TYPES:
            raise ValueError("metadata profile field type is not supported")
        if self.max_length is not None and self.type != "string":
            raise ValueError("metadata profile field max_length requires type='string'")
        if self.max_items is not None and self.type != "array":
            raise ValueError("metadata profile field max_items requires type='array'")
        if self.max_fields is not None and self.type != "object":
            raise ValueError("metadata profile field max_fields requires type='object'")
        return self

    def to_spec(self) -> MetadataProfileFieldSpec:
        """Convert the configuration model into the runtime field spec."""

        return MetadataProfileFieldSpec(
            name=self.name,
            value_type=self.type,
            max_length=self.max_length,
            enum_values=self.enum,
            max_items=self.max_items,
            max_depth=self.max_depth,
            max_fields=self.max_fields,
        )


class MissionMetadataProfileConfig(BaseModel):
    """Operator-defined fail-closed mission metadata profile."""

    model_config = ConfigDict(extra="forbid")

    name: str
    version: str | int | None = None
    required_fields: list[MetadataProfileFieldConfig] = Field(default_factory=list)
    optional_fields: list[MetadataProfileFieldConfig] = Field(default_factory=list)
    unknown_fields: Literal["allow", "forbid"] = "allow"
    max_depth: int | None = Field(
        default=None,
        ge=0,
        le=MAX_OPERATOR_METADATA_PROFILE_DEPTH,
    )
    max_fields: int | None = Field(
        default=None,
        ge=0,
        le=MAX_OPERATOR_METADATA_PROFILE_OBJECT_FIELDS,
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        """Validate a safe profile name."""

        return validate_metadata_profile_name(value, field="mission_metadata.profiles.name")

    @field_validator("version", mode="before")
    @classmethod
    def validate_version(cls, value: object) -> object:
        """Normalize optional profile version values."""

        if value is None:
            return None
        if isinstance(value, bool):
            raise ValueError("mission_metadata.profiles.version must be a string or integer")
        if isinstance(value, int):
            if value < 0:
                raise ValueError("mission_metadata.profiles.version must not be negative")
            return value
        if isinstance(value, str):
            rendered = value.strip()
            if not rendered:
                raise ValueError("mission_metadata.profiles.version must not be empty")
            if contains_ascii_control_characters(rendered):
                raise ValueError(
                    "mission_metadata.profiles.version must not contain control characters"
                )
            if len(rendered) > MAX_MISSION_METADATA_PROFILE_VERSION_LENGTH:
                raise ValueError(
                    "mission_metadata.profiles.version must not exceed "
                    f"{MAX_MISSION_METADATA_PROFILE_VERSION_LENGTH} characters"
                )
            return rendered
        raise ValueError("mission_metadata.profiles.version must be a string or integer")

    @model_validator(mode="after")
    def validate_field_sets(self) -> MissionMetadataProfileConfig:
        """Reject duplicate fields and oversized profile definitions."""

        fields = [*self.required_fields, *self.optional_fields]
        if len(fields) > MAX_OPERATOR_METADATA_PROFILE_FIELDS:
            raise ValueError(
                f"mission_metadata.profiles fields exceed {MAX_OPERATOR_METADATA_PROFILE_FIELDS}"
            )
        seen: set[str] = set()
        for field in fields:
            if field.name in seen:
                raise ValueError(
                    f"mission_metadata.profiles field {field.name!r} is defined more than once"
                )
            seen.add(field.name)
        return self

    def to_spec(self) -> MetadataProfileSpec:
        """Convert the configuration model into the runtime profile spec."""

        return MetadataProfileSpec(
            name=self.name,
            version=self.version,
            required_fields=tuple(field.to_spec() for field in self.required_fields),
            optional_fields=tuple(field.to_spec() for field in self.optional_fields),
            unknown_fields=self.unknown_fields,
            max_depth=self.max_depth,
            max_fields=self.max_fields,
        )


class MissionMetadataRuleConfig(BaseModel):
    """Subject-specific default mission metadata.

    The rule does not inspect or transform payloads.  It only supplies a
    validated JSON metadata object when the message does not already contain
    the configured mission metadata header.  Setting `metadata` to `null`
    explicitly clears the global default for matching subjects.
    """

    model_config = ConfigDict(extra="forbid")

    subject: str
    metadata: dict[str, Any] | None = None

    @field_validator("subject")
    @classmethod
    def validate_subject(cls, value: str) -> str:
        """Validate rule subjects with the same syntax as NATS wildcards."""

        return validate_subject_pattern(value)

    @field_validator("metadata", mode="before")
    @classmethod
    def validate_metadata(cls, value: object) -> object:
        """Validate configured default metadata before runtime processing."""

        if value is None:
            return None
        try:
            return normalize_mission_metadata_object(
                value,
                max_bytes=MAX_MISSION_METADATA_BYTES,
                source="mission metadata rule",
            )
        except FrameworkValidationError as exc:
            raise ValueError(str(exc)) from exc

    @model_validator(mode="after")
    def validate_rule_has_metadata_field(self) -> MissionMetadataRuleConfig:
        """Reject no-op rules that match a subject without setting metadata."""

        if "metadata" not in self.model_fields_set:
            raise ValueError("mission metadata rule must set metadata, including null if desired")
        return self


class MissionMetadataConfig(BaseModel):
    """Optional generic mission event metadata configuration.

    Mission metadata is a validated JSON object carried next to the payload.
    It is disabled by default because not every deployment needs this richer
    context.  When enabled, a publisher can provide the object through the
    configured NATS header, while operators can set safe global and
    subject-aware defaults in configuration.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    header: str = DEFAULT_MISSION_METADATA_HEADER
    default: dict[str, Any] | None = None
    rules: list[MissionMetadataRuleConfig] = Field(default_factory=list)
    max_bytes: int = Field(
        default=DEFAULT_MAX_MISSION_METADATA_BYTES,
        ge=1,
        le=MAX_MISSION_METADATA_BYTES,
    )
    allowed_profiles: tuple[str, ...] = Field(default_factory=tuple)
    profiles: list[MissionMetadataProfileConfig] = Field(default_factory=list)

    @field_validator("header")
    @classmethod
    def validate_header(cls, value: str) -> str:
        """Require a safe header name for mission metadata extraction."""

        rendered = value.strip()
        if not rendered:
            raise ValueError("mission_metadata.header must not be empty")
        if "\n" in rendered or "\r" in rendered or "\x00" in rendered:
            raise ValueError("mission_metadata.header must not contain control characters")
        return rendered

    @field_validator("default", mode="before")
    @classmethod
    def validate_default(cls, value: object) -> object:
        """Validate optional global default metadata."""

        if value is None:
            return None
        try:
            return normalize_mission_metadata_object(
                value,
                max_bytes=MAX_MISSION_METADATA_BYTES,
                source="mission metadata default",
            )
        except FrameworkValidationError as exc:
            raise ValueError(str(exc)) from exc

    @field_validator("allowed_profiles", mode="before")
    @classmethod
    def validate_allowed_profiles(cls, value: object) -> tuple[str, ...]:
        """Normalize configured profile allow-list values."""

        if value is None:
            return ()
        if isinstance(value, str):
            raw_profiles = [value]
        elif isinstance(value, (list, tuple, set, frozenset)):
            raw_profiles = list(value)
        else:
            raise ValueError("mission_metadata.allowed_profiles must be a list of strings")

        profiles: list[str] = []
        seen: set[str] = set()
        for item in raw_profiles:
            if not isinstance(item, str):
                raise ValueError("mission_metadata.allowed_profiles must contain only strings")
            rendered = item.strip()
            if not rendered:
                raise ValueError("mission_metadata.allowed_profiles must not contain empty values")
            if contains_ascii_control_characters(rendered):
                raise ValueError(
                    "mission_metadata.allowed_profiles must not contain control characters"
                )
            if rendered in seen:
                continue
            profiles.append(rendered)
            seen.add(rendered)
        return tuple(profiles)

    @model_validator(mode="after")
    def validate_default_against_effective_limits(self) -> MissionMetadataConfig:
        """Recheck configured defaults with the operator's byte limit and profile allow-list."""

        if len(self.profiles) > MAX_OPERATOR_METADATA_PROFILES:
            raise ValueError(
                f"mission_metadata.profiles exceeds {MAX_OPERATOR_METADATA_PROFILES} profiles"
            )
        registry = self.metadata_profile_registry()
        if self.default is not None:
            try:
                self.default = normalize_mission_metadata_object(
                    self.default,
                    max_bytes=self.max_bytes,
                    allowed_profiles=self.allowed_profiles,
                    profile_registry=registry,
                    source="mission metadata default",
                )
            except FrameworkValidationError as exc:
                raise ValueError(str(exc)) from exc
        for rule in self.rules:
            if rule.metadata is not None:
                try:
                    rule.metadata = normalize_mission_metadata_object(
                        rule.metadata,
                        max_bytes=self.max_bytes,
                        allowed_profiles=self.allowed_profiles,
                        profile_registry=registry,
                        source=f"mission metadata rule {rule.subject}",
                    )
                except FrameworkValidationError as exc:
                    raise ValueError(str(exc)) from exc
        return self

    def metadata_profile_registry(self) -> MetadataProfileRegistry:
        """Return the runtime registry for operator-defined profiles."""

        try:
            return MetadataProfileRegistry(tuple(profile.to_spec() for profile in self.profiles))
        except ValueError as exc:
            raise ValueError(str(exc)) from exc


def _normalize_string_allow_list(value: object, *, field_name: str) -> tuple[str, ...]:
    """Normalize operator-defined allow lists for security-sensitive metadata."""

    if value is None:
        return ()
    if isinstance(value, str):
        raw_items = [value]
    elif isinstance(value, (list, tuple, set, frozenset)):
        raw_items = list(value)
    else:
        raise ValueError(f"{field_name} must be a list of strings")

    normalized: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        if not isinstance(item, str):
            raise ValueError(f"{field_name} must contain only strings")
        rendered = item.strip()
        if not rendered:
            raise ValueError(f"{field_name} must not contain empty values")
        if contains_ascii_control_characters(rendered):
            raise ValueError(f"{field_name} must not contain control characters")
        if rendered in seen:
            continue
        normalized.append(rendered)
        seen.add(rendered)
    return tuple(normalized)


class SecurityLabelRuleConfig(BaseModel):
    """Subject-specific default for the data-centric security label profile.

    A rule supplies a validated JSON profile only when the configured security
    label header is absent.  Setting `profile` to `null` explicitly clears the
    global default for matching subjects.
    """

    model_config = ConfigDict(extra="forbid")

    subject: str
    profile: dict[str, Any] | None = None

    @field_validator("subject")
    @classmethod
    def validate_subject(cls, value: str) -> str:
        """Validate rule subjects with the same syntax as NATS wildcards."""

        return validate_subject_pattern(value)

    @field_validator("profile", mode="before")
    @classmethod
    def validate_profile(cls, value: object) -> object:
        """Validate configured profile defaults before runtime processing."""

        if value is None:
            return None
        try:
            return normalize_security_label_profile(
                value,
                max_bytes=MAX_SECURITY_LABEL_BYTES,
                source="security label rule",
            )
        except FrameworkValidationError as exc:
            raise ValueError(str(exc)) from exc

    @model_validator(mode="after")
    def validate_rule_has_profile_field(self) -> SecurityLabelRuleConfig:
        """Reject no-op rules that match a subject without setting profile."""

        if "profile" not in self.model_fields_set:
            raise ValueError("security label rule must set profile, including null if desired")
        return self


class SecurityLabelProfileConfig(BaseModel):
    """Optional data-centric security label profile configuration.

    The profile is disabled by default.  When enabled, a publisher can provide
    structured labels in a NATS header, while operators can define global and
    subject-aware defaults.  Optional allow lists let deployments fail closed
    when classification, releasability, caveat, priority, or retention values
    fall outside an approved vocabulary.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    header: str = DEFAULT_SECURITY_LABELS_HEADER
    default: dict[str, Any] | None = None
    rules: list[SecurityLabelRuleConfig] = Field(default_factory=list)
    max_bytes: int = Field(
        default=DEFAULT_MAX_SECURITY_LABEL_BYTES,
        ge=1,
        le=MAX_SECURITY_LABEL_BYTES,
    )
    allowed_priorities: tuple[str, ...] = Field(default_factory=tuple)
    allowed_classifications: tuple[str, ...] = Field(default_factory=tuple)
    allowed_releasability: tuple[str, ...] = Field(default_factory=tuple)
    allowed_handling_caveats: tuple[str, ...] = Field(default_factory=tuple)
    allowed_retention_categories: tuple[str, ...] = Field(default_factory=tuple)

    @field_validator("header")
    @classmethod
    def validate_header(cls, value: str) -> str:
        """Require a safe header name for security label extraction."""

        rendered = value.strip()
        if not rendered:
            raise ValueError("security_labels.header must not be empty")
        if "\n" in rendered or "\r" in rendered or "\x00" in rendered:
            raise ValueError("security_labels.header must not contain control characters")
        return rendered

    @field_validator("default", mode="before")
    @classmethod
    def validate_default(cls, value: object) -> object:
        """Validate optional global default profile."""

        if value is None:
            return None
        try:
            return normalize_security_label_profile(
                value,
                max_bytes=MAX_SECURITY_LABEL_BYTES,
                source="security label default",
            )
        except FrameworkValidationError as exc:
            raise ValueError(str(exc)) from exc

    @field_validator(
        "allowed_priorities",
        "allowed_classifications",
        "allowed_releasability",
        "allowed_handling_caveats",
        "allowed_retention_categories",
        mode="before",
    )
    @classmethod
    def validate_allow_list(cls, value: object, info: Any) -> tuple[str, ...]:
        """Normalize configured vocabularies without accepting ambiguous values."""

        return _normalize_string_allow_list(value, field_name=f"security_labels.{info.field_name}")

    @model_validator(mode="after")
    def validate_defaults_against_effective_limits(self) -> SecurityLabelProfileConfig:
        """Recheck defaults with operator-provided size and vocabulary limits."""

        if self.default is not None:
            try:
                self.default = normalize_security_label_profile(
                    self.default,
                    max_bytes=self.max_bytes,
                    allowed_priorities=self.allowed_priorities,
                    allowed_classifications=self.allowed_classifications,
                    allowed_releasability=self.allowed_releasability,
                    allowed_handling_caveats=self.allowed_handling_caveats,
                    allowed_retention_categories=self.allowed_retention_categories,
                    source="security label default",
                )
            except FrameworkValidationError as exc:
                raise ValueError(str(exc)) from exc
        for rule in self.rules:
            if rule.profile is not None:
                try:
                    rule.profile = normalize_security_label_profile(
                        rule.profile,
                        max_bytes=self.max_bytes,
                        allowed_priorities=self.allowed_priorities,
                        allowed_classifications=self.allowed_classifications,
                        allowed_releasability=self.allowed_releasability,
                        allowed_handling_caveats=self.allowed_handling_caveats,
                        allowed_retention_categories=self.allowed_retention_categories,
                        source=f"security label rule {rule.subject}",
                    )
                except FrameworkValidationError as exc:
                    raise ValueError(str(exc)) from exc
        return self


class EncryptionRuleConfig(BaseModel):
    """Subject-specific override for framework-level payload encryption.

    Rules let operators encrypt only selected subjects, exempt selected
    subjects from a global encryption policy, or use different key identifiers
    and key material for different subject families.  They are evaluated in the
    order shown in the JSON configuration and the first matching rule wins.
    """

    model_config = ConfigDict(extra="forbid")

    subject: str
    enabled: bool = True
    algorithm: Literal["aes-256-gcm", "aes-256-ccm"] | None = None
    key_id: str | None = None
    key_b64: str | None = None
    key_b64_env: str | None = None
    nonce_size_bytes: int | None = Field(default=None, ge=7, le=13)
    tag_length: int | None = None

    @field_validator("subject")
    @classmethod
    def validate_subject(cls, value: str) -> str:
        """Validate rule subjects with the same syntax as NATS wildcards."""

        return validate_subject_pattern(value)

    @field_validator("algorithm", mode="before")
    @classmethod
    def normalize_algorithm(cls, value: object) -> object:
        """Accept common uppercase spellings while storing canonical values."""

        if isinstance(value, str):
            return value.strip().lower().replace("_", "-")
        return value

    @field_validator("key_id")
    @classmethod
    def validate_key_id(cls, value: str | None) -> str | None:
        """Require usable non-secret identifiers when a rule overrides key IDs."""

        if value is None:
            return None
        if not value.strip():
            raise ValueError("encryption rule key_id must not be empty")
        if len(value) > MAX_ENCRYPTION_KEY_ID_LENGTH:
            raise ValueError(
                f"encryption rule key_id must not exceed {MAX_ENCRYPTION_KEY_ID_LENGTH} characters"
            )
        return value

    @field_validator("tag_length")
    @classmethod
    def validate_tag_length(cls, value: int | None) -> int | None:
        """Validate optional AES-CCM tag lengths accepted by `cryptography`."""

        if value is None:
            return None
        if value not in {4, 6, 8, 10, 12, 14, 16}:
            raise ValueError("encryption rule tag_length must be one of 4, 6, 8, 10, 12, 14, 16")
        return value

    @model_validator(mode="after")
    def validate_key_sources(self) -> EncryptionRuleConfig:
        """Reject ambiguous key source settings on a single rule."""

        if self.key_b64 is not None and self.key_b64_env is not None:
            raise ValueError("configure either encryption rule key_b64 or key_b64_env")
        if self.key_b64 is not None:
            _decode_aes_256_key(self.key_b64, source=f"encryption rule {self.subject}.key_b64")
        if self.key_b64_env is not None and not self.key_b64_env.strip():
            raise ValueError("encryption rule key_b64_env must not be empty")
        return self


class EncryptionConfig(BaseModel):
    """Optional framework-level payload encryption configuration.

    Encryption is a core concern because it must happen before any destination
    sink receives message data.  Only `NatsEnvelope.data` is encrypted.  The
    subject, headers, stream name, sequence numbers, and timing metadata remain
    available to sinks for routing, idempotency, and operations.

    Key material may be provided directly through `key_b64` or, preferably, by
    naming an environment variable with `key_b64_env`.  The expected value is a
    base64-encoded 32-byte key.  Direct key values are redacted by
    `show-effective-config` and should not be committed to source control.

    The optional `rules` list adds per-subject policy.  Rules are evaluated in
    configuration order, first match wins, and unmatched subjects fall back to
    the top-level `enabled` setting.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    algorithm: Literal["aes-256-gcm", "aes-256-ccm"] = "aes-256-gcm"
    key_id: str = "default"
    key_b64: str | None = None
    key_b64_env: str | None = None
    nonce_size_bytes: int = Field(default=12, ge=7, le=13)
    tag_length: int = Field(default=16)
    rules: list[EncryptionRuleConfig] = Field(default_factory=list)

    @field_validator("algorithm", mode="before")
    @classmethod
    def normalize_algorithm(cls, value: object) -> object:
        """Accept common uppercase spellings while storing canonical values."""

        if isinstance(value, str):
            return value.strip().lower().replace("_", "-")
        return value

    @field_validator("key_id")
    @classmethod
    def validate_key_id(cls, value: str) -> str:
        """Require a stable non-secret key identifier for encrypted payloads."""

        if not value.strip():
            raise ValueError("encryption.key_id must not be empty")
        if len(value) > MAX_ENCRYPTION_KEY_ID_LENGTH:
            raise ValueError(
                f"encryption.key_id must not exceed {MAX_ENCRYPTION_KEY_ID_LENGTH} characters"
            )
        return value

    @field_validator("tag_length")
    @classmethod
    def validate_tag_length(cls, value: int) -> int:
        """Validate AES-CCM tag lengths accepted by `cryptography`."""

        if value not in {4, 6, 8, 10, 12, 14, 16}:
            raise ValueError("encryption.tag_length must be one of 4, 6, 8, 10, 12, 14, 16")
        return value

    @model_validator(mode="after")
    def validate_key_sources(self) -> EncryptionConfig:
        """Reject ambiguous or missing key sources for enabled encryption.

        Top-level key material is required when the global policy encrypts
        unmatched subjects.  Subject rules may either inherit that material or
        provide their own key source.  Disabled rules need no key because they
        explicitly pass matching subjects through unchanged.
        """

        if self.key_b64 is not None and self.key_b64_env is not None:
            raise ValueError("configure either encryption.key_b64 or encryption.key_b64_env")
        if self.enabled and self.key_b64 is None and self.key_b64_env is None:
            raise ValueError("encryption.key_b64_env or encryption.key_b64 is required")
        if self.key_b64 is not None:
            _decode_aes_256_key(self.key_b64, source="encryption.key_b64")
        if self.key_b64_env is not None and not self.key_b64_env.strip():
            raise ValueError("encryption.key_b64_env must not be empty")
        for index, rule in enumerate(self.rules):
            if not rule.enabled:
                continue
            if self._rule_needs_key(rule) and self.key_b64 is None and self.key_b64_env is None:
                raise ValueError(
                    "encryption.rules["
                    f"{index}"
                    "].key_b64_env or key_b64 is required because no top-level "
                    "encryption key is configured"
                )
        return self

    def resolve_key(self) -> bytes:
        """Resolve and validate the AES-256 key at the runtime boundary."""

        if self.key_b64 is not None:
            return _decode_aes_256_key(self.key_b64, source="encryption.key_b64")
        if self.key_b64_env is None:
            raise ConfigurationError("encryption key material is not configured")
        value = os.getenv(self.key_b64_env)
        if value is None:
            raise ConfigurationError(f"environment variable {self.key_b64_env} is not set")
        return _decode_aes_256_key(value, source=f"environment variable {self.key_b64_env}")

    def effective_rule_config(self, rule: EncryptionRuleConfig) -> EncryptionConfig:
        """Build the concrete encryption configuration used by one rule.

        Rules inherit any omitted algorithm, key identifier, key source, nonce
        size, and tag length from the top-level encryption section.  Returning a
        normal `EncryptionConfig` lets the runtime reuse the same tested
        encrypt/decrypt code path for global and subject-specific encryption.
        """

        return EncryptionConfig(
            enabled=rule.enabled,
            algorithm=rule.algorithm or self.algorithm,
            key_id=rule.key_id or self.key_id,
            key_b64=rule.key_b64 if rule.key_b64 is not None else self.key_b64,
            key_b64_env=(rule.key_b64_env if rule.key_b64_env is not None else self.key_b64_env),
            nonce_size_bytes=rule.nonce_size_bytes or self.nonce_size_bytes,
            tag_length=rule.tag_length or self.tag_length,
        )

    @staticmethod
    def _rule_needs_key(rule: EncryptionRuleConfig) -> bool:
        """Return whether an enabled rule needs inherited key material."""

        return rule.key_b64 is None and rule.key_b64_env is None


class MessageAuthenticityRuleConfig(BaseModel):
    """One subject-specific message authenticity verification rule.

    The rule describes the exact cryptographic verification material expected
    for matching subjects.  A disabled rule is an explicit exemption and should
    be used sparingly; enabled rules fail closed when a signature, key
    identifier, or algorithm header is missing or mismatched.
    """

    model_config = ConfigDict(extra="forbid")

    subject: str
    enabled: bool = True
    algorithm: Literal["hmac-sha256", "ed25519"] = "hmac-sha256"
    key_id: str | None = None
    key_b64: str | None = None
    key_b64_env: str | None = None
    signed_fields: tuple[str, ...] = DEFAULT_AUTHENTICITY_SIGNED_FIELDS

    @field_validator("subject")
    @classmethod
    def validate_subject(cls, value: str) -> str:
        """Validate rule subjects with the same syntax as NATS wildcards."""

        return validate_subject_pattern(value)

    @field_validator("algorithm", mode="before")
    @classmethod
    def normalize_algorithm(cls, value: object) -> object:
        """Accept common casing variants while storing canonical algorithm names."""

        if isinstance(value, str):
            return value.strip().lower().replace("_", "-")
        return value

    @field_validator("key_id")
    @classmethod
    def validate_key_id(cls, value: str | None) -> str | None:
        """Validate a non-secret verification key identifier."""

        if value is None:
            return None
        rendered = value.strip()
        if not rendered:
            raise ValueError("message_authenticity rule key_id must not be empty")
        if len(rendered) > MAX_AUTHENTICITY_KEY_ID_LENGTH:
            raise ValueError(
                "message_authenticity rule key_id must not exceed "
                f"{MAX_AUTHENTICITY_KEY_ID_LENGTH} characters"
            )
        if contains_ascii_control_characters(rendered):
            raise ValueError("message_authenticity rule key_id must not contain control characters")
        return rendered

    @field_validator("key_b64_env")
    @classmethod
    def validate_key_env(cls, value: str | None) -> str | None:
        """Validate the environment variable name used for verification keys."""

        if value is None:
            return None
        return _validate_websocket_header_env_name(
            value,
            source="message_authenticity rule key_b64_env",
        )

    @field_validator("signed_fields", mode="before")
    @classmethod
    def normalize_signed_fields(cls, value: object) -> tuple[str, ...]:
        """Normalize and allow-list metadata fields included in signatures."""

        if value is None:
            return DEFAULT_AUTHENTICITY_SIGNED_FIELDS
        if isinstance(value, str):
            raw_items = [value]
        elif isinstance(value, (list, tuple, set, frozenset)):
            raw_items = list(value)
        else:
            raise ValueError("message_authenticity signed_fields must be a string or list")

        rendered: list[str] = []
        seen: set[str] = set()
        for item in raw_items:
            if not isinstance(item, str):
                raise ValueError("message_authenticity signed_fields entries must be strings")
            field_name = item.strip().lower().replace("-", "_")
            if field_name not in AUTHENTICITY_SIGNED_FIELDS:
                allowed = ", ".join(sorted(AUTHENTICITY_SIGNED_FIELDS))
                raise ValueError(
                    f"message_authenticity signed_fields entries must be one of: {allowed}"
                )
            if field_name in seen:
                continue
            rendered.append(field_name)
            seen.add(field_name)
        return tuple(rendered)

    @model_validator(mode="after")
    def validate_key_sources(self) -> MessageAuthenticityRuleConfig:
        """Reject ambiguous or incomplete verification key configuration."""

        if self.key_b64 is not None and self.key_b64_env is not None:
            raise ValueError("configure either message_authenticity rule key_b64 or key_b64_env")
        if not self.enabled:
            return self
        if self.key_id is None:
            raise ValueError("message_authenticity enabled rules require key_id")
        if self.key_b64 is None and self.key_b64_env is None:
            raise ValueError("message_authenticity enabled rules require key_b64_env or key_b64")
        if self.key_b64 is not None:
            _decode_authenticity_key(
                self.key_b64,
                algorithm=self.algorithm,
                source=f"message_authenticity rule {self.subject}.key_b64",
            )
        return self

    def resolve_key(self) -> bytes:
        """Resolve verification key material at the runtime boundary."""

        if self.key_b64 is not None:
            return _decode_authenticity_key(
                self.key_b64,
                algorithm=self.algorithm,
                source=f"message_authenticity rule {self.subject}.key_b64",
            )
        if self.key_b64_env is None:
            raise ConfigurationError("message_authenticity verification key is not configured")
        value = os.getenv(self.key_b64_env)
        if value is None:
            raise ConfigurationError(f"environment variable {self.key_b64_env} is not set")
        return _decode_authenticity_key(
            value,
            algorithm=self.algorithm,
            source=f"environment variable {self.key_b64_env}",
        )


class MessageAuthenticityConfig(BaseModel):
    """Destination-neutral message-level authenticity verification.

    NATS authentication and TLS protect broker access and transport, but they
    do not prove that a specific message body was produced by an authorized
    publisher.  This optional gate verifies a producer-supplied signature before
    any sink receives a message.  Verification failures are permanent pre-sink
    failures and follow the normal DLQ-before-ACK path.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    unmatched_subject_action: Literal["allow", "reject"] = "reject"
    signature_header: str = "Nats-Sinks-Authenticity-Signature"
    algorithm_header: str = "Nats-Sinks-Authenticity-Algorithm"
    key_id_header: str = "Nats-Sinks-Authenticity-Key-Id"
    rules: list[MessageAuthenticityRuleConfig] = Field(default_factory=list)

    @field_validator("signature_header", "algorithm_header", "key_id_header")
    @classmethod
    def validate_header_name(cls, value: str, info: Any) -> str:
        """Validate operator-selected authenticity metadata header names."""

        return _validate_metadata_header_name(
            value, source=f"message_authenticity.{info.field_name}"
        )

    @model_validator(mode="after")
    def validate_enabled_rules(self) -> MessageAuthenticityConfig:
        """Require explicit rules before enabling verification."""

        header_names = [
            self.signature_header.casefold(),
            self.algorithm_header.casefold(),
            self.key_id_header.casefold(),
        ]
        if len(set(header_names)) != len(header_names):
            raise ValueError("message_authenticity header names must be distinct")
        if self.enabled and not self.rules:
            raise ValueError("message_authenticity.enabled requires at least one rule")
        return self


class CustodyConfig(BaseModel):
    """Optional tamper-evident metadata computed before sink delivery.

    Custody metadata is disabled by default because hashes can reveal that two
    messages had the same payload or metadata.  When enabled, the core computes
    deterministic hashes over the framework-normalized payload and metadata
    before calling the sink.  The sink then persists that evidence with the
    record it commits.  A custody failure is a permanent pre-sink validation
    failure, so the runner will not ACK the message unless configured DLQ
    publication succeeds first.

    The first implementation supports unkeyed SHA-256 and SHA-512 evidence.
    The optional `key_id` is a non-secret policy/version identifier reserved
    for deployments and future keyed-hash or signature extensions.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    algorithm: Literal["sha256", "sha512"] = "sha256"
    hash_payload: bool = True
    hash_metadata: bool = True
    include_previous_hash: bool = False
    previous_hash_header: str = "Nats-Sinks-Previous-Custody-Hash"
    key_id: str | None = None
    max_hash_input_bytes: int = Field(default=16_777_216, ge=1024, le=1_073_741_824)

    @field_validator("algorithm", mode="before")
    @classmethod
    def normalize_algorithm(cls, value: object) -> object:
        """Accept safe casing variants while keeping a canonical value."""

        if isinstance(value, str):
            try:
                return validate_custody_algorithm(value)
            except FrameworkValidationError as exc:
                raise ValueError(str(exc)) from exc
        return value

    @field_validator("previous_hash_header")
    @classmethod
    def validate_previous_hash_header(cls, value: str) -> str:
        """Require a safe header name for optional hash chaining."""

        rendered = value.strip()
        if not rendered:
            raise ValueError("custody.previous_hash_header must not be empty")
        if "\n" in rendered or "\r" in rendered or "\x00" in rendered:
            raise ValueError("custody.previous_hash_header must not contain control characters")
        return rendered

    @field_validator("key_id", mode="before")
    @classmethod
    def normalize_key_id(cls, value: object) -> object:
        """Validate optional custody key or policy identifiers."""

        try:
            return validate_custody_key_id(value)
        except FrameworkValidationError as exc:
            raise ValueError(str(exc)) from exc

    @model_validator(mode="after")
    def validate_hash_scope(self) -> CustodyConfig:
        """Require at least one hash so enabled custody has meaningful evidence."""

        if self.enabled and not (self.hash_payload or self.hash_metadata):
            raise ValueError("custody.enabled requires hash_payload or hash_metadata")
        if self.key_id is not None and len(self.key_id) > MAX_CUSTODY_KEY_ID_LENGTH:
            raise ValueError(
                f"custody.key_id must not exceed {MAX_CUSTODY_KEY_ID_LENGTH} characters"
            )
        if self.algorithm not in CUSTODY_SUPPORTED_ALGORITHMS:
            allowed = ", ".join(sorted(CUSTODY_SUPPORTED_ALGORITHMS))
            raise ValueError(f"custody.algorithm must be one of: {allowed}")
        return self


class RouteHeaderMatchConfig(BaseModel):
    """One explicit header match used by the generic routing selector."""

    model_config = ConfigDict(extra="forbid")

    name: str
    values: tuple[str, ...]

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        """Require an approved non-secret header name for route matching."""

        return _validate_routing_header_name(value, source="routing header match")

    @field_validator("values", mode="before")
    @classmethod
    def normalize_values(cls, value: object) -> tuple[str, ...]:
        """Accept exact header values as one string or a bounded list."""

        values = _normalize_route_scalar_values(value, source="routing header values")
        if not values:
            raise ValueError("routing header values must contain at least one value")
        return values


class RouteMatchConfig(BaseModel):
    """Normalized route-match criteria evaluated against a `NatsEnvelope`.

    The model intentionally supports exact-value matching only.  Operators can
    combine subject wildcards, normalized metadata, labels, and approved header
    hints without introducing regular-expression or expression-language
    surfaces into the runtime path.
    """

    model_config = ConfigDict(extra="forbid")

    subject: str | None = None
    priority: tuple[str, ...] = Field(default_factory=tuple)
    classification: tuple[str, ...] = Field(default_factory=tuple)
    labels_all: tuple[str, ...] = Field(default_factory=tuple)
    labels_any: tuple[str, ...] = Field(default_factory=tuple)
    labels_none: tuple[str, ...] = Field(default_factory=tuple)
    headers: tuple[RouteHeaderMatchConfig, ...] = Field(default_factory=tuple)

    @field_validator("subject")
    @classmethod
    def validate_subject(cls, value: str | None) -> str | None:
        """Validate optional route subjects with the project NATS wildcard rules."""

        if value is None:
            return None
        return validate_subject_pattern(value)

    @field_validator("priority", "classification", mode="before")
    @classmethod
    def normalize_scalar_matches(cls, value: object) -> tuple[str, ...]:
        """Normalize exact-match priority and classification values."""

        return _normalize_route_scalar_values(value, source="routing match values")

    @field_validator("labels_all", "labels_any", "labels_none", mode="before")
    @classmethod
    def normalize_label_matches(cls, value: object) -> tuple[str, ...]:
        """Normalize label match lists with the same semicolon shorthand as metadata."""

        return _normalize_route_labels(value, source="routing labels")

    @field_validator("headers", mode="after")
    @classmethod
    def validate_headers(
        cls, value: tuple[RouteHeaderMatchConfig, ...]
    ) -> tuple[RouteHeaderMatchConfig, ...]:
        """Bound and de-duplicate header match names case-insensitively."""

        if len(value) > MAX_ROUTING_HEADERS:
            raise ValueError(f"routing match supports at most {MAX_ROUTING_HEADERS} headers")
        seen: set[str] = set()
        for header in value:
            lowered = header.name.casefold()
            if lowered in seen:
                raise ValueError("routing match must not contain duplicate header names")
            seen.add(lowered)
        return value

    @model_validator(mode="after")
    def validate_match_is_meaningful(self) -> RouteMatchConfig:
        """Reject empty or self-contradicting route matches."""

        if not (
            self.subject
            or self.priority
            or self.classification
            or self.labels_all
            or self.labels_any
            or self.labels_none
            or self.headers
        ):
            raise ValueError("routing route match must contain at least one criterion")

        blocked = set(self.labels_none)
        required = set(self.labels_all)
        optional = set(self.labels_any)
        if blocked.intersection(required):
            raise ValueError("routing labels_all and labels_none must not overlap")
        if optional and optional.issubset(blocked):
            raise ValueError("routing labels_any cannot be entirely blocked by labels_none")
        return self


class RouteTargetConfig(BaseModel):
    """One logical sink target selected by a routing policy.

    A plain string target in JSON is normalized to this model with
    `required=true`.  Operators must opt in explicitly before any target is
    treated as optional for ACK-gating.  Wait values are only valid on optional
    targets and are completed from per-sink-type defaults by the parent routing
    policy when omitted.
    """

    model_config = ConfigDict(extra="forbid")

    sink: str
    required: bool = True
    minimum_wait_ms: int | None = None
    timeout_ms: int | None = None

    @field_validator("sink")
    @classmethod
    def validate_sink(cls, value: str) -> str:
        """Validate logical sink target names used by fan-out policy."""

        return _normalize_routing_name(value, source="routing target sink")

    @field_validator("minimum_wait_ms", mode="before")
    @classmethod
    def validate_minimum_wait(cls, value: object) -> int | None:
        """Validate the optional-target grace period before ACK may proceed."""

        return _validate_fanout_wait_ms(
            value,
            source="routing target minimum_wait_ms",
            maximum=MAX_FANOUT_OPTIONAL_WAIT_MS,
        )

    @field_validator("timeout_ms", mode="before")
    @classmethod
    def validate_timeout(cls, value: object) -> int | None:
        """Validate the optional-target hard timeout."""

        return _validate_fanout_wait_ms(
            value,
            source="routing target timeout_ms",
            maximum=MAX_FANOUT_OPTIONAL_TIMEOUT_MS,
        )

    @model_validator(mode="after")
    def validate_ack_gate_shape(self) -> RouteTargetConfig:
        """Fail closed when wait policy is attached to a required target."""

        if self.required:
            if self.minimum_wait_ms is not None or self.timeout_ms is not None:
                raise ValueError("routing target wait policy is only valid when required is false")
            return self
        if (
            self.minimum_wait_ms is not None
            and self.timeout_ms is not None
            and self.timeout_ms < self.minimum_wait_ms
        ):
            raise ValueError("routing target timeout_ms must be at least minimum_wait_ms")
        return self


class RoutePolicyRouteConfig(BaseModel):
    """One named route and the logical sink targets it selects."""

    model_config = ConfigDict(extra="forbid")

    name: str
    match: RouteMatchConfig
    targets: tuple[RouteTargetConfig, ...]

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        """Validate route names for logs, operator output, and future metrics."""

        return _normalize_routing_name(value, source="routing route name")

    @field_validator("targets", mode="before")
    @classmethod
    def normalize_targets(cls, value: object) -> tuple[RouteTargetConfig, ...]:
        """Validate selected logical sink names without loading those sinks."""

        return _normalize_route_target_configs(value, source="routing route targets")


class RoutingMatchPolicyConfig(BaseModel):
    """Generic route selector configuration.

    This policy determines which logical sink target names match a normalized
    envelope.  It does not perform writes, commit sinks, or ACK JetStream
    messages by itself; fan-out execution and ACK quorum behavior are separate
    delivery features.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    mode: Literal["first", "all"] = "first"
    no_match: Literal["reject", "default_route", "ignore"] = "reject"
    target_sink_types: dict[str, FanoutAckGateSinkType] = Field(default_factory=dict)
    default_targets: tuple[RouteTargetConfig, ...] = Field(default_factory=tuple)
    routes: tuple[RoutePolicyRouteConfig, ...] = Field(default_factory=tuple)

    @field_validator("target_sink_types", mode="before")
    @classmethod
    def normalize_target_sink_types(cls, value: object) -> dict[str, FanoutAckGateSinkType]:
        """Validate the target-to-sink-type map used for ACK-gating defaults."""

        if value is None:
            return {}
        if not isinstance(value, dict):
            raise ValueError("routing.target_sink_types must be an object")
        normalized: dict[str, FanoutAckGateSinkType] = {}
        seen: set[str] = set()
        for raw_name, raw_type in value.items():
            name = _normalize_routing_name(raw_name, source="routing target_sink_types name")
            if name in seen:
                raise ValueError(f"routing.target_sink_types contains duplicate target {name!r}")
            if not isinstance(raw_type, str):
                raise ValueError("routing.target_sink_types values must be strings")
            sink_type = raw_type.strip().casefold()
            if sink_type not in FANOUT_ACK_GATE_SINK_TYPES:
                allowed = ", ".join(sorted(FANOUT_ACK_GATE_SINK_TYPES))
                raise ValueError(
                    f"routing.target_sink_types values must be one of these sink types: {allowed}"
                )
            seen.add(name)
            normalized[name] = cast("FanoutAckGateSinkType", sink_type)
        return normalized

    @field_validator("default_targets", mode="before")
    @classmethod
    def normalize_default_targets(cls, value: object) -> tuple[RouteTargetConfig, ...]:
        """Validate fallback logical sink names for no-match handling."""

        if value is None:
            return ()
        return _normalize_route_target_configs(value, source="routing default_targets")

    @field_validator("routes", mode="after")
    @classmethod
    def validate_routes(
        cls, value: tuple[RoutePolicyRouteConfig, ...]
    ) -> tuple[RoutePolicyRouteConfig, ...]:
        """Bound route count and reject duplicate route names."""

        if len(value) > MAX_ROUTING_ROUTES:
            raise ValueError(f"routing supports at most {MAX_ROUTING_ROUTES} routes")
        seen: set[str] = set()
        for route in value:
            if route.name in seen:
                raise ValueError(f"routing contains duplicate route name {route.name!r}")
            seen.add(route.name)
        return value

    @model_validator(mode="after")
    def validate_policy(self) -> RoutingMatchPolicyConfig:
        """Fail closed for enabled policies that cannot select a safe target."""

        if self.enabled and not self.routes:
            raise ValueError("routing.enabled requires at least one route")
        if self.no_match == "default_route" and not self.default_targets:
            raise ValueError("routing.no_match default_route requires default_targets")
        if self.no_match != "default_route" and self.default_targets:
            raise ValueError("routing.default_targets is only valid with no_match default_route")
        self._apply_ack_gate_defaults()
        return self

    def _all_route_targets(self) -> tuple[RouteTargetConfig, ...]:
        """Return all configured route and default targets for validation."""

        targets: list[RouteTargetConfig] = list(self.default_targets)
        for route in self.routes:
            targets.extend(route.targets)
        return tuple(targets)

    def target_names(self) -> tuple[str, ...]:
        """Return every logical sink target referenced by this policy.

        The tuple is de-duplicated in first-seen order so CLI reports stay
        stable while validation can compare the route policy with the named
        sink registry.
        """

        ordered: list[str] = []
        seen: set[str] = set()
        for target in self._all_route_targets():
            if target.sink in seen:
                continue
            seen.add(target.sink)
            ordered.append(target.sink)
        return tuple(ordered)

    def _apply_ack_gate_defaults(self) -> None:
        """Apply fail-closed ACK-gating defaults to optional route targets."""

        if not self.enabled and not self.default_targets:
            return

        all_targets = self._all_route_targets()
        for target in all_targets:
            if target.required:
                continue
            sink_type = self.target_sink_types.get(target.sink)
            if sink_type is None:
                if target.minimum_wait_ms is not None and target.timeout_ms is not None:
                    continue
                raise ValueError(
                    "routing optional target policies require routing.target_sink_types "
                    f"for target {target.sink!r} when wait values are not explicit"
                )
            defaults = FANOUT_OPTIONAL_ACK_DEFAULTS[sink_type]
            if target.minimum_wait_ms is None:
                target.minimum_wait_ms = defaults["minimum_wait_ms"]
            if target.timeout_ms is None:
                target.timeout_ms = defaults["timeout_ms"]
            if target.timeout_ms < target.minimum_wait_ms:
                raise ValueError("routing target timeout_ms must be at least minimum_wait_ms")


class SinkConfig(BaseModel):
    """Raw sink configuration selected through the safe registry."""

    model_config = ConfigDict(extra="allow")

    type: str

    @field_validator("type")
    @classmethod
    def validate_type(cls, value: str) -> str:
        """Normalize sink connector names before registry lookup."""

        if not isinstance(value, str):
            raise ValueError("sink.type must be a string")
        rendered = value.strip().lower()
        if not SINK_PLUGIN_NAME_RE.fullmatch(rendered):
            raise ValueError(
                "sink.type must start with a lowercase letter and contain only lowercase "
                "letters, digits, '_' or '-'"
            )
        return rendered


class SinkPluginConfig(BaseModel):
    """Optional allow-listed discovery for externally installed sink connectors.

    The default is deliberately disabled because Python entry-point loading is
    a code-execution boundary.  Built-in sinks such as Oracle and File do not
    need this setting.  Operators enable it only when they have installed and
    reviewed a trusted connector package and want the CLI registry to load that
    specific sink name.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    allowed_sinks: tuple[str, ...] = Field(default_factory=tuple)
    require_production_ready: bool = True

    @field_validator("allowed_sinks", mode="before")
    @classmethod
    def normalize_allowed_sinks(cls, value: object) -> tuple[str, ...]:
        """Normalize and validate the external connector allow-list."""

        if value is None:
            return ()
        if not isinstance(value, list | tuple):
            raise ValueError("plugins.allowed_sinks must be a list of sink names")
        normalized: list[str] = []
        seen: set[str] = set()
        for item in value:
            if not isinstance(item, str):
                raise ValueError("plugins.allowed_sinks entries must be strings")
            name = item.strip().lower()
            if not SINK_PLUGIN_NAME_RE.fullmatch(name):
                raise ValueError(
                    "plugins.allowed_sinks entries must start with a lowercase letter and "
                    "contain only lowercase letters, digits, '_' or '-'"
                )
            if name in seen:
                raise ValueError(f"plugins.allowed_sinks contains duplicate sink name {name!r}")
            seen.add(name)
            normalized.append(name)
        if len(normalized) > MAX_SINK_PLUGIN_NAMES:
            raise ValueError(
                f"plugins.allowed_sinks supports at most {MAX_SINK_PLUGIN_NAMES} names"
            )
        return tuple(normalized)

    @model_validator(mode="after")
    def validate_enabled_policy(self) -> SinkPluginConfig:
        """Require an explicit allow-list when plugin discovery is enabled."""

        if self.enabled and not self.allowed_sinks:
            raise ValueError("plugins.enabled requires at least one allowed sink name")
        return self


class AppConfig(BaseModel):
    """Top-level application configuration."""

    model_config = ConfigDict(extra="forbid")

    nats: NatsConfig
    consumer_management: ConsumerManagementConfig = Field(default_factory=ConsumerManagementConfig)
    push_consumer: PushConsumerConfig = Field(default_factory=PushConsumerConfig)
    delivery: DeliveryConfig = Field(default_factory=DeliveryConfig)
    dead_letter: DeadLetterConfig = Field(default_factory=DeadLetterConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    metrics: MetricsConfig = Field(default_factory=MetricsConfig)
    advisories: JetStreamAdvisoryConfig = Field(default_factory=JetStreamAdvisoryConfig)
    message_metadata: MessageMetadataConfig = Field(default_factory=MessageMetadataConfig)
    mission_metadata: MissionMetadataConfig = Field(default_factory=MissionMetadataConfig)
    security_labels: SecurityLabelProfileConfig = Field(default_factory=SecurityLabelProfileConfig)
    encryption: EncryptionConfig = Field(default_factory=EncryptionConfig)
    message_authenticity: MessageAuthenticityConfig = Field(
        default_factory=MessageAuthenticityConfig
    )
    custody: CustodyConfig = Field(default_factory=CustodyConfig)
    size_policy: SizePolicyConfig = Field(default_factory=SizePolicyConfig)
    pre_sink_policy: PreSinkPolicyConfig = Field(default_factory=PreSinkPolicyConfig)
    routing: RoutingMatchPolicyConfig = Field(default_factory=RoutingMatchPolicyConfig)
    plugins: SinkPluginConfig = Field(default_factory=SinkPluginConfig)
    sinks: dict[str, SinkConfig] = Field(default_factory=dict)
    sink: SinkConfig

    @model_validator(mode="before")
    @classmethod
    def normalize_inline_fanout_config(cls, value: object) -> object:
        """Translate the compact `sink.type=fanout` form into core sections.

        The public fan-out example keeps child sinks and routes close together
        under the active sink.  Internally, the framework already validates
        named sinks and route policy as top-level sections.  This normalization
        accepts the compact form while preserving one validation path for both
        styles.
        """

        if not isinstance(value, dict):
            return value
        raw_sink = value.get("sink")
        if not isinstance(raw_sink, dict):
            return value
        raw_type = raw_sink.get("type")
        if not isinstance(raw_type, str) or raw_type.strip().lower() != "fanout":
            return value

        prepared = dict(value)
        prepared_sink = dict(raw_sink)
        inline_sinks = prepared_sink.pop("sinks", None)

        if inline_sinks is not None:
            if "sinks" in prepared:
                raise ValueError(
                    "sink.type fanout must not define both sink.sinks and top-level sinks"
                )
            prepared["sinks"] = inline_sinks

        inline_routing = _inline_fanout_routing_from_sink(
            prepared_sink,
            prepared.get("sinks"),
        )
        if inline_routing is not None:
            if "routing" in prepared:
                raise ValueError(
                    "sink.type fanout must not define both sink routing fields and "
                    "top-level routing"
                )
            prepared["routing"] = inline_routing

        prepared["sink"] = prepared_sink
        return prepared

    @model_validator(mode="before")
    @classmethod
    def enrich_routing_with_named_sink_types(cls, value: object) -> object:
        """Use named sink definitions as the ACK-gate sink-type source when present.

        The routing policy is validated before the full AppConfig instance exists.
        This pre-validation pass fills missing `routing.target_sink_types` entries
        from top-level `sinks` so optional fan-out wait defaults can be applied
        without asking operators to duplicate sink type names in two sections.
        """

        if not isinstance(value, dict):
            return value
        raw_sinks = value.get("sinks")
        raw_routing = value.get("routing")
        if not isinstance(raw_sinks, dict) or not isinstance(raw_routing, dict):
            return value

        named_sink_types: dict[str, str] = {}
        for raw_name, raw_sink in raw_sinks.items():
            if not isinstance(raw_name, str) or not isinstance(raw_sink, dict):
                continue
            raw_type = raw_sink.get("type")
            if not isinstance(raw_type, str):
                continue
            sink_type = raw_type.strip().lower()
            if sink_type in FANOUT_ACK_GATE_SINK_TYPES:
                named_sink_types[raw_name] = sink_type

        if not named_sink_types:
            return value

        prepared = dict(value)
        prepared_routing = dict(raw_routing)
        raw_target_sink_types = prepared_routing.get("target_sink_types")
        target_sink_types = (
            dict(raw_target_sink_types) if isinstance(raw_target_sink_types, dict) else {}
        )
        for target_name in _raw_routing_target_names(prepared_routing):
            target_sink_types.setdefault(target_name, named_sink_types.get(target_name))
        prepared_routing["target_sink_types"] = {
            name: sink_type
            for name, sink_type in target_sink_types.items()
            if sink_type is not None
        }
        prepared["routing"] = prepared_routing
        return prepared

    @field_validator("sinks", mode="before")
    @classmethod
    def normalize_named_sinks(cls, value: object) -> dict[str, object]:
        """Validate the named sink registry without opening any destination."""

        if value is None:
            return {}
        if not isinstance(value, dict):
            raise ValueError("sinks must be an object of named sink configurations")
        if len(value) > MAX_NAMED_SINKS:
            raise ValueError(f"sinks supports at most {MAX_NAMED_SINKS} named instances")

        normalized: dict[str, object] = {}
        seen: set[str] = set()
        for raw_name, raw_config in value.items():
            name = _normalize_sink_instance_name(raw_name, source="sinks name")
            if name in seen:
                raise ValueError(f"sinks contains duplicate named sink {name!r}")
            if not isinstance(raw_config, dict):
                raise ValueError(f"sinks.{name} must be an object")
            seen.add(name)
            normalized[name] = raw_config
        return normalized

    @model_validator(mode="after")
    def validate_named_sink_references(self) -> AppConfig:
        """Ensure route targets reference declared sink instances when a registry exists."""

        if not self.sinks:
            validate_in_progress_consumer_policy(
                delivery=self.delivery,
                consumer_management=self.consumer_management,
                durable=self.nats.durable,
            )
            return self

        referenced_targets = set(self.routing.target_names())
        unknown = sorted(target for target in referenced_targets if target not in self.sinks)
        if unknown:
            joined = ", ".join(unknown)
            raise ValueError(f"routing targets reference unknown named sink(s): {joined}")

        unknown_type_entries = sorted(
            target for target in self.routing.target_sink_types if target not in self.sinks
        )
        if unknown_type_entries:
            joined = ", ".join(unknown_type_entries)
            raise ValueError(
                f"routing.target_sink_types references unknown named sink(s): {joined}"
            )

        mismatches: list[str] = []
        for target, sink_type in self.routing.target_sink_types.items():
            configured_type = self.sinks[target].type
            if configured_type != sink_type:
                mismatches.append(
                    f"{target} configured as {configured_type}, routed as {sink_type}"
                )
        if mismatches:
            joined = "; ".join(mismatches)
            raise ValueError(f"routing.target_sink_types must match named sink types: {joined}")
        validate_in_progress_consumer_policy(
            delivery=self.delivery,
            consumer_management=self.consumer_management,
            durable=self.nats.durable,
        )
        return self


ENV_OVERRIDES: dict[str, tuple[str, ...]] = {
    "NATS_SINKS_NATS_URL": ("nats", "url"),
    "NATS_SINKS_NATS_STREAM": ("nats", "stream"),
    "NATS_SINKS_NATS_CONSUMER": ("nats", "consumer"),
    "NATS_SINKS_NATS_SUBJECT": ("nats", "subject"),
    "NATS_SINKS_NATS_NO_ECHO": ("nats", "no_echo"),
    "NATS_SINKS_CONSUMER_MANAGEMENT_MODE": ("consumer_management", "mode"),
    "NATS_SINKS_LOG_LEVEL": ("logging", "level"),
    "NATS_SINKS_ENCRYPTION_ENABLED": ("encryption", "enabled"),
    "NATS_SINKS_ENCRYPTION_ALGORITHM": ("encryption", "algorithm"),
    "NATS_SINKS_ENCRYPTION_KEY_ID": ("encryption", "key_id"),
    "NATS_SINKS_ENCRYPTION_KEY_B64_ENV": ("encryption", "key_b64_env"),
    "NATS_SINKS_MESSAGE_AUTHENTICITY_ENABLED": ("message_authenticity", "enabled"),
    "NATS_SINKS_MESSAGE_AUTHENTICITY_SIGNATURE_HEADER": (
        "message_authenticity",
        "signature_header",
    ),
    "NATS_SINKS_MESSAGE_AUTHENTICITY_ALGORITHM_HEADER": (
        "message_authenticity",
        "algorithm_header",
    ),
    "NATS_SINKS_MESSAGE_AUTHENTICITY_KEY_ID_HEADER": (
        "message_authenticity",
        "key_id_header",
    ),
    "NATS_SINKS_PRIORITY_HEADER": ("message_metadata", "priority", "header"),
    "NATS_SINKS_PRIORITY_DEFAULT": ("message_metadata", "priority", "default"),
    "NATS_SINKS_CLASSIFICATION_HEADER": (
        "message_metadata",
        "classification",
        "header",
    ),
    "NATS_SINKS_CLASSIFICATION_DEFAULT": (
        "message_metadata",
        "classification",
        "default",
    ),
    "NATS_SINKS_LABELS_HEADER": ("message_metadata", "labels", "header"),
    "NATS_SINKS_LABELS_DEFAULT": ("message_metadata", "labels", "default"),
    "NATS_SINKS_MISSION_METADATA_ENABLED": ("mission_metadata", "enabled"),
    "NATS_SINKS_MISSION_METADATA_HEADER": ("mission_metadata", "header"),
    "NATS_SINKS_SECURITY_LABELS_ENABLED": ("security_labels", "enabled"),
    "NATS_SINKS_SECURITY_LABELS_HEADER": ("security_labels", "header"),
    "NATS_SINKS_CUSTODY_ENABLED": ("custody", "enabled"),
    "NATS_SINKS_CUSTODY_ALGORITHM": ("custody", "algorithm"),
    "NATS_SINKS_CUSTODY_KEY_ID": ("custody", "key_id"),
    "NATS_SINKS_ADVISORIES_ENABLED": ("advisories", "enabled"),
    "NATS_SINKS_SINK_TYPE": ("sink", "type"),
}


def _set_nested(config: dict[str, Any], path: tuple[str, ...], value: str) -> None:
    current = config
    for part in path[:-1]:
        next_value = current.setdefault(part, {})
        if not isinstance(next_value, dict):
            raise ConfigurationError(f"cannot apply environment override for {'.'.join(path)}")
        current = next_value
    current[path[-1]] = value


def apply_environment_overrides(raw_config: dict[str, Any]) -> dict[str, Any]:
    """Apply a small, explicit set of environment overrides."""

    config = copy.deepcopy(raw_config)
    for env_name, path in ENV_OVERRIDES.items():
        value = os.getenv(env_name)
        if value is not None:
            _set_nested(config, path, value)
    return config


def _reject_duplicate_object_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Reject ambiguous JSON objects instead of accepting the last duplicate key."""

    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON object key: {key}")
        result[key] = value
    return result


def _reject_nonstandard_json_constant(value: str) -> None:
    """Reject Python JSON extensions such as NaN and Infinity in config files."""

    raise ValueError(f"non-standard JSON constant is not allowed: {value}")


def load_json(path: str | Path) -> dict[str, Any]:
    """Load a bounded JSON configuration file and require an object at the root."""

    file_path = Path(path)
    try:
        raw_bytes = file_path.read_bytes()
    except OSError as exc:
        raise ConfigurationError(f"failed to read configuration file {file_path}") from exc
    if len(raw_bytes) > MAX_CONFIG_BYTES:
        raise ConfigurationError(
            f"configuration file {file_path} exceeds the {MAX_CONFIG_BYTES} byte limit"
        )
    try:
        raw_text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ConfigurationError(f"configuration file {file_path} is not valid UTF-8") from exc
    try:
        raw = json.loads(
            raw_text,
            object_pairs_hook=_reject_duplicate_object_keys,
            parse_constant=_reject_nonstandard_json_constant,
        )
    except json.JSONDecodeError as exc:
        raise ConfigurationError(f"configuration file {file_path} is not valid JSON") from exc
    except ValueError as exc:
        raise ConfigurationError(f"configuration file {file_path} is ambiguous: {exc}") from exc

    if not isinstance(raw, dict):
        raise ConfigurationError("configuration root must be a mapping")
    return raw


def load_config(path: str | Path, *, env_overrides: bool = True) -> AppConfig:
    """Load and validate an application configuration."""

    raw = load_json(path)
    if env_overrides:
        raw = apply_environment_overrides(raw)
    try:
        return AppConfig.model_validate(raw)
    except PydanticValidationError as exc:
        raise ConfigurationError(str(exc)) from exc


def _redact_value(key: str, value: Any) -> Any:
    if value is None:
        return None
    key_lower = key.lower()
    if key_lower in {"websocket_headers", "websocket_headers_env"} and isinstance(value, dict):
        return {str(header_name): "********" for header_name in value}
    if any(part in key_lower for part in SENSITIVE_KEY_PARTS):
        return "********"
    if key_lower in {"dsn", "url"} and isinstance(value, str) and "@" in value:
        return "********"
    return value


def redact_mapping(value: Any) -> Any:
    """Return a copy of a mapping/list tree with secret-looking values redacted."""

    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    if isinstance(value, dict):
        rendered: dict[Any, Any] = {}
        for key, item in value.items():
            key_text = str(key)
            if key_text == "sinks" and isinstance(item, dict):
                rendered[key] = {
                    sink_name: redact_mapping(sink_config)
                    for sink_name, sink_config in item.items()
                }
            elif key_text == "target_sink_types" and isinstance(item, dict):
                rendered[key] = dict(item)
            else:
                rendered[key] = redact_mapping(_redact_value(key_text, item))
        return rendered
    if isinstance(value, list):
        return [redact_mapping(item) for item in value]
    return value


def redacted_config(config: AppConfig) -> dict[str, Any]:
    """Return a redacted, serializable effective configuration."""

    return cast("dict[str, Any]", redact_mapping(config.model_dump(mode="json")))
