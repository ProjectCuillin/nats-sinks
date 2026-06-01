# Oracle Database 21c XE

## Current Status

| Field | Value |
| --- | --- |
| Matrix entry | `oracle-21c-xe` |
| local / OCI cloud tested | Local build path identified; not run by `nats-sinks` yet |
| Status | Untested |

Oracle Database 21c XE is represented as a locally buildable SingleInstance
entry using Oracle's `docker-images` path or an approved internal image. It is
not currently tested by nats-sinks.

## Capabilities To Validate

The test should validate the normal Oracle sink write path, duplicate handling,
metadata columns, retained-schema checks, JSON payload behavior, commit before
ACK, and disconnected replay where practical.

## Testing Path

Build or obtain an approved local image, then run the matrix runner with an
explicit image reference. Follow-up issue #424 tracks adding evidence.

## Limitations

This is not a support claim. Operators must provide an image that satisfies
Oracle licensing and local policy before testing can run.

