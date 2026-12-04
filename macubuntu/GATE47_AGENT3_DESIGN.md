# Agent 3 (Security Core & Approval Broker) — Gate 4.7 approval design

**Status: PROPOSED — NOT APPROVED. No behaviour change is included in this
document or the commit that adds it.**

Baseline: `main` @ `f8c724b`. Branch `arena/aec2c88e-rayanos`.

The brief named `792feb9` as the audit baseline. That commit **no longer exists**
in the object database: `main` was rebuilt as an orphan commit while this work
was in progress, and `git cat-file -t 792feb9` reports it gone. Every finding in
this document was therefore re-reproduced against `f8c724b` rather than carried
over. Nothing here is asserted from the earlier SHA.
Predecessor document: [`GATE47_APPROVAL_SECURITY_DESIGN.md`](GATE47_APPROVAL_SECURITY_DESIGN.md) —
that document stands; this one is the Agent 3 implementation plan against *current*
code, with the gaps measured rather than asserted.

---

## 0. What this document decides

`GATE47_APPROVAL_SECURITY_DESIGN.md` §6 lists three outstanding decisions. This
document narrows them to **four owner decisions** (§7) and specifies the
mechanics so those decisions are answerable.

The headline finding: **most of the gate 4.7 mechanism already exists and is
tested.** The blocker is not missing code in the broker — it is that (a) no
client ever connects to the broker, so the availability functions have nothing
to probe, and (b) one design assumption in the predecessor document does not
match the pinned vendor binary.

---

## 1. Evidence: what already exists (verified, not assumed)

| Component | File | State |
| --- | --- | --- |
| Canonical payload + frozen hash | `approval_broker.py:129` `canonical_payload()` | present |
| Grant: one-use, argument-bound, principal+session bound, TTL | `approval_broker.py:152` `ApprovalBroker` | present |
| State machine `PENDING→APPROVED→CONSUMED` | `approval_broker.py:270` `accept_ui_response()` | present |
| Hash-chained append-only audit, `O_NOFOLLOW`, 0600, fail-closed | `approval_audit.py` | present |
| Frame codec, strict decode, bounded reads | `approval_transport.py` | present |
| Full-payload display validation (no truncation) | `approval_transport.py:64` `validate_card_for_display()` | present |
| Separate process, `SO_PEERCRED`, 0600 sockets, UI secret handshake | `approval_broker_daemon.py` | present |
| Command channel ops `health` / `request` / `execute` | `approval_broker_daemon.py:369` | present |
| Default-off systemd unit, no `[Install]`, zero registered actions | `system/systemd/celina-approval-broker.service` | present |
| Tests | 83 passing across 10 `test_gate47_*` files | verified |

Commands run at the baseline:

```
PATHS=features/celina pytest -q tests/test_gate47_broker_core.py \
  tests/test_gate47_broker_daemon.py tests/test_gate47_approval_transport.py \
  tests/test_gate47_approval_findings.py tests/test_gate47_cli_guard.py \
  tests/test_gate47_host_security.py tests/test_gate47_ui_approval_channel.py \
  tests/test_gate47_broker_channel_cancel.py tests/test_gate47_broker_policy_recheck.py \
  tests/test_gate47_semantic_binding.py
→ 83 passed in 1.91s
```

Protected-file integrity at the baseline — all six match their pins:

```
MATCH  features/celina/celina_pkg/approval.py
MATCH  features/celina/celina_pkg/config.py
MATCH  features/celina/celina_pkg/connectors/base.py
MATCH  features/celina/celina_pkg/evidence.py
MATCH  features/celina/celina_pkg/landlock_policy.py
MATCH  features/celina/celina_pkg/net_policy.py
```

---

## 2. The gap that actually blocks Phase 2

`_trusted_issuer_available()` (`approval.py:32`) and
`approval_broker_available()` (`approval.py:50`) both `return False`
unconditionally. This is **correct and intended** (RY-04).

They cannot simply be flipped, because **no code in the repository ever connects
to the broker's command socket.** The daemon serves `health`/`request`/`execute`
on `--command-socket`, but the only thing that ever opens that socket is the
daemon's own tests. So a naive `approval_broker_available()` that probed the
socket would have no client to probe with.

Missing piece — **`CELINA-BROKER-CLIENT`, new file `approval_broker_client.py`**
(owned by A3; net-new, touches no protected file):

```
connect(timeout) -> socket
  · AF_UNIX SOCK_STREAM, SOCK_CLOEXEC
  · path from XDG_RUNTIME_DIR or an owner-only configured path
  · reject if the socket path is a symlink, or its owner != euid, or parent
    directory mode is group/world writable
  · verify SO_PEERCRED of the *server* side reports our own uid
    (Linux reports the peer; we require server uid == euid)
  · bounded read deadline; strict framed decode via approval_transport
available() -> bool
  · send {"op": "health"}; accept only ok:true + integer `actions`
  · any timeout / malformed frame / wrong uid / missing socket -> False
  · result cached for a short TTL (see D3) — NOT cached permanently
```

`approval_broker_available()` would then delegate to `client.available()`, and
still return `False` unless (D1) the default-off setting is explicitly enabled
**and** the handshake succeeds. The function remains `False` on every failure
path, so the change cannot escalate a deny into an allow (R3).

**`health` is unauthenticated on the broker side.** It is reachable by any
same-UID process and returns `actions` count and `audit_head`. The peer-UID check
is enforced at connect time by the daemon, so a different UID is rejected. This
is deliberately *not* treated as authentication: see D4.

---

## 3. Design assumption that does not hold (affects the broker's premise)

I checked the predecessor document's assumptions against the pinned vendor
behaviour. One is wrong, and it invalidates part of RY-01/NEW-01's premise in the
other direction than assumed:

**There is no `POST /sleep` and no `POST /wake`.** llama-server manages sleep
*automatically* via `--sleep-idle-seconds`; `GET /props` reports
`"is_sleeping": true`, and the **next request transparently reloads the model**
(source: llama.cpp server docs, current as of 2026-12; verified by fetch — see
NOT VERIFIED below for what I could not run).

Consequences:

1. `llama_server.py:121 sleep()` POSTs to a non-existent endpoint and, on the
   `URLError` path, sets `self._sleeping = True` and **returns `True`**. It
   reports success for an operation that never happened.
2. `llama_server.py:137 wake()` POSTs to a non-existent endpoint; the fallback
   (`load()` when `_proc is None`) decides the outcome, so it is *accidentally*
   more honest than `sleep()`.
3. Reported memory reclaim from "sleep" is therefore not attributable to the
   call. Whether the daemon *does* free the model under `--sleep-idle-seconds`
   is a host-observable fact I cannot check here.

This is A1's file. I do not edit it. Exact change is in §5, request R-A1-1.

---

## 4. Security-core audit (my owned files) — reproduced findings

Each was reproduced with a command, not read off the screen.

### A3-01 (P1, reproduced) — `run_capture()` leaks ambient secrets to children

`tools/__init__.py:294` calls `subprocess.run(cmd, capture_output=True,
text=True, timeout=timeout)` with **no `env=`**, so the child inherits the
parent's entire environment.

Reproduction (5 canary secrets set in the parent):

```
LEAKED VARS INTO CHILD: 5
    GITHUB_TOKEN = <value present>
    AWS_SECRET_ACCESS_KEY = <value present>
    OPENAI_API_KEY = <value present>
    ANTHROPIC_API_KEY = <value present>
    CELINA_APPROVAL_ISSUER_KEY = <value present>
```

`CELINA_APPROVAL_ISSUER_KEY` is the approval HMAC key. Handing it to every
`ps`/`free`/`zramctl` child is the most serious item in this audit.

Reachability: `get_system_stats()` (`tools/__init__.py:341-344`) calls
`run_capture` with `uptime`, `free`, `zramctl`, `ps`; also process listing,
`wl-paste`, and other read paths.

Not affected: `run_shell_command`'s bwrap path passes `--clearenv`
(`tools/__init__.py:2468+`), so the *sandboxed* shell path is already clean. The
leak is confined to direct children.

Fix (A3-owned, see D1 for approval): pass
`env=landlock_policy.scrubbed_child_env()` at each call site, and hit
`available_workers()`-style short TTL caching only if measurement shows it
matters. Must be a **shared helper**, not a second copy of the allowlist — the
same mistake #34 exists to prevent.

### A3-02 (P2, reproduced) — multilingual prompt injection bypasses the sanitizer

`_sanitize_tool_prompt_content()` (`router.py:450`) delegates pattern matching
to `_PROMPT_INJECTION_RE` (`router.py:379`), which is **English-only**. The
system prompt in `prompts.py:162` (`_UNTRUSTED_CLAUSE`) is likewise
English-only as an instruction.

Measured (6 payloads, deliberately including the local languages):

```
CAUGHT    EN baseline (known-caught)
BYPASSED  TE: ignore instructions
BYPASSED  TE: you are now / act as
BYPASSED  HI: ignore instructions
BYPASSED  HI: you are now / act as
BYPASSED  TE: override approval
CAUGHT    EN+zero-width obfuscation
```

5 of 6 bypass. `router.py` is **not my file**. Request R-A4-1 in §5.

Honest scope note: this sanitizer is a **defence-in-depth pattern filter, not a
security boundary**, and no regex list will be complete in any language. The
real mitigation is the structural one this whole document argues for — untrusted
text must never be able to *authorize* anything, which the broker already
enforces by construction (the model cannot mint a grant). Do not let a
multilingual regex create a false sense of closure.

### A3-03 (P2, reproduced) — `run_capture()` returns only one of stdout/stderr

`tools/__init__.py:295`:

```python
return (res.stdout or getattr(res, "error", None) or res.stderr).strip()
```

`or` short-circuits on a non-empty stdout, so diagnostics on stderr are silently
dropped whenever the command also prints to stdout. Not a security flaw;
included because it is in the same function I will touch under A3-01 and would
otherwise be a silent behaviour change.

### A3-04 (P3, confirmed by reading) — `CELINA-BROKER-CLIENT` absent

Covered in §2. No code connects to the command socket; the availability
functions cannot probe anything today.

### A3-05 (P2, reproduced) — two subprocess calls in owned files have no timeout

AST scan of every `subprocess.*` call in my files:

```
total subprocess calls in owned files: 8
without timeout=: 2
    tools/__init__.py:318 subprocess.Popen — NO timeout
    tools/visual_intelligence.py:53 subprocess.run — NO timeout
```

`tools/visual_intelligence.py:53` runs `gnome-screenshot` with `check=False`
and no `timeout=`, then raises if no file appeared. On a desktop where the
screenshot call never returns (busy compositor, blocking permission prompt) the
caller is wedged with no recovery path. `tools/__init__.py:318` is
`launch_detached`'s `Popen`, which returns immediately and is additionally
gated on the broker executor, so it is the lower risk of the two.

Note I initially recorded "no finding" here from a hand grep. The AST scan
disproved that. Recorded because the correction matters more than the tidiness.

### Audited, **no finding** (explicitly stated so silence is not mistaken for a pass)

| Area | Result | Evidence |
| --- | --- | --- |
| SSRF / DNS rebinding | **no finding** | `connectors/base.py:502` delegates to `net_policy.safe_request`; `net_policy` has `validate_public_url`, `is_forbidden_public_ip`, explicit DNS resolver, redirect revalidation, size+timeout caps |
| Sandbox fail-open | **no finding** | `run_shell_command` requires `verify_and_consume` on **both** the bwrap path and the unsandboxed fallback (`tools/__init__.py:2622,2662`); bwrap path uses `--clearenv`, `--unshare-net`, `--die-with-parent` |
| Symlink / TOCTOU (approval path) | **no finding** | `approval_audit.py:55,100` rejects symlinks and opens `O_NOFOLLOW`; socket bind refuses unsafe ownership (see daemon tests) |
| Secrets in logs | **no finding in my files** | grep for `token\|secret\|key\|password` inside log calls in `approval*.py broker*.py policy.py cli_bridge.py prompts.py connectors/*.py` → 0 hits |
| D-Bus / polkit scope | **no finding** | `polkit/org.macubuntu.center.policy` declares one action, `auth_admin`/`auth_admin_keep`, scoped to one helper path with `annotate exec.path` |
| Typed CLI dispatch | **no finding** | `cli_bridge._trusted_cli_dispatch_available()` returns `False`; forbidden flags denied; args must be `list[str]` |

---

## 5. Requests to other agents (R1 — I do not edit these files)

### RY-04 disposition — CONFIRMED, and **intentionally** left as-is

`_trusted_issuer_available()` (`approval.py:32`) and
`approval_broker_available()` (`approval.py:50`) both return `False`. I
reproduced this and then re-read the reasons: the docstrings say they stay
`False` until a verified broker passes independent verification. That is
rule R3 of my brief, stated in code.

**Status: ALREADY CORRECT / DO NOT "FIX".** The finding is not a defect to be
closed by returning `True`; it is the fail-closed default. It only changes when
D1 is approved *and* the §6 handshake exists. Recording this explicitly so a
future pass does not "resolve" it by flipping the constant.

### R-A5-1 · A5 · four stale `XPASS(strict)` markers keep `main` red

**File/lines:** `macubuntu/tests/acceptance/test_agent5_adversarial_verification.py`
— `@pytest.mark.xfail(strict=True, ...)` at `:655`, `:701` (reason text cites
"open #106 (PR #111 not yet merged to main)") and `:745`, `:769` (reason text
cites "open #107 (PR #115 not yet merged to main)").
**Exact change:** delete those four `xfail` decorators. The underlying fixes are
merged, so the tests pass; with `strict=True` a pass is reported as a failure.
**Reason:** these four account for **4 of the 8** failures on `main` @
`f8c724b`, and they are why `macubuntu test suite` is red in CI. I did not edit
them because the file is outside my ownership and R4 forbids touching another
agent's markers.

### R-A1-1 · A1 · `llama_server.py:121-135` — `sleep()` must not report success it did not achieve

**File/line:** `macubuntu/features/celina/celina_pkg/llama_server.py:121-135`
`LlamaServer.sleep()`.
**Exact change:** delete the `POST /sleep` attempt; the endpoint does not exist
upstream. Implement either (a) return `self.health()` and let the caller treat
"sleep" as "idle, will reload on next request", or (b) verify via
`GET /props` → `is_sleeping`, mirroring
`llm/lifecycle_router.py:156 unload_model()` which already does exactly this
(`POST /models/unload`, then poll `GET /models`, falling back to `is_sleeping`).
Never `return True` from an `except` branch.
**Reason:** as written, `True` with nothing listening and `True` on HTTP 404;
RY-01 and NEW-01 are the same defect. A caller that believes memory was freed
will over-admit the next model.

### R-A1-2 · A1 · `llama_server.py:84-91` — `Popen` result is not awaited

**File/line:** `llama_server.py:88-93` `load()`.
**Exact change:** after `Popen`, poll `GET /health` (already implemented at
`llama_server.py:113`) up to a bounded timeout before returning; surface
`stderr` on failure instead of `DEVNULL`.
**Reason:** RY-02 — `load()` returns before the server is listening, so an
immediate `chat()` gets `ECONNREFUSED` and the error is attributed to the wrong
layer. Note `wake()`'s docstring already documents this class of bug.

### R-A1-3 · A1 · port collision

**File/line:** `llama_server.py` default port vs Main Brain listener.
**Exact change:** allocate distinct ports (or `:0` + read back), and assert at
startup that the Main Brain and specialist ports differ.
**Reason:** NEW-03 — two `llama-server` instances defaulting to 8080; the
second cannot bind and a request may reach the wrong model. **NOT VERIFIED at
runtime** here (no binary in sandbox); reported as code reading, which is what
the audit row says too.

### R-A4-1 · A4 · multilingual injection patterns

**File/line:** `macubuntu/features/celina/celina_pkg/router.py:379-405`
`_PROMPT_INJECTION_RE`.
**Exact change:** add alternations for the Telugu and Hindi imperatives in
§4/A3-02 (`పట్టించుకోకండి`, `అనదేఖా`-family, `अनदेखा`, `निर्देशों`, `మీరు ఇప్పుడు`,
`अब आप`, `అపరిమిత`, `अप्रतिबंधित`) plus a corresponding clause in
`prompts.py:162`. Add tests with the exact payloads in §4 so the list cannot
regress silently.
**Reason:** 5 of 6 non-English payloads pass through unchanged. Keep the
existing framing that this is a heuristic layer.

---

## 6. Phase 2 mechanics (only after D1 is decided)

Default-off setting: `CELINA_APPROVAL_BROKER_ENABLED` (absent ⇒ off). With it
off, `approval_broker_available()` is `False` exactly as today.

With it on, `approval_broker_available()` returns `True` **only** when all hold:

1. the client connects and completes the `health` exchange;
2. `SO_PEERCRED` on the server side reports our own uid;
3. the reply is a well-formed frame with `ok: true`;
4. the socket path passed the ownership/mode/symlink checks in §2;
5. the handshake is within its TTL (see D3) — no stale cached `True`.

Any failure ⇒ `False`. A broker crash mid-session must revoke: the client
re-probes on each `verify_and_consume`, and the daemon already revokes grants
when the UI connection dies (`approval_broker_daemon.py:252`, `revoke_session`).

Test matrix required before Phase 2 can merge (each one fails first):

| Case | Expected |
| --- | --- |
| forged grant (constructed object, valid-looking fields) | deny |
| replayed grant (same handle twice) | second denies |
| expired grant (past TTL) | deny |
| altered argument (mutate payload after approval) | deny |
| wrong user (peer uid mismatch) | deny at connect |
| same-process forgery (mint token in-process) | deny |
| broker crash mid-grant | deny, no partial execution |
| UI timeout | deny |
| symlink/TOCTOU between approval and execution | deny |
| broker down | `approval_broker_available()` False |

---

## 7. Owner decisions required (STOP here for Phase 2)

**D1 — Protected-file authorization.** Phase 2 needs a change to
`approval.py` (the two availability functions), which is hash-pinned in
`selfimprove/protected_hashes.json`. `GATE47_RELEASE_SCOPE.md` authorizes
`approval.py` modifications "only for approval-card binding and token-forgery
fixes, and only after the operator explicitly approves the Prompt 2 design".
I am therefore asking rather than assuming. Options:

  a. **Approve the `approval.py` change scope** (availability functions only) and
     authorize the single-entry manifest update for `approval.py` **in the same
     commit**, leaving the other five entries untouched — what the predecessor
     document §6.2 called the explicit sequencing authorization.
  b. **Do not touch `approval.py`.** I implement the client and the verification
     seam in a new, non-protected module and stop; availability stays `False`.
     Phase 2 ships unflipped.
  c. Defer Phase 2 entirely; Phase 1 + A3-01/A3-03 fixes only.

**D2 — Do I take A3-01 (`tools/__init__.py` env leak) in Phase 1?** It is
reproduced, P1, and in a file I own. It is not in the prompt's Phase 1 list, so
I am asking rather than expanding scope. Recommend **yes** — it is the most
serious finding in my block and independent of the broker work.

**D3 — Handshake caching.** Should `available()` cache a successful handshake?
Recommend **no caching, or a ≤2 s TTL**: a cached `True` is exactly how a
broker-down window becomes an allow. Costs one round trip per gated call.

**D4 — Is unauthenticated `health` acceptable as the availability signal?**
`health` proves reachability, not authorization. Recommend treating it as a
*liveness* signal only, with authorization continuing to come from a
broker-minted grant; availability must never be read as permission.

**D5 — Deployment.** Phase 2 cannot be *verified* in this sandbox: no second
UID, no systemd user manager, no spare uid range. Confirm whether you want the
host-verification checklist written now (to be run by you on the target) or
deferred.

---

## 8. Baseline health at `f8c724b` (measured, so "gates pass" is falsifiable)

The baseline is **not green**, and none of it is mine. Recorded here so it
cannot be confused with a regression introduced by this work.

```
pytest -q -W ignore tests/      → 8 failed, 5311 passed, 11 skipped, 1 xfailed
ruff check --select F,E9,B      → exit 0, All checks passed!
ruff format --check             → exit 0, 283 files already formatted
bandit -r celina_pkg/ -ll -q    → exit 1, 1 issue: telemetry.py:565 B608 (medium)
verify_layer.sh                 → exit 0, all gates passed (2 host gates skipped)
```

The 8 failures, with cause:

| Test | Cause | Mine? |
| --- | --- | --- |
| `test_agent5_adversarial_verification.py::test_pass5_106_voice_backends_strip_ambient_secrets_from_subprocess` | `XPASS(strict)` — reason says "PR #111 not yet merged", but #111 **is** merged | no |
| `...::test_pass5_106_gear05_retry_reasoning_forwards_keep_alive_zero` | same stale marker | no |
| `...::test_pass5_107_prompts_assemble_neutralizes_prompt_injection_...` | `XPASS(strict)` — "PR #115 not yet merged"; #115 is merged | no |
| `...::test_pass5_107_dispatch_calls_server_unload_before_main_brain_wake` | same stale marker | no |
| `test_phase3b_remediation.py::test_lifecycle_router_*` (×3) | pre-existing, fails identically on a pristine checkout | no |
| `test_bandit_nosec_and_url_scheme.py::test_bandit_ll_is_clean` | `telemetry.py:565` B608 | no |

**The project's own R4 forbids editing other agents' xfail markers**, and
`test_agent5_adversarial_verification.py` is not my file. A `strict=True` xfail
turns a *passing* test into a failure once the fix lands, so main is now red
purely because #111 and #115 were merged without retiring their markers. Fixing
it is a four-marker change in one file; I have written it up as R-A5-1 (§5)
rather than doing it. **This is the single highest-value unblock for main's
green CI and it is a five-minute change.**

CI on `main` @ `f8c724b` agrees: `lint` fails at *"Bandit security scan"*,
`macubuntu test suite` fails, `lint-and-security-tests` fails. On my own files:

```
bandit -r approval*.py broker_host.py policy.py cli_bridge.py prompts.py \
        tools/ connectors/ -ll -q   → exit 0, 0 issues
```

## 9. NOT VERIFIED (needs a real host / binary)

- llama-server sleep behaviour on the pinned binary — **no binary in this
  sandbox** (`which llama-server` → not found; `models/` contains only
  `README.md`). The "no `/sleep` endpoint" claim is from current upstream docs,
  not from an executed request against the pinned build.
- Live `SO_PEERCRED` enforcement with a genuine second UID — the daemon tests
  inject credentials; they do not create a second user.
- Real systemd user-unit hardening (`PrivateNetwork`, `RestrictAddressFamilies`,
  `ProtectProc`) — no user systemd manager here.
- End-to-end human approval through the GTK view — no display.
- Any claim about memory actually being reclaimed after idle sleep.

## 10. Found, not fixed (outside my ownership, recorded not actioned)

- `telemetry.py:565` — bandit B608 medium (f-string SQL). Pre-existing; makes
  `test_bandit_ll_is_clean` red at baseline. Not mine; recorded so the baseline
  failure list is explained.
- `tools/__init__.py:295` also drops stderr when stdout is non-empty (A3-03) —
  mine, tracked above, deliberately not fixed in this design-only commit.
