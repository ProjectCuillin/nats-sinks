# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""Configuration model for the optional local admin console."""

from __future__ import annotations

import ipaddress
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)
from pydantic import (
    ValidationError as PydanticValidationError,
)

from nats_sinks.core.config import load_json
from nats_sinks.core.errors import ConfigurationError

ConsoleConfigSchema = Literal["nats_sinks.console.config.v1"]
CONSOLE_CONFIG_SCHEMA: ConsoleConfigSchema = "nats_sinks.console.config.v1"
CLASSIFICATION_NOT_CONFIGURED_LABEL = "CLASSIFICATION NOT CONFIGURED"
MAX_CONSOLE_TEXT_LENGTH = 256
MAX_CONSOLE_PATH_LENGTH = 4096
ASCII_CONTROL_MAX = 31
ASCII_DELETE = 127
HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
VALID_CLASSIFICATION_PLACEMENTS = frozenset({"top", "bottom"})
VALID_CLASSIFICATION_FRAMEWORKS = frozenset({"country", "NATO", "EU", "CUSTOM"})
VALID_GENERIC_CLASSIFICATION_LEVELS = frozenset(
    {
        "PUBLIC_OR_UNCLASSIFIED",
        "CONTROLLED_UNCLASSIFIED",
        "RESTRICTED",
        "CONFIDENTIAL",
        "SECRET",
        "TOP_SECRET",
        "TOP_SECRET_SPECIAL",
        "NOMINAL_DATA",
        "UNKNOWN",
    }
)
VALID_TLP_LABELS = frozenset({"TLP:RED", "TLP:AMBER", "TLP:GREEN", "TLP:CLEAR"})


def _has_control_character(value: str) -> bool:
    return any(ord(char) <= ASCII_CONTROL_MAX or ord(char) == ASCII_DELETE for char in value)


def _validate_console_text(value: str, *, field: str, max_length: int) -> str:
    if _has_control_character(value):
        raise ValueError(f"{field} must not contain control characters")
    rendered = value.strip()
    if not rendered:
        raise ValueError(f"{field} must not be empty")
    if len(rendered) > max_length:
        raise ValueError(f"{field} must be at most {max_length} characters")
    return rendered


def _validate_optional_console_text(
    value: str | None, *, field: str, max_length: int
) -> str | None:
    if value is None:
        return None
    return _validate_console_text(value, field=field, max_length=max_length)


def _validate_hex_color(value: str, *, field: str) -> str:
    rendered = value.strip()
    if not HEX_COLOR_RE.fullmatch(rendered):
        raise ValueError(f"{field} must use #RRGGBB hex color syntax")
    return rendered.lower()


def _validate_path(value: Path, *, field: str) -> Path:
    rendered = str(value)
    if not rendered:
        raise ValueError(f"{field} must not be empty")
    if len(rendered) > MAX_CONSOLE_PATH_LENGTH:
        raise ValueError(f"{field} must be at most {MAX_CONSOLE_PATH_LENGTH} characters")
    if _has_control_character(rendered):
        raise ValueError(f"{field} must not contain control characters")
    return value


def _is_loopback_host(host: str) -> bool:
    normalized = host.strip().lower()
    if normalized == "localhost":
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


class ClassificationBannerConfig(BaseModel):
    """Display classification selection for the local console.

    The legacy direct banner fields remain supported for existing local demo
    configurations. New deployments should prefer the catalog-backed
    ``framework``/``country_code``/``generic_level`` fields plus explicit
    overrides where a deployment authority has approved local colors or text.
    """

    model_config = ConfigDict(extra="forbid")

    framework: str | None = Field(default=None, max_length=16)
    country_code: str | None = Field(default=None, max_length=8)
    generic_level: str | None = Field(default=None, max_length=64)
    local_label: str | None = Field(default=None, max_length=128)
    display_text_override: str | None = Field(default=None, max_length=128)
    nominal_data: bool = False
    tlp: str | None = Field(default=None, max_length=16)
    handling: tuple[str, ...] = Field(default_factory=tuple)
    placements: tuple[str, ...] = Field(default=("top", "bottom"))
    foreground_color_override: str | None = None
    background_color_override: str | None = None
    border_color_override: str | None = None
    catalog_path: Path | None = None
    fail_closed_on_invalid: bool = True

    label: str | None = Field(default=None, max_length=128)
    short_label: str | None = Field(default=None, max_length=64)
    caveat: str | None = Field(default=None, max_length=128)
    releasability: str | tuple[str, ...] | None = Field(default=None)
    environment_name: str = Field(default="LOCAL", max_length=128)
    system_name: str = Field(default="nats-sinks", max_length=128)
    foreground_color: str = "#ffffff"
    background_color: str = "#5c0000"
    border_color: str = "#ff7373"
    warning_text: str | None = Field(default=None, max_length=256)

    @field_validator("environment_name", "system_name")
    @classmethod
    def _required_text(cls, value: str) -> str:
        return _validate_console_text(value, field="classification text", max_length=128)

    @field_validator(
        "framework",
        "country_code",
        "generic_level",
        "local_label",
        "display_text_override",
        "label",
        "short_label",
        "caveat",
        "tlp",
    )
    @classmethod
    def _optional_short_text(cls, value: str | None) -> str | None:
        return _validate_optional_console_text(
            value,
            field="classification optional text",
            max_length=128,
        )

    @field_validator("framework")
    @classmethod
    def _framework(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = "country" if value.lower() == "country" else value.upper()
        if normalized not in VALID_CLASSIFICATION_FRAMEWORKS:
            raise ValueError("classification framework is not supported")
        return normalized

    @field_validator("country_code")
    @classmethod
    def _country_code(cls, value: str | None) -> str | None:
        return value.upper() if value is not None else None

    @field_validator("generic_level")
    @classmethod
    def _generic_level(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.upper()
        if normalized not in VALID_GENERIC_CLASSIFICATION_LEVELS:
            raise ValueError("classification generic_level is not supported")
        return normalized

    @field_validator("tlp")
    @classmethod
    def _tlp(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.upper()
        if normalized not in VALID_TLP_LABELS:
            raise ValueError("classification tlp is not supported")
        return normalized

    @field_validator("handling", mode="before")
    @classmethod
    def _handling(cls, value: object) -> tuple[str, ...]:
        return _text_tuple(value, field="classification handling")

    @field_validator("placements", mode="before")
    @classmethod
    def _placements(cls, value: object) -> tuple[str, ...]:
        placements = _text_tuple(value, field="classification placement")
        if not placements:
            raise ValueError("classification placements must not be empty")
        normalized = tuple(item.lower() for item in placements)
        if any(item not in VALID_CLASSIFICATION_PLACEMENTS for item in normalized):
            raise ValueError("classification placement is not supported")
        return normalized

    @field_validator("releasability", mode="before")
    @classmethod
    def _releasability(cls, value: object) -> str | tuple[str, ...] | None:
        if value is None or isinstance(value, str):
            return value
        return _text_tuple(value, field="classification releasability")

    @field_validator("warning_text")
    @classmethod
    def _optional_warning_text(cls, value: str | None) -> str | None:
        return _validate_optional_console_text(
            value,
            field="classification warning_text",
            max_length=MAX_CONSOLE_TEXT_LENGTH,
        )

    @field_validator(
        "foreground_color",
        "background_color",
        "border_color",
        "foreground_color_override",
        "background_color_override",
        "border_color_override",
    )
    @classmethod
    def _colors(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_hex_color(value, field="classification color")

    @field_validator("catalog_path")
    @classmethod
    def _catalog_path(cls, value: Path | None) -> Path | None:
        if value is None:
            return None
        return _validate_path(value, field="classification catalog_path")


ClassificationSelectionConfig = ClassificationBannerConfig


def _text_tuple(value: object, *, field: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        items = [item.strip() for item in value.split(",") if item.strip()]
    elif isinstance(value, (list, tuple)):
        items = [str(item) for item in value]
    else:
        raise ValueError(f"{field} must be a string or list")
    return tuple(
        _validate_console_text(item, field=field, max_length=128) for item in items if item.strip()
    )


class ConsoleConfig(BaseModel):
    """Validated configuration for the optional local admin console."""

    model_config = ConfigDict(extra="forbid")

    schema_name: ConsoleConfigSchema = Field(
        default=CONSOLE_CONFIG_SCHEMA,
        alias="schema",
    )
    enabled: bool = True
    bind_host: str = "127.0.0.1"
    allow_non_loopback_bind: bool = False
    port: int = Field(default=8765, ge=1, le=65535)
    database_path: Path = Path(".local/nats-sinks-console/console.db")
    static_assets_path: Path | None = None
    active_nats_sinks_config_path: Path | None = None
    runtime_status_snapshot_path: Path | None = None
    metrics_snapshot_path: Path | None = None
    metrics_poll_interval_seconds: int = Field(default=5, ge=1, le=3600)
    metrics_history_retention_seconds: int = Field(default=86400, ge=60, le=2_592_000)
    metrics_stale_after_seconds: int = Field(default=60, ge=1, le=86400)
    audit_retention_days: int = Field(default=90, ge=1, le=3650)
    session_timeout_minutes: int = Field(default=30, ge=1, le=1440)
    login_lockout_threshold: int = Field(default=5, ge=1, le=100)
    login_lockout_window_seconds: int = Field(default=300, ge=1, le=86400)
    classification: ClassificationBannerConfig | None = None

    @field_validator("bind_host")
    @classmethod
    def _bind_host_text(cls, value: str) -> str:
        return _validate_console_text(value, field="bind_host", max_length=255).lower()

    @field_validator(
        "database_path",
        "static_assets_path",
        "active_nats_sinks_config_path",
        "runtime_status_snapshot_path",
        "metrics_snapshot_path",
    )
    @classmethod
    def _paths(cls, value: Path | None) -> Path | None:
        if value is None:
            return None
        return _validate_path(value, field="console path")

    @model_validator(mode="after")
    def _non_loopback_requires_explicit_opt_in(self) -> ConsoleConfig:
        if not self.allow_non_loopback_bind and not _is_loopback_host(self.bind_host):
            raise ValueError(
                "bind_host must be loopback unless allow_non_loopback_bind is explicitly true"
            )
        return self


def classification_banner_or_default(config: ConsoleConfig) -> ClassificationBannerConfig:
    """Return configured classification banner details or a fail-closed default."""

    if config.classification is not None:
        return config.classification
    return ClassificationBannerConfig(
        label=CLASSIFICATION_NOT_CONFIGURED_LABEL,
        short_label="CNC",
        warning_text="Review local console classification configuration",
    )


def console_config_public_dict(config: ConsoleConfig) -> dict[str, Any]:
    """Render safe, bounded console configuration metadata for local API responses."""

    from nats_sinks.console.classification import (  # noqa: PLC0415
        active_classification_banner,
        safe_public_banner_dict,
    )

    rendered = config.model_dump(mode="json", by_alias=True)
    rendered["classification"] = safe_public_banner_dict(active_classification_banner(config))
    rendered["classification_configured"] = config.classification is not None
    return rendered


def load_console_config(path: str | Path) -> ConsoleConfig:
    """Load and validate a local admin console configuration file."""

    try:
        raw = load_json(path)
        return ConsoleConfig.model_validate(raw)
    except PydanticValidationError as exc:
        raise ConfigurationError(str(exc)) from exc
