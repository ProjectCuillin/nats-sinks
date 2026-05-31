# Synthetic Oracle Label Security Mapping Fixtures

These fixtures show how an already-authorized publisher can include
classification and security label metadata that an Oracle Database deployment
could map to Oracle Label Security policy labels.

The examples are synthetic and unclassified. They do not contain real
classification schemes, compartments, groups, user authorizations, mission
labels, payloads, database endpoints, credentials, unit data, or operational
records. `nats-sinks` does not create Oracle Label Security policies and does
not authorize database users.

- `normalized-event.json` is a fake event envelope with classification,
  labels, security label metadata, mission metadata, and a placeholder payload.
- `oracle-sink-config.json` is an illustrative Oracle sink configuration that
  stores security labels in `SECURITY_LABELS_JSON`.
- `expected-oracle-row.json` shows the relevant row fields after persistence.
- `row-label-mapping.json` shows a deployment-owned mapping concept from
  validated metadata to an Oracle Label Security row-label placeholder.

See
[`docs/use-cases/defence/oracle-label-security.md`](../../../../docs/use-cases/defence/oracle-label-security.md)
for the blueprint.
