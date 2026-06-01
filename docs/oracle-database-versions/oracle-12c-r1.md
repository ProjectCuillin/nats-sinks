# Oracle Database 12c Release 1

## Current Status

| Field | Value |
| --- | --- |
| Matrix entry | `oracle-12c-r1` |
| local / OCI cloud tested | Local build or operator-provided image path identified; not run by `nats-sinks` yet |
| Status | Untested |

Oracle Database 12c Release 1 is a historical compatibility target. It is
included so compatibility gaps can be investigated deliberately rather than
being implied by broad Oracle Database wording.

## Capabilities To Validate

The test should validate whether the current Oracle sink DDL, JSON payload
handling, metadata columns, duplicate handling, commit-before-ACK behavior, and
replay checks work on this older release.

## Testing Path

Use an approved local image and the matrix runner with a concrete image
reference. Follow-up issue #424 tracks the real test work.

## Limitations

This entry is untested and may need compatibility exclusions after evidence is
collected.

