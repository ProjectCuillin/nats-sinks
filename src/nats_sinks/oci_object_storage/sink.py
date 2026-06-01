# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""First-party OCI Object Storage sink."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, cast

from pydantic import ValidationError as PydanticValidationError

from nats_sinks.core.envelope import NatsEnvelope
from nats_sinks.core.errors import (
    ConfigurationError,
    DestinationUnavailableError,
    NatsSinksError,
    PermanentSinkError,
)
from nats_sinks.core.payload import PayloadStorageMode
from nats_sinks.core.retry import RetryPolicy
from nats_sinks.oci_object_storage.client import (
    OCIObjectStorageClient,
    OCIObjectStoragePutObjectRequest,
    StandardOCIObjectStorageClient,
)
from nats_sinks.oci_object_storage.config import OCIObjectStorageSinkConfig
from nats_sinks.oci_object_storage.mapping import (
    OCIObjectStoragePreparedObject,
    prepare_oci_object,
    prepare_oci_sidecar_object,
)

OCIObjectStorageClientFactory = Callable[
    [OCIObjectStorageSinkConfig],
    Awaitable[OCIObjectStorageClient] | OCIObjectStorageClient,
]


class OCIObjectStorageSink:
    """Write NATS envelopes to Oracle Cloud Infrastructure Object Storage."""

    def __init__(
        self,
        *,
        namespace: str = "nats_sinks_namespace",
        bucket: str = "nats-sinks-events",
        prefix: str | None = None,
        region: str | None = None,
        auth_mode: str = "default_config",
        config_file: str | None = None,
        profile_name: str | None = None,
        key_strategy: str = "idempotency_key",
        key_prefix: str | None = None,
        object_suffix: str = ".json",
        duplicate_policy: str = "skip_existing",
        object_format: str = "envelope",
        metadata_mode: str = "object_metadata",
        sidecar_suffix: str = ".metadata.json",
        payload_mode: PayloadStorageMode = "json_or_envelope",
        compression: str = "none",
        content_type: str = "application/json",
        object_metadata: dict[str, str] | None = None,
        checksum_mode: str = "sha256",
        storage_tier: str = "none",
        kms_key_id: str | None = None,
        multipart_threshold_bytes: int = 64 * 1024 * 1024,
        multipart_part_size_bytes: int = 32 * 1024 * 1024,
        multipart_parallelism: int = 4,
        max_key_bytes: int = 1024,
        max_object_bytes: int = 16_777_216,
        max_metadata_bytes: int = 4096,
        request_timeout_seconds: float = 10.0,
        max_retries: int = 0,
        retry_backoff_ms: int = 250,
        retry_max_backoff_ms: int = 5_000,
        retry_backoff_mode: str = "exponential",
        retry_backoff_multiplier: float = 2.0,
        retry_jitter: str = "full",
        config: OCIObjectStorageSinkConfig | None = None,
        client_factory: OCIObjectStorageClientFactory | None = None,
    ) -> None:
        if config is None:
            try:
                config = OCIObjectStorageSinkConfig.model_validate(
                    {
                        "type": "oci_object_storage",
                        "namespace": namespace,
                        "bucket": bucket,
                        "prefix": prefix,
                        "region": region,
                        "auth_mode": auth_mode,
                        "config_file": config_file,
                        "profile_name": profile_name,
                        "key_strategy": key_strategy,
                        "key_prefix": key_prefix,
                        "object_suffix": object_suffix,
                        "duplicate_policy": duplicate_policy,
                        "object_format": object_format,
                        "metadata_mode": metadata_mode,
                        "sidecar_suffix": sidecar_suffix,
                        "payload_mode": payload_mode,
                        "compression": compression,
                        "content_type": content_type,
                        "object_metadata": object_metadata or {},
                        "checksum_mode": checksum_mode,
                        "storage_tier": storage_tier,
                        "kms_key_id": kms_key_id,
                        "multipart_threshold_bytes": multipart_threshold_bytes,
                        "multipart_part_size_bytes": multipart_part_size_bytes,
                        "multipart_parallelism": multipart_parallelism,
                        "max_key_bytes": max_key_bytes,
                        "max_object_bytes": max_object_bytes,
                        "max_metadata_bytes": max_metadata_bytes,
                        "request_timeout_seconds": request_timeout_seconds,
                        "max_retries": max_retries,
                        "retry_backoff_ms": retry_backoff_ms,
                        "retry_max_backoff_ms": retry_max_backoff_ms,
                        "retry_backoff_mode": retry_backoff_mode,
                        "retry_backoff_multiplier": retry_backoff_multiplier,
                        "retry_jitter": retry_jitter,
                    }
                )
            except PydanticValidationError as exc:
                raise ConfigurationError(str(exc)) from exc
        self.config = config
        self._client_factory = client_factory
        self._client: OCIObjectStorageClient | None = None
        self._retry_policy = RetryPolicy(
            max_retries=config.max_retries,
            backoff_ms=config.retry_backoff_ms,
            max_backoff_ms=config.retry_max_backoff_ms,
            backoff_mode=config.retry_backoff_mode,
            backoff_multiplier=config.retry_backoff_multiplier,
            jitter=config.retry_jitter,
        )

    @classmethod
    def from_mapping(cls, mapping: dict[str, Any]) -> OCIObjectStorageSink:
        """Create an OCI Object Storage sink from raw JSON configuration."""

        try:
            config = OCIObjectStorageSinkConfig.model_validate(mapping)
        except PydanticValidationError as exc:
            raise ConfigurationError(str(exc)) from exc
        return cls(config=config)

    async def start(self) -> None:
        """Create the OCI client boundary without writing any object."""

        if self._client is not None:
            return
        try:
            self._client = await _maybe_await(self._create_client())
        except ConfigurationError:
            raise
        except Exception as exc:
            raise DestinationUnavailableError("OCI Object Storage sink startup failed") from exc

    async def healthcheck(self) -> None:
        """Verify that the sink has an initialized client."""

        if self._client is None:
            raise DestinationUnavailableError("OCI Object Storage sink is not started")

    async def write_batch(self, messages: Sequence[NatsEnvelope]) -> None:
        """Write every message object before returning durable success."""

        if not messages:
            return
        if self._client is None:
            raise DestinationUnavailableError("OCI Object Storage sink is not started")
        for message in messages:
            await self._write_message_with_retries(message)

    async def stop(self) -> None:
        """Close the OCI client boundary when one was created."""

        client = self._client
        self._client = None
        if client is not None:
            await client.close()

    async def _create_client(self) -> OCIObjectStorageClient:
        if self._client_factory is not None:
            return cast(
                OCIObjectStorageClient,
                await _maybe_await(self._client_factory(self.config)),
            )
        return StandardOCIObjectStorageClient(config=self.config)

    async def _write_message_with_retries(self, message: NatsEnvelope) -> None:
        last_error: DestinationUnavailableError | None = None
        attempts = self.config.max_retries + 1
        for attempt in range(1, attempts + 1):
            try:
                await self._write_message_once(message)
                return
            except DestinationUnavailableError as exc:
                last_error = exc
                if attempt >= attempts:
                    break
                delay = self._retry_policy.backoff_seconds(attempt)
                if delay > 0:
                    await asyncio.sleep(delay)
            except NatsSinksError:
                raise
            except TimeoutError as exc:
                last_error = DestinationUnavailableError("OCI Object Storage write timed out")
                last_error.__cause__ = exc
                if attempt >= attempts:
                    break
                delay = self._retry_policy.backoff_seconds(attempt)
                if delay > 0:
                    await asyncio.sleep(delay)
            except Exception as exc:
                raise DestinationUnavailableError(
                    "OCI Object Storage write failed before durable success was confirmed"
                ) from exc

        if last_error is not None:
            raise last_error
        raise DestinationUnavailableError("OCI Object Storage write failed without a result")

    async def _write_message_once(self, message: NatsEnvelope) -> None:
        primary = prepare_oci_object(message, config=self.config)
        created = await self._put_prepared(primary, if_none_match=self._uses_conditional_put())
        if not created:
            if self.config.duplicate_policy == "fail_existing":
                raise PermanentSinkError("OCI Object Storage object key already exists")
            if self.config.duplicate_policy == "verify_existing":
                await self._verify_existing_object(primary)
            if self.config.metadata_mode != "sidecar":
                return

        if self.config.metadata_mode == "sidecar":
            sidecar = prepare_oci_sidecar_object(
                message,
                config=self.config,
                object_key=primary.key,
            )
            await self._put_prepared(sidecar, if_none_match=self._uses_conditional_put())

    def _uses_conditional_put(self) -> bool:
        return self.config.duplicate_policy != "replace"

    async def _put_prepared(
        self,
        prepared: OCIObjectStoragePreparedObject,
        *,
        if_none_match: bool,
    ) -> bool:
        client = self._client
        if client is None:
            raise DestinationUnavailableError("OCI Object Storage sink is not started")
        request = OCIObjectStoragePutObjectRequest(
            namespace=self.config.namespace,
            bucket=self.config.bucket,
            key=prepared.key,
            body=prepared.body,
            content_type=prepared.content_type,
            content_encoding=prepared.content_encoding,
            metadata=prepared.metadata,
            if_none_match=if_none_match,
            content_md5=prepared.content_md5,
            content_sha256=prepared.content_sha256,
            storage_tier=(self.config.storage_tier if self.config.storage_tier != "none" else None),
            kms_key_id=self.config.kms_key_id,
            use_upload_manager=len(prepared.body) >= self.config.multipart_threshold_bytes,
        )
        return await asyncio.wait_for(
            client.put_object(request),
            timeout=self.config.request_timeout_seconds,
        )

    async def _verify_existing_object(self, prepared: OCIObjectStoragePreparedObject) -> None:
        client = self._client
        if client is None:
            raise DestinationUnavailableError("OCI Object Storage sink is not started")
        metadata = await asyncio.wait_for(
            client.object_metadata(
                namespace=self.config.namespace,
                bucket=self.config.bucket,
                key=prepared.key,
            ),
            timeout=self.config.request_timeout_seconds,
        )
        if metadata is None:
            raise DestinationUnavailableError(
                "OCI Object Storage duplicate disappeared before verification"
            )
        expected = prepared.metadata.get("nats-sinks-payload-sha256")
        actual = metadata.get("nats-sinks-payload-sha256")
        if expected is None or actual != expected:
            raise PermanentSinkError(
                "OCI Object Storage duplicate object metadata did not match expected checksum"
            )


async def _maybe_await(value: Awaitable[Any] | Any) -> Any:
    if hasattr(value, "__await__"):
        return await value
    return value
