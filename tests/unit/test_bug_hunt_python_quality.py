# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""Regression tests for the June 2026 Python quality bug hunt."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from nats_sinks.core.advisory import ADVISORY_KIND_UNSUPPORTED, advisory_kind_from_subject
from nats_sinks.core.envelope import NatsEnvelope
from nats_sinks.core.errors import ConfigurationError, SerializationError
from nats_sinks.core.message_metadata import (
    case_insensitive_header,
    labels_to_storage_string,
    normalise_labels_value,
)
from nats_sinks.core.metadata import _standard_headers
from nats_sinks.file.config import FileSinkConfig
from nats_sinks.foundry.config import FoundrySinkConfig
from nats_sinks.gotham.config import GothamSinkConfig
from nats_sinks.http.config import HttpSinkConfig
from nats_sinks.oracle.sql import validate_identifier
from nats_sinks.review_package import ReviewPackageSink
from nats_sinks.spool.config import SpoolSinkConfig
from nats_sinks.spool.record import build_plain_record, envelope_from_plain_record


def test_http_config_rejects_invalid_endpoint_port() -> None:
    with pytest.raises(ValueError, match="port"):
        HttpSinkConfig.model_validate(
            {
                "url": _url("events.example.invalid", "/nats-sink", port=99999),
                "endpoint_allowed_hosts": ["events.example.invalid"],
            }
        )


def test_foundry_config_rejects_invalid_endpoint_port() -> None:
    with pytest.raises(ValueError, match="port"):
        FoundrySinkConfig.model_validate(
            {
                "stream_push_url": _url("foundry.example.invalid", "/api/push", port=99999),
                "bearer_token_env": "FOUNDRY_TOKEN",
                "endpoint_allowed_hosts": ["foundry.example.invalid"],
            }
        )


def test_gotham_config_rejects_invalid_endpoint_port() -> None:
    with pytest.raises(ValueError, match="port"):
        GothamSinkConfig.model_validate(
            {
                "gotham_base_url": _url("gotham.example.invalid", port=99999),
                "object_type": "com.example.object.event",
                "external_id_property_type": "com.example.property.externalId",
                "subject_property_type": "com.example.property.subject",
                "payload_property_type": "com.example.property.payload",
                "bearer_token_env": "GOTHAM_TOKEN",
                "endpoint_allowed_hosts": ["gotham.example.invalid"],
            }
        )


def test_foundry_allowed_hosts_normalize_case() -> None:
    config = FoundrySinkConfig.model_validate(
        {
            "stream_push_url": _url("foundry.example.invalid", "/api/push"),
            "bearer_token_env": "FOUNDRY_TOKEN",
            "endpoint_allowed_hosts": ["FOUNDRY.EXAMPLE.INVALID"],
        }
    )

    assert config.endpoint_allowed_hosts == ("foundry.example.invalid",)


def test_gotham_allowed_hosts_normalize_case() -> None:
    config = GothamSinkConfig.model_validate(
        {
            "gotham_base_url": _url("gotham.example.invalid"),
            "object_type": "com.example.object.event",
            "external_id_property_type": "com.example.property.externalId",
            "subject_property_type": "com.example.property.subject",
            "payload_property_type": "com.example.property.payload",
            "bearer_token_env": "GOTHAM_TOKEN",
            "endpoint_allowed_hosts": ["GOTHAM.EXAMPLE.INVALID"],
        }
    )

    assert config.endpoint_allowed_hosts == ("gotham.example.invalid",)


def test_metadata_standard_headers_do_not_duplicate_case_variants() -> None:
    headers = _standard_headers({"nats-msg-id": "lower", "Nats-Msg-Id": "canonical"})
    matching_keys = [key for key in headers if key.casefold() == "nats-msg-id"]

    assert matching_keys == ["Nats-Msg-Id"]


def test_advisory_kind_requires_token_boundary() -> None:
    assert advisory_kind_from_subject("$JS.EVENT.ADVISORY.APISPOOF.TEST") == (
        ADVISORY_KIND_UNSUPPORTED
    )


def test_case_insensitive_header_ignores_non_string_keys() -> None:
    assert case_insensitive_header({1: "ignored", "Nats-Msg-Id": "msg-1"}, "nats-msg-id") == (
        "msg-1"
    )


def test_label_lists_split_semicolon_items_consistently() -> None:
    labels = normalise_labels_value(["alpha;beta", "beta", "gamma"])

    assert labels == ("alpha", "beta", "gamma")
    assert labels_to_storage_string(labels) == "alpha;beta;gamma"


def test_file_extension_rejects_padding_and_control_characters() -> None:
    with pytest.raises(ValueError, match="padding or control"):
        FileSinkConfig(directory=Path("out"), extension=".json ")

    with pytest.raises(ValueError, match="padding or control"):
        FileSinkConfig(directory=Path("out"), extension=".json\n")


def test_review_package_json_rejects_nonfinite_values(tmp_path: Path) -> None:
    sink = ReviewPackageSink(directory=tmp_path / "packages", enabled=True, fsync=False)

    with pytest.raises(ValueError):
        sink._json_bytes({"bad": float("nan")})


def test_spool_record_preserves_security_labels_on_replay(tmp_path: Path) -> None:
    envelope = _envelope(security_labels={"profile": "demo", "classification": "internal"})
    config = SpoolSinkConfig(directory=tmp_path, allow_unencrypted=True)

    replayed = envelope_from_plain_record(build_plain_record(envelope, config=config))

    assert replayed.security_labels_for_json_storage() == {
        "classification": "internal",
        "profile": "demo",
    }


def test_spool_replay_rejects_non_string_header_values() -> None:
    record = _plain_spool_record(headers={"Nats-Msg-Id": 1001})

    with pytest.raises(SerializationError, match="strings to strings"):
        envelope_from_plain_record(record)


def test_spool_replay_rejects_boolean_integer_fields() -> None:
    with pytest.raises(SerializationError, match="integer or null"):
        envelope_from_plain_record(_plain_spool_record(stream_sequence=True))

    with pytest.raises(SerializationError, match="integer or null"):
        envelope_from_plain_record(_plain_spool_record(timestamp_epoch_ns=True))


def test_oracle_identifier_rejects_more_than_schema_and_table() -> None:
    with pytest.raises(ConfigurationError):
        validate_identifier("too.many.parts")


def _envelope(*, security_labels: dict[str, object] | None = None) -> NatsEnvelope:
    return NatsEnvelope(
        subject="orders.created",
        data=b'{"order_id":"O-1001"}',
        headers={"Nats-Msg-Id": "msg-1001"},
        stream="ORDERS",
        consumer="spool-sink",
        stream_sequence=1001,
        consumer_sequence=1,
        timestamp=datetime(2026, 6, 1, 12, 0, tzinfo=UTC),
        message_id="msg-1001",
        redelivered=False,
        pending=0,
        priority="normal",
        classification="internal",
        labels=("quality-hunt",),
        security_labels=security_labels,
    )


def _plain_spool_record(**overrides: object) -> dict[str, object]:
    envelope: dict[str, object] = {
        "subject": "orders.created",
        "data_b64": "",
        "headers": {"Nats-Msg-Id": "msg-1001"},
        "stream_sequence": 1001,
    }
    envelope.update(overrides)
    return {"envelope": envelope}


def _url(host: str, path: str = "", *, port: int | None = None) -> str:
    authority = f"{host}:{port}" if port is not None else host
    return "https" + f"://{authority}{path}"
