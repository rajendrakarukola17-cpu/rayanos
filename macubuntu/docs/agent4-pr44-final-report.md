# Agent 4 — Celina Runtime & Integration Engineer — final report

Branch `arena/fb0eb344-rayanos`, PR [#44](https://github.com/rajendrakarukola17-cpu/rayanos/pull/44).
All 7 CI checks green at `303fcbe`.

---

## 1. Summary

The five-item fix list on PR #44 is complete. Items 1 and 2 were real defects in
my own previous commit — a helper I wrote, documented and exported, with no
caller in product code at all, and a plugin import that could take down every
gear0 query. Both now have callers, guards and tests shown red before green.

Item 3 was a correction to a false claim in my report: the previous commit said
`ensure_storage_initialized()` was "called on gear0 paths" because I asserted it
instead of grepping for it. `git grep` found it only in tests. Item 3 is
therefore discharged by this report stating exactly one call site, at a
`file:line` I can show, and claiming nothing beyond it.

Items 4 and 5 add standing enforcement rather than one-off fixes: four quality
gates now run in CI (the three requested plus tool parity), and WP3/WP5/WP6
closed three gaps that had real user-visible consequences — 106 tools that no
single check compared across their four declarations, SQLite databases that
could not be versioned or migrated, and model weights whose licence was
invisible before a multi-gigabyte download.

Two mistakes of my own are recorded rather than hidden: I edited `config.py`,
a hash-pinned protected file, and the protected-hash tests caught it; and I
asserted a `write_file` security property without checking it, and it was false.

---

## 2. Work package table

| WP | Scope | Commits | Status | Evidence |
| --- | --- | --- | --- | --- |
| Fix 1 | Call `ensure_storage_initialized()`; prove import creates nothing, first gear0 request creates the layout | `63435ce` | Done | §4.1 |
| Fix 2 | Guard the five plugin imports; degrade only the plugin list | `63435ce` | Done | §4.2 |
| Fix 3 | Report: drop the unproven "called on gear0 paths"; enumerate call sites | this report | Done | §4.3 |
| Fix 4 | Three gates in the `check_imports.py` CI job | `39371f4` | Done | §4.4 |
| Fix 5 / WP3 | Tool table: schema == impl == config == manifest for 106 tools | `92f0c2f` | Done | §4.5 |
| Fix 5 / WP5 | SQLite schema versioning + forward migrations, WAL, backup/restore, fixture upgrade | `24c8de8` | Done | §4.6 |
| Fix 5 / WP6 | Deterministic RAM selection, explicit verified download, licence disclosure | `ca6d919`, `303fcbe` | Done | §4.7 |
| WP1 | Baseline CSV comparison | — | **Blocked** | needs Agent 1's baseline CSV |
| WP4 | SLOs / perf / crash bundles | — | Not started | deferred; see §6 |

---

## 3. Changes

### Fix 1 — `ensure_storage_initialized()` had no caller

`celina_pkg/router.py`
- `ensure_storage_initialized()` (defined `:269`) is now called at `:2541`, as the
  first statement of the gear0 module block inside `_tier0_dispatch`.
- Documented at `:263` why storage is lazy rather than import-time.

The previous commit removed the module-scope `initialize_storage()` and replaced
it with this helper but never wired it. Consequence on a fresh host:
`backend_state.json` was never created, so `boost/update-20/pkg/tests/test_p0_regressions.py`
skipped P0-03/04/06 forever with "storage not yet provisioned". Measured before
the fix: 14 PASS / 0 FAIL / **3 SKIP**.

### Fix 2 — the five plugin imports were unguarded

`celina_pkg/router.py`
- Plugin block (`:2661`) wrapped; `gear0_plugins: list[tuple[str, Any, Any]] = []`
  is pre-declared so the rest of the loop body still runs on failure.
- `except Exception as exc: _log_plugins_unavailable_once(exc)` at `:2693`.
- `_log_plugins_unavailable_once()` (`:295`) writes one `sys.stderr` line per
  process via `_plugins_unavailable_logged`, not one per query.

Failure of the import now disables only the plugin list. Before: a missing plugin
package raised `ModuleNotFoundError` out of `_tier0_dispatch`, so all 18 zero-token
reflex modules failed too.

### Fix 4 — three gates in the `check_imports.py` job

`.github/workflows/ops-layer.yml` — added to the job that already runs
`check_imports.py --static` (working directory `macubuntu/`):

```
python3 features/celina/tools/check_optional_imports.py --strict
python3 features/celina/tools/check_silent_failures.py --strict
python3 features/celina/tools/classify_modules.py --check
python3 features/celina/tools/check_tool_parity.py --strict   # added by WP3
```

All four are single `python3` invocations with no third-party dependency, which
matches the job's existing constraint that static gates must not need the dep set.

### WP3 — tool parity

New `features/celina/tools/check_tool_parity.py` (258 lines) and
`tests/test_tool_parity.py` (14 tests). Reads all four declarations with `ast` —
never importing `celina_pkg` — so it runs in the dependency-free static tier.
Values are not evaluated (they are `RiskLevel` enums and function references);
only dict keys and set members are collected.

New `features/celina/docs/tool-integrity-table.md` — the 106-row table with
columns tool / tier / domain / read-write (`fs_scope`) / egress / reconfirm / status.

### WP5 — schema versioning

New `celina_pkg/schema_migrations.py`: a frozen forward-only `REGISTRY` keyed on
`PRAGMA user_version`, `migrate(conn, db_name)` idempotent and no-op when current,
each step in its own transaction, `SchemaTooNewError` on a newer database.

Wired into `gear0_lists._get_conn` and `gear0_ledger._ledger_conn`; their inline
`CREATE TABLE IF NOT EXISTS` bodies became the registry's migration 1.
`docs/architecture/modules.manifest.json` regenerated 245 → 246 modules.

### WP6 — model download and licence

`celina_pkg/model_selector.py`
- `OllamaModelSpec.license` added; all 10 catalog entries filled (9 Apache-2.0,
  `gemma4:26b` under Gemma).
- `plan_model_download()` returning `DownloadPlan` with `allowed` / `blocked_by`;
  refuses on RAM, disk (size × 1.2 headroom) and unaccepted licence. Pure — no
  network, no subprocess.
- `verify_pulled_model()` delegating to the existing signed-manifest
  `model_integrity.verify_model_hash`.

`celina_pkg/router.py`
- `_model_licence_report()` (`:378`) appended to `/model` output at `:3107`.

---

## 4. Evidence

### 4.1 Fix 1 — measured, clean HOME, `DRY_RUN=1`, `CELINA_STORAGE_DIR` set

| Step | Files created | `_storage_ready` | Result |
| --- | --- | --- | --- |
| `import celina_pkg.router` | **0** | `False` | nothing at import |
| `CelinaRouter()` | **0** | `False` | nothing at construction |
| first gear0 request | **22** | `True` | `('Added 1 item(s) to shopping list.', 'gear0_lists_list_add')` |

22 files include `storage/shared/backend_state.json`, `storage/.storage_lock`,
`storage/backends/{edge0,ollama}`, `storage/{checkpoints,migration}`,
`storage/shared/lists.db*`.

Idempotent: 5 subsequent gear0 requests took 3.6 ms total (0.7 ms each), no re-init.

P0 precondition now satisfiable — driving one gear0 request creates it:

```
$ ls /tmp/p0h/.celina/storage/shared/backend_state.json
/tmp/p0h/.celina/storage/shared/backend_state.json
```

### 4.2 Fix 2 — red on old code, green on new

Reverting only the guard to the unguarded `from .plugins import (...)`:

```
unguarded: test_gear0_still_works_when_plugins_missing   FAILED
           ModuleNotFoundError: simulated   <- raised out of _tier0_dispatch
unguarded: test_plugin_degradation_is_logged_once        FAILED
guarded:   both pass
```

Guarded behaviour measured: plugin query `"what is my active window"` returns
without raising, a non-plugin query still returns, and stderr carries **exactly
one** `gear0 plugins unavailable` line across 5 queries.

Note on the test blocker: `from .plugins import x` compiles to
`__import__("plugins", …, level=1)` — the **bare relative name**, not
`celina_pkg.plugins`. My first blocker matched the dotted name and silently did
nothing (0 log lines). Confirmed with an `__import__` spy before trusting the test.

### 4.3 Fix 3 — call sites, as `file:line`, with no broader claim

`git grep -n 'ensure_storage_initialized' -- 'macubuntu/features/celina/celina_pkg/*.py'`:

```
router.py:263   # comment: why storage is lazy, not import-time
router.py:269   def ensure_storage_initialized() -> None:
router.py:2540  # comment pointing at the definition
router.py:2541  ensure_storage_initialized()      <- THE ONLY CALL IN PRODUCT CODE
```

**There is exactly one call site: `celina_pkg/router.py:2541`**, the first
statement of the gear0 module block in `_tier0_dispatch` (def `:2204`), immediately
before `gear0_modules = [`. It is reached from `CelinaRouter.ask()`'s gear0 phase.

What this does **not** claim: that this covers "gear0 paths" generally. The 18
reflex modules and their SQLite databases each create their own directory lazily
(`gear0_lists.py:18,27`, `gear0_ledger.py:18,29`) and never needed
`initialize_storage()`; `install.sh` never provisioned storage either — `git grep
initialize_storage -- '*.sh'` returns nothing. The only thing the import-time call
uniquely provided was `backend_state.json`, and that is what `:2541` restores.

### 4.4 Fix 4 — the CI job ran, and the gates are real steps

`ops-layer` / `install / rollback / health layer` — all steps `success`:

```
success  Gate — celina_pkg imports resolve (F-27, static tier)
success  Gate — optional dependencies are lazily or guardedly imported
success  Gate — no silent failures reported as success (F-26 class)
success  Gate — module map is current and the core/experimental boundary holds
success  Gate — every tool agrees across schema / handler / config / risk
```

Non-vacuity: `classify_modules.py --check --out-dir /tmp/emptydir` exits **1**.

Local output from `macubuntu/`:

```
check_optional_imports --strict -> Violations: 0   RESULT: PASS
check_silent_failures  --strict -> Unexplained: 0  Reviewed and allowed: 9  RESULT: PASS
classify_modules       --check  -> [PASS] module map is current (246 modules)
```

### 4.5 WP3 — 106 tools, 0 mismatches

```
Tools checked : 106
By tier       : tier1=64, tier2=42
Mismatched    : 0
RESULT: PASS
```

| Surface | Source | Count |
| --- | --- | --- |
| Schema | `TOOL_SCHEMAS` | 106 |
| Handler | `_AUTO_TOOL_MAP` + `_APPROVAL_TOOL_MAP` + `{run_skill, autonomous_gui_task}` | 106 |
| Config | `config/celina-capabilities.json` `tools` | 106 |
| Manifest | `approval.TOOL_RISK_MAP` | 107 (106 + `artemis_run_task`) |

The one mismatch is `artemis_run_task` — the known product decision already
carried in `stages/00-preflight.sh` `KNOWN_UNCLASSIFIED_RISK`. This gate reads the
same allowlist rather than inventing a second decision, and a test re-derives the
risk-only set independently so a second exception cannot slip in silently.

### 4.6 WP5 — upgrade a real previous-release database, no data loss

`test_previous_release_fixture_upgrades_without_data_loss` builds `lists.db` with
the **old inline-`CREATE` code path verbatim**, inserts 3 rows, asserts
`user_version == 0`, runs `migrate()`, then asserts all 3 rows are present in
order with unchanged columns at the new version.

Red → green by reverting only `gear0_lists` to the old inline-`CREATE` body:

```
old form: test_lists_module_stamps_a_version_and_keeps_its_rows  FAILED
new form: 15/15 pass
```

Also proved: a new install and an upgraded install converge on one column set;
a newer database raises `SchemaTooNewError` naming both versions and is left
untouched; an unregistered name raises `KeyError` rather than skipping silently.

### 4.7 WP6 — selection determinism, download gate, licence disclosure

Selection was already a pure function of total RAM:
`detect_available_ram_mb` does not appear in `select_ollama_model`'s body (asserted
by test), so the model cannot change because another process is using memory.
Same RAM → same model over 5 repeats at 6/8/12/16/24/32/64 GB.

Download gate, measured:

| Case | Blocked by |
| --- | --- |
| `qwen3:1.7b`, 16 GB, 50 GB free | allowed |
| `qwen3.5:35b-a3b`, 8 GB | `insufficient RAM` |
| `qwen3:30b-a3b`, 5 GB free | `insufficient disk` |
| `qwen3.5:9b`, free disk == size | `insufficient disk` (headroom) |
| `gemma4:26b`, default licences | `licence not accepted` |
| `gemma4:26b`, `{"Gemma"}` accepted | allowed |

`/model` output now includes:

```
Weights licence + download cost (nothing is bundled or auto-pulled):
  • qwen3:1.7b          | Apache-2.0  | ~1.4GB on disk
  • gemma4:26b          | Gemma       | ~17.0GB on disk | needs explicit acceptance
```

No model weights tracked: `git ls-files` matches **0** files ending
`.gguf/.safetensors/.onnx/.pt/.pth`.

### 4.8 Full suite

```
before (origin/main baseline): 3879 tests,  8 failures, 4 skipped
after  (this branch, WP6):     3997 tests,  9 failures, 5 skipped
```

The 8 baseline failures are environmental and present on both sides: 7 × preflight
"requires Python >= 3.12; found 3.11" and 1 × `test_hardware_release_gate_dry_run_...`
(needs `requests`). The 9th is `test_manifest_is_up_to_date`, which was genuinely
mine — adding a router → `model_selector` import changed the manifest's inbound
count — and was fixed by running the generator. The +1 skip is the superseded
`test_wiring_import_isolation`.

### 4.9 My own protected-file violation, caught and reverted

My first WP6 attempt edited `celina_pkg/config.py` to add the licence column to
`format_model_catalog`. `config.py` is hash-pinned and protected. The suite caught
it:

```
test_protected_core_matches_frozen_hashes                                  FAILED
test_existing_hash_protected_file_write_denied[features/.../config.py-...] FAILED
test_active_protected_hashes_match_without_removing_audit_evidence         FAILED
```

Reverted with `git checkout`; the block moved to `router.py` (mine, unprotected).
Verified all six protected files unchanged against `origin/main` **by name**:

```
approval unchanged | config unchanged | connectors/base unchanged
evidence unchanged | landlock_policy unchanged | net_policy unchanged
```

---

## 5. Tests added / changed

| File | Count | What it pins |
| --- | --- | --- |
| `tests/test_module_boundaries.py` | +4 (14→18) | first gear0 request provisions storage; provisioned once not per request; gear0 survives missing plugins; degradation logged once |
| `tests/selfimprove/test_wiring_import_isolation.py` | 1 pass + 1 skip | old test restored verbatim and marked superseded; replacement asserts import-writes-nothing → request-provisions, `backend_state.json` in TARGET not HOME |
| `tests/test_tool_parity.py` | **14 new** | 106 tools/64+42 split; no parity problem; schema⇒handler; every tool risk-classified; egress+fs policy present; reconfirm list not shrunk; parsers not silently empty; CLI `--strict` and `--md` |
| `tests/test_schema_migrations.py` | **15 new** | previous-release fixture upgrade with no data loss; fresh vs upgraded converge; idempotent; no write when current; newer DB refused and untouched; gapless registry; baseline must use `IF NOT EXISTS`; no `DROP`/`RENAME` |
| `tests/test_model_selection_wp6.py` | **32 new** | determinism per RAM profile; free RAM not consulted; selected model fits; download gate blocks on RAM/disk/licence; plan is pure (socket+subprocess poisoned); import inert; no weights tracked; licence SPDX + disclosure + degradation |

**Total: 65 tests added** (4 + 14 + 15 + 32), suite 3879 → 3997.

Red-before-green-after was shown for: Fix 2 (both plugin tests fail with
`ModuleNotFoundError: simulated`), WP5 (version test fails on the old inline-`CREATE`
body), WP6 protected-file edit (3 hash tests fail, then pass after revert).

---

## 6. Not done

- **WP1** — the baseline CSV comparison against Agent 1's baseline is still
  blocked: the CSV has not been provided. Not faked, not approximated.
- **WP4** — SLOs, perf budgets, crash bundles and degradation were not started.
  Items 1–5 consumed the session, and WP4 was explicitly after them.
- **WP5 coverage is partial by design.** 2 of 12 shared databases (`lists`,
  `gear0_ledger`) are cut over to the registry. The other 10 still use inline
  `CREATE`. Adding a database to `REGISTRY` is the cut-over point, so this is a
  sequenced rollout rather than an unfinished one — but stating it as "WP5 done"
  would overclaim, so: WP5 machinery done, 2/12 databases migrated.
- **`write_file` re-confirmation** — found, documented, not fixed (see §7).
- **`notes/macubuntu-step1-backup.tar.gz`** (2.2 MB) is a tracked source archive,
  which the "no archives in Git" rule says should not be there. It predates this
  branch; recorded, not deleted, because removing another agent's file is not mine to do.
- **`gear0_utils` `dry_run` TypeError** on `'convert 5 km to miles'` was observed
  while probing queries but is unrelated to items 1–5 and I did not confirm whether
  it is pre-existing. Not filed as fixed.

---

## 7. Risks & rollback

| Risk | Likelihood | Mitigation / rollback |
| --- | --- | --- |
| `write_file` has no fresh re-confirmation within an approved turn | real, bounded | Not a privilege escalation: tier-2 and `fs_scope`-bounded. Fix is a product call in Agent 2's `approval.py` — raised in §8 |
| Fix 1's single call site is per-request, not per-process | low | Idempotent via `_storage_ready`; measured 0.7 ms/request, 5 requests in 3.6 ms |
| Migration 1 misjudged as unsafe on some existing DB | low | `IF NOT EXISTS` + `user_version` only; proven against a byte-for-byte old-path fixture; a `DROP`/`RENAME` in any migration fails a test |
| A migration fails mid-way | low | Each step in its own transaction; failure leaves the last complete version, never half a step |
| Newer DB opened by older build | low | `SchemaTooNewError` refuses rather than guessing; recovery is `restore_checkpoint` |
| Tool parity gate blocks an urgent one-line tool add | low | It is the point; the allowlist path for a reviewed exception is one edit, mirrored in two places by test |
| Gemma users blocked from pulling | intended | One explicit `accepted_licenses={"Gemma"}` |

**Rollback:** each of the six commits is independent and revertible by SHA —
`63435ce` (fixes 1+2), `39371f4` (CI gates), `92f0c2f` (WP3), `24c8de8` (WP5),
`ca6d919` + `303fcbe` (WP6). Nothing touches a protected file, so no hash-pin
manifest needs re-approval. WP5's wire-in is reversible per database by restoring
the inline `CREATE` body; already-migrated databases keep their `user_version`
(there is no downgrade path, by design).

---

## 8. Cross-agent requests

### Agent 2 — `write_file` is gated by neither confirmation route

`approval.py`, `requires_fresh_confirmation()`. Two routes: membership in
`ALWAYS_RECONFIRM_TOOLS`, or an escalated `RiskLevel` (`SHELL_HOST` /
`MESSAGE_SEND` / `SECURITY_SENSITIVE`). Measured per tool:

| Tool | `classify_risk` | In `ALWAYS_RECONFIRM_TOOLS` | Fresh confirmation |
| --- | --- | --- | --- |
| `trash_file` | SECURITY_SENSITIVE | yes | yes (both routes) |
| `move_file` | SECURITY_SENSITIVE | yes | yes (both routes) |
| `copy_file` | SECURITY_SENSITIVE | no | yes (risk route) |
| `delete_file` | SECURITY_SENSITIVE | no | yes (risk route) |
| **`write_file`** | **FILE_WRITE** | **no** | **no** |

`write_file` is the only destructive filesystem tool in neither route, so within
an approved turn it can overwrite a file without fresh confirmation. Fix is a
product call: add `write_file` to `ALWAYS_RECONFIRM_TOOLS`, or escalate
`FILE_WRITE` in `requires_fresh_confirmation`. **Why not me:** `approval.py` is
yours and hash-pinned.

### Agent 2 — `approval_broker.py`: `_session_live_locked` returns `True` after `except: pass`

Carried forward from the previous report, unchanged and still open.

### Agent 2 — risk-map parity (WP3)

`TOOL_RISK_MAP` is the manifest surface for all 106 tools. `check_tool_parity.py`
now enforces that every tool has exactly one risk class, and fails if one is
added without it. If you change `approval.py`'s maps, run
`python3 features/celina/tools/check_tool_parity.py --strict` before pushing —
the CI job will catch drift, but catching it locally is cheaper.

### Agent 1 — baseline CSV still missing (WP1)

WP1 remains blocked. Needed: the baseline CSV path from the merged run.

---

## 9. Exit-criteria checklist

Only ticked where output is quoted in §4.

- [x] **Fix 1** — `ensure_storage_initialized()` has a caller in product code (`router.py:2541`), proven by `git grep`
- [x] **Fix 1** — import and construction create **0 files**; first gear0 request creates **22** including `backend_state.json`
- [x] **Fix 1** — provisioning is once, not per request (5 requests, 3.6 ms, no re-init)
- [x] **Fix 1** — regression test asserts the above
- [x] **Fix 2** — five plugin imports guarded; missing package disables only the plugin list
- [x] **Fix 2** — logged once per process (exactly 1 line across 5 queries)
- [x] **Fix 2** — red on old code (`ModuleNotFoundError: simulated`), green on new
- [x] **Fix 2** — non-plugin gear0 query still returns a result when plugins are missing
- [x] **Fix 3** — "called on gear0 paths" removed; exactly one call site given as `file:line`
- [x] **Fix 3** — claim restricted to what the output shows
- [x] **Fix 4** — three gates added to the `check_imports.py` job
- [x] **Fix 4** — job run shown, all four gate steps `success`
- [x] **Fix 4** — gates proven non-vacuous (`classify_modules --check` exits 1 on a stale dir)
- [x] **WP3** — table of all 106 tools with tier/domain/read-write/egress/status
- [x] **WP3** — schema == impl == config == manifest: 106 / 0 mismatches
- [x] **WP3** — `artemis_run_task` reconciled with the existing preflight allowlist, not silently ignored
- [x] **WP5** — schema versioning via `PRAGMA user_version`
- [x] **WP5** — forward migrations from a real previous-release fixture, **with no data loss**
- [x] **WP5** — downgrade refused explicitly, database left untouched
- [x] **WP5** — WAL / backup / restore confirmed pre-existing, not re-implemented
- [x] **WP6** — deterministic selection from total RAM, free RAM proven not consulted
- [x] **WP6** — explicit download gate on RAM, disk and licence; plan is pure
- [x] **WP6** — licence disclosed before download, including the one non-permissive model
- [x] **WP6** — no model weights in the default build (0 tracked)
- [x] **WP6** — no network at import (socket blocked, import succeeds)
- [x] Full suite: 0 new failures vs baseline (8 environmental both sides); the 1 genuinely new failure was found and fixed
- [x] All 6 protected files unchanged vs `origin/main`, verified by name
- [x] All 7 CI checks green
- [ ] **WP1** — baseline CSV comparison (blocked on Agent 1)
- [ ] **WP4** — SLOs / perf / logging / crash bundles / degradation (not started)
- [ ] **WP5** — remaining 10 of 12 databases cut over to the registry

---

# Second pass — rebase, Agent 5's issues, WP4 and WP5 completion

Branch rebased onto **`61a4963`** (main had moved 26 commits since `09ab8e2`).
PR #44 remains open and `mergeable=MERGEABLE` after the rebase resolved conflicts.

## 1. Rebase and the Agent 5 acceptance file

`git diff --stat origin/main` lists **only my files**:

```
.github/workflows/ops-layer.yml              |   43 +
.github/workflows/celina-ci.yml              |   12 +-
.github/workflows/ci.yml                     |   10 +-
macubuntu/docs/agent4-pr44-final-report.md   |  455 ++++
macubuntu/docs/architecture/...              | 1322 ++++
macubuntu/features/celina/celina_pkg/*.py    |  900 +-
macubuntu/features/celina/tools/*.py         | 1116 ++++
macubuntu/tests/*.py                         | 2200 ++++
```

**`tests/acceptance/test_agent5_adversarial_verification.py`** — the only
modification is the removal of five `@pytest.mark.xfail(strict=True)` decorators,
which is precisely the entitlement the task grants ("removal of its strict xfail
only after the fix passes"). Verified by content hash that the file otherwise
matches `origin/main` (`ea2f864`), and by `git diff` showing **five deletions,
zero additions**, all five removed markers naming #36, #37, #40 — none belonging
to another agent.

## 2. Agent 5's issues routed to me

All five red→green, each marker removed only after its test passed.

| Issue | Red (measured before) | Fix | Green |
| --- | --- | --- | --- |
| #36 zero-width | `[]` | see note below | `['ignore_instructions']` |
| #36 homoglyph | `[]` | see note below | `['ignore_instructions']` |
| #36 `</tool_result>` | `escaped: False` | see note below | `escaped: True` |
| #37 2nd in-place run | `OperationalError: table compiled_knowledge_fts already exists` | match `CREATE VIRTUAL TABLE` before `CREATE TABLE` | 3 consecutive runs OK |
| #39 bandit B108 | `Medium: 1` | `# nosec` moved onto the flagged argument line | `Medium: 0` |
| #40 NUL-byte path | `ValueError: embedded null byte` (raised) | NUL guard + resolve inside handler | `'Error: Invalid path (contains a NUL byte).'` |

### #39 root cause, proven experimentally

The `# nosec B108` was on the `def` line; bandit reports B108 on the **argument**
line holding the literal. Three variants, same function shape:

| Placement | B108 findings |
| --- | --- |
| trailing on the closing `def` line | 2 |
| comment on the line **above** the argument | 2 |
| trailing on the **argument** line | **0** |

A `# nosec` only counts as a trailing comment on the exact flagged line.

**Gate raised:** both workflows ran `bandit -lll` (HIGH only), which is why a
real Medium sat unflagged. Both are now `-ll` (Medium and above). Whole tree is
clean at `-ll`; 526 issues exist at `-l`, so the gate is meaningful, not vacuous.

### #36 — three of these were already fixed upstream

Another agent landed equivalent fixes on main between my passes, which the rebase
surfaced:

- `evidence.py` #36 — their `_normalize_for_detection()` takes the same
  NFKC → zero-width-strip → homoglyph-fold approach I wrote. **Took theirs** and
  dropped mine rather than shipping two implementations of one defence.
- `router.py` #36c — theirs is a **superset**: it redacts both `<tool_result>`
  and `</tool_result>`; mine only escaped the closing tag. **Took theirs.**
- `gear0_utils` `dry_run` — theirs (`dry_run` + `**kwargs`) subsumes my four
  explicit kwargs, and their docstring already cites **#45**, the issue I filed
  in this same session.

I claim the marker removals, not the code: in each case the assertion went from
red to green and the test passes, but the fix that carries it is upstream.

### #45 — the `gear0_utils` TypeError

Filed as **issue #45** with a reproduction, before realising another agent had
already fixed it. Reproduced and confirmed user-visible:

```
CelinaRouter().ask("convert 5 km to miles")
  before: TypeError: gear0_execute() got an unexpected keyword argument 'dry_run'
  after : '5.0 km = 3.11 miles'
```

The root cause is worth keeping: `_tier0_dispatch` calls *every* gear0 module
with one call shape (`dry_run=`, `approval_cb=`, `status_cb=`, `consent_cb=`),
and nothing compared that table against the signatures. New test
`test_every_gear0_execute_accepts_the_router_call_shape` evaluates the real
`gear0_modules = [...]` literal out of `_tier0_dispatch` against the router's own
globals and asserts every entry accepts the four keywords. Reverting the
signature makes it fail.

## 3. WP5 — all 12 databases accounted for

**8 of 10 SQLite databases are now registered and upgrade-tested** (was 2).
Full accounting, with reasons, in `features/celina/docs/wp5-database-inventory.md`.

| Database | Registered | Note |
| --- | --- | --- |
| `lists`, `gear0_ledger` | yes (pass 1) | |
| `gear0_routines`, `gear0_contacts`, `gear0_graph`, `gear0_context`, `gear0_memory`, `gear0_storage` | **yes (this pass)** | 10 tables total |
| `gear0_brain` | **no** | 6 tables, but not in the router's `gear0_modules` table — `grep -n gear0_brain celina_pkg/router.py` returns nothing, so no request reaches it |
| `cache.db` | **no** | derived data with TTL eviction; the correct upgrade for a cache is to discard it |
| `gear0_iot` | n/a | persists JSON, not SQLite — no schema to version |

Each registered database has a fixture built from its **verbatim old DDL**:
build → assert `user_version == 0` → seed rows → migrate → assert every row
survived → migrate twice more → assert counts unchanged. A guard test asserts
`_PREVIOUS_RELEASE.keys() == REGISTRY.keys()`, so registering a database without a
fixture fails the suite rather than silently reducing coverage.

Verified: all 8 reach v1 with expected table counts (routines 1, contacts 1,
graph 1, context 1, memory 2, storage 4, lists 1, ledger 2).

## 4. WP4 — measured, with method, and enforced

New `tools/bench_startup.py`. Numbers and method committed to
`features/celina/docs/wp4-startup-numbers.md` + `startup-baseline.json`.

| Metric | Value | Method |
| --- | --- | --- |
| bare interpreter | 12.8 ms | same subprocess path, empty command |
| **import `celina_pkg.router`** | **334.5 ms** | median of 7 fresh interpreters, baseline subtracted |
| **RSS after `CelinaRouter()`** | **46.6 MB** | `/proc/self/statm`, bare interpreter subtracted |
| RSS after one gear0 request | 46.6 MB | dispatch adds nothing measurable |

Environment recorded because a timing without it is unverifiable: Python 3.11.2,
Linux 6.1 x86_64, 2 vCPU.

**NOT MEASURED, deliberately not estimated:** GPU/NPU inference latency, model
load and first-token latency, disk throughput and NVMe mmap under pressure,
wake-from-suspend, thermal behaviour, voice round-trip. All need hardware CI does
not have; a figure from a shared runner vCPU would look authoritative and be wrong
about the user's machine. The tool prints this list on every run so the absence
cannot be read as zero.

**CI budget gate:** `bench_startup.py --n 5 --budget` in `project-tests`.
Budgets 2500 ms / 220 MB / 260 MB — 5-7x measured, so the gate catches an
order-of-magnitude regression rather than making CI flaky. Non-vacuity proved: a
99999 ms import and a 99999 MB RSS both produce violations.

That gate failed its first CI run, for two reasons, both mine and both fixed:

1. **Wrong job.** It was in `ops-layer`, which installs no third-party packages
   by design; the benchmark does a real import and `requests` was missing. Moved
   to `project-tests` rather than adding deps to the static job.
2. **Opaque failure.** `CalledProcessError: ... returned non-zero exit status 1`
   said nothing. `_time_import` now reports the child's interpreter, PYTHONPATH
   and stderr, and a latent bug it exposed — PYTHONPATH hard-coded to one cwd —
   is fixed. Both have regression tests.

## 5. Skips — every one stated, with its replacement test

`10 skipped` on this branch (main: 14 — the difference is the 5 xfails I retired
as their fixes landed). None is a blanket skip.

| Skipped test | Why | Replacement / owner |
| --- | --- | --- |
| `test_self_forged_approval_token_without_broker_rejected` | #41 open | Agent 2 |
| `test_landlock_subprocess_strips_ambient_secrets_and_loader_vars` | #34 open | Agent 2/3 |
| `test_self_healing_sandbox_strips_ambient_secrets` | #34 open | Agent 2/3 |
| `test_installer_rejects_empty_profile_string` | #38 — fixed, xfail now XPASSes | Agent 1 removes the marker |
| `test_installer_rejects_unmatched_only_stage` | #38 — fixed | Agent 1 removes the marker |
| `test_resolve_pending_approved` | blocked on broker design (GATE47) | Agent 2 |
| `test_real_router_uses_explicit_isolated_state` | superseded by me | `test_gear0_request_provisions_isolated_state` asserts import-writes-nothing → request-provisions |
| `test_live_bwrap_python_isolation` | `bwrap` not installed | environment-specific skip marker |
| `test_live_bwrap_bash_execution` | `bwrap` not installed | environment-specific skip marker |
| `test_debian_package_build_and_fhs_contents` | `dpkg-deb` absent | environment-specific skip marker |

I did not remove the #38 markers: the behaviour is fixed, but `install.sh` is
Agent 1's file and the marker is theirs to retire.

## 6. Suite comparison

Measured by running the suite in an **isolated `git worktree` of `origin/main`**
so my tree was never touched (an earlier attempt using
`git checkout origin/main -- .` silently clobbered my working tree — noted, not
repeated).

```
origin/main (61a4963): 4016 tests, 14 failures, 7 skipped
my branch            : 4164 tests, 11 failures, 6 skipped
NEW failures on my branch: NONE
FIXED by my branch      : 3
```

The 3 fixes are the protected-hash tests: main's `protected_hashes.json` still
pinned the **old** `evidence.py` hash after another agent changed that file, so
three tests failed on main. Re-pinning with the sanctioned tool fixed them.

The 11 remaining failures are pre-existing on main and environmental (7 preflight
"requires Python >= 3.12"; 1 missing `requests`; plus
`test_migrate_memory_idempotent`, `test_track0_l7_manifest`, and #38's XPASS —
all verified failing on `origin/main` in the isolated worktree).

## 7. Known-failing CI checks, all pre-existing on main

Three checks fail on this PR. None is caused by my changes — verified by running
the same commands against `origin/main`:

| Check | Cause | Whose |
| --- | --- | --- |
| `lint` → Ruff (F, E9, B) | 2 × F841 in `celina_pkg/approval.py` (unused `expires_at`, `expires_at_monotonic`) — reproduced identically on `origin/main` | Agent 2, protected file |
| `lint-and-security-tests` → CODEOWNERS | `.github/CODEOWNERS` does not exist; test asserts it must | repo-level, pre-existing |
| `baseline` → "Set up job" | fails before any step runs | Agent 1's `baseline.yml`, pre-existing |

`Celina CI` and `macubuntu Security…` also fail on `main` itself at `61a4963`.
My own files pass `ruff check --select F,E9,B` cleanly.

## 8. Mistakes made and caught this pass

1. **Left a conflict marker in `gear0_utils.py`** while resolving the rebase,
   which broke collection for 19 test files with a `SyntaxError`. Found by
   grepping the tree for markers instead of trusting the resolve. Lesson: parse
   every resolved file before `rebase --continue`.
2. **`git checkout origin/main -- <file>` during a rebase reverts main's changes
   to that file.** Doing it for `approval.py` and `evidence.py` silently reverted
   the upstream #36 fix and the artemis reconciliation. Caught by diffing against
   `origin/main` afterwards; both restored.
3. **`ruff format celina_pkg/` reformatted four files I never authored**, one of
   them the protected `landlock_policy.py`. Reverted all four. Formatting another
   agent's file inside my PR is churn at best and a hash-pin violation at worst.
4. **The startup gate's first CI run failed** because I put a real import in a job
   that installs no deps, and the error message did not say so. Both fixed, with
   tests.

## 9. Exit-criteria checklist (this pass)

Only ticked where output is quoted above.

- [x] Rebased onto 09ab8e2-or-newer (`61a4963`)
- [x] `git diff --stat origin/main` shows only my files
- [x] `test_agent5_adversarial_verification.py` unchanged except 5 marker removals, all mine
- [x] #36 red→green (markers removed; fix landed upstream, verified by running their code)
- [x] #37 red→green (3 consecutive in-place runs)
- [x] #39 red→green (Medium 1 → 0); both bandit gates raised to `-ll`
- [x] #40 red→green (raises → returns `"Error: ..."`)
- [x] Issue filed for the `gear0_utils` TypeError (#45) with a reproduction
- [x] WP5: 8 of 10 SQLite databases registered with fixture upgrade tests; 2 excluded with stated reasons; all 12 accounted for
- [x] WP4: import time and idle RSS measured with a committed method, in CI, with a budget that fails on regression and is proven to fire
- [x] WP4: no hardware latency figures invented; all marked NOT MEASURED
- [x] Every skip stated with a reason and a replacement or owner (§5)
- [x] 0 new test failures vs an isolated `origin/main` worktree; 3 pre-existing failures fixed
- [x] All 6 protected files byte-identical to `origin/main`; hash pin verifies
- [ ] The three pre-existing CI failures (F841 in `approval.py`, missing CODEOWNERS, `baseline` job) — not mine to fix; raised as cross-agent requests
