# Handoff: Agent 4 — Main Brain + Specialist Registry

Branch: `arena/af020097-rayanos`, branched from `2f8f1e8` (Agent 3, PR #97).
Merge base at the time of writing: `origin/main` = `1e4bdb1` (PR #98 merged).

## What this commit does

Fills the escalation seam Agent 3 left in `router.py` and adds the layer above
Gear 0.5: a pure-Python briefing, a tier-aware Main Brain, a 29-entry
specialist registry, and an escalation router that enforces the 8 GB sleep rule.

Nothing is dispatched yet. `escalate()` is a **probe**, exactly as
`execute_gear05()` was for Agent 3 — see "Not wired in" below.

## Artifact check (performed first, per the brief)

The brief gave three paths; two of the three were wrong, so they are recorded
here rather than silently reinterpreted:

| Brief path | Reality |
|---|---|
| `macubuntu/features/celina/HANDOFF_AGENT{1,2,3}.md` | **Do not exist.** The real files are at repo root: `./HANDOFF_AGENT1.md` (25 lines), `./HANDOFF_AGENT2.md` (99), `./HANDOFF_AGENT3.md` (387). |
| `macubuntu/features/celina/router.py` | **Does not exist.** Real path: `macubuntu/features/celina/celina_pkg/router.py`. |

Verified against the real locations:

```
$ find . -name 'HANDOFF_AGENT*.md' -not -path './.git/*'
./HANDOFF_AGENT1.md
./HANDOFF_AGENT2.md
./HANDOFF_AGENT3.md

$ grep -c "filter=lfs" .gitattributes
3
$ ls -la populate_models.sh
-rwxr-xr-x 1 user user 478 ... populate_models.sh
```

Nothing was missing. The brief's paths were stale, not the repository.

## The baseline was not what the brief claimed — and that mattered

The brief asserted **4498 passed / 10 skipped / 0 failed**. Measured, before
writing a line of code:

```
$ PATH=/tmp/a4/bin:$PATH PYTHONPATH=features/celina \
    python -m pytest -q tests/
tests=4510 (element count; 4508 distinct test ids)  failures=0  skipped=11
```

So the brief's number was **10 tests and 1 skip out of date**. I used the
measured figure as the floor basis, not the written one. The acceptance gate
(≥4648) is still met with room: **4935 passed**.

## Test results — exact commands and output

```
$ cd macubuntu && PATH=/tmp/a4/bin:$PATH PYTHONPATH=features/celina \
    /tmp/a4/bin/python -m pytest -q tests/
tests=4946  passed=4935  failures=0  skipped=11
```

| | before | after | delta |
|---|---|---|---|
| tests (distinct ids) | 4508 | 4946 | **+438** |
| passed | 4497 | 4935 | +438 |
| failures | 0 | **0** | 0 |
| skipped | 11 | 11 | 0 |

Per new file:

```
test_briefing_shape          49 passed
test_dispatch_ram            32 passed
test_specialist_registry    264 passed
test_main_brain              37 passed
test_prompts                 28 passed
test_router_escalation       28 passed
                            ─────────
                            438 passed
```

Reconciled exactly, by diffing the JUnit testcase sets rather than by
arithmetic:

```
baseline distinct tests: 4508   after: 4946
added: 438    removed: 0
```

So **4508 + 438 = 4946**, with nothing removed. My first baseline read said
4510 because I counted `<testcase>` elements, and two tests are parameterised
such that the element count exceeds the distinct-id count; the set comparison
above is the authoritative reconciliation.

All 11 skips are pre-existing and environmental, unchanged by this work:
`test_voice_real` (5, no ONNX models), `test_code_sandbox` (2, no bwrap),
`test_bandit_nosec_and_url_scheme` (1, no bandit in the venv),
`test_connector_base_coverage` (1), `test_wiring_import_isolation` (1),
`test_native_os_integration` (1). None are new, none mask a failure.

## Lint

CI's selectors, plus the repo's 100-column convention:

```
$ ruff check --select F,E9,B,E501 --line-length 100 \
    celina_pkg/{briefing,dispatch,main_brain,prompts,specialist_registry}.py \
    tests/test_{briefing_shape,dispatch_ram,main_brain,prompts,router_escalation,specialist_registry}.py
All checks passed!
```

Three genuine lint defects were found and fixed rather than suppressed: an
unused `re` import, an unused local, and an unused test import.

## Mutation testing — 3 mutations, physically performed

Each mutation was applied to `specialist_pkg/../dispatch.py` in place, the test
file run, then the file restored from a saved copy and its SHA-256 compared to
the original (`10a1b76346d6f49719d4b232c7da67accbe2f1633c551755a067c836835d098b`).

### Mutation 1 — the 8 GB rule's multi-turn guard

```python
-        if multi_turn:
+        if False:  # MUTANT 1
```

Result: **KILLED**.

```
FAILED test_dispatch_ram.py::test_insufficient_ram_with_multiturn_never_loads
FAILED test_dispatch_ram.py::test_insufficient_ram_with_multiturn_does_not_sleep_the_main_brain
```

Restored: `10a1b763…` — byte-identical.

### Mutation 2 — wake ordering

Two variants, and the difference between them is the honest finding.

**2a — swap only the `actions.append` calls:**

```python
     finally:
-        main_brain.wake()
         actions.append("wake(main_brain)")
+        main_brain.wake()
```

Result: **SURVIVED.** This is a *semantically equivalent mutant*: it reorders
the audit trail without reordering the lifecycle calls, so no behaviour
changes. It is recorded here rather than hidden, because a mutation log that
reports only kills is not a mutation log.

**2b — actually wake the Main Brain before the specialist unloads** (the real
bug: both resident at once):

```python
         response = _run_specialist(specialist, briefing, runner=runner)
+        main_brain.wake()  # MUTANT 2b
         actions.append("unload(specialist)")
```

Result: **KILLED**.

```
FAILED test_dispatch_ram.py::test_real_call_order_wake_after_main_brain_sleep
```

Restored: byte-identical both times.

**This mutation is why the tests changed.** 2b was first run against the
original ordering tests and survived them too, because those asserted on
`DispatchResult.actions` — bookkeeping — rather than on the calls `FakeBrain`
actually received. `test_real_call_order_wake_after_main_brain_sleep` exists
because the mutation exposed that the test was checking the wrong thing.

### Mutation 3 — the "nothing to reclaim" guard, and the post-sleep recheck

**3a — remove the guard:**

```python
-        if not main_brain.is_loaded():
+        if False:  # MUTANT 3
```

Result: **SURVIVED initially**, and this is the most useful result in this
document. The mutant did not reach the OOM: the post-sleep recheck below it
caught the case and still returned `insufficient_ram`. Two independent guards
cover the same condition.

That is defence in depth working, not a test gap — but the paths *are*
behaviourally distinct: the mutant calls `wake()` on a Main Brain it never
slept. Asserting that difference killed it:

```
FAILED test_dispatch_ram.py::test_insufficient_ram_without_reclaimable_memory_never_loads
```

**3b — skip the post-sleep recheck:**

```python
-    if post_sleep_ram < min_ram:
+    if False:  # MUTANT 3b
```

Result: **KILLED**.

```
FAILED test_dispatch_ram.py::test_insufficient_ram_after_sleep_restores_the_main_brain
```

Restored: byte-identical both times.

## The 8 GB rule, stated precisely

Order is always `sleep(main) → load(specialist) → run → unload → wake`.
A load is refused when any of these holds:

1. no model file, or a file under 100 MB (an LFS pointer, not a model);
2. `available_ram_gb < min_ram_gb` **and** multi-turn context is at stake —
   log `insufficient_ram`, do **not** sleep, do **not** load, fall back to the
   Main Brain which still holds the context;
3. `available_ram_gb < min_ram_gb` **and** nothing is resident to reclaim;
4. still short **after** adding back the Main Brain's footprint;
5. a conflicting specialist is already loaded.

**Honest limits of this verification.** Every branch above was exercised with
`sleep`/`wake`/`load` stubbed and RAM *pinned* to a value. Nothing here was
measured on real hardware, no GGUF was loaded, and the 8 GB rule has **not**
been demonstrated on an actual 8 GB machine. What is proven is that the
decision logic takes the right branch given a RAM number; what is not proven
is that the RAM numbers themselves are right on real silicon.

`MainBrain.MODEL_RAM_GB` is **derived, not measured**: `params × bits / 8`,
documented as such at the definition and ruff-clean.

## Not wired in

`escalate()` is defined and tested but **not called from `_run_inner`**. This
matches Agent 3's deliberate boundary and is stated for the same reason: in
this sandbox the only reachable model-path outcome is `L4_failed`, so wiring
it in would make every user-facing reply depend on a branch that has never run
successfully. Wiring is a separate, separately-tested change.

What *is* wired: the marker is gone, `escalation_status()` reports the live
registry, and `escalate()` can be called.

## Honest gaps

- **No model was loaded.** No GGUF exists here and huggingface.co is
  unreachable. Every model path returns `L4_failed` with a reason.
- **No URL in the MANIFEST was fetched.** All 23 new entries are marked
  `# UNVERIFIED URL` and carry `pinned_sha = None` with a `# TODO`. They are
  derived from upstream naming conventions, not confirmed. `download_models.py`
  fails closed on a wrong pin and records computed hashes, so a wrong URL is a
  loud failure, not a silent one.
- **`MODEL_RAM_GB` is arithmetic, not observation.**
- **Mutation 2a survived** — equivalent mutant, explained above.
- **Specialist conflict lists are judgement calls**, not measurements. Two
  specialists are marked conflicting when co-residency would exceed the
  smallest tier that can run either; that rule is my design choice.
- **`_run_specialist`'s real path is untested** — it needs a GGUF. The
  `runner` seam is what everything else is tested through.

## Files

Created:

- `celina_pkg/briefing.py` — 15-key briefing, raw-evidence and read-only rules
- `celina_pkg/main_brain.py` — tier-aware model, `ram_footprint_gb`
- `celina_pkg/prompts.py` — Main Brain + specialist prompt assembly
- `celina_pkg/specialist_registry.py` — 20 execution + 9 stubs
- `celina_pkg/dispatch.py` — the 8 GB rule
- `models/specialists/<name>.md` × 29
- `tests/test_{briefing_shape,dispatch_ram,specialist_registry,main_brain,prompts,router_escalation}.py`

Modified (all within the brief's allowed list):

- `celina_pkg/router.py` — **one line removed** (`# Agent 4 will handle escalation here`), AGENT 4 block appended inside the Agent 3 section.
- `celina_pkg/download_models.py` — 23 MANIFEST entries. `--all` and `--verify-sha` untouched.
- `models/README.md` — Main Brain + specialist filenames appended.
- `docs/architecture/{modules.manifest.json,CELINA_MODULES.md}` — regenerated by the repo's own `tools/classify_modules.py`, which `test_module_boundaries.py` requires whenever a module is added.

Not touched: `voice_backends.py`, `gear05.py`, `voice.py`, `memory.py`,
`tools.py`, `island_ui.py`, `.gitattributes`, `populate_models.sh`, any
Agent 1/2/3 marker block, the `l1_cache` schema or DB path.

## Acceptance gate

| # | criterion | result |
|---|---|---|
| 1 | suite ≥ 4648 passed | **4935** |
| 2 | exactly 20 `status=="execution"` | 20 |
| 3 | exactly 9 `reserved_for_agent_5` | 9 |
| 4 | `briefing.build()` exact 15-key schema, no extras | 15 / 15 |
| 5 | marker grep empty | `0` |
| 6 | AGENT 4 marker count == 1 | `1` |
| 7 | no `.gguf`/`.onnx`/`.safetensors` staged | none |
| 8 | `router.py` diff removes exactly one line | `1` |
| 9 | `HANDOFF_AGENT4.md` with all sections | this file |
| 10 | 3 mutations performed and restored byte-identically | 3 (5 variants, 3 kills, 1 equivalent, 1 caught by depth) |
| 11 | commit message exact | `agent4: main brain + specialist registry — gate passed` |

## For Agent 5

The 9 cognition stubs in `specialist_registry.SPECIALISTS` carry
`status="reserved_for_agent_5"`, an empty `model_path`, and — deliberately —
**empty `trigger_rules` and `task_shapes`**. Filling those in is your job:
dispatch skips non-`execution` entries, so a stub can never be selected by
accident, and guessed triggers here would have been a landmine rather than a
placeholder.

`specialist_registry.symmetric_conflict_violations()` returns `[]` today; keep
it that way when you add conflicts, and `test_specialist_registry.py` will tell
you if you do not.

## Escalation activation

- `CELINA_ESCALATION` unset or `"none"` (default): **inert, no change**
- `CELINA_ESCALATION=main_brain`: additive fallback **AFTER** Tier 3.
  `escalate()` is called with `gear05_response=None` because the live path
  produces no `Response`. If it succeeds, its text is returned via
  `_finalize_reply(...)` with source `main_brain_escalation`. If it fails
  (`L4_failed`) or raises, the `no_match` path is preserved and an INFO or
  WARN is logged respectively.
- `CELINA_ESCALATION=main_brain_preempt` / `orchestrator`: **RESERVED for
  Agent 5.** Both spellings map to one slot and are currently treated as
  `"none"`. Requires a product decision about skipping Ollama/cloud.
- An unrecognised value is a typo, not an instruction: it logs a WARNING and
  does **not** enable escalation.
- The value is `.strip()`ed, so a trailing newline from
  `export CELINA_ESCALATION=main_brain` does not silently disable it.
- Networked host activation:

  ```sh
  export CELINA_ESCALATION=main_brain
  ./populate_models.sh --main-brain --specialists
  ```

## ⚠️ Seam mismatch (for Agent 5)

- The live Gear 0.5 path (`gear0_5_micro` / `_tier0_5_smollm_generate`)
  returns `str | None`, **not** `Response`.
- Agent 3's `execute_gear05()` returns a `Response` but is **not called from
  `ask()`**. It is unreachable in production.
- Consequence: briefings built with `gear05_response=None` have an empty
  `draft_answer_unverified` and an empty `draft_plan_skeleton`. This is
  asserted by `test_empty_briefing_is_asserted_not_discovered` rather than
  left to be discovered, so a future change that populates the draft is a
  visible diff.
- Agent 5 must either:

  **a.** Wire `execute_gear05()` into the live path (bigger change), or

  **b.** Synthesize a `Response` from `_tier0_5_smollm_generate` output and
  store it as `self._last_gear05_response` (recommended by the follow-up
  brief).

  **Caveat on (b):** `_tier0_5_smollm_generate` leaves a `Response`
  unassigned on some path -- which is the source of a warning the test suite
  already emits. Building on that function before it is made to always assign
  would be building on an unstable base. Please fix that first, or choose (a).
