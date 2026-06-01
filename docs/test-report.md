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
| Overall result | Pass for issue `#424` Oracle Database matrix validation and full local check |
| Report generated | 2026-06-01 issue `#424` validation for `v0.4.4` |
| Project version | `0.4.3` development tree for the next release |
| Python version | 3.12.4 |
| Git revision checked | Issue branch for Oracle Database version matrix follow-up |
| Live service details | No Oracle Database images were present locally; blocked-results and dry-run evidence used sanitized local files only |

This refresh covers the Oracle Database version matrix evidence model for issue
`#424` and the repository standard local check suite. It verifies that untested
Oracle Database entries produce explicit blocked evidence without exposing
private registry references or pretending a compatibility run passed.

No suitable Oracle Database container image was available locally for live
single-instance certification. No live compatibility defect was found, so no
managed bug was raised.

## Test Results

| Test Area | Command | Result |
| --- | --- | --- |
| Full local check | `scripts/check.sh` | Pass; included formatting, Ruff, mypy, version consistency, dependency manifest checks, backlog and bug report validation, Markdown link checks, full pytest suite with `1479 passed, 17 skipped`, focused sink checks with `143 passed`, documentation builds, sink/example validation, reduced multi-sink routing evidence, security checks, package build, SBOM generation, checksum generation, and Twine validation |
| Oracle Database version matrix unit tests | `python -m pytest tests/unit/test_oracle_db_version_matrix.py -q` | Pass; `17 passed` |
| Oracle Database full blocked-results evidence | `python scripts/run-oracle-db-version-matrix.py --include all --evidence-file /private/tmp/oracle-db-matrix-after.json` | Pass; single-instance entries reported `requires_image_ref`, Autonomous Database Free entries reported `requires_manual_config`, and all entries included sanitized blocked reasons |
| Oracle Database dry-run plan | `python scripts/run-oracle-db-version-matrix.py --include oracle-free-26ai --image-ref oracle-free-26ai=registry.example.invalid/oracle/database-free:26.1.0 --dry-run --evidence-file /private/tmp/oracle-db-matrix-dry-run.json` | Pass; validated the explicit-image plan without starting Docker |
| Ruff focused check | `python -m ruff check scripts/run-oracle-db-version-matrix.py tests/unit/test_oracle_db_version_matrix.py` | Pass |
| Mypy focused check | `python -m mypy scripts/run-oracle-db-version-matrix.py` | Pass |
| Documentation build | `python -m mkdocs build --strict` | Pass |

The validation intentionally used synthetic local evidence files. No live
subjects, credentials, generated database passwords, private endpoints, wallet
paths, certificate material, private image references, or container identifiers
are retained in this report.

## Documentation Evidence

The following release-facing documentation was updated or validated:

- [Mission Metadata](mission-metadata.md)
- [Oracle Database Version Matrix](oracle-database-version-matrix.md)
- [Testing](testing.md)

The changelog records issue `#424` under `Unreleased`.
