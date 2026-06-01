# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""Offline validation for pre-rendered service-discovery configuration.

Rendered configuration is a deployment artifact: a platform tool such as
Consul Template, Kubernetes projection, systemd environment generation, or
release automation resolves infrastructure choices before the worker starts.
This module validates the optional review metadata around that artifact without
adding live service-discovery calls to the ACK-critical runner path.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic import ValidationError as PydanticValidationError

from nats_sinks.core.config import load_json
from nats_sinks.core.errors import ConfigurationError

RENDERED_CONFIG_METADATA_SCHEMA: Literal["nats_sinks.rendered_config_review.v1"] = (
    "nats_sinks.rendered_config_review.v1"
)
MAX_RENDERED_CONFIG_METADATA_TEXT = 160
MAX_RENDERED_CONFIG_METADATA_NOTES = 8
SHA256_RE = re.compile(r"^[A-Fa-f0-9]{64}$")
SAFE_TEXT_RE = re.compile(r"^[A-Za-z0-9_.:/ @#,+-]{1,160}$")
SECRET_TEXT_RE = re.compile(
    r"(?i)(?:password|passwd|pwd|token|secret|private[_ -]?key|api[_ -]?key|credential|wallet)"
)
LOCATOR_TEXT_RE = re.compile(
    r"(?i)(?:[a-z][a-z0-9+.-]*://|"
    r"\b(?:10|127|169\.254|172\.(?:1[6-9]|2\d|3[0-1])|192\.168)\.\d+\.\d+\.\d+\b|"
    r"\b[A-Za-z0-9.-]+\.(?:internal|corp|local)\b)"
)

RendererName = Literal[
    "consul-template",
    "kubernetes-projection",
    "platform-automation",
    "release-automation",
    "systemd-environmentfile",
    "manual-review",
    "other-approved",
]
DiscoveryMode = Literal[
    "pre-rendered",
    "static-reviewed",
    "kubernetes-service-dns",
    "platform-load-balancer",
    "service-mesh-sidecar",
    "consul-template",
]
ServiceRegistryName = Literal[
    "consul",
    "kubernetes",
    "platform",
    "service-mesh",
    "static",
    "none",
    "other-approved",
]
ReviewStatus = Literal["pending", "reviewed", "approved"]


class RenderedConfigValidationError(ConfigurationError):
    """Raised when rendered configuration review metadata is unsafe or invalid."""


class RenderedConfigMetadata(BaseModel):
    """Public-safe review metadata for a rendered runtime configuration file."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    metadata_schema: Literal["nats_sinks.rendered_config_review.v1"] = Field(
        default=RENDERED_CONFIG_METADATA_SCHEMA,
        alias="schema",
    )
    renderer: RendererName
    rendered_at: datetime
    discovery_mode: DiscoveryMode
    config_sha256: str
    service_registry: ServiceRegistryName = "none"
    review_status: ReviewStatus = "reviewed"
    change_control: str | None = None
    owner: str | None = None
    notes: tuple[str, ...] = Field(
        default_factory=tuple,
        max_length=MAX_RENDERED_CONFIG_METADATA_NOTES,
    )

    @field_validator("config_sha256")
    @classmethod
    def validate_config_sha256(cls, value: str) -> str:
        """Normalize and validate the expected rendered-config digest."""

        rendered = value.strip()
        if not SHA256_RE.fullmatch(rendered):
            raise ValueError("rendered config metadata config_sha256 must be a SHA-256 hex digest")
        return rendered.lower()

    @field_validator("change_control", "owner")
    @classmethod
    def validate_optional_text(cls, value: str | None) -> str | None:
        """Validate bounded, public-safe optional review text."""

        if value is None:
            return None
        return _safe_metadata_text(value, field="rendered config metadata")

    @field_validator("notes", mode="before")
    @classmethod
    def normalize_notes(cls, value: object) -> tuple[str, ...]:
        """Validate optional review notes without allowing secret-bearing text."""

        if value is None:
            return ()
        if isinstance(value, str):
            raise ValueError("rendered config metadata notes must be a list")
        if not isinstance(value, list | tuple):
            raise ValueError("rendered config metadata notes must be a list")
        if len(value) > MAX_RENDERED_CONFIG_METADATA_NOTES:
            raise ValueError(
                "rendered config metadata notes must not exceed "
                f"{MAX_RENDERED_CONFIG_METADATA_NOTES} entries"
            )
        notes: list[str] = []
        for index, item in enumerate(value):
            if not isinstance(item, str):
                raise ValueError("rendered config metadata notes entries must be strings")
            notes.append(
                _safe_metadata_text(item, field=f"rendered config metadata notes[{index}]")
            )
        return tuple(notes)

    @model_validator(mode="after")
    def validate_rendered_at_timezone(self) -> RenderedConfigMetadata:
        """Require an explicit timezone so review evidence is unambiguous."""

        if self.rendered_at.tzinfo is None:
            raise ValueError("rendered config metadata rendered_at must include a timezone")
        return self


@dataclass(frozen=True)
class RenderedConfigReview:
    """Sanitized result for rendered configuration review validation."""

    config_sha256: str
    metadata: RenderedConfigMetadata | None

    @property
    def metadata_present(self) -> bool:
        """Return whether a metadata sidecar was validated."""

        return self.metadata is not None


def _safe_metadata_text(value: str, *, field: str) -> str:
    rendered = value.strip()
    if not rendered or len(rendered) > MAX_RENDERED_CONFIG_METADATA_TEXT:
        raise ValueError(f"{field} must be 1-{MAX_RENDERED_CONFIG_METADATA_TEXT} characters")
    if "\x00" in rendered or "\n" in rendered or "\r" in rendered or "\t" in rendered:
        raise ValueError(f"{field} must not contain control characters")
    if not SAFE_TEXT_RE.fullmatch(rendered):
        raise ValueError(f"{field} contains unsupported characters")
    if SECRET_TEXT_RE.search(rendered):
        raise ValueError(f"{field} contains secret-looking text")
    if LOCATOR_TEXT_RE.search(rendered):
        raise ValueError(f"{field} contains endpoint or private locator text")
    return rendered


def _config_sha256(path: Path) -> str:
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise RenderedConfigValidationError(f"failed to read rendered config file {path}") from exc
    return hashlib.sha256(data).hexdigest()


def load_rendered_config_metadata(path: Path) -> RenderedConfigMetadata:
    """Load and validate rendered configuration review metadata."""

    try:
        raw = load_json(path)
        return RenderedConfigMetadata.model_validate(raw)
    except ConfigurationError as exc:
        raise RenderedConfigValidationError(f"rendered config metadata is invalid: {exc}") from exc
    except PydanticValidationError as exc:
        raise RenderedConfigValidationError(f"rendered config metadata is invalid: {exc}") from exc


def validate_rendered_config_review(
    config_path: Path,
    *,
    metadata_path: Path | None = None,
    require_metadata: bool = False,
) -> RenderedConfigReview:
    """Validate optional rendered-config review metadata and digest matching.

    The runtime configuration itself is validated by the CLI's normal config
    path. This helper focuses on the sidecar metadata and digest binding so
    operators can review rendered artifacts before restart or rollout.
    """

    config_digest = _config_sha256(config_path)
    if metadata_path is None:
        if require_metadata:
            raise RenderedConfigValidationError(
                "rendered config metadata is required but no metadata file was provided"
            )
        return RenderedConfigReview(config_sha256=config_digest, metadata=None)

    metadata = load_rendered_config_metadata(metadata_path)
    if metadata.config_sha256 != config_digest:
        raise RenderedConfigValidationError(
            "rendered config metadata config_sha256 does not match the rendered config file"
        )
    return RenderedConfigReview(config_sha256=config_digest, metadata=metadata)


def rendered_config_review_json(
    review: RenderedConfigReview,
    *,
    active_sink: str,
) -> dict[str, Any]:
    """Return a public-safe JSON report for CLI output."""

    result: dict[str, Any] = {
        "schema": RENDERED_CONFIG_METADATA_SCHEMA,
        "active_sink": active_sink,
        "ack_policy": "commit-then-acknowledge",
        "metadata_present": review.metadata_present,
        "config_sha256": review.config_sha256,
    }
    if review.metadata is not None:
        result["metadata"] = {
            "renderer": review.metadata.renderer,
            "rendered_at": review.metadata.rendered_at.isoformat(),
            "discovery_mode": review.metadata.discovery_mode,
            "service_registry": review.metadata.service_registry,
            "review_status": review.metadata.review_status,
            "change_control": review.metadata.change_control,
            "owner": review.metadata.owner,
            "notes": list(review.metadata.notes),
            "config_sha256_matches": True,
        }
    return result


def rendered_config_review_json_text(review: RenderedConfigReview, *, active_sink: str) -> str:
    """Render a public-safe JSON report for CLI output."""

    return json.dumps(
        rendered_config_review_json(review, active_sink=active_sink),
        indent=2,
        sort_keys=True,
    )
