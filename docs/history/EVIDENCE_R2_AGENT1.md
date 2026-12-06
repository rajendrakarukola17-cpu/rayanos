# Evidence — R2, Agent 1 → Agent 4

**Branch:** `arena/7eb83390-rayanos`
**Final SHA:** `6ea062251575bcb0a9e8a91c42f7b557174c3e42` (`6ea0622`)
**Base:** `792feb9` (main at audit start)
**Tree at final SHA:** clean (`git status --porcelain` → 0 lines)
**PR:** #124, `OPEN`, `MERGEABLE`/`CLEAN`, all 8 checks pass

Every before/after pair below was produced **in this session** by checking out
that commit's `macubuntu/` tree into the working copy, restoring the test file,
running pytest, and restoring HEAD. Method is stated once:

```bash
# for each ID: source at parent commit, then at its own fix commit
git checkout -q <rev> -- macubuntu/
cp /tmp/lifecycle_tests.py macubuntu/tests/test_llama_lifecycle_truthfulness.py
cd macubuntu && PYTHONPATH=features/celina python -m pytest -p no:cacheprovider -W ignore <nodes>
git checkout -q HEAD -- macubuntu/     # restore
```

The test file is copied in explicitly because it does not exist at the parent
commits — checking out a rev would otherwise delete it and pytest would error
with `exit=4` instead of showing the real failure.

**Environment caveat, stated up front:** Python **3.11.2**, while the CI gates
pin 3.12. There is no 3.12 here and it cannot be installed (see NOT VERIFIED).

---

## 1. Assigned IDs — before → after

### RY-01 — `sleep()` returned True on every failure path
**Fix:** `84dc259` · **Files:** `llama_server.py`, `main_brain.py`

BEFORE (source `792feb9`, pytest exit=1):
```
FAILED ...::TestSleepDoesNotLie::test_sleep_returns_false_when_nothing_is_listening
FAILED ...::TestSleepDoesNotLie::test_sleep_does_not_mark_itself_asleep_on_failure
FAILED ...::TestMainBrainSleepRespectsFailure::test_main_brain_stays_loaded_when_the_sleep_fails
3 failed, 2 passed
```
AFTER (source `84dc259`, pytest exit=0):
```
5 passed
```

### RY-02 — `load()` returned before the server was usable
**Fix:** `588e357` · **File:** `llama_server.py`

BEFORE (`792feb9`, exit=1):
```
FAILED ...::TestLoadWaitsForReadiness::test_load_does_not_return_until_the_server_answers
FAILED ...::TestLoadWaitsForReadiness::test_load_reports_a_binary_that_dies_instead_of_hanging
FAILED ...::TestLoadWaitsForReadiness::test_load_failure_message_includes_the_reason
3 failed
```
AFTER (`588e357`, exit=0):
```
3 passed in 2.56s
```

### NEW-03 — Main Brain and specialist both used port 8080
**Fix:** `826d6eb` · **Files:** `llama_server.py`, `dispatch.py`

BEFORE (`588e357`, exit=1):
```
FAILED ...::TestPortAllocation::test_ephemeral_port_is_actually_free
FAILED ...::TestPortAllocation::test_two_servers_asked_for_a_free_port_do_not_collide
FAILED ...::TestPortAllocation::test_specialist_dispatch_does_not_use_the_main_brain_port
3 failed, 1 passed
```
AFTER (`826d6eb`, exit=0):
```
4 passed
```

### NEW-02 — dispatch counted RAM that was never freed
**Fix:** `4f17d25` · **File:** `dispatch.py`

BEFORE (`826d6eb`, exit=1):
```
FAILED ...::TestRamArithmeticUsesOnlyFreedMemory::test_failed_sleep_does_not_count_the_brain_as_freed
1 failed, 1 passed
```
AFTER (`4f17d25`, exit=0):
```
2 passed
```

### RY-07 + NEW-01 — state inferred, not verified (one fix, both IDs)
**Fix:** `a7080bd` · **File:** `llama_server.py` (`is_asleep()`, `/props` confirmation)

BEFORE (`826d6eb`, exit=1):
```
FAILED ...::TestSleepVerification::test_sleep_confirms_against_props_when_the_post_succeeds
FAILED ...::TestSleepVerification::test_wake_confirms_against_props
FAILED ...::TestSleepVerification::test_is_asleep_reflects_props
FAILED ...::TestSleepVerification::test_is_asleep_is_none_when_the_server_cannot_be_asked
4 failed, 3 passed
```
AFTER (`a7080bd`, exit=0):
```
7 passed
```

### NEW-04 — no lock; plus `wake()` never restored `_loaded`
**Fix:** `9cb9ac2` · **File:** `main_brain.py`

BEFORE (`a7080bd`, exit=1):
```
FAILED ...::TestWakeRestoresLoadedState::test_wake_marks_the_brain_loaded_again
FAILED ...::TestWakeRestoresLoadedState::test_sleep_wake_sleep_cycle_still_reclaims
FAILED ...::TestConcurrentLifecycleIsSerialised::test_overlapping_sleep_wake_calls_do_not_interleave
FAILED ...::TestConcurrentLifecycleIsSerialised::test_brains_get_independent_locks
4 failed, 1 passed
```
AFTER (`9cb9ac2`, exit=0):
```
5 passed
```

### NEW-05 — idle sleep not detected on the request path
**Fix:** `e67d75a` · **File:** `llama_server.py` (`chat()`)

BEFORE (`4f17d25`, exit=1):
```
FAILED ...::TestIdleSleepIsDetectedOnTheRequestPath::test_chat_wakes_a_server_that_idled_out_on_its_own
1 failed, 1 passed
```
AFTER (`e67d75a`, exit=0):
```
2 passed
```

---

## 2. Agent 4 work added to the same branch

### CI blocker — `telemetry.py:565` B608 failed the bandit gate
**Fix:** `09608fa`

BEFORE (`f12523d`, bandit exit=**1**):
```
>> Issue: [B608:hardcoded_sql_expressions] Possible SQL injection vector through string-based query construction.
   Location: celina_pkg/telemetry.py:565:20
```
AFTER (`09608fa`, bandit exit=**0**): *(no output — zero findings)*

### Router `multi_turn` guard was dead code
**Fix:** `d6a19d0` · **File:** `router.py`

BEFORE (`09608fa`, exit=1):
```
FAILED ...::TestConversationHistoryDetection::test_fresh_conversation_is_single_turn
FAILED ...::TestConversationHistoryDetection::test_conversation_with_history_is_multi_turn
FAILED ...::TestConversationHistoryDetection::test_detection_failure_is_treated_as_multi_turn
FAILED ...::TestConversationHistoryDetection::test_missing_db_is_single_turn
FAILED ...::TestEscalateForwardsMultiTurn::test_both_escalate_call_sites_compute_multi_turn
5 failed, 1 passed
```
AFTER (`d6a19d0`, exit=0):
```
6 passed
```

### `free_port()` handed out duplicate ports
**Fix:** `5cc8925` · **File:** `llama_server.py`

BEFORE (`d6a19d0`): `distinct=199/200  repeats=1`
AFTER (`5cc8925`): `distinct=200/200  repeats=0`

### Four stale `strict=True` xfail markers for already-merged fixes
**Fix:** `90bc6f4` · **File:** `tests/acceptance/test_agent5_adversarial_verification.py`

BEFORE (`3d8ac8f`, exit=1):
```
FAILED ...::test_pass5_106_voice_backends_strip_ambient_secrets_from_subprocess
FAILED ...::test_pass5_106_gear05_retry_reasoning_forwards_keep_alive_zero
FAILED ...::test_pass5_107_dispatch_calls_server_unload_before_main_brain_wake
FAILED ...::test_pass5_107_prompts_assemble_neutralizes_prompt_injection_in_tool_results_and_evidence
4 failed, 31 passed, 1 xfailed
```
AFTER (`90bc6f4`, exit=0):
```
35 passed, 1 xfailed
```

---

## 3. Final gate summary (real exit codes)

Working directory matters. CI runs these two gates from
`macubuntu/features/celina/`, where `../../tools` is the repo-root `tools/`.
Run from `macubuntu/` instead and `../../tools` points at a nonexistent path,
which yields `E902` and a false failure. Both invocations are shown so the
discrepancy is on the record.

From `macubuntu/features/celina/` (the CI directory):

| Gate | Command | Exit |
|---|---|---|
| ruff lint | `ruff check --select F,E9,B celina_pkg/ tools/ ../../tools/` | **0** — `All checks passed!` |
| ruff format | `ruff format --check celina_pkg/ tools/` | **0** — `283 files already formatted` |
| bandit (CI gate) | `bandit -r celina_pkg/ -ll -q` | **0** — no findings |

From `macubuntu/`:

| Gate | Command | Exit |
|---|---|---|
| tool pins | `python ops/bin/check_tool_pins_sync.py` | **0** — `tool_pins_sync: OK` |
| manifest | `python tools/manifest_integrity.py` | **0** — `Manifest integrity: OK` |
| import sweep | `python ops/bin/check_imports.py --runtime` | **2** — `needs Python >= 3.12 (found 3.11.2)` |

`check_imports --runtime` exit **2** is "cannot run here", not "found
violations". CI runs it on 3.12 and it passes there.

Full suite at final SHA:

```
$ PYTHONPATH=features/celina pytest -q -W ignore tests/
tests=5369 failures=0 errors=0 skipped=12      [pytest exit=0]
```
Repeated **6 times** at `6ea0622`; 0 failures every run.

CI on `6ea0622`: `CodeQL`, `baseline`, `install / rollback / health layer`,
`lint`, `lint-and-security-tests`, `macubuntu test suite`, `security`, `test`
— **8/8 pass**.

---

## 4. Skipped tests (12, all pre-existing opt-ins)

None were added or skipped by this work.

| Test | Why skipped |
|---|---|
| `test_agent5_adversarial_verification::test_pass5_107_main_brain_and_dispatch_reject_git_lfs_pointer_files` | still-open defect; genuine xfail |
| `test_connector_base_coverage::test_resolve_pending_approved` | gated on approval broker |
| `test_wiring_import_isolation::test_real_router_uses_explicit_isolated_state` | env-gated |
| `test_code_sandbox::test_live_bwrap_python_isolation` | needs bwrap |
| `test_code_sandbox::test_live_bwrap_bash_execution` | needs bwrap |
| `test_meta_orchestrator::test_real_orchestrator_end_to_end_opt_in` | opt-in |
| `test_native_os_integration::test_debian_package_build_and_fhs_contents` | needs packaging host |
| `test_voice_real` ×5 | need real ASR/TTS backends |

---

## 5. Mocks — what replaces the behaviour under test

The distinction that matters: a fake that substitutes a **collaborator** leaves
the subject under test real. A fake that substitutes the **subject** would make
the test prove nothing.

### Real by construction (no mock on the subject)

| Test | Real machinery |
|---|---|
| `TestSleepDoesNotLie` | real `socket` bound then closed; real `urlopen` failure |
| `TestLoadWaitsForReadiness` | real `subprocess` running a shell stand-in binary |
| `TestPortAllocation` | real kernel port assignment (`bind(0)`) |
| `TestSleepVerification` | **real `http.server`** on a loopback port answering `/props`, `/sleep`, `/wake`, `/v1/chat/completions` |
| `TestIdleSleepIsDetectedOnTheRequestPath` | real `http.server`; a request to a slept server returns 503 exactly as described |

`test_sleep_returns_false_when_nothing_is_listening` originally drove the
success branch by monkeypatching `urllib.request.urlopen`. That was too weak —
it would let a wrong URL pass — so it was rewritten to use the real HTTP fake.

### Fakes that replace a collaborator, not the subject

| Fake | Replaces | Subject still real |
|---|---|---|
| `FailingTransport`, `OkTransport`, `Transport`, `SlowTransport` | `MainBrain._transport()` | `MainBrain.sleep/wake/_loaded` |
| `FailedSleepBrain`, `GoodSleepBrain`, `Brain` | the whole brain object | `dispatch.dispatch` RAM arithmetic |
| `PickyServer(LlamaServer)` | subclasses SUT, records port | `_run_specialist` port choice |
| `_Db`, `_Router` | memory DB | `_has_conversation_history` |
| `spy` wrapping `dispatch` | delegates to the **real** `dispatch` | `escalate` forwarding |
| `_RecordingServer` (test_107) | `LlamaServer` | `_run_specialist` lifecycle order |

### Known gap

`TestMainBrainSleepRespectsFailure` and `TestWakeRestoresLoadedState` build
`MainBrain` via `__new__` with a hand-set `_loaded`, bypassing `__init__`.
The lock is a lazy property precisely so this still works, but these tests do
not exercise real construction.

---

## 6. NOT VERIFIED

| Item | Why | Command that closes it |
|---|---|---|
| **NEW-01** — does the pinned `llama-server` implement `POST /sleep` and `POST /wake`? | `llama-server` is not installed; `/usr/local/bin/llama-server` absent. The 404 branch was exercised against a real HTTP server returning 404, not against upstream. | `curl -s -o /dev/null -w '%{http_code}\n' -X POST http://127.0.0.1:8080/sleep`<br>`curl -s http://127.0.0.1:8080/props \| grep is_sleeping` |
| **NEW-05** — does the KV cache survive an upstream idle sleep? | Property of the binary; same reason. The claim of "keeps context" was **removed** from the docstring rather than left standing unverified. | Start with `--sleep-idle-seconds 5`, send two turns with a 30 s gap, see if turn 1 survives. |
| Gates on **Python 3.12** | Only 3.11.2 available; `uv python install 3.12` fails (`error sending request`, `tls handshake eof`) because `python-build-standalone` release assets are unreachable from this sandbox. | CI runs 3.12 and is green — that is the authoritative check, not these local numbers. |
| `check_imports.py --runtime` | Needs 3.12; exits 2 here. | CI. |
| Whether `free_port()` caused the original CI failure | It did not — the cause was the stale xfail markers. The `free_port` duplicate is a real, separately measured defect. | — |

---

## 7. Correction to my own earlier report

Two things I stated previously were wrong and are corrected here.

1. **"Both failing CI jobs are the same pre-existing bandit defect."** Only
   half true. `telemetry.py:565` was real and blocked `test` via `needs: lint`.
   But the persistent failure was `main`'s own new acceptance tests going
   `XPASS(strict)` after #106/#107 merged. `pull_request` runs test
   `merge(main, branch)`, so those tests ran in CI while absent from the branch
   tip — which is why `push` runs on the identical SHA `ac75b1b` succeeded and
   `pull_request` runs failed.

2. **"4 remaining failures, all pre-existing on main."** Overstated. At the
   final SHA the full suite reports **0 failures in 6/6 runs**. Of the four
   seen earlier, two (`test_island_ui_guarded` ×2) are a genuine pre-existing
   order-dependent defect that reproduces deterministically on **pristine
   main** when `tests/audit/unit/test_tools_coverage_18.py` runs first — it does
   `sys.modules.pop("gi", None)` and never restores it. The other two
   (`test_data_oracle`, `test_gear05_synthesis`) did not recur in six runs at
   the final SHA and I cannot explain them. Neither is attributable to this
   branch.

I have no evidence these two would not reappear on another machine or under a
different file order; the honest statement is "did not reproduce in 6 runs
here", not "fixed".

---

# Addendum: round-2 fix commits, and the suite OOM

This section covers `86f83b2` (review items 1--5), `52d0656` (merge of main
`351d419`), `e63013a` (acceptance-test repair) and `d0b7c04` (the drain fix
below). Every claim is a command I ran from the directory named beside it.

## 8. The five review items

Each item has a test class that fails on `3656531` (the evidence commit that
preceded the fix) and passes on `86f83b2`. I verified this by checking out the
old `llama_server.py` / `memory.py` / `router.py` with the new test files in
place and running only the new classes.

| Item | Class | Fails on `3656531` | Passes on fix |
|---|---|---|---|
| 1 stderr flood | `TestStderrIsDrained` | 2 | 2 |
| 2 `load()` never blocks | `TestLoadTimeoutNeverBlocks` | 3 | 3 |
| 3 unknown != confirmed | `TestUnknownIsNotConfirmed` | 2 (+1 dispatch) | 3 |
| 4 readiness confirms model | `TestReadinessConfirmsTheServedModel` | 3 | 3 |
| 5 history is session-scoped | `TestHistoryIsSessionScoped` | 6 | 6 |

Total: 16 failed before, 16 pass after.

What changed, in one line each:

1. `stderr=PIPE` is now drained into an 8 KB tail by a daemon thread started
   immediately after `Popen`, so a child writing 1 MB cannot block in `write(2)`.
2. `_startup_failure_detail()` reads the in-memory tail; it never touches the
   live pipe, so `ready_timeout=2` raises in ~2 s instead of hanging.
3. `sleep()`/`wake()` return `False` when `GET /props` cannot confirm the state.
   `None` (cannot tell) is not success.
4. `ready_for()` compares the model named by `/props` against the requested
   path; a healthy port serving the wrong weights is not ready.
5. `conversations.conversation_id` (default `'default'`, `ALTER TABLE` for
   existing DBs) plus a `conversation_id` property on the router, passed at both
   history read sites. A new conversation no longer inherits old turns.

## 9. The suite OOM, found

After `52d0656` the full local suite began dying with exit `-9` (SIGKILL) at
72%, immediately after `tests/test_meta_orchestrator.py`, at a peak RSS of
3751 MB on a 3.9 GB box. Pristine main (`/tmp/m5`, `351d419`) ran the same suite
in **150.92 s** at **218 MB**, so the growth was branch-local.

It was not that file. Every one of the 346 test files passed alone. The growth
was a survivor: a leak in one file that kept running while later files ran,
so the file where the process died named nothing.

Bisecting by file set (each run in a fresh process, `resource.RUSAGE_CHILDREN`):

| Set | Peak RSS |
|---|---|
| all 346 files, pristine main | 218 MB |
| all 346 files, branch | **3751 MB, exit -9** |
| `tests/test_*.py` top-level only | **3752 MB, exit -9** |
| first 8 of the 15-file window | 77 MB |
| the 15-file window (files 9--15) | 1993 MB |
| `test_llama_server.py` + `test_main_brain.py` | 1053 MB |
| `test_llama_lifecycle_truthfulness.py` + `test_main_brain.py` | 68 MB |
| `test_llama_l0_telemetry.py` + `test_main_brain.py` | 68 MB |
| the single acceptance test + `test_main_brain.py` | 812 MB |

Neither file was large on its own: `test_llama_server.py` 166 MB,
`test_main_brain.py` 67 MB. Pristine main ran the same pair at **68 MB**.

The cause is the item-1 fix itself:

```python
while True:
    chunk = stream.read(4096)
    if not chunk:
        break
    sink.extend(chunk)
```

Correct for a real pipe, where `read(4096)` returns `b""` at EOF. But
`if not chunk` is only the *end* of the stream when the stream can end. A
`MagicMock` standing in for a stream returns a fresh truthy object forever, so
the loop never reached the break. Because the thread is a daemon and nothing
ever joins it, it outlived its test -- and every iteration was retained in the
mock's own call log.

Measured directly, in one process, from that shape:

```
t+1s rss=152 MB  call_count=17313
t+2s rss=284 MB  call_count=35053
t+3s rss=437 MB  call_count=55506
t+4s rss=582 MB  call_count=74995
t+5s rss=707 MB  call_count=91893
```

91,893 reads and 707 MB in five seconds, on a thread that never exits. In the
suite, `test_llama_server.py`'s acceptance test starts it; it then reads
throughout `test_main_brain.py` and every file after it. That is the 3.75 GB.

This is my own regression from item 1 and I am reporting it as such. It did not
show up when I ran the item-1 tests in isolation, because the failing shape
needs a doubled stream *and* a later file for the survivor to grow through.

### The fix (`d0b7c04`)

Three changes to `llama_server.py`:

* a non-`bytes` chunk ends the drain -- it cannot be drained meaningfully, and
  for a mock appending it retains the object;
* the loop is bounded by `_STDERR_MAX_READS = 16384` (16x the 64 KB pipe
  capacity), so a stream that never reports EOF cannot spin forever;
* `unload()` sets the drain's done event and joins the thread (1 s), so a dead
  server's stream is not held open by its own reader.

After the fix: the pair is **68 MB**, matching main, and the full suite is

```
5387 passed, 11 skipped, 1 xfailed, 2 subtests passed in 155.85s
```

at **218 MB** peak, exit **0** -- against 3751 MB/OOM before, and main's
218 MB / 150.92 s.

### Regression tests

`TestStderrDrainTerminates`, four tests in
`tests/test_llama_lifecycle_truthfulness.py`. Run against `e63013a`'s
`llama_server.py` with the new tests in place:

```
FAILED ...::TestStderrDrainTerminates::test_a_stream_that_never_reports_eof_stops_the_drain
FAILED ...::TestStderrDrainTerminates::test_a_mock_stream_does_not_pile_up_call_records
FAILED ...::TestStderrDrainTerminates::test_unload_stops_the_drain_of_a_live_stream
```

Three fail, all four pass after. The fourth (`test_a_real_bytes_stream_is_still_drained`)
passes both ways by design: it guards that the bound did not silently disable
the drain, which is the failure mode a careless fix would introduce.

## 10. Gate status at `d0b7c04`

Every command below was run from `macubuntu/features/celina/` unless the path
says otherwise, with `/tmp/a4` (Python 3.11.2) on `PATH`.

| Gate | Exit | Note |
|---|---|---|
| `mypy --strict --follow-imports=skip celina_pkg/llama_server.py` | **0** | the file I changed |
| `mypy celina_pkg/llama_server.py` | **0** | |
| `python -m bandit -ll -q -r celina_pkg/llama_server.py` | **0** | |
| `python -m bandit -ll -q -r ../../tests/test_llama_lifecycle_truthfulness.py` | **0** | |
| `ruff format --check celina_pkg/llama_server.py` | **0** | |
| `ruff format --check ../../tests/test_llama_lifecycle_truthfulness.py` | **0** | |
| `python ../../ops/bin/check_tool_pins_sync.py` | **0** | `tool_pins_sync: OK` |
| `python ../../tools/manifest_integrity.py` | **0** | `Manifest integrity: OK` |
| full suite, cwd `macubuntu/` | **0** | `5387 passed, 11 skipped, 1 xfailed in 155.85s` |

Two gates are **not** green, and both are pre-existing on main:

* `ruff check` with the repo's `select = ["ALL"]` reports 7994 findings on this
  branch and **7980 on pristine main** -- it is not clean anywhere. The
  difference is my file: 38 findings against main's 28, all in rule classes
  already present in main's copy of the same file (S310, PLR2004, PTH119, EM101,
  EM102). The two new S310 are the `/props` reads added for item 4; each already
  carries a `# nosec B310` comment and bandit passes. This gate has never been
  a pass/fail gate in this repo -- `scripts/verify_all.sh` Gate 5 runs
  `--select S,B,ASYNC` against `CRITICAL_MODULES` with a baseline ratchet.
* `mypy --strict` on `celina_pkg/tools/__init__.py` fails with **33 errors**
  (`Returning Any from function declared to return "str | None"`). That file is
  in CI's critical-module list; `llama_server.py` is not. Main's own CI run on
  `351d419` fails this same step.

**Consequence for CI:** `macubuntu test suite` is gated behind
`lint-and-security-tests` in the workflow, so on `d0b7c04` it was **skipped**,
not run and not failed. The separate `Baseline Test Suite (Python 3.12 Non-Root)`
job passed on `d0b7c04`. I cannot claim the macubuntu suite job is green; I can
only say it did not run because of the pre-existing mypy breakage.

The earlier `macubuntu test suite` failure at `e63013a` (48m1s) was
`The hosted runner lost communication with the server` -- the same memory
exhaustion, on CI's smaller runner. That commit still had the unbounded drain.

## 11. Still not verified

* llama `/sleep` and `/wake` against a real binary -- no llama-server here.
* KV-cache retention across an idle sleep.
* Anything requiring Python 3.12.
* The four order-dependent tests noted in section 7.
* Whether CI's `macubuntu test suite` passes once the pre-existing mypy failure
  is fixed -- it has not been allowed to run.
