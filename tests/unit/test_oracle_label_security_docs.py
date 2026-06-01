# SPDX-FileCopyrightText: 2026 Johan Louwers <louwersj@gmail.com>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from nats_sinks.core.config import load_config

DOCS_DIR = Path("docs")
DEFENCE_DOC = DOCS_DIR / "use-cases" / "defence" / "oracle-label-security.md"
TARGET_DOC = DOCS_DIR / "use-cases" / "defence" / "oracle-label-security-test-target.md"
EXAMPLE_DIR = Path("examples/use-cases/defence/oracle-label-security")

_IP_LITERAL = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_BLOCKED_TERMS = (
    "private_key",
    "connection string",
    "token=",
    "bearer ",
    "-----begin",
    "-----end",
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _load_json(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as handle:
        data = json.load(handle)
    assert isinstance(data, dict)
    return data


def _walk_values(value: Any) -> list[str]:
    if isinstance(value, dict):
        values: list[str] = []
        for key, nested in value.items():
            values.append(str(key))
            values.extend(_walk_values(nested))
        return values
    if isinstance(value, list):
        values = []
        for nested in value:
            values.extend(_walk_values(nested))
        return values
    if isinstance(value, str):
        return [value]
    return []


def test_oracle_label_security_blueprint_is_discoverable() -> None:
    """The OLS blueprint should be linked from the public docs tree."""

    content = _read(DEFENCE_DOC)
    target_content = _read(TARGET_DOC)
    mkdocs_config = _read(Path("mkdocs.yml"))
    use_cases_index = _read(DOCS_DIR / "use-cases" / "index.md")
    defence_index = _read(DOCS_DIR / "use-cases" / "defence" / "index.md")
    oracle_sink = _read(DOCS_DIR / "oracle-sink.md")
    security_profile = _read(DOCS_DIR / "security-label-profile.md")
    testing = _read(DOCS_DIR / "testing.md")

    assert "```mermaid" in content
    assert "commit-then-ACK" in content
    assert "does not create Oracle Label Security policies" in content
    assert "Oracle Database security administrator" in content
    assert "v0.4.4 Row-Label Mapping Decision" in content
    assert "first-party Oracle sink row-label mapping code" in content
    assert "deferred" in content
    assert "Oracle Label Security Integration Test Target" in target_content
    assert "does not create Oracle Label Security policies" in target_content
    assert "unblocks the design work" in target_content
    assert "oracle-label-security.md" in mkdocs_config
    assert "oracle-label-security-test-target.md" in mkdocs_config
    assert "(defence/oracle-label-security.md)" in use_cases_index
    assert "(defence/oracle-label-security-test-target.md)" in use_cases_index
    assert "(oracle-label-security.md)" in defence_index
    assert "(oracle-label-security-test-target.md)" in defence_index
    assert "Oracle Label Security With Oracle Database" in oracle_sink
    assert "Oracle Label Security Integration Test Target" in oracle_sink
    assert "row-label binding remains deferred" in oracle_sink
    assert "Oracle Label Security With Oracle Database" in security_profile
    assert "run-oracle-label-security-target-check.py" in testing


def test_oracle_label_security_json_fixtures_are_valid_and_synthetic() -> None:
    """Public OLS fixtures must stay fake, bounded, and JSON-valid."""

    normalized = _load_json(EXAMPLE_DIR / "normalized-event.json")
    expected_row = _load_json(EXAMPLE_DIR / "expected-oracle-row.json")
    mapping = _load_json(EXAMPLE_DIR / "row-label-mapping.json")

    assert normalized["event_id"].startswith("SYN-")
    assert normalized["security_labels"]["classification"] == "NATO SECRET"
    assert normalized["security_labels"]["extensions"]["ols_mapping_hint"] == (
        "synthetic-secret-mission"
    )
    assert expected_row["columns"]["SECURITY_LABELS_JSON"]["profile"] == (
        "nats-sinks.security-label.v1"
    )
    assert expected_row["oracle_label_security"]["managed_by"] == (
        "database-security-administrator"
    )
    assert mapping["synthetic"] is True
    assert mapping["failure_behavior"]["unknown_mapping"] == "fail_closed_before_ack"

    for path in EXAMPLE_DIR.glob("*.json"):
        text_values = "\n".join(_walk_values(_load_json(path))).lower()
        assert not _IP_LITERAL.search(text_values)
        for blocked in _BLOCKED_TERMS:
            assert blocked not in text_values


def test_oracle_label_security_example_config_is_valid() -> None:
    """The example config should remain compatible with normal config parsing."""

    config = load_config(EXAMPLE_DIR / "oracle-sink-config.json", env_overrides=False)

    assert config.sink.type == "oracle"
    assert config.security_labels.enabled is True
    assert config.security_labels.default["classification"] == "NATO SECRET"
    assert config.delivery.ack_policy == "after_sink_commit"
