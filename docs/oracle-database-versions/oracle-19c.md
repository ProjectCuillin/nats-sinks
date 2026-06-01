# Oracle Database 19c

## Current Status

| Field | Value |
| --- | --- |
| Matrix entry | `oracle-19c` |
| local / OCI cloud tested | Local build or operator-provided image path identified; not run by `nats-sinks` yet |
| Status | Untested |

Oracle Database 19c is represented as a SingleInstance image path that normally
requires operator-provided installation media or an approved internal image.

## Capabilities To Validate

The test should cover Oracle sink DDL, JSON payload storage, metadata columns,
idempotent writes, merge or insert-ignore behavior, retained-schema checks,
commit before ACK, and disconnected replay where practical.

## Testing Path

Use an approved locally built or internally mirrored image with the matrix
runner. Follow-up issue #424 tracks evidence collection.

## Limitations

Until a matrix result exists, this entry is untested. Do not treat it as a
confirmed compatibility target.

