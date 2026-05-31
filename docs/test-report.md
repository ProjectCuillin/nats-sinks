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
| Overall result | Pass |
| Report generated | 2026-05-31 Oracle Linux 9 slim FIPS first-party container base-image audit for `v0.4.3` |
| Project version | `0.4.2` development tree for the next release |
| Python version | 3.12.4 |
| Git revision checked | Branch `issue-374-oracle-linux-fips-container-base-audit`, to be merged back into `release-v0.4.3` |
| Live NATS details | Local Docker smoke test used a temporary NATS JetStream container; no service identifiers are recorded |
| Live Oracle Database details | Environment-gated live tests skipped unless explicitly enabled |
| Live Oracle MySQL details | Local Oracle MySQL test container smoke passed; generated credentials and identifiers are not recorded |
| Live Oracle NoSQL details | Environment-gated live tests skipped unless explicitly enabled |
| Live Oracle Coherence details | Local Oracle Coherence Community Edition test backend smoke passed; generated identifiers are not recorded |
| Live S3-compatible object storage details | Environment-gated live tests skipped unless explicitly enabled |
| Container e2e details | Root Docker smoke, Oracle MySQL container smoke, HTTP NGINX e2e, Oracle Coherence smoke, and PyPI artifact validation container checks passed locally |

This refresh covers issue `#374`, which audits first-party container assets and
migrates repository-built images to Oracle Linux 9 slim FIPS. The root
`nats-sinks` image, Oracle MySQL Database test container, Oracle Coherence
Community Edition test backend, HTTP NGINX FIPS test endpoint, and
post-release PyPI validation image now share the same first-party FIPS
base-image invariant.

The documentation also records the boundary for third-party service images
that this repository uses as external local test dependencies, including the
public NATS image, Oracle's Oracle NoSQL Database KVLite image, and the legacy
developer Oracle Database Compose image. Those images are not rebuilt by this
repository and must be reviewed separately before controlled-environment use.
Follow-up issue `#375` tracks the feasibility review for replacing or
retaining those external service images.

No unresolved code, documentation, packaging, or container validation defects
were found during this pass.

## Core And Repository Validation

| Check | Result |
| --- | --- |
| Ruff format | Pass, `301` files already formatted after one focused formatting update |
| Ruff lint | Pass |
| Mypy | Pass, no issues in `127` source files |
| Version metadata consistency | Pass for `0.4.2` development metadata |
| Dependency manifests | Pass, manifest files up to date |
| Backlog metadata | Pass, `157` backlog items validated |
| Bug report metadata | Pass, `102` bug reports validated |
| PyPI-facing Markdown links | Pass |
| Documentation builds | Pass for Read the Docs and GitHub Pages MkDocs builds |
| Security checks | Pass; existing reviewed `nosec` warnings remained non-blocking |
| Package build | Pass, source distribution and wheel built from the current tree |
| SBOM and checksums | Pass, CycloneDX JSON/XML and checksum manifest generated |

The documentation build emitted the existing upstream Material for MkDocs
warning about MkDocs 2.0. The repository checks remained passing.

## Test Results

| Test Area | Command | Result |
| --- | --- | --- |
| Focused container asset unit coverage | `python -m pytest tests/unit/test_docker_assets.py tests/unit/test_oracle_mysql_test_container.py tests/unit/test_oracle_coherence_test_container.py tests/unit/test_http_nginx_test_container.py tests/unit/test_pypi_release_container_validation.py -q` | Pass, `70 passed` |
| Main repository test suite | `scripts/check.sh` | Pass, `1339 passed, 17 skipped` |
| Commit, encryption, file, and Oracle sink subset | run by `scripts/check.sh` | Pass, `142 passed` |
| Sink certification and example validation | `scripts/check-sinks.sh` through `scripts/check.sh` | Pass, `235 passed` plus configuration validation for file, Oracle Database, Oracle MySQL Database, Oracle NoSQL Database, Oracle Coherence Community Edition, fan-out, Foundry, Gotham, HTTP, and S3 examples |
| Root local Docker smoke | `python scripts/run-docker-local-smoke.py --message-count 3` | Pass; the FIPS-based local image persisted `3` fake file-sink messages after NATS JetStream delivery |
| Oracle MySQL container smoke | `python scripts/run-oracle-mysql-container-smoke.py --timeout-seconds 300` | Pass; the FIPS-based Oracle MySQL test container started, accepted one synthetic record, returned it, and cleaned up |
| HTTP sink NGINX container e2e | `python scripts/run-http-sink-nginx-e2e.py --timeout-seconds 180 --message-count 3` | Pass; the Oracle Linux 9 slim FIPS NGINX endpoint accepted fake HTTP sink events and exposed sanitized request evidence |
| Oracle Coherence container smoke | `python scripts/run-oracle-coherence-container-smoke.py --timeout-seconds 300` | Pass; the FIPS-based Oracle Coherence Community Edition test backend stored and returned one fake JSON key/value entry |
| PyPI artifact validation container | `python scripts/run-pypi-release-container-validation.py --version latest --timeout-seconds 900` | Pass; the FIPS-based temporary validation image installed the latest public package, version `0.4.2`, from PyPI and ran artifact-level checks |

The skipped tests are the existing environment-gated live NATS, Oracle
Database, Oracle MySQL, Oracle NoSQL Database, Oracle Coherence Community
Edition, S3-compatible object storage, and push-consumer integration tests.
They require explicit operator-provided services or environment flags and were
not implicitly run by the default release-preparation check.

## Container Base-Image Evidence

| First-Party Asset | Evidence |
| --- | --- |
| Root `Dockerfile` | Uses `container-registry.oracle.com/os/oraclelinux:9-slim-fips`, runs as UID/GID `10001`, declares no image-level healthcheck, and keeps runtime paths mountable |
| Oracle MySQL test container | Uses `container-registry.oracle.com/os/oraclelinux:9-slim-fips`, installs Oracle MySQL Community Server from Oracle package repositories, and keeps generated test credentials outside the image |
| Oracle Coherence test backend | Uses `container-registry.oracle.com/os/oraclelinux:9-slim-fips` for both build and runtime stages through the shared `ORACLE_LINUX_BASE_IMAGE` argument |
| HTTP NGINX test endpoint | Already used `container-registry.oracle.com/os/oraclelinux:9-slim-fips`; the invariant remains covered by focused unit and live e2e checks |
| PyPI artifact validation image | Renders a temporary Dockerfile from `container-registry.oracle.com/os/oraclelinux:9-slim-fips` and removes the temporary image/container by default |

All test data is synthetic. No live subjects, credentials, generated database
passwords, private endpoints, wallet paths, certificate material, or container
identifiers are retained in this report.

## Documentation Evidence

The following release-facing documentation was updated or validated:

- [Production Container Hardening](container-hardening.md)
- [Local Docker Image And NATS Test Stack](docker.md)
- [Oracle MySQL Test Database Container](oracle-mysql-test-container.md)
- [Oracle Coherence Community Edition Test Backend](oracle-coherence-test-container.md)
- [Oracle NoSQL Database Test Backend](oracle-nosql-test-container.md)
- [Testing](testing.md)
- [Publishing](publishing.md)
- [Release Process](release.md)
- [Operations](operations.md)
- [Security](security.md)
- [Available Today](available-today.md)
- [Oracle MySQL Sink](mysql-sink.md)
- [Project Index](index.md)

The changelog records the issue `#374` hardening change under `Unreleased`.
