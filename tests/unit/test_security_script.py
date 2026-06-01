# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""Tests for local security-check hygiene."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_bandit_source_scan_is_warning_free() -> None:
    """Bandit suppressions should be reviewed without leaving warning noise."""

    bandit = shutil.which("bandit")
    if bandit is None:  # pragma: no cover - local dependency guard
        pytest.skip("bandit is required for the local security hygiene regression")

    result = subprocess.run(  # noqa: S603 - fixed local security scanner command.
        [bandit, "-q", "-r", "src"],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "WARNING" not in result.stderr
