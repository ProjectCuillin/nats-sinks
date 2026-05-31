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
| Overall result | Pass for focused interoperability standards matrix documentation validation |
| Report generated | 2026-05-31 issue `#351` validation for `v0.4.3` |
| Project version | `0.4.2` development tree for the next release |
| Python version | 3.12.4 |
| Git revision checked | Issue branch for interoperability standards matrix work |
| Live service details | None; this validation was documentation-only |

This refresh covers the Defence And Mission Support interoperability standards
matrix. The validation confirms that the new documentation page is linked from
the Defence And Mission Support navigation, maps public high-level standards
to support boundaries, and builds without adding runtime changes.

No unresolved code, documentation, or focused validation defects were found
during this pass.

## Test Results

| Test Area | Command | Result |
| --- | --- | --- |
| Markdown link policy | `python scripts/check-markdown-links.py` | Pass |
| Documentation build | `python -m mkdocs build --strict --site-dir /private/tmp/nats-sinks-mkdocs-check` | Pass; emitted the existing upstream Material for MkDocs warning about MkDocs 2.0 |

The validation intentionally used synthetic local JSON and filesystem data. No
live subjects, credentials, generated database passwords, private endpoints,
wallet paths, certificate material, or container identifiers are retained in
this report.

## Documentation Evidence

The following release-facing documentation was updated or validated:

- [Interoperability Standards Matrix](use-cases/defence/interoperability-standards-matrix.md)
- [External Normalizer / Adapter Boundary Contract](use-cases/defence/external-normalizer-contract.md)
- [Defence And Mission Support](use-cases/defence/index.md)

The changelog records issue `#351` under `Unreleased`.
