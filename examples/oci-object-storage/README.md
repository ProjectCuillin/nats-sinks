# OCI Object Storage Example

This example shows a minimal native Oracle Cloud Infrastructure Object Storage
sink configuration. It is intentionally safe for local validation because
`nats-sink validate` checks the JSON structure and sink options without opening
an OCI connection.

```bash
nats-sink validate examples/oci-object-storage/config.json
```

The `namespace`, `bucket`, `region`, and `prefix` values are placeholders. For
a live test, replace them with a reviewed OCI namespace, temporary test bucket,
and cleanup prefix. Keep OCI API keys, private keys, session tokens, tenancy
identifiers, and bucket policies out of the JSON file and out of issue comments.

The example uses:

- `auth_mode="default_config"` for local SDK configuration review.
- `key_strategy="stream_sequence"` for deterministic redelivery behavior.
- `duplicate_policy="verify_existing"` so duplicate delivery is accepted only
  when the existing object carries the expected nats-sinks checksum metadata.
- `checksum_mode="md5_sha256"` so the SDK request can include MD5 where OCI
  supports it and nats-sinks metadata carries a SHA-256 custody check.
