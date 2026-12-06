# Runbook: NEW-01 / NEW-05 — real llama-server behaviour (Agent 1, Round 2)

Scope: verify on the **real pinned binary** what the code assumes about
`/sleep`, `/wake`, idle sleep and KV-cache eviction. **Nothing in this runbook
has been executed in this session — all results below are NOT VERIFIED until
the owner runs it on the target machine.**

Caveat recorded while writing this: `macubuntu/ops/bin/install_llama_cpp.sh`
clones `ggml-org/llama.cpp` master (`--depth 1`) and installs whatever master
is that day — the repo does **not** pin a commit. Step 0 therefore records the
exact build so NEW-01/NEW-05 results are reproducible; pinning the commit is a
separate release-hygiene item (not changed here).

## 0. Record the binary under test

```bash
command -v llama-server
llama-server --version            # record full output
sha256sum "$(command -v llama-server)"
llama-server --help | grep -E "sleep-idle-seconds|models-memory-margin" || true
```

PASS: version string + sha256 recorded, and both flags are listed in `--help`.
FAIL: either flag missing from `--help` → the repo's `build_command()` flags
are not supported by this build; record and stop (do not improvise flags).

## 1. Start the server exactly as the code starts it

Use the same flags as `LlamaServer.build_command()`
(`macubuntu/features/celina/celina_pkg/llama_server.py`):

```bash
cd ~/rayanos            # repo checkout containing models/
llama-server -m models/qwen3.5-9b-q4_k_m.gguf -c 4096 \
  --host 127.0.0.1 --port 8080 \
  --sleep-idle-seconds 60 --models-memory-margin 256 &
echo $! > /tmp/llama.pid
# wait for readiness the same way load() does:
for i in $(seq 1 120); do
  code=$(curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8080/health)
  [ "$code" = "200" ] && break
  sleep 1
done
echo "health=$code"
```

PASS: `health=200` within 120 s. FAIL: not 200 → record exit code and stderr
tail; do not continue.

## 2. NEW-01 — do `/sleep` and `/wake` exist, and does `/props` report state?

```bash
# (a) endpoint existence
curl -s -o /dev/null -w "POST /sleep -> %{http_code}\n" \
  -X POST http://127.0.0.1:8080/sleep -H 'Content-Type: application/json' -d '{}'
curl -s -o /dev/null -w "POST /wake  -> %{http_code}\n" \
  -X POST http://127.0.0.1:8080/wake  -H 'Content-Type: application/json' -d '{}'

# (b) self-reported state
curl -s http://127.0.0.1:8080/props | python3 -m json.tool | grep -E "is_sleeping|model" || true

# (c) after a real sleep, if (a) returned 2xx:
curl -s http://127.0.0.1:8080/props | python3 -c "import sys,json; print(json.load(sys.stdin).get('is_sleeping'))"
```

PASS (NEW-01 verified): `POST /sleep` and `POST /wake` return 200/204 **and**
`/props` contains `is_sleeping` that flips to `true` after sleep and `false`
after wake. The code path `LlamaServer.sleep()/wake()` (which fails closed when
`/props` cannot confirm) then works as designed.
FAIL (NEW-01 confirmed as real limitation): `/sleep`/`/wake` return 404/405, or
`/props` has no `is_sleeping` → the build has no sleep mode. Expected code
behaviour in that case: `sleep()`/`wake()` return `False` (fail closed),
dispatch falls back to Main Brain / refuses to load the specialist — that is
the designed degradation, record it as the observed baseline.

## 3. NEW-05 — idle sleep and KV-cache loss

```bash
# one completion to load weights + KV cache
curl -s http://127.0.0.1:8080/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"qwen3.5-9b-q4_k_m.gguf","messages":[{"role":"user","content":"Remember the code word BANANA. Reply only OK."}]}' \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['choices'][0]['message']['content'])"

# stay idle past --sleep-idle-seconds 60
sleep 70
curl -s http://127.0.0.1:8080/props | python3 -c "import sys,json; print('is_sleeping after idle:', json.load(sys.stdin).get('is_sleeping'))"

# ask about the code word without re-sending it -> tests whether KV survived
curl -s http://127.0.0.1:8080/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"qwen3.5-9b-q4_k_m.gguf","messages":[{"role":"user","content":"What is the code word? Reply with the word only."}]}' \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['choices'][0]['message']['content'])"
```

PASS: `is_sleeping after idle: True`, and the follow-up either errors/wakes
cleanly (HTTP 200 with an answer, or an explicit wake error) — record which.
FAIL (NEW-05 confirmed): after idle sleep the follow-up answers **without**
remembering BANANA (KV cache was evicted) → record; the router must treat a
post-idle-sleep answer as contextless. Also FAIL if the request hangs > 30 s
with no answer → that is upstream #29689 (request to an idle-slept server);
`LlamaServer.chat()` works around it by checking `/props` and calling
`/wake` first — record whether the workaround fired.

## 4. Cleanup

```bash
kill "$(cat /tmp/llama.pid)" 2>/dev/null
sleep 2
pgrep -x llama-server || echo "no orphan llama-server"
ss -ltn | grep ':8080' || echo "port 8080 released"
```

PASS: no orphan PID, port released.

## What to report back

Paste the outputs of steps 0–4 plus the verdict per step into
`HANDOFF_R2_AGENT1.md` (or a new `EVIDENCE_R2_AGENT1.md`), marking each of
NEW-01 and NEW-05 as VERIFIED-PASS / VERIFIED-FAIL(baseline) / NOT VERIFIED.
Do not mark anything verified from this sandbox — no llama-server binary or
8 GB hardware is available here.
