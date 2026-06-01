# Secret Store Credential Management

This blueprint explains how to manage Oracle, NATS, and integration-service
credentials through a dedicated secret store such as HashiCorp Vault where
applicable. It is an operations pattern, not a mandatory runtime dependency.

The default recommendation is deliberately conservative:

- keep the `nats-sinks` runner free of mandatory secret-store SDKs;
- inject secrets through reviewed platform mechanisms;
- keep runtime configuration explicit and reviewable;
- fail closed when credentials are missing, expired, unreadable, or revoked;
- never put secret lookup in front of an ACK decision in a way that can turn
  uncertain durable state into message loss.

## Scope

This page covers credential handling for:

- NATS usernames, passwords, tokens, credentials files, NKEY seed files, TLS
  CA files, client certificates, and private keys;
- Oracle Database, Oracle MySQL Database, Oracle NoSQL Database, Oracle
  Coherence Community Edition, and other sink credentials;
- integration-service credentials for HTTP, S3-compatible object storage,
  Palantir Foundry, Palantir Gotham, observability connectors, and future
  sinks;
- payload encryption and message-authenticity key references.

It does not make `nats-sinks` a Vault client, KMS client, policy authority, or
secret-rotation controller.

## Recommended Patterns

| Pattern | Best Fit | How It Works | Delivery Boundary |
| --- | --- | --- | --- |
| Vault Agent rendered files | VM, systemd, container, or Kubernetes deployments that already operate Vault Agent. | Vault Agent authenticates outside `nats-sinks`, renders a protected environment file, credentials file, wallet file, or certificate bundle, and the service reads the rendered file. | Missing or stale rendered files fail before ACK. Rendering success is not sink success. |
| Protected environment files | systemd deployments and simple controlled hosts. | A protected `EnvironmentFile` exposes named variables such as `NATS_PASSWORD` or `NATS_SINKS_PAYLOAD_KEY_B64`. | Environment injection happens before process start; durable sink writes still decide ACK. |
| Container secret mounts | Docker, Podman, or orchestrated container deployments. | The platform mounts secret files into a controlled path and the JSON config references those paths. | File readability is configuration readiness only; destination commit remains the success boundary. |
| Kubernetes Secret projection | Kubernetes clusters with existing secret management. | Secrets are projected as environment variables or files. External controllers may populate Kubernetes Secrets from Vault or another approved store. | Pod readiness is not durable processing success. |
| Vault Secrets Operator or External Secrets style synchronization | Kubernetes clusters that standardize secret synchronization. | A controller syncs approved secret values into Kubernetes-native Secret objects. | Controller success must not be treated as message commit evidence. |
| Dynamic database credentials | Oracle-family database deployments where short-lived users are operationally supported. | A secret engine or broker creates scoped credentials with bounded lifetime and least privilege. | Expired or revoked credentials must fail closed; idempotent redelivery handles uncertain writes. |
| Static KV secrets | Legacy or constrained environments. | Operators store static credentials in a managed secret store and inject them through files or environment variables. | Static secrets still require rotation procedures and least-privilege accounts. |

## Current Strategy

For the current implementation, documentation and platform integration
patterns are sufficient. No mandatory Vault-specific runtime code is required.

Small future helpers may still be useful, but they should remain optional,
disabled by default, and outside the delivery runner unless a concrete design
proves that lookup failures, renewal delays, and network timeouts cannot weaken
commit-then-ACK behavior.

Good future candidates are:

- a local configuration linter for secret-reference fields;
- a fake-client test harness for optional Vault helper experiments;
- documentation examples for Vault Agent templates and Kubernetes secret
  projection;
- release checks that prove effective configuration output remains redacted.

Avoid adding provider-specific SDKs to the core package just to fetch secrets
at startup. Platform injection keeps the delivery path smaller and easier to
audit.

## Configuration Examples

Use named environment variables for secret values:

```json
{
  "nats": {
    "url": "tls://nats.example.svc.cluster.local:4222",
    "user": "nats_sink_worker",
    "password_env": "NATS_PASSWORD",
    "tls_ca_file": "/etc/nats-sinks/tls/ca.crt",
    "tls_verify": true
  },
  "sink": {
    "type": "oracle",
    "user": "nats_sink_ingest",
    "password_env": "ORACLE_PASSWORD",
    "dsn": "oracle.example.invalid/service"
  },
  "encryption": {
    "enabled": true,
    "key_id": "runtime-key-v1",
    "key_b64_env": "NATS_SINKS_PAYLOAD_KEY_B64"
  }
}
```

Use file-backed identity material for NATS credentials or TLS assets:

```json
{
  "nats": {
    "url": "tls://nats.example.svc.cluster.local:4222",
    "credentials_file": "/etc/nats-sinks/nats/worker.creds",
    "tls_ca_file": "/etc/nats-sinks/tls/ca.crt",
    "tls_cert_file": "/etc/nats-sinks/tls/client.crt",
    "tls_key_file": "/etc/nats-sinks/tls/client.key",
    "tls_verify": true
  },
  "sink": {
    "type": "file",
    "directory": "/var/lib/nats-sinks/file",
    "filename_strategy": "stream_sequence"
  }
}
```

The examples use placeholders only. Do not copy real secret paths, private
domains, wallet contents, certificate material, NKEY seed material, or
connection strings into documentation, GitHub Issues, test reports, or release
evidence.

## systemd Pattern

For systemd deployments, keep non-secret JSON in
`/etc/nats-sinks/config.json` and secrets in a protected environment file:

```text
/etc/nats-sinks/config.json
/etc/nats-sinks/nats-sink.env
```

The environment file can be rendered by Vault Agent or another approved secret
manager:

```text
NATS_PASSWORD=<rendered-by-platform>
ORACLE_PASSWORD=<rendered-by-platform>
NATS_SINKS_PAYLOAD_KEY_B64=<rendered-by-platform>
```

The service unit should load the file with `EnvironmentFile=` and run under a
least-privilege service account. File permissions, ownership, and rotation are
operational controls outside the sink runner.

## Container Pattern

For container deployments, prefer platform secret mounts or injected
environment variables over image-baked secrets:

```text
/etc/nats-sinks/config.json
/run/secrets/nats/worker.creds
/run/secrets/tls/ca.crt
/run/secrets/tls/client.crt
/run/secrets/tls/client.key
```

The image should not contain production credentials. Keep generated files out
of source control, image layers, test reports, and issue evidence.

## Kubernetes Pattern

Kubernetes deployments can use native Secrets, Vault Secrets Operator,
External Secrets style controllers, or Vault Agent injector patterns. Keep the
same boundary:

- ConfigMap: non-secret JSON configuration.
- Secret or projected volume: credentials, certificates, NATS identity
  material, and encryption key material.
- Pod spec: references by key or mounted path.
- Runner: reads environment variables or files and validates configuration.

The runner does not need Kubernetes API access for this pattern. Keep
`automountServiceAccountToken: false` unless a future feature explicitly needs
cluster API calls.

## Rotation And Renewal

| Secret Type | Typical Rotation Behavior | Notes |
| --- | --- | --- |
| NATS password or token | Restart is usually safest unless the NATS client connection can be drained and recreated under controlled conditions. | Failed reconnects must not ACK messages whose durable state is uncertain. |
| NATS credentials file or NKEY seed file | Restart is recommended after replacing the file. | Treat seed files and credentials files as sensitive identity material. |
| TLS CA bundle | Restart after trust-store update unless the deployment explicitly supports reload. | Keep TLS verification enabled by default. |
| TLS client certificate and key | Restart or controlled reconnect. | Never log certificate contents or private key paths in evidence. |
| Oracle-family database passwords | Restart, connection-pool rebuild, or controlled reconnect depending on the sink and driver. | Dynamic credentials need lease windows longer than normal batch processing and retry behavior. |
| Payload encryption keys | Use configured key IDs and environment-backed key material. | Existing encrypted data must remain decryptable until retention and rotation policy allow retirement. |
| Integration-service tokens | Restart or controlled client rebuild. | Token renewal must be bounded and fail closed. |

Rotation procedures must account for in-flight batches. If the process cannot
prove durable destination success, the correct outcome is retry, redelivery,
NAK, timeout, or DLQ handling according to framework policy.

## Failure Handling

Secret handling failures are production events:

- missing environment variable;
- empty secret value;
- unreadable credential file;
- expired dynamic database credential;
- revoked Vault token used by an external agent;
- malformed certificate or NATS credentials file;
- permission-denied on mounted secret paths;
- secret refresh that races a long-running batch.

The safe posture is fail closed. A secret problem must never result in early ACK,
silent loss, or treating an ambiguous sink write as success.

## Least Privilege

Secret stores are not a substitute for least privilege:

- NATS accounts should be scoped to the required streams, consumers, subjects,
  and DLQ subjects.
- Oracle-family database users should have only the required insert, update,
  select, or merge permissions for the configured sink tables.
- HTTP, object-storage, Palantir, observability, and future integration tokens
  should be scoped to the minimum accepted write or publish surface.
- Service accounts should not carry registry, cluster, or administrative
  privileges unless a reviewed deployment pattern requires them.

## Documentation And Evidence Hygiene

Never include these values in public issues, comments, release notes, test
reports, docs, screenshots, or logs:

- Vault tokens, AppRole secret IDs, lease IDs, secret paths that reveal private
  topology, database passwords, connection strings, NATS credentials, NKEY seed
  material, TLS private keys, wallet material, client certificates, API
  tokens, generated encryption keys, or payloads.

When evidence is needed, describe the mechanism and test outcome rather than
the value. For example, say that `password_env` was resolved and redacted, not
what the password was.

## Related Documentation

- [Configuration](configuration.md)
- [NATS Connections](nats-connections.md)
- [Service Deployment](service-deployment.md)
- [Kubernetes Deployment](kubernetes.md)
- [Production Container Hardening](container-hardening.md)
- [Payload Encryption](payload-encryption.md)
- [Security](security.md)
