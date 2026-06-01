#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
"""Run opt-in Oracle Database container compatibility checks.

The matrix runner is a local release-validation helper. It never runs from the
normal unit-test path and it does not pull or start heavy Oracle Database images
unless a maintainer explicitly selects matrix entries.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import string
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MATRIX_FILE = REPO_ROOT / "examples" / "oracle-database-version-matrix" / "matrix.json"
DEFAULT_EVIDENCE_FILE = (
    REPO_ROOT / ".local" / "oracle-db-version-matrix" / "oracle-db-version-matrix-report.json"
)
MATRIX_SCHEMA = "nats_sinks.oracle_db_version_matrix.v1"
IMAGE_REFS_SCHEMA = "nats_sinks.oracle_db_version_matrix.image_refs.v1"
DEFAULT_TIMEOUT_SECONDS = 900.0
MIN_TIMEOUT_SECONDS = 60.0
MAX_TIMEOUT_SECONDS = 3600.0
CONTAINER_NAME_PREFIX = "nats-sinks-oracle-matrix"
PASSWORD_ALPHABET = string.ascii_letters + string.digits + "_#"
MATRIX_ADMIN_PASSWORD_ENV_NAME = "_".join(
    ("NATS", "SINKS", "MATRIX", "ORACLE", "ADMIN", "PASSWORD")
)
MATRIX_RUNTIME_PASSWORD_ENV_NAME = "_".join(
    ("NATS", "SINKS", "MATRIX", "ORACLE", "RUNTIME", "PASSWORD")
)
MATRIX_BOOTSTRAP_DSN_ENV_NAME = "_".join(("NATS", "SINKS", "MATRIX", "BOOTSTRAP", "DSN"))
MATRIX_RUNTIME_USER_ENV_NAME = "_".join(("NATS", "SINKS", "MATRIX", "RUNTIME", "USER"))
IMAGE_ALLOWED_CHARS = set(string.ascii_letters + string.digits + "._-:/@")
READINESS_POLL_SECONDS = 5.0
READINESS_READY = "ready"
READINESS_PENDING = "pending"
READINESS_TIMEOUT = "timeout"
READINESS_SETUP_FAILED = "setup_failed"
CONTAINER_SETUP_FAILURE_PATTERNS = ("DATABASE SETUP WAS NOT SUCCESSFUL",)
MAX_STRING_LIST_ITEMS = 16
TCP_PORT_MAX = 65535
MAX_MATRIX_ENTRIES = 64
MAX_IMAGE_REF_LENGTH = 240
MIN_PASSWORD_LENGTH = 16
MAX_PASSWORD_LENGTH = 64
MATRIX_SELECTOR_ALL = "all"
MATRIX_SELECTOR_AVAILABLE = "available"
MATRIX_SELECTOR_CONFIGURED = "configured"
MATRIX_SELECTOR_RUNNABLE = "runnable"
MATRIX_SELECTORS = {
    MATRIX_SELECTOR_ALL,
    MATRIX_SELECTOR_AVAILABLE,
    MATRIX_SELECTOR_CONFIGURED,
    MATRIX_SELECTOR_RUNNABLE,
}
BOOTSTRAP_RUNTIME_USER_SCRIPT = """
import os
import re
import sys

import oracledb

user = os.environ["NATS_SINKS_MATRIX_RUNTIME_USER"]
dsn = os.environ["NATS_SINKS_MATRIX_BOOTSTRAP_DSN"]
admin_password = os.environ["NATS_SINKS_MATRIX_ORACLE_ADMIN_PASSWORD"]
runtime_password = os.environ["NATS_SINKS_MATRIX_ORACLE_RUNTIME_PASSWORD"]

if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,29}", user):
    raise SystemExit("invalid generated runtime user")

with oracledb.connect(user="system", password=admin_password, dsn=dsn) as connection:
    with connection.cursor() as cursor:
        cursor.execute(
            f'create user {user} identified by "{runtime_password}" quota unlimited on users'
        )
        cursor.execute(f"grant create session, create table to {user}")
    connection.commit()
"""


class OracleDatabaseMatrixError(RuntimeError):
    """Raised when the matrix request is invalid or a selected step fails."""


@dataclass(frozen=True)
class MatrixEntry:
    """One Oracle Database version or container path in the compatibility matrix."""

    entry_id: str
    display_name: str
    oracle_version: str
    source_type: str
    support_status: str
    container_mode: str
    image_ref: str | None
    image_platform: str | None
    image_ref_hint: str | None
    service_name: str | None
    container_port: int
    readiness_patterns: tuple[str, ...]
    notes: tuple[str, ...]
    blocking_reason: str | None


@dataclass(frozen=True)
class MatrixRunOptions:
    """Bounded runtime options for selected matrix entries."""

    timeout_seconds: float
    preserve_containers: bool
    preserve_pulled_images: bool
    allow_pull: bool
    fresh_pull: bool = False
    dry_run: bool = False
    with_disconnected_replay: bool = False
    require_tested: bool = False


def _expect_string(value: object, *, field: str, entry_id: str | None = None) -> str:
    if not isinstance(value, str) or not value.strip():
        suffix = f" for {entry_id!r}" if entry_id else ""
        raise OracleDatabaseMatrixError(f"{field}{suffix} must be a non-empty string.")
    return value.strip()


def _optional_string(value: object, *, field: str, entry_id: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise OracleDatabaseMatrixError(f"{field} for {entry_id!r} must be null or a string.")
    return value.strip()


def _string_tuple(value: object, *, field: str, entry_id: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or len(value) > MAX_STRING_LIST_ITEMS:
        raise OracleDatabaseMatrixError(f"{field} for {entry_id!r} must be a bounded list.")
    items: list[str] = []
    for item in value:
        items.append(_expect_string(item, field=field, entry_id=entry_id))
    return tuple(items)


def _entry_from_mapping(raw: Mapping[str, object]) -> MatrixEntry:
    entry_id = _expect_string(raw.get("id"), field="id")
    container_port = raw.get("container_port", 1521)
    if not isinstance(container_port, int) or container_port < 1 or container_port > TCP_PORT_MAX:
        raise OracleDatabaseMatrixError(
            f"container_port for {entry_id!r} must be an integer TCP port."
        )
    image_ref = _optional_string(raw.get("image_ref"), field="image_ref", entry_id=entry_id)
    if image_ref is not None:
        validate_image_reference(image_ref)
    return MatrixEntry(
        entry_id=entry_id,
        display_name=_expect_string(
            raw.get("display_name"), field="display_name", entry_id=entry_id
        ),
        oracle_version=_expect_string(
            raw.get("oracle_version"), field="oracle_version", entry_id=entry_id
        ),
        source_type=_expect_string(raw.get("source_type"), field="source_type", entry_id=entry_id),
        support_status=_expect_string(
            raw.get("support_status"), field="support_status", entry_id=entry_id
        ),
        container_mode=_expect_string(
            raw.get("container_mode"), field="container_mode", entry_id=entry_id
        ),
        image_ref=image_ref,
        image_platform=_optional_string(
            raw.get("image_platform"), field="image_platform", entry_id=entry_id
        ),
        image_ref_hint=_optional_string(
            raw.get("image_ref_hint"), field="image_ref_hint", entry_id=entry_id
        ),
        service_name=_optional_string(
            raw.get("service_name"), field="service_name", entry_id=entry_id
        ),
        container_port=container_port,
        readiness_patterns=_string_tuple(
            raw.get("readiness_patterns"), field="readiness_patterns", entry_id=entry_id
        ),
        notes=_string_tuple(raw.get("notes"), field="notes", entry_id=entry_id),
        blocking_reason=_optional_string(
            raw.get("blocking_reason"), field="blocking_reason", entry_id=entry_id
        ),
    )


def load_matrix(path: Path = DEFAULT_MATRIX_FILE) -> tuple[MatrixEntry, ...]:
    """Load and validate the Oracle Database compatibility inventory."""

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise OracleDatabaseMatrixError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise OracleDatabaseMatrixError("Matrix file must contain a JSON object.")
    if raw.get("schema") != MATRIX_SCHEMA:
        raise OracleDatabaseMatrixError(f"Matrix file must use schema {MATRIX_SCHEMA!r}.")
    entries = raw.get("entries")
    if not isinstance(entries, list) or not entries:
        raise OracleDatabaseMatrixError("Matrix file must contain at least one entry.")
    if len(entries) > MAX_MATRIX_ENTRIES:
        raise OracleDatabaseMatrixError("Matrix file contains too many entries.")

    parsed: list[MatrixEntry] = []
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise OracleDatabaseMatrixError("Each matrix entry must be an object.")
        parsed_entry = _entry_from_mapping(entry)
        if parsed_entry.entry_id in seen:
            raise OracleDatabaseMatrixError(f"Duplicate matrix entry id {parsed_entry.entry_id!r}.")
        seen.add(parsed_entry.entry_id)
        parsed.append(parsed_entry)
    return tuple(parsed)


def validate_image_reference(image_ref: str) -> str:
    """Validate an image reference without allowing implicit or latest tags."""

    if not image_ref or len(image_ref) > MAX_IMAGE_REF_LENGTH:
        raise OracleDatabaseMatrixError("Image reference must be non-empty and bounded.")
    if any(ch not in IMAGE_ALLOWED_CHARS for ch in image_ref):
        raise OracleDatabaseMatrixError("Image reference contains unsupported characters.")
    if image_ref.endswith(":latest") or ":latest-" in image_ref or image_ref.count(":") == 0:
        raise OracleDatabaseMatrixError(
            "Image reference must use an explicit non-latest tag or digest."
        )
    return image_ref


def parse_image_overrides(values: Sequence[str]) -> dict[str, str]:
    """Parse `entry=image` overrides supplied by the operator."""

    overrides: dict[str, str] = {}
    for value in values:
        if "=" not in value:
            raise OracleDatabaseMatrixError("--image-ref must use ENTRY_ID=IMAGE_REF.")
        entry_id, image_ref = value.split("=", maxsplit=1)
        entry_id = _expect_string(entry_id, field="entry_id")
        overrides[entry_id] = validate_image_reference(image_ref.strip())
    return overrides


def load_image_ref_file(path: Path | None) -> dict[str, str]:
    """Load local ignored image references without exposing them in the matrix."""

    if path is None:
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise OracleDatabaseMatrixError(f"Unable to read image reference file {path}.") from exc
    except json.JSONDecodeError as exc:
        raise OracleDatabaseMatrixError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise OracleDatabaseMatrixError("Image reference file must contain a JSON object.")
    if raw.get("schema") != IMAGE_REFS_SCHEMA:
        raise OracleDatabaseMatrixError(
            f"Image reference file must use schema {IMAGE_REFS_SCHEMA!r}."
        )
    refs = raw.get("image_refs")
    if not isinstance(refs, dict):
        raise OracleDatabaseMatrixError("Image reference file must contain image_refs object.")
    parsed: dict[str, str] = {}
    for raw_entry_id, image_ref in refs.items():
        entry_id = _expect_string(raw_entry_id, field="image_ref entry id")
        if not isinstance(image_ref, str):
            raise OracleDatabaseMatrixError(f"Image reference for {entry_id!r} must be a string.")
        parsed[entry_id] = validate_image_reference(image_ref.strip())
    return parsed


def effective_image_ref(
    entry: MatrixEntry,
    image_refs: Mapping[str, str] | None = None,
) -> str | None:
    """Return the operator-provided image reference or the matrix default."""

    if image_refs and entry.entry_id in image_refs:
        return image_refs[entry.entry_id]
    return entry.image_ref


def select_entries(
    entries: Sequence[MatrixEntry],
    include: Sequence[str],
    image_refs: Mapping[str, str] | None = None,
) -> tuple[MatrixEntry, ...]:
    """Select explicit matrix entries without guessing operator intent."""

    if not include:
        raise OracleDatabaseMatrixError("Select at least one entry with --include, or use --list.")
    by_id = {entry.entry_id: entry for entry in entries}
    refs = image_refs or {}
    if include == [MATRIX_SELECTOR_ALL]:
        return tuple(entries)
    selected: list[MatrixEntry] = []
    for entry_id in include:
        if entry_id in {MATRIX_SELECTOR_AVAILABLE, MATRIX_SELECTOR_RUNNABLE}:
            selected.extend(
                entry
                for entry in entries
                if entry.container_mode == "single-instance"
                and effective_image_ref(entry, refs) is not None
            )
            continue
        if entry_id == MATRIX_SELECTOR_CONFIGURED:
            selected.extend(
                entry for entry in entries if effective_image_ref(entry, refs) is not None
            )
            continue
        if entry_id not in by_id:
            raise OracleDatabaseMatrixError(f"Unknown matrix entry {entry_id!r}.")
        selected.append(by_id[entry_id])
    deduped: list[MatrixEntry] = []
    seen: set[str] = set()
    for entry in selected:
        if entry.entry_id in seen:
            continue
        seen.add(entry.entry_id)
        deduped.append(entry)
    if not deduped and any(item in MATRIX_SELECTORS for item in include):
        raise OracleDatabaseMatrixError("No runnable matrix entries have configured image refs.")
    return tuple(deduped)


def combine_image_refs(
    entries: Sequence[MatrixEntry],
    file_refs: Mapping[str, str],
    cli_refs: Mapping[str, str],
) -> dict[str, str]:
    """Merge local image reference sources and reject unknown matrix IDs."""

    combined = {**file_refs, **cli_refs}
    known = {entry.entry_id for entry in entries}
    unknown = sorted(set(combined) - known)
    if unknown:
        raise OracleDatabaseMatrixError(
            f"Image references contain unknown entries: {', '.join(unknown)}"
        )
    return combined


def generate_password(length: int = 28) -> str:
    """Generate a local-only Oracle test password with simple complexity."""

    if length < MIN_PASSWORD_LENGTH or length > MAX_PASSWORD_LENGTH:
        raise OracleDatabaseMatrixError("Password length must be between 16 and 64.")
    required = [
        secrets.choice(string.ascii_lowercase),
        secrets.choice(string.ascii_uppercase),
        secrets.choice(string.digits),
        secrets.choice("_#"),
    ]
    required.extend(secrets.choice(PASSWORD_ALPHABET) for _ in range(length - len(required)))
    secrets.SystemRandom().shuffle(required)
    return "".join(required)


def choose_loopback_port() -> int:
    """Reserve and return a currently free loopback port."""

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def container_name(entry_id: str) -> str:
    """Create a bland random container name without host-specific values."""

    safe_id = "".join(ch if ch.isalnum() or ch == "-" else "-" for ch in entry_id.lower())
    return f"{CONTAINER_NAME_PREFIX}-{safe_id[:32]}-{secrets.token_hex(6)}"


def runtime_user_name() -> str:
    """Generate a bounded Oracle identifier for the short-lived runtime user."""

    return f"NATS_MATRIX_{secrets.token_hex(6).upper()}"


def docker_command(
    entry: MatrixEntry,
    *,
    image_ref: str,
    host_port: int,
    name: str,
    password: str,
) -> list[str]:
    """Build the fixed docker command for one supported container mode."""

    if entry.container_mode != "single-instance":
        raise OracleDatabaseMatrixError(
            f"{entry.entry_id!r} uses container mode {entry.container_mode!r}; "
            "this runner currently executes single-instance Oracle Database containers."
        )
    command = [
        "docker",
        "run",
        "-d",
        "--name",
        name,
    ]
    if entry.image_platform is not None:
        command.extend(["--platform", entry.image_platform])
    command.extend(
        [
            "-p",
            f"127.0.0.1:{host_port}:{entry.container_port}",
            "-e",
            f"ORACLE_PWD={password}",
            image_ref,
        ]
    )
    return command


def docker_pull_command(entry: MatrixEntry, *, image_ref: str) -> list[str]:
    """Build the fixed docker pull command for one matrix image."""

    command = ["docker", "pull"]
    if entry.image_platform is not None:
        command.extend(["--platform", entry.image_platform])
    command.append(image_ref)
    return command


def pytest_command() -> list[str]:
    """Return the fixed Oracle sink certification command."""

    return [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-m",
        "integration",
        "tests/integration/test_oracle_sink.py",
    ]


def bootstrap_runtime_user_command() -> list[str]:
    """Return the fixed command used to create the least-privilege test user."""

    return [sys.executable, "-c", BOOTSTRAP_RUNTIME_USER_SCRIPT]


def run_command(
    command: Sequence[str],
    *,
    env: Mapping[str, str] | None = None,
    timeout_seconds: float | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a fixed argv command and capture output for sanitized decisions."""

    return subprocess.run(  # noqa: S603 - callers pass fixed argv lists, no shell.
        list(command),
        cwd=REPO_ROOT,
        env=dict(env) if env is not None else None,
        check=False,
        shell=False,
        text=True,
        capture_output=True,
        timeout=timeout_seconds,
    )


def docker_image_present(image_ref: str) -> bool:
    """Return whether the image is already available locally."""

    completed = run_command(["docker", "image", "inspect", image_ref])
    return completed.returncode == 0


def _readiness_state_from_logs(
    combined_logs: str,
    *,
    readiness_patterns: Sequence[str],
) -> str:
    """Classify bounded readiness logs without exposing them in evidence."""

    if any(pattern in combined_logs for pattern in readiness_patterns):
        return READINESS_READY
    if any(pattern in combined_logs for pattern in CONTAINER_SETUP_FAILURE_PATTERNS):
        return READINESS_SETUP_FAILED
    return READINESS_PENDING


def wait_for_readiness(
    *,
    name: str,
    patterns: Sequence[str],
    timeout_seconds: float,
) -> str:
    """Wait until sanitized log inspection sees one configured readiness phrase."""

    if not patterns:
        time.sleep(min(timeout_seconds, READINESS_POLL_SECONDS))
        return READINESS_READY
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        completed = run_command(["docker", "logs", name], timeout_seconds=30.0)
        combined = f"{completed.stdout}\n{completed.stderr}"
        state = _readiness_state_from_logs(combined, readiness_patterns=patterns)
        if state != READINESS_PENDING:
            return state
        time.sleep(READINESS_POLL_SECONDS)
    return READINESS_TIMEOUT


def cleanup_container(name: str) -> None:
    """Remove a short-lived matrix container without raising cleanup errors."""

    try:
        run_command(["docker", "rm", "-f", name], timeout_seconds=60.0)
    except (OSError, subprocess.SubprocessError, TimeoutError):
        return


def cleanup_image(image_ref: str) -> None:
    """Remove an image pulled by this matrix run without raising cleanup errors."""

    try:
        run_command(["docker", "image", "rm", "-f", image_ref], timeout_seconds=120.0)
    except (OSError, subprocess.SubprocessError, TimeoutError):
        return


def certification_env(
    entry: MatrixEntry,
    *,
    host_port: int,
    runtime_user: str,
    runtime_password_env_name: str,
    runtime_password: str,
    with_disconnected_replay: bool,
) -> dict[str, str]:
    """Build the local environment used by the Oracle integration suite."""

    if not entry.service_name:
        raise OracleDatabaseMatrixError(f"{entry.entry_id!r} does not define a service name.")
    env = dict(os.environ)
    env.update(
        {
            "NATS_SINKS_ORACLE_INTEGRATION": "1",
            "NATS_SINKS_ORACLE_DSN": f"127.0.0.1:{host_port}/{entry.service_name}",
            "NATS_SINKS_ORACLE_USER": runtime_user,
            "NATS_SINKS_ORACLE_PASSWORD_ENV": runtime_password_env_name,
            "NATS_SINKS_ORACLE_DROP_TABLE_BEFORE": "true",
            "NATS_SINKS_ORACLE_DROP_TABLE_AFTER": "true",
            "NATS_SINKS_ORACLE_TABLE": f"NATS_MATRIX_{secrets.token_hex(6).upper()}",
            runtime_password_env_name: runtime_password,
        }
    )
    if with_disconnected_replay:
        env["NATS_SINKS_ORACLE_DISCONNECTED_REPLAY"] = "1"
    return env


def _status_record(
    entry: MatrixEntry,
    *,
    status: str,
    detail: str,
    image_ref_present: bool,
    test_command: Sequence[str] | None = None,
) -> dict[str, object]:
    record: dict[str, object] = {
        "id": entry.entry_id,
        "display_name": entry.display_name,
        "oracle_version": entry.oracle_version,
        "source_type": entry.source_type,
        "declared_support_status": entry.support_status,
        "container_mode": entry.container_mode,
        "status": status,
        "detail": detail,
        "image_ref_configured": image_ref_present,
    }
    if entry.blocking_reason is not None:
        record["blocking_reason"] = entry.blocking_reason
    if test_command is not None:
        record["test_command"] = list(test_command)
    return record


def run_entry(  # noqa: PLR0911,PLR0912 - each status maps to explicit sanitized evidence.
    entry: MatrixEntry,
    *,
    image_ref: str | None,
    options: MatrixRunOptions,
) -> dict[str, object]:
    """Run or dry-run one matrix entry and return sanitized evidence."""

    image_ref_present = bool(image_ref)
    if entry.container_mode != "single-instance":
        return _status_record(
            entry,
            status="requires_manual_config",
            detail=entry.blocking_reason
            or "This matrix entry is documented but not executable by the single-instance runner.",
            image_ref_present=image_ref_present,
        )
    if image_ref is None:
        return _status_record(
            entry,
            status="requires_image_ref",
            detail=entry.blocking_reason
            or "Operator must provide a concrete explicit image tag or digest.",
            image_ref_present=image_ref_present,
        )
    validate_image_reference(image_ref)
    if options.dry_run:
        return _status_record(
            entry,
            status="dry_run",
            detail="Validated local plan without starting Docker.",
            image_ref_present=image_ref_present,
            test_command=pytest_command(),
        )

    pulled_image = False
    image_present = docker_image_present(image_ref)
    if options.fresh_pull or not image_present:
        if not options.allow_pull and not options.fresh_pull:
            return _status_record(
                entry,
                status="image_not_present",
                detail=(
                    "Image is not present locally; rerun with --allow-pull or use an "
                    "internal mirror."
                ),
                image_ref_present=image_ref_present,
            )
        pull = run_command(
            docker_pull_command(entry, image_ref=image_ref),
            timeout_seconds=options.timeout_seconds,
        )
        if pull.returncode != 0:
            return _status_record(
                entry,
                status="image_pull_failed",
                detail="Docker could not pull the selected image.",
                image_ref_present=image_ref_present,
            )
        pulled_image = True

    try:
        host_port = choose_loopback_port()
        admin_password = generate_password()
        runtime_password = generate_password()
        runtime_user = runtime_user_name()
        name = container_name(entry.entry_id)
        command = docker_command(
            entry,
            image_ref=image_ref,
            host_port=host_port,
            name=name,
            password=admin_password,
        )

        started = run_command(command, timeout_seconds=120.0)
        if started.returncode != 0:
            return _status_record(
                entry,
                status="container_start_failed",
                detail="Docker did not start the selected Oracle Database container.",
                image_ref_present=image_ref_present,
            )
        try:
            readiness = wait_for_readiness(
                name=name,
                patterns=entry.readiness_patterns,
                timeout_seconds=options.timeout_seconds,
            )
            if readiness == READINESS_SETUP_FAILED:
                return _status_record(
                    entry,
                    status="container_setup_failed",
                    detail="Oracle Database container reported setup failure before readiness.",
                    image_ref_present=image_ref_present,
                )
            if readiness != READINESS_READY:
                return _status_record(
                    entry,
                    status="readiness_timeout",
                    detail="Oracle Database container did not report readiness before timeout.",
                    image_ref_present=image_ref_present,
                )
            bootstrap_env = dict(os.environ)
            bootstrap_env.update(
                {
                    MATRIX_BOOTSTRAP_DSN_ENV_NAME: f"127.0.0.1:{host_port}/{entry.service_name}",
                    MATRIX_ADMIN_PASSWORD_ENV_NAME: admin_password,
                    MATRIX_RUNTIME_PASSWORD_ENV_NAME: runtime_password,
                    MATRIX_RUNTIME_USER_ENV_NAME: runtime_user,
                }
            )
            bootstrap = run_command(
                bootstrap_runtime_user_command(),
                env=bootstrap_env,
                timeout_seconds=120.0,
            )
            if bootstrap.returncode != 0:
                return _status_record(
                    entry,
                    status="runtime_user_bootstrap_failed",
                    detail="The runner could not create the generated least-privilege test user.",
                    image_ref_present=image_ref_present,
                )
            completed = run_command(
                pytest_command(),
                env=certification_env(
                    entry,
                    host_port=host_port,
                    runtime_user=runtime_user,
                    runtime_password_env_name=MATRIX_RUNTIME_PASSWORD_ENV_NAME,
                    runtime_password=runtime_password,
                    with_disconnected_replay=options.with_disconnected_replay,
                ),
                timeout_seconds=options.timeout_seconds,
            )
            return _status_record(
                entry,
                status="tested" if completed.returncode == 0 else "test_failed",
                detail=(
                    "Oracle sink certification completed successfully."
                    if completed.returncode == 0
                    else "Oracle sink certification returned a non-zero exit code."
                ),
                image_ref_present=image_ref_present,
                test_command=pytest_command(),
            )
        finally:
            if not options.preserve_containers:
                cleanup_container(name)
    finally:
        if pulled_image and not options.preserve_pulled_images and not options.preserve_containers:
            cleanup_image(image_ref)


def write_evidence(path: Path, report: Mapping[str, object]) -> None:
    """Write sanitized matrix evidence to an ignored local path."""

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def list_entries(entries: Sequence[MatrixEntry], *, json_output: bool) -> None:
    """Print the matrix inventory without exposing local runtime values."""

    if json_output:
        sys.stdout.write(
            json.dumps(
                [
                    {
                        "id": entry.entry_id,
                        "display_name": entry.display_name,
                        "oracle_version": entry.oracle_version,
                        "source_type": entry.source_type,
                        "support_status": entry.support_status,
                        "container_mode": entry.container_mode,
                        "image_ref_configured": entry.image_ref is not None,
                        "image_platform": entry.image_platform,
                        "image_ref_hint": entry.image_ref_hint,
                        "blocking_reason": entry.blocking_reason,
                    }
                    for entry in entries
                ],
                indent=2,
                sort_keys=True,
            )
            + "\n"
        )
        return
    for entry in entries:
        hint = f" ({entry.image_ref_hint})" if entry.image_ref_hint else ""
        sys.stdout.write(f"{entry.entry_id}: {entry.display_name} - {entry.support_status}{hint}\n")


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse bounded matrix runner arguments."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix-file", type=Path, default=DEFAULT_MATRIX_FILE)
    parser.add_argument("--include", action="append", default=[])
    parser.add_argument("--image-ref", action="append", default=[])
    parser.add_argument("--image-ref-file", type=Path)
    parser.add_argument("--evidence-file", type=Path, default=DEFAULT_EVIDENCE_FILE)
    parser.add_argument("--timeout-seconds", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--allow-pull", action="store_true")
    parser.add_argument("--fresh-pull", action="store_true")
    parser.add_argument("--preserve-containers", action="store_true")
    parser.add_argument("--preserve-pulled-images", action="store_true")
    parser.add_argument("--with-disconnected-replay", action="store_true")
    parser.add_argument("--require-tested", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--json", action="store_true", dest="json_output")
    return parser.parse_args(argv)


def validate_options(args: argparse.Namespace) -> MatrixRunOptions:
    """Validate runtime options before any Docker command can run."""

    timeout = float(args.timeout_seconds)
    if timeout < MIN_TIMEOUT_SECONDS or timeout > MAX_TIMEOUT_SECONDS:
        raise OracleDatabaseMatrixError(
            "--timeout-seconds must be between "
            f"{MIN_TIMEOUT_SECONDS:g} and {MAX_TIMEOUT_SECONDS:g}."
        )
    return MatrixRunOptions(
        timeout_seconds=timeout,
        preserve_containers=bool(args.preserve_containers),
        preserve_pulled_images=bool(args.preserve_pulled_images),
        allow_pull=bool(args.allow_pull),
        fresh_pull=bool(args.fresh_pull),
        dry_run=bool(args.dry_run),
        with_disconnected_replay=bool(args.with_disconnected_replay),
        require_tested=bool(args.require_tested),
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run selected Oracle Database compatibility matrix entries."""

    args = parse_args(argv)
    try:
        entries = load_matrix(args.matrix_file)
        if args.list:
            list_entries(entries, json_output=bool(args.json_output))
            return 0
        options = validate_options(args)
        file_refs = load_image_ref_file(args.image_ref_file)
        overrides = parse_image_overrides(args.image_ref)
        image_refs = combine_image_refs(entries, file_refs, overrides)
        selected = select_entries(entries, args.include, image_refs=image_refs)
        results = [
            run_entry(
                entry,
                image_ref=effective_image_ref(entry, image_refs),
                options=options,
            )
            for entry in selected
        ]
        report = {
            "schema": MATRIX_SCHEMA,
            "generated_at_epoch": int(time.time()),
            "dry_run": options.dry_run,
            "results": results,
        }
        write_evidence(args.evidence_file, report)
        failed = any(
            result["status"]
            in {
                "container_start_failed",
                "readiness_timeout",
                "container_setup_failed",
                "runtime_user_bootstrap_failed",
                "test_failed",
            }
            for result in results
        )
        if options.require_tested:
            failed = failed or any(result["status"] != "tested" for result in results)
        if failed:
            sys.stderr.write(
                f"Oracle Database version matrix completed with failures. "
                f"Sanitized evidence: {args.evidence_file}\n"
            )
            return 1
        sys.stdout.write(
            f"Oracle Database version matrix completed. Sanitized evidence: {args.evidence_file}\n"
        )
        return 0
    except (OracleDatabaseMatrixError, subprocess.SubprocessError, TimeoutError) as exc:
        sys.stderr.write(f"Oracle Database version matrix failed: {exc}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
