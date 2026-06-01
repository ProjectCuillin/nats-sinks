# Oracle Database 11g Release 2 XE

## Current Status

| Field | Value |
| --- | --- |
| Matrix entry | `oracle-xe-11g-r2` |
| local / OCI cloud tested | Local build or operator-provided image path identified; not run by `nats-sinks` yet |
| Status | Untested |

Oracle Database 11g Release 2 XE is a historical compatibility investigation
entry. It is not currently tested and should not be treated as supported by
the modern Oracle sink without evidence.

## Capabilities To Validate

The test should verify whether the current Oracle sink can run against this
older database at all, including DDL compatibility, payload storage behavior,
metadata columns, idempotency choices, commit-before-ACK behavior, and
disconnected replay feasibility.

## Testing Path

Use an approved operator-built or internally mirrored image with the matrix
runner. Follow-up issue #424 tracks evidence collection.

## Limitations

This is the oldest entry in the matrix. Compatibility gaps are likely and
should be handled through managed bugs or documented exclusions rather than
silent code changes.

