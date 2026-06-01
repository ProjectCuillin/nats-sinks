# Oracle Database Version Matrix

This directory contains the default inventory used by
`scripts/run-oracle-db-version-matrix.py`. It is intentionally an inventory and
not an instruction to download every Oracle Database image.

Keep `matrix.json` as the public inventory. Put local image references in an
ignored file such as `.local/oracle-db-version-matrix/image-refs.json` instead
of editing the tracked matrix. Start from `image-refs.example.json`, replace
placeholder tags with approved Oracle Container Registry, internal mirror, or
locally built Oracle `docker-images` output, and use explicit image tags or
digests rather than `latest`.

The historical SingleInstance entries usually require Oracle installation media
or an internally mirrored image that the maintainer is licensed to use. The
project does not commit Oracle binaries, pulled layers, generated database
files, wallets, passwords, or private registry names.

Example dry run:

```bash
python scripts/run-oracle-db-version-matrix.py \
  --include oracle-free-26ai \
  --image-ref oracle-free-26ai=container-registry.oracle.com/database/free:EXPLICIT_TAG \
  --dry-run
```

Example release-time run for every runnable entry in the local image-reference
file:

```bash
python scripts/run-oracle-db-version-matrix.py \
  --include available \
  --image-ref-file .local/oracle-db-version-matrix/image-refs.json \
  --fresh-pull \
  --require-tested
```

`--include available` selects every single-instance matrix entry with a
configured image reference, either from `matrix.json`, the image-reference file,
or a command-line `--image-ref` override. `--fresh-pull` deliberately pulls the
selected images again for release validation and removes those refreshed images
after the short-lived containers are removed. Add `--preserve-pulled-images`
only when you need to keep the refreshed image for local debugging.
