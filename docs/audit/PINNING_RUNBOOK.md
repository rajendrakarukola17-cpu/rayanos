# Model Pinning Runbook (RY-03)

Status: **BLOCKED until a networked maintainer confirms trusted upstream hashes.**

This runbook describes the release pinning workflow for every entry in
`models/pins.proposed.json`. No SHA-256 value may be copied from a local
 download or guessed. The current sandbox could not reach Hugging Face, so all
32 entries remain `BLOCKED` and unpinned.

## Release/install profile

Release installs must refuse any manifest entry whose `pinned_sha256` is
`None`, before downloading it. The default downloader path is fail-closed:

```bash
cd rayanos
PYTHONPATH=macubuntu/features/celina python3 -m celina_pkg.download_models --all
```

A nonzero result naming unpinned models is expected until the owner-reviewed
pins are landed. Do not add `--allow-unpinned` to a release or installation
workflow.

## Development profile

A developer may explicitly use the unpinned path for local testing:

```bash
PYTHONPATH=macubuntu/features/celina python3 -m celina_pkg.download_models \
  --all --allow-unpinned
```

This mode is visibly warned as unverified and must not be treated as release
verification. Downloads still use atomic `.part` files, minimum-size checks,
format checks, Git LFS-pointer rejection, and concurrent-directory locking.

## Owner pinning procedure

1. On a networked machine, run `python3 macubuntu/tools/pin_models.py` (or
   `--only <filename>` for a reviewed subset).
2. For each model, obtain the LFS `oid`/SHA-256 and exact byte size from the
   official upstream repository or its official release/checksum metadata.
3. Independently open the upstream file/release page and spot-check the source,
   revision, license, and file size. Record any license restriction before
   accepting a model.
4. Record the source evidence in `models/PROVENANCE.md` and update the matching
   row in `models/PINS_TODO.md` with maintainer, UTC date, and evidence status.
5. Only after human review, update the manifest's pinned hash and exact size in
   a separate pinning commit. Never use a hash computed only from a download as
   the trusted pin.
6. Run the focused downloader tests and the default release command. A release
   is not ready while any selected model is unpinned, blocked, or format-invalid.

## Required evidence

For every row, the maintainer must preserve: upstream URL, repository revision,
file path, trusted SHA-256 source, exact byte size, license decision, reviewer,
and UTC date. Until those fields are available, the row remains `BLOCKED` and
its hash remains empty.

## Current sandbox evidence

The Phase 0 inventory recorded 32 manifest entries, zero pinned SHA-256 values,
and zero downloadable/verified entries. The attempted upstream API access failed
with a TLS/SSL EOF in this sandbox. This is recorded evidence of an environment
limitation, not permission to invent replacement values.
