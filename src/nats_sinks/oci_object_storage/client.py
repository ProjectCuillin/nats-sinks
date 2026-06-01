# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""OCI Object Storage client boundary used by the first-party OCI sink."""

from __future__ import annotations

import asyncio
import importlib
from dataclasses import dataclass
from io import BytesIO
from typing import Any, Protocol, runtime_checkable

from nats_sinks.core.errors import (
    ConfigurationError,
    DestinationUnavailableError,
    PermanentSinkError,
)
from nats_sinks.oci_object_storage.config import OCIObjectStorageSinkConfig

_HTTP_CONDITIONAL_FAILURE = 412
_HTTP_NOT_FOUND = 404
_HTTP_SERVER_ERROR_MINIMUM = 500
_HTTP_RETRYABLE_STATUS_CODES = frozenset({408, 409, 425, 429})


@dataclass(frozen=True, slots=True)
class OCIObjectStoragePutObjectRequest:
    """One OCI Object Storage object-write request."""

    namespace: str
    bucket: str
    key: str
    body: bytes
    content_type: str
    content_encoding: str | None
    metadata: dict[str, str]
    if_none_match: bool
    content_md5: str | None
    content_sha256: str | None
    storage_tier: str | None
    kms_key_id: str | None
    use_upload_manager: bool


@runtime_checkable
class OCIObjectStorageClient(Protocol):
    """Minimal async OCI Object Storage client used by ``OCIObjectStorageSink``."""

    async def put_object(self, request: OCIObjectStoragePutObjectRequest) -> bool:
        """Write an object.

        Return ``False`` only when an ``if_none_match`` conditional write found
        that the object already exists. Raise a framework error for every
        ambiguous or failed destination result.
        """

    async def object_metadata(
        self, *, namespace: str, bucket: str, key: str
    ) -> dict[str, str] | None:
        """Return low-sensitivity object metadata, or ``None`` when absent."""

    async def close(self) -> None:
        """Release any client resources."""


class StandardOCIObjectStorageClient:
    """Thin async wrapper around the official OCI Python SDK."""

    def __init__(self, *, config: OCIObjectStorageSinkConfig) -> None:
        self.config = config
        self._client, self._upload_manager = _build_oci_clients(config)

    async def put_object(self, request: OCIObjectStoragePutObjectRequest) -> bool:
        """Write one object without exposing OCI SDK details to the sink."""

        return await asyncio.to_thread(self._put_object_sync, request)

    async def object_metadata(
        self, *, namespace: str, bucket: str, key: str
    ) -> dict[str, str] | None:
        """Read object metadata for duplicate verification."""

        return await asyncio.to_thread(
            self._object_metadata_sync,
            namespace=namespace,
            bucket=bucket,
            key=key,
        )

    async def close(self) -> None:
        """Close the underlying OCI client when the installed SDK supports it."""

        close = getattr(self._client, "close", None)
        if callable(close):
            await asyncio.to_thread(close)

    def _put_object_sync(self, request: OCIObjectStoragePutObjectRequest) -> bool:
        try:
            if request.use_upload_manager and self._upload_manager is not None:
                self._upload_with_manager(request)
            else:
                self._put_direct(request)
        except Exception as exc:
            if _is_conditional_duplicate(exc):
                return False
            raise _translate_oci_exception(exc) from exc
        return True

    def _put_direct(self, request: OCIObjectStoragePutObjectRequest) -> None:
        kwargs = _object_write_kwargs(request)
        self._client.put_object(
            namespace_name=request.namespace,
            bucket_name=request.bucket,
            object_name=request.key,
            put_object_body=request.body,
            **kwargs,
        )

    def _upload_with_manager(self, request: OCIObjectStoragePutObjectRequest) -> None:
        upload_stream = getattr(self._upload_manager, "upload_stream", None)
        if not callable(upload_stream):
            self._put_direct(request)
            return
        kwargs = _object_write_kwargs(request)
        try:
            upload_stream(
                namespace_name=request.namespace,
                bucket_name=request.bucket,
                object_name=request.key,
                stream_ref=BytesIO(request.body),
                **kwargs,
            )
        except TypeError:
            self._put_direct(request)

    def _object_metadata_sync(
        self, *, namespace: str, bucket: str, key: str
    ) -> dict[str, str] | None:
        try:
            response = self._client.head_object(
                namespace_name=namespace,
                bucket_name=bucket,
                object_name=key,
            )
        except Exception as exc:
            if _is_not_found(exc):
                return None
            raise _translate_oci_exception(exc) from exc
        return _metadata_from_response(response)


def _object_write_kwargs(request: OCIObjectStoragePutObjectRequest) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "content_type": request.content_type,
        "opc_meta": request.metadata,
    }
    if request.content_encoding is not None:
        kwargs["content_encoding"] = request.content_encoding
    if request.if_none_match:
        kwargs["if_none_match"] = "*"
    if request.content_md5 is not None:
        kwargs["content_md5"] = request.content_md5
    if request.storage_tier is not None:
        kwargs["storage_tier"] = request.storage_tier
    if request.kms_key_id is not None:
        kwargs["opc_sse_kms_key_id"] = request.kms_key_id
    return kwargs


def _build_oci_clients(config: OCIObjectStorageSinkConfig) -> tuple[Any, Any | None]:
    """Create OCI SDK clients from validated non-secret configuration."""

    try:
        oci = importlib.import_module("oci")
        object_storage = importlib.import_module("oci.object_storage")
    except ImportError as exc:
        raise ConfigurationError("install nats-sinks[oci] to use OCIObjectStorageSink") from exc

    client_config: dict[str, Any]
    signer: Any | None = None
    if config.auth_mode in {"default_config", "config_file"}:
        file_location = config.config_file if config.auth_mode == "config_file" else None
        client_config = oci.config.from_file(
            file_location=file_location,
            profile_name=config.profile_name or "DEFAULT",
        )
        if config.region is not None:
            client_config["region"] = config.region
    elif config.auth_mode == "instance_principal":
        signer = oci.auth.signers.InstancePrincipalsSecurityTokenSigner()
        client_config = {"region": config.region}
    elif config.auth_mode == "resource_principal":
        signer = oci.auth.signers.get_resource_principals_signer()
        client_config = {"region": config.region}
    else:  # pragma: no cover - pydantic validates the literal before this path.
        raise ConfigurationError("unsupported OCI Object Storage auth mode")

    client_kwargs: dict[str, Any] = {
        "retry_strategy": oci.retry.NoneRetryStrategy(),
        "timeout": (config.request_timeout_seconds, config.request_timeout_seconds),
    }
    if signer is not None:
        client_kwargs["signer"] = signer
    client = object_storage.ObjectStorageClient(client_config, **client_kwargs)
    upload_manager_factory = getattr(object_storage, "UploadManager", None)
    if upload_manager_factory is None:
        return client, None
    upload_kwargs: dict[str, Any] = {
        "allow_multipart_uploads": True,
        "allow_parallel_uploads": config.multipart_parallelism > 1,
        "parallel_process_count": config.multipart_parallelism,
    }
    try:
        upload_manager = upload_manager_factory(
            client,
            part_size=config.multipart_part_size_bytes,
            **upload_kwargs,
        )
    except TypeError:
        upload_manager = upload_manager_factory(client, **upload_kwargs)
    return client, upload_manager


def _metadata_from_response(response: Any) -> dict[str, str]:
    headers = getattr(response, "headers", {})
    if not isinstance(headers, dict):
        return {}
    result: dict[str, str] = {}
    for raw_name, raw_value in headers.items():
        name = str(raw_name)
        if not name.casefold().startswith("opc-meta-"):
            continue
        result[name[len("opc-meta-") :]] = str(raw_value)
    return result


def _is_conditional_duplicate(exc: BaseException) -> bool:
    status = getattr(exc, "status", None)
    code = str(getattr(exc, "code", ""))
    return status == _HTTP_CONDITIONAL_FAILURE or code in {
        "PreconditionFailed",
        "ConditionalRequestConflict",
    }


def _is_not_found(exc: BaseException) -> bool:
    return (
        getattr(exc, "status", None) == _HTTP_NOT_FOUND
        or str(getattr(exc, "code", "")) == "NotFound"
    )


def _translate_oci_exception(exc: BaseException) -> Exception:
    """Translate OCI SDK failures into framework errors."""

    name = exc.__class__.__name__
    if name in {"ConfigFileNotFound", "InvalidConfig", "MissingPrivateKeyPassphrase"}:
        return ConfigurationError("OCI Object Storage credentials are not available")

    status = getattr(exc, "status", None)
    code = str(getattr(exc, "code", ""))
    if isinstance(status, int):
        if status in {401, 403} or code in {"NotAuthenticated", "NotAuthorizedOrNotFound"}:
            return ConfigurationError("OCI Object Storage rejected the configured identity")
        if status >= _HTTP_SERVER_ERROR_MINIMUM or status in _HTTP_RETRYABLE_STATUS_CODES:
            return DestinationUnavailableError("OCI Object Storage returned a retryable status")
        return PermanentSinkError("OCI Object Storage rejected the object request")

    if name in {"ConnectTimeout", "ConnectionError", "ReadTimeout", "TimeoutError"}:
        return DestinationUnavailableError("OCI Object Storage did not complete the request")
    return DestinationUnavailableError(
        "OCI Object Storage failed before durable success was confirmed"
    )
