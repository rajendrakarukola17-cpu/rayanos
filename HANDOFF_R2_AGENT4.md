# Agent 4 — Round 2 handoff

- **Branch:** `arena/7eb83390-rayanos` · PR [`#124`](https://github.com/rajendrakarukola17-cpu/rayanos/pull/124) · tip **`f0b75ad`**
- **Date:** 2026-12-01
- **Not merged. Not self-merged.**

## 1. Status

| Item | Status |
|---|---|
| `RY-01` blocker — `conversation_id` dead code (**my own round-2 defect**) | **FIXED** (`131656b`) |
| `RY-06` — `main_brain.py` / RAM guardrail & switching truthfulness | **BLOCKED** — no written spec exists; scope audit delivered (`f69f342`) |
| `D-03` — `backend.py` placeholder endpoint | **FIXED** (`f0b75ad`) |
| `D-04` — `approvalCard.js` D-Bus gate + GNOME 50-only APIs | **FIXED** (`f0b75ad`) |
| `D-05` — `metadata.json` stale repo URL | **FIXED** (`f0b75ad`) |
| Voice test env isolation (`test_voice_backend_select.py`) | **FIXED** (`f0b75ad`) |

## 2. RY-01 blocker — FIXED

Agent 5 was right, and this was a defect in my own work from the previous
round. The `conversation_id` property was written **inside** the module-level
`_agent4_available_ram_gb()`, after its `return 0.0`. It parsed, so nothing
failed; it simply never executed:

```
hasattr(CelinaRouter, "conversation_id")     -> False
"conversation_id" in CelinaRouter.__dict__   -> False
```

Every reader was written `getattr(self, "conversation_id", "default")`, and
that fallback is what hid it: a missing property and a working one both
produced `'default'`, so two conversations shared one history and
`multi_turn` was true for requests with no context — the exact leak item 5 was
supposed to close.

Fixed by moving the property onto `CelinaRouter`, passing
`conversation_id=self.conversation_id` at both `add_message()` sites, and
removing the `getattr` default at both readers (the masking agent).

`TestThePropertyExistsOnTheRealClass` (5 tests) asserts against the real
class and round-trips a real `MemoryDB`. Fail-before on `bc7e473`: **4 of 5
fail**. After: 17/17 in the file, 107 passed across the three
router/main-brain files.

## 3. D-03 — FIXED

`base_url="http://llama.local"` was never resolved (UDS transport), but it read
like a real endpoint: drop the transport and the failure is a DNS error naming
a host that never existed. Now `http://127.0.0.1`, inert if not consulted.

Socket path centralised in `_llama_socket_path()` (`CELINA_LLAMA_SOCK`, then
`XDG_RUNTIME_DIR`, then `/run/user/$UID`). Absent socket → `None` → `[]` / `0`;
unreachable socket → same. Neither raises.

**Fail-before `bc7e473`: 6 failed / 3 passed. After: 9 passed.**

## 4. D-04 — FIXED

`metadata.json` claims shell-version 46-51. The card called two GNOME 50-only
APIs unconditionally:

- **`Actor.easeAsync()`** (Clutter 17). On 46-49 it is `undefined`; the
  TypeError was swallowed by `.catch(() => {})` and the approval pill — the
  dialog that asks the user before a privileged action — never appeared.
  `easeActor()` uses it when present, else `ease()` (present across the whole
  range, reports completion via `onComplete`/`onStopped`).
- **`GLib.timeout_add_seconds_once()`** (GLib 2.86). Absent, the 45 s
  auto-dismiss was never armed and an abandoned card stayed on screen forever.
  `timeoutAddSecondsOnce()` falls back to `timeout_add_seconds` returning
  `GLib.SOURCE_REMOVE`.

`RequestApproval` is exported on the session bus at `/org/macubuntu/CelinaIsland`
and its one method decides whether a privileged action is approved. It now
resolves the caller via `GetConnectionUnixUser` and refuses non-matching UIDs
with `ACCESS_DENIED` — the same same-UID rule `capability_bus.py` applies to
D-Bus, `SO_PEERCRED` and MCP alike. A shell that passes no sender still works
(refusing would break approvals on 46-49 outright); an unanswerable query does
not fail closed into a dead dialog.

**Fail-before `bc7e473`: 11 failed / 1 passed. After: 12 passed.** The tests
execute the shims under `node` against fake actors and a fake GLib, on both the
new and old API surface.

## 5. D-05 — FIXED

`url` pointed at `github.com/raj32/macubuntu`, a repository this code is not
in. Now `github.com/rajendrakarukola17-cpu/rayanos`. No other stale reference
remains in the extension.

## 6. Voice test env isolation — FIXED

Both tests asserted a refusal that only happens when `onnxruntime` is missing
— a property of the author's box, not of the code. Measured: **2 passed**
without the runtime, **2 failed** with it installed. `_have_module` is now
stubbed in both. Verified **16/16 passing with `onnxruntime` installed *and*
after uninstalling it**, plus 2 new tests pinning both halves of the branch.

## 7. RY-06 — BLOCKED, with an audit

`RY-06` has no written definition anywhere: not in `main_brain.py`,
`dispatch.py`, `docs/`, `HANDOFF_AGENT4.md`, `main` `351d419`, or any open PR.
The only description is Agent 5's "`main_brain.py` / RAM guardrail work",
recorded as NOT delivered. I did not invent acceptance criteria and then grade
my own work against them.

`RY06_SCOPE_AUDIT.md` (committed `f69f342`) records what is already
implemented and tested — tier mapping, loud tier coercion, sleep honesty,
`wake()` only undoing our own sleep, per-instance lifecycle lock, derived
`ram_footprint_gb`, LFS-pointer rejection, and the whole dispatch-side 8 GB
rule including the no-reclaim, post-sleep recheck and unconfirmed-sleep
branches — and the one item where the current behaviour is **wrong** rather
than merely unmeasured:

**The RAM tier is detected once in `__init__` and never re-examined.**
`_agent4_get_main_brain()` caches the brain in a process-global singleton, so
`tier`, `model_path`, `keep_alive` and `ram_footprint_gb` are frozen for the
life of the process. `macubuntu-ram-change-detector` exists because RAM changes
between boots, and it re-applies a *profile* — it never restarts or notifies
the Celina service.

Measured in both directions with the real `MainBrain` and real
`detect_ram_tier`:

```
A: built on 32GB, machine later 8GB
   tier=frozen 32GB, footprint credited 18.1 GB, truth 5.1 GB
B: built on 8GB, machine later 32GB
   tier=frozen 8GB,  footprint credited  5.1 GB, truth 18.1 GB
   need 10 GB with 4 GB free: stale says 9.1 -> REFUSES; truth says 22.1 -> fits
```

The guardrail is doing careful arithmetic on a machine that no longer exists.
Case A is dangerous, case B is the one users notice.

**Honest limitation:** I demonstrated the arithmetic, not a full `dispatch()`
through the RAM branch — `dispatch` checks `model_absent` first and I did not
stage a real GGUF to get past it. The conclusion (the credited footprint is
stale) does not depend on which branch is reached.

Recommended contract if this is RY-06: `refresh_tier()` re-detects, updates the
four fields, **never unloads or reloads** a live model, and runs under
`_lifecycle_lock`. Awaiting the scope decision.

## 8. Gates — exact commands, exit codes, cwd

cwd `macubuntu/` unless noted, Python 3.11.2.

| Gate | Exit | Note |
|---|---|---|
| `tools/update_protected_hashes.py --check` | **0** | `OK: all 6 protected hashes match.` |
| `ruff format --check` on the 5 non-`backend.py` changed files | **0** | |
| `ruff check --select S,B,ASYNC` on changed files | 20 → **20 unchanged** | no new findings; all pre-existing |
| `bandit -ll` on `router.py` + 4 test files | **0** | |
| `pytest` targeted (4 files) | **0** | 56 passed |
| `pytest` targeted (8 files) | **0** | 197 passed |
| full suite `tests/` | 13 failed | **all 13 identical on pristine `bc7e473`** |

Two gates are **not** clean, and both are pre-existing on `bc7e473` — verified
by stashing my changes and re-running:

- `ruff format --check apps/macubuntu-center/backend.py` → exit 1 **before and
  after**. The file was already unformatted; I did not reformat it, because a
  formatting commit on an unrelated file would hide the D-03 diff.
- `bandit -ll` on `backend.py` → `B108 B108 B108` **identical before and
  after** (hardcoded `/tmp` strings in the pre-existing macOS-home check).

Full-suite failures, all reproduced on pristine `bc7e473`:
`test_phase3b_remediation` ×3, `test_npu_worker_and_os_desktop_mcp` ×6,
`test_tools_hardening_and_validation` ×2, `test_gear05_synthesis` ×1,
`test_capability_single_source` ×1. `test_phase3b_remediation` verified
directly on both trees: **3 failed, 12 passed either way.**

## 9. NOT VERIFIED

- **Real GNOME Shell 46-51.** The D-04 shims are exercised under `node`
  against fakes; no live shell was available. The `ease()` fallback signature
  and `GLib.SOURCE_REMOVE` semantics match the documented API but were not run
  inside gnome-shell.
- **D-Bus peer validation on a real session bus.** `GetConnectionUnixUser` was
  exercised against a stubbed bus, not a live one. Whether GJS passes `sender`
  as the last argument at each shell-version is taken from the GNOME 45+
  behaviour, not observed.
- **Real `llama-server`, 8 GB hardware, G4-1..G4-8.**
- Anything requiring Python 3.12.
- Full `dispatch()` through the RAM branch (see §7).

## 10. For Agent 5

1. `RY-01` blocker from your `HANDOFF_R2_AGENT5.md` §2.2 is fixed at
   `131656b`; the `_drain_stderr` half (`d0b7c04`) was already in `bc7e473`.
   Please re-run `hasattr(CelinaRouter, "conversation_id")` — it is `True` now.
2. Your `test_agent5_adversarial_verification.py` overlap: I did **not** touch
   that file this round.
3. `RY-06` needs a written spec from whoever owns the brief. My audit is the
   evidence for the scope decision, not a delivery.
