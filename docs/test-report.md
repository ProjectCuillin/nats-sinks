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
| Overall result | Pass for the focused NATS JetStream FIPS test-service validation |
| Report generated | 2026-05-31 issue `#379` validation for `v0.4.3` |
| Project version | `0.4.2` development tree for the next release |
| Python version | 3.12.4 |
| Git revision checked | Issue branch for `#379`, with managed bug fixes `#381` and `#382` |
| Live NATS details | Local Docker smoke test used a temporary NATS JetStream container; no service identifiers are recorded |
| Live sink details | File sink wrote synthetic local smoke-test output; generated paths and identifiers are not recorded |

This refresh covers issue `#379`, which adds an optional first-party NATS
JetStream test-service image based on Oracle Linux 9 slim FIPS. The image pins
NATS Server `v2.14.1`, verifies upstream SHA-256 checksums during the Docker
build, runs as a non-root user, and is selectable from the local Docker smoke
runner.

Two defects were found and fixed during validation:

- Issue `#381`: the Docker local smoke runner now converts Docker build
  timeouts into concise `SmokeTestError` output instead of an operator-facing
  traceback.
- Issue `#382`: the NATS JetStream FIPS Dockerfile no longer installs a
  conflicting `curl-minimal` package on the Oracle Linux 9 slim FIPS base.

No unresolved code, documentation, or focused container validation defects were
found during this pass.

## Test Results

| Test Area | Command | Result |
| --- | --- | --- |
| Focused Docker asset coverage | `python -m pytest tests/unit/test_docker_assets.py -q` | Pass, `17 passed` |
| Smoke runner syntax check | `python -m py_compile scripts/run-docker-local-smoke.py` | Pass |
| NATS FIPS image build | `docker build --progress=plain --pull -f examples/nats-jetstream-fips-test/Dockerfile -t nats-sinks-nats-jetstream-fips-test:local examples/nats-jetstream-fips-test` | Pass |
| First-party NATS local smoke | `python scripts/run-docker-local-smoke.py --message-count 3 --timeout-seconds 180 --build-timeout-seconds 900 --build-first-party-nats-image --skip-project-image-build` | Pass; persisted `3` synthetic messages |
| Documentation build | `python -m mkdocs build --strict` | Pass; emitted the existing upstream Material for MkDocs warning about MkDocs 2.0 |

The validation intentionally used synthetic test messages. No live subjects,
credentials, generated database passwords, private endpoints, wallet paths,
certificate material, or container identifiers are retained in this report.

## Container Evidence

| Asset | Evidence |
| --- | --- |
| NATS JetStream FIPS test service | Uses `container-registry.oracle.com/os/oraclelinux:9-slim-fips` as the only base image |
| NATS Server release | Pins `v2.14.1` with reviewed checksums for `linux-amd64` and `linux-arm64` |
| Runtime posture | Runs as UID/GID `10001`, enables JetStream through a local config file, and does not bake credentials, TLS material, private endpoints, subjects, or payloads into the image |
| Local smoke runner | Keeps the public NATS image as the developer default and adds an explicit first-party FIPS image selector for controlled local evidence |

## Documentation Evidence

The following release-facing documentation was updated or validated:

- [Local Docker Image And NATS Test Stack](docker.md)
- [NATS JetStream FIPS Test Service](nats-jetstream-test-container.md)
- [Third-Party Test Service Image Review](third-party-service-images.md)
- [Production Container Hardening](container-hardening.md)
- [Testing](testing.md)

The changelog records issue `#379` and managed bug fixes `#381` and `#382`
under `Unreleased`.
