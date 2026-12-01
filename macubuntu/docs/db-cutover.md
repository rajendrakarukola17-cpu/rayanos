# SQLite cutover preparation — not production-ready

The `celina_pkg.db_cutover` module is a **standalone preparation tool**. The application still uses its current database paths: this tool does not stop services, switch runtime consumers, update checkpoints or provide a complete upgrade procedure. Do not apply it to real data until those pieces and the security review are complete.

The tool considers direct `.db` children of **each explicitly supplied source directory**. It does not infer home directories, plugin overrides, `CELINA_STORAGE_DIR`, or other locations. An omitted source can hide a collision; the operator must inventory all active paths first. A bare command without `--apply` produces a JSON plan without creating a destination. It refuses duplicate basenames, existing unmarked destinations or receipts, orphan, symlink or nonregular source sidecars, source rollback journals, destination sidecars for new databases, and symlinked paths. It rechecks new destination sidecars and receipts after copying but before publication; that check is not atomic with publication.

For tests or a future reviewed procedure, the syntax is:

```text
python -m celina_pkg.db_cutover --source-dir /absolute/path/to/legacy-shared \
    --source-dir /absolute/path/to/other-legacy --destination-dir /absolute/path/to/new-db

python -m celina_pkg.db_cutover --source-dir /absolute/path/to/legacy-shared \
    --source-dir /absolute/path/to/other-legacy --destination-dir /absolute/path/to/new-db \
    --apply --writers-stopped
```

If two source files share a basename, the planner can assign one a distinct filename using `--map-name /absolute/source/memory.db gear0-memory.db`; the mapping must refer to an inventoried source and the resulting targets must all be unique. This does not alter any runtime consumer, and a mapping must be explicitly supplied on every plan and apply. The chosen name is illustrative until a coordinated runtime design is implemented. User decisions are to preserve the two memory stores separately and keep explicit path overrides; this tool does not yet automatically discover or honor overrides, and a directory scan can include unrelated files, so do not assume it selects the correct databases.

The example paths are placeholders, not instructions to run a migration now. Before any future apply, **all old writers must actually be stopped** and must remain stopped through a coordinated, tested runtime cutover. `--writers-stopped` is an operator assertion; the tool does not verify process or service state. Copies use SQLite backup and do not delete source files or intentionally overwrite destinations. Completed copies have receipts; a repeated apply is accepted only if the receipt and source state still match.

A batch is **not an all-or-nothing transaction**. Existing conflicts prevent all copying, but a later failure can leave earlier copies and receipts. JSON statuses identify `copied`, `already-completed`, `error`, `conflict`, and `not-attempted`; exit 1 reports conflicts and exit 2 reports invalid invocation or path. A crash between publishing a copy and its receipt requires manual review. The checks are not an adversarial race defense or a crash-durability protocol; a later writer or path change can invalidate assumptions. Review every conflict rather than deleting or overwriting files to make the tool pass.
