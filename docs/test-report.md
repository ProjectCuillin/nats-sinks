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
| Overall result | Pass for issue `#467` packaged Local Admin Console static assets |
| Report generated | 2026-06-01 issue `#467` validation for `v0.4.4` |
| Project version | `0.4.3` development tree for the next release |
| Python version | 3.12.4 |
| Git revision checked | Issue branch for packaged Local Admin Console static assets |
| Live service details | No live services contacted; validation is intentionally offline |

This refresh covers packaged Local Admin Console static assets for issue
`#467`. It verifies that production `nats-sinks[console]` installs can serve
the built React console from the optional Python package when
`static_assets_path` is omitted, while explicit local static asset directories
still override the packaged bundle for development or reviewed custom bundles.
It also re-validates the Oracle Linux 9 slim FIPS demo image, loopback-only
host publishing, demo admin bootstrap, local synthetic metrics backend,
same-origin static frontend serving, health/bootstrap/login/status/config/
metrics/graph/sink/alert/report/audit endpoint checks, default cleanup,
production frontend build, and Playwright browser tests. The demo uses
synthetic local data and does not connect to live NATS, Oracle Database,
Oracle MySQL Database, Oracle NoSQL Database, Oracle Coherence Community
Edition, HTTP endpoints, object stores, or any sink destination.

## Test Results

| Test Area | Command | Result |
| --- | --- | --- |
| Full local check | `scripts/check.sh` | Pass; included formatting, Ruff, mypy, version consistency, dependency manifest checks, backlog and bug report validation, Markdown link checks, full pytest suite with `1549 passed, 17 skipped`, focused sink checks with `143 passed`, documentation builds, sink/example validation, reduced multi-sink routing evidence, security checks, package build, SBOM generation, checksum generation, and Twine validation |
| Local console demo container smoke | `python scripts/run-console-demo-container-smoke.py --timeout-seconds 120 --build-timeout-seconds 1200` | Pass; built the frontend bundle, built the local demo image, started the console on host loopback, verified static frontend/API/report/audit/redaction behavior, proved synthetic metrics changed, and cleaned up by default |
| Package build | `python -m build` and `python -m zipfile -l dist/nats_sinks-0.4.3-py3-none-any.whl` | Pass; built wheel and sdist cleanly and verified `nats_sinks/console/static/index.html` plus bundled console assets are present in the wheel |
| Frontend build | `cd web/console && npm run build` | Pass; TypeScript build and Vite production bundle succeeded |
| Frontend browser tests | `cd web/console && npm run test:ui` | Pass; Playwright Chromium suite passed with `4 passed` |
| Focused console backend/demo tests | `python -m pytest tests/unit/test_console_api.py tests/unit/test_console_config.py tests/unit/test_console_auth.py tests/unit/test_console_adapters.py tests/unit/test_console_demo_container.py tests/unit/test_systemd_install_script.py -q` | Pass; `53 passed` |
| Console API package-asset tests | `python -m pytest tests/unit/test_console_api.py -q` | Pass; `11 passed` |
| Console lint | `python -m ruff check src/nats_sinks/console/api.py tests/unit/test_console_api.py` | Pass |
| Markdown links | `python scripts/check-markdown-links.py` | Pass |
| Documentation build | `scripts/check-docs.sh` | Pass; MkDocs emitted the existing upstream Material warning only |

The validation intentionally used fixture-backed console configuration,
metrics artifacts, and frontend API fixtures only. Sentinel strings
representing passwords, tokens, private keys, payloads, and DSNs were included
in fixtures and verified absent from rendered browser output and demo API/report
payloads. No live subjects, credentials, private endpoints, wallet paths,
certificate material, secret values, container identifiers, or payload contents
are retained in this report.

## Documentation Evidence

The following release-facing documentation was updated or validated:

- [nats-sinks Local Admin Console](local-admin-console.md)
- [Service Deployment](service-deployment.md)
- [Testing](testing.md)

The changelog records issue `#467` under `Unreleased`.
