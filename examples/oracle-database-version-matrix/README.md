# Oracle Database Version Matrix

This directory contains the default inventory used by
`scripts/run-oracle-db-version-matrix.py`. It is intentionally an inventory and
not an instruction to download every Oracle Database image.

Copy `matrix.json` to a local ignored file before adding concrete image
references from Oracle Container Registry, an internal mirror, or locally built
Oracle `docker-images` output. Use explicit image tags or digests rather than
`latest`.

Example dry run:

```bash
python scripts/run-oracle-db-version-matrix.py \
  --include oracle-free-26ai \
  --image-ref oracle-free-26ai=container-registry.oracle.com/database/free:EXPLICIT_TAG \
  --dry-run
```

When a live run uses `--allow-pull`, the runner removes any image it pulled
after the short-lived container is removed. Images that were already present
locally are preserved. Add `--preserve-pulled-images` only when you need to keep
the freshly pulled image for local debugging.
