# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""Focused tests for extended Oracle lineage metadata fields."""

from __future__ import annotations

import pytest

from nats_sinks.oracle.config import OracleColumnMapping
from nats_sinks.oracle.lineage import build_oracle_lineage_query


@pytest.mark.parametrize(
    ("field", "json_path"),
    [
        ("event_id", "$.event_id"),
        ("artifact_id", "$.artifact_id"),
        ("artifact_sha256", "$.artifact_sha256"),
        ("payload_sha256", "$.payload_sha256"),
        ("source_gateway", "$.source_gateway"),
        ("source_system", "$.source_system"),
        ("collection_id", "$.collection_id"),
        ("segment_id", "$.segment_id"),
        ("sensor_id", "$.sensor_id"),
        ("friendly_track_id", "$.friendly_track_id"),
        ("unit_reference", "$.unit_reference"),
        ("object_id", "$.object_id"),
        ("object_type", "$.object_type"),
        ("object_version", "$.object_version"),
        ("relationship_id", "$.relationship_id"),
        ("schema_profile", "$.schema_profile"),
        ("schema_version", "$.schema_version"),
        ("presentation_timestamp", "$.presentation_timestamp"),
        ("event_time", "$.event_time"),
        ("receive_time", "$.receive_time"),
    ],
)
def test_oracle_lineage_query_supports_extended_metadata_fields(
    field: str,
    json_path: str,
) -> None:
    """Extended lineage fields should stay allow-listed and bind-only."""

    query = build_oracle_lineage_query(
        table="nats_sink_events",
        columns=OracleColumnMapping(),
        field=field,
        value="lookup-value",
        limit=5,
    )

    assert query.field == field
    assert query.binds == {"lineage_value": "lookup-value"}
    assert "lookup-value" not in query.sql
    assert f"json_value(MISSION_METADATA_JSON, '{json_path}')" in query.sql
    assert "fetch first 5 rows only" in query.sql
