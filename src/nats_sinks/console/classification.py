# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""Classification catalog and banner derivation for the local console."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Mapping
from importlib import resources
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from nats_sinks.console.config import (
    CLASSIFICATION_NOT_CONFIGURED_LABEL,
    HEX_COLOR_RE,
    ClassificationSelectionConfig,
    ConsoleConfig,
    _validate_hex_color,
)

CLASSIFICATION_CATALOG_SCHEMA = "nats_sinks.console.classification_profiles.v1"
CLASSIFICATION_BANNER_SCHEMA = "nats_sinks.console.classification_banner.v1"
CLASSIFICATION_ACTIVE_SCHEMA = "nats_sinks.console.classification_active.v1"
CLASSIFICATION_CATALOG_RESPONSE_SCHEMA = "nats_sinks.console.classification_catalog.v1"
DEFAULT_FALLBACK_BORDER = "#ff7373"
DEFAULT_FALLBACK_BACKGROUND = "#5c0000"
DEFAULT_FALLBACK_FOREGROUND = "#ffffff"
SOURCE_FALLBACK = "fallback"
SOURCE_CONFIG = "config"
SOURCE_ENV = "env"
SOURCE_CLI = "cli"
NOMINAL_DATA_MIN_ROW_FIELDS = 4
NOMINAL_DATA_LABEL_INDEX = 1
SAFE_PUBLIC_BANNER_FIELDS = frozenset(
    {
        "schema",
        "generated_at",
        "jurisdiction",
        "framework",
        "country_code",
        "country_name",
        "generic_level",
        "local_label",
        "local_abbr",
        "english_label",
        "display_text",
        "short_text",
        "nominal_data",
        "nominal_data_label",
        "tlp",
        "handling",
        "caveats",
        "releasability",
        "dissemination_controls",
        "foreground_color",
        "background_color",
        "border_color",
        "placements",
        "screen_reader_text",
        "max_classification_mode",
        "source",
        "warning",
        "label",
        "short_label",
        "caveat",
        "environment_name",
        "system_name",
        "warning_text",
    }
)


class GenericClassificationLevel(BaseModel):
    """Normalized generic classification level metadata."""

    model_config = ConfigDict(extra="forbid")

    rank: int = Field(ge=0)
    bg: str
    fg: str
    border: str
    note: str | None = None

    @field_validator("bg", "fg", "border")
    @classmethod
    def _colors(cls, value: str) -> str:
        return _validate_hex_color(value, field="classification catalog color")


class FrameworkClassificationProfile(BaseModel):
    """NATO, EU, or TLP classification framework rows."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    level_fields: list[str] = Field(alias="levelFields")
    levels: list[list[str]]
    handling: list[str] = Field(default_factory=list)
    notes: str | None = None


FrameworkClassificationLevel = FrameworkClassificationProfile


class CountryClassificationProfile(BaseModel):
    """Country-specific local classification rows from the seed catalog."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    country: str
    nato: bool
    eu: bool
    languages: list[str]
    levels: list[list[str]]
    nominal_data: list[str] | None = Field(default=None, alias="nominalData")
    handling: list[str] = Field(default_factory=list)


class ClassificationCatalog(BaseModel):
    """Packaged local classification catalog."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_name: str = Field(alias="schema")
    caveat: str
    level_fields: list[str] = Field(alias="levelFields")
    handling_fields: list[str] = Field(alias="handlingFields")
    generic_levels: dict[str, GenericClassificationLevel] = Field(alias="genericLevels")
    frameworks: dict[str, FrameworkClassificationProfile]
    countries: dict[str, CountryClassificationProfile]


class ActiveClassificationProfile(BaseModel):
    """Derived active local console classification profile."""

    model_config = ConfigDict(extra="forbid")

    jurisdiction: str | None = None
    framework: str | None = None
    country_code: str | None = None
    country_name: str | None = None
    generic_level: str
    local_label: str
    local_abbr: str | None = None
    english_label: str | None = None
    display_text: str
    short_text: str | None = None
    nominal_data: bool = False
    nominal_data_label: str | None = None
    tlp: str | None = None
    handling: tuple[str, ...] = Field(default_factory=tuple)
    caveats: tuple[str, ...] = Field(default_factory=tuple)
    releasability: tuple[str, ...] = Field(default_factory=tuple)
    dissemination_controls: tuple[str, ...] = Field(default_factory=tuple)
    foreground_color: str
    background_color: str
    border_color: str
    placements: tuple[str, ...] = ("top", "bottom")
    source: str = SOURCE_FALLBACK
    warning: str | None = None


class ClassificationBannerResponse(BaseModel):
    """Safe banner payload returned to the local browser UI."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_name: str = Field(default=CLASSIFICATION_BANNER_SCHEMA, alias="schema")
    generated_at: str
    jurisdiction: str | None = None
    framework: str | None = None
    country_code: str | None = None
    country_name: str | None = None
    generic_level: str
    local_label: str
    local_abbr: str | None = None
    english_label: str | None = None
    display_text: str
    short_text: str | None = None
    nominal_data: bool = False
    nominal_data_label: str | None = None
    tlp: str | None = None
    handling: tuple[str, ...] = Field(default_factory=tuple)
    caveats: tuple[str, ...] = Field(default_factory=tuple)
    releasability: tuple[str, ...] = Field(default_factory=tuple)
    dissemination_controls: tuple[str, ...] = Field(default_factory=tuple)
    foreground_color: str
    background_color: str
    border_color: str
    placements: tuple[str, ...] = ("top", "bottom")
    screen_reader_text: str
    max_classification_mode: str = "overall"
    source: str = SOURCE_FALLBACK
    warning: str | None = None
    label: str
    short_label: str | None = None
    caveat: str | None = None
    environment_name: str = "LOCAL"
    system_name: str = "nats-sinks"
    warning_text: str | None = None


def load_classification_catalog(path: Path | None = None) -> ClassificationCatalog:
    """Load the packaged or configured classification catalog seed."""

    raw = _read_catalog_json(path)
    if _contains_key(raw, "sourceRefs"):
        raise ValueError("classification catalog must not contain sourceRefs")
    catalog = ClassificationCatalog.model_validate(raw)
    if catalog.schema_name != CLASSIFICATION_CATALOG_SCHEMA:
        raise ValueError("unsupported classification catalog schema")
    _validate_catalog_rows(catalog)
    return catalog


def classification_catalog_public_dict(path: Path | None = None) -> dict[str, Any]:
    """Return catalog data safe for Security/Admin review."""

    return load_classification_catalog(path).model_dump(mode="json", by_alias=True)


def active_classification_banner(
    config: ConsoleConfig,
    *,
    cli_selection: ClassificationSelectionConfig | None = None,
    environ: Mapping[str, str] | None = None,
) -> ClassificationBannerResponse:
    """Derive the safe active banner from CLI, env, config, and fallback defaults."""

    try:
        selection, source = _merged_selection(config, cli_selection=cli_selection, environ=environ)
        catalog = load_classification_catalog(selection.catalog_path if selection else None)
        profile = _active_profile_from_selection(catalog, selection, source)
    except (OSError, ValueError, ValidationError):
        profile = _fallback_profile(source=SOURCE_FALLBACK)
    return _banner_response(profile, config=config)


def apply_classification_cli_overrides(
    config: ConsoleConfig,
    overrides: ClassificationSelectionConfig | None,
) -> ConsoleConfig:
    """Apply CLI selection overrides while preserving startup precedence."""

    if overrides is None:
        return config
    env_selection = _selection_from_env(os.environ)
    merged = _merge_selection(config.classification, env_selection, overrides)
    return config.model_copy(update={"classification": merged})


def _read_catalog_json(path: Path | None) -> dict[str, Any]:
    if path is not None:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    else:
        seed = resources.files("nats_sinks.console.data").joinpath(
            "classification_profiles_seed.json"
        )
        loaded = json.loads(seed.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError("classification catalog must be a JSON object")
    return loaded


def _contains_key(value: object, key: str) -> bool:
    if isinstance(value, dict):
        return key in value or any(_contains_key(item, key) for item in value.values())
    if isinstance(value, list):
        return any(_contains_key(item, key) for item in value)
    return False


def _validate_catalog_rows(catalog: ClassificationCatalog) -> None:
    for generic_name in catalog.generic_levels:
        if not _is_safe_catalog_token(generic_name):
            raise ValueError("classification generic level key is invalid")
    for framework in catalog.frameworks.values():
        if "control" in framework.level_fields:
            _validate_tlp_levels(framework.level_fields, framework.levels)
        else:
            _validate_levels(framework.level_fields, framework.levels)
    for country in catalog.countries.values():
        _validate_levels(catalog.level_fields, country.levels)
        if (
            country.nominal_data is not None
            and len(country.nominal_data) < NOMINAL_DATA_MIN_ROW_FIELDS
        ):
            raise ValueError("country nominalData row is incomplete")


def _validate_levels(fields: list[str], rows: list[list[str]]) -> None:
    required = {"generic", "local", "bg", "fg"}
    if not required.issubset(set(fields)):
        raise ValueError("classification level fields are incomplete")
    bg_index = fields.index("bg")
    fg_index = fields.index("fg")
    for row in rows:
        if len(row) < len(fields):
            raise ValueError("classification level row is incomplete")
        _validate_hex_color(row[bg_index], field="classification catalog bg")
        _validate_hex_color(row[fg_index], field="classification catalog fg")


def _validate_tlp_levels(fields: list[str], rows: list[list[str]]) -> None:
    required = {"control", "local", "fg", "bg"}
    if not required.issubset(set(fields)):
        raise ValueError("classification TLP fields are incomplete")
    bg_index = fields.index("bg")
    fg_index = fields.index("fg")
    for row in rows:
        if len(row) < len(fields):
            raise ValueError("classification TLP row is incomplete")
        _validate_hex_color(row[bg_index], field="classification TLP bg")
        _validate_hex_color(row[fg_index], field="classification TLP fg")


def _is_safe_catalog_token(value: str) -> bool:
    return bool(value) and all(char.isalnum() or char in {"_", ":", "-"} for char in value)


def _merged_selection(
    config: ConsoleConfig,
    *,
    cli_selection: ClassificationSelectionConfig | None,
    environ: Mapping[str, str] | None,
) -> tuple[ClassificationSelectionConfig | None, str]:
    env_selection = _selection_from_env(os.environ if environ is None else environ)
    if cli_selection is not None:
        return _merge_selection(config.classification, env_selection, cli_selection), SOURCE_CLI
    if env_selection is not None:
        return _merge_selection(config.classification, env_selection), SOURCE_ENV
    if config.classification is not None:
        return config.classification, SOURCE_CONFIG
    return None, SOURCE_FALLBACK


def _merge_selection(
    base: ClassificationSelectionConfig | None,
    *overrides: ClassificationSelectionConfig | None,
) -> ClassificationSelectionConfig:
    raw: dict[str, Any] = base.model_dump(exclude_none=True) if base is not None else {}
    for override in overrides:
        if override is None:
            continue
        raw.update(override.model_dump(exclude_none=True))
    return ClassificationSelectionConfig.model_validate(raw)


def _selection_from_env(environ: Mapping[str, str]) -> ClassificationSelectionConfig | None:
    mapping = {
        "framework": "NATS_SINKS_CONSOLE_CLASSIFICATION_FRAMEWORK",
        "country_code": "NATS_SINKS_CONSOLE_CLASSIFICATION_COUNTRY",
        "generic_level": "NATS_SINKS_CONSOLE_CLASSIFICATION_GENERIC",
        "local_label": "NATS_SINKS_CONSOLE_CLASSIFICATION_LOCAL_LABEL",
        "display_text_override": "NATS_SINKS_CONSOLE_CLASSIFICATION_DISPLAY_TEXT",
        "tlp": "NATS_SINKS_CONSOLE_CLASSIFICATION_TLP",
        "handling": "NATS_SINKS_CONSOLE_CLASSIFICATION_HANDLING",
        "releasability": "NATS_SINKS_CONSOLE_CLASSIFICATION_REL_TO",
        "placements": "NATS_SINKS_CONSOLE_CLASSIFICATION_PLACEMENTS",
        "background_color_override": "NATS_SINKS_CONSOLE_CLASSIFICATION_BG",
        "foreground_color_override": "NATS_SINKS_CONSOLE_CLASSIFICATION_FG",
        "border_color_override": "NATS_SINKS_CONSOLE_CLASSIFICATION_BORDER",
        "catalog_path": "NATS_SINKS_CONSOLE_CLASSIFICATION_CATALOG_PATH",
    }
    raw: dict[str, Any] = {
        field: environ[name] for field, name in mapping.items() if environ.get(name)
    }
    nominal = environ.get("NATS_SINKS_CONSOLE_CLASSIFICATION_NOMINAL_DATA")
    if nominal is not None:
        raw["nominal_data"] = nominal.strip().lower() in {"1", "true", "yes", "on"}
    if not raw:
        return None
    return ClassificationSelectionConfig.model_validate(raw)


def _active_profile_from_selection(
    catalog: ClassificationCatalog,
    selection: ClassificationSelectionConfig | None,
    source: str,
) -> ActiveClassificationProfile:
    if selection is None:
        return _fallback_profile(source=SOURCE_FALLBACK)
    framework = selection.framework or ("country" if selection.country_code else "CUSTOM")
    if framework == "CUSTOM":
        return _custom_profile(selection, catalog, source)
    if framework == "country":
        return _country_profile(catalog, selection, source)
    return _framework_profile(catalog, selection, framework, source)


def _custom_profile(
    selection: ClassificationSelectionConfig,
    catalog: ClassificationCatalog,
    source: str,
) -> ActiveClassificationProfile:
    display = selection.display_text_override or selection.local_label or selection.label
    generic = selection.generic_level or "UNKNOWN"
    if display is None:
        return _fallback_profile(source=source)
    generic_level = catalog.generic_levels.get(generic) or catalog.generic_levels["UNKNOWN"]
    return _profile(
        selection,
        generic=generic,
        local=display,
        abbr=selection.short_label,
        english=display,
        bg=selection.background_color or generic_level.bg,
        fg=selection.foreground_color or generic_level.fg,
        border=selection.border_color or generic_level.border,
        source=source,
        catalog=catalog,
    )


def _country_profile(
    catalog: ClassificationCatalog,
    selection: ClassificationSelectionConfig,
    source: str,
) -> ActiveClassificationProfile:
    country_code = selection.country_code
    generic = selection.generic_level
    if country_code is None or generic is None:
        return _fallback_profile(source=source)
    country = catalog.countries.get(country_code)
    if country is None:
        return _fallback_profile(source=source)
    row = _row_for_generic(catalog.level_fields, country.levels, generic)
    if row is None:
        return _fallback_profile(source=source)
    return _profile(
        selection,
        generic=generic,
        local=selection.display_text_override or selection.local_label or row["local"],
        abbr=row.get("abbr") or selection.short_label,
        english=row.get("english"),
        bg=row["bg"],
        fg=row["fg"],
        border=catalog.generic_levels[generic].border,
        source=source,
        catalog=catalog,
        framework="country",
        country_code=country_code,
        country_name=country.country,
        nominal_row=country.nominal_data,
    )


def _framework_profile(
    catalog: ClassificationCatalog,
    selection: ClassificationSelectionConfig,
    framework_name: str,
    source: str,
) -> ActiveClassificationProfile:
    generic = selection.generic_level
    if generic is None:
        return _fallback_profile(source=source)
    framework = catalog.frameworks.get(framework_name)
    if framework is None:
        return _fallback_profile(source=source)
    row = _row_for_generic(framework.level_fields, framework.levels, generic)
    if row is None:
        return _fallback_profile(source=source)
    return _profile(
        selection,
        generic=generic,
        local=selection.display_text_override or selection.local_label or row["local"],
        abbr=row.get("abbr") or selection.short_label,
        english=row.get("local"),
        bg=row["bg"],
        fg=row["fg"],
        border=catalog.generic_levels[generic].border,
        source=source,
        catalog=catalog,
        framework=framework_name,
    )


def _row_for_generic(
    fields: list[str],
    rows: list[list[str]],
    generic: str,
) -> dict[str, str] | None:
    generic_index = fields.index("generic")
    for row in rows:
        if row[generic_index] == generic:
            return dict(zip(fields, row, strict=False))
    return None


def _profile(
    selection: ClassificationSelectionConfig,
    *,
    generic: str,
    local: str,
    abbr: str | None,
    english: str | None,
    bg: str,
    fg: str,
    border: str,
    source: str,
    catalog: ClassificationCatalog,
    framework: str | None = None,
    country_code: str | None = None,
    country_name: str | None = None,
    nominal_row: list[str] | None = None,
) -> ActiveClassificationProfile:
    bg_color = _color_override(selection.background_color_override, fallback=bg)
    fg_color = _color_override(selection.foreground_color_override, fallback=fg)
    border_color = _color_override(selection.border_color_override, fallback=border)
    tlp = _tlp_label(catalog, selection.tlp)
    nominal_label = _nominal_label(catalog, nominal_row) if selection.nominal_data else None
    return ActiveClassificationProfile(
        jurisdiction=country_code or framework,
        framework=framework,
        country_code=country_code,
        country_name=country_name,
        generic_level=generic,
        local_label=local,
        local_abbr=abbr,
        english_label=english,
        display_text=selection.display_text_override or local,
        short_text=abbr or selection.short_label,
        nominal_data=selection.nominal_data,
        nominal_data_label=nominal_label,
        tlp=tlp,
        handling=selection.handling,
        caveats=(selection.caveat,) if selection.caveat else (),
        releasability=_releasability_tuple(selection.releasability),
        dissemination_controls=tuple(item for item in (tlp, nominal_label) if item),
        foreground_color=fg_color,
        background_color=bg_color,
        border_color=border_color,
        placements=selection.placements,
        source=source,
    )


def _fallback_profile(*, source: str) -> ActiveClassificationProfile:
    return ActiveClassificationProfile(
        generic_level="UNKNOWN",
        local_label=CLASSIFICATION_NOT_CONFIGURED_LABEL,
        display_text=CLASSIFICATION_NOT_CONFIGURED_LABEL,
        short_text="CNC",
        foreground_color=DEFAULT_FALLBACK_FOREGROUND,
        background_color=DEFAULT_FALLBACK_BACKGROUND,
        border_color=DEFAULT_FALLBACK_BORDER,
        warning="Review local console classification configuration",
        source=source,
    )


def _color_override(value: str | None, *, fallback: str) -> str:
    if value is None:
        return fallback.lower()
    if not HEX_COLOR_RE.fullmatch(value):
        raise ValueError("invalid classification color override")
    return value.lower()


def _tlp_label(catalog: ClassificationCatalog, value: str | None) -> str | None:
    if value is None:
        return None
    tlp = catalog.frameworks.get("TLP")
    if tlp is None:
        return None
    local_index = tlp.level_fields.index("local")
    for row in tlp.levels:
        if row[local_index] == value:
            return value
    raise ValueError("unknown TLP label")


def _nominal_label(
    catalog: ClassificationCatalog,
    nominal_row: list[str] | None,
) -> str:
    if nominal_row is not None and len(nominal_row) > NOMINAL_DATA_LABEL_INDEX:
        return nominal_row[NOMINAL_DATA_LABEL_INDEX]
    return catalog.generic_levels["NOMINAL_DATA"].note or "NOMINAL DATA"


def _releasability_tuple(value: str | tuple[str, ...] | None) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    return value


def _banner_response(
    profile: ActiveClassificationProfile,
    *,
    config: ConsoleConfig,
) -> ClassificationBannerResponse:
    caveat = " | ".join(profile.caveats) or None
    environment_name = config.classification.environment_name if config.classification else "LOCAL"
    system_name = config.classification.system_name if config.classification else "nats-sinks"
    warning_text = profile.warning
    screen_reader = _screen_reader_text(profile, environment_name=environment_name)
    return ClassificationBannerResponse(
        generated_at=_iso_now(),
        jurisdiction=profile.jurisdiction,
        framework=profile.framework,
        country_code=profile.country_code,
        country_name=profile.country_name,
        generic_level=profile.generic_level,
        local_label=profile.local_label,
        local_abbr=profile.local_abbr,
        english_label=profile.english_label,
        display_text=profile.display_text,
        short_text=profile.short_text,
        nominal_data=profile.nominal_data,
        nominal_data_label=profile.nominal_data_label,
        tlp=profile.tlp,
        handling=profile.handling,
        caveats=profile.caveats,
        releasability=profile.releasability,
        dissemination_controls=profile.dissemination_controls,
        foreground_color=profile.foreground_color,
        background_color=profile.background_color,
        border_color=profile.border_color,
        placements=profile.placements,
        screen_reader_text=screen_reader,
        source=profile.source,
        warning=profile.warning,
        label=profile.display_text,
        short_label=profile.short_text,
        caveat=caveat,
        environment_name=environment_name,
        system_name=system_name,
        warning_text=warning_text,
    )


def _screen_reader_text(profile: ActiveClassificationProfile, *, environment_name: str) -> str:
    parts = [profile.display_text, environment_name]
    if profile.nominal_data_label:
        parts.append(profile.nominal_data_label)
    if profile.tlp:
        parts.append(profile.tlp)
    if profile.warning:
        parts.append(profile.warning)
    return ". ".join(parts)


def _iso_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def safe_public_banner_dict(response: ClassificationBannerResponse) -> dict[str, Any]:
    """Render the safe public banner response without accidental extra fields."""

    rendered = response.model_dump(mode="json", by_alias=True)
    return {key: value for key, value in rendered.items() if key in SAFE_PUBLIC_BANNER_FIELDS}
