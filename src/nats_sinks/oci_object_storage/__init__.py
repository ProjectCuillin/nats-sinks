# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""First-party OCI Object Storage sink public API."""

from nats_sinks.oci_object_storage.client import (
    OCIObjectStorageClient,
    OCIObjectStoragePutObjectRequest,
    StandardOCIObjectStorageClient,
)
from nats_sinks.oci_object_storage.config import (
    OCIObjectStorageAuthMode,
    OCIObjectStorageChecksumMode,
    OCIObjectStorageCompressionMode,
    OCIObjectStorageDuplicatePolicy,
    OCIObjectStorageKeyStrategy,
    OCIObjectStorageMetadataMode,
    OCIObjectStorageObjectFormat,
    OCIObjectStorageSinkConfig,
    OCIObjectStorageStorageTier,
)
from nats_sinks.oci_object_storage.mapping import (
    OCIObjectStoragePreparedObject,
    oci_object_key_for_envelope,
    oci_object_metadata,
    oci_object_value_for_envelope,
    oci_sidecar_key_for_object,
    oci_sidecar_value_for_envelope,
    prepare_oci_object,
    prepare_oci_sidecar_object,
)
from nats_sinks.oci_object_storage.sink import OCIObjectStorageSink

__all__ = [
    "OCIObjectStorageAuthMode",
    "OCIObjectStorageChecksumMode",
    "OCIObjectStorageClient",
    "OCIObjectStorageCompressionMode",
    "OCIObjectStorageDuplicatePolicy",
    "OCIObjectStorageKeyStrategy",
    "OCIObjectStorageMetadataMode",
    "OCIObjectStorageObjectFormat",
    "OCIObjectStoragePreparedObject",
    "OCIObjectStoragePutObjectRequest",
    "OCIObjectStorageSink",
    "OCIObjectStorageSinkConfig",
    "OCIObjectStorageStorageTier",
    "StandardOCIObjectStorageClient",
    "oci_object_key_for_envelope",
    "oci_object_metadata",
    "oci_object_value_for_envelope",
    "oci_sidecar_key_for_object",
    "oci_sidecar_value_for_envelope",
    "prepare_oci_object",
    "prepare_oci_sidecar_object",
]
