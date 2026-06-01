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
from nats_sinks.console.config import ConsoleConfig, load_console_config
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
) -> None:
    """Serve the read-only local admin console API."""

    loaded = _load_or_exit(config)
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
