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
| Overall result | Pass for issue `#459` Operations deployment-shape documentation |
| Report generated | 2026-06-01 issue `#459` validation for `v0.4.4` |
| Project version | `0.4.3` development tree for the next release |
| Python version | 3.12.4 |
| Git revision checked | Issue branch for Operations deployment-shape documentation |
| Live service details | No live services contacted; validation is intentionally offline |

This refresh covers the Operations deployment-shape documentation update for
issue `#459`. It verifies that the CLI command is documented as the local
testing/development shape and that systemd, container, Kubernetes, Helm, and
embedded Python deployment paths link directly to their detailed documentation.

## Test Results

| Test Area | Command | Result |
| --- | --- | --- |
| Full local check | `scripts/check.sh` | Pass; included formatting, Ruff, mypy, version consistency, dependency manifest checks, backlog and bug report validation, Markdown link checks, full pytest suite with `1529 passed, 17 skipped`, focused sink checks with `143 passed`, documentation builds, sink/example validation, reduced multi-sink routing evidence, security checks, package build, SBOM generation, checksum generation, and Twine validation |
| Focused Operations docs tests | `python -m pytest tests/unit/test_operations_deployment_shape.py tests/unit/test_kubernetes_examples.py::test_kubernetes_documentation_is_linked_from_public_docs -q` | Pass; `4 passed` |
| Ruff focused check | `python -m ruff check tests/unit/test_operations_deployment_shape.py` | Pass |
| Markdown links | `python scripts/check-markdown-links.py` | Pass |
| Documentation build | `scripts/check-docs.sh` | Pass; MkDocs emitted the existing upstream Material warning only |

The validation intentionally used static documentation checks only. No live
subjects, credentials, private endpoints, wallet paths, certificate material,
secret values, container identifiers, or payload contents are retained in this
report.

## Documentation Evidence

The following release-facing documentation was updated or validated:

- [Service Deployment](service-deployment.md)
- [Local Docker Image And NATS Test Stack](docker.md)
- [Production Container Hardening](container-hardening.md)
- [Kubernetes Deployment](kubernetes.md)
- [Helm Chart](helm.md)
- [Python Usage](python-usage.md)

The changelog records issue `#459` under `Unreleased`.
