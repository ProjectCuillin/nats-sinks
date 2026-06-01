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
    """Display classification banner configuration for the local console."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(default=CLASSIFICATION_NOT_CONFIGURED_LABEL, max_length=128)
    short_label: str | None = Field(default=None, max_length=64)
    caveat: str | None = Field(default=None, max_length=128)
    releasability: str | None = Field(default=None, max_length=128)
    environment_name: str = Field(default="LOCAL", max_length=128)
    system_name: str = Field(default="nats-sinks", max_length=128)
    foreground_color: str = "#ffffff"
    background_color: str = "#5c0000"
    border_color: str = "#ff7373"
    warning_text: str | None = Field(default=None, max_length=256)

    @field_validator("label", "environment_name", "system_name")
    @classmethod
    def _required_text(cls, value: str) -> str:
        return _validate_console_text(value, field="classification text", max_length=128)

    @field_validator("short_label", "caveat", "releasability")
    @classmethod
    def _optional_short_text(cls, value: str | None) -> str | None:
        return _validate_optional_console_text(
            value,
            field="classification optional text",
            max_length=128,
        )

    @field_validator("warning_text")
    @classmethod
    def _optional_warning_text(cls, value: str | None) -> str | None:
        return _validate_optional_console_text(
            value,
            field="classification warning_text",
            max_length=MAX_CONSOLE_TEXT_LENGTH,
        )

    @field_validator("foreground_color", "background_color", "border_color")
    @classmethod
    def _colors(cls, value: str) -> str:
        return _validate_hex_color(value, field="classification color")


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
    return ClassificationBannerConfig()


def console_config_public_dict(config: ConsoleConfig) -> dict[str, Any]:
    """Render safe, bounded console configuration metadata for local API responses."""

    rendered = config.model_dump(mode="json", by_alias=True)
    rendered["classification"] = classification_banner_or_default(config).model_dump(mode="json")
    rendered["classification_configured"] = config.classification is not None
    return rendered


def load_console_config(path: str | Path) -> ConsoleConfig:
    """Load and validate a local admin console configuration file."""

    try:
        raw = load_json(path)
        return ConsoleConfig.model_validate(raw)
    except PydanticValidationError as exc:
        raise ConfigurationError(str(exc)) from exc
