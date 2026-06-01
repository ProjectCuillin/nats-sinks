# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""Configuration for the first-party OCI Object Storage sink."""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from nats_sinks.core.payload import PayloadStorageMode
from nats_sinks.core.retry import RetryBackoffMode, RetryJitterMode

OCIObjectStorageAuthMode = Literal[
    "default_config",
    "config_file",
    "instance_principal",
    "resource_principal",
]
OCIObjectStorageChecksumMode = Literal["none", "md5", "sha256", "md5_sha256"]
OCIObjectStorageCompressionMode = Literal["none", "gzip"]
OCIObjectStorageDuplicatePolicy = Literal[
    "skip_existing",
    "verify_existing",
    "replace",
    "fail_existing",
]
OCIObjectStorageKeyStrategy = Literal[
    "idempotency_key",
    "stream_sequence",
    "message_id",
    "payload_sha256",
]
OCIObjectStorageMetadataMode = Literal["none", "object_metadata", "sidecar"]
OCIObjectStorageObjectFormat = Literal["envelope", "payload"]
OCIObjectStorageStorageTier = Literal["none", "Standard", "InfrequentAccess", "Archive"]

_ASCII_CONTROL_CUTOFF = 32
_ASCII_DELETE = 127
_MAX_METADATA_ITEMS = 32
_MAX_OBJECT_STORAGE_NAME_LENGTH = 255
_BUCKET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,254}$")
_CONFIG_PROFILE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]{0,127}$")
_KMS_KEY_ID_RE = re.compile(r"^ocid1\.key\.[A-Za-z0-9_.:-]{1,240}$")
_METADATA_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_NAMESPACE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_OBJECT_SUFFIX_RE = re.compile(r"^\.[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$")
_REGION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.=-]{0,127}$")


def _contains_control_characters(value: str) -> bool:
    return any(
        ord(character) < _ASCII_CONTROL_CUTOFF or ord(character) == _ASCII_DELETE
        for character in value
    )


def _validate_plain_text(value: str, *, field: str, maximum: int) -> str:
    rendered = value.strip()
    if rendered != value:
        raise ValueError(f"{field} must not contain surrounding whitespace")
    if not rendered:
        raise ValueError(f"{field} must not be empty")
    if len(rendered) > maximum:
        raise ValueError(f"{field} must be at most {maximum} characters")
    if _contains_control_characters(rendered):
        raise ValueError(f"{field} must not contain control characters")
    return rendered


def _validate_optional_text(value: str | None, *, field: str, maximum: int) -> str | None:
    if value is None:
        return None
    return _validate_plain_text(value, field=field, maximum=maximum)


def _validate_prefix(value: str | None) -> str | None:
    if value is None:
        return None
    rendered = _validate_plain_text(value, field="sink.prefix", maximum=1024)
    if rendered.startswith("/") or rendered.endswith("/"):
        raise ValueError("sink.prefix must not start or end with '/'")
    if "//" in rendered:
        raise ValueError("sink.prefix must not contain empty path segments")
    for segment in rendered.split("/"):
        if segment in {".", ".."} or not _SAFE_SEGMENT_RE.fullmatch(segment):
            raise ValueError(
                "sink.prefix segments must start with a letter or digit and contain only "
                "letters, digits, '_', '.', '=', or '-'"
            )
    return rendered


class OCIObjectStorageSinkConfig(BaseModel):
    """Validated configuration for ``OCIObjectStorageSink``."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["oci_object_storage"] = "oci_object_storage"
    namespace: str
    bucket: str
    prefix: str | None = None
    region: str | None = None
    auth_mode: OCIObjectStorageAuthMode = "default_config"
    config_file: str | None = None
    profile_name: str | None = None
    key_strategy: OCIObjectStorageKeyStrategy = "idempotency_key"
    key_prefix: str | None = None
    object_suffix: str = ".json"
    duplicate_policy: OCIObjectStorageDuplicatePolicy = "skip_existing"
    object_format: OCIObjectStorageObjectFormat = "envelope"
    metadata_mode: OCIObjectStorageMetadataMode = "object_metadata"
    sidecar_suffix: str = ".metadata.json"
    payload_mode: PayloadStorageMode = "json_or_envelope"
    compression: OCIObjectStorageCompressionMode = "none"
    content_type: str = "application/json"
    object_metadata: dict[str, str] = Field(default_factory=dict)
    checksum_mode: OCIObjectStorageChecksumMode = "sha256"
    storage_tier: OCIObjectStorageStorageTier = "none"
    kms_key_id: str | None = None
    multipart_threshold_bytes: int = Field(default=64 * 1024 * 1024, ge=1, le=1024 * 1024 * 1024)
    multipart_part_size_bytes: int = Field(
        default=32 * 1024 * 1024, ge=5 * 1024 * 1024, le=1024 * 1024 * 1024
    )
    multipart_parallelism: int = Field(default=4, ge=1, le=16)
    max_key_bytes: int = Field(default=1024, ge=64, le=1024)
    max_object_bytes: int = Field(default=16_777_216, ge=1, le=1_073_741_824)
    max_metadata_bytes: int = Field(default=4096, ge=128, le=65_536)
    request_timeout_seconds: float = Field(default=10.0, gt=0, le=300)
    max_retries: int = Field(default=0, ge=0, le=10)
    retry_backoff_ms: int = Field(default=250, ge=0, le=60_000)
    retry_max_backoff_ms: int = Field(default=5_000, ge=0, le=300_000)
    retry_backoff_mode: RetryBackoffMode = "exponential"
    retry_backoff_multiplier: float = Field(default=2.0, ge=1.0, le=10.0)
    retry_jitter: RetryJitterMode = "full"

    @field_validator("namespace")
    @classmethod
    def validate_namespace(cls, value: str) -> str:
        rendered = _validate_plain_text(value, field="sink.namespace", maximum=128)
        if not _NAMESPACE_RE.fullmatch(rendered):
            raise ValueError("sink.namespace contains unsupported characters")
        return rendered

    @field_validator("bucket")
    @classmethod
    def validate_bucket(cls, value: str) -> str:
        rendered = _validate_plain_text(
            value,
            field="sink.bucket",
            maximum=_MAX_OBJECT_STORAGE_NAME_LENGTH,
        )
        if not _BUCKET_RE.fullmatch(rendered):
            raise ValueError(
                "sink.bucket must start with a letter or digit and contain only letters, "
                "digits, '_', '.', or '-'"
            )
        return rendered

    @field_validator("prefix")
    @classmethod
    def validate_prefix(cls, value: str | None) -> str | None:
        return _validate_prefix(value)

    @field_validator("region")
    @classmethod
    def validate_region(cls, value: str | None) -> str | None:
        rendered = _validate_optional_text(value, field="sink.region", maximum=64)
        if rendered is not None and not _REGION_RE.fullmatch(rendered):
            raise ValueError("sink.region contains unsupported characters")
        return rendered

    @field_validator("config_file")
    @classmethod
    def validate_file_reference(cls, value: str | None, info: object) -> str | None:
        field_name = getattr(info, "field_name", "file")
        rendered = _validate_optional_text(value, field=f"sink.{field_name}", maximum=512)
        if rendered is None:
            return None
        path = PurePosixPath(rendered)
        if any(part in {"", ".", ".."} for part in path.parts):
            raise ValueError(f"sink.{field_name} must not contain empty, '.', or '..' segments")
        return rendered

    @field_validator("profile_name")
    @classmethod
    def validate_profile_name(cls, value: str | None) -> str | None:
        rendered = _validate_optional_text(value, field="sink.profile_name", maximum=128)
        if rendered is not None and not _CONFIG_PROFILE_RE.fullmatch(rendered):
            raise ValueError("sink.profile_name contains unsupported characters")
        return rendered

    @field_validator("key_prefix")
    @classmethod
    def validate_key_prefix(cls, value: str | None) -> str | None:
        rendered = _validate_optional_text(value, field="sink.key_prefix", maximum=128)
        if rendered is not None and not _SAFE_SEGMENT_RE.fullmatch(rendered):
            raise ValueError(
                "sink.key_prefix must start with a letter or digit and contain only "
                "letters, digits, '_', '.', '=', or '-'"
            )
        return rendered

    @field_validator("object_suffix", "sidecar_suffix")
    @classmethod
    def validate_object_suffix(cls, value: str, info: object) -> str:
        field_name = getattr(info, "field_name", "object_suffix")
        rendered = _validate_plain_text(value, field=f"sink.{field_name}", maximum=32)
        if "/" in rendered or "\\" in rendered or not _OBJECT_SUFFIX_RE.fullmatch(rendered):
            raise ValueError(f"sink.{field_name} must be a simple extension such as .json")
        return rendered

    @field_validator("content_type")
    @classmethod
    def validate_content_type(cls, value: str) -> str:
        rendered = _validate_plain_text(value, field="sink.content_type", maximum=128)
        if rendered != "application/json":
            raise ValueError("sink.content_type currently supports only application/json")
        return rendered

    @field_validator("object_metadata")
    @classmethod
    def validate_object_metadata(cls, value: dict[str, str]) -> dict[str, str]:
        if len(value) > _MAX_METADATA_ITEMS:
            raise ValueError(f"sink.object_metadata supports at most {_MAX_METADATA_ITEMS} items")
        normalized: dict[str, str] = {}
        seen: set[str] = set()
        for raw_name, raw_value in value.items():
            if not isinstance(raw_name, str) or not isinstance(raw_value, str):
                raise ValueError("sink.object_metadata must map strings to strings")
            name = _validate_plain_text(raw_name, field="sink.object_metadata name", maximum=64)
            if not _METADATA_NAME_RE.fullmatch(name):
                raise ValueError(
                    "sink.object_metadata names must contain only letters, digits, '_', '.', or '-'"
                )
            key = name.casefold()
            if key in seen:
                raise ValueError(f"sink.object_metadata contains duplicate key {name!r}")
            seen.add(key)
            if key in {"authorization", "cookie", "x-api-key", "x-auth-token"}:
                raise ValueError("sink.object_metadata must not contain secret-bearing names")
            normalized[name] = _validate_plain_text(
                raw_value,
                field=f"sink.object_metadata.{name}",
                maximum=256,
            )
        return normalized

    @field_validator("kms_key_id")
    @classmethod
    def validate_kms_key_id(cls, value: str | None) -> str | None:
        rendered = _validate_optional_text(value, field="sink.kms_key_id", maximum=255)
        if rendered is not None and not _KMS_KEY_ID_RE.fullmatch(rendered):
            raise ValueError("sink.kms_key_id must be an OCI Vault key OCID")
        return rendered

    @model_validator(mode="after")
    def validate_cross_field_policy(self) -> OCIObjectStorageSinkConfig:
        if self.auth_mode == "config_file" and self.config_file is None:
            raise ValueError("sink.auth_mode='config_file' requires sink.config_file")
        if self.auth_mode != "config_file" and self.config_file is not None:
            raise ValueError("sink.config_file requires sink.auth_mode='config_file'")
        if (
            self.auth_mode not in {"default_config", "config_file"}
            and self.profile_name is not None
        ):
            raise ValueError("sink.profile_name is valid only with config-file based auth modes")
        if self.auth_mode in {"instance_principal", "resource_principal"} and self.region is None:
            raise ValueError("workload identity auth modes require sink.region")
        if self.metadata_mode == "sidecar" and self.sidecar_suffix == self.object_suffix:
            raise ValueError("sink.sidecar_suffix must differ from sink.object_suffix")
        if self.metadata_mode == "sidecar" and self.duplicate_policy == "fail_existing":
            raise ValueError(
                "sink.metadata_mode='sidecar' is not safe with duplicate_policy='fail_existing'"
            )
        if self.compression == "gzip" and self.object_suffix == ".json":
            raise ValueError("sink.compression='gzip' requires a compressed object suffix")
        if self.retry_max_backoff_ms < self.retry_backoff_ms:
            raise ValueError("sink.retry_max_backoff_ms must be greater than retry_backoff_ms")
        return self
