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
| Overall result | Pass for focused architecture component model documentation validation |
| Report generated | 2026-05-31 architecture destination-module documentation validation for `v0.4.3` |
| Project version | `0.4.2` development tree for the next release |
| Python version | 3.12.4 |
| Git revision checked | Documentation branch for architecture destination-module work |
| Live service details | None; this validation was documentation-only |

This refresh covers the architecture component model diagram and the linked
component reference list immediately below it. The validation confirms that the
architecture documentation references the current destination modules, links to
the deeper sink and runtime documentation, and builds without adding runtime
changes.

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

- [Architecture](architecture.md)
- [Sink Connector Framework](sink-framework.md)
- [Sink Certification](sink-certification.md)

The changelog records the architecture documentation refresh under
`Unreleased`.
