# Review Package Writer Sink

The `review_package` sink writes deterministic filesystem packages containing
message evidence for local review, audit preparation, and handoff workflows.
It is disabled by default and must be explicitly enabled in configuration.

The sink is not a cross-domain guard, release authority, sanitizer, approval
workflow, data diode, or classification tool. It creates evidence packages
only. Authorization, redaction, release decisions, and guard behavior remain
outside `nats-sinks`.

## Simple First Setup

Use this path for a local evidence-package demo. The sink is disabled unless
`enabled` is explicitly set to `true`.

```bash
python -m pip install nats-sinks
```

Save a minimal configuration as `review-package-demo.json`:

```json
{
  "nats": {
    "url": "nats://localhost:4222",
    "stream": "EVENTS",
    "consumer": "review-package-events-sink",
    "subject": "events.>"
  },
  "sink": {
    "type": "review_package",
    "enabled": true,
    "directory": ".local/review-packages",
    "duplicate_policy": "skip_existing"
  }
}
```

Create the stream, validate the configuration, and run the sink:

```bash
nats stream add EVENTS --subjects "events.>" --storage file --retention limits --defaults
nats-sink validate review-package-demo.json
nats-sink run review-package-demo.json
```

In a second terminal, publish two manual test messages:

```bash
nats pub events.review '{"event_id":"REVIEW-DEMO-001","status":"ready"}'
nats pub events.review '{"event_id":"REVIEW-DEMO-002","status":"ready"}'
```

Inspect `.local/review-packages` for deterministic package directories and
hash evidence. Treat the output as review evidence only.

## Simple Service Setup

Use the full [Service Deployment](service-deployment.md) guide for the
production service model. The quick pattern is to install the base package,
place `review-package-demo.json` at `/etc/nats-sinks/config.json`, and use a
service-owned package root such as `/var/lib/nats-sink/review-packages`.

### Oracle Linux 9

```bash
curl -fsSL https://raw.githubusercontent.com/ProjectCuillin/nats-sinks/main/scripts/install-systemd.sh | sudo env NATS_SINKS_INSTALL_REF=main NATS_SINKS_PACKAGE_SPEC='nats-sinks' sh
sudo install -o root -g nats-sink -m 0640 review-package-demo.json /etc/nats-sinks/config.json
sudo install -d -o nats-sink -g nats-sink -m 0750 /var/lib/nats-sink/review-packages
sudo systemctl restart nats-sink
sudo systemctl status nats-sink --no-pager
```

### Debian

```bash
curl -fsSL https://raw.githubusercontent.com/ProjectCuillin/nats-sinks/main/scripts/install-systemd.sh | sudo env NATS_SINKS_INSTALL_REF=main NATS_SINKS_PACKAGE_SPEC='nats-sinks' sh
sudo install -o root -g nats-sink -m 0640 review-package-demo.json /etc/nats-sinks/config.json
sudo install -d -o nats-sink -g nats-sink -m 0750 /var/lib/nats-sink/review-packages
sudo systemctl restart nats-sink
sudo journalctl -u nats-sink -n 50 --no-pager
```

After the service is active, publish the two manual messages from the simple
first setup and inspect the package root.

## Configuration

```json
{
  "sink": {
    "type": "review_package",
    "enabled": true,
    "directory": ".local/review-packages",
    "duplicate_policy": "skip_existing",
    "include_payload": true,
    "max_payload_bytes": 16777216,
    "fsync": true
  }
}
```

| Field | Required | Default | Description |
| --- | --- | --- | --- |
| `type` | yes | none | Must be `review_package`. |
| `enabled` | yes | `false` | Must be `true`; this keeps the sink fail-closed unless explicitly selected. |
| `directory` | yes | none | Root directory where package directories are placed. |
| `duplicate_policy` | no | `skip_existing` | `skip_existing` treats redelivery after a prior package commit as success. `fail` rejects duplicates. |
| `include_payload` | no | `true` | Writes payload bytes as `payload.bin` when enabled. |
| `max_payload_bytes` | no | `16777216` | Maximum payload size accepted into one package. |
| `fsync` | no | `true` | Flush files and directory entries before reporting success. |
| `pretty` | no | `true` | Pretty-print JSON evidence files. |

## Package Layout

Each message maps to a deterministic package directory derived from the
message idempotency key. Package names do not use the subject or payload.

```text
pkg-<deterministic-id>/
  manifest.json
  metadata.json
  payload.bin
  mission_metadata.json
  security_labels.json
  data_quality.json
  artifact_references.json
  custody.json
  hashes.json
```

Files are present only when the corresponding envelope field exists. The sink
writes into a temporary directory, flushes evidence files, then atomically
renames the directory into place. `write_batch(...)` returns only after all
package directories for the batch have been durably placed.

## Operational Notes

- Keep package roots protected with filesystem permissions and disk encryption
  appropriate to the data being handled.
- Prefer `duplicate_policy: "skip_existing"` for at-least-once redelivery.
- Keep `fsync: true` for production custody paths.
- Use payload encryption and security-label profiles where required before
  events reach this sink.
- Treat generated packages as evidence awaiting external review, not as proof
  of release approval.

## Testing

The unit test suite validates package creation, deterministic package IDs,
duplicate handling, path safety, payload-size failure cleanup, and package hash
evidence. The review package writer does not require live NATS or live database
services for local tests.
