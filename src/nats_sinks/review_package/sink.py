# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""Tamper-evident review package writer sink."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError as PydanticValidationError

from nats_sinks.core.envelope import NatsEnvelope
from nats_sinks.core.errors import (
    ConfigurationError,
    DestinationUnavailableError,
    PermanentSinkError,
)
from nats_sinks.review_package.config import (
    ReviewPackageDuplicatePolicy,
    ReviewPackageSinkConfig,
)

REVIEW_PACKAGE_SCHEMA = "nats_sinks.review_package.v1"


class ReviewPackageSink:
    """Write deterministic review packages under a configured directory.

    The sink is explicitly opt-in. It creates one directory per message and
    returns only after all package files are written, flushed, and atomically
    placed at the final package path.
    """

    def __init__(
        self,
        *,
        directory: str | Path,
        enabled: bool = False,
        duplicate_policy: ReviewPackageDuplicatePolicy = "skip_existing",
        create_directory: bool = True,
        fsync: bool = True,
        include_payload: bool = True,
        max_payload_bytes: int = 16 * 1024 * 1024,
        pretty: bool = True,
    ) -> None:
        self.config = ReviewPackageSinkConfig(
            directory=Path(directory),
            enabled=enabled,
            duplicate_policy=duplicate_policy,
            create_directory=create_directory,
            fsync=fsync,
            include_payload=include_payload,
            max_payload_bytes=max_payload_bytes,
            pretty=pretty,
        )
        self._root: Path | None = None

    @classmethod
    def from_mapping(cls, mapping: dict[str, Any]) -> ReviewPackageSink:
        """Create a review package sink from raw sink configuration."""

        try:
            config = ReviewPackageSinkConfig.model_validate(mapping)
        except PydanticValidationError as exc:
            raise ConfigurationError(str(exc)) from exc
        return cls(
            directory=config.directory,
            enabled=config.enabled,
            duplicate_policy=config.duplicate_policy,
            create_directory=config.create_directory,
            fsync=config.fsync,
            include_payload=config.include_payload,
            max_payload_bytes=config.max_payload_bytes,
            pretty=config.pretty,
        )

    async def start(self) -> None:
        """Prepare the package root."""

        await asyncio.to_thread(self._prepare_directory)

    async def healthcheck(self) -> None:
        """Verify that the package root can be used."""

        await asyncio.to_thread(self._prepare_directory)

    async def write_batch(self, messages: Sequence[NatsEnvelope]) -> None:
        """Write all packages in the batch before returning success."""

        if not messages:
            return
        await asyncio.to_thread(self._write_batch_sync, list(messages))

    async def stop(self) -> None:
        """Release resources."""

    def _prepare_directory(self) -> Path:
        raw_root = self.config.directory.expanduser()
        if raw_root.exists() and not raw_root.is_dir():
            raise ConfigurationError(f"review package directory {raw_root} is not a directory")
        if not raw_root.exists():
            if not self.config.create_directory:
                raise ConfigurationError(f"review package directory {raw_root} does not exist")
            try:
                raw_root.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise DestinationUnavailableError(
                    f"failed to create review package directory {raw_root}"
                ) from exc
        self._root = raw_root.resolve()
        return self._root

    def _root_dir(self) -> Path:
        return self._root or self._prepare_directory()

    def _write_batch_sync(self, messages: Sequence[NatsEnvelope]) -> None:
        self._root_dir()
        for message in messages:
            self._write_package(message)

    def _write_package(self, envelope: NatsEnvelope) -> None:
        package_id = review_package_id(envelope)
        root = self._root_dir()
        final_dir = root / package_id
        if final_dir.exists() and self.config.duplicate_policy == "skip_existing":
            return
        if final_dir.exists() and self.config.duplicate_policy == "fail":
            raise PermanentSinkError(f"review package already exists: {package_id}")

        temp_dir = root / f".{package_id}.tmp"
        if temp_dir.exists():
            shutil.rmtree(temp_dir)
        try:
            temp_dir.mkdir(mode=0o700)
            files = self._package_files(envelope)
            hashes: dict[str, dict[str, object]] = {}
            for relative_path, payload in files.items():
                hashes[relative_path] = self._write_package_file(temp_dir, relative_path, payload)
            manifest = self._manifest(envelope, package_id=package_id, hashes=hashes)
            hashes["manifest.json"] = self._write_package_file(
                temp_dir,
                "manifest.json",
                self._json_bytes(manifest),
            )
            hashes["hashes.json"] = self._write_package_file(
                temp_dir,
                "hashes.json",
                self._json_bytes(
                    {
                        "schema": "nats_sinks.review_package.hashes.v1",
                        "files": hashes,
                    }
                ),
            )
            if self.config.fsync:
                _fsync_directory(temp_dir)
            os.replace(temp_dir, final_dir)
            if self.config.fsync:
                _fsync_directory(root)
        except PermanentSinkError:
            raise
        except (OSError, TypeError, ValueError) as exc:
            raise DestinationUnavailableError(
                f"failed to write review package {package_id}"
            ) from exc
        finally:
            if temp_dir.exists():
                shutil.rmtree(temp_dir, ignore_errors=True)

    def _package_files(self, envelope: NatsEnvelope) -> dict[str, bytes]:
        stored_at = datetime.now(UTC)
        files: dict[str, bytes] = {
            "metadata.json": self._json_bytes(
                envelope.metadata_for_json_storage(stored_at=stored_at)
            ),
        }
        mission_metadata = envelope.mission_metadata_for_json_storage()
        if mission_metadata is not None:
            files["mission_metadata.json"] = self._json_bytes(mission_metadata)
            data_quality = _extract_data_quality(mission_metadata)
            if data_quality is not None:
                files["data_quality.json"] = self._json_bytes(data_quality)
            artifact_refs = _extract_artifact_references(mission_metadata)
            if artifact_refs is not None:
                files["artifact_references.json"] = self._json_bytes(artifact_refs)
        security_labels = envelope.security_labels_for_json_storage()
        if security_labels is not None:
            files["security_labels.json"] = self._json_bytes(security_labels)
        custody = envelope.custody_for_json_storage()
        if custody is not None:
            files["custody.json"] = self._json_bytes(custody)
        if self.config.include_payload:
            if len(envelope.data) > self.config.max_payload_bytes:
                raise PermanentSinkError("review package payload exceeds max_payload_bytes")
            files["payload.bin"] = envelope.data
        return files

    def _manifest(
        self,
        envelope: NatsEnvelope,
        *,
        package_id: str,
        hashes: Mapping[str, Mapping[str, object]],
    ) -> dict[str, Any]:
        return {
            "schema": REVIEW_PACKAGE_SCHEMA,
            "package_id": package_id,
            "subject": envelope.subject,
            "stream": envelope.stream,
            "stream_sequence": envelope.stream_sequence,
            "message_id": envelope.message_id,
            "created_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "review_boundary": "evidence_only_not_a_guard_or_release_authority",
            "files": hashes,
        }

    def _write_package_file(
        self,
        package_dir: Path,
        relative_path: str,
        payload: bytes,
    ) -> dict[str, object]:
        if "/" in relative_path or "\\" in relative_path or relative_path in {"", ".", ".."}:
            raise PermanentSinkError("review package file name is not safe")
        destination = package_dir / relative_path
        with destination.open("xb") as handle:
            handle.write(payload)
            handle.flush()
            if self.config.fsync:
                os.fsync(handle.fileno())
        return {"sha256": hashlib.sha256(payload).hexdigest(), "size_bytes": len(payload)}

    def _json_bytes(self, value: Any) -> bytes:
        if self.config.pretty:
            rendered = json.dumps(
                value,
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
                allow_nan=False,
            )
        else:
            rendered = json.dumps(
                value,
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
                allow_nan=False,
            )
        return f"{rendered}\n".encode()


def review_package_id(envelope: NatsEnvelope) -> str:
    """Return a deterministic package ID for one envelope."""

    key = envelope.idempotency_key()
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    return f"pkg-{digest[:32]}"


def _extract_data_quality(metadata: Mapping[str, Any]) -> Mapping[str, Any] | None:
    if metadata.get("profile") == "nats-sinks.data-quality.v1":
        return metadata
    value = metadata.get("data_quality")
    if isinstance(value, Mapping):
        return value
    return None


def _extract_artifact_references(metadata: Mapping[str, Any]) -> object | None:
    if metadata.get("profile") == "nats-sinks.artifact-reference.v1":
        return metadata
    value = metadata.get("artifact_references")
    if isinstance(value, (list, tuple, Mapping)):
        return value
    return None


def _fsync_directory(directory: Path) -> None:
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
