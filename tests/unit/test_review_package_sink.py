# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from nats_sinks.core.envelope import NatsEnvelope
from nats_sinks.core.errors import ConfigurationError, PermanentSinkError
from nats_sinks.review_package import ReviewPackageSink
from nats_sinks.review_package.sink import REVIEW_PACKAGE_SCHEMA, review_package_id


def _envelope(subject: str = "orders.created") -> NatsEnvelope:
    return NatsEnvelope(
        subject=subject,
        data=b'{"order_id":"1001"}',
        headers={"Nats-Msg-Id": "msg-1001"},
        stream="ORDERS",
        consumer="review-package-sink",
        stream_sequence=1001,
        consumer_sequence=1,
        timestamp=None,
        message_id="msg-1001",
        redelivered=False,
        pending=0,
        priority="normal",
        classification="internal",
        labels=("audit",),
        mission_metadata={
            "profile": "nats-sinks.artifact-reference.v1",
            "artifact_id": "doc-1001",
            "uri": "s3://example-bucket/doc-1001",
            "media_type": "application/json",
            "sha256": "0" * 64,
            "data_quality": {"confidence": 0.9},
        },
        security_labels={
            "profile": "nats-sinks.security-label.v1",
            "classification": "internal",
        },
        custody={"schema": "nats_sinks.custody.v1", "payload_sha256": "1" * 64},
    )


def test_review_package_sink_is_disabled_by_default(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="enabled=true"):
        ReviewPackageSink.from_mapping(
            {"type": "review_package", "directory": str(tmp_path / "packages")}
        )


def test_review_package_sink_writes_tamper_evident_package(tmp_path: Path) -> None:
    envelope = _envelope()
    sink = ReviewPackageSink(
        directory=tmp_path / "packages",
        enabled=True,
        fsync=False,
    )

    asyncio.run(sink.start())
    asyncio.run(sink.write_batch([envelope]))

    package_dir = tmp_path / "packages" / review_package_id(envelope)
    assert package_dir.is_dir()
    manifest = json.loads((package_dir / "manifest.json").read_text(encoding="utf-8"))
    hashes = json.loads((package_dir / "hashes.json").read_text(encoding="utf-8"))

    assert manifest["schema"] == REVIEW_PACKAGE_SCHEMA
    assert manifest["review_boundary"] == "evidence_only_not_a_guard_or_release_authority"
    assert (package_dir / "payload.bin").read_bytes() == b'{"order_id":"1001"}'
    assert "metadata.json" in hashes["files"]
    assert "custody.json" in hashes["files"]
    assert "artifact_references.json" in hashes["files"]
    assert "security_labels.json" in hashes["files"]


def test_review_package_sink_skips_duplicate_package(tmp_path: Path) -> None:
    envelope = _envelope()
    sink = ReviewPackageSink(directory=tmp_path / "packages", enabled=True, fsync=False)

    asyncio.run(sink.start())
    asyncio.run(sink.write_batch([envelope]))
    asyncio.run(sink.write_batch([envelope]))

    package_dirs = [item for item in (tmp_path / "packages").iterdir() if item.is_dir()]
    assert len(package_dirs) == 1


def test_review_package_sink_uses_safe_package_id_for_unsafe_subject(tmp_path: Path) -> None:
    envelope = _envelope(subject="../../unsafe")
    sink = ReviewPackageSink(directory=tmp_path / "packages", enabled=True, fsync=False)

    asyncio.run(sink.start())
    asyncio.run(sink.write_batch([envelope]))

    package_dir = tmp_path / "packages" / review_package_id(envelope)
    assert package_dir.is_dir()
    assert package_dir.parent == tmp_path / "packages"


def test_review_package_sink_cleans_temp_dir_on_failure(tmp_path: Path) -> None:
    envelope = _envelope()
    sink = ReviewPackageSink(
        directory=tmp_path / "packages",
        enabled=True,
        fsync=False,
        max_payload_bytes=1,
    )

    asyncio.run(sink.start())
    with pytest.raises(PermanentSinkError):
        asyncio.run(sink.write_batch([envelope]))

    assert not list((tmp_path / "packages").glob(".*.tmp"))
