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
| Overall result | Pass for issue `#341` rendered service-discovery configuration validation |
| Report generated | 2026-06-01 issue `#341` validation for `v0.4.4` |
| Project version | `0.4.3` development tree for the next release |
| Python version | 3.12.4 |
| Git revision checked | Issue branch for rendered service-discovery configuration validation |
| Live service details | No live services contacted; validation is intentionally offline |

This refresh covers the offline rendered service-discovery configuration
validation added for issue `#341`. It verifies that pre-rendered configuration
files continue to use the normal `nats-sink validate` path and that optional
review metadata can be checked without contacting Consul, Kubernetes, NATS,
Oracle Database, or any sink destination.

No live service defect was found, so no managed bug was raised.

## Test Results

| Test Area | Command | Result |
| --- | --- | --- |
| Full local check | `scripts/check.sh` | Pass; included formatting, Ruff, mypy, version consistency, dependency manifest checks, backlog and bug report validation, Markdown link checks, full pytest suite with `1488 passed, 17 skipped`, focused sink checks with `143 passed`, documentation builds, sink/example validation, reduced multi-sink routing evidence, security checks, package build, SBOM generation, checksum generation, and Twine validation |
| Rendered config focused tests | `python -m pytest tests/unit/test_rendered_config_validation.py tests/unit/test_cli.py tests/unit/test_secret_store_and_service_discovery_docs.py tests/unit/test_service_registration_assets.py -q` | Pass; `36 passed` |
| Ruff focused check | `python -m ruff check src/nats_sinks/core/rendered_config.py src/nats_sinks/cli/main.py tests/unit/test_rendered_config_validation.py` | Pass |
| Mypy focused check | `python -m mypy src/nats_sinks/core/rendered_config.py src/nats_sinks/cli/main.py` | Pass |
| Documentation build | `python -m mkdocs build --strict` | Pass |
| Backlog dry-run | `python scripts/sync-backlog-issues.py --dry-run` | Pass; validated managed backlog data without changing live issues |

The validation intentionally used synthetic local configuration and metadata
fixtures. No live subjects, credentials, private endpoints, wallet paths,
certificate material, secret values, or payload contents are retained in this
report.

## Documentation Evidence

The following release-facing documentation was updated or validated:

- [CLI](cli.md)
- [Configuration](configuration.md)
- [Service Registration And Discovery](service-discovery.md)
- [Testing](testing.md)

The changelog records issue `#341` under `Unreleased`.
