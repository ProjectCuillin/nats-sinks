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
| Overall result | Pass for focused Oracle Database version matrix validation |
| Report generated | 2026-05-31 issue `#377` validation for `v0.4.3` |
| Project version | `0.4.2` development tree for the next release |
| Python version | 3.12.4 |
| Git revision checked | Issue branch for Oracle Database version matrix work |
| Live service details | None; this validation used deterministic unit tests and a dry-run matrix plan |

This refresh covers the opt-in Oracle Database version compatibility matrix.
The validation confirms matrix inventory parsing, explicit image-reference
validation, random local credential and port handling, generated runtime-user
bootstrap command construction, single-instance Docker command construction,
cleanup defaults, dry-run evidence generation, and sanitized output. Live
Oracle Database containers were not started in this focused pass; live matrix
runs remain explicitly gated by operator-selected image references and Docker
availability.

No unresolved code, documentation, or focused validation defects were found
during this pass.

## Test Results

| Test Area | Command | Result |
| --- | --- | --- |
| Oracle Database matrix inventory | `python scripts/run-oracle-db-version-matrix.py --list --json` | Pass |
| Oracle Database matrix tests | `python -m pytest tests/unit/test_oracle_db_version_matrix.py -q` | Pass, `14 passed` |
| Oracle Database matrix plus container gate guard tests | `python -m pytest tests/unit/test_container_e2e_suite.py tests/unit/test_oracle_db_version_matrix.py -q` | Pass, `21 passed` |
| Oracle Database matrix dry run | `python scripts/run-oracle-db-version-matrix.py --include oracle-free-26ai --image-ref oracle-free-26ai=registry.example.invalid/oracle/database-free:26.1.0 --dry-run --evidence-file .local/oracle-db-version-matrix/issue-377-dry-run-report.json` | Pass |
| Focused linting | `python -m ruff check scripts/run-oracle-db-version-matrix.py tests/unit/test_oracle_db_version_matrix.py` | Pass |
| Markdown link policy | `python scripts/check-markdown-links.py` | Pass |
| Documentation build | `python -m mkdocs build --strict --site-dir /private/tmp/nats-sinks-mkdocs-check` | Pass; emitted the existing upstream Material for MkDocs warning about MkDocs 2.0 |

The validation intentionally used synthetic local JSON and filesystem data. No
live subjects, credentials, generated database passwords, private endpoints,
wallet paths, certificate material, or container identifiers are retained in
this report.

## Documentation Evidence

The following release-facing documentation was updated or validated:

- [Oracle Database Version Matrix](oracle-database-version-matrix.md)
- [Testing](testing.md)
- [Oracle Sink](oracle-sink.md)

The changelog records issue `#377` under `Unreleased`.
