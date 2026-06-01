# Oracle Database Free 26ai

## Current Status

| Field | Value |
| --- | --- |
| Matrix entry | `oracle-free-26ai` |
| local / OCI cloud tested | Local container path identified; not run by `nats-sinks` yet |
| Status | Untested |

Oracle Database Free 26ai is expected to use the Oracle Container Registry
Database Free image path or an approved internal mirror with an explicit tag or
digest. The repository does not commit image layers, database files, registry
credentials, or generated runtime data.

## Capabilities To Validate

The local container test should validate Oracle sink connection handling, safe
DDL setup, JSON payload storage, priority/classification/labels columns,
mission metadata storage where configured, duplicate handling, merge or
insert-ignore idempotency, transaction commit before ACK, and disconnected
replay where practical.

## Testing Path

Use `scripts/run-oracle-db-version-matrix.py` with an explicit image reference
after Oracle registry access or internal mirroring is ready. Follow-up issue
#424 tracks the actual local run and evidence capture.

## Limitations

Until the local matrix run passes, this entry is not a tested compatibility
claim. Use the generic Oracle sink documentation and the matrix runner
instructions when preparing local evidence.

