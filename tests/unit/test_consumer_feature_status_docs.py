# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""Documentation guardrails for implemented NATS consumer feature pages."""

from __future__ import annotations

from pathlib import Path


def _read(path: str) -> str:
    return Path(path).read_text(encoding="utf-8")


def test_nats_consumer_feature_pages_are_not_labeled_as_open_evaluations() -> None:
    mkdocs = _read("mkdocs.yml")

    assert "InProgress Heartbeat: in-progress-evaluation.md" in mkdocs
    assert "Push Consumer Mode: push-consumer-evaluation.md" in mkdocs
    assert "Ordered Consumer Inspection: ordered-consumer-evaluation.md" in mkdocs
    assert "InProgress Evaluation:" not in mkdocs
    assert "Push Consumer Evaluation:" not in mkdocs
    assert "Ordered Consumer Evaluation:" not in mkdocs


def test_nats_consumer_feature_pages_state_implementation_status() -> None:
    in_progress = _read("docs/in-progress-evaluation.md")
    push = _read("docs/push-consumer-evaluation.md")
    ordered = _read("docs/ordered-consumer-evaluation.md")

    assert "# InProgress Heartbeat" in in_progress
    assert "Implementation status: available as a disabled-by-default runtime feature." in (
        in_progress
    )
    assert "first BackOff value" in in_progress

    assert "# Push Consumer Mode" in push
    assert "Implementation status: available as an opt-in runtime mode." in push

    assert "# Ordered Consumer Inspection" in ordered
    assert "Implementation status: available as the read-only" in ordered
    assert "Ordered consumers are not used for production sink writes." in ordered
