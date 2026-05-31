# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import json
from pathlib import Path

import pytest

from nats_sinks.core.errors import ValidationError
from nats_sinks.core.metadata_profiles import (
    ARTIFACT_REFERENCE_PROFILE,
    DATA_QUALITY_PROFILE,
    GEO_TEMPORAL_TRACK_FIX_PROFILE,
    OBJECT_RELATIONSHIP_PROFILE,
)
from nats_sinks.core.mission_metadata import normalize_mission_metadata_object

GOOD_SHA = "0" * 64


def _normalize(value: object) -> dict[str, object]:
    return normalize_mission_metadata_object(value, source="test metadata")


def test_artifact_reference_profile_accepts_generic_document_reference() -> None:
    normalized = _normalize(
        {
            "profile": ARTIFACT_REFERENCE_PROFILE,
            "artifact_id": "doc-1001",
            "uri": "s3://example-bucket/documents/doc-1001.json",
            "media_type": "application/json",
            "size_bytes": 2048,
            "sha256": GOOD_SHA,
            "created_at": "2026-05-31T10:15:00Z",
            "source": "document-pipeline",
            "relationship": "payload-reference",
            "retention_category": "audit",
            "classification": "internal",
            "labels": ["document", "audit"],
        }
    )

    assert normalized["artifact_id"] == "doc-1001"


@pytest.mark.parametrize(
    ("field", "value", "match"),
    [
        ("sha256", "not-a-digest", "SHA-256"),
        ("uri", "ftp://example.test/file", "schemes"),
        ("size_bytes", -1, "outside"),
        ("labels", "document", "list of strings"),
    ],
)
def test_artifact_reference_profile_rejects_invalid_values(
    field: str,
    value: object,
    match: str,
) -> None:
    metadata = {
        "profile": ARTIFACT_REFERENCE_PROFILE,
        "artifact_id": "artifact-1",
        "uri": "https://example.test/artifact-1",
        "media_type": "application/octet-stream",
        "sha256": GOOD_SHA,
    }
    metadata[field] = value

    with pytest.raises(ValidationError, match=match):
        _normalize(metadata)


def test_artifact_reference_profile_rejects_missing_digest() -> None:
    with pytest.raises(ValidationError, match="sha256"):
        _normalize(
            {
                "profile": ARTIFACT_REFERENCE_PROFILE,
                "artifact_id": "artifact-1",
                "uri": "https://example.test/artifact-1",
                "media_type": "application/octet-stream",
            }
        )


def test_data_quality_profile_accepts_bounded_scores() -> None:
    normalized = _normalize(
        {
            "profile": DATA_QUALITY_PROFILE,
            "accuracy": 0.95,
            "completeness": 1.0,
            "confidence": 0.87,
            "quality_source": "synthetic-validator",
            "assessed_at": "2026-05-31T10:20:00Z",
        }
    )

    assert normalized["confidence"] == 0.87


@pytest.mark.parametrize(
    "metadata",
    [
        {"profile": DATA_QUALITY_PROFILE, "accuracy": 1.2},
        {"profile": DATA_QUALITY_PROFILE, "assessed_at": "not-a-timestamp"},
        {"profile": DATA_QUALITY_PROFILE, "confidence": "high"},
    ],
)
def test_data_quality_profile_rejects_invalid_metadata(metadata: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _normalize(metadata)


def test_track_fix_profile_accepts_fleet_tracking_metadata() -> None:
    normalized = _normalize(
        {
            "profile": GEO_TEMPORAL_TRACK_FIX_PROFILE,
            "track_id": "asset-1001",
            "source_system": "fleet-tracker",
            "event_time": "2026-05-31T10:25:00Z",
            "receive_time": "2026-05-31T10:25:02Z",
            "position_kind": "coordinates",
            "position_reference": {"latitude": 52.0, "longitude": 5.0},
            "position_quality": "gnss",
            "speed": 12.5,
            "heading": 180.0,
            "precision_category": "full",
            "redaction_level": "none",
            "confidence": 0.91,
            "synthetic": True,
        }
    )

    assert normalized["track_id"] == "asset-1001"


@pytest.mark.parametrize(
    ("field", "value", "match"),
    [
        ("heading", 361, "heading"),
        ("confidence", -0.1, "confidence"),
        ("position_kind", "magic", "position_kind"),
        ("synthetic", "yes", "synthetic"),
    ],
)
def test_track_fix_profile_rejects_invalid_values(
    field: str,
    value: object,
    match: str,
) -> None:
    metadata = {
        "profile": GEO_TEMPORAL_TRACK_FIX_PROFILE,
        "track_id": "asset-1001",
        "source_system": "fleet-tracker",
        "event_time": "2026-05-31T10:25:00Z",
        field: value,
    }

    with pytest.raises(ValidationError, match=match):
        _normalize(metadata)


def test_track_fix_profile_rejects_invalid_coordinates() -> None:
    with pytest.raises(ValidationError, match="latitude"):
        _normalize(
            {
                "profile": GEO_TEMPORAL_TRACK_FIX_PROFILE,
                "track_id": "asset-1001",
                "source_system": "fleet-tracker",
                "event_time": "2026-05-31T10:25:00Z",
                "position_reference": {"latitude": 91.0, "longitude": 5.0},
            }
        )


def test_object_relationship_profile_accepts_object_upsert() -> None:
    normalized = _normalize(
        {
            "profile": OBJECT_RELATIONSHIP_PROFILE,
            "object_id": "server-1001",
            "object_type": "configuration_item",
            "object_version": "7",
            "object_operation": "upsert",
            "source_system": "cmdb",
            "event_time": "2026-05-31T10:30:00Z",
            "data_quality": {"confidence": 0.9, "quality_source": "cmdb-sync"},
        }
    )

    assert normalized["object_operation"] == "upsert"


def test_object_relationship_profile_accepts_relationship_upsert() -> None:
    normalized = _normalize(
        {
            "profile": OBJECT_RELATIONSHIP_PROFILE,
            "object_id": "rel-1001",
            "object_type": "dependency",
            "object_operation": "relationship_upsert",
            "relationship_id": "rel-1001",
            "relationship_type": "depends_on",
            "source_object_id": "service-1",
            "target_object_id": "database-1",
        }
    )

    assert normalized["target_object_id"] == "database-1"


@pytest.mark.parametrize(
    "metadata",
    [
        {
            "profile": OBJECT_RELATIONSHIP_PROFILE,
            "object_id": "object-1",
            "object_type": "thing",
            "object_operation": "unsupported",
        },
        {
            "profile": OBJECT_RELATIONSHIP_PROFILE,
            "object_id": "rel-1",
            "object_type": "dependency",
            "object_operation": "relationship_upsert",
            "relationship_id": "rel-1",
            "source_object_id": "a",
        },
        {
            "profile": OBJECT_RELATIONSHIP_PROFILE,
            "object_id": "object-1",
            "object_type": "thing",
            "object_operation": "tombstone",
            "tombstone": "yes",
        },
    ],
)
def test_object_relationship_profile_rejects_invalid_metadata(
    metadata: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        _normalize(metadata)


def test_unknown_mission_metadata_profile_remains_backward_compatible() -> None:
    normalized = _normalize({"profile": "operator-defined-v1", "custom_value": "allowed"})

    assert normalized == {"profile": "operator-defined-v1", "custom_value": "allowed"}


def test_metadata_profile_examples_are_valid_json_and_profiles() -> None:
    examples = Path("examples/metadata-profiles")
    for path in sorted(examples.glob("*.json")):
        normalized = _normalize(json.loads(path.read_text(encoding="utf-8")))
        assert normalized["profile"]
