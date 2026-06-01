# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import asyncio
import gzip
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError as PydanticValidationError
from typer.testing import CliRunner

from nats_sinks.cli.main import app
from nats_sinks.core.config import AppConfig
from nats_sinks.core.envelope import NatsEnvelope
from nats_sinks.core.errors import (
    ConfigurationError,
    DestinationUnavailableError,
    PermanentSinkError,
    SerializationError,
)
from nats_sinks.oci_object_storage import (
    OCIObjectStorageClient,
    OCIObjectStoragePutObjectRequest,
    OCIObjectStorageSink,
    OCIObjectStorageSinkConfig,
    oci_object_key_for_envelope,
    oci_object_value_for_envelope,
    prepare_oci_object,
    prepare_oci_sidecar_object,
)
from nats_sinks.sinks.base import Sink
from nats_sinks.testing import (
    SinkCertificationCase,
    certification_envelope,
    certify_sink_duplicate_redelivery,
    certify_sink_write_success,
)


class FakeOCIObjectStorageClient:
    def __init__(
        self,
        *,
        failures: Sequence[BaseException] = (),
        delay_seconds: float = 0.0,
    ) -> None:
        self.failures = list(failures)
        self.delay_seconds = delay_seconds
        self.closed = False
        self.calls: list[OCIObjectStoragePutObjectRequest] = []
        self.objects: dict[str, bytes] = {}
        self.metadata: dict[str, dict[str, str]] = {}

    async def put_object(self, request: OCIObjectStoragePutObjectRequest) -> bool:
        if self.delay_seconds:
            await asyncio.sleep(self.delay_seconds)
        if self.failures:
            raise self.failures.pop(0)
        self.calls.append(request)
        if request.if_none_match and request.key in self.objects:
            return False
        self.objects[request.key] = request.body
        self.metadata[request.key] = dict(request.metadata)
        return True

    async def object_metadata(
        self, *, namespace: str, bucket: str, key: str
    ) -> dict[str, str] | None:
        assert namespace == "axaxnpcrorw5"
        assert bucket == "nats-sinks-events"
        return self.metadata.get(key)

    async def close(self) -> None:
        self.closed = True


def _envelope(
    *,
    data: bytes = b'{"event_id":"OCI-1","status":"ok"}',
    message_id: str | None = "oci-message-1",
    stream: str | None = "OCI_EVENTS",
    stream_sequence: int | None = 42,
) -> NatsEnvelope:
    return NatsEnvelope(
        subject="mission.sensor.alpha",
        data=data,
        headers={"Nats-Msg-Id": message_id} if message_id else {},
        stream=stream,
        consumer="oci-consumer",
        stream_sequence=stream_sequence,
        consumer_sequence=7,
        timestamp=datetime(2026, 6, 1, 12, 0, tzinfo=UTC),
        message_id=message_id,
        redelivered=False,
        pending=0,
        priority="high",
        classification="NATO SECRET",
        labels=("sensor", "audit"),
        mission_metadata={"profile": "example", "phase": "find"},
        security_labels={"profile": "demo", "classification": "NATO SECRET"},
    )


def _config(**overrides: Any) -> OCIObjectStorageSinkConfig:
    values: dict[str, Any] = {
        "namespace": "axaxnpcrorw5",
        "bucket": "nats-sinks-events",
        "region": "eu-amsterdam-1",
    }
    values.update(overrides)
    return OCIObjectStorageSinkConfig.model_validate(values)


def _sink_with_fake_client(
    client: FakeOCIObjectStorageClient,
    *,
    config: OCIObjectStorageSinkConfig | None = None,
) -> OCIObjectStorageSink:
    return OCIObjectStorageSink(config=config or _config(), client_factory=lambda _config: client)


def test_oci_object_storage_config_rejects_unsafe_values() -> None:
    with pytest.raises(PydanticValidationError, match=r"sink\.namespace"):
        _config(namespace="../tenant")

    with pytest.raises(PydanticValidationError, match=r"sink\.bucket"):
        _config(bucket="/unsafe")

    with pytest.raises(PydanticValidationError, match=r"sink\.prefix"):
        _config(prefix="../events")

    with pytest.raises(PydanticValidationError, match=r"config_file"):
        _config(auth_mode="config_file")

    with pytest.raises(PydanticValidationError, match=r"workload identity"):
        _config(auth_mode="instance_principal", region=None)

    with pytest.raises(PydanticValidationError, match=r"secret-bearing"):
        _config(object_metadata={"Authorization": "value"})

    with pytest.raises(PydanticValidationError, match=r"Vault key OCID"):
        _config(kms_key_id="not-a-key")

    with pytest.raises(PydanticValidationError, match=r"compressed object suffix"):
        _config(compression="gzip", object_suffix=".json")


def test_oci_object_storage_optional_fanout_targets_receive_safe_defaults() -> None:
    config = AppConfig.model_validate(
        {
            "nats": {
                "url": "nats://localhost:4222",
                "stream": "EVENTS",
                "consumer": "oci-sink",
                "subject": "events.>",
            },
            "sink": {"type": "fanout"},
            "sinks": {
                "oci_archive": {
                    "type": "oci_object_storage",
                    "namespace": "axaxnpcrorw5",
                    "bucket": "nats-sinks-events",
                    "region": "eu-amsterdam-1",
                }
            },
            "routing": {
                "enabled": True,
                "routes": [
                    {
                        "name": "archive",
                        "match": {"subject": "events.>"},
                        "targets": [{"sink": "oci_archive", "required": False}],
                    }
                ],
            },
        }
    )

    target = config.routing.routes[0].targets[0]
    assert config.routing.target_sink_types == {"oci_archive": "oci_object_storage"}
    assert target.minimum_wait_ms == 1_000
    assert target.timeout_ms == 5_000


def test_oci_object_key_strategies_are_deterministic_and_bounded() -> None:
    envelope = _envelope()

    assert oci_object_key_for_envelope(envelope, config=_config(prefix="events")) == (
        "events/idempotency-key/stream-sequence_OCI_EVENTS_42.json"
    )
    assert (
        oci_object_key_for_envelope(
            envelope,
            config=_config(key_strategy="stream_sequence", key_prefix="archive"),
        )
        == "archive:stream-sequence/OCI_EVENTS/42.json"
    )
    assert (
        oci_object_key_for_envelope(envelope, config=_config(key_strategy="message_id"))
        == "message-id/oci-message-1.json"
    )
    assert oci_object_key_for_envelope(
        envelope,
        config=_config(key_strategy="payload_sha256"),
    ).startswith("payload-sha256/mission.sensor.alpha/")

    with pytest.raises(SerializationError, match="requires stream metadata"):
        oci_object_key_for_envelope(
            _envelope(stream=None, stream_sequence=None),
            config=_config(key_strategy="stream_sequence"),
        )

    with pytest.raises(SerializationError, match="requires a message ID"):
        oci_object_key_for_envelope(
            _envelope(message_id=None),
            config=_config(key_strategy="message_id"),
        )

    with pytest.raises(SerializationError, match="max_key_bytes"):
        oci_object_key_for_envelope(
            envelope,
            config=_config(prefix="p" * 128, key_prefix="k" * 128, max_key_bytes=64),
        )


def test_oci_object_envelope_preserves_full_event_metadata() -> None:
    stored_at = datetime(2026, 6, 1, 12, 5, tzinfo=UTC)
    value = oci_object_value_for_envelope(_envelope(), config=_config(), stored_at=stored_at)

    assert value["schema"] == "nats_sinks.oci_object_storage.object.v1"
    assert value["schema_version"] == 1
    assert value["subject"] == "mission.sensor.alpha"
    assert value["stream"] == "OCI_EVENTS"
    assert value["stream_sequence"] == 42
    assert value["message_id"] == "oci-message-1"
    assert value["priority"] == "high"
    assert value["classification"] == "NATO SECRET"
    assert value["labels"] == "sensor;audit"
    assert value["payload"] == {"event_id": "OCI-1", "status": "ok"}
    assert value["mission_metadata"] == {"phase": "find", "profile": "example"}
    assert value["security_labels"] == {"classification": "NATO SECRET", "profile": "demo"}


def test_oci_payload_only_gzip_and_checksum_preparation() -> None:
    envelope = _envelope()
    payload_value = oci_object_value_for_envelope(
        envelope,
        config=_config(object_format="payload"),
    )
    assert payload_value == {"event_id": "OCI-1", "status": "ok"}

    prepared = prepare_oci_object(
        envelope,
        config=_config(
            compression="gzip",
            object_suffix=".json.gz",
            checksum_mode="md5_sha256",
            object_metadata={"purpose": "archive"},
        ),
    )

    assert prepared.content_encoding == "gzip"
    assert prepared.content_md5 is not None
    assert prepared.content_sha256 is not None
    assert json.loads(gzip.decompress(prepared.body).decode("utf-8"))["payload"] == {
        "event_id": "OCI-1",
        "status": "ok",
    }
    assert prepared.metadata["purpose"] == "archive"
    assert prepared.metadata["nats-sinks-object-sha256"]
    assert "NATO SECRET" not in prepared.metadata.values()


def test_oci_sidecar_preparation_uses_deterministic_key() -> None:
    config = _config(metadata_mode="sidecar")
    envelope = _envelope()
    primary = prepare_oci_object(envelope, config=config)
    sidecar = prepare_oci_sidecar_object(envelope, config=config, object_key=primary.key)

    assert sidecar.key.endswith(".metadata.json")
    sidecar_value = json.loads(sidecar.body.decode("utf-8"))
    assert sidecar_value["object_key"] == primary.key
    assert sidecar_value["payload_info"]["sha256"]


@pytest.mark.asyncio
async def test_oci_sink_writes_primary_object_and_closes_client() -> None:
    client = FakeOCIObjectStorageClient()
    sink = _sink_with_fake_client(
        client,
        config=_config(
            object_metadata={"purpose": "archive"},
            kms_key_id="ocid1.key.oc1.eu-amsterdam-1.example",
        ),
    )

    await sink.start()
    await sink.write_batch([_envelope()])
    await sink.stop()

    assert client.closed is True
    assert len(client.calls) == 1
    request = client.calls[0]
    assert request.namespace == "axaxnpcrorw5"
    assert request.bucket == "nats-sinks-events"
    assert request.if_none_match is True
    assert request.metadata["purpose"] == "archive"
    assert request.kms_key_id == "ocid1.key.oc1.eu-amsterdam-1.example"
    assert request.use_upload_manager is False
    assert json.loads(request.body.decode("utf-8"))["payload"] == {
        "event_id": "OCI-1",
        "status": "ok",
    }


@pytest.mark.asyncio
async def test_oci_sink_uses_upload_manager_path_for_large_objects() -> None:
    client = FakeOCIObjectStorageClient()
    sink = _sink_with_fake_client(
        client,
        config=_config(multipart_threshold_bytes=1, multipart_part_size_bytes=5 * 1024 * 1024),
    )

    await sink.start()
    await sink.write_batch([_envelope()])

    assert client.calls[0].use_upload_manager is True


@pytest.mark.asyncio
async def test_oci_duplicate_policies_skip_verify_replace_and_fail() -> None:
    envelope = _envelope()
    skip_client = FakeOCIObjectStorageClient()
    skip_sink = _sink_with_fake_client(skip_client)
    await skip_sink.start()
    await skip_sink.write_batch([envelope, envelope])
    assert len(skip_client.objects) == 1

    verify_client = FakeOCIObjectStorageClient()
    verify_sink = _sink_with_fake_client(
        verify_client,
        config=_config(duplicate_policy="verify_existing"),
    )
    await verify_sink.start()
    await verify_sink.write_batch([envelope, envelope])
    assert len(verify_client.objects) == 1

    replace_client = FakeOCIObjectStorageClient()
    replace_sink = _sink_with_fake_client(
        replace_client,
        config=_config(duplicate_policy="replace"),
    )
    await replace_sink.start()
    await replace_sink.write_batch([envelope, envelope])
    assert [call.if_none_match for call in replace_client.calls] == [False, False]

    fail_client = FakeOCIObjectStorageClient()
    fail_sink = _sink_with_fake_client(
        fail_client,
        config=_config(duplicate_policy="fail_existing"),
    )
    await fail_sink.start()
    await fail_sink.write_batch([envelope])
    with pytest.raises(PermanentSinkError, match="already exists"):
        await fail_sink.write_batch([envelope])


@pytest.mark.asyncio
async def test_oci_verify_existing_rejects_checksum_mismatch() -> None:
    client = FakeOCIObjectStorageClient()
    sink = _sink_with_fake_client(client, config=_config(duplicate_policy="verify_existing"))
    envelope = _envelope()
    await sink.start()
    await sink.write_batch([envelope])
    key = next(iter(client.metadata))
    client.metadata[key]["nats-sinks-payload-sha256"] = "wrong"

    with pytest.raises(PermanentSinkError, match="did not match"):
        await sink.write_batch([envelope])


@pytest.mark.asyncio
async def test_oci_temporary_failure_retries_without_ack_semantics() -> None:
    client = FakeOCIObjectStorageClient(failures=[DestinationUnavailableError("outage")])
    sink = _sink_with_fake_client(client, config=_config(max_retries=1, retry_backoff_ms=0))

    await sink.start()
    await sink.write_batch([_envelope()])

    assert len(client.calls) == 1


@pytest.mark.asyncio
async def test_oci_permanent_failure_and_timeout_are_classified() -> None:
    permanent_sink = _sink_with_fake_client(
        FakeOCIObjectStorageClient(failures=[PermanentSinkError("synthetic rejection")])
    )
    await permanent_sink.start()
    with pytest.raises(PermanentSinkError, match="synthetic rejection"):
        await permanent_sink.write_batch([_envelope()])

    timeout_sink = _sink_with_fake_client(
        FakeOCIObjectStorageClient(delay_seconds=0.01),
        config=_config(request_timeout_seconds=0.001),
    )
    await timeout_sink.start()
    with pytest.raises(DestinationUnavailableError, match="timed out"):
        await timeout_sink.write_batch([_envelope()])


def test_oci_from_mapping_wraps_configuration_errors() -> None:
    with pytest.raises(ConfigurationError, match="namespace"):
        OCIObjectStorageSink.from_mapping({"type": "oci_object_storage", "namespace": "../bad"})


def test_cli_validates_oci_object_storage_sink_config(tmp_path) -> None:
    config = tmp_path / "oci.json"
    config.write_text(
        json.dumps(
            {
                "nats": {
                    "url": "nats://localhost:4222",
                    "stream": "EVENTS",
                    "consumer": "oci-sink",
                    "subject": "events.>",
                },
                "sink": {
                    "type": "oci_object_storage",
                    "namespace": "axaxnpcrorw5",
                    "bucket": "nats-sinks-events",
                    "region": "eu-amsterdam-1",
                },
            }
        ),
        encoding="utf-8",
    )

    result = CliRunner().invoke(app, ["validate", str(config)])

    assert result.exit_code == 0, result.output
    assert "Configuration is valid." in result.output
    assert "Active sink: oci_object_storage" in result.output


@pytest.mark.asyncio
async def test_oci_sink_passes_certification_helpers() -> None:
    client = FakeOCIObjectStorageClient()

    def make_sink() -> Sink:
        return _sink_with_fake_client(client)

    def assert_written(_sink: Sink, messages: Sequence[NatsEnvelope]) -> None:
        assert len(client.objects) == len(messages)
        value = json.loads(next(iter(client.objects.values())).decode("utf-8"))
        assert value["subject"] == "certification.events.created"
        assert value["payload"] == {"event_id": "CERT-1", "status": "ok"}

    case = SinkCertificationCase(
        name="oci_object_storage",
        sink_factory=make_sink,
        messages=(certification_envelope(),),
        duplicate_messages=(certification_envelope(),),
        after_write=assert_written,
        after_duplicate_write=assert_written,
    )

    await certify_sink_write_success(case)
    await certify_sink_duplicate_redelivery(case)


def test_oci_client_protocol_is_runtime_shape() -> None:
    client = FakeOCIObjectStorageClient()
    assert isinstance(client, OCIObjectStorageClient)
