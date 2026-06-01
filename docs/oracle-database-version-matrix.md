# Oracle Database Version Matrix

The Oracle Database sink is a first-party production sink. Its compatibility
evidence is managed through a local, opt-in version matrix rather than routine
GitHub Actions. The matrix is designed for release preparation and local
certification work where a maintainer has already arranged Docker resources,
Oracle image access, registry or license setup, and any internal mirror policy.

The matrix preserves the normal nats-sinks delivery boundary: at-least-once
delivery, durable Oracle commit first, JetStream ACK last. A version check must
never weaken idempotency, retry, DLQ, or disconnected replay behavior to make a
database version pass.

## Current Evidence Matrix

The table below is evidence-first. It says what has been tested by
`nats-sinks`, where it was tested, and where to find the detailed version note.
Untested entries are deliberately marked as untested. They are not support
claims.

| Matrix entry | local / OCI cloud tested | status | documentation |
| --- | --- | --- | --- |
| `adb-free-26ai` - Autonomous Database Free 26ai | OCI cloud target | Passed | [Autonomous Database Free 26ai](oracle-database-versions/adb-free-26ai.md) |
| `oracle-free-26ai` - Oracle Database Free 26ai | Local container path identified; not run by `nats-sinks` yet | Untested | [Oracle Database Free 26ai](oracle-database-versions/oracle-free-26ai.md) |
| `adb-free-23ai` - Autonomous Database Free 23ai | Not tested | Untested | [Autonomous Database Free 23ai](oracle-database-versions/adb-free-23ai.md) |
| `oracle-free-23ai` - Oracle Database Free 23ai / 23c-era images | Local container attempted with explicit Oracle Container Registry image | Failed - `container_setup_failed` | [Oracle Database Free 23ai / 23c-era images](oracle-database-versions/oracle-free-23ai.md) |
| `oracle-21c-xe` - Oracle Database 21c XE | Local build path identified; not run by `nats-sinks` yet | Untested | [Oracle Database 21c XE](oracle-database-versions/oracle-21c-xe.md) |
| `adb-free-19c` - Autonomous Database Free 19c | Local Autonomous Database Free container profile identified; not run by `nats-sinks` yet | Untested | [Autonomous Database Free 19c](oracle-database-versions/adb-free-19c.md) |
| `oracle-19c` - Oracle Database 19c | Local build or operator-provided image path identified; not run by `nats-sinks` yet | Untested | [Oracle Database 19c](oracle-database-versions/oracle-19c.md) |
| `oracle-18c-xe` - Oracle Database 18c XE | Local build path identified; not run by `nats-sinks` yet | Untested | [Oracle Database 18c XE](oracle-database-versions/oracle-18c-xe.md) |
| `oracle-12c-r2` - Oracle Database 12c Release 2 | Local build or operator-provided image path identified; not run by `nats-sinks` yet | Untested | [Oracle Database 12c Release 2](oracle-database-versions/oracle-12c-r2.md) |
| `oracle-12c-r1` - Oracle Database 12c Release 1 | Local build or operator-provided image path identified; not run by `nats-sinks` yet | Untested | [Oracle Database 12c Release 1](oracle-database-versions/oracle-12c-r1.md) |
| `oracle-xe-11g-r2` - Oracle Database 11g Release 2 XE | Local build or operator-provided image path identified; not run by `nats-sinks` yet | Untested | [Oracle Database 11g Release 2 XE](oracle-database-versions/oracle-xe-11g-r2.md) |

The current OCI cloud result for Autonomous Database Free 26ai proves the
Oracle sink compatibility path against that managed OCI target. It does not
prove the local Autonomous Database Free container profile, other Autonomous
Database versions, or historical single-instance database images.

Follow-up issue #424 tracks the remaining local container certification work
for untested entries. Any failed matrix run should become a managed GitHub bug
with sanitized evidence before code changes are made.

## Inventory Model

The default runner inventory lives in
`examples/oracle-database-version-matrix/matrix.json`. It separates:

- prebuilt Oracle Database Free images from Oracle Container Registry;
- Oracle Autonomous Database Free Container Image variants;
- locally buildable Oracle `docker-images` SingleInstance versions;
- historical or gated versions that require operator-provided image material,
  license acceptance, or internal mirroring;
- entries that are documented but not directly executable by the
  single-instance runner.

The runner inventory covers the same matrix IDs listed above. It is an
execution inventory, not a compatibility claim. The `oracle-free-23ai` entry is
currently pinned to
`container-registry.oracle.com/database/free:23.26.1.0-lite-amd64` with Docker
platform `linux/amd64` so local ARM64 Docker hosts can attempt the same
explicit image through Docker's platform mechanism.

Each inventory entry carries a sanitized blocked reason. This lets maintainers
produce release evidence for every matrix entry even when a live Oracle
Database image is not available on the local machine. Single-instance entries
without an explicit image reference report `requires_image_ref`; Autonomous
Database Free container entries report `requires_manual_config` until a
dedicated Autonomous Database Free runner profile exists.

Public source references used for this inventory are
[Oracle Container Registry Database Free](https://container-registry.oracle.com/ords/ocr/ba/database/free),
[Oracle Autonomous Database Free Container Image](https://docs.oracle.com/en/cloud/paas/autonomous-database/adbsa/autonomous-database-container-free.html),
and the Oracle
[`docker-images` SingleInstance repository](https://github.com/oracle/docker-images/blob/main/OracleDatabase/SingleInstance/README.md).
The repository does not commit Oracle binaries, pulled image layers, generated
database files, wallets, or private registry names.

## Running The Matrix

List the known entries:

```bash
python scripts/run-oracle-db-version-matrix.py --list
```

Perform a dry run for one entry with an explicit image reference:

```bash
python scripts/run-oracle-db-version-matrix.py \
  --include oracle-free-26ai \
  --image-ref oracle-free-26ai=container-registry.oracle.com/database/free:EXPLICIT_TAG \
  --dry-run
```

For release preparation, keep local image references in an ignored file instead
of editing the tracked matrix:

```bash
mkdir -p .local/oracle-db-version-matrix
cp examples/oracle-database-version-matrix/image-refs.example.json \
  .local/oracle-db-version-matrix/image-refs.json
$EDITOR .local/oracle-db-version-matrix/image-refs.json
```

Only use explicit tags or digests that you are licensed and approved to use.
Oracle Database Free and Autonomous Database Free container images are
published through Oracle Container Registry, while older SingleInstance
targets normally require operator-built images from Oracle-provided media or an
approved internal mirror. The public Oracle `docker-images` SingleInstance
build scripts can be used as the starting point for those local builds; do not
commit Oracle installation media, generated images, wallets, private registry
names, credentials, or generated database files.

Run a live single-instance entry when the image is already present locally:

```bash
python scripts/run-oracle-db-version-matrix.py \
  --include oracle-free-23ai
```

Allow the runner to pull the selected image:

```bash
python scripts/run-oracle-db-version-matrix.py \
  --include oracle-free-26ai \
  --image-ref oracle-free-26ai=registry.example.invalid/oracle/database-free:26.1.0 \
  --allow-pull
```

When `--allow-pull` downloads an image for the current run, the runner removes
that pulled image after the container has been removed. This keeps local
workstations from retaining large Oracle Database images between deliberate
certification runs. Images that were already present before the run are left in
place. Use `--preserve-pulled-images` when you intentionally want to keep a
freshly pulled image for debugging or repeated local investigation.

For final local release certification, prefer a fresh pull and cleanup for all
runnable entries configured in the ignored image-reference file:

```bash
python scripts/run-oracle-db-version-matrix.py \
  --include available \
  --image-ref-file .local/oracle-db-version-matrix/image-refs.json \
  --fresh-pull \
  --require-tested
```

`--include available` selects every single-instance entry that has a concrete
image reference from the tracked matrix, the ignored image-reference file, or
the command line. `--fresh-pull` pulls the selected images even if they already
exist locally, then removes those refreshed images after the short-lived
containers are removed. `--require-tested` makes the command fail unless every
selected entry reaches `tested`.

Run disconnected replay as part of the selected version check:

```bash
python scripts/run-oracle-db-version-matrix.py \
  --include oracle-free-26ai \
  --image-ref oracle-free-26ai=registry.example.invalid/oracle/database-free:26.1.0 \
  --with-disconnected-replay
```

Produce a blocked-results evidence report for the full inventory without
starting Docker:

```bash
python scripts/run-oracle-db-version-matrix.py --include all
```

The runner writes sanitized evidence to
`.local/oracle-db-version-matrix/oracle-db-version-matrix-report.json` by
default. That path is ignored by Git. The report includes matrix IDs, source
types, support statuses, and high-level test outcomes. It does not include
passwords, full connection strings, container names, container IDs, local image
layers, host-specific paths, raw Docker logs, payloads, or private endpoints.
When an entry is still blocked, the report includes only the public matrix ID,
container mode, declared source type, support status, and safe blocked reason.

The broader sink check script includes an explicit opt-in matrix gate. It runs
all available single-instance entries by default when enabled:

```bash
NATS_SINKS_RUN_ORACLE_DB_VERSION_MATRIX=1 scripts/check-sinks.sh
```

Use the release-time form when you want the check script to load local image
references, refresh images, remove them afterward, and fail if any selected
entry does not complete:

```bash
NATS_SINKS_RUN_ORACLE_DB_VERSION_MATRIX=1 \
NATS_SINKS_ORACLE_DB_VERSION_MATRIX_IMAGE_REF_FILE=.local/oracle-db-version-matrix/image-refs.json \
NATS_SINKS_ORACLE_DB_VERSION_MATRIX_FRESH_PULL=1 \
NATS_SINKS_ORACLE_DB_VERSION_MATRIX_REQUIRE_TESTED=1 \
scripts/check-sinks.sh
```

Use `NATS_SINKS_ORACLE_DB_VERSION_MATRIX_INCLUDE=all` or another matrix ID when
you intentionally want a different entry:

```bash
NATS_SINKS_RUN_ORACLE_DB_VERSION_MATRIX=1 \
NATS_SINKS_ORACLE_DB_VERSION_MATRIX_INCLUDE=all \
scripts/check-sinks.sh
```

## What The Live Runner Does

For single-instance Oracle Database entries, the runner:

1. validates the selected matrix entry and explicit image reference;
2. chooses a random loopback port;
3. generates a local-only Oracle password;
4. starts one short-lived Oracle Database container;
5. waits for a configured readiness phrase in Docker logs;
6. creates a generated runtime user with the permissions needed for local
   certification where the selected image supports that bootstrap path;
7. runs `python -m pytest -q -m integration tests/integration/test_oracle_sink.py`
   as that generated runtime user;
8. sets a fresh test table name and drop-before/drop-after flags;
9. optionally enables disconnected replay certification;
10. removes the container by default.

For entries that cannot be run yet, the runner stops before Docker and records
the blocked status. It does not invent a passing, expected, or failed
compatibility claim for entries that were not actually started and certified.

The runner refuses implicit or `latest` image tags. Use explicit tags or
digests so the evidence can be repeated later.

The broader sink gate can use the same pull-fresh cleanup flow:

```bash
NATS_SINKS_RUN_ORACLE_DB_VERSION_MATRIX=1 \
NATS_SINKS_ORACLE_DB_VERSION_MATRIX_ALLOW_PULL=1 \
scripts/check-sinks.sh
```

Set `NATS_SINKS_ORACLE_DB_VERSION_MATRIX_PRESERVE_PULLED_IMAGES=1` only when
you deliberately want the matrix image to remain cached locally.

## Status Values

Matrix evidence uses these status values:

| Status | Meaning |
| --- | --- |
| `tested` | The selected container started and Oracle sink certification passed. |
| `test_failed` | The selected container started, but certification failed. Raise a managed bug before fixing code. |
| `dry_run` | The selected plan was validated without starting Docker. |
| `requires_image_ref` | The inventory entry needs a concrete image reference from the operator. The evidence includes the entry-specific blocked reason. |
| `requires_manual_config` | The entry is documented but not executable by the single-instance runner. The evidence includes the profile-specific blocked reason. |
| `image_not_present` | The image is absent locally and `--allow-pull` was not selected. |
| `image_pull_failed` | Docker could not pull the selected image. |
| `container_start_failed` | Docker did not start the selected container. |
| `container_setup_failed` | The container started but reported a database setup failure before readiness. |
| `readiness_timeout` | The container did not report readiness before the bounded timeout. |
| `runtime_user_bootstrap_failed` | The runner could not create the generated least-privilege test user. |

## Autonomous Database Free Boundary

Autonomous Database Free Container Image entries are documented in the matrix
because they are relevant for Oracle sink compatibility discussions. They are
not currently executed by the single-instance runner because they require
additional operator setup and a different readiness and connection profile. Add
a narrower issue before turning those entries into live matrix steps.

## Support Statement

The matrix records evidence. It is not a blanket Oracle support promise. README
and Oracle sink documentation should describe Oracle Database support in terms
of tested versions, expected compatibility, known limitations, and documented
exclusions.

When a matrix run exposes a reproducible compatibility defect, create a managed
GitHub bug, add the smallest failing regression test first, fix the defect, and
attach sanitized matrix evidence to the issue.
