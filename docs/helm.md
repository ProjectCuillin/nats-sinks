# Helm Chart

The repository includes a conservative Helm chart for Kubernetes deployments.
It is meant to package the existing Kubernetes deployment shape, not to hide
runtime configuration or change delivery semantics.

The chart lives under:

```text
charts/nats-sinks/
```

## Design Goals

- keep runtime `config.json` explicit and reviewable;
- avoid embedding secrets in values examples;
- default to a non-root, read-only-root worker container;
- include resource requests and limits;
- preserve graceful shutdown behavior;
- keep observability sharing disabled unless explicitly configured;
- support controlled environment-specific values without changing
  commit-then-ACK behavior.

## Chart Layout

```text
charts/nats-sinks/
  Chart.yaml
  values.yaml
  values.schema.json
  templates/
    _helpers.tpl
    configmap.yaml
    deployment.yaml
    networkpolicy.yaml
    serviceaccount.yaml
```

The default values deploy one worker with a file sink example configuration.
Operators should replace the example configuration with the reviewed sink
configuration for their environment before installing.

## Values Overview

| Value | Purpose |
| --- | --- |
| `image.repository` | Approved image repository. |
| `image.tag` | Approved image tag or release. Prefer immutable digests in controlled environments. |
| `worker.configJson` | Runtime JSON configuration mounted into the worker. |
| `worker.secretEnv` | Environment variables sourced from existing Kubernetes Secrets. |
| `worker.terminationGracePeriodSeconds` | Graceful shutdown window for in-flight batches. |
| `worker.resources` | CPU and memory requests and limits. |
| `worker.securityContext` | Container hardening controls. |
| `podSecurityContext` | Pod user, group, and filesystem group. |
| `serviceAccount.create` | Whether the chart creates a dedicated service account. |
| `networkPolicy.enabled` | Whether to emit a conservative egress/ingress NetworkPolicy skeleton. |

## Secrets

The chart does not create secret values. It can reference existing Kubernetes
Secret keys:

```yaml
worker:
  secretEnv:
    - name: NATS_PASSWORD
      secretName: nats-sink-runtime
      secretKey: NATS_PASSWORD
```

Use an approved secret-store mechanism, such as Vault Agent rendering,
Kubernetes secret projection, Vault Secrets Operator, External Secrets style
synchronization, or platform-managed secret mounts, to populate those secrets.
See [Secret Store Credential Management](secret-store-credential-management.md).

## Installation Flow

Render locally before applying:

```bash
helm template nats-sinks charts/nats-sinks \
  --namespace nats-sinks \
  --values charts/nats-sinks/values.yaml
```

Install only after reviewing rendered configuration, secret references,
network policy, resource limits, and image provenance:

```bash
helm upgrade --install nats-sinks charts/nats-sinks \
  --namespace nats-sinks \
  --create-namespace \
  --values values.local.yaml
```

## Upgrade Notes

- Keep `worker.configJson` under source control only when it contains no
  secrets.
- Keep secret values outside Helm values files unless your approved deployment
  tooling encrypts and controls those values.
- Review changes to batch size, retry policy, ACK confirmation, DLQ behavior,
  spool paths, and sink type before upgrading.
- Preserve persistent volumes when using the file sink, edge spool sink, or
  any future local stateful mode.
- Run `helm template` and the local documentation/tests before applying chart
  changes to a shared environment.

## Delivery Semantics

The Helm chart cannot make a backend write successful. It only renders
Kubernetes objects. The worker still follows commit-then-ACK behavior:

1. receive a JetStream message;
2. validate and process the envelope;
3. write to the configured durable sink;
4. commit or otherwise prove durable success;
5. ACK only after success.

If a pod is rescheduled, a secret is missing, a route changes, or a backend is
unavailable, the safe behavior remains retry, redelivery, NAK, timeout, or DLQ
handling according to the framework policy.

## Related Documentation

- [Kubernetes Deployment](kubernetes.md)
- [Service Registration And Discovery](service-discovery.md)
- [Secret Store Credential Management](secret-store-credential-management.md)
- [Production Container Hardening](container-hardening.md)
- [Operations](operations.md)
