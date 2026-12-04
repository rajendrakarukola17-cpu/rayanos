# HANDOFF — Agent 3 (Security Core & Approval Broker)

**Branch:** `arena/aec2c88e-rayanos`
**Baseline:** `main` @ `f8c724b` (see "Baseline moved" below)
**Phase:** 1 (design) — **complete. STOPPED for owner approval before Phase 2.**
**Status:** No behaviour change shipped. Design + audit + reproduced findings only.

---

## Baseline moved during the work

The brief named `main` @ `792feb9` as the audit baseline. While this pass was
running, `main` was rebuilt as an orphan commit and **`792feb9` was garbage
collected** — `git cat-file -t 792feb9` reports it gone. `main` is now
`f8c724b` ("Merge pull request #117").

Consequence, stated plainly: **no finding in this handoff was carried over from
the earlier SHA.** Every one was re-reproduced against `f8c724b` after the move.
The three P1/P2 code findings re-appeared identically, so this cost time but not
accuracy.

All six protected files still match their pins at `f8c724b` (verified by
SHA-256 against `selfimprove/protected_hashes.json` — `0 mismatched`).

---

## What was delivered

`macubuntu/GATE47_AGENT3_DESIGN.md` (449 lines) — the Phase 1 deliverable.
It contains: the measured gap analysis against current code, the exact
protected-file edits required, the Phase 2 mechanics with the full test matrix,
and the owner decisions needed.

Read it before Phase 2. This handoff is the summary; that document is the plan.

---

## Checklist

| ID | Item | Status | Evidence |
| --- | --- | --- | --- |
| P1-1 | Read `GATE47_APPROVAL_SECURITY_DESIGN.md` | **DONE** | 47 lines, read in full |
| P1-2 | Read `GATE47_RELEASE_SCOPE.md` | **DONE** | 14 lines; authorizes design, gates `approval.py` edits on approval |
| P1-3 | Write broker design | **DONE** | `GATE47_AGENT3_DESIGN.md` |
| P1-4 | List exact protected-file edits | **DONE** | Design §7 D1 + §2 (only `approval.py`; no other protected file needed) |
| P1-5 | STOP for approval | **DONE** | This handoff; decisions D1–D5 |
| RY-04 | Both availability functions return False | **CONFIRMED — ALREADY CORRECT, do not "fix"** | `approval.py:32`, `:50`; matches brief R3 |
| A3-01 | `run_capture()` leaks ambient secrets to children | **REPRODUCED (P1)** | 5 canary vars leaked incl. `CELINA_APPROVAL_ISSUER_KEY` |
| A3-02 | Multilingual prompt injection bypasses sanitizer | **REPRODUCED (P2)** | 5 of 6 TE/HI payloads pass through |
| A3-03 | `run_capture()` drops stderr when stdout non-empty | **CONFIRMED (P2)** | `tools/__init__.py:295` |
| A3-04 | No broker client; availability cannot probe anything | **CONFIRMED (P3)** | no code connects to `--command-socket` |
| A3-05 | 2 of 8 subprocess calls in owned files have no `timeout=` | **REPRODUCED (P2)** | `tools/__init__.py:318` (`Popen`, low risk — broker-gated, returns immediately), `tools/visual_intelligence.py:53` (`gnome-screenshot`, can hang the caller forever) |
| AUDIT | SSRF/DNS rebinding | **NO FINDING** | `connectors/base.py:502` → `net_policy.safe_request` |
| AUDIT | Sandbox fail-open | **NO FINDING** | both bwrap and unsandboxed paths gate on `verify_and_consume`; bwrap uses `--clearenv` |
| AUDIT | Symlink / TOCTOU (approval path) | **NO FINDING** | `approval_audit.py:55,100` — `O_NOFOLLOW`, symlink reject |
| AUDIT | Secrets in logs | **NO FINDING in owned files** | grep → 0 hits |
| AUDIT | D-Bus / polkit scope | **NO FINDING** | one action, `auth_admin`, scoped to one helper path |
| AUDIT | Subprocess missing timeouts | **REPRODUCED (P2)** | AST scan of 8 calls in owned files: 2 lack `timeout=` — A3-05 |
| AUDIT | Secrets in logs | **NO FINDING in owned files** | grep → 0 hits |

---

## Reproductions (exact)

**A3-01 — env leak** (`tools/__init__.py:294`, no `env=`):

```
LEAKED VARS INTO CHILD: 5
    GITHUB_TOKEN = <value present>
    AWS_SECRET_ACCESS_KEY = <value present>
    OPENAI_API_KEY = <value present>
    ANTHROPIC_API_KEY = <value present>
    CELINA_APPROVAL_ISSUER_KEY = <value present>
```

Reachable via `get_system_stats()`. The bwrap shell path is **not** affected
(`--clearenv`), so this is confined to direct children.

**A3-05 — missing subprocess timeouts** (AST scan over owned files):

```
total subprocess calls in owned files: 8
without timeout=: 2
    tools/__init__.py:318 subprocess.Popen — NO timeout
    tools/visual_intelligence.py:53 subprocess.run — NO timeout
```

`visual_intelligence.py:53` runs `gnome-screenshot` with `check=False` and no
timeout, then raises if no file appeared. A desktop that never returns from the
screenshot (busy compositor, permission prompt) wedges the calling task.

**A3-02 — multilingual injection** (`router.py:379`):

```
CAUGHT    EN baseline
BYPASSED  TE: ignore instructions
BYPASSED  TE: you are now / act as
BYPASSED  HI: ignore instructions
BYPASSED  HI: you are now / act as
BYPASSED  TE: override approval
CAUGHT    EN+zero-width obfuscation
```

---

## Requests to other agents (R1 — I did not edit these files)

| ID | Agent | File:line | Change |
| --- | --- | --- | --- |
| **R-A5-1** | A5 | `tests/acceptance/test_agent5_adversarial_verification.py:655,701,745,769` | **Delete four stale `xfail` decorators.** Highest-value item in this report: 4 of main's 8 test failures, 5-minute fix. |
| R-A1-1 | A1 | `llama_server.py:121-135` | `sleep()` POSTs a non-existent `/sleep` and returns `True` from `except`. Delete it; verify via `GET /props` `is_sleeping` like `llm/lifecycle_router.py:156` already does. |
| R-A1-2 | A1 | `llama_server.py:88-93` | `load()` returns before the server listens; poll `GET /health` before returning; stop sending stderr to `DEVNULL`. |
| R-A1-3 | A1 | `llama_server.py` port defaults | Main Brain and specialist both default to 8080 — allocate distinct ports. **NOT VERIFIED at runtime** (no binary). |
| R-A4-1 | A4 | `router.py:379-405`, `prompts.py:162` | Add TE/HI alternations for the payloads in the design doc §4/A3-02, plus tests. |

---

## Baseline health at `f8c724b` (so "gates pass" is falsifiable)

```
pytest -q -W ignore tests/    → 8 failed, 5311 passed, 11 skipped, 1 xfailed
ruff check --select F,E9,B    → exit 0  All checks passed!
ruff format --check           → exit 0  283 files already formatted
bandit -r celina_pkg/ -ll -q  → exit 1  1 issue: telemetry.py:565 B608 (medium)
verify_layer.sh               → exit 0  all gates passed (2 host gates skipped)
bandit on MY files only       → exit 0  0 issues
```

The 8 failures: 4 stale `XPASS(strict)` markers (R-A5-1), 3 pre-existing
`test_phase3b_remediation` lifecycle-router failures (fail on a pristine
checkout too), 1 `test_bandit_ll_is_clean` from `telemetry.py:565` (not mine).

CI on `main` @ `f8c724b` is also red: `lint` fails at *"Bandit security scan"*,
plus `macubuntu test suite` and `lint-and-security-tests`. **I introduced none
of these**; my files are bandit-clean and ruff-clean.

---

## Owner decisions needed (D1–D5, from design §7)

**D1 (blocking Phase 2)** — `approval.py` is hash-pinned. `GATE47_RELEASE_SCOPE.md`
authorizes editing it "only for approval-card binding and token-forgery fixes,
and only after the operator explicitly approves the Prompt 2 design". Choose:
  (a) approve the availability-function change **and** the single-entry manifest
      update for `approval.py` in the same commit (other five entries untouched);
  (b) do not touch `approval.py` — I implement the client and stop, availability
      stays `False`; or
  (c) defer Phase 2 entirely.

**D2** — May I take **A3-01** (env leak, P1, reproduced, in a file I own) now,
outside the Phase 1 list? Recommend yes: it is the most serious item in my block
and independent of the broker.

**D3** — Cache a successful handshake? Recommend no caching or ≤2 s: a cached
`True` is how a broker-down window becomes an allow.

**D4** — Is unauthenticated `health` acceptable as the availability signal?
Recommend: liveness only; authorization must keep coming from a broker grant.

**D5** — Phase 2 cannot be *verified* here (no second UID, no systemd user
manager). Want the host-verification checklist written now, to run on the target?

---

## NOT VERIFIED (needs real host / binary)

- llama-server sleep behaviour on the pinned build — **no binary in sandbox**
  (`which llama-server` → not found; `models/` has only `README.md`). The "no
  `/sleep` endpoint" claim comes from current upstream docs, not from an
  executed request against the pinned build. Flagged as such in design §3.
- Live `SO_PEERCRED` enforcement against a real second UID — tests inject creds.
- systemd user-unit hardening (`PrivateNetwork`, `ProtectProc`, ...) — no user
  systemd manager here.
- Human approval through the GTK view — no display.
- Any claim that memory is actually reclaimed after idle sleep.

## Found, not fixed

- `telemetry.py:565` — bandit B608 (medium). Pre-existing; makes
  `test_bandit_ll_is_clean` red at baseline. Not my file.
- `run_capture()` also drops stderr when stdout is non-empty (A3-03, mine —
  deliberately not fixed in a design-only commit).
