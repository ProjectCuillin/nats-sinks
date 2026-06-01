# Autonomous Database Free 23ai

## Current Status

| Field | Value |
| --- | --- |
| Matrix entry | `adb-free-23ai` |
| local / OCI cloud tested | Not tested |
| Status | Untested |

Autonomous Database Free 23ai has no current nats-sinks compatibility evidence
in this repository. It is listed so maintainers can track the expected
Autonomous Database family coverage without implying that a test has passed.

## Capabilities To Validate

The required test should cover the same Oracle sink behavior as the 26ai OCI
path: connection setup, schema preparation, JSON payload storage, metadata
columns, idempotent writes, commit before ACK, and failure behavior that keeps
messages available for redelivery when durable work fails.

## Testing Path

Autonomous Database Free entries need a profile that is separate from the
single-instance runner. Follow-up issue #424 tracks whether this should be
tested through OCI cloud, a local Autonomous Database Free container, or both.

## Limitations

This entry is untested. Do not describe it as supported until sanitized local
or OCI evidence exists.

