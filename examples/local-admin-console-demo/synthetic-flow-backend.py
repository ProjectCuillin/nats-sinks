#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
"""Generate bounded synthetic metrics for the local console demo.

This helper is deliberately small and local. It does not connect to NATS,
does not call any sink, and does not observe real payloads or subjects. It
only writes a synthetic metrics snapshot so the demo UI has changing data for
manual review.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

DEFAULT_OUTPUT = Path("/var/lib/nats-sinks-console-demo/metrics.json")
MIN_INTERVAL_SECONDS = 0.5
MAX_INTERVAL_SECONDS = 30.0
MAX_SEED_TICK = 1_000_000


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse bounded synthetic backend arguments."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--interval-seconds", type=float, default=1.0)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--seed-tick", type=int, default=0)
    return parser.parse_args(argv)


def validate_args(args: argparse.Namespace) -> None:
    """Fail closed on unbounded demo settings."""

    if not args.output.is_absolute():
        raise ValueError("--output must be an absolute path inside the demo container.")
    if args.interval_seconds < MIN_INTERVAL_SECONDS or args.interval_seconds > MAX_INTERVAL_SECONDS:
        raise ValueError("--interval-seconds must be between 0.5 and 30.")
    if args.seed_tick < 0 or args.seed_tick > MAX_SEED_TICK:
        raise ValueError("--seed-tick must be between 0 and 1000000.")


def generate_snapshot(*, tick: int, now: float) -> dict[str, Any]:
    """Return one synthetic, non-constant metrics snapshot."""

    bounded_tick = max(0, tick)
    wave = math.sin(bounded_tick / 3.0)
    batch_size = 8 + (bounded_tick % 13)
    fetched = 1_000 + (bounded_tick * 17) + int((wave + 1.0) * 6)
    prepared = fetched - (bounded_tick % 3)
    written = max(0, prepared - 2 - (bounded_tick % 4))
    acked = max(0, written - (bounded_tick % 2))
    failed = 1 + (bounded_tick % 3)
    dlq = 1 + (bounded_tick // 4)
    sink_errors = bounded_tick % 3
    ack_errors = bounded_tick % 2
    policy_rejected = bounded_tick % 5
    authenticity_rejected = bounded_tick % 4
    current_batches = 1 + (bounded_tick % 4)
    duration_count = 10 + bounded_tick
    duration_mean = 0.015 + ((bounded_tick % 9) * 0.004)

    return {
        "schema": "nats_sinks.metrics.snapshot.v1",
        "namespace": "nats_sinks",
        "generated_at_epoch_seconds": float(now),
        "counters": {
            "messages_fetched_total": fetched,
            "messages_prepared_total": prepared,
            "messages_written_total": written,
            "messages_acked_total": acked,
            "messages_nacked_total": bounded_tick // 6,
            "messages_failed_total": failed,
            "messages_dlq_total": dlq,
            "sink_batches_written_total": max(1, written // max(batch_size, 1)),
            "sink_write_errors_total": sink_errors,
            "ack_errors_total": ack_errors,
            "policy_messages_passed_total": max(0, prepared - policy_rejected),
            "policy_messages_rejected_total": policy_rejected,
            "message_authenticity_messages_passed_total": max(0, prepared - authenticity_rejected),
            "message_authenticity_messages_rejected_total": authenticity_rejected,
            "size_policy_messages_passed_total": max(0, prepared - (bounded_tick % 2)),
            "size_policy_messages_rejected_total": bounded_tick % 2,
            "fanout_messages_routed_total": max(0, written - 1),
            "fanout_messages_ack_blocked_total": bounded_tick % 3,
        },
        "gauges": {
            "last_sink_success_epoch_seconds": max(0.0, float(now) - 1.0),
            "last_success_timestamp": max(0.0, float(now) - 1.0),
            "current_in_progress_batches_active": current_batches,
            "current_batch_messages": batch_size,
            "current_priority_lanes_active": 2 + (bounded_tick % 3),
            "current_fanout_child_sinks_selected": 1 + (bounded_tick % 2),
        },
        "observations": {
            "sink_batch_write_duration_seconds": {
                "count": duration_count,
                "min": 0.01,
                "max": duration_mean + 0.035,
                "mean": duration_mean,
                "sum": round(duration_mean * duration_count, 6),
            },
            "message_ack_seconds": {
                "count": duration_count,
                "min": 0.002,
                "max": 0.015 + ((bounded_tick % 4) * 0.002),
                "mean": 0.005 + ((bounded_tick % 5) * 0.001),
                "sum": round((0.005 + ((bounded_tick % 5) * 0.001)) * duration_count, 6),
            },
        },
    }


def write_snapshot_atomic(snapshot: dict[str, Any], output: Path) -> None:
    """Write the synthetic snapshot atomically."""

    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(snapshot, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(output)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the synthetic metrics writer."""

    args = parse_args(argv)
    try:
        validate_args(args)
        tick = int(args.seed_tick)
        while True:
            write_snapshot_atomic(generate_snapshot(tick=tick, now=time.time()), args.output)
            if args.once:
                return 0
            tick += 1
            time.sleep(float(args.interval_seconds))
    except (OSError, ValueError) as exc:
        print(f"synthetic console backend failed: {exc}", flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
