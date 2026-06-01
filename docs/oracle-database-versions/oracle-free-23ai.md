# Oracle Database Free 23ai / 23c-Era Images

## Current Status

| Field | Value |
| --- | --- |
| Matrix entry | `oracle-free-23ai` |
| local / OCI cloud tested | Local container path identified; not run by `nats-sinks` yet |
| Status | Untested |

Oracle Database Free 23ai and 23c-era images are expected to use the Oracle
Container Registry Database Free path or an approved internal mirror with an
explicit tag or digest.

## Capabilities To Validate

The local test should cover Oracle sink DDL setup, JSON payload storage,
metadata columns, idempotency, merge or insert-ignore behavior, retry behavior,
commit before ACK, and disconnected replay where practical.

## Testing Path

Use the Oracle Database version matrix runner with a concrete image reference
after registry access, license acceptance, and local Docker resources are
ready. Follow-up issue #424 tracks the real run.

## Limitations

The entry is currently untested. It should remain a planned compatibility
target until a matrix result records `tested` or `test_failed`.

