# Oracle Database 12c Release 2

## Current Status

| Field | Value |
| --- | --- |
| Matrix entry | `oracle-12c-r2` |
| local / OCI cloud tested | Local build or operator-provided image path identified; not run by `nats-sinks` yet |
| Status | Untested |

Oracle Database 12c Release 2 is a historical compatibility target. It usually
requires an operator-built image or approved internal mirror before local
testing can run.

## Capabilities To Validate

The test should validate SQL compatibility for the Oracle sink DDL and
idempotency modes, JSON payload storage behavior, metadata columns,
commit-before-ACK behavior, and retry or replay handling where practical.

## Testing Path

Use the matrix runner with an explicit operator-provided image reference.
Follow-up issue #424 tracks collecting evidence.

## Limitations

This entry is untested and may expose compatibility limits that are not present
on newer Oracle Database releases.

