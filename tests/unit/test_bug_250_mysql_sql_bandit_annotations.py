# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

"""Regression test for reviewed Oracle MySQL dynamic SQL annotations."""

from __future__ import annotations

from pathlib import Path


def test_mysql_upsert_sql_line_has_bandit_review_annotation() -> None:
    source = Path("src/nats_sinks/mysql/sql.py").read_text(encoding="utf-8")
    lines = source.splitlines()
    flagged_lines = [
        (index, line)
        for index, line in enumerate(lines)
        if 'insert into {quoted_table_name} ({column_list}) values ({placeholders}) "' in line
    ]

    assert flagged_lines
    for index, line in flagged_lines:
        assert "# noqa: S608" in line
        assert "# nosec" in line
        nearby_context = "\n".join(lines[max(0, index - 3) : index])
        assert "Identifiers are allow-list validated above" in nearby_context
