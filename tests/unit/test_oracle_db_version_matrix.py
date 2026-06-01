# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>

"""Unit tests for the opt-in Oracle Database version matrix runner."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "run-oracle-db-version-matrix.py"
MATRIX_FILE = REPO_ROOT / "examples" / "oracle-database-version-matrix" / "matrix.json"
IMAGE_REFS_EXAMPLE = (
    REPO_ROOT / "examples" / "oracle-database-version-matrix" / "image-refs.example.json"
)
MATRIX_DOC = REPO_ROOT / "docs" / "oracle-database-version-matrix.md"
VERSION_DOC_DIR = REPO_ROOT / "docs" / "oracle-database-versions"


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("run_oracle_db_version_matrix", SCRIPT)
    if spec is None or spec.loader is None:
        raise AssertionError("Unable to load Oracle Database version matrix runner.")
    module = importlib.util.module_from_spec(spec)
    sys.modules["run_oracle_db_version_matrix"] = module
    spec.loader.exec_module(module)
    return module


def test_default_matrix_contains_required_oracle_version_inventory() -> None:
    module = _load_script()
    entries = {entry.entry_id: entry for entry in module.load_matrix(MATRIX_FILE)}

    assert {
        "oracle-xe-11g-r2",
        "oracle-12c-r1",
        "oracle-12c-r2",
        "oracle-18c-xe",
        "oracle-19c",
        "oracle-21c-xe",
        "oracle-free-23ai",
        "oracle-free-26ai",
        "adb-free-19c",
        "adb-free-23ai",
        "adb-free-26ai",
    } <= set(entries)
    assert entries["oracle-free-26ai"].service_name == "FREEPDB1"
    assert (
        entries["oracle-free-23ai"].image_ref
        == "container-registry.oracle.com/database/free:23.26.1.0-lite-amd64"
    )
    assert entries["oracle-free-23ai"].image_platform == "linux/amd64"
    assert entries["adb-free-26ai"].container_mode == "adb-free-manual"
    assert entries["oracle-free-26ai"].blocking_reason
    assert entries["adb-free-26ai"].blocking_reason


def test_matrix_documentation_uses_evidence_first_table_and_subpages() -> None:
    docs = MATRIX_DOC.read_text(encoding="utf-8")
    expected_doc_pages = {
        "adb-free-26ai": "adb-free-26ai.md",
        "oracle-free-26ai": "oracle-free-26ai.md",
        "adb-free-23ai": "adb-free-23ai.md",
        "oracle-free-23ai": "oracle-free-23ai.md",
        "oracle-21c-xe": "oracle-21c-xe.md",
        "adb-free-19c": "adb-free-19c.md",
        "oracle-19c": "oracle-19c.md",
        "oracle-18c-xe": "oracle-18c-xe.md",
        "oracle-12c-r2": "oracle-12c-r2.md",
        "oracle-12c-r1": "oracle-12c-r1.md",
        "oracle-xe-11g-r2": "oracle-xe-11g-r2.md",
    }

    assert "| Matrix entry | local / OCI cloud tested | status | documentation |" in docs
    assert "`adb-free-26ai` - Autonomous Database Free 26ai | OCI cloud target | Passed" in docs
    assert "`adb-free-23ai` - Autonomous Database Free 23ai | Not tested | Untested" in docs
    assert "--include available" in docs
    assert "--image-ref-file .local/oracle-db-version-matrix/image-refs.json" in docs
    assert "--fresh-pull" in docs
    assert "--require-tested" in docs

    for entry_id, page in expected_doc_pages.items():
        assert f"`{entry_id}`" in docs
        assert f"oracle-database-versions/{page}" in docs
        subpage = VERSION_DOC_DIR / page
        assert subpage.exists()
        subpage_text = subpage.read_text(encoding="utf-8")
        assert "## Current Status" in subpage_text
        assert "| local / OCI cloud tested |" in subpage_text
        assert "| Status |" in subpage_text


@pytest.mark.parametrize(
    "image_ref",
    [
        "container-registry.oracle.com/database/free:latest",
        "container-registry.oracle.com/database/free:latest-lite",
        "container-registry.oracle.com/database/free",
        "bad image:tag",
    ],
)
def test_image_reference_validation_rejects_latest_implicit_or_unsafe_refs(
    image_ref: str,
) -> None:
    module = _load_script()

    with pytest.raises(module.OracleDatabaseMatrixError):
        module.validate_image_reference(image_ref)


def test_image_reference_validation_accepts_explicit_tags_and_digests() -> None:
    module = _load_script()

    assert (
        module.validate_image_reference("registry.example.invalid/oracle/database:23.6.0-free")
        == "registry.example.invalid/oracle/database:23.6.0-free"
    )
    assert (
        module.validate_image_reference("registry.example.invalid/oracle/database@sha256:abc123")
        == "registry.example.invalid/oracle/database@sha256:abc123"
    )


def test_matrix_requires_explicit_include_or_list() -> None:
    module = _load_script()
    entries = module.load_matrix(MATRIX_FILE)

    with pytest.raises(module.OracleDatabaseMatrixError, match="Select at least one"):
        module.select_entries(entries, [])


def test_image_ref_file_supplies_local_ignored_image_refs(tmp_path: Path) -> None:
    module = _load_script()
    path = tmp_path / "image-refs.json"
    path.write_text(
        json.dumps(
            {
                "schema": module.IMAGE_REFS_SCHEMA,
                "image_refs": {
                    "oracle-19c": "registry.example.invalid/oracle/database:19.3.0-ee",
                    "oracle-free-26ai": "registry.example.invalid/oracle/free:26.1.0",
                },
            }
        ),
        encoding="utf-8",
    )

    assert module.load_image_ref_file(path) == {
        "oracle-19c": "registry.example.invalid/oracle/database:19.3.0-ee",
        "oracle-free-26ai": "registry.example.invalid/oracle/free:26.1.0",
    }


def test_image_ref_example_file_is_valid_and_public_safe() -> None:
    module = _load_script()

    refs = module.load_image_ref_file(IMAGE_REFS_EXAMPLE)

    assert "oracle-free-23ai" in refs
    serialized = json.dumps(refs)
    assert "latest" not in serialized
    assert "password" not in serialized.lower()


def test_image_ref_file_rejects_latest_tags(tmp_path: Path) -> None:
    module = _load_script()
    path = tmp_path / "image-refs.json"
    path.write_text(
        json.dumps(
            {
                "schema": module.IMAGE_REFS_SCHEMA,
                "image_refs": {"oracle-19c": "registry.example.invalid/oracle/database:latest"},
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(module.OracleDatabaseMatrixError, match="explicit non-latest"):
        module.load_image_ref_file(path)


def test_available_selector_uses_matrix_and_local_image_refs(tmp_path: Path) -> None:
    module = _load_script()
    entries = module.load_matrix(MATRIX_FILE)
    refs = {
        "oracle-19c": "registry.example.invalid/oracle/database:19.3.0-ee",
        "adb-free-26ai": "registry.example.invalid/oracle/adb-free:26.1.0",
    }

    selected = module.select_entries(entries, ["available"], image_refs=refs)
    selected_ids = {entry.entry_id for entry in selected}

    assert "oracle-free-23ai" in selected_ids
    assert "oracle-19c" in selected_ids
    assert "adb-free-26ai" not in selected_ids


def test_configured_selector_keeps_manual_adb_entries_visible() -> None:
    module = _load_script()
    entries = module.load_matrix(MATRIX_FILE)
    refs = {"adb-free-26ai": "registry.example.invalid/oracle/adb-free:26.1.0"}

    selected = module.select_entries(entries, ["configured"], image_refs=refs)
    selected_ids = {entry.entry_id for entry in selected}

    assert "oracle-free-23ai" in selected_ids
    assert "adb-free-26ai" in selected_ids


def test_cli_image_refs_override_image_ref_file(tmp_path: Path) -> None:
    module = _load_script()
    entries = module.load_matrix(MATRIX_FILE)

    combined = module.combine_image_refs(
        entries,
        {"oracle-19c": "registry.example.invalid/oracle/database:19.3.0-ee"},
        {"oracle-19c": "registry.example.invalid/oracle/database:19.19.0-ee"},
    )

    assert combined["oracle-19c"] == "registry.example.invalid/oracle/database:19.19.0-ee"


def test_docker_command_uses_fixed_argv_and_loopback_binding() -> None:
    module = _load_script()
    entry = next(
        entry for entry in module.load_matrix(MATRIX_FILE) if entry.entry_id == "oracle-free-26ai"
    )

    command = module.docker_command(
        entry,
        image_ref="registry.example.invalid/oracle/free:26.1.0",
        host_port=41521,
        name="nats-sinks-oracle-matrix-test",
        password="Generated_Secret_123",  # noqa: S106 - local test placeholder
    )

    assert command == [
        "docker",
        "run",
        "-d",
        "--name",
        "nats-sinks-oracle-matrix-test",
        "-p",
        "127.0.0.1:41521:1521",
        "-e",
        "ORACLE_PWD=Generated_Secret_123",
        "registry.example.invalid/oracle/free:26.1.0",
    ]


def test_docker_command_can_pin_a_platform_for_local_certification() -> None:
    module = _load_script()
    entry = next(
        entry for entry in module.load_matrix(MATRIX_FILE) if entry.entry_id == "oracle-free-23ai"
    )

    command = module.docker_command(
        entry,
        image_ref="container-registry.oracle.com/database/free:23.26.1.0-lite-amd64",
        host_port=41521,
        name="nats-sinks-oracle-matrix-test",
        password="Generated_Secret_123",  # noqa: S106 - local test placeholder
    )

    assert "--platform" in command
    assert command[command.index("--platform") + 1] == "linux/amd64"
    assert command[-1] == "container-registry.oracle.com/database/free:23.26.1.0-lite-amd64"


def test_docker_pull_command_can_pin_a_platform_for_local_certification() -> None:
    module = _load_script()
    entry = next(
        entry for entry in module.load_matrix(MATRIX_FILE) if entry.entry_id == "oracle-free-23ai"
    )

    command = module.docker_pull_command(
        entry,
        image_ref="container-registry.oracle.com/database/free:23.26.1.0-lite-amd64",
    )

    assert command == [
        "docker",
        "pull",
        "--platform",
        "linux/amd64",
        "container-registry.oracle.com/database/free:23.26.1.0-lite-amd64",
    ]


def test_bootstrap_runtime_user_command_is_fixed_python_argv() -> None:
    module = _load_script()

    command = module.bootstrap_runtime_user_command()

    assert command[0:2] == [sys.executable, "-c"]
    assert "oracledb.connect" in command[2]
    assert "NATS_SINKS_MATRIX_ORACLE_ADMIN_PASSWORD" in command[2]
    assert "NATS_SINKS_MATRIX_ORACLE_RUNTIME_PASSWORD" in command[2]


def test_adb_entries_are_not_run_by_single_instance_runner() -> None:
    module = _load_script()
    entry = next(
        entry for entry in module.load_matrix(MATRIX_FILE) if entry.entry_id == "adb-free-26ai"
    )
    options = module.MatrixRunOptions(
        timeout_seconds=120.0,
        preserve_containers=False,
        preserve_pulled_images=False,
        allow_pull=False,
        dry_run=False,
        with_disconnected_replay=False,
    )

    result = module.run_entry(
        entry,
        image_ref="registry.example.invalid/oracle/adb-free:26.1.0",
        options=options,
    )

    assert result["status"] == "requires_manual_config"
    assert result["detail"] == entry.blocking_reason
    assert "image_ref_configured" in result


def test_adb_entries_report_manual_config_even_without_image_ref() -> None:
    module = _load_script()
    entry = next(
        entry for entry in module.load_matrix(MATRIX_FILE) if entry.entry_id == "adb-free-26ai"
    )
    options = module.MatrixRunOptions(
        timeout_seconds=120.0,
        preserve_containers=False,
        preserve_pulled_images=False,
        allow_pull=False,
        dry_run=False,
        with_disconnected_replay=False,
    )

    result = module.run_entry(entry, image_ref=None, options=options)

    assert result["status"] == "requires_manual_config"
    assert result["container_mode"] == "adb-free-manual"
    assert result["blocking_reason"] == entry.blocking_reason
    assert result["image_ref_configured"] is False


def test_dry_run_writes_sanitized_evidence_without_container_values(tmp_path: Path) -> None:
    module = _load_script()
    evidence = tmp_path / "report.json"

    result = module.main(
        [
            "--include",
            "oracle-free-26ai",
            "--image-ref",
            "oracle-free-26ai=registry.example.invalid/oracle/free:26.1.0",
            "--dry-run",
            "--evidence-file",
            str(evidence),
        ]
    )

    assert result == 0
    report = json.loads(evidence.read_text(encoding="utf-8"))
    assert report["schema"] == module.MATRIX_SCHEMA
    assert report["results"][0]["status"] == "dry_run"
    assert report["results"][0]["blocking_reason"]
    assert report["results"][0]["container_mode"] == "single-instance"
    serialized = json.dumps(report)
    assert "ORACLE_PWD" not in serialized
    assert "NATS_SINKS_MATRIX_ORACLE_PASSWORD" not in serialized
    assert "127.0.0.1" not in serialized


def test_missing_local_image_is_skipped_without_allow_pull(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_script()
    entry = next(
        entry for entry in module.load_matrix(MATRIX_FILE) if entry.entry_id == "oracle-free-26ai"
    )
    monkeypatch.setattr(module, "choose_loopback_port", lambda: 41521)
    monkeypatch.setattr(module, "generate_password", lambda: "Generated_Secret_123")
    monkeypatch.setattr(module, "container_name", lambda entry_id: f"container-{entry_id}")
    monkeypatch.setattr(module, "docker_image_present", lambda image_ref: False)

    result = module.run_entry(
        entry,
        image_ref="registry.example.invalid/oracle/free:26.1.0",
        options=module.MatrixRunOptions(
            timeout_seconds=120.0,
            preserve_containers=False,
            preserve_pulled_images=False,
            allow_pull=False,
            dry_run=False,
            with_disconnected_replay=False,
        ),
    )

    assert result["status"] == "image_not_present"
    assert "internal mirror" in result["detail"]


def test_include_all_records_blocking_reasons_without_image_refs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_script()
    evidence = tmp_path / "report.json"
    monkeypatch.setattr(module, "docker_image_present", lambda image_ref: False)

    result = module.main(["--include", "all", "--evidence-file", str(evidence)])

    assert result == 0
    report = json.loads(evidence.read_text(encoding="utf-8"))
    statuses = {item["id"]: item["status"] for item in report["results"]}
    assert statuses["oracle-free-26ai"] == "requires_image_ref"
    assert statuses["oracle-xe-11g-r2"] == "requires_image_ref"
    assert statuses["adb-free-26ai"] == "requires_manual_config"
    for item in report["results"]:
        assert item["blocking_reason"]
        assert item["container_mode"] in {"single-instance", "adb-free-manual"}


def test_cleanup_runs_after_started_container(monkeypatch: pytest.MonkeyPatch) -> None:
    module = _load_script()
    entry = next(
        entry for entry in module.load_matrix(MATRIX_FILE) if entry.entry_id == "oracle-free-26ai"
    )
    calls: list[list[str]] = []
    cleaned: list[str] = []
    monkeypatch.setattr(module, "choose_loopback_port", lambda: 41521)
    monkeypatch.setattr(module, "generate_password", lambda: "Generated_Secret_123")
    monkeypatch.setattr(module, "container_name", lambda entry_id: f"container-{entry_id}")
    monkeypatch.setattr(module, "docker_image_present", lambda image_ref: True)
    monkeypatch.setattr(module, "wait_for_readiness", lambda **kwargs: "timeout")

    def fake_cleanup(name: str) -> None:
        cleaned.append(name)

    monkeypatch.setattr(module, "cleanup_container", fake_cleanup)

    def fake_run(
        command: list[str],
        **kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        return subprocess.CompletedProcess(args=command, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(module, "run_command", fake_run)

    result = module.run_entry(
        entry,
        image_ref="registry.example.invalid/oracle/free:26.1.0",
        options=module.MatrixRunOptions(
            timeout_seconds=120.0,
            preserve_containers=False,
            preserve_pulled_images=False,
            allow_pull=False,
            dry_run=False,
            with_disconnected_replay=False,
        ),
    )

    assert result["status"] == "readiness_timeout"
    assert calls[0][:4] == ["docker", "run", "-d", "--name"]
    assert cleaned == ["container-oracle-free-26ai"]


def test_pulled_image_is_removed_after_certification_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Images pulled by the matrix runner should not linger by default."""

    module = _load_script()
    entry = next(
        entry for entry in module.load_matrix(MATRIX_FILE) if entry.entry_id == "oracle-free-23ai"
    )
    image_ref = "container-registry.oracle.com/database/free:23.26.1.0-lite-amd64"
    calls: list[list[str]] = []
    cleaned_containers: list[str] = []
    cleaned_images: list[str] = []
    monkeypatch.setattr(module, "choose_loopback_port", lambda: 41521)
    monkeypatch.setattr(module, "generate_password", lambda: "Generated_Secret_123")
    monkeypatch.setattr(module, "runtime_user_name", lambda: "NATS_MATRIX_ABC123DEF456")
    monkeypatch.setattr(module, "container_name", lambda entry_id: f"container-{entry_id}")
    monkeypatch.setattr(module, "docker_image_present", lambda image_ref: False)
    monkeypatch.setattr(module, "wait_for_readiness", lambda **kwargs: module.READINESS_READY)
    monkeypatch.setattr(module, "cleanup_container", cleaned_containers.append)
    monkeypatch.setattr(module, "cleanup_image", cleaned_images.append)

    def fake_run(
        command: list[str],
        **kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        return subprocess.CompletedProcess(args=command, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(module, "run_command", fake_run)

    result = module.run_entry(
        entry,
        image_ref=image_ref,
        options=module.MatrixRunOptions(
            timeout_seconds=120.0,
            preserve_containers=False,
            preserve_pulled_images=False,
            allow_pull=True,
            dry_run=False,
            with_disconnected_replay=False,
        ),
    )

    assert result["status"] == "tested"
    assert calls[0] == module.docker_pull_command(entry, image_ref=image_ref)
    assert cleaned_containers == ["container-oracle-free-23ai"]
    assert cleaned_images == [image_ref]


def test_existing_local_image_is_not_removed_after_certification_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The cleanup path must never remove images that predated the run."""

    module = _load_script()
    entry = next(
        entry for entry in module.load_matrix(MATRIX_FILE) if entry.entry_id == "oracle-free-23ai"
    )
    image_ref = "container-registry.oracle.com/database/free:23.26.1.0-lite-amd64"
    cleaned_images: list[str] = []
    monkeypatch.setattr(module, "choose_loopback_port", lambda: 41521)
    monkeypatch.setattr(module, "generate_password", lambda: "Generated_Secret_123")
    monkeypatch.setattr(module, "runtime_user_name", lambda: "NATS_MATRIX_ABC123DEF456")
    monkeypatch.setattr(module, "container_name", lambda entry_id: f"container-{entry_id}")
    monkeypatch.setattr(module, "docker_image_present", lambda image_ref: True)
    monkeypatch.setattr(module, "wait_for_readiness", lambda **kwargs: module.READINESS_READY)
    monkeypatch.setattr(module, "cleanup_container", lambda name: None)
    monkeypatch.setattr(module, "cleanup_image", cleaned_images.append)

    def fake_run(
        command: list[str],
        **kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args=command, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(module, "run_command", fake_run)

    result = module.run_entry(
        entry,
        image_ref=image_ref,
        options=module.MatrixRunOptions(
            timeout_seconds=120.0,
            preserve_containers=False,
            preserve_pulled_images=False,
            allow_pull=True,
            dry_run=False,
            with_disconnected_replay=False,
        ),
    )

    assert result["status"] == "tested"
    assert cleaned_images == []


def test_fresh_pull_removes_existing_local_image_after_release_certification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Release validation can trade bandwidth for disk by refreshing and removing images."""

    module = _load_script()
    entry = next(
        entry for entry in module.load_matrix(MATRIX_FILE) if entry.entry_id == "oracle-free-23ai"
    )
    image_ref = "container-registry.oracle.com/database/free:23.26.1.0-lite-amd64"
    calls: list[list[str]] = []
    cleaned_images: list[str] = []
    monkeypatch.setattr(module, "choose_loopback_port", lambda: 41521)
    monkeypatch.setattr(module, "generate_password", lambda: "Generated_Secret_123")
    monkeypatch.setattr(module, "runtime_user_name", lambda: "NATS_MATRIX_ABC123DEF456")
    monkeypatch.setattr(module, "container_name", lambda entry_id: f"container-{entry_id}")
    monkeypatch.setattr(module, "docker_image_present", lambda image_ref: True)
    monkeypatch.setattr(module, "wait_for_readiness", lambda **kwargs: module.READINESS_READY)
    monkeypatch.setattr(module, "cleanup_container", lambda name: None)
    monkeypatch.setattr(module, "cleanup_image", cleaned_images.append)

    def fake_run(
        command: list[str],
        **kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        return subprocess.CompletedProcess(args=command, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(module, "run_command", fake_run)

    result = module.run_entry(
        entry,
        image_ref=image_ref,
        options=module.MatrixRunOptions(
            timeout_seconds=120.0,
            preserve_containers=False,
            preserve_pulled_images=False,
            allow_pull=False,
            fresh_pull=True,
            dry_run=False,
            with_disconnected_replay=False,
        ),
    )

    assert result["status"] == "tested"
    assert calls[0] == module.docker_pull_command(entry, image_ref=image_ref)
    assert cleaned_images == [image_ref]


def test_pulled_image_cleanup_can_be_disabled_for_debugging(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Maintainers can opt out when they need to inspect a pulled image locally."""

    module = _load_script()
    entry = next(
        entry for entry in module.load_matrix(MATRIX_FILE) if entry.entry_id == "oracle-free-23ai"
    )
    image_ref = "container-registry.oracle.com/database/free:23.26.1.0-lite-amd64"
    cleaned_images: list[str] = []
    monkeypatch.setattr(module, "choose_loopback_port", lambda: 41521)
    monkeypatch.setattr(module, "generate_password", lambda: "Generated_Secret_123")
    monkeypatch.setattr(module, "runtime_user_name", lambda: "NATS_MATRIX_ABC123DEF456")
    monkeypatch.setattr(module, "container_name", lambda entry_id: f"container-{entry_id}")
    monkeypatch.setattr(module, "docker_image_present", lambda image_ref: False)
    monkeypatch.setattr(module, "wait_for_readiness", lambda **kwargs: module.READINESS_READY)
    monkeypatch.setattr(module, "cleanup_container", lambda name: None)
    monkeypatch.setattr(module, "cleanup_image", cleaned_images.append)

    def fake_run(
        command: list[str],
        **kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args=command, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(module, "run_command", fake_run)

    result = module.run_entry(
        entry,
        image_ref=image_ref,
        options=module.MatrixRunOptions(
            timeout_seconds=120.0,
            preserve_containers=False,
            preserve_pulled_images=True,
            allow_pull=True,
            dry_run=False,
            with_disconnected_replay=False,
        ),
    )

    assert result["status"] == "tested"
    assert cleaned_images == []


def test_require_tested_fails_when_selected_entries_are_only_blocked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_script()
    evidence = tmp_path / "report.json"
    monkeypatch.setattr(module, "docker_image_present", lambda image_ref: False)

    result = module.main(
        [
            "--include",
            "oracle-free-26ai",
            "--require-tested",
            "--evidence-file",
            str(evidence),
        ]
    )

    assert result == 1
    report = json.loads(evidence.read_text(encoding="utf-8"))
    assert report["results"][0]["status"] == "requires_image_ref"


def test_pulled_image_is_removed_after_container_start_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Even failed starts should not leave a runner-pulled image behind."""

    module = _load_script()
    entry = next(
        entry for entry in module.load_matrix(MATRIX_FILE) if entry.entry_id == "oracle-free-23ai"
    )
    image_ref = "container-registry.oracle.com/database/free:23.26.1.0-lite-amd64"
    calls: list[list[str]] = []
    cleaned_images: list[str] = []
    monkeypatch.setattr(module, "choose_loopback_port", lambda: 41521)
    monkeypatch.setattr(module, "generate_password", lambda: "Generated_Secret_123")
    monkeypatch.setattr(module, "container_name", lambda entry_id: f"container-{entry_id}")
    monkeypatch.setattr(module, "docker_image_present", lambda image_ref: False)
    monkeypatch.setattr(module, "cleanup_image", cleaned_images.append)

    def fake_run(
        command: list[str],
        **kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        if command[0:2] == ["docker", "pull"]:
            return subprocess.CompletedProcess(args=command, returncode=0, stdout="", stderr="")
        return subprocess.CompletedProcess(args=command, returncode=1, stdout="", stderr="")

    monkeypatch.setattr(module, "run_command", fake_run)

    result = module.run_entry(
        entry,
        image_ref=image_ref,
        options=module.MatrixRunOptions(
            timeout_seconds=120.0,
            preserve_containers=False,
            preserve_pulled_images=False,
            allow_pull=True,
            dry_run=False,
            with_disconnected_replay=False,
        ),
    )

    assert result["status"] == "container_start_failed"
    assert calls[0] == module.docker_pull_command(entry, image_ref=image_ref)
    assert cleaned_images == [image_ref]


def test_image_cleanup_timeout_does_not_mask_matrix_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_script()
    entry = next(
        entry for entry in module.load_matrix(MATRIX_FILE) if entry.entry_id == "oracle-free-23ai"
    )
    image_ref = "container-registry.oracle.com/database/free:23.26.1.0-lite-amd64"
    monkeypatch.setattr(module, "choose_loopback_port", lambda: 41521)
    monkeypatch.setattr(module, "generate_password", lambda: "Generated_Secret_123")
    monkeypatch.setattr(module, "runtime_user_name", lambda: "NATS_MATRIX_ABC123DEF456")
    monkeypatch.setattr(module, "container_name", lambda entry_id: f"container-{entry_id}")
    monkeypatch.setattr(module, "docker_image_present", lambda image_ref: True)
    monkeypatch.setattr(module, "wait_for_readiness", lambda **kwargs: module.READINESS_READY)
    monkeypatch.setattr(module, "cleanup_container", lambda name: None)

    def fake_run(
        command: list[str],
        **kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        if command[:3] == ["docker", "image", "rm"]:
            raise subprocess.TimeoutExpired(command, timeout=120)
        return subprocess.CompletedProcess(args=command, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(module, "run_command", fake_run)

    result = module.run_entry(
        entry,
        image_ref=image_ref,
        options=module.MatrixRunOptions(
            timeout_seconds=120.0,
            preserve_containers=False,
            preserve_pulled_images=False,
            allow_pull=False,
            fresh_pull=True,
            dry_run=False,
            with_disconnected_replay=False,
        ),
    )

    assert result["status"] == "tested"


def test_container_setup_failure_is_reported_without_waiting_for_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_script()
    entry = next(
        entry for entry in module.load_matrix(MATRIX_FILE) if entry.entry_id == "oracle-free-23ai"
    )
    calls: list[list[str]] = []
    cleaned: list[str] = []
    monkeypatch.setattr(module, "choose_loopback_port", lambda: 41521)
    monkeypatch.setattr(module, "generate_password", lambda: "Generated_Secret_123")
    monkeypatch.setattr(module, "container_name", lambda entry_id: f"container-{entry_id}")
    monkeypatch.setattr(module, "docker_image_present", lambda image_ref: True)
    monkeypatch.setattr(module, "wait_for_readiness", lambda **kwargs: "setup_failed")

    def record_cleanup(name: str) -> None:
        cleaned.append(name)

    monkeypatch.setattr(module, "cleanup_container", record_cleanup)

    def fake_run(
        command: list[str],
        **kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        return subprocess.CompletedProcess(args=command, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(module, "run_command", fake_run)

    result = module.run_entry(
        entry,
        image_ref="container-registry.oracle.com/database/free:23.26.1.0-lite-amd64",
        options=module.MatrixRunOptions(
            timeout_seconds=120.0,
            preserve_containers=False,
            preserve_pulled_images=False,
            allow_pull=False,
            dry_run=False,
            with_disconnected_replay=False,
        ),
    )

    assert result["status"] == "container_setup_failed"
    assert result["detail"] == "Oracle Database container reported setup failure before readiness."
    assert calls[0][:4] == ["docker", "run", "-d", "--name"]
    assert cleaned == ["container-oracle-free-23ai"]


def test_certification_env_uses_generated_password_env_and_fresh_table() -> None:
    module = _load_script()
    entry = next(
        entry for entry in module.load_matrix(MATRIX_FILE) if entry.entry_id == "oracle-free-26ai"
    )

    password_env_name = module.MATRIX_RUNTIME_PASSWORD_ENV_NAME
    password_value = "Generated_Secret_123"  # noqa: S105 - local test placeholder
    runtime_user = "NATS_MATRIX_ABC123DEF456"

    env = module.certification_env(
        entry,
        host_port=41521,
        runtime_user=runtime_user,
        runtime_password_env_name=password_env_name,
        runtime_password=password_value,
        with_disconnected_replay=True,
    )

    assert env["NATS_SINKS_ORACLE_DSN"] == "127.0.0.1:41521/FREEPDB1"
    assert env["NATS_SINKS_ORACLE_USER"] == runtime_user
    assert env["NATS_SINKS_ORACLE_PASSWORD_ENV"] == password_env_name
    assert env[password_env_name] == password_value
    assert env["NATS_SINKS_ORACLE_DROP_TABLE_BEFORE"] == "true"
    assert env["NATS_SINKS_ORACLE_DROP_TABLE_AFTER"] == "true"
    assert env["NATS_SINKS_ORACLE_DISCONNECTED_REPLAY"] == "1"
