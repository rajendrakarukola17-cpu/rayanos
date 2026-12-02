# Step 1 storage cutover — integration blockers

This is a **source inspection**, not a scan of the user's home, a complete runtime inventory, or a migration plan safe to apply. No databases or services were touched. The standalone operator interface is preparation only; the application does not invoke it.

## Known path and lifecycle conflicts

- `config.py` resolves `TARGET_HOME`/`SUDO_USER` before falling back to `Path.home()`, then sets `DB_PATH` and `CACHE_DB_PATH` to the Celina data root. Gear 0 hardcodes `Path.home()/.celina/storage/shared/` in multiple modules. Those roots may refer to different users in an elevated process.
- `gear0_storage.py` honors `CELINA_STORAGE_DIR`, but many Gear 0 modules ignore it. The habits and self-heal plugins additionally accept `CELINA_HABIT_DB` and `CELINA_SELFHEAL_DB`; plugin overrides may be outside both conventional roots. Explicitly passed database paths elsewhere are also possible.
- The `memory.db` in the main root and the `memory.db` in the Gear 0 shared root can be distinct. They cannot both be silently mapped to a single target basename. Content equality must not be assumed, and the existing CLI refuses duplicate basenames.
- `autonomy/engine.py` and `memory_mcp_server.py` construct `memory.db` from `config.BASE_DIR` directly, rather than always using `config.DB_PATH`. Other direct root databases include `tasks.db`, `traces.db`, `ast_graph.db`, `priority_kg.db`, `spotlight_index.db`, and `kg.db`. `bitemporal_kg.py` and `security/mcp_guard.py` use their own `Path.home()` defaults; `token_speed.py` stores a distinct `cache.db` under `token_cache`. Relocating every apparent `.db` blindly would conflate independent databases.
- Some SQLite paths belong to other applications, such as Evolution contacts and Firefox history in `app_intents.py`, or are provided by users to the data-oracle plugin. They are not candidates for a blanket Celina-owned cutover.
- `gear0_storage.py` checkpoint inventory omits Gear 0 `context.db` and `semantic_memory.db`; when `CELINA_STORAGE_DIR` is overridden it may also look at a different directory from the corresponding active modules. Its restore copies databases onto targets and does not enforce stopped writers. Updating only the paths without redesigning checkpoint/restore can create incomplete backups or corrupt/replace active data.
- `state_ops.export_state` has a separate fixed inventory. It formerly included `ast_rag.db` but omitted the active `ast_graph.db` constructed by `memory_tiers.py`; the active name has now been added alongside the legacy name and tested with temporary WAL data. This does not establish a complete backup: the fixed inventory still misses other runtime locations and overrides. Its import replaces databases and unlinks WAL/SHM files. Moving databases without reviewing this separate export/import path would leave another inconsistent restore mechanism.

## Decisions and requirements before runtime wiring

The user chose to keep the two potentially distinct `memory.db` stores separate under distinct destination names, preserving their respective consumers, and to continue honoring explicit database-path overrides. The standalone CLI can now express a distinct destination basename for an inventoried source, but does not discover overrides or connect the mapping to runtime; a sample `gear0-memory.db` target is not yet an active runtime contract.

1. Define an explicit ownership/source-to-target mapping for each Celina-managed store, preserving separate stores and explicit path overrides. Include the effective target user, both `memory.db` candidates, separate caches and all backup/restore consumers; do not silently include third-party or caller-supplied databases. Inventory a representative installation with the operator's permission.
2. Resolve duplicate destinations explicitly and without overwriting or merging unknown data. The current basename-based CLI does not make this decision.
3. Design and test stopped-writer service coordination and fail-closed startup across every consumer, including old binaries or services that may still write. `--writers-stopped` is only an assertion, not enforcement.
4. Make checkpoint/export and restore/import consistent with the chosen mapping and writer-stop protocol, with recovery tests, sidecar handling, crash/durability review and clear behavior for overrides and legacy checkpoints. Existing restore paths are not approved as an online-safe migration.
5. Test fresh, existing, dual-root, override, WAL, incomplete-cutover and upgrade/restart cases on disposable data and a representative isolated target. Review security-owned `config.py` changes and protected hash policy before editing/re-pinning it.

A matching receipt or checksum does not establish integrity against an adversarial process, prevent subsequent source writes, or prove release authenticity. Do not run the cutover against real data until the design is integrated and independently reviewed.
