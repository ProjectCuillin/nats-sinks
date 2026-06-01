# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""Local authentication and audit store for the optional admin console."""

from __future__ import annotations

import hmac
import os
import secrets
import sqlite3
import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from nats_sinks.console.config import ConsoleConfig
from nats_sinks.core.errors import ConfigurationError

CONSOLE_AUTH_SCHEMA = "nats_sinks.console.auth.v1"
ROLE_VIEWER = "viewer"
ROLE_OPERATOR = "operator"
ROLE_SECURITY_ADMIN = "security_admin"
ConsoleRole = Literal["viewer", "operator", "security_admin"]
ROLE_ORDER: dict[str, int] = {
    ROLE_VIEWER: 10,
    ROLE_OPERATOR: 20,
    ROLE_SECURITY_ADMIN: 30,
}
SESSION_COOKIE_NAME = "nats_sinks_console_session"
MIN_PASSWORD_LENGTH = 12
MAX_USERNAME_LENGTH = 64
MAX_AUDIT_DETAIL_LENGTH = 512
COOKIE_TOKEN_BYTES = 32
ASCII_SPACE = 32
ASCII_MIN_PRINTABLE = 33
ASCII_DELETE = 127


class ConsoleAuthError(RuntimeError):
    """Raised when a local console authentication action cannot continue."""


@dataclass(frozen=True)
class ConsoleUser:
    """Sanitized local console user record."""

    user_id: int
    username: str
    role: ConsoleRole
    enabled: bool


@dataclass(frozen=True)
class ConsoleSession:
    """Authenticated local console session."""

    session_id: str
    csrf_token: str
    user: ConsoleUser
    expires_at: float
    locked: bool


@dataclass(frozen=True)
class ConsoleAuditEntry:
    """Sanitized audit entry from the local console store."""

    entry_id: int
    event_time: float
    action: str
    username: str | None
    user_id: int | None
    success: bool
    detail: str | None


def validate_username(username: str) -> str:
    """Validate a local console username without accepting ambiguous text."""

    rendered = username.strip()
    if not rendered or len(rendered) > MAX_USERNAME_LENGTH:
        raise ConsoleAuthError("username must be non-empty and bounded")
    if any(ord(char) < ASCII_MIN_PRINTABLE or ord(char) == ASCII_DELETE for char in rendered):
        raise ConsoleAuthError("username must not contain whitespace or control characters")
    return rendered


def validate_role(role: str) -> ConsoleRole:
    """Validate a local console role name."""

    if role not in ROLE_ORDER:
        raise ConsoleAuthError("unsupported local console role")
    return role  # type: ignore[return-value]


def validate_password(password: str) -> str:
    """Validate a local console password before hashing."""

    if len(password) < MIN_PASSWORD_LENGTH:
        raise ConsoleAuthError("password must be at least 12 characters")
    if any(ord(char) < ASCII_SPACE or ord(char) == ASCII_DELETE for char in password):
        raise ConsoleAuthError("password must not contain control characters")
    return password


def hash_password(password: str) -> str:
    """Hash a local console password using Argon2id."""

    validate_password(password)
    try:
        from argon2 import PasswordHasher  # noqa: PLC0415
        from argon2.low_level import Type  # noqa: PLC0415
    except ImportError as exc:  # pragma: no cover - dependency is present in tests.
        raise ConfigurationError(
            "Install nats-sinks[console] to enable console authentication."
        ) from exc
    return PasswordHasher(type=Type.ID).hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Verify a local console password without exposing mismatch details."""

    try:
        from argon2 import PasswordHasher  # noqa: PLC0415
        from argon2.exceptions import (  # noqa: PLC0415
            InvalidHash,
            VerificationError,
            VerifyMismatchError,
        )
    except ImportError as exc:  # pragma: no cover - dependency is present in tests.
        raise ConfigurationError(
            "Install nats-sinks[console] to enable console authentication."
        ) from exc
    try:
        return bool(PasswordHasher().verify(password_hash, password))
    except (InvalidHash, VerificationError, VerifyMismatchError):
        return False


def role_at_least(actual: str, required: str) -> bool:
    """Return whether one role includes another role's local console permissions."""

    return ROLE_ORDER.get(actual, 0) >= ROLE_ORDER[required]


class ConsoleAuthStore:
    """SQLite-backed local users, sessions, and audit store."""

    def __init__(self, config: ConsoleConfig) -> None:
        self.config = config
        self.database_path = config.database_path

    def initialize(self) -> None:
        """Create the local console database schema if needed."""

        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(
                """
                create table if not exists users (
                    id integer primary key autoincrement,
                    username text not null unique,
                    password_hash text not null,
                    role text not null,
                    enabled integer not null default 1,
                    created_at real not null,
                    password_changed_at real not null
                );
                create table if not exists sessions (
                    session_id text primary key,
                    csrf_token text not null,
                    user_id integer not null references users(id),
                    created_at real not null,
                    expires_at real not null,
                    last_seen_at real not null,
                    locked integer not null default 0,
                    logged_out_at real
                );
                create table if not exists login_failures (
                    username text not null,
                    failed_at real not null
                );
                create table if not exists audit (
                    id integer primary key autoincrement,
                    event_time real not null,
                    action text not null,
                    username text,
                    user_id integer,
                    success integer not null,
                    detail text
                );
                create index if not exists idx_audit_event_time on audit(event_time);
                create index if not exists idx_login_failures_username
                    on login_failures(username, failed_at);
                """
            )
        self._harden_database_permissions()

    def first_admin_exists(self) -> bool:
        """Return whether any local console user already exists."""

        with self._connect() as connection:
            row = connection.execute("select count(*) from users").fetchone()
        return bool(row and int(row[0]) > 0)

    def create_first_admin(
        self,
        *,
        username: str,
        password: str,
        now: float | None = None,
    ) -> ConsoleUser:
        """Create the initial Security/Admin account if no users exist."""

        self.initialize()
        if self.first_admin_exists():
            raise ConsoleAuthError("first admin already exists")
        return self.create_user(
            username=username,
            password=password,
            role=ROLE_SECURITY_ADMIN,
            now=now,
            audit_action="user_create_first_admin",
        )

    def create_user(
        self,
        *,
        username: str,
        password: str,
        role: str,
        now: float | None = None,
        audit_action: str = "user_created",
    ) -> ConsoleUser:
        """Create a sanitized local console user."""

        self.initialize()
        created_at = self._now(now)
        safe_username = validate_username(username)
        safe_role = validate_role(role)
        password_hash = hash_password(password)
        with self._connect() as connection:
            cursor = connection.execute(
                """
                insert into users (
                    username,
                    password_hash,
                    role,
                    enabled,
                    created_at,
                    password_changed_at
                )
                values (?, ?, ?, 1, ?, ?)
                """,
                (safe_username, password_hash, safe_role, created_at, created_at),
            )
            if cursor.lastrowid is None:
                raise ConsoleAuthError("local console user creation failed")
            user = ConsoleUser(
                user_id=int(cursor.lastrowid),
                username=safe_username,
                role=safe_role,
                enabled=True,
            )
            self._audit(
                connection,
                action=audit_action,
                username=safe_username,
                user_id=user.user_id,
                success=True,
                detail="local console user created",
                now=created_at,
            )
        return user

    def login(self, *, username: str, password: str, now: float | None = None) -> ConsoleSession:
        """Authenticate a user and create a short-lived local session."""

        self.initialize()
        timestamp = self._now(now)
        safe_username = validate_username(username)
        with self._connect() as connection:
            self._prune_login_failures(connection, now=timestamp)
            if self._failure_count(connection, safe_username, now=timestamp) >= (
                self.config.login_lockout_threshold
            ):
                self._record_login_failure(
                    connection,
                    username=safe_username,
                    now=timestamp,
                    detail="lockout threshold reached",
                )
                connection.commit()
                raise ConsoleAuthError("login temporarily locked")
            user_row = connection.execute(
                "select id, username, password_hash, role, enabled from users where username = ?",
                (safe_username,),
            ).fetchone()
            if user_row is None or not bool(int(user_row["enabled"])):
                self._record_login_failure(
                    connection,
                    username=safe_username,
                    now=timestamp,
                    detail="invalid credentials",
                )
                connection.commit()
                raise ConsoleAuthError("invalid credentials")
            if not verify_password(str(user_row["password_hash"]), password):
                self._record_login_failure(
                    connection,
                    username=safe_username,
                    now=timestamp,
                    detail="invalid credentials",
                )
                connection.commit()
                raise ConsoleAuthError("invalid credentials")

            connection.execute("delete from login_failures where username = ?", (safe_username,))
            session = self._create_session_from_row(connection, user_row, now=timestamp)
            self._audit(
                connection,
                action="login_success",
                username=safe_username,
                user_id=session.user.user_id,
                success=True,
                detail="local console login succeeded",
                now=timestamp,
            )
            return session

    def session_for_id(
        self,
        session_id: str,
        *,
        now: float | None = None,
        allow_locked: bool = True,
    ) -> ConsoleSession | None:
        """Return the active session for a cookie value, if one exists."""

        if not session_id:
            return None
        timestamp = self._now(now)
        with self._connect() as connection:
            row = connection.execute(
                """
                select s.session_id, s.csrf_token, s.expires_at, s.locked,
                       u.id as user_id, u.username, u.role, u.enabled
                from sessions s
                join users u on u.id = s.user_id
                where s.session_id = ? and s.logged_out_at is null
                """,
                (session_id,),
            ).fetchone()
            if row is None:
                return None
            if float(row["expires_at"]) <= timestamp or not bool(int(row["enabled"])):
                connection.execute(
                    "update sessions set logged_out_at = ? where session_id = ?",
                    (timestamp, session_id),
                )
                self._audit(
                    connection,
                    action="session_expired",
                    username=str(row["username"]),
                    user_id=int(row["user_id"]),
                    success=True,
                    detail="local console session expired",
                    now=timestamp,
                )
                return None
            if bool(int(row["locked"])) and not allow_locked:
                return None
            connection.execute(
                "update sessions set last_seen_at = ? where session_id = ?",
                (timestamp, session_id),
            )
            return self._session_from_joined_row(row)

    def logout(self, session_id: str, *, now: float | None = None) -> bool:
        """Log out one active local session."""

        timestamp = self._now(now)
        session = self.session_for_id(session_id, now=timestamp)
        if session is None:
            return False
        with self._connect() as connection:
            connection.execute(
                "update sessions set logged_out_at = ? where session_id = ?",
                (timestamp, session_id),
            )
            self._audit(
                connection,
                action="logout",
                username=session.user.username,
                user_id=session.user.user_id,
                success=True,
                detail="local console logout",
                now=timestamp,
            )
        return True

    def lock_session(self, session_id: str, *, now: float | None = None) -> bool:
        """Lock one active local session."""

        timestamp = self._now(now)
        session = self.session_for_id(session_id, now=timestamp)
        if session is None:
            return False
        with self._connect() as connection:
            connection.execute("update sessions set locked = 1 where session_id = ?", (session_id,))
            self._audit(
                connection,
                action="session_locked",
                username=session.user.username,
                user_id=session.user.user_id,
                success=True,
                detail="local console session locked",
                now=timestamp,
            )
        return True

    def unlock_session(
        self,
        session_id: str,
        *,
        password: str,
        now: float | None = None,
    ) -> ConsoleSession:
        """Unlock one active local session after password verification."""

        timestamp = self._now(now)
        session = self.session_for_id(session_id, now=timestamp, allow_locked=True)
        if session is None:
            raise ConsoleAuthError("invalid session")
        with self._connect() as connection:
            row = connection.execute(
                "select password_hash from users where id = ? and enabled = 1",
                (session.user.user_id,),
            ).fetchone()
            if row is None or not verify_password(str(row["password_hash"]), password):
                self._audit(
                    connection,
                    action="session_unlock_failed",
                    username=session.user.username,
                    user_id=session.user.user_id,
                    success=False,
                    detail="invalid credentials",
                    now=timestamp,
                )
                raise ConsoleAuthError("invalid credentials")
            connection.execute("update sessions set locked = 0 where session_id = ?", (session_id,))
            self._audit(
                connection,
                action="session_unlocked",
                username=session.user.username,
                user_id=session.user.user_id,
                success=True,
                detail="local console session unlocked",
                now=timestamp,
            )
        unlocked = self.session_for_id(session_id, now=timestamp)
        if unlocked is None:
            raise ConsoleAuthError("invalid session")
        return unlocked

    def change_password(
        self,
        session_id: str,
        *,
        current_password: str,
        new_password: str,
        now: float | None = None,
    ) -> None:
        """Change the current user's password after verifying the old password."""

        timestamp = self._now(now)
        session = self.session_for_id(session_id, now=timestamp, allow_locked=False)
        if session is None:
            raise ConsoleAuthError("invalid session")
        with self._connect() as connection:
            row = connection.execute(
                "select password_hash from users where id = ? and enabled = 1",
                (session.user.user_id,),
            ).fetchone()
            if row is None or not verify_password(str(row["password_hash"]), current_password):
                self._audit(
                    connection,
                    action="password_change_failed",
                    username=session.user.username,
                    user_id=session.user.user_id,
                    success=False,
                    detail="invalid credentials",
                    now=timestamp,
                )
                raise ConsoleAuthError("invalid credentials")
            connection.execute(
                "update users set password_hash = ?, password_changed_at = ? where id = ?",
                (hash_password(new_password), timestamp, session.user.user_id),
            )
            self._audit(
                connection,
                action="password_changed",
                username=session.user.username,
                user_id=session.user.user_id,
                success=True,
                detail="local console password changed",
                now=timestamp,
            )

    def disable_user(
        self,
        user_id: int,
        *,
        actor: ConsoleSession,
        now: float | None = None,
    ) -> None:
        """Disable a local console user and invalidate their sessions."""

        timestamp = self._now(now)
        with self._connect() as connection:
            row = connection.execute(
                "select username from users where id = ?",
                (user_id,),
            ).fetchone()
            if row is None:
                raise ConsoleAuthError("unknown user")
            connection.execute("update users set enabled = 0 where id = ?", (user_id,))
            connection.execute(
                "update sessions set logged_out_at = ? where user_id = ? and logged_out_at is null",
                (timestamp, user_id),
            )
            self._audit(
                connection,
                action="user_disabled",
                username=str(row["username"]),
                user_id=user_id,
                success=True,
                detail=f"disabled by {actor.user.username}",
                now=timestamp,
            )

    def list_users(self) -> tuple[ConsoleUser, ...]:
        """Return sanitized local console users."""

        with self._connect() as connection:
            rows = connection.execute(
                "select id, username, role, enabled from users order by username asc"
            ).fetchall()
        return tuple(self._user_from_row(row) for row in rows)

    def list_audit_entries(self, *, limit: int = 100) -> tuple[ConsoleAuditEntry, ...]:
        """Return recent sanitized audit entries."""

        bounded_limit = min(max(limit, 1), 500)
        with self._connect() as connection:
            rows = connection.execute(
                """
                select id, event_time, action, username, user_id, success, detail
                from audit
                order by id desc
                limit ?
                """,
                (bounded_limit,),
            ).fetchall()
        return tuple(
            ConsoleAuditEntry(
                entry_id=int(row["id"]),
                event_time=float(row["event_time"]),
                action=str(row["action"]),
                username=str(row["username"]) if row["username"] is not None else None,
                user_id=int(row["user_id"]) if row["user_id"] is not None else None,
                success=bool(int(row["success"])),
                detail=str(row["detail"]) if row["detail"] is not None else None,
            )
            for row in rows
        )

    def record_audit_event(
        self,
        *,
        session: ConsoleSession,
        action: str,
        detail: str | None,
        success: bool = True,
        now: float | None = None,
    ) -> None:
        """Record a sanitized audit event for console-local UI actions."""

        timestamp = self._now(now)
        with self._connect() as connection:
            self._audit(
                connection,
                action=action,
                username=session.user.username,
                user_id=session.user.user_id,
                success=success,
                detail=detail,
                now=timestamp,
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _harden_database_permissions(self) -> None:
        if os.name == "posix" and self.database_path.exists():
            self.database_path.chmod(0o600)

    def _now(self, now: float | None) -> float:
        return float(time.time() if now is None else now)

    def _record_login_failure(
        self,
        connection: sqlite3.Connection,
        *,
        username: str,
        now: float,
        detail: str,
    ) -> None:
        connection.execute(
            "insert into login_failures (username, failed_at) values (?, ?)",
            (username, now),
        )
        self._audit(
            connection,
            action="login_failure",
            username=username,
            user_id=None,
            success=False,
            detail=detail,
            now=now,
        )

    def _prune_login_failures(self, connection: sqlite3.Connection, *, now: float) -> None:
        cutoff = now - self.config.login_lockout_window_seconds
        connection.execute("delete from login_failures where failed_at < ?", (cutoff,))

    def _failure_count(self, connection: sqlite3.Connection, username: str, *, now: float) -> int:
        cutoff = now - self.config.login_lockout_window_seconds
        row = connection.execute(
            "select count(*) from login_failures where username = ? and failed_at >= ?",
            (username, cutoff),
        ).fetchone()
        return int(row[0]) if row is not None else 0

    def _create_session_from_row(
        self,
        connection: sqlite3.Connection,
        row: sqlite3.Row,
        *,
        now: float,
    ) -> ConsoleSession:
        session_id = secrets.token_urlsafe(COOKIE_TOKEN_BYTES)
        csrf_token = secrets.token_urlsafe(COOKIE_TOKEN_BYTES)
        expires_at = now + (self.config.session_timeout_minutes * 60)
        user = self._user_from_row(row)
        connection.execute(
            """
            insert into sessions (
                session_id,
                csrf_token,
                user_id,
                created_at,
                expires_at,
                last_seen_at
            )
            values (?, ?, ?, ?, ?, ?)
            """,
            (session_id, csrf_token, user.user_id, now, expires_at, now),
        )
        return ConsoleSession(
            session_id=session_id,
            csrf_token=csrf_token,
            user=user,
            expires_at=expires_at,
            locked=False,
        )

    def _session_from_joined_row(self, row: sqlite3.Row) -> ConsoleSession:
        return ConsoleSession(
            session_id=str(row["session_id"]),
            csrf_token=str(row["csrf_token"]),
            user=ConsoleUser(
                user_id=int(row["user_id"]),
                username=str(row["username"]),
                role=validate_role(str(row["role"])),
                enabled=bool(int(row["enabled"])),
            ),
            expires_at=float(row["expires_at"]),
            locked=bool(int(row["locked"])),
        )

    def _user_from_row(self, row: sqlite3.Row) -> ConsoleUser:
        return ConsoleUser(
            user_id=int(row["id"]),
            username=str(row["username"]),
            role=validate_role(str(row["role"])),
            enabled=bool(int(row["enabled"])),
        )

    def _audit(
        self,
        connection: sqlite3.Connection,
        *,
        action: str,
        username: str | None,
        user_id: int | None,
        success: bool,
        detail: str | None,
        now: float,
    ) -> None:
        safe_detail = _bounded_detail(detail)
        connection.execute(
            """
            insert into audit (event_time, action, username, user_id, success, detail)
            values (?, ?, ?, ?, ?, ?)
            """,
            (now, action, username, user_id, 1 if success else 0, safe_detail),
        )


def _bounded_detail(detail: str | None) -> str | None:
    if detail is None:
        return None
    rendered = "".join(
        " " if ord(char) < ASCII_SPACE or ord(char) == ASCII_DELETE else char for char in detail
    )
    if len(rendered) > MAX_AUDIT_DETAIL_LENGTH:
        return rendered[:MAX_AUDIT_DETAIL_LENGTH]
    return rendered


def session_public_dict(session: ConsoleSession) -> dict[str, object]:
    """Render a session without cookie or password material."""

    return {
        "schema": CONSOLE_AUTH_SCHEMA,
        "authenticated": True,
        "locked": session.locked,
        "expires_at_epoch": int(session.expires_at),
        "user": user_public_dict(session.user),
    }


def user_public_dict(user: ConsoleUser) -> dict[str, object]:
    """Render a local console user without password hash material."""

    return {
        "id": user.user_id,
        "username": user.username,
        "role": user.role,
        "enabled": user.enabled,
    }


def audit_public_dict(entries: Iterable[ConsoleAuditEntry]) -> dict[str, object]:
    """Render sanitized audit entries for Security/Admin review."""

    return {
        "schema": "nats_sinks.console.audit.v1",
        "entries": [
            {
                "id": entry.entry_id,
                "event_time_epoch": int(entry.event_time),
                "action": entry.action,
                "username": entry.username,
                "user_id": entry.user_id,
                "success": entry.success,
                "detail": entry.detail,
            }
            for entry in entries
        ],
    }


def constant_time_token_match(actual: str | None, expected: str) -> bool:
    """Compare CSRF tokens without leaking mismatch position."""

    return actual is not None and hmac.compare_digest(actual, expected)
