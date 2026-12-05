# RY-06 scope audit — what `main_brain.py` already does, and what it does not

**Status: awaiting scope decision. No RY-06 behaviour has been changed.**

`RY-06` has no written definition anywhere in this repository: not in
`main_brain.py`, `dispatch.py`, `docs/`, `HANDOFF_AGENT4.md`, `main` `351d419`,
or any open PR. The only description is Agent 5's line — "Deliver `RY-06`
(`main_brain.py` / RAM guardrail work)" and "`main_brain.py` / RAM guardrail &
switching truthfulness" — recorded as **NOT delivered**.

This document exists so the scope can be decided from evidence rather than
from my guess at what the phrase means.

## 1. What is already implemented and tested

These are real and covered by passing tests. If RY-06 is any of these, it is
**ALREADY FIXED**, not undelivered.

| Area | Where | Covered by |
|---|---|---|
| Tier → model + keep-alive mapping for 8/16/32 GB | `MainBrain.MODELS`, `KEEP_ALIVE` | `test_main_brain.py` |
| Unknown tier coerced to the safe tier, **loudly** (`tier_was_coerced`, `coercion_note`, `log.warning`) | `__init__` | `test_unknown_tier_fallback_is_reported_not_silent` |
| `sleep()` returns whether eviction actually happened; `_loaded` follows the transport | `sleep()` | `TestSleepDoesNotLie` |
| Failed sleep leaves the brain marked **loaded** so dispatch cannot count memory never freed | `sleep()` | `test_107_main_brain_dispatch_fixes.py` |
| `wake()` only undoes sleep **we** performed — no stray `Popen` | `wake()` | `TestWakeRestoresLoadedState` |
| `wake()` restores `_loaded = True` | `wake()` | same |
| Per-instance `RLock` so overlapping dispatch rounds cannot interleave sleep/wake | `_lifecycle_lock`, `_lock` | `TestConcurrentLifecycleIsSerialised` |
| `ram_footprint_gb` is **derived from params × bits/weight**, and documented as derived, not measured | `MODEL_RAM_GB` | `test_ram_footprint_*` |
| Git-LFS pointer files rejected as models | `_is_git_lfs_pointer` | `test_main_brain.py` |
| 8 GB rule: never sleep the Main Brain when `multi_turn` | `dispatch.py` step 3 | `test_router_multiturn_guard.py` |
| Nothing to reclaim → refuse rather than sleep a non-resident brain | `dispatch.py` step 3 | `test_107_main_brain_dispatch_fixes.py` |
| Post-sleep re-check; wake the brain back if the sleep was not enough | `dispatch.py` steps 4/4b | `test_107_main_brain_dispatch_fixes.py` |
| Unconfirmed sleep credits **0 GB**, not the nominal footprint | `dispatch.py` step 4 | `test_107_main_brain_dispatch_fixes.py` |

That is a genuinely complete RAM guardrail at the dispatch layer. The
arithmetic is conservative, the failure paths are honest, and each one has a
named test.

## 2. What is genuinely missing — the candidate RY-06

### Tier is detected once and never re-examined  ★ my recommendation

`MainBrain.__init__` calls `llama_server.detect_ram_tier()` **once**. `self.tier`
is written at line 87 and never read again as anything but a lookup key. The
user-level entry point caches the brain in a process-global singleton:

```python
_AGENT4_MAIN_BRAIN: Any = None

def _agent4_get_main_brain() -> Any:
    global _AGENT4_MAIN_BRAIN
    if _AGENT4_MAIN_BRAIN is None:
        _AGENT4_MAIN_BRAIN = _agent4_main_brain.MainBrain()
    return _AGENT4_MAIN_BRAIN
```

So for the life of the process, `tier`, `model_path`, `keep_alive` and
`ram_footprint_gb` are all frozen at whatever the machine looked like at first
use.

This is not hypothetical on this platform: `macubuntu-ram-change-detector`
exists precisely because RAM changes between boots, and it handles that by
re-applying a *profile* and rewriting `last_applied_profile`. It
**never restarts or notifies the Celina service** — the only `systemctl`-adjacent
action is running `macubuntu-reconfigure`. A process that survives the change
keeps the old tier.

Measured, two directions:

**A — started on 32 GB, machine later reduced to 8 GB** (VM resize, cgroup limit):

```
MainBrain.tier        : 32GB        (frozen)
ram_footprint_gb      : 18.1 GB     <- what dispatch credits to a sleep
detect_ram_tier() now : 8GB   truth footprint: 5.1 GB

dispatch post_sleep_ram = free + credited
   stale : 3.0 + 18.1 = 21.1 GB -> a 6 GB specialist FITS
   truth : 3.0 +  5.1 =  8.1 GB -> also fits here
```

**B — started on 8 GB, machine later gains RAM:**

```
tier: 8GB   footprint credited: 5.1 GB
detect_ram_tier() now: 32GB   truth footprint: 18.1 GB

Need a 10 GB specialist, 4 GB free, Main Brain resident:
   stale : 4.0 +  5.1 =  9.1 GB -> 9.1 < 10  -> REFUSES
   truth : 4.0 + 18.1 = 22.1 GB -> would FIT
```

Both directions are wrong, and both come from the same staleness: the guardrail
is doing careful arithmetic on a number that describes a machine that no longer
exists. Case A is the dangerous one (approving a load the hardware cannot hold);
case B is the one users notice (a specialist refused on a machine that was
upgraded).

**Honest limitation on the above:** I demonstrated the *arithmetic* with the
real `MainBrain` and the real `detect_ram_tier`, and confirmed there is no
re-detection path by reading the code. I did **not** drive a full
`dispatch()` call through the RAM branch, because `dispatch` checks
`model_absent` before the RAM rule and I did not stage a real GGUF on disk to
get past it. So "dispatch would approve the load" is an arithmetic claim, not an
end-to-end observation. The conclusion — that the credited footprint is stale —
does not depend on which branch is reached.

### Smaller, related gaps (lower value)

| Gap | Evidence | Note |
|---|---|---|
| `MODEL_RAM_GB` never validated against observed RSS | `grep MODEL_RAM_GB` → 3 hits, all static | Correctly *labelled* derived, so this is a "not measured" honesty gap, not a lie. G4-4 is where real RSS belongs. |
| `detect_ram_tier` boundaries are untested at 12/24 GB | `llama_server.py:157-161` | Cosmetic; the thresholds are explicit and the fallback is documented. |
| `main_brain` has no notion of a *changed* tier at all | no `retier`/`reload`/`refresh` symbol | The fix for the ★ item needs one. |

## 3. Three ways to scope RY-06

1. **★ Tier freshness.** Add re-detection with an explicit, tested contract:
   re-detect on a defined trigger, and when the tier changes, do not silently
   swap a loaded model — report the change and let dispatch decide. This is the
   only item in the audit where the current behaviour is actually **wrong**
   rather than merely unmeasured, and it is squarely "RAM guardrail & switching
   truthfulness".
2. **Measurement honesty.** Wire `ram_footprint_gb` to an observed RSS when a
   model is genuinely loaded, falling back to the derivation. Correct, but it
   cannot be verified here — there is no `llama-server` binary or 8 GB host in
   this sandbox, so it would ship as NOT VERIFIED regardless.
3. **Declare RY-06 already delivered.** Everything in §1 is implemented and
   tested; if the brief's RY-06 meant the dispatch-layer guardrail, then it is
   **ALREADY FIXED** and Agent 5's "NOT delivered" is stale. I would not claim
   this without your agreement, because I cannot read the original brief.

## 4. What I will not do without a decision

I am not going to invent RY-06's acceptance criteria and then grade my own work
against them. Option 1 above is my recommendation, with this contract:

- `MainBrain.refresh_tier()` re-detects and returns whether the tier changed;
- a change updates `tier`, `model_path`, `keep_alive`, `ram_footprint_gb`;
- **it never unloads or reloads a model** — a live swap is a different, riskier
  change and would need its own guard against evicting the user's context;
- dispatch sees the corrected footprint on its next turn;
- tests cover: no change is a no-op; 32→8 lowers the credited footprint; 8→32
  raises it; a coerced tier stays coerced and keeps its note; the call is
  idempotent; and the refresh happens under `_lifecycle_lock` so it cannot race
  a concurrent sleep.

Tell me which scope you want and I will implement it on a clean branch off
`main` `351d419`, with fails-before/passes-after tests and a handoff note.
