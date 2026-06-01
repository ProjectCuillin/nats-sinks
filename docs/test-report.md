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
| Overall result | Pass for issue `#469` release-time Oracle Database version matrix controls |
| Report generated | 2026-06-01 issue `#469` validation for `v0.4.4` |
| Project version | `0.4.3` development tree for the next release |
| Python version | 3.12.4 |
| Git revision checked | Issue branch for Oracle Database version matrix release certification |
| Live service details | A release-style Oracle Database matrix run was attempted against the configured public Oracle Database Free 23ai image; the local Docker daemon became unresponsive during image cleanup, so no successful live Oracle Database version certification is claimed in this report. |

This refresh covers release-time Oracle Database version matrix controls for
issue `#469` and the cleanup-timeout regression found during validation in bug
`#470`. It verifies that maintainers can keep approved local Oracle Database
image references in an ignored file, select all runnable configured matrix
entries with `--include available`, force fresh pulls for release validation,
require every selected entry to reach `tested`, and remove refreshed images
after the run unless explicitly preserved. The validation does not claim that
all Oracle Database versions were live-tested on this workstation; older
versions still require operator-built or internally mirrored images, and the
attempted live run was blocked by local Docker cleanup behavior.

## Test Results

| Test Area | Command | Result |
| --- | --- | --- |
| Full local check | `scripts/check.sh` | Pass; included formatting, Ruff, mypy, version consistency, dependency manifest checks, backlog and bug report validation, Markdown link checks, full pytest suite with `1558 passed, 17 skipped`, focused sink checks with `143 passed`, documentation builds, sink/example validation, reduced multi-sink routing evidence, security checks, package build, SBOM generation, checksum generation, and Twine validation |
| Oracle Database version matrix inventory | `python scripts/run-oracle-db-version-matrix.py --list` | Pass; listed all configured matrix entries without starting Docker |
| Oracle Database version matrix dry run | `python scripts/run-oracle-db-version-matrix.py --include available --dry-run` | Pass; selected currently configured runnable entries and wrote sanitized evidence without starting Docker |
| Oracle Database version matrix release-style live attempt | `python scripts/run-oracle-db-version-matrix.py --include available --fresh-pull --require-tested --timeout-seconds 900` | Attempted; local Docker cleanup timed out while removing the selected image, so no live Oracle Database certification pass is claimed. Bug `#470` was raised and fixed so cleanup timeouts no longer mask the underlying matrix result. |
| Focused matrix and release-gate tests | `python -m pytest tests/unit/test_oracle_db_version_matrix.py tests/unit/test_container_e2e_suite.py -q` | Pass; `40 passed` |
| Matrix cleanup regression test | `python -m pytest tests/unit/test_oracle_db_version_matrix.py -q -k cleanup_timeout` | Pass; proves image cleanup timeout no longer masks the sanitized matrix result |
| Matrix lint | `python -m ruff check scripts/run-oracle-db-version-matrix.py tests/unit/test_oracle_db_version_matrix.py tests/unit/test_container_e2e_suite.py` | Pass |
| Markdown links | `python scripts/check-markdown-links.py` | Pass |
| Documentation build | `scripts/check-docs.sh` | Pass; MkDocs emitted the existing upstream Material warning only |

No Oracle binaries, private registry names, generated passwords, wallet
material, full connection strings, raw Docker logs, container IDs, or live
payloads are retained in this report. The local image-reference mechanism is
documented under `.local/` so private image names remain outside Git.

## Documentation Evidence

The following release-facing documentation was updated or validated:

- [Oracle Database Version Matrix](oracle-database-version-matrix.md)
- [Testing](testing.md)
- [Release Process](release.md)

The changelog records issue `#469` under `Unreleased`.
