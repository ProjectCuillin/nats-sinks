# Oracle Database 18c XE

## Current Status

| Field | Value |
| --- | --- |
| Matrix entry | `oracle-18c-xe` |
| local / OCI cloud tested | Local build path identified; not run by `nats-sinks` yet |
| Status | Untested |

Oracle Database 18c XE is listed as a locally buildable SingleInstance entry
when the operator can satisfy image and licensing prerequisites.

## Capabilities To Validate

The test should cover Oracle sink connectivity, schema setup, JSON payload
storage, metadata columns, idempotency, commit before ACK, and replay behavior
where practical.

## Testing Path

Build or obtain an approved 18c XE image and run the matrix runner with an
explicit image reference. Follow-up issue #424 tracks this work.

## Limitations

No nats-sinks local container evidence exists yet for this entry.

