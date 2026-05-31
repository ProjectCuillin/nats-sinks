# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""First-party generic metadata profile validators.

These profiles are optional mission-metadata shapes. They intentionally stay
generic so the same validation surface works for commercial data pipelines,
media custody, object streams, fleet tracking, and synthetic mission-support
examples without implementing any domain protocol.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from nats_sinks.core.errors import ValidationError

ARTIFACT_REFERENCE_PROFILE = "nats-sinks.artifact-reference.v1"
DATA_QUALITY_PROFILE = "nats-sinks.data-quality.v1"
GEO_TEMPORAL_TRACK_FIX_PROFILE = "nats-sinks.geo-temporal-track-fix.v1"
OBJECT_RELATIONSHIP_PROFILE = "nats-sinks.object-relationship.v1"

STANDARD_MISSION_METADATA_PROFILES = frozenset(
    {
        ARTIFACT_REFERENCE_PROFILE,
        DATA_QUALITY_PROFILE,
        GEO_TEMPORAL_TRACK_FIX_PROFILE,
        OBJECT_RELATIONSHIP_PROFILE,
    }
)

MAX_HEADING_DEGREES = 360
MIN_LATITUDE_DEGREES = -90
MAX_LATITUDE_DEGREES = 90
MIN_LONGITUDE_DEGREES = -180
MAX_LONGITUDE_DEGREES = 180

_SHA256_RE = re.compile(r"^[A-Fa-f0-9]{64}$")
_ALLOWED_ARTIFACT_URI_SCHEMES = frozenset({"artifact", "file", "https", "oci", "s3", "urn"})
_DATA_QUALITY_SCORE_FIELDS = frozenset(
    {
        "accuracy",
        "completeness",
        "consistency",
        "uniqueness",
        "timeliness",
        "validity",
        "granularity",
        "confidence",
    }
)
_TRACK_POSITION_KINDS = frozenset(
    {
        "coordinates",
        "grid",
        "reference",
        "redacted",
        "artifact_reference",
        "none",
    }
)
_TRACK_PRECISION_CATEGORIES = frozenset({"full", "reduced", "grid", "redacted", "reference"})
_TRACK_REDACTION_LEVELS = frozenset({"none", "reduced_precision", "reference_only", "withheld"})
_OBJECT_OPERATIONS = frozenset(
    {"upsert", "relationship_upsert", "delete", "tombstone", "quality_update"}
)


def validate_standard_mission_metadata_profile(
    metadata: Mapping[str, Any],
    *,
    source: str,
) -> None:
    """Apply first-party profile checks to known mission metadata profiles."""

    profile = metadata.get("profile")
    if profile == ARTIFACT_REFERENCE_PROFILE:
        _validate_artifact_reference(metadata, source=source)
    elif profile == DATA_QUALITY_PROFILE:
        _validate_data_quality(metadata, source=source)
    elif profile == GEO_TEMPORAL_TRACK_FIX_PROFILE:
        _validate_track_fix(metadata, source=source)
    elif profile == OBJECT_RELATIONSHIP_PROFILE:
        _validate_object_relationship(metadata, source=source)


def _require_text(
    metadata: Mapping[str, Any],
    field: str,
    *,
    source: str,
    maximum: int = 256,
) -> str:
    value = metadata.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{source}.{field} must be a non-empty string")
    if len(value) > maximum:
        raise ValidationError(f"{source}.{field} must not exceed {maximum} characters")
    return value


def _optional_text(
    metadata: Mapping[str, Any],
    field: str,
    *,
    source: str,
    maximum: int = 256,
) -> str | None:
    value = metadata.get(field)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{source}.{field} must be a non-empty string when present")
    if len(value) > maximum:
        raise ValidationError(f"{source}.{field} must not exceed {maximum} characters")
    return value


def _require_sha256(metadata: Mapping[str, Any], field: str, *, source: str) -> str:
    value = _require_text(metadata, field, source=source, maximum=64)
    if _SHA256_RE.fullmatch(value) is None:
        raise ValidationError(f"{source}.{field} must be a 64 character SHA-256 hex digest")
    return value.lower()


def _optional_sha256(metadata: Mapping[str, Any], field: str, *, source: str) -> None:
    if metadata.get(field) is not None:
        _require_sha256(metadata, field, source=source)


def _require_timestamp(metadata: Mapping[str, Any], field: str, *, source: str) -> None:
    value = _require_text(metadata, field, source=source, maximum=64)
    _validate_timestamp(value, field=f"{source}.{field}")


def _optional_timestamp(metadata: Mapping[str, Any], field: str, *, source: str) -> None:
    value = metadata.get(field)
    if value is not None:
        if not isinstance(value, str):
            raise ValidationError(f"{source}.{field} must be an ISO-8601 timestamp string")
        _validate_timestamp(value, field=f"{source}.{field}")


def _validate_timestamp(value: str, *, field: str) -> None:
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValidationError(f"{field} must be an ISO-8601 timestamp") from exc


def _optional_score(metadata: Mapping[str, Any], field: str, *, source: str) -> None:
    value = metadata.get(field)
    if value is None:
        return
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ValidationError(f"{source}.{field} must be a numeric score from 0.0 to 1.0")
    if value < 0 or value > 1:
        raise ValidationError(f"{source}.{field} must be between 0.0 and 1.0")


def _optional_enum(
    metadata: Mapping[str, Any],
    field: str,
    *,
    source: str,
    allowed: frozenset[str],
) -> None:
    value = metadata.get(field)
    if value is None:
        return
    if not isinstance(value, str) or value not in allowed:
        options = ", ".join(sorted(allowed))
        raise ValidationError(f"{source}.{field} must be one of: {options}")


def _validate_string_list(metadata: Mapping[str, Any], field: str, *, source: str) -> None:
    value = metadata.get(field)
    if value is None:
        return
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        raise ValidationError(f"{source}.{field} must be a list of strings")
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            raise ValidationError(f"{source}.{field}[{index}] must be a non-empty string")


def _validate_artifact_reference(metadata: Mapping[str, Any], *, source: str) -> None:
    _require_text(metadata, "artifact_id", source=source)
    uri = _require_text(metadata, "uri", source=source, maximum=2048)
    parsed = urlparse(uri)
    if parsed.scheme not in _ALLOWED_ARTIFACT_URI_SCHEMES:
        options = ", ".join(sorted(_ALLOWED_ARTIFACT_URI_SCHEMES))
        raise ValidationError(f"{source}.uri must use one of these schemes: {options}")
    if parsed.scheme in {"https", "oci", "s3", "artifact"} and not parsed.netloc:
        raise ValidationError(f"{source}.uri must include a location for scheme {parsed.scheme}")
    _require_text(metadata, "media_type", source=source, maximum=128)
    _require_sha256(metadata, "sha256", source=source)
    size_bytes = metadata.get("size_bytes")
    if size_bytes is not None:
        if not isinstance(size_bytes, int) or isinstance(size_bytes, bool):
            raise ValidationError(f"{source}.size_bytes must be an integer when present")
        if size_bytes < 0 or size_bytes > 10 * 1024 * 1024 * 1024 * 1024:
            raise ValidationError(f"{source}.size_bytes is outside the supported range")
    _optional_timestamp(metadata, "created_at", source=source)
    _optional_text(metadata, "source", source=source)
    _optional_text(metadata, "relationship", source=source)
    _optional_text(metadata, "retention_category", source=source)
    _optional_text(metadata, "classification", source=source)
    _validate_string_list(metadata, "labels", source=source)
    encryption = metadata.get("encryption")
    if encryption is not None and not isinstance(encryption, Mapping):
        raise ValidationError(f"{source}.encryption must be an object when present")


def _validate_data_quality(metadata: Mapping[str, Any], *, source: str) -> None:
    for field in _DATA_QUALITY_SCORE_FIELDS:
        _optional_score(metadata, field, source=source)
    _optional_text(metadata, "quality_source", source=source)
    _optional_timestamp(metadata, "assessed_at", source=source)


def _validate_embedded_data_quality(
    metadata: Mapping[str, Any],
    field: str,
    *,
    source: str,
) -> None:
    value = metadata.get(field)
    if value is None:
        return
    if not isinstance(value, Mapping):
        raise ValidationError(f"{source}.{field} must be an object when present")
    _validate_data_quality(value, source=f"{source}.{field}")


def _validate_track_fix(metadata: Mapping[str, Any], *, source: str) -> None:
    _require_text(metadata, "track_id", source=source)
    _require_text(metadata, "source_system", source=source)
    _require_timestamp(metadata, "event_time", source=source)
    _optional_timestamp(metadata, "receive_time", source=source)
    _optional_enum(metadata, "position_kind", source=source, allowed=_TRACK_POSITION_KINDS)
    _optional_enum(
        metadata,
        "precision_category",
        source=source,
        allowed=_TRACK_PRECISION_CATEGORIES,
    )
    _optional_enum(metadata, "redaction_level", source=source, allowed=_TRACK_REDACTION_LEVELS)
    _optional_score(metadata, "confidence", source=source)
    _validate_non_negative_number(metadata, "speed", source=source)
    _validate_non_negative_number(
        metadata,
        "altitude_or_elevation",
        source=source,
        allow_negative=True,
    )
    heading = metadata.get("heading")
    if heading is not None:
        if not isinstance(heading, (int, float)) or isinstance(heading, bool):
            raise ValidationError(f"{source}.heading must be numeric when present")
        if heading < 0 or heading > MAX_HEADING_DEGREES:
            raise ValidationError(f"{source}.heading must be between 0 and 360")
    position = metadata.get("position_reference")
    if isinstance(position, Mapping):
        _validate_coordinate(position, "latitude", source=f"{source}.position_reference")
        _validate_coordinate(position, "longitude", source=f"{source}.position_reference")
    synthetic = metadata.get("synthetic")
    if synthetic is not None and not isinstance(synthetic, bool):
        raise ValidationError(f"{source}.synthetic must be a boolean when present")
    _validate_embedded_data_quality(metadata, "data_quality", source=source)


def _validate_non_negative_number(
    metadata: Mapping[str, Any],
    field: str,
    *,
    source: str,
    allow_negative: bool = False,
) -> None:
    value = metadata.get(field)
    if value is None:
        return
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ValidationError(f"{source}.{field} must be numeric when present")
    if not allow_negative and value < 0:
        raise ValidationError(f"{source}.{field} must not be negative")


def _validate_coordinate(metadata: Mapping[str, Any], field: str, *, source: str) -> None:
    value = metadata.get(field)
    if value is None:
        return
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ValidationError(f"{source}.{field} must be numeric when present")
    if field == "latitude" and (
        value < MIN_LATITUDE_DEGREES or value > MAX_LATITUDE_DEGREES
    ):
        raise ValidationError(f"{source}.{field} must be between -90 and 90")
    if field == "longitude" and (
        value < MIN_LONGITUDE_DEGREES or value > MAX_LONGITUDE_DEGREES
    ):
        raise ValidationError(f"{source}.{field} must be between -180 and 180")


def _validate_object_relationship(metadata: Mapping[str, Any], *, source: str) -> None:
    _require_text(metadata, "object_id", source=source)
    _require_text(metadata, "object_type", source=source)
    _optional_text(metadata, "object_version", source=source)
    _optional_text(metadata, "correlation_id", source=source)
    _optional_text(metadata, "source_system", source=source)
    _optional_text(metadata, "owner", source=source)
    _optional_text(metadata, "schema_profile", source=source)
    _optional_text(metadata, "schema_version", source=source)
    _optional_timestamp(metadata, "event_time", source=source)
    _optional_timestamp(metadata, "receive_time", source=source)
    operation = _require_text(metadata, "object_operation", source=source)
    if operation not in _OBJECT_OPERATIONS:
        options = ", ".join(sorted(_OBJECT_OPERATIONS))
        raise ValidationError(f"{source}.object_operation must be one of: {options}")
    tombstone = metadata.get("tombstone")
    if tombstone is not None and not isinstance(tombstone, bool):
        raise ValidationError(f"{source}.tombstone must be a boolean when present")
    if operation == "relationship_upsert":
        _require_text(metadata, "relationship_id", source=source)
        _require_text(metadata, "relationship_type", source=source)
        _require_text(metadata, "source_object_id", source=source)
        _require_text(metadata, "target_object_id", source=source)
    _validate_embedded_data_quality(metadata, "data_quality", source=source)
