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
| Overall result | Pass for focused catalogue manifest and review package validation |
| Report generated | 2026-05-31 issues `#367` and `#368` validation for `v0.4.3` |
| Project version | `0.4.2` development tree for the next release |
| Python version | 3.12.4 |
| Git revision checked | Issue branch for catalogue manifest and review package work |
| Live service details | None; this validation was deterministic and local-only |

This refresh covers the redacted catalogue manifest export helper and the
disabled-by-default review package writer sink. The validation confirms that
the manifest helper emits redacted configuration-derived data without querying
destinations or exporting payloads, and that the review package writer creates
deterministic filesystem evidence packages only when explicitly enabled.

No unresolved code, documentation, or focused validation defects were found
during this pass.

## Test Results

| Test Area | Command | Result |
| --- | --- | --- |
| Catalogue and review package tests | `python -m pytest tests/unit/test_catalog_manifest.py tests/unit/test_review_package_sink.py -q` | Pass, `8 passed` |
| Focused linting | `python -m ruff check src/nats_sinks/core/catalog_manifest.py src/nats_sinks/cli/main.py src/nats_sinks/review_package tests/unit/test_catalog_manifest.py tests/unit/test_review_package_sink.py src/nats_sinks/__init__.py` | Pass |
| Documentation build | `python -m mkdocs build --strict --site-dir /private/tmp/nats-sinks-mkdocs-check` | Pass; emitted the existing upstream Material for MkDocs warning about MkDocs 2.0 |

The validation intentionally used synthetic local JSON and filesystem data. No
live subjects, credentials, generated database passwords, private endpoints,
wallet paths, certificate material, or container identifiers are retained in
this report.

## Documentation Evidence

The following release-facing documentation was updated or validated:

- [Catalogue Manifest Export](catalogue-manifest.md)
- [Review Package Writer Sink](review-package-sink.md)
- [CLI](cli.md)

The changelog records issues `#367` and `#368` under `Unreleased`.
