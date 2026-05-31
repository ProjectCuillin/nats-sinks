# Latest Test Report

This file is the canonical test report for the repository. It is intentionally
stored at a stable path and should be overwritten when a newer validation run is
performed. Do not create or commit timestamped copies of this report.

The report is sanitized. It must never contain server addresses, usernames,
passwords, tokens, certificate contents, private keys, Oracle wallet material,
full connection strings, sensitive subjects, sensitive payloads, container IDs,
generated database passwords, or full raw logs from live systems.

## Report Summary

| Field | Value |
| --- | --- |
| Overall result | Pass for metadata profile registry implementation validation |
| Report generated | 2026-05-31 issue `#365` validation for `v0.4.3` |
| Project version | `0.4.2` development tree for the next release |
| Python version | 3.12.4 |
| Git revision checked | Issue branch for metadata profile registry work |
| Live service details | None; this validation used local deterministic tests only |

This refresh covers the operator-defined mission metadata profile registry for
issue `#365` and the stale CLI registry expectation bug tracked as issue
`#391`. The validation confirms profile registry parsing, default and rule
validation, fail-closed header validation, DLQ-before-ACK behavior, registry
documentation, and full local release-readiness checks.

No unresolved code, documentation, or focused validation defects were found
during this pass.

## Test Results

| Test Area | Command | Result |
| --- | --- | --- |
| Focused profile and ACK tests | `python -m pytest tests/unit/test_mission_metadata.py tests/unit/test_metadata_profiles.py tests/unit/test_commit_then_ack_contract.py -q` | Pass; `106 passed` |
| CLI bug regression | `python -m pytest tests/unit/test_cli.py::test_cli_registry_always_exposes_first_party_connectors -q` | Pass; `1 passed` |
| Focused Ruff lint | `python -m ruff check src/nats_sinks/core/metadata_profiles.py src/nats_sinks/core/config.py src/nats_sinks/core/mission_metadata.py tests/unit/test_mission_metadata.py tests/unit/test_commit_then_ack_contract.py tests/unit/test_cli.py` | Pass |
| Markdown link policy | `python scripts/check-markdown-links.py` | Pass |
| Documentation build | `python -m mkdocs build --strict --site-dir /private/tmp/nats-sinks-mkdocs-check` | Pass; emitted the existing upstream Material for MkDocs warning about MkDocs 2.0 |
| Full local check | `scripts/check.sh` | Pass; included Ruff format and lint, mypy, version consistency, dependency manifest checks, backlog and bug report validation, Markdown link checks, full pytest suite, encryption checks, documentation checks, sink checks, security checks, package build, SBOM generation, checksum generation, and Twine validation |

The validation intentionally used synthetic local JSON and filesystem data. No
live subjects, credentials, generated database passwords, private endpoints,
wallet paths, certificate material, or container identifiers are retained in
this report.

## Documentation Evidence

The following release-facing documentation was updated or validated:

- [Mission Metadata](mission-metadata.md)
- [Configuration](configuration.md)
- [Security](security.md)

The changelog records issue `#365` and bug `#391` under `Unreleased`.
