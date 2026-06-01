# Autonomous Database Free 19c

## Current Status

| Field | Value |
| --- | --- |
| Matrix entry | `adb-free-19c` |
| local / OCI cloud tested | Local Autonomous Database Free container profile identified; not run by `nats-sinks` yet |
| Status | Untested |

Autonomous Database Free 19c needs a different test profile from the
single-instance Oracle Database runner. It is listed as a candidate for local
Autonomous Database Free container certification, not as a passing entry.

## Capabilities To Validate

The test should cover Autonomous Database connection setup, schema preparation,
JSON payload storage, metadata columns, idempotent writes, commit before ACK,
and failure behavior under the Autonomous Database connection profile.

## Testing Path

Follow-up issue #424 tracks adding or running the required Autonomous Database
Free container profile.

## Limitations

This entry is untested. It does not imply support for a local ADB Free
container, OCI Autonomous Database 19c, or any specific wallet or network mode.

