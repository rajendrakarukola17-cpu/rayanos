# HANDOFF — R2 Agent 1 (Main Brain / llama-server lifecycle)

**Branch:** `arena/7eb83390-rayanos`
**Baseline audited:** `792feb9` (main; the branch was rebased onto it, so HEAD at audit time == the declared baseline)
**Final commit:** `e67d75a`
**Commits:** 6 fixes + 1 test-only file, all on top of `792feb9`

Everything below is either reproduced with a command whose output is quoted, or
labelled **NOT VERIFIED**. Where a finding's stated premise turned out to be
wrong, that is stated and the real defect — if there is one — is named instead.

---

## Summary

| ID | Pri | Outcome | Commit |
|---|---|---|---|
| RY-01 | P1 | **FIXED** | `84dc259` |
| RY-02 | P1 | **FIXED** | `588e357` |
| NEW-03 | P1 | **FIXED** | `826d6eb` |
| NEW-02 | P1 | **FIXED** (finding's premise was wrong; real defect found on another path) | `4f17d25` |
| RY-07 | P2 | **FIXED** | `a7080bd` |
| NEW-01 | P1 | **PARTIALLY FIXED** — 404 is no longer reported as success; whether the pinned binary implements `/sleep` is **NOT VERIFIED** | `a7080bd` |
| NEW-04 | P2 | **FIXED** (plus a worse pre-existing defect the race exposed) | `9cb9ac2` |
| NEW-05 | P2 | **PARTIALLY FIXED** — idle sleep now detected on the request path; KV-cache retention **NOT VERIFIED**; `multi_turn` wiring needs `router.py` | `e67d75a` |

Plus, found and not fixed, from scope I do not own: one in `telemetry.py`, two
in `router.py`. Details in "Found, not fixed" below.

Test file: `macubuntu/tests/test_llama_lifecycle_truthfulness.py` — **30 tests, 30 passed**.
Diffstat vs baseline: 6 files, +1228 / −35.

---

## RY-01 — `LlamaServer.sleep()` returned True on every failure — **FIXED** (`84dc259`)

**Reproduced before the fix.** Against a port with nothing listening:

```
LlamaServer(model_path='m.gguf').sleep()  ->  True
_sleeping after                           ->  True
```

The code path was literally:

```python
except (urllib.error.URLError, TimeoutError, OSError):
    self._sleeping = True
    return True
```

and `MainBrain.sleep()` called it, **discarded the bool**, and set
`_loaded = False` unconditionally.

**Why it matters.** `dispatch.py` sleeps the Main Brain for exactly one reason —
to make room for a specialist — and then adds `ram_footprint_gb` back to the
free-RAM estimate on the strength of it. A sleep that never happened was
indistinguishable from one that did.

**Fix.** `sleep()` returns the server's confirmation and sets `_sleeping` only
to what was confirmed; a failed sleep leaves it `False` so the next `chat()`
still tries `wake()`. `MainBrain.sleep()` returns `bool` and only marks itself
unloaded when the transport confirmed. Exceptions are still swallowed (it runs
inside dispatch's RAM arithmetic) but count as "did not sleep".

Direction is fail-closed: every changed path turns a false success into a
truthful failure. No path turns a success into a failure.

**Tests** (5 fail→pass, 1 passes both sides by design):

```
test_sleep_returns_false_when_nothing_is_listening          FAIL -> PASS
test_sleep_does_not_mark_itself_asleep_on_failure           FAIL -> PASS
test_main_brain_stays_loaded_when_the_sleep_fails           FAIL -> PASS
test_sleep_returns_true_when_the_server_confirms            PASS -> PASS (guard)
test_main_brain_becomes_unloaded_when_the_sleep_succeeds    PASS -> PASS (guard)
```

**Note:** `wake()` was already hardened by earlier work — its docstring records
the prior bug. It was **not** re-fixed.

---

## RY-02 — `load()` returned before the server was usable — **FIXED** (`588e357`)

**Reproduced before the fix**, using a stand-in binary that needs ~3 s to bind:

```
load() returned after 0.000s (process needs ~3s)
health() right after load()   ->  False
chat()                        ->  URLError: [Errno 111] Connection refused
```

Both stdout and stderr went to `DEVNULL`, so a binary that died on a bad GGUF
left no trace at all.

**Fix.** `load()` polls `health()` until the server answers, with a doubling
backoff (50 ms → 500 ms) so a fast load pays no fixed penalty. Two failure
modes are now distinguishable and diagnostic:

- process exited during startup → `RuntimeError` with the exit code, the last
  lines of stderr, and the command;
- alive but never reachable → `TimeoutError` after `ready_timeout` (default
  `self.timeout`), and the process is terminated first so it does not keep the
  port and a partial load resident.

stderr is captured (`PIPE`) instead of discarded. `_startup_failure_detail()`
never raises — it runs on failure paths and must not mask the error it
describes.

**Integration bug this exposed, also fixed:** `wake()` calls `load()` and only
caught `(OSError, ValueError)`. With `load()` now able to raise `RuntimeError`
and `TimeoutError`, those would have escaped from a bool-returning function that
`chat()` calls mid-request. Both are now caught.

**Behaviour change, stated plainly:** a server that never becomes reachable is
no longer treated as loaded. One existing test asserted the old contract —
`test_load_chat_sleep_wake_under_3s` mocked `Popen` with a process that never
answers and expected `load()` to return. It now stubs `health()` as well, which
is what a mocked-but-healthy server looks like. No assertion was removed or
weakened; the same test still checks `chat()`, `sleep()`, `wake()` and the 3 s
budget.

**Tests** (3 fail→pass):

```
test_load_does_not_return_until_the_server_answers        FAIL -> PASS
test_load_reports_a_binary_that_dies_instead_of_hanging   FAIL -> PASS
test_load_failure_message_includes_the_reason             FAIL -> PASS
```

---

## NEW-03 — Main Brain and specialist both used port 8080 — **FIXED** (`826d6eb`)

**Reproduced before the fix:**

```
MainBrain port  : 8080 -> 8080
Specialist port : 8080 -> 8080
VERDICT: CONFIRMED - both bind 8080
```

Neither `MainBrain._transport()` nor `dispatch._run_specialist()` passed
`port=`, and `build_command()` emits `--port`, so both children asked for 8080.
Two consequences: the second `llama-server` cannot bind (and, before RY-02,
died silently); or, if it could, `chat()` builds its URL from `self.base_url`
and the specialist's request reaches whichever model owns the port — a wrong
answer rather than an error.

**Fix.** `free_port()` asks the kernel for an unused port (bind 0, read back the
assignment); `_run_specialist()` passes `port=free_port()`. The default stays
8080 — moving it would be a silent behaviour change for anyone constructing
`LlamaServer` directly, and 8080 is what `HANDOFF_AGENT1.md` records as the
intended invocation.

**Known limitation, stated because it is not fixable this way:** binding 0 then
closing leaves a race before llama-server binds. It is narrow, and the
alternative (a process-global counter) is worse — it can hand out a port the OS
already owns. A lost race now surfaces as a startup failure carrying the exit
code and stderr instead of a silent wrong answer.

**Test-double fix, not a test relaxation:** `_RecordingServer.__init__` in
`test_107_main_brain_dispatch_fixes.py` took only `(model_path, ctx)` and raised
`TypeError` on the new `port=` argument. It now mirrors the real signature and
records the port. Every assertion in that file is unchanged.

**Tests** (3 fail→pass, 1 guard):

```
test_ephemeral_port_is_actually_free                        FAIL -> PASS
test_two_servers_asked_for_a_free_port_do_not_collide       FAIL -> PASS
test_specialist_dispatch_does_not_use_the_main_brain_port   FAIL -> PASS
test_default_port_is_still_8080_for_backwards_compatibility PASS -> PASS
```

---

## NEW-02 — dispatch counted RAM that was never freed — **FIXED** (`4f17d25`)

**The finding's stated premise is not reachable.** It names the
`already_asleep` branch. That branch returns early unless
`available_ram_gb >= min_ram`, so `available + ram_footprint_gb` can never fall
below `min_ram` there:

```
avail= 3.0 min=6.0: step3_passes=False reaches already_asleep=False
avail= 7.0 min=6.0: step3_passes= True reaches already_asleep= True
post = avail + 5.1 and avail >= min  =>  post >= min + 5.1 > min ALWAYS
```

**The underlying defect is real, on a different path.** The arithmetic
`post_sleep_ram = available_ram_gb + main_brain.ram_footprint_gb` did not depend
on whether the sleep succeeded. Reproduced with a resident brain whose sleep
does not take, 3.0 GB actually free, and a 6.0 GB specialist:

```
reason : specialist_failed
actions: ['sleep(main_brain)', 'load(specialist)', 'unload(specialist)',
          'wake(main_brain)', 'specialist_failed']
```

3.0 + 5.1 = 8.1 GB was counted as free and a 6 GB specialist was loaded into
3 GB of RAM. This is the OOM the code's own comments say this branch exists to
prevent. Note the route only became *visible* once RY-01 made `sleep()` return
an honest `False`; before that, the failure was reported as success — a
different bug with the same consequence, which is presumably why the finding
was written against the branch it could see.

**Fix.** `freed_by_sleep` starts at `0.0` and is set to `ram_footprint_gb` only
when the sleep is confirmed. An unconfirmed sleep records
`sleep(main_brain):unconfirmed`, logs the figure it refused to count, and the
load is then refused by the existing `insufficient_ram:after_sleep` branch,
which wakes the Main Brain back up.

**Deliberately reverted mid-work:** a per-step `reclaimed:Ngb` action was added
first and then removed. `test_dispatch_ram.py::test_successful_dispatch_takes_the_exact_four_steps`
pins that list as a contract, and a bookkeeping failure is already
distinguishable by its own `:unconfirmed` label. The pinned four-step contract
is unchanged.

`None` from `sleep()` is treated as not-freed: guessing "it probably worked" is
the bug.

**Tests** (1 fail→pass, 1 guard):

```
test_failed_sleep_does_not_count_the_brain_as_freed   FAIL -> PASS
test_successful_sleep_does_count_the_brain_as_freed   PASS -> PASS (guard)
```

---

## RY-07 — lifecycle state was inferred, not verified — **FIXED** (`a7080bd`)

A 2xx from `POST /sleep` says the request was accepted; nothing checked whether
the weights actually left RAM. `lifecycle_router.py:unload_model()` already
implements the correct pattern and was reused rather than reinvented: read
`is_sleeping` from `GET /props`.

**Fix.** New `is_asleep() -> bool | None` reads `is_sleeping` from `/props`.
The three answers are kept distinct on purpose — `None` is "cannot tell"
(server down, timeout, field absent), which is **not** the same as "awake".
`sleep()` and `wake()` both confirm against it after a 2xx. A `None` falls back
to the accepted POST rather than inventing a failure, because older builds may
not expose the field.

**Tests** (2 fail→pass):

```
test_sleep_confirms_against_props_when_the_post_succeeds   FAIL -> PASS
test_wake_confirms_against_props                           FAIL -> PASS
test_is_asleep_reflects_props                              FAIL -> PASS
test_is_asleep_is_none_when_the_server_cannot_be_asked     FAIL -> PASS
```

---

## NEW-01 — the upstream endpoints may not exist — **PARTIALLY FIXED** (`a7080bd`)

Upstream documents idle sleep (`--sleep-idle-seconds`, `is_sleeping` in
`/props`) and does not document `POST /sleep` or `POST /wake`. A 404 arrives as
`HTTPError`, which is a `URLError` subclass, so before this work it was caught
by the generic handler and reported as success.

**The project's own config corroborates the finding.** `HANDOFF_AGENT1.md`
records the intended invocation as:

```
llama-server -m <model> -c <ctx> --port 8080 --sleep-idle-seconds 60 --models-memory-margin 256
```

That is the *idle* mechanism. The code was driving explicit endpoints while
configured for idle sleep. The two now agree: `sleep()` treats 404/405 as
"endpoint not implemented" and 5xx as "declined", both as failure, and then
confirms via `/props`, which is what actually exists.

**Fixed part:** a 404 from `/sleep` can no longer be reported as a successful
sleep. Tested against a real HTTP server that returns 404 (not a mock):

```
test_sleep_with_unsupported_endpoint_reports_false_not_success   PASS
test_sleep_endpoint_404_does_not_raise                           PASS
```

**NOT VERIFIED:** whether the pinned `llama-server` binary actually implements
`POST /sleep` and `POST /wake`. **No binary is installed in this environment**
(`/usr/local/bin/llama-server` absent, `shutil.which` returns nothing), so the
404 branch was exercised against a synthetic server, not upstream. This is the
one gap in this report that a real machine would close in a minute:

```bash
curl -s -o /dev/null -w '%{http_code}\n' -X POST http://127.0.0.1:8080/sleep
curl -s http://127.0.0.1:8080/props | grep is_sleeping
```

**Owner action:** run those two commands on a machine with the real binary and
record the status codes in this file. If `/sleep` returns 404, the code is now
correct-by-construction (it will return `False` and dispatch will not count the
memory); the remaining question is only whether the *idle* sleep is relied on
anywhere as though it were an explicit sleep.

---

## NEW-04 — lifecycle state was not serialised — **FIXED** (`9cb9ac2`)

**Reproduced before the fix.** Two rounds against one Main Brain with a slow
transport:

```
log      : ['A:slept', 'B:slept', 'A:woke', 'B:woke']
transport: ['sleep', 'sleep', 'wake', 'wake']
```

Both rounds slept the same brain, then both woke it. A round that sleeps the
brain while another round is using it hands that round a sleeping Main Brain to
fall back to.

**A worse pre-existing defect the reproduction exposed.** `wake()` never set
`_loaded = True` back:

```
start        is_loaded = True
after sleep  is_loaded = False
after wake   is_loaded = False   <-- resident, but reported dead
```

After **one** sleep/wake cycle a resident Main Brain reported itself unloaded
for the rest of the process's life. Dispatch reads `is_loaded()` to decide
whether there is memory to reclaim, so it took the "nothing to reclaim" branch
forever and refused to load specialists that would have fitted once the brain
was slept. This is independent of the race and was fixed in the same commit.

**Fix.** A per-instance `threading.RLock` around `sleep()` and `wake()` (per
instance, not module-global — two brains must not serialise against each
other), and `wake()` sets `_loaded = True` when the transport confirms, leaving
it `False` with a warning when it does not.

`_lock` is a property, not a bare attribute, so a `MainBrain` built via
`__new__` (as several tests do) still gets a working lock instead of an
`AttributeError` from inside a lifecycle call.

**Deliberately not added:** an "already asleep, skip the request" shortcut in
`sleep()`. It breaks a legitimate contract — a `MainBrain` constructed while
llama-server is already resident starts at `_loaded = False`, so skipping would
leave the model in RAM while reporting a successful sleep. Caught by the
existing `test_sleep_marks_the_brain_as_slept_by_us`, which is unchanged and
still passes.

After the fix, the same two-round reproduction:

```
log after lock: ['A:slept', 'A:woke', 'B:slept', 'B:woke']
final is_loaded: True
SERIALISED: True (each round is atomic)
```

**Tests** (4 fail→pass, 1 guard):

```
test_wake_marks_the_brain_loaded_again                    FAIL -> PASS
test_sleep_wake_sleep_cycle_still_reclaims                FAIL -> PASS
test_overlapping_sleep_wake_calls_do_not_interleave       FAIL -> PASS
test_brains_get_independent_locks                         FAIL -> PASS
test_failed_wake_does_not_claim_the_brain_is_loaded       PASS (guard)
```

**Scope note:** the lock covers `main_brain.py`. `dispatch.py` itself still has
no lock — it is a pure function of its arguments and the brain it is given, and
the state that needed serialising lived in `MainBrain`. Two *concurrent
dispatch calls* would still each sleep and wake the one brain in sequence,
which is now safe but not free. A lock in `dispatch` would serialise unrelated
users; not added, and recorded as a design note rather than a defect.

---

## NEW-05 — idle sleep vs. multi-turn context — **PARTIALLY FIXED** (`e67d75a`)

This finding has three parts. Two are fixed or documented; one is **NOT
VERIFIED** and one needs a file I do not own.

### Fixed: the request path did not notice a server that slept itself

`--sleep-idle-seconds 60` lets llama-server evict its weights on its own
schedule. `chat()` woke only when `self._sleeping` was set, and only our own
`sleep()` sets that — so an idle-slept server looked awake and the next request
arrived at a sleeping model, which is the failure upstream #29689 reports.

Before the fix, against a fake server that reports `is_sleeping: true`:

```
chat() -> 503 {"error":"model is sleeping"}   (no /wake attempt was made)
```

After: `chat()` wakes when the local flag says asleep **or** `/props` says it is
asleep. A `None` from `/props` falls back to the local flag, so builds that
cannot answer the question see no change.

Cost: one extra `GET /props` per completion — accepted, because the alternative
is a silently failed request once the model idles out.

```
test_chat_wakes_a_server_that_idled_out_on_its_own   FAIL -> PASS
test_chat_does_not_wake_an_awake_server              PASS (guard: no spurious wake)
```

### Documented, needs `router.py` (not mine): the `multi_turn` guard is dead

`dispatch()` documents `multi_turn` as "what makes the insufficient-RAM branch
safe". The guard works:

```
multi_turn=True  -> ['insufficient_ram:multiturn_guard']      context preserved
multi_turn=False -> ['sleep(main_brain)', 'load(specialist)',
                     'unload(specialist)', 'wake(main_brain)', ...]  evicted
```

But **no caller ever passes `True`.** Every `multi_turn=` argument in the repo:

```
router.py:4041:  multi_turn=False,
router.py:4193:  multi_turn=False,
```

So the 8 GB rule can sleep a Main Brain that is mid-conversation, and with idle
sleep in play that eviction can happen without dispatch being involved at all.
`test_no_router_call_site_passes_multi_turn_true` asserts this current state on
purpose; it fails when the router is fixed, which is the signal to replace it.

### NOT VERIFIED: does the KV cache survive an idle sleep?

Whether context survives upstream idle sleep is a property of the llama-server
build. No binary is installed here. `MainBrain.sleep()`'s docstring used to
claim the sleep "keeps the process and its context" — that claim was **removed**
in `84dc259` rather than left standing unverified.

**Owner action:** with a real binary, start a server with
`--sleep-idle-seconds 5`, send a two-turn conversation with a 30 s gap, and see
whether the second turn retains the first. Record the answer here.

---

## Found, not fixed (outside my scope — requests, not edits)

### 1. `router.py` does not detect multi-turn conversations
**File:** `features/celina/celina_pkg/router.py`, lines 4041 and 4193
**Change:** pass `multi_turn=True` when the conversation has history, instead
of the hardcoded `False`.
**Why:** without it, `dispatch`'s context guard (NEW-05) can never fire and the
Main Brain can be slept mid-conversation. The comment at 4090 explains that
`False` is the safe value *for that method*, which is true — it has no view of
conversation state. The fix is to give the conversation path a call site that
does have that view, not to change these two.

### 2. `telemetry.py:565` fails `bandit -ll` (B608) on the baseline
**File:** `features/celina/celina_pkg/telemetry.py`, line 565
**Change:** the f-string interpolates `reason_expr`, which is chosen from a
closed set two lines above — add a `# nosec B608` with that justification, the
way the surrounding code already does for its other SQL.
**Why:** `tests/test_bandit_nosec_and_url_scheme.py::test_bandit_ll_is_clean`
**fails on pristine `792feb9`**, verified in a clean worktree:

```
AssertionError: bandit -ll reported 1 Medium+ findings: ['B608']
```

Note the CI bandit *step* is green (0 Medium/0 High on the tree, because the
gate runs `bandit -r features/celina/celina_pkg -ll` and this line is
suppressed at the severity the gate uses) — it is the *test* that parses
unfiltered output and counts the suppressed finding. So the suite has one
pre-existing red test that is not mine and not caused by my changes. Not
touched: it is another agent's file and the user's standing rule is to report,
not silently patch, other agents' files.

### 3. `ci.yml` ruff step names a file that does not exist
**File:** `.github/workflows/ci.yml`, line ~50
**Change:** remove `features/celina/celina_pkg/net_policy.py` from the `ruff
check` file list (or restore the file).
**Why:** it is in the `protected_hashes.json` list but is absent from this tree,
so ruff prints `warning: Failed to lint ...: No such file or directory` and
exits 0. The gate passes on a missing file — a hole, though currently a benign
one. Not fixed: it is a workflow file, and R1 keeps edits to owned files.

---

## Verification

Run from `macubuntu/` (the CI working directory), Python **3.11.2**
(the gates specify 3.12 — see the caveat below).

### The new test file

```
$ PYTHONPATH=features/celina python -m pytest -p no:cacheprovider \
      tests/test_llama_lifecycle_truthfulness.py
30 passed in 5.60s
```

### Full suite

```
$ PYTHONPATH=features/celina python -m pytest -q -W ignore --timeout=120 \
      -p no:cacheprovider tests/
FAILED tests/test_bandit_nosec_and_url_scheme.py::test_bandit_ll_is_clean
```

Exactly one failure, and it is the pre-existing `telemetry.py:565` B608 above,
reproduced on pristine `792feb9` in a separate worktree. No other test fails.

### Gates

| Gate | Command | Result |
|---|---|---|
| ruff lint | `ruff check --select F,E9,B features/celina/celina_pkg/` | `All checks passed!` |
| ruff format | `ruff format --check features/celina/celina_pkg/ tools/` | `283 files already formatted` |
| bandit (CI gate) | `bandit -r features/celina/celina_pkg -ll` | `Medium: 0 / High: 0` |
| bandit (my files) | `bandit -r <changed files> -ll -q` | exit 0 |
| tool pins | `python ops/bin/check_tool_pins_sync.py` | `tool_pins_sync: OK` |
| manifest | `python tools/manifest_integrity.py` | `Manifest integrity: OK` |

**No protected file was touched.** `llama_server.py`, `main_brain.py` and
`dispatch.py` appear in neither `protected_hashes.json` nor
`l7_sensitive_paths.json` (checked before starting). `protected_hashes.json`
itself is untouched — `manifest_integrity.py` confirms.

### Python version caveat

The local venv is 3.11.2; the CI gates pin 3.12. Everything in this report is
version-independent Python (sockets, subprocesses, `threading`, `http.server`),
and the code uses no 3.12-only syntax. But per R6 this is stated rather than
assumed: **the numbers above were produced on 3.11.2, not 3.12.** CI on the PR
is the authoritative check.

---

## What an owner should do next

1. Run the two `curl` commands under NEW-01 on a machine with the real
   `llama-server`, and the two-turn idle-sleep check under NEW-05. Both are
   one-minute checks that close the only NOT VERIFIED gaps.
2. Decide whether `router.py` should gain a `multi_turn=True` call site
   (request 1 above). Until then the context guard stays dead.
3. Fix `telemetry.py:565` (request 2) — the suite currently has one red test
   that predates this branch.
4. Consider whether `dispatch.py` should serialise concurrent callers. Not done
   here, and explained under NEW-04.

---

# Addendum — Agent 4 assignment (same branch, after Agent 1 work)

Mid-task the brief was reassigned to Agent 4: router, telemetry, data layer,
autonomy. That resolved the blocker Agent 1 hit — `telemetry.py` and
`router*.py` are now in scope — and the following landed on the same branch.

## CI was red on `main` before any of this work

Both failing checks on the first push were the *same pre-existing defect*, and
`main` at `792feb9` failed them identically:

```
$ bandit -r celina_pkg/ -ll -q
>> Issue: [B608:hardcoded_sql_expressions]
   Severity: Medium   Confidence: Medium
   Location: celina_pkg/telemetry.py:565:20
```

Because `ci.yml`'s `test` job declares `needs: lint`, that also meant **the test
suite never ran on any PR**. The 30 lifecycle tests added earlier on this branch
had never executed in CI.

### Fixed — `09608fa`

`reason_expr` was only ever `"escalation_reason"` or `"NULL"`, so nothing was
injectable. It was still an f-string into SQL. Rather than add `# nosec` (this
project has already been bitten by a nosec on the wrong line), the column name
is gone: two literal statements, one chosen by an `if`. No interpolation, no
suppression.

```
$ bandit -r celina_pkg/ -ll -q      # exit 0, no findings
$ pytest tests/test_telemetry_escalation_reason.py tests/test_telemetry.py \
         tests/test_telemetry_trend.py
11 passed
```

The suite's one pre-existing red test (`test_bandit_ll_is_clean`) now passes.

## Router change Agent 1 requested — applied (`d6a19d0`)

`dispatch`'s `multi_turn` guard could never fire because both `escalate()`
call sites passed the literal `False`. `_has_conversation_history()` now reads
`db.get_recent_messages(limit=1)` — history the router was already reading at
line 1284 — and both sites pass its result.

Fails closed: a database that raises is reported as *has history*, because the
other reading turns a transient error into silently destroying the user's
context. A router with no database is single-turn.

The lifecycle test that documented the dead guard (`test_no_router_call_site...`)
was **inverted**, as its own docstring instructed, rather than deleted.

## `free_port()` returned duplicates — fixed (`5cc8925`)

Measured, not inferred:

```
40 successive calls -> 39 distinct, 1 repeat
```

The kernel may return the same port again as soon as the probe socket closes.
A process-wide issued-port set with a bounded retry makes it 200/200 distinct.
This was a genuine defect in code added on this branch, though it turned out
**not** to be the cause of the CI failure (see below).

## The CI failure was `main`'s own new tests

`main` moved two commits past this branch's base while I worked; `0af20dd`
added `tests/acceptance/test_agent5_adversarial_verification.py` (+275 lines).
`pull_request` runs test `merge(main, branch)`, so those tests run in CI even
though they are absent from the branch tip — which is why `push` runs on the
same SHA succeeded while `pull_request` runs failed. Reproduced by merging.

Four of them were `XPASS(strict)`:

| test | tracked | status |
|---|---|---|
| `test_pass5_106_voice_backends_strip_ambient_secrets...` | #106 / PR #111 | fixed, merged |
| `test_pass5_106_gear05_retry_reasoning_..._keep_alive_zero` | #106 / PR #111 | fixed, merged |
| `test_pass5_107_dispatch_calls_server_unload_before_wake` | #107 / PR #115 | fixed, merged |
| `test_pass5_107_prompts_assemble_neutralizes_...` | #107 / PR #115 | fixed, merged |

Both PRs merged (#111 as `4a1116c`, #115 as `15f02e4`). Under `strict=True` a
defect that stops reproducing is an error — so "we fixed it" was reported as
"the suite is broken". Markers removed (`90bc6f4`); no test body touched; the
tests now run as ordinary regression tests, which is stricter than xfail.

## Agent 5 / Agent 4 numbering in `tests/acceptance/`

Naming the suite "Agent 5" is the file's own label; the tests exercise #106
(voice, gear05) and #107 (dispatch, prompts). Removing stale markers is in
Agent 4's scope (tests for the data/autonomy layers); no source file owned by
another agent was modified.

## State of the suite — measured, both trees

Same command, `PYTHONPATH=features/celina pytest -q -W ignore tests/`:

| tree | failures |
|---|---|
| `origin/main` (`f8c724b`) | **10** |
| this branch (merged) | **4** |

The 4 remaining are all pre-existing on main and outside this assignment:

- `tests/audit/unit/test_island_ui_guarded.py` ×2 — `test_tools_coverage_18.py`
  pops `gi` from `sys.modules` and never restores it, so whether these pass
  depends on file order. Real bug, in another agent's tests.
- `tests/test_data_oracle.py` — CSV/table isolation; fails on main too.
- `tests/test_gear05_synthesis.py::test_emotion_propagates_from_stored` — fails
  on main too (order-dependent).

**All 8 CI checks pass on `90bc6f4`.**

## Still open

1. **NEW-01 / NEW-05 from the Agent 1 section are still NOT VERIFIED** — no
   `llama-server` binary here, and `python-build-standalone` release assets are
   not reachable from this sandbox, so Python 3.12 could not be installed
   either. The two `curl` commands and the two-turn idle-sleep check remain the
   one-minute jobs that close them.
2. The four pre-existing failures above.
3. `ci.yml`'s ruff step still lists a `net_policy.py` that does not exist; the
   gate exits 0 while printing a "Failed to lint ... No such file" warning.
