# Handoff: Agent 3 — Gear 0.5 Fast Worker + Voice Senses (Path B)

Branch: `arena/b85b7aac-rayanos`, rebased onto `main` (`38f0b9a`, after PR #96).
Two commits: the Gear 0.5 work, then a one-line CI dependency fix.

## Voice pipeline status: MOCK-ONLY IN SANDBOX

This is the headline fact and it is not a caveat to be skimmed.

On the machine this was built on, **every voice code path runs on
`MockASRBackend` / `MockTTSBackend`**. No real audio was ever produced by a
model, and no transcript ever came from SenseVoice. The reasons are hard
constraints of the build environment, not unfinished work:

| Constraint | Evidence |
|---|---|
| Hugging Face unreachable | `curl -o /dev/null -w "%{http_code}" https://huggingface.co` → `000`; same for `hf-mirror.com` |
| Model files absent, unobtainable | `ls models/` contains only `README.md` |
| `onnxruntime` not installed | `python -c "import onnxruntime"` → `ModuleNotFoundError` |
| `git-lfs` not installed | `which git-lfs` → not found; `git config --get filter.lfs.clean` → unset |

What *is* done: the interfaces, the selection rule, the emotion bridge and the
real backends are all written and tested. What is *not* done: running any of it
against a real model. **Agent 4 must not assume real audio works.**

### What is verified here, and how

The mock is not a stub returning `b""`. It synthesises a real 16 kHz mono
16-bit WAV whose pitch encodes the emotion tag, which makes the contract
testable end to end:

```
<|HAPPY|>    -> <happy>    last_call=('reply', '<happy>')   pitch=587Hz
<|ANGRY|>    -> <neutral>  last_call=('reply', '<neutral>') pitch=440Hz
<|SAD|>      -> <happy>    last_call=('reply', '<happy>')   pitch=587Hz
<|NEUTRAL|>  -> <neutral>  last_call=('reply', '<neutral>') pitch=440Hz
```

(reproduced with `CELINA_MOCK_VOICE=1`; pitch is the FFT peak from
`voice_backends.dominant_frequency`).

### Exact command a networked host runs to activate the real path

```bash
# 1. Install git-lfs, then populate the models (fetches + verifies all ten).
sudo apt install git-lfs      # or: brew install git-lfs
./populate_models.sh          # == python3 -m celina_pkg.download_models --all --verify-sha

# 2. Confirm the files landed (sizes from models/README.md).
ls -lh models/sensevoice-small-q8_0.gguf models/svara-tts-v1.gguf

# 3. Confirm the factory picks them up with no code change.
PYTHONPATH=macubuntu/features/celina python3 -c \
  "from celina_pkg import voice_backends as vb; print(vb.select_backends().summary())"
# Expect: asr='sensevoice', tts='svara', both reasons 'model or binary present'

# 4. Run the real-path tests that were skipped here.
export CELINA_VOICE_REAL=1
cd macubuntu && PYTHONPATH=features/celina pytest tests/test_voice_real.py -v
```

**Step 1 will fail for five of the six new models.** See "Unverified URLs".

## Interface Agent 4 codes against

```python
Response(text, resolved_at, emotion=None, error=None, metadata={})
```

| resolved_at | meaning |
|---|---|
| `L0.5` | a Gear 0.5 worker answered |
| `L3_failed` | no worker could serve it; `error == "model_unavailable"` |

The failure shape is a hard contract, asserted by
`test_failure_never_carries_invented_text`:

```python
Response(text="", resolved_at="L3_failed", error="model_unavailable",
         metadata={"reason": "<machine-readable cause>"})
```

`execute_short()` never invents an answer. If the worker crashes, returns
blank, emits unparseable JSON, or selects a tool that does not exist, the
result is the empty failure above — never a plausible-looking sentence.

### Functions

| Function | Purpose |
|---|---|
| `gear05.execute_short(user_input, route_result)` | Serve one short task |
| `gear05.cleanup(text)` | Whitespace/punctuation normalisation; every output passes through it |
| `gear05.retry_reasoning(user_input, context=None)` | Second attempt on LFM2.5-1.2B-Thinking, `keep_alive=0` |
| `gear05.backend_status()` | `{role: "present"/"absent"}` for the four workers |
| `voice_backends.get_asr_backend()` | Hearing backend |
| `voice_backends.get_tts_backend()` | Speaking backend |
| `voice_backends.select_backends()` | Full decision + reason, no side effects |
| `voice.transcribe_with_emotion(bytes)` | `{text, language, emotion, events}`; records the emotion |
| `voice.infer_emotion_tag(emotion)` | SenseVoice token → Svara prosody tag |
| `router.execute_gear05(user_input, route_result)` | Probe + telemetry; **does not dispatch** |

### Escalation is NOT implemented

The seam exists, verbatim and greppable, in both `gear05.py` and `router.py`:

```python
# Agent 4 will handle escalation here
```

`execute_short()` returns a `Response` and stops. The router's Agent 3 block
stores nothing and changes no routing behaviour — it exposes
`execute_gear05()` as a probe. Wiring Gear 0.5 into `_run_inner` would alter
routing in a commit with no end-to-end coverage of that behaviour, which is
exactly the "ship behind a green check" the charter forbids.

## Backend selection is model-file-driven, not code-driven

`get_asr_backend()` / `get_tts_backend()` resolve in this order:

1. `CELINA_MOCK_VOICE=1` → mock. Only the exact value `1` counts; `0` and `""`
   do not (`test_only_the_value_1_counts`).
2. An executable at `macubuntu/ops/bin/llama-funasr-sensevoice` (ASR) or
   `macubuntu/ops/bin/svara-tts` (TTS) → real backend.
3. A model file **plus** `onnxruntime` → real backend.
4. Otherwise → mock, and the reason names the exact missing path.

Case 3 is deliberate: a model file with no runtime to execute it is not a
working backend, and handing back a "real" backend that then raises on first
`transcribe()` would fail at the worst possible moment. The factory refuses up
front so the mock is selected instead.

Dropping the two files into `models/` therefore activates the real path with
**no code change**.

## Emotion bridge

SenseVoice emits `<|ANGRY|>`; Svara accepts `<anger>`. Forwarding one as the
other silently fails, so `voice.infer_emotion_tag()` translates — as *policy*,
not a rename:

| SenseVoice | TTS tag | Why |
|---|---|---|
| `<|ANGRY|>` | `<neutral>` | de-escalate; do not snap back at an angry user |
| `<|SAD|>` | `<happy>` | warmth lifts the reply; mirroring distress is bad behaviour |
| `<|HAPPY|>` | `<happy>` | match the energy |
| `<|NEUTRAL|>` | `<neutral>` | unchanged |
| anything else / `None` | `<neutral>` | an unlabelled utterance gets no invented tone |

`transcribe_with_emotion()` stores the emotion in module state
(`_LAST_USER_EMOTION`), and `speak_text()` reads it when the caller passes no
`emotion_tag`. That makes empathy automatic instead of something every call
site must remember. `reset_user_emotion()` clears it between conversations.

## Gear 0.5 workers

| File | Role | Serves | Notes |
|---|---|---|---|
| `qwen3.5-0.8b-q5_k_m.gguf` | general | `short_gen`, `extract`, `translate_short` | ~650 MB, always hot |
| `botpsy-0.8b-q4_k_m.gguf` | tools | `single_tool` | ~530 MB |
| `smollm2-135m-q4_k_m.gguf` | cleanup | `short_gen` | ~101 MB, fallback |
| `lfm2.5-1.2b-thinking-q4_k_m.gguf` | reasoning | none | ~1 GB, `keep_alive=0`, on-demand only |

`shapes` set for the reasoning worker is empty on purpose: it must never be
auto-selected, or ordinary short tasks would pay a ~1 GB load. Asserted by
`test_reasoning_worker_never_auto_selected`.

### Gating

Confidence threshold is **0.80**. A route below it is refused rather than
answered by a wrong fast model, because a confident-but-wrong short answer is
worse than an honest escalation.

## Test results — exact commands and output

### Full client suite (the real gate)

```
$ cd macubuntu && PATH="/tmp/v2/bin:$PATH" PYTHONPATH=features/celina \
  python -m pytest -W ignore tests/ -q --tb=no -o addopts="" -p no:cacheprovider
4498 passed, 10 skipped, 2 subtests passed in 125.91s (0:02:05)
```

**Zero failures, and CI agrees.** GitHub Actions on this branch:

```
baseline                        pass   1m33s
install / rollback / health     pass   1m00s
macubuntu test suite            pass   3m43s
```

`baseline` had been red on **every** branch since `bb23ced`, for a reason that
had nothing to do with any test — see "CI fix" below.

The `47 environment failures` quoted in `HANDOFF_AGENT2.md` did **not**
reproduce here; that figure describes a venv missing `pyyaml`/`PyGObject`. With
`pyyaml` present the suite is green. Recording the discrepancy rather than
restating the old number as fact.

### CI fix: the `baseline` job never reached the tests

`baseline.yml` installs both requirement files in one command:

```bash
pip install -r macubuntu/features/celina/requirements.txt \
            -r macubuntu/requirements-dev.txt
```

They pinned different versions of the same package —
`jsonschema==4.26.0` (runtime) vs `jsonschema==4.25.1` (dev) — so pip failed
before a single test ran:

```
ERROR: Cannot install jsonschema==4.25.1 and jsonschema==4.26.0
because these package versions have conflicting dependencies.
ERROR: ResolutionImpossible
```

The job failed at "Install dependencies"; steps 5–7 were skipped, so the
Baseline CSV was never produced. That is a **pre-existing defect on `main`**
(`bb23ced` carries both pins), not a regression from this work.

Aligned the dev pin to the **runtime** version, 4.26.0, not the other way:
`jsonschema` is imported eagerly by `router.py` → `gear0_5_micro`, and
`requirements.txt` documents 4.26.0 as required for `validate_configs.py`.
Verified by resolving both files together for cp312 (`pip download
--python-version 3.12 ... -r ... -r ...` → `Successfully downloaded`).

**Still broken on `main`:** `requirements-dev.txt` there is unchanged
(`4.25.1`), so `main`'s `baseline` job will keep failing until this lands.

### New tests: 8 files, 149 tests, all passing

```
$ cd macubuntu && PYTHONPATH=features/celina python -m pytest -q -o addopts="" \
  tests/test_gear05_short.py tests/test_gear05_tool.py tests/test_gear05_json_mode.py \
  tests/test_sensevoice_mock.py tests/test_svara_mock.py tests/test_emotion_roundtrip.py \
  tests/test_voice_backend_select.py tests/test_voice_real.py
149 passed, 5 skipped
```

The 5 skips are `test_voice_real.py`, gated on `CELINA_VOICE_REAL=1`.

### Lint and security, matching the CI selectors

```
$ cd macubuntu/features/celina
$ ruff check --select F,E9,B celina_pkg/ tools/ ../../tools/
All checks passed!
$ ruff format --check celina_pkg/ tools/
266 files already formatted
$ bandit -r celina_pkg/ -ll -q          # issue count
0
$ mypy --strict --follow-imports=skip celina_pkg/gear05.py celina_pkg/voice_backends.py
Success: no issues found in 2 source files
```

### Mutation testing — the tests can actually fail

A green suite proves nothing until you break the code. Three independent
mutations, each restored byte-identically (`diff -q` clean, no `MUTATED`
strings left):

| Mutation | Result |
|---|---|
| `cleanup()` comma-spacing rule removed | `2 failed` — `test_normalization_rules[x ;y-x; y]`, gate case |
| `<\|SAD\|>` mapped to `<sad>` (mirror, not lift) | `3 failed` — policy map + `test_sad_user_is_not_answered_sadly` + roundtrip |
| Failure `Response` returns invented text | `6 failed` — incl. `test_failure_never_carries_invented_text` |

## Honest gaps

1. **No real audio has ever flowed through this.** Every claim above is about
   the contract, verified on mocks. Model *quality* — whether Qwen3.5-0.8B
   routes a tool call correctly, whether SenseVoice's emotion labels are
   accurate on Telugu — is completely unmeasured. Do not quote any quality
   figure for Gear 0.5.

2. **Unverified URLs — 5 of the 6 new manifest entries.** Hugging Face was
   unreachable (`000`), so no repo could be opened and no hash computed. Each
   is marked `# UNVERIFIED` in `download_models.MANIFEST` and listed in
   `UNVERIFIED_FILENAMES`, which `test_unverified_entries_are_flagged`
   enforces. `./populate_models.sh` will report failures for all five:

   | Manifest filename | Repo (UNVERIFIED) |
   |---|---|
   | `qwen3.5-0.8b-q5_k_m.gguf` | `unsloth/Qwen3.5-0.8B-GGUF` |
   | `botpsy-0.8b-q4_k_m.gguf` | `botpsy/BotPsy-0.8B-GGUF` |
   | `lfm2.5-1.2b-thinking-q4_k_m.gguf` | `LiquidAI/LFM2.5-1.2B-Thinking-GGUF` |
   | `sensevoice-small-q8_0.gguf` | `lovemefan/SenseVoice-gguf` |
   | `svara-tts-v1.gguf` | `svara/svara-tts-v1-gguf` |

   Only `smollm2-135m-q4_k_m.gguf` (`bartowski/SmolLM2-135M-Instruct-GGUF`)
   points at a repo name I am confident exists; its exact filename inside that
   repo is still unconfirmed. **Every one of these must be verified on a
   networked host and pinned to a real SHA-256 before any of it is trusted.**

3. **Two binaries do not exist yet.** `RealSenseVoiceBackend` and
   `RealSvaraBackend` prefer `macubuntu/ops/bin/llama-funasr-sensevoice` and
   `macubuntu/ops/bin/svara-tts`. Neither is written — building them is a
   separate work package (they need the real model to develop against). The
   ONNX paths are deliberately unimplemented and raise `ModelNotAvailable` with
   a message saying why: SenseVoice's 80-dim fbank front-end and Svara's
   vocoder contract were not guessable without the models, and guessing would
   produce plausible-looking output from garbage. **A wrong transcription is
   worse than a refusal.**

4. **`download_models.py` is Gear-0-scoped in its messages.** It prints
   `[gear0] ...` and writes `models/SHA256SUMS.gear0` for all ten entries. I
   left both alone: `--all` / `--verify-sha` were off-limits, and renaming the
   sums file would break `--verify-sha` for Agent 2. Cosmetic, but it will read
   oddly in a Gear 0.5 log.

5. **No live router integration.** `execute_gear05()` is a probe. Nothing calls
   it from `_run_inner`. That is intentional (see above), but it means the
   Gear 0.5 path is not exercised by normal conversation yet.

## Files

**Created (11):**
`celina_pkg/gear05.py` (478 lines), `celina_pkg/voice_backends.py` (560),
`tests/fixtures/asr_{happy,angry,neutral,telugu}.json`,
`tests/test_gear05_{short,tool,json_mode}.py`,
`tests/test_{sensevoice_mock,svara_mock,emotion_roundtrip,voice_backend_select,voice_real}.py`,
`HANDOFF_AGENT3.md`.

**Modified (5):**
- `celina_pkg/voice.py` — emotion policy map, `infer_emotion_tag()`,
  `_LAST_USER_EMOTION` + accessors, `transcribe_with_emotion()`,
  `_try_speak_svara()` / `_play_wav()`, `emotion_tag` parameter on
  `speak_text()`/`_speak_segment()`. ASR/TTS sections only.
- `celina_pkg/router.py` — 101 added lines, **zero deletions**, all inside
  `# === AGENT 3: GEAR 0.5 ===` … `# === END AGENT 3: GEAR 0.5 ===`.
  Verified: `git diff` contains no `-` lines and no additions inside the
  Agent 1 / Agent 2 markers.
- `celina_pkg/download_models.py` — six manifest entries +
  `UNVERIFIED_FILENAMES`. `--all` / `--verify-sha` untouched.
- `models/README.md` — Gear 0.5 + voice section, six filenames.
- `macubuntu/requirements-dev.txt` — the CI dependency fix above.
- `docs/architecture/{modules.manifest.json,CELINA_MODULES.md}` — regenerated
  with the repo's own `tools/classify_modules.py`; both new modules classify
  as `optional`, 0 boundary violations.

### Rebase note

`main` advanced 305 commits while this was in flight; PR #96 landed its own fix
for the same stale `test_unmatched_only_rejected` assertion, plus a
`test_partially_unmatched_only_list_is_rejected` test that mine did not have.
On rebase that was the only conflict. Resolved by taking **main's** version
wholesale and dropping my copy of the fix — theirs asserts the same contract
and covers more. So `tests/test_install_cli_validation.py` is *not* in this
diff, and the local baseline failure it used to represent is now covered by
main.

**Untouched, verified by `git diff --stat`:**
`memory.py`, `tools/__init__.py` (including `TOOL_SCHEMAS`), `island_ui.py`,
`l1_cache.py`, `gear0.py`, `landlock_policy.py`, `approval.py`, `config.py`,
`evidence.py`, `net_policy.py`, `connectors/base.py`, `.gitattributes`,
`populate_models.sh`.

## Acceptance gate

| # | Requirement | Status |
|---|---|---|
| 1 | `pytest tests/` passes incl. Agent 1+2; baseline byte-identical | **PASS** — `4498 passed, 10 skipped, 0 failed`, and CI is green for the first time |
| 2 | `cleanup('  hello  ,   world  ')` → `'hello, world'` | **PASS** |
| 3 | `CELINA_MOCK_VOICE=1`: roundtrip + svara_mock pass; `last_call` proves the tag | **PASS** — `39 passed`; pitch table in "What is verified here" |
| 4 | `populate_models.sh`, `.gitattributes` exist and unchanged | **PASS** — `git diff HEAD` empty for both |
| 5 | No `.gguf`/`.onnx`/`.safetensors` in the diff | **PASS** — 0 files matched |
| 6 | This document has all required sections incl. the MOCK-ONLY line | **PASS** |
| 7 | Commit message exact | **PASS** — `agent3: gear05 fast worker + voice senses (Path B) — gate passed` |

## For Agent 4

Wire escalation at this seam:

```python
# Agent 4 will handle escalation here
```

What you can rely on: `execute_short()` returns a `Response`, and a failure is
always `text=""`, `error="model_unavailable"`, `resolved_at="L3_failed"`, with
a `metadata["reason"]` naming the cause. You do not need to know whether the
audio was real.

What you must not assume: that any of it works against a real model. In this
sandbox Gear 0.5 returns `L3_failed` for *every* request because no worker
model exists. If your escalation logic is only ever exercised here, it will be
exercised exclusively against the failure path.
