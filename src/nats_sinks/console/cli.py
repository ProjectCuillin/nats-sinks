# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""CLI entry point for the optional local admin console."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated

import typer

from nats_sinks import __version__
from nats_sinks.console.api import serve_console_api
from nats_sinks.console.auth import ConsoleAuthError, ConsoleAuthStore
from nats_sinks.console.classification import apply_classification_cli_overrides
from nats_sinks.console.config import (
    ClassificationSelectionConfig,
    ConsoleConfig,
    load_console_config,
)
from nats_sinks.core.errors import ConfigurationError

app = typer.Typer(help="Run the optional local nats-sinks admin console.")
user_app = typer.Typer(help="Manage local console users.")
app.add_typer(user_app, name="user")


def _version_callback(value: bool) -> None:
    """Print the package version before command validation when requested."""

    if value:
        typer.echo(__version__)
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=_version_callback,
            help="Show version and exit.",
            is_eager=True,
        ),
    ] = False,
) -> None:
    """Operate the optional local admin console without touching delivery semantics."""
    _ = version


def _load_or_exit(config: Path) -> ConsoleConfig:
    try:
        return load_console_config(config)
    except ConfigurationError as exc:
        typer.echo(f"Console config error: {exc}", err=True)
        raise typer.Exit(2) from exc


@app.command("check-config")
def check_config(
    config: Annotated[
        Path,
        typer.Option(
            "--config",
            "-c",
            exists=True,
            file_okay=True,
            dir_okay=False,
            readable=True,
            resolve_path=True,
            help="Console JSON configuration file.",
        ),
    ],
) -> None:
    """Validate a local admin console configuration file."""

    loaded = _load_or_exit(config)
    typer.echo(
        "Console config OK: "
        f"schema={loaded.schema_name} enabled={str(loaded.enabled).lower()} "
        f"bind={loaded.bind_host}:{loaded.port}"
    )


@app.command()
def serve(
    config: Annotated[
        Path,
        typer.Option(
            "--config",
            "-c",
            exists=True,
            file_okay=True,
            dir_okay=False,
            readable=True,
            resolve_path=True,
            help="Console JSON configuration file.",
        ),
    ],
    classification_framework: Annotated[
        str | None,
        typer.Option(
            "--classification-framework",
            help="Classification framework: country, NATO, EU, or CUSTOM.",
        ),
    ] = None,
    classification_country: Annotated[
        str | None,
        typer.Option("--classification-country", help="Country code for country framework."),
    ] = None,
    classification_generic: Annotated[
        str | None,
        typer.Option("--classification-generic", help="Normalized generic classification level."),
    ] = None,
    classification_local_label: Annotated[
        str | None,
        typer.Option("--classification-local-label", help="Local classification label override."),
    ] = None,
    classification_display_text: Annotated[
        str | None,
        typer.Option("--classification-display-text", help="Banner display text override."),
    ] = None,
    classification_nominal_data: Annotated[
        bool | None,
        typer.Option(
            "--classification-nominal-data/--no-classification-nominal-data",
            help="Show or hide the nominal/personal-data overlay.",
        ),
    ] = None,
    classification_tlp: Annotated[
        str | None,
        typer.Option("--classification-tlp", help="TLP overlay label."),
    ] = None,
    classification_handling: Annotated[
        list[str] | None,
        typer.Option("--classification-handling", help="Handling or caveat text to display."),
    ] = None,
    classification_rel_to: Annotated[
        str | None,
        typer.Option("--classification-rel-to", help="Comma-separated releasability values."),
    ] = None,
    classification_placement: Annotated[
        list[str] | None,
        typer.Option("--classification-placement", help="Banner placement, repeatable."),
    ] = None,
    classification_bg: Annotated[
        str | None,
        typer.Option("--classification-bg", help="Approved banner background color override."),
    ] = None,
    classification_fg: Annotated[
        str | None,
        typer.Option("--classification-fg", help="Approved banner foreground color override."),
    ] = None,
    classification_border: Annotated[
        str | None,
        typer.Option("--classification-border", help="Approved banner border color override."),
    ] = None,
    classification_catalog_path: Annotated[
        Path | None,
        typer.Option(
            "--classification-catalog-path",
            exists=True,
            file_okay=True,
            dir_okay=False,
            readable=True,
            resolve_path=True,
            help="Override packaged classification catalog JSON path.",
        ),
    ] = None,
) -> None:
    """Serve the read-only local admin console API."""

    loaded = _load_or_exit(config)
    loaded = apply_classification_cli_overrides(
        loaded,
        _classification_overrides_from_cli(
            framework=classification_framework,
            country=classification_country,
            generic=classification_generic,
            local_label=classification_local_label,
            display_text=classification_display_text,
            nominal_data=classification_nominal_data,
            tlp=classification_tlp,
            handling=classification_handling,
            rel_to=classification_rel_to,
            placements=classification_placement,
            bg=classification_bg,
            fg=classification_fg,
            border=classification_border,
            catalog_path=classification_catalog_path,
        ),
    )
    if not loaded.enabled:
        typer.echo("Console config error: console is disabled in configuration.", err=True)
        raise typer.Exit(2)
    typer.echo(f"Serving nats-sinks console API on http://{loaded.bind_host}:{loaded.port}")
    serve_console_api(loaded, config_path=config)


@user_app.command("create-admin")
def create_admin(
    config: Annotated[
        Path,
        typer.Option(
            "--config",
            "-c",
            exists=True,
            file_okay=True,
            dir_okay=False,
            readable=True,
            resolve_path=True,
            help="Console JSON configuration file.",
        ),
    ],
    username: Annotated[
        str,
        typer.Option("--username", help="Initial local Security/Admin username."),
    ],
    password_env: Annotated[
        str | None,
        typer.Option(
            "--password-env",
            help="Environment variable containing the initial password.",
        ),
    ] = None,
) -> None:
    """Create the first local Security/Admin account."""

    loaded = _load_or_exit(config)
    password = _password_from_env_or_prompt(password_env)
    store = ConsoleAuthStore(loaded)
    try:
        user = store.create_first_admin(username=username, password=password)
    except (ConsoleAuthError, ConfigurationError) as exc:
        typer.echo(f"Console user error: {exc}", err=True)
        raise typer.Exit(2) from exc
    typer.echo(f"Created local console Security/Admin user: {user.username}")


def _password_from_env_or_prompt(password_env: str | None) -> str:
    if password_env is not None:
        value = os.environ.get(password_env)
        if value is None:
            raise typer.BadParameter("password environment variable is not set")
        return value
    password = typer.prompt("Password", hide_input=True, confirmation_prompt=True)
    return str(password)


def _classification_overrides_from_cli(
    *,
    framework: str | None,
    country: str | None,
    generic: str | None,
    local_label: str | None,
    display_text: str | None,
    nominal_data: bool | None,
    tlp: str | None,
    handling: list[str] | None,
    rel_to: str | None,
    placements: list[str] | None,
    bg: str | None,
    fg: str | None,
    border: str | None,
    catalog_path: Path | None,
) -> ClassificationSelectionConfig | None:
    raw: dict[str, object] = {
        "framework": framework,
        "country_code": country,
        "generic_level": generic,
        "local_label": local_label,
        "display_text_override": display_text,
        "tlp": tlp,
        "handling": tuple(handling or ()),
        "releasability": rel_to,
        "placements": tuple(placements or ()),
        "background_color_override": bg,
        "foreground_color_override": fg,
        "border_color_override": border,
        "catalog_path": catalog_path,
    }
    if nominal_data is not None:
        raw["nominal_data"] = nominal_data
    compact = {key: value for key, value in raw.items() if value not in (None, (), "")}
    if not compact:
        return None
    return ClassificationSelectionConfig.model_validate(compact)
