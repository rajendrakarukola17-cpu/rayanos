# Model diagnostics (initial control-centre foundation)

Run `./install.sh --doctor --models-fast` from `macubuntu/`, or
`ops/bin/health_check.sh --models-fast` for the ops gate. For JSON, use
`PYTHONPATH=features/celina python3 -m celina_pkg.model_health --json`.
Set `CELINA_MODEL_ROOT` to override the repository root containing `models/`.
The check reads complete files and can take considerable time for large models.

The inventory covers specialist model paths, Main Brain tiers, Gear 0.5
workers and downloader manifest entries. Entries without a file of their own
are omitted; several roles may refer to the same file. Approximate download
sizes are not exact file sizes, so only non-empty size is checked. An absent
expected hash is reported as unverified, not healthy. A matching local
`SHA256SUMS.gear0` detects drift but is not authenticated; signed manifest
entries or pinned download hashes are distinguished from local records. The
existing model loader's fail-closed signature verification remains unchanged.
The production signing key is not currently provisioned.

`--models` requests a full check but load/inference benchmarking and SQLite
caching are **not implemented**; it reports that limitation and fails rather
than claiming a load succeeded. No GGUF parser is run by the fast check.

`celina_pkg.events` is a bounded, best-effort in-process event bus. It
emits selected router stages, route metadata and completions; events can be
dropped when subscribers are slow. A background writer mirrors events to a
rotating JSONL file for cross-process `celina tail -f` (or
`python -m celina_pkg tail -f`). It is not an SSE endpoint or a guaranteed
audit log. Consumers of the in-process queue must subscribe from a running
asyncio loop and call `unsubscribe` on disconnect. Not every router return
path emits a completion yet. External changes to a service manager's
environment do not modify an already-running process; the existing
per-request environment reads alone do not provide remote configuration reload.
