# Oracle Database Free 23ai / 23c-Era Images

## Current Status

| Field | Value |
| --- | --- |
| Matrix entry | `oracle-free-23ai` |
| local / OCI cloud tested | Local container attempted with `container-registry.oracle.com/database/free:23.26.1.0-lite-amd64` on Docker platform `linux/amd64` |
| Status | Failed - `container_setup_failed` |

Oracle Database Free 23ai and 23c-era images are expected to use the Oracle
Container Registry Database Free path or an approved internal mirror with an
explicit tag or digest.

The current local certification attempt pulled the explicit Oracle Container
Registry image and started the container, but the database reported setup
failure before the standard readiness phrase appeared. The matrix runner now
records this as sanitized `container_setup_failed` evidence instead of waiting
for the full readiness timeout. Bug
[#447](https://github.com/ProjectCuillin/nats-sinks/issues/447) tracks the
fail-fast runner improvement discovered during this run.

## Capabilities To Validate

The local test should cover Oracle sink DDL setup, JSON payload storage,
metadata columns, idempotency, merge or insert-ignore behavior, retry behavior,
commit before ACK, and disconnected replay where practical.

## Testing Path

Use the Oracle Database version matrix runner. The default matrix inventory now
contains the explicit 23ai image reference:

```bash
python scripts/run-oracle-db-version-matrix.py --include oracle-free-23ai
```

To pull a fresh Oracle Database Free 23ai image for a deliberate local test and
remove that image again after the run, enable image pulling explicitly:

```bash
python scripts/run-oracle-db-version-matrix.py \
  --include oracle-free-23ai \
  --allow-pull
```

The runner removes only images that it pulled during the current run. If the
image was already present locally, it remains untouched. Use
`--preserve-pulled-images` only when you intentionally want to keep the pulled
image for debugging.

The same entry is included in the broader explicit sink gate:

```bash
NATS_SINKS_RUN_ORACLE_DB_VERSION_MATRIX=1 scripts/check-sinks.sh
```

For a pull-fresh local gate:

```bash
NATS_SINKS_RUN_ORACLE_DB_VERSION_MATRIX=1 \
NATS_SINKS_ORACLE_DB_VERSION_MATRIX_ALLOW_PULL=1 \
scripts/check-sinks.sh
```

## Limitations

The entry is currently failed at container setup on the tested local Docker
environment. It should remain a planned compatibility target until a matrix
result records `tested` or a managed compatibility bug explains an actionable
Oracle sink failure after the database reaches readiness.
