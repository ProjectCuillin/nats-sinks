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
| Overall result | Pass for focused generic metadata profile validation |
| Report generated | 2026-05-31 issues `#364`, `#366`, `#370`, and `#371` validation for `v0.4.3` |
| Project version | `0.4.2` development tree for the next release |
| Python version | 3.12.4 |
| Git revision checked | Issue branch for generic metadata profile validation |
| Live service details | None; this validation was deterministic and local-only |

This refresh covers optional first-party generic mission metadata profiles for
artifact references, data quality, geo-temporal track/fix custody, and
object/relationship events. The validation confirms that unknown
deployment-defined mission metadata remains backward compatible while known
`nats-sinks.*.v1` profiles receive bounded validation for required fields,
hashes, URI schemes, timestamps, enum values, numeric ranges, and unsafe
metadata shapes.

No unresolved code, documentation, or focused metadata validation defects were
found during this pass.

## Test Results

| Test Area | Command | Result |
| --- | --- | --- |
| Focused metadata profile validation | `python -m pytest tests/unit/test_metadata_profiles.py -q` | Pass, `23 passed` |
| Mission metadata regression coverage | `python -m pytest tests/unit/test_mission_metadata.py tests/unit/test_metadata_profiles.py -q` | Pass, `39 passed` |
| Focused linting | `python -m ruff check src/nats_sinks/core/metadata_profiles.py src/nats_sinks/core/mission_metadata.py src/nats_sinks/__init__.py tests/unit/test_metadata_profiles.py` | Pass |
| Documentation build | `python -m mkdocs build --strict --site-dir /private/tmp/nats-sinks-mkdocs-check` | Pass; emitted the existing upstream Material for MkDocs warning about MkDocs 2.0 |

The validation intentionally used synthetic JSON examples. No live subjects,
credentials, generated database passwords, private endpoints, wallet paths,
certificate material, or container identifiers are retained in this report.

## Documentation Evidence

The following release-facing documentation was updated or validated:

- [Mission Metadata](mission-metadata.md)
- [Configuration](configuration.md)

The changelog records issues `#364`, `#366`, `#370`, and `#371` under
`Unreleased`.
