# ADR 0006: First-Party OCI Object Storage Sink

## Status

Accepted.

## Context

OCI Object Storage is a natural archive and custody destination for
deployments already running on Oracle Cloud Infrastructure. A native sink is
preferable to treating OCI only as a generic S3-compatible endpoint when users
need OCI namespace and bucket semantics, workload identity, OCI Vault key
selection, and OCI-specific operational guidance.

## Decision

Implement OCI Object Storage as a first-party Oracle-family sink under
`nats_sinks.oci_object_storage` with the sink type `oci_object_storage` and the
optional package extra `nats-sinks[oci]`.

The sink writes deterministic object keys and returns success only after OCI
Object Storage accepts every required object write and any configured duplicate
verification has completed. It never ACKs NATS messages directly; ACK decisions
remain owned by the core runner. Redelivery safety is provided through
deterministic keys and duplicate policies such as `skip_existing` and
`verify_existing`.

The sink uses the official OCI Python SDK behind a small client boundary so
unit tests can use fake clients without network access. Live OCI testing remains
explicitly environment-gated and requires a dedicated temporary bucket, scoped
identity, and sanitized evidence.

## Consequences

OCI Object Storage joins Oracle Database, Oracle MySQL, Oracle NoSQL Database,
Oracle Coherence Community Edition, file, spool, HTTP, S3-compatible object
storage, and the experimental Palantir sinks in the first-party connector
registry.

The implementation must preserve commit-then-ACK semantics, reject unsafe
configuration, avoid secrets and sensitive payloads in metadata or logs, and
keep live Object Storage credentials outside the repository.
