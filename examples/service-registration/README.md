# Service Registration Examples

These examples show reviewable service registration assets for deployments
that use Consul or an approved equivalent registry. They are safe public
starting points, not production-ready registrations.

The examples deliberately register the `nats-sink` worker and its local
configuration health checks only. They do not register Oracle, NATS, or future
sink credentials. They do not contain live addresses, private domains, wallet
paths, tokens, payload fields, classification values, or mission labels.

## Assets

| File | Purpose |
| --- | --- |
| `consul-systemd-service.json` | Consul-style service definition for a VM or systemd deployment. |
| `consul-container-service.json` | Consul-style service definition for a container deployment. |
| `kubernetes-service.yaml` | Kubernetes Service example with low-sensitivity annotations. |

## Validation

Run the local validator before adapting these examples:

```bash
python scripts/validate-service-registration-assets.py
```

The validator checks the Consul-style JSON files for duplicate JSON keys,
bounded metadata, supported metadata keys, bounded health checks, and
secret-looking fields. It does not contact Consul or any live registry.

## Operational Boundary

A registry health check is not a durable sink write. A passing registration
check can tell operators that a process or configuration appears valid; it
does not prove that messages have committed to Oracle Database, Oracle MySQL
Database, Oracle NoSQL Database, Oracle Coherence Community Edition, file
storage, or any future destination.

`nats-sinks` still follows commit-then-acknowledge delivery semantics. The
worker must commit durable work before ACK, and uncertain registry or
dependency state must never be treated as successful message processing.
