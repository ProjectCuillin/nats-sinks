# Synthetic Link 16 / J-Series Persistence Fixtures

These fixtures show how an already-authorized external gateway could publish a
normalized Link 16 / TADIL-J J-series-derived event for `nats-sinks` to persist.

They are synthetic and unclassified. They do not contain real coordinates,
tracks, call signs, network parameters, keys, frequencies, platform
identifiers, target data, or controlled J-series semantics. `nats-sinks` does
not parse Link 16; the protected gateway boundary is external.

- `normalized-event.json` is the event published to JetStream.
- `file-sink-config.json` is an illustrative file-sink configuration.
- `expected-file-record.json` shows the shape of persisted review output.

See
[`docs/use-cases/defence/link16-normalized-event-contract.md`](../../../../docs/use-cases/defence/link16-normalized-event-contract.md)
for the documentation blueprint.
