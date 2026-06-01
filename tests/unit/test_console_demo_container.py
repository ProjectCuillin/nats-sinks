# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""Tests for the Local Admin Console demo container assets."""

from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "run-console-demo-container-smoke.py"
DEMO_DIR = REPO_ROOT / "examples" / "local-admin-console-demo"
SYNTHETIC_BACKEND = DEMO_DIR / "synthetic-flow-backend.py"


def _load_script() -> ModuleType:
    """Load the smoke helper as a module for deterministic unit tests."""

    spec = importlib.util.spec_from_file_location("run_console_demo_container_smoke", SCRIPT)
    if spec is None or spec.loader is None:
        raise AssertionError("Unable to load console demo smoke script.")
    module = importlib.util.module_from_spec(spec)
    sys.modules["run_console_demo_container_smoke"] = module
    spec.loader.exec_module(module)
    return module


def _load_synthetic_backend() -> ModuleType:
    """Load the synthetic metrics backend as a module for unit tests."""

    spec = importlib.util.spec_from_file_location(
        "console_demo_synthetic_flow_backend",
        SYNTHETIC_BACKEND,
    )
    if spec is None or spec.loader is None:
        raise AssertionError("Unable to load console demo synthetic backend.")
    module = importlib.util.module_from_spec(spec)
    sys.modules["console_demo_synthetic_flow_backend"] = module
    spec.loader.exec_module(module)
    return module


def test_console_demo_dockerfile_uses_oracle_linux_fips_and_bundled_assets() -> None:
    """The local UI demo image should stay first-party and self-contained."""

    dockerfile = (DEMO_DIR / "Dockerfile").read_text(encoding="utf-8")

    assert "container-registry.oracle.com/os/oraclelinux:9-slim-fips" in dockerfile
    assert "COPY web/console/dist ./web/console/dist" in dockerfile
    assert "COPY examples/local-admin-console-demo/synthetic-flow-backend.py" in dockerfile
    assert "node_modules" not in dockerfile
    assert 'ENTRYPOINT ["/usr/local/bin/nats-sinks-console-demo"]' in dockerfile


def test_console_demo_config_serves_static_assets_and_fixture_data() -> None:
    """The demo config should wire the static SPA and synthetic fixture files."""

    config = (DEMO_DIR / "fixtures" / "console.json").read_text(encoding="utf-8")

    assert '"static_assets_path": "/opt/nats-sinks/web/console/dist"' in config
    assert (
        '"active_nats_sinks_config_path": "/opt/nats-sinks/demo/fixtures/nats-sinks-config.json"'
        in config
    )
    assert '"metrics_snapshot_path": "/var/lib/nats-sinks-console-demo/metrics.json"' in config
    assert '"allow_non_loopback_bind": true' in config


def test_console_demo_run_command_publishes_host_loopback_only() -> None:
    """Docker publish syntax must expose the demo only on host loopback."""

    module = _load_script()
    command = module.docker_run_command(
        image_tag="nats-sinks-console-demo:local",
        container_name="nats-sinks-console-demo-test",
        host_port=18765,
        password="local-demo-password",  # noqa: S106 - disposable unit-test argument.
    )

    assert "-p" in command
    assert "127.0.0.1:18765:8765" in command
    assert "NATS_SINKS_CONSOLE_DEMO_DYNAMIC=true" in command
    assert "NATS_SINKS_CONSOLE_DEMO_DYNAMIC_INTERVAL_SECONDS=1" in command
    assert "0.0.0.0:18765:8765" not in command


@pytest.mark.parametrize("timeout_seconds", [4.0, 601.0])
def test_console_demo_bounds_timeout(timeout_seconds: float) -> None:
    """The demo helper should reject unbounded wait settings."""

    module = _load_script()
    args = argparse.Namespace(
        image_tag="nats-sinks-console-demo:local",
        container_name="nats-sinks-console-demo-test",
        host_port=18765,
        timeout_seconds=timeout_seconds,
        build_timeout_seconds=900.0,
    )

    with pytest.raises(module.ConsoleDemoSmokeError, match="between 5 and 600"):
        module.validate_args(args)


def test_console_demo_frontend_build_command_is_fixed() -> None:
    """Frontend builds should be fixed argv lists with no shell construction."""

    module = _load_script()

    assert module.frontend_build_command() == ["npm", "run", "build"]
    assert module.docker_build_command("nats-sinks-console-demo:local") == [
        "docker",
        "build",
        "-f",
        str(DEMO_DIR / "Dockerfile"),
        "-t",
        "nats-sinks-console-demo:local",
        ".",
    ]


def test_console_demo_synthetic_backend_generates_non_constant_safe_metrics(tmp_path: Path) -> None:
    """The demo backend should create changing aggregate metrics without sentinels."""

    module = _load_synthetic_backend()
    first = module.generate_snapshot(tick=1, now=100.0)
    second = module.generate_snapshot(tick=2, now=101.0)

    assert second["generated_at_epoch_seconds"] > first["generated_at_epoch_seconds"]
    assert (
        second["counters"]["messages_written_total"] > first["counters"]["messages_written_total"]
    )
    rendered = str(second)
    assert "SECRET_SENTINEL" not in rendered

    output = tmp_path / "metrics.json"
    module.write_snapshot_atomic(second, output)
    assert output.read_text(encoding="utf-8").startswith("{")


def test_console_demo_smoke_extracts_metric_values() -> None:
    """The smoke helper should be able to verify changing metrics responses."""

    module = _load_script()
    payload = {
        "rows": [
            {"name": "messages_written_total", "value": 42.0},
            {"name": "messages_failed_total", "value": 1.0},
        ]
    }

    assert module.metric_value(payload, "messages_written_total") == 42.0
    assert module.metric_value(payload, "missing_metric") == 0.0


def test_console_demo_dynamic_environment_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    """Host-provided dynamic settings should be passed through only when bounded."""

    module = _load_script()
    monkeypatch.setenv("NATS_SINKS_CONSOLE_DEMO_DYNAMIC", "false")
    monkeypatch.setenv("NATS_SINKS_CONSOLE_DEMO_DYNAMIC_INTERVAL_SECONDS", "2")

    assert module.demo_dynamic_environment() == ("false", "2")

    monkeypatch.setenv("NATS_SINKS_CONSOLE_DEMO_DYNAMIC_INTERVAL_SECONDS", "0.1")
    with pytest.raises(module.ConsoleDemoSmokeError, match=r"between 0\.5 and 30"):
        module.demo_dynamic_environment()
