# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import json
from http import HTTPStatus
from pathlib import Path

from typer.testing import CliRunner

from nats_sinks.console.api import (
    ConsoleApiState,
    api_response_for_request,
)
from nats_sinks.console.auth import (
    ROLE_OPERATOR,
    ROLE_SECURITY_ADMIN,
    ROLE_VIEWER,
    SESSION_COOKIE_NAME,
    ConsoleAuthError,
    ConsoleAuthStore,
)
from nats_sinks.console.cli import app
from nats_sinks.console.config import CONSOLE_CONFIG_SCHEMA, ConsoleConfig

ADMIN_PASSWORD = "CorrectHorseBatteryStaple1"  # noqa: S105 - deterministic test credential.
VIEWER_PASSWORD = "ViewerPassword1234"  # noqa: S105 - deterministic test credential.
SECRET_SENTINELS = (
    "SECRET_SENTINEL_PASSWORD",
    "SECRET_SENTINEL_TOKEN",
    "SECRET_SENTINEL_PRIVATE_KEY",
    "SECRET_SENTINEL_PAYLOAD",
    "SECRET_SENTINEL_DSN",
)


def _config(tmp_path: Path, **overrides: object) -> ConsoleConfig:
    payload: dict[str, object] = {
        "schema": CONSOLE_CONFIG_SCHEMA,
        "database_path": tmp_path / "console.db",
        "login_lockout_threshold": 2,
        "login_lockout_window_seconds": 300,
        "session_timeout_minutes": 1,
    }
    payload.update(overrides)
    return ConsoleConfig.model_validate(payload)


def _store(tmp_path: Path) -> ConsoleAuthStore:
    store = ConsoleAuthStore(_config(tmp_path))
    store.initialize()
    return store


def _state(tmp_path: Path) -> tuple[ConsoleApiState, ConsoleAuthStore]:
    config = _config(tmp_path)
    store = ConsoleAuthStore(config)
    store.create_first_admin(username="admin", password=ADMIN_PASSWORD, now=10)
    return (
        ConsoleApiState(config=config, config_path=tmp_path / "console.json", auth_store=store),
        store,
    )


def _login(state: ConsoleApiState, *, username: str = "admin", password: str = ADMIN_PASSWORD):
    return api_response_for_request(
        state,
        "/api/v1/auth/login",
        method="POST",
        body=json.dumps({"username": username, "password": password}).encode("utf-8"),
    )


def _auth_headers(login_result) -> dict[str, str]:
    cookie = login_result.headers["Set-Cookie"].split(";", maxsplit=1)[0]
    return {"Cookie": cookie, "X-CSRF-Token": login_result.headers["X-CSRF-Token"]}


def test_first_admin_creation_hashes_password_and_sets_owner_only_db_permissions(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)

    user = store.create_first_admin(username="admin", password=ADMIN_PASSWORD, now=10)

    assert user.username == "admin"
    assert user.role == ROLE_SECURITY_ADMIN
    assert store.first_admin_exists() is True
    assert oct((tmp_path / "console.db").stat().st_mode & 0o777) == "0o600"
    with (tmp_path / "console.db").open("rb") as handle:
        assert ADMIN_PASSWORD.encode() not in handle.read()


def test_first_admin_creation_refuses_second_admin(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.create_first_admin(username="admin", password=ADMIN_PASSWORD, now=10)

    try:
        store.create_first_admin(username="other-admin", password=ADMIN_PASSWORD, now=11)
    except ConsoleAuthError as exc:
        assert "already exists" in str(exc)
    else:  # pragma: no cover - explicit failure path for clarity.
        raise AssertionError("second first-admin creation should fail")


def test_login_session_logout_and_audit_flow(tmp_path: Path) -> None:
    state, store = _state(tmp_path)

    login = _login(state)

    assert login.status is HTTPStatus.OK
    assert SESSION_COOKIE_NAME in login.headers["Set-Cookie"]
    assert login.payload["session"]["user"]["role"] == ROLE_SECURITY_ADMIN
    headers = _auth_headers(login)

    session = api_response_for_request(state, "/api/v1/session", headers=headers)
    assert session.status is HTTPStatus.OK
    assert session.payload["authenticated"] is True
    assert session.payload["user"]["username"] == "admin"

    logout = api_response_for_request(
        state,
        "/api/v1/auth/logout",
        method="POST",
        headers=headers,
    )
    assert logout.status is HTTPStatus.OK
    assert "Max-Age=0" in logout.headers["Set-Cookie"]

    audit_actions = [entry.action for entry in store.list_audit_entries()]
    assert "login_success" in audit_actions
    assert "logout" in audit_actions


def test_csrf_is_required_for_state_changing_endpoints(tmp_path: Path) -> None:
    state, _store_obj = _state(tmp_path)
    login = _login(state)
    cookie_only = {"Cookie": login.headers["Set-Cookie"].split(";", maxsplit=1)[0]}

    result = api_response_for_request(
        state,
        "/api/v1/auth/logout",
        method="POST",
        headers=cookie_only,
    )

    assert result.status is HTTPStatus.FORBIDDEN
    assert result.payload["error"] == "csrf_required"


def test_role_authorization_blocks_viewer_from_admin_endpoints(tmp_path: Path) -> None:
    state, store = _state(tmp_path)
    store.create_user(username="viewer", password=VIEWER_PASSWORD, role=ROLE_VIEWER, now=20)
    login = _login(state, username="viewer", password=VIEWER_PASSWORD)

    result = api_response_for_request(
        state,
        "/api/v1/audit",
        method="GET",
        headers=_auth_headers(login),
    )

    assert result.status is HTTPStatus.FORBIDDEN
    assert result.payload["error"] == "forbidden"


def test_security_admin_can_create_disable_and_list_users(tmp_path: Path) -> None:
    state, _store_obj = _state(tmp_path)
    login = _login(state)
    headers = _auth_headers(login)

    create = api_response_for_request(
        state,
        "/api/v1/admin/users",
        method="POST",
        headers=headers,
        body=json.dumps(
            {
                "username": "operator",
                "password": "OperatorPassword123",
                "role": ROLE_OPERATOR,
            }
        ).encode("utf-8"),
    )
    assert create.status is HTTPStatus.CREATED
    user_id = create.payload["user"]["id"]

    users = api_response_for_request(state, "/api/v1/admin/users", headers=headers)
    assert users.status is HTTPStatus.OK
    assert {user["username"] for user in users.payload["users"]} == {"admin", "operator"}

    disabled = api_response_for_request(
        state,
        f"/api/v1/admin/users/{user_id}/disable",
        method="POST",
        headers=headers,
    )
    assert disabled.status is HTTPStatus.OK


def test_login_failures_lock_out_temporarily_and_do_not_echo_password(
    tmp_path: Path,
) -> None:
    state, store = _state(tmp_path)

    first = _login(state, password="wrong-password")  # noqa: S106 - test credential.
    second = _login(state, password="wrong-password")  # noqa: S106 - test credential.
    third = _login(state, password=ADMIN_PASSWORD)

    assert first.status is HTTPStatus.UNAUTHORIZED
    assert second.status is HTTPStatus.UNAUTHORIZED
    assert third.status is HTTPStatus.UNAUTHORIZED
    serialized = json.dumps(
        {
            "responses": [first.payload, second.payload, third.payload],
            "audit": [entry.detail for entry in store.list_audit_entries()],
        },
        sort_keys=True,
    )
    assert "wrong-password" not in serialized
    assert ADMIN_PASSWORD not in serialized


def test_lock_unlock_and_password_change_are_audited(tmp_path: Path) -> None:
    state, store = _state(tmp_path)
    login = _login(state)
    headers = _auth_headers(login)

    locked = api_response_for_request(state, "/api/v1/auth/lock", method="POST", headers=headers)
    assert locked.status is HTTPStatus.OK

    unlock = api_response_for_request(
        state,
        "/api/v1/auth/unlock",
        method="POST",
        headers=headers,
        body=json.dumps({"password": ADMIN_PASSWORD}).encode("utf-8"),
    )
    assert unlock.status is HTTPStatus.OK

    changed = api_response_for_request(
        state,
        "/api/v1/auth/change-password",
        method="POST",
        headers=headers,
        body=json.dumps(
            {
                "current_password": ADMIN_PASSWORD,
                "new_password": "NewAdminPassword123",
            }
        ).encode("utf-8"),
    )
    assert changed.status is HTTPStatus.OK

    actions = [entry.action for entry in store.list_audit_entries()]
    assert "session_locked" in actions
    assert "session_unlocked" in actions
    assert "password_changed" in actions


def test_expired_session_is_rejected_and_audited(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.create_first_admin(username="admin", password=ADMIN_PASSWORD, now=10)
    session = store.login(username="admin", password=ADMIN_PASSWORD, now=20)

    expired = store.session_for_id(session.session_id, now=90)

    assert expired is None
    assert "session_expired" in [entry.action for entry in store.list_audit_entries()]


def test_secret_sentinels_do_not_appear_in_api_or_audit_output(tmp_path: Path) -> None:
    state, store = _state(tmp_path)
    sentinel_password = "SECRET_SENTINEL_PASSWORD"  # noqa: S105 - sentinel leak fixture.
    store.create_user(
        username="sentinel-user",
        password=f"{sentinel_password}123",
        role=ROLE_OPERATOR,
        now=20,
    )
    login = _login(state)
    headers = _auth_headers(login)

    users = api_response_for_request(state, "/api/v1/admin/users", headers=headers)
    audit = api_response_for_request(state, "/api/v1/audit", headers=headers)

    rendered = json.dumps({"users": users.payload, "audit": audit.payload}, sort_keys=True)
    for sentinel in SECRET_SENTINELS:
        assert sentinel not in rendered


def test_create_admin_cli_uses_password_env_without_printing_secret(
    tmp_path: Path,
    monkeypatch,
) -> None:
    path = tmp_path / "console.json"
    password_env = "NATS_SINKS_TEST_ADMIN_PASSWORD"  # noqa: S105 - env var name.
    password = "CliAdminPassword123"  # noqa: S105 - deterministic test credential.
    path.write_text(
        json.dumps(
            {
                "schema": CONSOLE_CONFIG_SCHEMA,
                "database_path": str(tmp_path / "console.db"),
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv(password_env, password)

    result = CliRunner().invoke(
        app,
        [
            "user",
            "create-admin",
            "--config",
            str(path),
            "--username",
            "admin",
            "--password-env",
            password_env,
        ],
    )

    assert result.exit_code == 0, result.output
    assert "Created local console Security/Admin user: admin" in result.output
    assert password not in result.output
