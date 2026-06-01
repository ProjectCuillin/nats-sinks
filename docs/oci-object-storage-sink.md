# OCI Object Storage Sink

The OCI Object Storage sink is a first-party Oracle-family sink for writing
normalized JetStream events to Oracle Cloud Infrastructure Object Storage. It is
intended for OCI deployments that want native namespace, bucket, identity, KMS,
and operational guidance instead of treating OCI as a generic S3-compatible
endpoint.

The sink follows the same project invariant as the other durable sinks:

```text
Commit first. ACK last. Design for redelivery.
```

The sink itself never ACKs NATS messages. It returns success only after OCI
Object Storage has accepted each required object write and any configured
duplicate verification has completed. The core runner ACKs after
`OCIObjectStorageSink.write_batch(...)` returns success.

The design record is captured in
[ADR 0006: First-Party OCI Object Storage Sink](adr/0006-first-party-oci-object-storage-sink.md).

## Simple First Setup

Use this path with a reviewed OCI compartment, namespace, bucket, region, and
least-privilege identity. Do not put OCI private keys, passphrases, or profile
contents in JSON configuration.

```bash
python -m pip install "nats-sinks[oci]"
```

Save a minimal configuration as `oci-object-storage-demo.json`:

```json
{
  "nats": {
    "url": "nats://localhost:4222",
    "stream": "EVENTS",
    "consumer": "oci-object-storage-events-sink",
    "subject": "events.>"
  },
  "sink": {
    "type": "oci_object_storage",
    "namespace": "example_namespace",
    "bucket": "nats-sinks-events",
    "region": "eu-amsterdam-1",
    "prefix": "demo/events"
  }
}
```

Create the stream, validate the configuration, and run the sink:

```bash
nats stream add EVENTS --subjects "events.>" --storage file --retention limits --defaults
nats-sink validate oci-object-storage-demo.json
nats-sink run oci-object-storage-demo.json
```

In a second terminal, publish two manual test messages:

```bash
nats pub events.created '{"event_id":"OCI-OBJECT-DEMO-001","status":"created"}'
nats pub events.created '{"event_id":"OCI-OBJECT-DEMO-002","status":"created"}'
```

Verify the two objects under the configured prefix with approved OCI tooling.
Use temporary prefixes for demos and delete them after review.

## Simple Service Setup

Use the full [Service Deployment](service-deployment.md) guide for systemd
hardening. The quick pattern is to install the OCI extra, place the reviewed
configuration at `/etc/nats-sinks/config.json`, and provide OCI identity
material through approved platform files or `/etc/nats-sinks/nats-sink.env`.

### Oracle Linux 9

```bash
curl -fsSL https://raw.githubusercontent.com/ProjectCuillin/nats-sinks/main/scripts/install-systemd.sh | sudo env NATS_SINKS_INSTALL_REF=main NATS_SINKS_PACKAGE_SPEC='nats-sinks[oci]' sh
sudo install -o root -g nats-sink -m 0640 oci-object-storage-demo.json /etc/nats-sinks/config.json
sudo systemctl restart nats-sink
sudo systemctl status nats-sink --no-pager
```

### Debian

```bash
curl -fsSL https://raw.githubusercontent.com/ProjectCuillin/nats-sinks/main/scripts/install-systemd.sh | sudo env NATS_SINKS_INSTALL_REF=main NATS_SINKS_PACKAGE_SPEC='nats-sinks[oci]' sh
sudo install -o root -g nats-sink -m 0640 oci-object-storage-demo.json /etc/nats-sinks/config.json
sudo systemctl restart nats-sink
sudo journalctl -u nats-sink -n 50 --no-pager
```

After the service is active, publish the two manual messages from the simple
first setup and verify the object keys in OCI Object Storage.

## Install

The base package does not install the OCI SDK. Install the optional extra when
this sink will be used:

```bash
python -m pip install "nats-sinks[oci]"
```

Expected package metadata includes:

```text
oci>=2.160,<3
```

The implementation uses the official OCI Python SDK Object Storage client and,
for larger objects, the SDK upload-manager boundary where the installed SDK
supports stream uploads. See the official OCI Python SDK Object Storage client
documentation at
[docs.oracle.com](https://docs.oracle.com/en-us/iaas/tools/python/latest/api/object_storage/client/oci.object_storage.ObjectStorageClient.html).

## Minimal Configuration

```json
{
  "nats": {
    "url": "nats://localhost:4222",
    "stream": "EVENTS",
    "consumer": "oci-object-storage-sink",
    "subject": "events.>"
  },
  "sink": {
    "type": "oci_object_storage",
    "namespace": "axaxnpcrorw5",
    "bucket": "nats-sinks-events",
    "region": "eu-amsterdam-1"
  }
}
```

Validate the tracked example without connecting to OCI:

```bash
nats-sink validate examples/oci-object-storage/config.json
```

Expected output:

```text
Configuration is valid.
Active sink: oci_object_storage
ACK policy: commit-then-acknowledge
```

`nats-sink test-sink` initializes the real OCI SDK client and may contact OCI.
Use it only in a reviewed local or live environment where OCI credentials,
namespace, bucket, and cleanup policy are intentionally available.

## Delivery Boundary

```mermaid
sequenceDiagram
    participant Runner as nats-sinks runner
    participant Sink as OCI Object Storage sink
    participant OCI as OCI Object Storage bucket
    participant NATS as JetStream

    Runner->>Sink: write_batch(envelopes)
    Sink->>OCI: PutObject / UploadManager with deterministic key
    OCI-->>Sink: object accepted
    Sink-->>Runner: success
    Runner->>NATS: ACK
```

The durable success boundary is OCI Object Storage accepting the object write.
Timeouts and connection failures are ambiguous because the object may have been
stored even if the client did not receive a response. Use deterministic object
keys and idempotent duplicate policies so redelivery is safe.

## Configuration Reference

| Field | Required | Default | Valid values | Description |
| --- | --- | --- | --- | --- |
| `type` | yes | none | `oci_object_storage` | Selects the OCI Object Storage sink. |
| `namespace` | yes | none | Bounded OCI namespace text. | Object Storage namespace. |
| `bucket` | yes | none | Bounded OCI bucket name. | Destination bucket. |
| `prefix` | no | none | Safe object-key path segments. | Optional object prefix. Leading slash, trailing slash, empty segments, `.` and `..` are rejected. |
| `region` | no | SDK config or required by workload identity. | Bounded OCI region text. | Region override for the OCI SDK client. Required with instance-principal or resource-principal auth. |
| `auth_mode` | no | `default_config` | `default_config`, `config_file`, `instance_principal`, `resource_principal` | Selects the OCI SDK identity source. |
| `config_file` | no | none | Bounded path string. | Required only with `auth_mode="config_file"`. Keep private keys outside repository files. |
| `profile_name` | no | `DEFAULT` | Bounded OCI profile name. | OCI SDK config profile for config-file auth. |
| `key_strategy` | no | `idempotency_key` | `idempotency_key`, `stream_sequence`, `message_id`, `payload_sha256` | Determines the deterministic object key. |
| `key_prefix` | no | none | Safe bounded text. | Prepended to the generated key namespace. |
| `object_suffix` | no | `.json` | Simple extension. | Suffix for primary object keys. Use `.json.gz` when gzip compression is enabled. |
| `duplicate_policy` | no | `skip_existing` | `skip_existing`, `verify_existing`, `replace`, `fail_existing` | Behavior when a conditional write finds an existing object. |
| `object_format` | no | `envelope` | `envelope`, `payload` | Writes the full normalized event or only the normalized payload value. |
| `metadata_mode` | no | `object_metadata` | `none`, `object_metadata`, `sidecar` | Controls low-sensitivity object metadata and optional sidecar objects. |
| `sidecar_suffix` | no | `.metadata.json` | Simple extension. | Suffix for metadata sidecar objects. |
| `payload_mode` | no | `json_or_envelope` | Shared payload mode. | Controls JSON, text, and bytes normalization before object generation. |
| `compression` | no | `none` | `none`, `gzip` | Gzip compression uses Python's standard library. |
| `content_type` | no | `application/json` | `application/json` | Current object content type. |
| `object_metadata` | no | `{}` | Up to 32 bounded string pairs. | Static low-cardinality metadata. Secret-bearing names such as `Authorization` are rejected. |
| `checksum_mode` | no | `sha256` | `none`, `md5`, `sha256`, `md5_sha256` | MD5 can be passed to OCI where supported. SHA-256 is stored in nats-sinks metadata for custody and duplicate verification. |
| `storage_tier` | no | `none` | `none`, `Standard`, `InfrequentAccess`, `Archive` | Optional OCI storage tier request. |
| `kms_key_id` | no | none | OCI Vault key OCID. | Optional Vault-managed server-side encryption key. |
| `multipart_threshold_bytes` | no | `67108864` | `1` to `1073741824` | Body size at which the SDK upload-manager path is selected. |
| `multipart_part_size_bytes` | no | `33554432` | `5242880` to `1073741824` | Upload-manager part-size hint. |
| `multipart_parallelism` | no | `4` | `1` to `16` | Upload-manager parallelism hint. |
| `max_key_bytes` | no | `1024` | `64` to `1024` | UTF-8 object-key size limit. |
| `max_object_bytes` | no | `16777216` | `1` to `1073741824` | Maximum primary or sidecar object body size after compression. |
| `max_metadata_bytes` | no | `4096` | `128` to `65536` | Maximum aggregate object metadata size. |
| `request_timeout_seconds` | no | `10` | `>0` to `300` | Per-object timeout around the client write or metadata check. |
| `max_retries` | no | `0` | `0` to `10` | In-sink retries for destination-unavailable failures. |
| `retry_backoff_ms` | no | `250` | `0` to `60000` | Initial retry backoff. |
| `retry_max_backoff_ms` | no | `5000` | `0` to `300000` | Retry backoff cap. |
| `retry_backoff_mode` | no | `exponential` | `fixed`, `linear`, `exponential` | Shared retry scheduler mode. |
| `retry_backoff_multiplier` | no | `2.0` | `1.0` to `10.0` | Exponential multiplier. |
| `retry_jitter` | no | `full` | `none`, `full`, `equal` | Jitter mode for retries. |

## Duplicate Policies

| Policy | Behavior | Redelivery effect |
| --- | --- | --- |
| `skip_existing` | Conditional create treats an existing key as prior success. | Recommended default when stored object metadata does not need verification. |
| `verify_existing` | Conditional create treats an existing key as prior success only after the stored nats-sinks payload checksum metadata matches the expected payload. | Recommended for custody-sensitive archives. |
| `replace` | Writes without the conditional create header. | Overwrites existing objects. Use only when replacement is intentional and reviewed. |
| `fail_existing` | Conditional duplicate raises a permanent sink error. | Useful when duplicates should go to DLQ or operator review. Not allowed with sidecar metadata mode. |

`verify_existing` is stronger than `skip_existing` because it detects a key
collision where the existing object was not produced from the same normalized
nats-sinks object.

## Object Shape

With `object_format="envelope"`, the primary object contains the normalized
event:

```json
{
  "schema": "nats_sinks.oci_object_storage.object.v1",
  "schema_version": 1,
  "subject": "events.created",
  "stream": "EVENTS",
  "stream_sequence": 42,
  "message_id": "event-42",
  "priority": "normal",
  "classification": "unclassified",
  "labels": "archive;audit",
  "payload": {
    "event_id": "event-42",
    "status": "accepted"
  },
  "payload_info": {
    "original_format": "json",
    "wrapped": false,
    "sha256": "example-redacted",
    "size_bytes": 42
  },
  "mission_metadata": null,
  "security_labels": null,
  "custody": null
}
```

Object metadata is intentionally low-sensitivity. It includes nats-sinks schema
hints, key strategy, object checksum metadata, payload checksum metadata, and
static operator-provided metadata. It does not include payload fields, raw
subjects, classifications, labels, or message IDs by default.

## Authentication

Prefer workload identity when the sink runs inside OCI:

- `instance_principal` for OCI Compute or similar supported hosts.
- `resource_principal` for supported OCI services.
- `default_config` or `config_file` for reviewed local development and
  non-OCI hosts.

For OCI SDK configuration details, see the official OCI Python SDK
configuration and authentication documentation at
[docs.oracle.com](https://docs.oracle.com/en-us/iaas/Content/API/SDKDocs/pythonsdkconfig.htm).

Do not put API keys, private keys, session tokens, tenancy IDs, user IDs,
fingerprints, or private endpoint details into issue comments, release
evidence, logs, or public examples.

## Least Privilege

Give the sink identity only the minimum Object Storage permissions needed for
the configured bucket and prefix:

| Sink setting | Minimum operation shape |
| --- | --- |
| `skip_existing` | Create object with conditional-create semantics for the configured prefix. |
| `verify_existing` | Create object and read object metadata for the configured prefix. |
| `replace` | Write object for the configured prefix. Review overwrite permission carefully. |
| `metadata_mode="sidecar"` | Write both primary and sidecar object names. |
| `kms_key_id` | Use the selected OCI Vault key for object encryption. |

Do not grant bucket administration, lifecycle management, policy editing,
delete, namespace-wide access, unrelated bucket access, or public bucket
changes to the sink process.

## Fan-Out Example

This example requires Oracle Database before ACK and gives OCI Object Storage a
bounded optional archive window:

```json
{
  "sink": {
    "type": "fanout"
  },
  "sinks": {
    "oracle_primary": {
      "type": "oracle",
      "dsn": "tcps://database.example.invalid/service",
      "user": "app_user",
      "password_env": "NATS_SINKS_ORACLE_PASSWORD",
      "table": "NATS_SINK_EVENTS"
    },
    "oci_archive": {
      "type": "oci_object_storage",
      "namespace": "axaxnpcrorw5",
      "bucket": "nats-sinks-events",
      "region": "eu-amsterdam-1",
      "prefix": "archives/events",
      "key_strategy": "stream_sequence",
      "duplicate_policy": "verify_existing"
    }
  },
  "routing": {
    "enabled": true,
    "routes": [
      {
        "name": "archive_events",
        "match": {
          "subject": "events.>"
        },
        "targets": [
          "oracle_primary",
          {
            "sink": "oci_archive",
            "required": false,
            "minimum_wait_ms": 1000,
            "timeout_ms": 5000
          }
        ]
      }
    ]
  }
}
```

If optional wait values are omitted for an OCI Object Storage target, the
configuration loader applies `1000` ms minimum wait and `5000` ms timeout.

## Testing

Local deterministic tests require no OCI account:

```bash
python -m pytest tests/unit/test_oci_object_storage_sink.py -q
nats-sink validate examples/oci-object-storage/config.json
```

For live OCI testing, provide all of the following outside Git:

- OCI tenancy with Object Storage enabled.
- OCI namespace.
- Dedicated temporary test bucket.
- Region.
- Identity mode: instance principal, resource principal, or SDK config file.
- Least-privilege policy for the test bucket and prefix.
- Optional OCI Vault key OCID when testing `kms_key_id`.
- A cleanup prefix that can be removed after the test.
- Explicit environment gate such as
  `NATS_SINKS_OCI_OBJECT_STORAGE_INTEGRATION=1`.

Live tests should publish synthetic messages, write objects, verify object
count and checksum metadata, force duplicate redelivery with deterministic
keys, verify `verify_existing`, and clean up test-prefix objects. Test reports
must be sanitized and must not include credentials, private endpoints, bucket
contents, payloads, or full object bodies.

## Recovery

For ordinary outages, leave the JetStream message unacknowledged or NAKed
through the core delivery policy and let redelivery retry the same
deterministic key. Prefer `skip_existing` or `verify_existing` so a process
crash after object acceptance but before ACK does not create uncontrolled
duplicates.

For manual repair, use stream sequence, message ID, payload hash, stored object
schema, and nats-sinks checksum metadata. Do not paste object contents,
credentials, bucket policies, private endpoint names, or sensitive metadata
into GitHub issues or release evidence.
