# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""Catalogue manifest export helpers.

The manifest is a local review artifact generated from an already validated
configuration. It never queries sinks, fetches payloads, or proves catalogue
registration. Its purpose is to give operators a redacted, repeatable summary
of the stream, subjects, sinks, metadata profiles, and governance posture they
intend to run.
"""

from __future__ import annotations

from typing import Any

from nats_sinks.core.config import AppConfig, redacted_config
from nats_sinks.core.metadata_profiles import STANDARD_MISSION_METADATA_PROFILES
from nats_sinks.oracle.lineage import LINEAGE_FIELD_SPECS

CATALOG_MANIFEST_SCHEMA = "nats_sinks.catalog_manifest.v1"


def build_catalog_manifest(
    config: AppConfig,
    *,
    dataset_name: str | None = None,
) -> dict[str, Any]:
    """Return a redacted data-product manifest for a validated config."""

    active_sink = config.sink.type
    named_sinks = {
        name: sink_config.type for name, sink_config in sorted(config.sinks.items())
    }
    subject_patterns = [config.nats.subject]
    if config.consumer_management.filter_subjects:
        subject_patterns.extend(config.consumer_management.filter_subjects)

    manifest = {
        "schema": CATALOG_MANIFEST_SCHEMA,
        "dataset": {
            "name": dataset_name or config.nats.stream,
            "stream": config.nats.stream,
            "consumer": config.nats.consumer,
            "subject_patterns": subject_patterns,
        },
        "sinks": {
            "active": active_sink,
            "named": named_sinks,
        },
        "routing": {
            "enabled": config.routing.enabled,
            "mode": config.routing.mode,
            "default_targets": [
                target.sink for target in config.routing.default_targets
            ],
            "routes": [
                {
                    "name": route.name,
                    "targets": [target.sink for target in route.targets],
                }
                for route in config.routing.routes
            ],
        },
        "metadata": {
            "priority_default": config.message_metadata.priority.default,
            "classification_default": config.message_metadata.classification.default,
            "labels_default": list(config.message_metadata.labels.default),
            "mission_metadata_enabled": config.mission_metadata.enabled,
            "mission_metadata_allowed_profiles": list(config.mission_metadata.allowed_profiles),
            "first_party_metadata_profiles": sorted(STANDARD_MISSION_METADATA_PROFILES),
            "security_labels_enabled": config.security_labels.enabled,
            "custody_enabled": config.custody.enabled,
            "lineage_fields": sorted(LINEAGE_FIELD_SPECS),
        },
        "governance": {
            "retention_category": _metadata_value(
                config.mission_metadata.default,
                "retention_category",
            ),
            "schema_profile": _metadata_value(config.mission_metadata.default, "schema_profile"),
            "schema_version": _metadata_value(config.mission_metadata.default, "schema_version"),
            "artifact_reference_profile": "nats-sinks.artifact-reference.v1",
            "data_quality_profile": "nats-sinks.data-quality.v1",
        },
        "redacted_config": redacted_config(config),
    }
    return manifest


def _metadata_value(metadata: dict[str, Any] | None, key: str) -> Any:
    """Return a small metadata value from a configured default when present."""

    if not metadata:
        return None
    value = metadata.get(key)
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return None
