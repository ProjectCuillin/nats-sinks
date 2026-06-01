# Autonomous Database Free 26ai

## Current Status

| Field | Value |
| --- | --- |
| Matrix entry | `adb-free-26ai` |
| local / OCI cloud tested | OCI cloud target |
| Status | Passed |

The current evidence is from an OCI-hosted Autonomous Database Free 26ai
target. It validates the Oracle sink against a managed OCI Autonomous Database
service shape, not against the local Autonomous Database Free container image.

## Capabilities Covered

The tested path covers normal Oracle sink persistence behavior: connection
setup, table creation or retained-schema validation, JSON payload storage,
metadata columns, idempotent write behavior, transaction commit before ACK, and
the normal Oracle sink integration path.

## Local Container Position

The Autonomous Database Free container profile is different from the
single-instance Oracle Database container profile. It needs separate runner
support before this matrix entry can be marked as locally container-tested.
Follow-up issue #424 tracks that work.

## Limitations

This entry does not certify every Autonomous Database network access mode,
wallet mode, service name, workload type, or OCI tenancy policy. Operators
must still validate least-privilege database users, network ACLs, wallet or TLS
configuration, backup and restore posture, and target-specific operational
controls.

