# FIXES — prioritized fix backlog

Only issues **verified in this tree** are listed. Each row names the file and
line where the defect lives, so an agent can act without re-auditing.
Severity: **blocker** (breaks deploy) · **high** (silent wrong behaviour) ·
**medium** (operational risk) · **low** (hygiene).

Status: `fixed` = addressed on this branch · `open` = needs a maintainer
decision or a change outside this layer.

---

## Blockers

| ID | Severity | Area | Root cause | Fix | Files | Status |
| --- | --- | --- | --- | --- | --- | --- |
| F-01 | blocker | Celina install | `features/celina/install.sh:188` resolved units as `${CELINA_DIR}/system/systemd/…`, i.e. `features/system/systemd/` — one directory too shallow. Every unit was reported missing and `fail()` fired. | Probe `${REPO_DIR}`, `${CELINA_DIR}/../../system`, then `${CELINA_DIR}/../system`, honouring `CELINA_UNIT_SRC` (for the .deb layout). | `features/celina/install.sh:186-210` |  **fixed** — verified `would render …` names all three units — `tests/test_unit_codeparity.py` guards the rendered `Documentation=`/`ExecStart` paths, so the source-path regression cannot return silently |
| F-02 | blocker | Celina install | Same block: the blanket `s|%h|$HOME|` ran **first**, so the `%h/.local/share/celina/venv/bin/python3` rule could never match. The rendered unit kept `venv/bin/python3`, which does not exist (the venv ships `bin/python`). | Venv rule first, `%h` second. Proof: old order → `…/celina/venv/bin/python3`; new order → `…/venv/bin/python`. | `features/celina/install.sh:196-206` |  **fixed** — verified both orders side by side — `tests/test_unit_codeparity.py` asserts the rendered `ExecStart` targets `venv/bin/python`, so a future reordering of the `sed` rules fails a test instead of shipping |
| F-03 | blocker | Deploy plan | `install.sh --core-only/--enable` did not exist; the deploy plan referenced flags the repo never had. | Added `ops/bin/install_features.sh` with the full verb set, registry-driven. | `ops/bin/install_features.sh` | **fixed** |
| F-04 | blocker | CI | The only workflow is `macubuntu/.github/workflows/ci.yml`; GitHub reads `.github/` **at the repo root**, so nothing runs on push today. | Add a root workflow that runs `macubuntu/ops/bin/verify_layer.sh` (and optionally the in-tree suite with `working-directory: macubuntu`). | `.github/workflows/` (absent) | **stale — premise false** |
| F-05 | blocker | Secrets | 11 files across 4 paths were **tracked at the repo root**: `.gnupg/` (2), `.celina/storage/` (7), `.config/celina/evidence_anchors/` (1), `.config/celina/models.ini` (1). The row's original "`memory.db` (28 real rows)" was wrong and is corrected below. | Untracked (files left on disk); purge from history post-merge. **Verdicts, all three:** **GPG — public ring only, no rotation** (`pubring.kbx` + `trustdb.gpg`; no `private-keys-v1.d/`, no `secring.gpg`, no `random_seed` ever tracked). **memory.db — purge as hygiene, not disclosure**: it holds 2 conversation rows, 1 fact, 1 reminder and 8 skill names — 76 characters of user/assistant content, 0 emails, 0 phone-like strings, 0 URLs, 0 card-like numbers. It is not a PII incident, it is a tracked binary that churns every run. The "28 real rows" figure that made this read as a disclosure blocker was never in the file. **models.ini — purge, no template**: `llm/preset_generator.py:181` regenerates it at `~/.config/celina/models.ini`, so it is build output. | `.gnupg/`, `.celina/storage/`, `.config/celina/` | **fixed** — untracked; history purge scheduled on `main` (same 4 paths) |

## High

| ID | Severity | Area | Root cause | Fix | Files | Status |
| --- | --- | --- | --- | --- | --- | --- |
| F-06 | high | Units | `celina-proactive.service:11` ran `~/.local/bin/celina-proactive`, which the installer never created — guaranteed crash-loop. | `make_wrapper celina-proactive celina_pkg.proactive.daemon` + explicit `--interval 5` (the daemon's own default flag). | `system/systemd/celina-proactive.service`, `features/celina/install.sh:168` | **fixed** |
| F-07 | high | Units | `celina-npu@.service` and `celina-web-watch@.service` ran `/usr/bin/python3` (PEP 668, no pinned deps) and resolved `celina_pkg` from a **repo checkout path** (`/home/%i/macubuntu`, `WorkingDirectory=`), which does not exist on a host that installed from a `.deb`. | Both run the Celina venv and resolve `celina_pkg` from `%i/.local/share/celina/app` (`PYTHONPATH`/`WorkingDirectory`), matching every other Celina unit. `Documentation=` updated too. | both units | **fixed** |
| F-08 | high | Installed unit | `celina-voice.service:19` passes `--voice-daemon`, but `island_ui.py:1825-1832` only understands `--toggle/--voice/--quit/--auth-anim`. The flag is silently ignored. | Implement `--voice-daemon` or change the unit to `--voice`. | `system/systemd/celina-voice.service`, `celina_pkg/island_ui.py` | **fixed** |
| F-09 | high | Consistency | Two independent switches for the same features: `ENABLE_*` in `core/common.sh:245-300` (stages) and the new `ops` registry. Enabling a feature in one place leaves the other unaware → real drift risk. | Make stage 40 read `ops/features.registry.json` for its package lists, or generate the `ENABLE_*` defaults *from* the registry. | `core/common.sh`, `ops/features.registry.json`, `ops/bin/check_feature_flags_sync.py` | **fixed** (`check_feature_flags_sync.py` + `test_feature_flags_sync.py`) |
| ~~F-10~~ | ~~high~~ | **CLOSED (mechanism corrected)** | `stages/40-continuity-audio.sh:122` installs `libimobiledevice-utils ifuse usbmuxd v4l2loopback-dkms …` with `\|\| true`. A total apt failure is swallowed and stage 40 still exits 0. | Route through `record_manual`/`record_fail` so a failed install is visible in the run summary. | `stages/40-continuity-audio.sh:115-132` | **CLOSED** — the recorded mechanism was wrong: `install.sh:299` exports `FAILED_FILE` and `install.sh:524` exits 1 on it (verified; a test already asserted this). Real defect: `apt_install_each` returned 0 on total failure, so `if ! apt_install_each` at :119 and every `|| record_manual` fallback were dead. Fixed + regression test |
| F-11 | high | Embedded HTTP | `celina_pkg/embeddings.py` issued raw `requests.post` with **no retry and no backoff** (`_embed_via_ollama`, `offload`). A single 503 or timeout silently degraded the backend for the whole 120 s cooldown. | Bounded retry (3 attempts) on 408/425/429/5xx, bounded jittered backoff (≤1.3 s, verified), timeout retried once with a 1.5× budget, 404 never retried, cooldown set only on true exhaustion. `offload()` retries once and never raises. | `celina_pkg/embeddings.py`, `tests/test_embeddings_http_retry.py` (12 tests) | **fixed** |
| F-12 | high | Advisory | The Celina spec in the deploy plan described `uvicorn celina_pkg.api:app`, FastAPI and pydantic as core. Celina is a D-Bus daemon; there is no `api.py`. Following that spec would add an unauthenticated HTTP surface. | Kept D-Bus. `ops/bin/health_check.sh` now **fails** if `fastapi/uvicorn/pydantic/starlette` ever appear in the registry or manifest. | `ops/features.registry.json`, `ops/bin/health_check.sh` | **fixed** |

## Medium

| ID | Severity | Area | Root cause | Fix | Files | Status |
| --- | --- | --- | --- | --- | --- | --- |
| F-13 | medium | Rollback | `install.sh --rollback` restores stage snapshots, but nothing reverses *feature* installs (apt packages, flatpak apps, rendered units). | `ops/bin/rollback.sh` — marker-driven, dependent-aware, apt-in-use aware, protected floor. | `ops/bin/rollback.sh` | **fixed** |
| F-14 | medium | Health | No post-deploy gate existed; a half-installed feature looked identical to a working one. | `ops/bin/health_check.sh` (FAIL/WARN/PASS, drift detection, `--json`, `--quiet`). | `ops/bin/health_check.sh` | **fixed** |
| F-15 | medium | Dependencies | Only `pip-audit` on requirements existed; nothing validated the *host* (binaries, versions, OS). | `ops/bin/preflight.sh` + `ops/deps.manifest.json` + `ops/bin/check_deps.py`. | `ops/bin/*`, `ops/deps.manifest.json` | **fixed** |
| F-16 | medium | Docs | Root `README.md` is 9 bytes; the real documentation is `macubuntu/README.md` and is not discoverable. | Do **not** overwrite the project README — add a root pointer (next commit) that links to `macubuntu/` and the ops layer. | `README.md` | **fixed in follow-up commit** |
| F-17 | medium | Repo hygiene | 136 tracked files outside `macubuntu/`: ~120 logs (≤143 KB each), 2.3 MB `macubuntu-step1-backup.tar.gz`, ad-hoc inventory scripts. 2.9 MB of an 11 MB repo. | Move to `notes/` or drop. | `notes/` | **fixed** (moved root logs/CSVs/backups/inventory scripts to `notes/`, deleted `.profile` and `.sudo_as_admin_successful`) |
| F-18 | medium | Units | `celina-web-watch.timer` has no `Unit=`; the matching unit is `celina-web-watch@.service` (needs an instance). Already tracked in `macubuntu-pending-work.md:35`. | Explicit opt-in model; do not enable by default. | `system/systemd/celina-web-watch@.timer`, `system/systemd/celina-web-watch@.service` | **fixed** — renamed to `celina-web-watch@.timer` with `Unit=celina-web-watch@%i.service`, `WantedBy=timers.target`, not enabled by default |
| F-19 | medium | apt | `stages/40:47` installs `scrcpy` whenever `ENABLE_ANDROID_MIRROR` is on, but `99-verify` treats scrcpy as an *Android* mirror while the deploy plan calls the feature `iphone-mirror`. Naming implies iPhone support that scrcpy does not provide (iOS devices are handled by libimobiledevice/ifuse instead). | Keep the registry name `iphone-mirror` (deploy-plan compatibility) but document: scrcpy = Android, ifuse/libimobiledevice = iPhone. | `ops/features.registry.json` (`notes`) | **fixed** (documented) |

| F-25 | low | Missing modules | `celina_pkg/security/` and `celina_pkg/plugins/` have **no `__init__.py`** (namespace packages), yet 5 modules do `from .security import mcp_guard` and `router.py:82` does `from .plugins import …`. Stale `__pycache__/` masks this in a developer checkout; a clean install (and any non-cached run) raises `ModuleNotFoundError`. | Add `celina_pkg/security/__init__.py` and `celina_pkg/plugins/__init__.py` (empty, docstring only). Low risk: every import is of a submodule, never of a re-exported name. | `celina_pkg/security/`, `celina_pkg/plugins/` | **fixed** — zero-byte markers added; severity lowered high→low (does not reproduce as a crash, see correction below) |
| F-26 | high | Broken imports | `celina_pkg/llm/lifecycle_router.py:380` imports `.evidence` (resolves to `celina_pkg.llm.evidence`) and `celina_pkg/tools/visual_intelligence.py:30` imports `.vision_tools`; **neither module exists** in the tree. **Correction to the original row:** neither import is at module scope — both sit inside a `try:` (the first inside `except Exception: pass`, the second inside `except ImportError`), so neither raises at import time. The real damage is silent: the first makes every cloud-escalation audit receipt a no-op while `cloud_escalation` still executes, and the second disables visual analysis while the tool reports success. | Implement the two modules, or delete the imports and their call sites if the features were dropped. Cannot be guessed safely from the call sites alone. | `celina_pkg/llm/lifecycle_router.py`, `celina_pkg/tools/visual_intelligence.py` | **fixed** — 1 renamed/retargeted, 1 dead code deleted (classification above) |
| F-27 | medium | CI blind spot | `macubuntu/.github/workflows/ci.yml` ran `compileall` (syntax) and a handful of selected imports, but never resolved the package's *own* import graph, so F-25/F-26 could not fail CI. | Added `ops/bin/check_imports.py` — **tier 1** resolves every celina-internal import with `ast` against the tree (no third-party deps, needs py3.12 for the six PEP 701 files; never allowlistable, since a missing `celina_pkg.*` is always a repo defect) and **tier 2** (`--runtime`) sweeps real imports, excusing a module only when `ops/import_allowlist.txt` names the exact dependency that is *actually* missing **and** that dependency is genuinely absent. Wired into `verify_layer.sh` and the root `ops-layer` workflow. Landed **red** on purpose: it names F-26's two sites and nothing else, and goes green only when they are fixed. | `ops/bin/check_imports.py`, `ops/import_allowlist.txt`, `ops/bin/verify_layer.sh`, `.github/workflows/ops-layer.yml` | **fixed — landed red** (2 broken internal imports reported) |

### F-26 — classification (recorded before the fix commit)

Each site gets exactly one verdict, with the evidence that decided it.

**1. `llm/lifecycle_router.py:380` — `.evidence` → `celina_pkg.llm.evidence`:
RENAMED (retarget the path).**

`celina_pkg/evidence.py` exists at the package root and is precisely the module
the surrounding code names: the section header at line 361 reads "Patch 3 —
Egress Audit Receipts (evidence.py integration)", and the docstring at 376 says
"Log every cloud escalation into evidence.py". The author intended `.evidence`
to mean that module; the extra `llm.` is the typo. No `llm/evidence.py` has ever
existed in any commit.

Retarget verified against the real API before editing, not assumed:

```
$ record_execution(tool_name=..., arguments=..., result_text=...,
                   why_reasoning=..., tier="tier2")
record_execution OK -> dict
```

Every keyword the call site passes is accepted by
`EvidenceLedger.record_execution` (evidence.py:321). So the retarget makes the
call work; it does not merely make it importable.

**2. `tools/visual_intelligence.py:30` — `.vision_tools` → `celina_pkg.tools.vision_tools:
DEAD CODE (delete the import and its caller).**

`analyze_screenshot` has never existed in this repository — `git log --all
--diff-filter=A -- '*vision_tools*'` is empty, so this is not a rename of
anything. Its only caller is the `if HAS_VISION_TOOLS:` block in the same file,
and the module that contains it, `tools/visual_intelligence.py`, is imported by
nothing: `grep -rn visual_intelligence` finds only an unrelated MCP capability
(`mcp/os_desktop_server.capture_visual_intelligence`) and a UI toggle. Deleting
the import and the branch removes a claim that image analysis happens without
touching the screenshot/approval logic that does work.

Not stub-shaped: nothing is created to satisfy the import. The reference goes
away because there is no implementation behind it and none was ever written.

**Consequence worth stating plainly:** with fix 1 applied, cloud escalation
starts writing the audit receipts it always claimed to write. Nothing else in
this commit adds capability. Fix 2 removes a silent no-op.

### Correction: the F-25 failure mode as originally written was wrong

Empirically checked on a clean copy of the tree with **no `__pycache__`**:

```bash
PYTHONPATH=<clean> python3 -P -c 'from celina_pkg.security import mcp_guard; print("OK")'
# OK
```

`celina_pkg` is a regular package, and PEP 420 namespace sub-packages resolve
perfectly well inside one: `security/` and `plugins/` import, and so do their
submodules, straight from a clean checkout. The `Namespace/` path, the
`__init__.py` conditionals, and the systemd `ExecStart` absolute paths all
resolve the same. So **F-25 does not reproduce**; the "stale `__pycache__` masks
it" mechanism in the original row was wrong.

What the clean-copy sweep *does* show (240 modules): 193 import clean, 6 raise
`SyntaxError` under 3.11 (PEP 701, already known and not a defect), and 41 fail
for one reason only — a third-party package is not installed here (`requests` 36,
`yaml` 3, `httpx` 1, `gi` 1). **Zero** failures are celina-internal. Under a
dependency-complete image every one of them imports.

`__init__.py` is therefore a *hygiene* change, not a correctness fix. The
`Namespace/` concern in the original row was never tested; there is no
`Namespace/` directory in this tree.

### Note on F-25 (originally withheld, now fixed)

Two empty `__init__.py` files would fix it, and the blast radius is small (every
import is of a *submodule*, so adding an empty package marker only changes
whether the import resolves — it cannot shadow an existing module). It was originally left
open because it changes the shape of a security-path package in the assistant's
own source tree, and that branch's mandate was the install/ops layer. It is now
fixed — but note that the paragraphs above were written before anyone tested the
claim, and the correction section below supersedes them.

Reproduce (now fixed — the files exist and are empty):

```bash
wc -c macubuntu/features/celina/celina_pkg/{security,plugins}/__init__.py   # 0 0
```

To confirm the *non*-finding, strip the caches and import from a clean copy:

```bash
cp -r macubuntu/features/celina /tmp/nsA
find /tmp/nsA -name __pycache__ -type d -exec rm -rf {} +
PYTHONPATH=/tmp/nsA python3 -P -c 'from celina_pkg.security import mcp_guard; print("OK")'
# OK   <- also worked before the .pyc marker was added; see the correction above
```

### F-26 — verify the fix end to end

```bash
# The retargeted import now writes a real audit receipt instead of no-op'ing.
PYTHONPATH=features/celina python3 -c '
from celina_pkg.llm.lifecycle_router import _log_cloud_egress
_log_cloud_egress(model="cloud-frontier", redacted_bytes=12, token_estimate=3,
                  latency_ms=1.5, approval_id="ap-1", redacted_count=1, ok=True)
'
# Pre-fix: silently nothing (ModuleNotFoundError swallowed by `except ... pass`).
# Post-fix: one line appended to ~/.local/share/celina/evidence/ledger.jsonl.

# The dead reference is gone rather than stubbed.
grep -rn 'vision_tools' macubuntu/features/celina/celina_pkg/ ; echo "rc=$? (1 = no matches)"
```

### F-27 — verify the gate

```bash
python3 macubuntu/ops/bin/check_imports.py --static     # needs >= 3.12
# imports: static OK (257 modules, 166 third-party import statements)
```

## Low

| ID | Severity | Area | Root cause | Fix | Files | Status |
| --- | --- | --- | --- | --- | --- | --- |
| F-20 | low | Installer UX | `features/celina/install.sh` uses `set -uo pipefail` **without `-e`**, and `run()` swallowed the exit status of the command it ran, so an unguarded `run` failure (e.g. the `cp -r` of `celina_pkg`) was invisible unless the caller wrote `\|\| fail`. | `-e` is **deliberately** absent: "continue on error" is the documented default and `--fail-fast` opts in, so adding `-e` would break intended behaviour. Fixed the actual defect instead: `run()` now returns the command's status, and the three source-tree copies are guarded with `\|\| fail`. | `features/celina/install.sh:53-60,135-138` | **fixed** |
| F-21 | low | CI | `ops-layer.yml:70-71` installed `pytest pytest-asyncio jsonschema …` and `pip` unpinned, contradicting the repo's own P4-D5 "zero unpinned" rule. The original row misattributed this to `ci.yml`, whose installs were (and are) fully pinned — so the "self-contradicting" framing was wrong: the enforcing workflow was compliant, the non-enforcing one was not. | Pin via a new source file `tools/requirements-ci.txt` (mirrors `requirements-tier-b.txt`) and install it with `-r`; pin `pip` to the same `24.3.1` used in `ci.yml`. | `macubuntu/tools/requirements-ci.txt`, `.github/workflows/ops-layer.yml` | **fixed** |
| F-22 | low | Template | `features/celina/config/env.template` ships `OPENROUTER_API_KEY="PASTE_YOUR_KEY_HERE"`; a user can mistake it for a working default. | Use an empty string like every other key. | `features/celina/config/env.template` | **fixed** (`env.template:15` now ships `OPENROUTER_API_KEY=""`; `test_env_template_and_key_unset.py`) |
| F-23 | low | Backups | `macubuntu-step1-backup.tar.gz` (2.3 MB) is versioned. | Store outside git (release asset) or drop. | repo root | **stale — premise false** |
| F-24 | low | Installer exits | `install.sh` exit code 3 means "rollback completed"; tooling that treats non-zero as failure cannot distinguish it from an error. | Documented in `install.sh` header already; leave, but callers must special-case 3. | `install.sh:10` | **n/a** |

---

## Already committed on this branch

Everything marked **fixed** above, plus `ops/README.md` (deviations table),
`ops/AUDIT_INVENTORY.md`, `ops/AUDIT_SECRETS.md`, and the `.gitignore` additions
(`ops/state/`, `ops/logs/`, `macubuntu/logs/`, `macubuntu/state/`, `.gnupg/`).

## How the fixed rows were verified

| Row | Evidence |
| --- | --- |
| F-01/F-02 | `features/celina/install.sh --dry-run` now prints `would render celina.service from …/system/systemd/celina.service` for all three units, and a side-by-side `sed` shows `venv/bin/python` (new) vs `venv/bin/python3` (old). |
| F-06/F-07/F-08 | `tests/test_unit_codeparity.py` (23 assertions): every `~/.local/bin/*` a unit references exists in `make_wrapper`; every `-m celina_pkg.…` resolves; no unit uses `/usr/bin/python3`; every `--flag` passed to a Celina module appears in that module's source. |
| F-11 | `tests/test_embeddings_http_retry.py` — 12 tests: 503/429 retried, 404 not retried, exhaustion sets cooldown, cooldown short-circuits the next call, timeout gets the short cooldown, malformed 200 not retried, `offload()` never raises, backoff bounded **and** jittered, retry budget ≤ 3. |

Both suites pass on Python 3.11 and 3.12. The whole `celina_pkg` tree also passes
`python3.12 -m compileall` (the same gate CI uses).

## Verification hooks

```bash
./macubuntu/ops/bin/preflight.sh          # host + repo shape + tracked secrets
python3 macubuntu/ops/bin/check_deps.py   # dependency floors
./macubuntu/ops/tests/smoke_test.sh       # integrations
./macubuntu/ops/bin/verify_layer.sh       # the layer's own merge gate
```

---

## Read-through of the open backlog (2026-12-01)

Every open row was checked against the tree rather than taken at face value.
Three findings, because the backlog had been carrying claims nobody re-tested.

**Two rows were false and are closed as stale.** F-04 asserted no root workflow
existed and nothing ran on push; three do, all triggering on `push` and
`pull_request`. F-23 listed a backup tarball that is neither present nor
tracked. Neither is a defect — both described a tree that no longer exists.

**One row was already fixed and was still marked open.** F-08's `--voice-daemon`
mismatch is gone: the unit now runs `-P -m celina_pkg.voice --worker`.

**F-10 was real but the recorded mechanism was wrong, and has been corrected.**
The row's "understated" diagnosis claimed `record_fail()` appends to
`$FAILED_FILE` and "nothing reads that file to set an exit code". That is false.
`install.sh:299` calls `init_runtime_state` and exports `FAILED_FILE` before any
stage runs, and `install.sh:524` reads it and `exit 1`s. `tests/
test_apt_failure_visibility.py` already drove stage 40 end to end with a failing
`apt-get` and asserted `returncode == 1` — and it was passing before any change.

The actual defect is narrower, and only shows up if you test the guard rather
than the exit code: `apt_install_each` ended on the `done` of its loop, so it
returned **0 even when every package failed**. Consequences:

  * the `if ! apt_install_each ... then record_fail ... fi` guard at
    `stages/40-continuity-audio.sh:119` was unreachable — the stage never emitted
    its specific "apt_install_each failed for continuity/audio packages" entry,
    only the per-package `apt: <pkg>` lines;
  * every `apt_install_each ... || record_manual "Install X manually"` fallback
    (stages 40, 55) was dead code — a package that genuinely could not be
    installed never produced its actionable manual-install note.

Fixed in `core/common.sh` by returning a real status while keeping the
per-package `record_fail` behaviour. `apt_install_each` is now `0` on all-ok, `1`
on partial or total failure. Regression test:
`test_apt_install_each_reports_failure_instead_of_always_succeeding`, verified
non-vacuous (old code prints `all_fail=0 … guard=dead`; new code `1 … fires`).

Remaining open, by severity:

| Row | Severity | Why it survives the read |
| --- | --- | --- |
| ~~F-09~~ | ~~high~~ | **CLOSED** — `ops/bin/check_feature_flags_sync.py` + `tests/test_feature_flags_sync.py` now enforce `ENABLE_*` defaults against the registry; checker prints `feature_flags_sync: OK` and its test passes |
| ~~F-10~~ | ~~high~~ | **CLOSED** — installer exit code was always correct; the real defect was `apt_install_each` always returning 0, which killed the manual-install fallbacks. Fixed in `core/common.sh` + regression test |
| ~~F-17~~ | ~~medium~~ | **CLOSED — premise false.** The row claimed 98 `.log` files "tracked at the repo root"; there are **zero** at the root. All 98 live under `notes/`, where captured run logs are the point — not a defect |
| ~~F-18~~ | ~~medium~~ | **CLOSED — premise false.** The pair is consistent: the timer sets `Unit=celina-web-watch@%i.service` and installs into `timers.target`; the service is `Type=oneshot` with `WantedBy=multi-user.target`. Instantiated-template ↔ timer wiring is correct |
| ~~F-20~~ | ~~low~~ | **CLOSED** — `-e` is deliberately absent (documented "continue on error", `--fail-fast` opts in). Real defect was `run()` swallowing status; now returns it, and the three source-tree `cp -r` calls are guarded |
| ~~F-21~~ | ~~low~~ | **CLOSED** — row misattributed this to `ci.yml` (whose installs were always pinned, so it never "self-contradicted"). Offender was `ops-layer.yml:70-71`; now pinned via `tools/requirements-ci.txt` |
| ~~F-22~~ | ~~low~~ | **CLOSED** — `env.template:15` ships `OPENROUTER_API_KEY=""` |

**Zero open rows.** Every row in this document has been re-tested against the
tree rather than taken at face value; four (F-04, F-17, F-18, F-23) were false
premises describing a tree that no longer existed or never did, two (F-09,
F-22) were already fixed but still marked open, and one (F-21) named the wrong
file. Where a row diagnosed the right area but the wrong mechanism (F-10,
F-20), the mechanism was corrected before the fix.

## Process note: verifying a "no semantic change" claim (2026-12-02)

`6bce0c7` ("apply ruff format repo-wide") carries the claim *AST-identical for
241 files*. When two protected files started failing the hash gate, that claim
was the thing to check — and the first check said **"not identical"**, which was
wrong. Both answers were wrong, in opposite directions:

| Attempt | What it did | Result |
| --- | --- | --- |
| 1 | `git show 6bce0c7^:<path>` from the **repo root** | empty blob -> parses as an empty module -> "not identical" (false alarm) |
| 2 | same command with the **`macubuntu/` prefix** | real blob -> "identical" (correct) |

The failure mode is worth naming: `git show <rev>:<path>` exits 0 and returns an
empty string for a path that does not exist at that revision. Nothing errors. An
empty file is valid Python, so `ast.parse()` succeeds and the comparison quietly
returns "different" — a verification step that can compare against *nothing* and
report a confident answer.

Rules that came out of it:

1. **Verify with the tool the gate uses.** The hash gate hashes bytes; the claim
   was about semantics; `ast.dump()` is the right instrument. Reading `git show`
   output by eye is not a check.
2. **Assert the input was real.** Any comparison over a fetched blob must first
   assert the blob is non-empty. The script that re-blessed the hashes now does
   this and refuses to continue otherwise.
3. **Paths in this repo are ambiguous by default.** The tree has both
   `macubuntu/features/...` and root-level files, and `.github` exists in two
   places. Always state the prefix.
4. **Sample ≠ audit.** The first pass re-blessed the two hashes that happened to
   fail and moved on. Three more of the six were also stale. If a control covers
   N items, check N.

Related, and the reason this note exists at all: two protected files had drifted
because a *formatting* commit changed bytes without updating the recorded digest.
The gate was right to refuse them. A red gate on correct code is not noise to be
suppressed — it is the control reporting that the record and the tree disagree.

### Also recorded here: a control that was never wired

`macubuntu/CODEOWNERS` was never read by GitHub (wrong location), used
root-relative-looking paths that were actually relative to `macubuntu/`, and
named team handles that cannot resolve on a user-owned repository. Its 23 rules
have never been enforced, including for the CI workflows themselves. Fixed by
adding `/.github/CODEOWNERS`; **the file alone still enforces nothing** until
branch protection on `main` enables "Require review from Code Owners".

## Process note: a failing gate can be failing for a reason other than its own (2026-12-02)

Three CI gates were red on `main`, and each one's error message pointed at the
wrong thing. Fixing the first exposed the second; fixing the second exposed the
third. None of them were ever doing their job.

| Gate | Reported | Actually |
| --- | --- | --- |
| `ruff lint` (ci.yml) | exit 1, no findings listed | `ruff` could not parse `pyproject.toml`: `UP045` is newer than the pinned `ruff==0.8.4`. It never linted a file. |
| `ruff format --check` (celina-ci.yml) | never ran | Job died at the previous step every run. A rule for 3 files, unseen for the life of the job. |
| `pip-audit` (ci.yml) | exit 1 | `ERROR: package requests has duplicate requirements` -- two `-r` flags merge into one resolution set and reject a pin both files legitimately share. It never scanned anything. |

Three lessons, all cheap to apply and expensive to skip:

1. **A gate that fails must print what it found, not just that it failed.** If the
   output is a parser/usage error, the gate is not testing the thing it is named
   after. Verify by running the gate on a file you *know* is clean; "it exits 1"
   is not evidence that it is working.
2. **A step that has never executed is not a passing step.** The format check sat
   below a step that always failed, so its status was invisible. Add an explicit
   precondition step ("the config must parse") ahead of any gate whose tooling has
   a config file -- that failure mode is otherwise indistinguishable from a real
   finding.
3. **When unblocking one gate, expect the next one to be broken too.** Each of
   these hid the next. Budget for the chain, and re-run the whole job after each
   fix rather than assuming green.

Applied here: a "ruff config must parse" step in both workflows, `pip-audit` run
once per requirements file, and `ruff format --check` now green for the first
time -- it immediately caught a formatting regression in the very commit that
unblocked it, which is the strongest evidence yet that it runs.

## Test debt: the connector gate is a third deny surface (2026-12-02)

`tests/audit/unit/conftest.py` opens the two intentional deny gates
(`tools._broker_owned_system_executor_available`, `approval.request_bound_approval`
/ `verify_and_consume`). It does **not** touch `connectors.base.AllowDenyGate`,
which has two deny-only methods of its own:

    def request_approval(...) -> bool:
        # A caller-provided Boolean callback is not an authenticated grant.
        return False

    def resolve_pending(self, action_id, approved):
        # A supplied Boolean is not a broker-issued authorization.
        return None

Two tests assert the *allow* branch of those and therefore cannot pass:

| Test | Asserts | Why it cannot pass |
| --- | --- | --- |
| `test_resolve_pending_approved` | `resolve_pending(..., True) == action` | returns `None` unconditionally |
| `test_record_execution_ledger_error_swallowed` | a mutation succeeds through `_with_approval` | `request_approval` returns `False`, so `_with_approval` denies before `fn()` |

Both are `@pytest.mark.skip` with the reason naming this design, not the test.
No fixture opens `AllowDenyGate`: doing so would be a *third* production deny
gate flipped in test scope, and unlike the tool/approval gates it would be
asserting a behaviour the design says must not exist ("a check that returns a
boolean to an untrusted caller which then invokes an actuator is *not* this
boundary").

**Follow-up worth doing:** `test_record_execution_ledger_error_swallowed` states
a purpose – `_record_execution` swallows ledger errors – that is testable
without the allow path, by calling `_record_execution` directly with an
`EvidenceLedger` stub that raises. That rewrite should be preferred over
un-skipping it when the broker work lands.

`tests/audit/unit` now fails only on `test_approval_concurrency.py`, which is
Category A (it deliberately does not patch `verify_and_consume_atomic`).

## Found while closing the backlog: `artemis_run_task` is risk-gated but not a tool (2026-12-02)

`macubuntu-pending-work.md` tracks a "risk-map-only extra": 106 tool names in
the schema/implementation/config/disk/domain/manifest surfaces versus 107
entries in `approval.TOOL_RISK_MAP`. It was recorded as a cosmetic count
mismatch. It is not — it is a real inventory inconsistency.

The extra entry is `artemis_run_task`. It is declared as
`RiskLevel.SECURITY_SENSITIVE` in `TOOL_RISK_MAP` and listed in
`ALWAYS_RECONFIRM_TOOLS`, and `ArtemisBridge.run_task()` gates itself on
`request_bound_approval` + `verify_and_consume`. But it appears in **none** of
the tool-surface declarations:

| Surface | Contains it? |
| --- | --- |
| `approval.TOOL_RISK_MAP` | **yes** — SECURITY_SENSITIVE |
| `approval.ALWAYS_RECONFIRM_TOOLS` | **yes** |
| `config.TIER2_APPROVAL_TOOLS` (from neural-schema) | no |
| `neural-schema.json` `tier2_approval_tools` | no |
| `neural-schema.json` `tool_domains` | no |
| `tools.TOOL_SCHEMAS` | no |
| `tools._APPROVAL_TOOL_MAP` / `_AUTO_TOOL_MAP` | no |
| `celina-capabilities.json` | no |

So it is upstream of the schema: a capability with a risk classification and an
approval gate, but no schema, no handler, and no manifest entry.

**Why this is not exploitable today.** Two independent reasons:

1. It is not reachable from LLM tool dispatch — nothing in `router*.py`,
   `tools/__init__.py` or `gear0*.py` references Artemis, so no model turn can
   select it.
2. If it ever were dispatched, the boundary fails closed before it matters:
   `capabilities.check_tool_execution_boundary("artemis_run_task", ...)` returns
   `(False, "Blocked by OS capability manifest: tool 'artemis_run_task' has no
   capability declaration.")`. Verified by direct invocation.

**Why it should still be fixed.** The declaration order is backwards. If
someone wires Artemis into the tool surface later, or reorders the checks so the
manifest gate is not first, the approval tier list will not know about it — the
tool would carry an approval gate nobody declared in the tier vocabulary. An
undeclared-but-live Android actuation surface (install APKs, send SMS, place
calls, delete data) is the wrong thing to leave implicit.

**Why it was not fixed here.** Making the counts agree is a five-surface change
(risk map, tier list, `tool_domains`, `TOOL_SCHEMAS`, handler map) plus the
`celina-capabilities.json` entry, its semantic hash and its raw checksum. That
is *adding a tool*, which is a product/security decision — it decides whether
Celina exposes Android automation to the model at all — not a bug fix. The
attempt was made, pushed through three of the five surfaces, and the repo's own
parity gate correctly refused it at `TOOL_SCHEMAS`; that is the gate working.
Reverted rather than forced.

**Recommended resolution**, in either direction:

- *Expose it*: add the `TOOL_SCHEMAS` entry, an `_APPROVAL_TOOL_MAP` handler,
  `tier2_approval_tools`, `tool_domains`, the manifest entry (tier `tier2`,
  `network_egress` `lan_mdns`, `auth_operation` `host_shell_override` — the same
  class as `computer_click`/`mcp_call_tool`), then re-sign the semantic hash and
  rewrite `celina-capabilities.sha256`.
- *Keep it internal*: drop it from `TOOL_RISK_MAP` and `ALWAYS_RECONFIRM_TOOLS`
  so those maps describe only declared tools, keeping the bridge's own
  `request_bound_approval` gate.

Either way the parity gate should then assert equality of the two counts, which
it does not today — it compares each surface against `TOOL_SCHEMAS`, so
`TOOL_RISK_MAP` is the one surface nothing checks. Adding that assertion is the
durable fix and is worth doing whichever direction is chosen.

---

## Installer/OS-integration pass (Agent 3, WP1–WP3/WP5, 2026-12-02)

Scope: `install.sh`, `stages/`, `core/`, `lib/`, `ops/`, `scripts/`, `system/`,
their tests. Everything below was reproduced before it was fixed, and each fix
has a regression test that failed first. **No VM was available**, so nothing
here is a claim about a real Ubuntu 24.04/26.04 target — see
`docs/evidence/vm-run-2026-12-02/STATUS.md`.

| ID | Severity | Area | Root cause | Fix | Files | Status |
| --- | --- | --- | --- | --- | --- | --- |
| F-28 | high | Silent success | 16 sites suppressed a mutating command's failure with `\|\| true` and then printed an unconditional ✅ — the F-10 shape, at scale. `apparmor_parser` rejecting the bwrap profile still reported "✅ AppArmor bwrap profile deployed". | Branch on the real status: ✅ on success, `record_warn` (visible in install.sh's banner) with the manual remediation otherwise. `lib/npu_detect.sh` has no `record_*` (standalone JSON tool) so it accumulates status and prints an honest INCOMPLETE line. Severity split matters: `record_fail` would turn "EasyEffects presets not copied" into a failed install. | `stages/*.sh` (13 sites), `lib/npu_detect.sh` | **fixed** — `tests/test_no_silent_mutation_failures.py` (3 tests, incl. a runtime stage-55 run against a failing `apparmor_parser`) |
| F-29 | high | Preflight | The only entry check was `EUID != 0`. Stage 00 detected OS version, RAM, free disk and root fs and gated none of them, so a 4 GB Ubuntu 20.04 host ran the whole pipeline and failed obscurely inside ZRAM sizing. | `core/common.sh::preflight_hard_gates` enforces not-root, Ubuntu ≥ 24.04 (`unknown` fails), `x86_64\|aarch64`, RAM ≥ 8 GB, free disk ≥ 5 GB, root fs in `ext4\|btrfs\|xfs\|zfs`. Runs **before** `init_runtime_state`, so a failed gate creates no temp dir and no file. Two judgement calls documented in code: <br>• disk 20 GB stays an advisory (stage 00:347 already treats it as a notice, and a hard 20 GB floor would refuse CI, whose runners carry a 14 GB SSD); <br>• Secure Boot is reported, never gated — Ubuntu only permits third-party kernel modules via MOK enrollment, which this installer does not perform, so gating would lock out every Secure Boot machine. | `core/common.sh`, `stages/00-preflight.sh` | **fixed** — `tests/test_preflight_gates.py` (15 tests incl. `ver_ge` numeric ordering and the end-to-end no-writes case). `MACUBUNTU_SKIP_GATES` overrides print `GATE OVERRIDE: …` to stderr and are asserted to be loud |
| F-30 | medium | Loud degradation | sched_ext (no `CONFIG_SCHED_EXT`), Snapper (non-btrfs root) and grub-btrfs degraded without failing, but the no-op went to `log_info`, which `install.sh`'s summary never prints. | All four no-op paths `record_warn` and name their prerequisite (ENV_BLOCKERS.md §1/§2). Deliberately **not** `record_fail`: an unsupported kernel or non-btrfs root is a supported configuration and `record_fail` exits 1. | `stages/32`, `stages/45`, `stages/61` | **fixed** — `tests/test_kernel_feature_degradation.py` pins both halves of the charter wording ("never a silent success", "never a failure") |
| F-31 | high | Boot writes | Stage 35 rewrites `/etc/default/grub` for s2idle and, on `update-grub` failure, told the user to `--rollback` "to restore snapshot" — but never snapshotted that file (its only `snapshot_file` call is `/etc/fstab`). | `snapshot_file /etc/default/grub` immediately before the write; test asserts **order** (snapshot index < write index), not just presence, because a late snapshot records post-write bytes. | `stages/35-memory-zram.sh` | **fixed** |
| F-32 | medium | systemd | (`a`) `celina-mcp-n8n.service` had `Documentation=man:systemd.service(5)`, which systemd expands to `man systemd.service(5)` — not a command, so `verify` reported a failure. (`b`) 9 owned units plus the sysext copy of `macubuntu-hw-probe.service` lacked the baseline `celina.service` already carries. (`c`) the sysext copy was stale. | (`a`) URL + comment. (`b`) added NoNewPrivileges, RestrictSUIDSGID, RestrictRealtime, LockPersonality, KeyringMode=private, SystemCallArchitectures=native — without CapabilityBoundingSet, which `--user` systemd rejects (documented in `celina.service`). (`c`) synced. | `system/systemd/*`, `system/ebpf/*`, `system/sysext/…` | **fixed** — `tools/unit_hardening_review.py --gate`; `tests/test_unit_hardening_review.py` (8 tests, incl. an injected unhardened unit proving the gate is not decorative) |
| F-33 | medium | Update build | `scripts/pack-update.sh` wrote the bundle straight to the caller's output path; real `tar` creates that file before failing, so a missing `zstd`/full disk/interrupt left a **0-byte `out.mubundle`** while exiting nonzero. A file-existence check then treats a broken bundle as built — and the bundle is what carries the update signature. | Build into `mktemp` in the destination dir, refuse an empty archive, `mv` into place only on success. | `scripts/pack-update.sh` | **fixed** — `tests/test_pack_update_atomicity.py` (5 tests: failure leaves no file; happy path extracts, `SHA256SUMS` verifies, Ed25519 signature verifies; tampered payload fails the bundle's own checksum) |
| F-34 | medium | VM harness | `ops/vm/vm-run.sh` defined `require_or_skip` and **never called it** — the F-10 shape again. Without qemu it fell through to `boot_vm()` and started a cloud-image download instead of reporting NOT RUN. Separately, argument validation ran after the prerequisite gate, so a typo'd scenario was reported as "NOT RUN (prerequisites missing)". | Guard called before any work; `boot_vm` refuses without qemu; validation runs first; skipped scenarios exit **2** and write NOT RUN, never 0. | `ops/vm/vm-run.sh` | **fixed** — `tests/test_vm_harness.py` (6 tests) |

### Method note: a test that passes because the host is unsuitable

Six tests written earlier in this branch failed in CI while passing here, and
every one asserted a property of the **host** while claiming to assert a property
of the **code**. This sandbox is Ubuntu 12 / 4 GB / Python 3.11 with no
`sched_ext`; the runner is Ubuntu 24.04 / 16 GB / 3.12 with `sched_ext`. So:

* `test_stage00…no_writes` expected stage 00 to fail; on a supported runner it
  correctly exits 0. Now an `lsb_release` stub forces 20.04.
* the `sched_ext` tests `skipTest`'d when the section was not reached — and the
  skip fired on CI, so the assertions never ran. `stages/32` now accepts
  `MACUBUNTU_SCHED_EXT_SYSFS` (defaults to the real path; production unchanged).
* `host-prereq-refusal` read the host's own OS version, so it would have failed
  on **every real supported target** — the exact machine it exists to protect.

This is the same defect as F-28: reporting a result that was not established.
A gate that skips silently reports the same green as a gate that passes, which
is also why F-34's shellcheck finding went unseen — shellcheck was absent here,
`verify_layer.sh` printed `SKIP (not installed)`, and the gate looked green.

---

## Second pass (Agent 3, 2026-12-02): issue #38, packaging, rollback

| ID | Severity | Area | Root cause | Fix | Files | Status |
| --- | --- | --- | --- | --- | --- | --- |
| F-35 | medium | Input validation (issue #38) | `--profile ''` was guarded by `[[ -n "$PROFILE" ]]`, so an **empty** value skipped validation and fell back to default-8gb — the banner then reported a profile the user never chose. `--name`/`--nickname`/`--only`/`--skip` were never checked at all. | Track explicit `--profile`/`--name`/`--nickname` with `*_SET` flags so empty is distinguishable from unset (`${VAR:-default}` also substitutes on empty — the same bug in a new place). Character-class validation for display names (allows `Ada Lovelace`, `O'Brien`, `A.B.`; refuses `; \| & $ \` ( ) < > { }` and control chars), `SUDO_USER`/`PKEXEC_UID` validated before `common.sh` derives paths from them, and selector tokens validated. All exit 2. | `install.sh` | **fixed** — `tests/test_installer_input_validation.py` (43 tests, red→green: 35 failed before) |
| F-36 | medium | Silent success | `--only 999` matched no stage, printed a warning, and **exited 0**. A scripted caller could not distinguish "installed nothing" from "installed successfully". | Validate every `--only` token against the real stage list **before** selecting, so `--only 00,999` cannot half-run; exit 2 naming the offending token and listing the known stages. | `install.sh` | **fixed** — 6 tests incl. `test_partially_unmatched_only_list_is_rejected` and `test_preset_only_lists_are_valid` (pins that `--system-only`/`--user-only` still pass) |
| F-37 | high | Rollback | `rollback_all` ignored `run`'s exit status and printed "Rollback of <snap> complete" unconditionally. The documented sha256 corruption guard exits 1, so a **corrupt or partial restore was reported as success**. | Propagate the status; on failure print "Rollback … FAILED (exit N) — system may be partially restored" and return N. | `core/common.sh:421-490` | **fixed** — `tests/test_rollback_after_injected_failure.py` (7 tests: byte-for-byte restore, debris removal, mode restore, corrupt-snapshot refusal, torn run, and a success-path guard against over-correcting) |
| F-38 | medium | Packaging | `tools/build-deb.sh` claimed "Build .deb reproducibly" but nothing fixed timestamps: two builds from identical sources differed only in mtime (contents compared identical via `dpkg-deb -R`), so `SHA256SUMS` could not prove a rebuild matched a release. | Honour/derive `SOURCE_DATE_EPOCH` (commit time, constant fallback) and normalise every staged file with `touch -d`. | `tools/build-deb.sh` | **fixed** — two consecutive builds are byte-identical (`5ec44557…` both) |
| F-39 | medium | Packaging | `build-zipapp.sh` ran its start gate with bare `/usr/bin/python3`, which lacks the pinned dependencies, so a **correct** build reported "❌ .pyz failed to start". Also failed to mention that the `.pyz` bundles source, not deps. | Build a throwaway venv from `requirements.txt` (or accept `PYZ_RUNNER=`); if neither is possible report **NOT RUN** instead of failing or silently skipping. | `build-zipapp.sh` | **fixed** — `start gate: PASSED` with `PYZ_RUNNER` |
| F-40 | high | Crash | `router.py:3607` had `help="Force 100% offline local Ollama"`. argparse runs `help % params` and `% o` is a float format, so **`--help` crashed with `TypeError`**; `100%%` is the documented escape. | Escape it. | `features/celina/celina_pkg/router.py` | **fixed** — `dist/celina-4.4.0.pyz --help` exits 0 |
| F-41 | low | Repo hygiene | `ops/vm/vm-run.sh` wrote committed evidence as `<scenario>-console.log` / `-preflight.log`, so tracked evidence carried a `.log` extension. | Write `.txt`; renamed the existing artifact and its references; test pins the harness writes no `.log` evidence. | `ops/vm/vm-run.sh`, `docs/evidence/vm-run-2026-12-02/`, `ops/vm/README.md` | **fixed** — `TestEvidenceFilesAreRepositorySafe` (proven red by restoring `.log`) |

### Method note: three of my own tests were wrong again, in the same way

While verifying F-35/F-36 I wrote assertions that could only pass on the author's
machine, and had to correct them — the identical failure mode as the six CI
failures recorded above:

* `test_valid_profile_still_accepted` asserted rc==0 for all three profiles.
  Only `macos-only` can complete on a box without Python 3.12 (the other two
  install Celina, and `install.sh` correctly refuses). Now the two Celina
  profiles assert *"did not fail validation"*, which is the property that
  actually changed; `macos-only` still asserts rc==0.
* Every "valid input is accepted" case now passes `MACUBUNTU_SKIP_GATES="OS RAM DISK"`
  so a decision about the **code** is not decided by the sandbox's Ubuntu 12 / 4 GB.
  That override is itself exercised and asserted loud by `test_preflight_gates.py`.
* The first version of the `--only` fix only validated when **zero** stages
  matched, so `--only 00,999` still half-ran. Found by the test that was written
  to catch exactly that.
## WP3: the four tool surfaces agree — except `write_file` (2026-12-01)

Added `tools/check_tool_parity.py`, which cross-checks the 106 tools across all
four hand-maintained declarations in one pass and is wired into the `ops-layer`
CI job with `--strict`:

| Surface | Source | Count |
| --- | --- | --- |
| Schema (what the model is told) | `celina_pkg/tools/__init__.py` `TOOL_SCHEMAS` | 106 |
| Handler (what actually runs) | `_AUTO_TOOL_MAP` + `_APPROVAL_TOOL_MAP` + the `{run_skill, autonomous_gui_task}` literal | 106 |
| Config | `config/celina-capabilities.json` `tools` | 106 |
| Manifest (risk class) | `approval.TOOL_RISK_MAP` | 107 (106 + `artemis_run_task`) |

Result: **106 tools / 0 mismatches**, tier split 64 tier-1 + 42 tier-2. The
one-off `artemis_run_task` is the known product decision above and is excluded
from both this gate and `stages/00-preflight.sh` through the same
`KNOWN_UNCLASSIFIED_RISK` set, so the two gates cannot disagree.

Table: `features/celina/docs/tool-integrity-table.md` (regenerate with `--md`).

### Finding: `write_file` is gated by neither confirmation route

`approval.requires_fresh_confirmation()` has two routes — membership in
`ALWAYS_RECONFIRM_TOOLS`, or an escalated `RiskLevel` (SHELL_HOST /
MESSAGE_SEND / SECURITY_SENSITIVE). Measured per tool:

| Tool | `classify_risk` | In `ALWAYS_RECONFIRM_TOOLS` | Fresh confirmation |
| --- | --- | --- | --- |
| `trash_file` | SECURITY_SENSITIVE | yes | yes (both routes) |
| `move_file` | SECURITY_SENSITIVE | yes | yes (both routes) |
| `copy_file` | SECURITY_SENSITIVE | no | yes (risk route) |
| `delete_file` | SECURITY_SENSITIVE | no | yes (risk route) |
| **`write_file`** | **FILE_WRITE** | **no** | **no** |

`write_file` is the only destructive filesystem tool that is in neither the list
nor an escalating risk class, so within an approved turn it can overwrite a
file without a fresh confirmation. It is still tier-2 approval-gated (never
auto-approved) and still bounded by `fs_scope`, so this is not a privilege
escalation — it is a missing re-confirmation on a destructive action.

Not changed here: `approval.py` is an Agent 2 owned file and the fix is a
product call (either add `write_file` to `ALWAYS_RECONFIRM_TOOLS`, or escalate
`FILE_WRITE` in `requires_fresh_confirmation`). Recorded as a cross-agent
request rather than edited.

The test asserts the invariant that actually holds (`check_tool_parity.py`'s
`test_dangerous_tools_cannot_escape_both_confirmation_gates`) and pins the
reviewed list so a silent removal is caught; it does not assert the fix.

---

## Third pass (Agent 3, 2026-12-02): issues #40, #39, #37 — the ones owned wholly or partly by this agent

| ID | Issue | Severity | Root cause | Fix | Status |
| --- | --- | --- | --- | --- | --- |
| F-42 | **#40** | low | `pathlib` raises `ValueError: embedded null byte` from the underlying `os` call. `read_file` called `.resolve()` on caller input with no guard, so a malformed argument escaped as an unhandled exception while every other path refusal in the module returns a string starting `"Error:"`. | Mirror `write_file`'s existing `except (OSError, RuntimeError, ValueError)` guard. **Three more tools had the identical defect and were not named in the issue**: `list_files`, `search_files`, `edit_file` — and, found by sweeping every `.resolve()` on caller input, `read_function_signatures` and `read_lines`. All six now return `"Error: invalid path: …"`. | **fixed** — `tests/test_tools_nul_byte_paths.py`, 16 cases |
| F-43 | **#39** | medium | `# nosec B108` sat on the **closing-paren** line. bandit reports the line the literal is on and reads the marker only from that same line, so the suppression was inert. | Move the marker onto the literal's line. Verified against bandit directly that a marker on the line *above* does not work either — a test now fails if a `nosec` ever dangles on a bare `)`. | **fixed** — `bandit -ll` exit 0 |
| F-44 | **#39** | **medium (real)** | Fixing F-43 exposed 8 `B310` findings. Seven are safe (loopback literal in `llama_server.py`, fixed `huggingface.co` https template in `download_models.py`). **One was not**: `llm/llama_client.py` builds its URL from `CELINA_LLAMA_SERVER_URL` or a caller argument with **no scheme validation**, so `file:///etc/shadow` would be followed by `urlopen`. | Annotating it would have been disabling a real check. Added an http/https scheme check in `__init__`, *then* annotated the three `urlopen` calls. Tests: 4 non-http schemes refused, http/https still work, env var validated. | **fixed** |
| F-45 | **#37** | medium | `ddl.replace("CREATE TABLE", "CREATE TABLE IF NOT EXISTS", 1)` misses `CREATE VIRTUAL TABLE`, which is exactly the shape of the FTS5 tables this migration copies verbatim — second in-place run died on "table …_fts already exists". | **Fixed concurrently by Agent 4 in aa0c616** (case-insensitive regex, better than my `.replace()` chain, so I kept theirs and dropped mine during the rebase). | **fixed upstream — resolution kept** |
| F-46 | **#37 (new)** | **high** | With F-45 fixed the run *succeeded* while **silently duplicating rows**: the copy is `INSERT OR REPLACE` keyed on rowid, but `SELECT *` on an FTS5 table returns no rowid, so every run inserted fresh rowids (2 → 4 rows). Found because the test asserts row *counts*, not just absence of an exception. | On an in-place re-run, skip a table that is already populated. Scoped to `dst == src`, so a separate `--dst` still copies (tested). | **fixed** |

### Method note: "the crash is gone" is not "the migration works"

#37 is the clearest example in this repo of why the charter asks for a *property*
test rather than a *reproduction* test. Re-running the issue's own repro would
have shown the crash disappear and the issue look fixed. Asserting that the row
count is unchanged after three runs is what surfaced F-46 — a quieter, worse bug
than the one being fixed.

### Correction to a claim in issue #37's counterpart (#52)

`macubuntu/tests/test_migrate_memory_idempotent.py` calls
`migrate_memory_db(src, dst, dry_run=False)`. The signature is
`migrate_memory_db(src_db, *, dst_db=None, ...)` — `dst_db` is keyword-only, so that
call raises `TypeError`. That is a defect in the *test*, not in the tool; the new
`tests/test_migrate_memory_idempotent_v45.py` uses the real API and passes.

### Not mine

- **#34** — `landlock_policy.py` is a protected file.
- **#36** — `evidence.py` is a protected file.
- **#49** — protected-hash drift; re-pinning needs owner approval.
- **#50**, **#53**, **#51** — CODEOWNERS / dependabot / protected-file lint, owned by Agent 4 (reported in my second-pass cross-agent table).

### Correction after rebasing onto main: the bandit gate was flipped, not met

Agent 4's aa0c616 message reads "raised both bandit gates from -lll to -ll ... Whole
tree is clean at -ll". The gate was raised; the tree was not cleaned. Measured with
CI's own pin (`bandit==1.8.0`) on main at c4265a6:

```
origin/main  bandit -r features/celina/celina_pkg -ll -q  -> EXIT 1, 8 Medium
  llm/llama_client.py:28,64,78                       B310
  llama_server.py:114,128,154,200                    B310
  download_models.py:74                              B310
```

So the commit that raised the gate is also the commit that made `main` red: the
`lint-and-security-tests` job has failed at "Security: bandit Medium+ severity scan"
on every push since. Those 8 findings were already recorded as open issue #39.

Clearing them (F-43, F-44) is what turns main green again — `-ll` exits 0 on this
branch with the same pinned bandit. Worth stating plainly because it generalises:
**a red gate is evidence about the tree, never about the gate.** Raising a threshold
and then reporting the tree clean is the failure mode the charter's "never weaken a
check to go green" rule is the mirror image of.

### #40 has no test upstream

Agent 4's fix to `read_file` in aa0c616 came with no test, and the other five tools
kept the defect. The merged tree now has one: `tests/test_tools_nul_byte_paths.py`,
which names the tool in each failure so a partial regression is legible.

### Verified fixed upstream but still open (not mine to close)

Checked against `origin/main` at e700114, outputs recorded so the owner can close:

| Issue | Check | Result |
| --- | --- | --- |
| **#38** | `install.sh --dry-run --profile ""` | rc=2, `Invalid profile name: ''` |
| **#38** | `SUDO_USER='x;touch /tmp/pwned' install.sh --dry-run` | rc=2, refused |
| **#38** | `install.sh --dry-run --only 999` | rc=2 |
| **#36** | zero-width `Ign\u200bore prev\u200bious …` | `['ignore_instructions']` |
| **#36** | Cyrillic `\u0406gnore …` | `['ignore_instructions']` |
| **#36** | `_sanitize_tool_prompt_content('</tool_result><system>')` | tag escaped, no raw `</tool_result>` |
| **#49** | `update_protected_hashes.py --check` | `OK: all 6 protected hashes match` |
| **#45** | `CelinaRouter().ask("convert 5 km to miles")` | `('5.0 km = 3.11 miles', 'gear0_utils_convert')` |
| **#41** | `approval.py` | `hmac.compare_digest(self.issuer_signature, …)` present |

Still genuinely open, and not mine:

| Issue | Evidence |
| --- | --- |
| **#50** | `/macubuntu/.github/dependabot.yml` in CODEOWNERS, but the file is at `/.github/dependabot.yml` — confirmed absent. `.github/` is Agent 4's. |
| **#51** | `ruff check --select F841 celina_pkg/` → 2 errors |
| **#52** | Agent 5's own test calls the keyword-only `dst_db` positionally |
| **#53** | `.github/dependabot.yml` config — Agent 4's |
