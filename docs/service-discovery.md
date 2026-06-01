# Service Registration And Discovery

This blueprint explains how to use Consul-style service registration, or an
approved equivalent, with nats-sinks deployments while keeping sink
configuration explicit, reviewable, and least-privileged.

Service discovery can help platforms find the nats-sinks worker, observability
sidecars, or approved dependency endpoints. It does not change delivery
semantics. A catalog entry, DNS result, sidecar route, or healthy service
check is not a durable sink write. The runner still commits to the selected
destination before ACK.

## Architecture Boundary

```mermaid
flowchart LR
    Registry[Service registry or platform DNS]
    Config[Reviewed nats-sinks config]
    NATS[NATS JetStream]
    Worker[nats-sink worker]
    Sink[(Durable sink)]
    Observe[Optional observability sidecar]

    Registry -. discovery / registration .-> Worker
    Registry -. optional endpoint routing .-> Observe
    Config --> Worker
    NATS --> Worker
    Worker --> Sink
    Worker --> Observe
```

The registry can describe or route services. It must not hide unreviewed sink
targets, mutable database privileges, secret values, or destination changes
from configuration review.

## Patterns

| Pattern | Use When | Guidance |
| --- | --- | --- |
| Consul service registration | VM, systemd, or container platforms already use Consul for service cataloguing. | Register the worker and optional observability sidecars with low-sensitivity metadata. Keep database credentials and sink tables out of service metadata. |
| Kubernetes Service DNS | Kubernetes deployments need stable pod-to-service naming. | Use Kubernetes Services for approved routing, while keeping the `config.json` destination choices explicit. |
| Platform load balancer | Operators need stable access to an approved dependency or observability endpoint. | Treat the load balancer name as infrastructure routing, not as authorization or durable success evidence. |
| Service mesh sidecar | The platform already controls TLS, identity, egress, and policy through a mesh. | Keep sidecar policy separate from sink ACK behavior. Do not infer message commit from mesh health. |
| Pre-rendered configuration | Strict environments prefer immutable reviewed config files. | Resolve service names during deployment and render explicit endpoints into reviewed JSON. |
| Static reviewed endpoints | Small deployments do not need discovery. | Static explicit configuration is often safest and easiest to audit. |

## Registration Versus Dependency Discovery

Registering the nats-sinks worker is different from discovering its
dependencies:

- **Worker registration** helps operators see whether a worker process is
  expected to exist, has a valid local configuration, or exposes an approved
  local observability endpoint.
- **Dependency discovery** helps a deployment locate NATS, Oracle Database,
  Oracle MySQL Database, Oracle NoSQL Database, Oracle Coherence Community
  Edition, object storage, HTTP endpoints, or integration services.
- **Configuration review** decides which dependencies and privileges are
  allowed.
- **Durable sink commit** decides whether the runner may ACK a JetStream
  message.

Prefer explicit reviewed configuration for sink targets. Use discovery for
platform routing only where the deployment process, change control, and
least-privilege credentials make the result reviewable.

## Service Metadata

Keep service metadata low-sensitivity and low-cardinality. Safe examples:

- component name;
- deployment model;
- configuration profile;
- sink role;
- local observability profile;
- durable success boundary note.

Avoid:

- credentials, tokens, wallet paths, certificate paths, or private keys;
- private domains, live addresses, or topology details;
- NATS subjects, stream names, table names, file paths, payload fields, raw
  classification labels, mission labels, track IDs, message IDs, or customer
  identifiers;
- high-cardinality values that change per message or per batch.

Reviewable examples live under
[`examples/service-registration/`](https://github.com/ProjectCuillin/nats-sinks/tree/main/examples/service-registration).
Validate them locally with:

```bash
python scripts/validate-service-registration-assets.py
```

The helper validates tracked JSON examples without contacting Consul.

## Health Checks

Health checks must be described carefully:

- A process check can show that the worker service is active.
- A configuration check can show that `config.json` is structurally valid.
- A metrics sidecar check can show that an exporter process is responding.
- A destination health check can show that a backend appears reachable.

None of these checks proves that a specific JetStream message has been
persisted. The only delivery success boundary is still durable sink success
followed by ACK.

Do not configure registry checks that require broad credentials, expose
payload-derived values, or mutate destination state.

## Consul-Oriented Guidance

When Consul is used:

- register `nats-sink` workers with a stable service name and reviewed tags;
- use least-privilege Consul ACL policies for registration or read-only
  discovery;
- keep service metadata bounded and generic;
- make health checks local, non-mutating, and low-sensitivity;
- avoid storing database endpoints, credentials, wallet paths, or mission
  metadata in service definitions;
- keep Consul outage behavior fail closed when discovery is required.

If discovery provides an endpoint used by the runtime config, render the result
into a reviewed configuration file before service start, or use a platform
route whose change control is equivalent to config review.

## Kubernetes And Mesh Guidance

For Kubernetes, Service DNS is often enough. Keep the worker Deployment and
ConfigMap explicit, and use Secrets or approved secret-store projection for
credentials. If a service mesh handles identity and TLS, still keep the
destination choice reviewable in `config.json` or in deployment-controlled
values.

Avoid giving the worker Kubernetes API permissions just to discover services.
Most deployments should not need cluster API access inside the sink runner.

## Defence And Mission-Support Notes

In an isolated defence cloud or mission-support environment, service
registration should support operations without exposing sensitive handling
metadata. Do not register raw classification values, mission names, tactical
subjects, unit identifiers, track identifiers, or payload-derived labels.

The same pattern applies to non-defence deployments: service discovery should
make infrastructure easier to operate, not make data handling less explicit.

## Related Documentation

- [Service Deployment](service-deployment.md)
- [Kubernetes Deployment](kubernetes.md)
- [Configuration](configuration.md)
- [Security](security.md)
- [Secret Store Credential Management](secret-store-credential-management.md)
- [Commit Then ACK](commit-then-ack.md)
- [LOGFAS-Related Mission Logistics To Oracle Database](use-cases/defence/logfas-logistics-oracle.md)
- [Link 16 / TADIL-J J-Series To Oracle Database](use-cases/defence/link16-j-series-oracle.md)
