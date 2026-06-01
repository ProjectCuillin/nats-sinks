# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""CLI entry point for the optional local admin console."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from nats_sinks import __version__
from nats_sinks.console.api import serve_console_api
from nats_sinks.console.config import ConsoleConfig, load_console_config
from nats_sinks.core.errors import ConfigurationError

app = typer.Typer(help="Run the optional local nats-sinks admin console.")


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
) -> None:
    """Serve the read-only local admin console API."""

    loaded = _load_or_exit(config)
    if not loaded.enabled:
        typer.echo("Console config error: console is disabled in configuration.", err=True)
        raise typer.Exit(2)
    typer.echo(f"Serving nats-sinks console API on http://{loaded.bind_host}:{loaded.port}")
    serve_console_api(loaded, config_path=config)
