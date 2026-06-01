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
| Overall result | Pass for issue `#440` Local Admin Console phase-1 pages and reports |
| Report generated | 2026-06-01 issue `#440` validation for `v0.4.4` |
| Project version | `0.4.3` development tree for the next release |
| Python version | 3.12.4 |
| Git revision checked | Issue branch for Local Admin Console phase-1 pages and reports |
| Live service details | No live services contacted; validation is intentionally offline |

This refresh covers the Local Admin Console phase-1 pages and reports for
issue `#440`. It verifies the operational pages, local alert actions, redacted
report endpoints, audit evidence, production frontend build, and Playwright
browser tests for classification banners, login, graph navigation, sinks,
metrics, alerts, reports, unauthorized state handling, and sentinel secret
non-rendering. The browser tests use synthetic same-origin API fixtures and do
not connect to NATS, Oracle Database, Oracle MySQL Database, Oracle NoSQL
Database, Oracle Coherence Community Edition, HTTP endpoints, object stores, or
any sink destination.

## Test Results

| Test Area | Command | Result |
| --- | --- | --- |
| Full local check | `scripts/check.sh` | Pass; included formatting, Ruff, mypy, version consistency, dependency manifest checks, backlog and bug report validation, Markdown link checks, full pytest suite with `1536 passed, 17 skipped`, focused sink checks with `143 passed`, documentation builds, sink/example validation, reduced multi-sink routing evidence, security checks, package build, SBOM generation, checksum generation, and Twine validation |
| Frontend build | `cd web/console && npm run build` | Pass; TypeScript build and Vite production bundle succeeded |
| Frontend browser tests | `cd web/console && npm run test:ui` | Pass; Playwright Chromium suite passed with `4 passed` |
| Focused console backend tests | `python -m pytest tests/unit/test_console_adapters.py tests/unit/test_console_api.py tests/unit/test_console_auth.py tests/unit/test_console_config.py -q` | Pass; `34 passed` |
| Console lint | `python -m ruff check src/nats_sinks/console/auth.py src/nats_sinks/console/api.py tests/unit/test_console_adapters.py` | Pass |
| Markdown links | `python scripts/check-markdown-links.py` | Pass |
| Documentation build | `scripts/check-docs.sh` | Pass; MkDocs emitted the existing upstream Material warning only |

The validation intentionally used fixture-backed console configuration,
metrics artifacts, and frontend API fixtures only. Sentinel strings
representing passwords, tokens, private keys, payloads, and DSNs were included
in fixtures and verified absent from rendered browser output. No live subjects,
credentials, private endpoints, wallet paths, certificate material, secret
values, container identifiers, or payload contents are retained in this report.

## Documentation Evidence

The following release-facing documentation was updated or validated:

- [nats-sinks Local Admin Console](local-admin-console.md)

The changelog records issue `#440` under `Unreleased`.
