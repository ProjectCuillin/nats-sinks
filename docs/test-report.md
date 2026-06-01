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
| Overall result | Pass for issue `#456` service installer documentation and bug `#457` Oracle Linux slim installer validation |
| Report generated | 2026-06-01 issue `#456` / bug `#457` validation for `v0.4.4` |
| Project version | `0.4.3` development tree for the next release |
| Python version | 3.12.4 |
| Git revision checked | Issue branch with bug `#457` fix merged into service installer work |
| Live service details | No NATS, Oracle, or sink backend services contacted; Docker containers were used only for sanitized Debian and Oracle Linux installer validation |

This refresh covers the service deployment installer and documentation updates
for issue `#456`, plus the Oracle Linux slim package-manager regression fixed
under bug `#457`. It verifies that the single-command install guidance is pinned
to the latest released package, that the Local Admin Console service is installed
disabled by default, and that empty Debian and Oracle Linux container installs
can reach a working command-line and console service layout.

Bug `#457` was raised during validation after the Oracle Linux slim container
path failed without `dnf`. The fix now supports `microdnf`, installs Python
3.11 on Oracle Linux, creates the systemd unit directory when absent, and keeps
Debian behavior unchanged.

## Test Results

| Test Area | Command | Result |
| --- | --- | --- |
| Full local check | `scripts/check.sh` | Pass; included formatting, Ruff, mypy, version consistency, dependency manifest checks, backlog and bug report validation, Markdown link checks, full pytest suite with `1526 passed, 17 skipped`, focused sink checks with `143 passed`, documentation builds, sink/example validation, reduced multi-sink routing evidence, security checks, package build, SBOM generation, checksum generation, and Twine validation |
| Focused service and console tests | `python -m pytest tests/unit/test_systemd_install_script.py tests/unit/test_console_config.py tests/unit/test_console_auth.py tests/unit/test_console_api.py -q` | Pass; `33 passed` |
| Installer container validation | `python scripts/run-systemd-install-container-e2e.py --distro all --timeout-seconds 900` | Pass; Debian and Oracle Linux slim installs completed, service assets were installed, the console command was present, and first-admin creation succeeded in the local console database |
| Oracle Linux focused container validation | `python scripts/run-systemd-install-container-e2e.py --distro oracle-linux --timeout-seconds 900` | Pass; validated the `microdnf` / Python 3.11 installer path |
| Ruff focused check | `python -m ruff check tests/unit/test_systemd_install_script.py scripts/run-systemd-install-container-e2e.py` | Pass |
| Shell syntax check | `sh -n scripts/install-systemd.sh scripts/check-sinks.sh` | Pass |
| Markdown links | `python scripts/check-markdown-links.py` | Pass |
| Documentation build | `scripts/check-docs.sh` | Pass; MkDocs emitted the existing upstream Material warning only |

The validation intentionally used synthetic local configuration and generated
temporary container state. No live subjects, credentials, private endpoints,
wallet paths, certificate material, secret values, container identifiers, or
payload contents are retained in this report.

## Documentation Evidence

The following release-facing documentation was updated or validated:

- [Service Deployment](service-deployment.md)
- [Prometheus Observability](prometheus.md)
- [Release Process](release.md)
- [Testing](testing.md)

The changelog records issue `#456` under `Unreleased`.
