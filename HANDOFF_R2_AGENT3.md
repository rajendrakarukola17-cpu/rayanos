# HANDOFF — Agent 3 (Security Core & Approval Broker)

**Branch:** `arena/aec2c88e-rayanos`
**Baseline:** `main` @ `f8c724b` (see "Baseline moved" below)
**Phase:** 1 (design) + revision — **complete, STOPPED for review.**
D1–D5 answered by the owner; D6 open and blocking.
**Status:** No behaviour change shipped. Design + audit + reproduced findings only.

---

## Baseline

Brief baseline `main` @ `792feb9`; `main` has since advanced to `f8c724b` (merge
of PR #117, first parent `792feb9`). Every finding was reproduced against
`f8c724b`, which is a superset of the baseline.

An earlier revision of this handoff claimed `main` had been "rebuilt as an orphan
commit" and `792feb9` "garbage collected". **Both were wrong** — see the
correction section below.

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
| A3-05 | `visual_intelligence.py:53` runs `gnome-screenshot` with no `timeout=` | **REPRODUCED (P2)** | caller wedges if the screenshot never returns |
| AUDIT | SSRF/DNS rebinding | **NO FINDING** | `connectors/base.py:502` → `net_policy.safe_request` |
| AUDIT | Sandbox fail-open | **NO FINDING** | both bwrap and unsandboxed paths gate on `verify_and_consume`; bwrap uses `--clearenv` |
| AUDIT | Symlink / TOCTOU (approval path) | **NO FINDING** | `approval_audit.py:55,100` — `O_NOFOLLOW`, symlink reject |
| AUDIT | Secrets in logs | **NO FINDING in owned files** | grep → 0 hits |
| AUDIT | D-Bus / polkit scope | **NO FINDING** | one action, `auth_admin`, scoped to one helper path |
| AUDIT | Subprocess missing timeouts | **REPRODUCED (P2)** | `visual_intelligence.py:53` only — A3-05. See below on `Popen`. |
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

**A3-05 — missing subprocess timeout** (`tools/visual_intelligence.py:53`):

```python
subprocess.run(["gnome-screenshot", "--file", str(dst)],
               check=False, capture_output=True)      # no timeout=
```

A desktop that never returns from the screenshot (busy compositor, blocking
permission prompt) wedges the calling task, and the `RuntimeError` on the next
line is never reached. **This is the only missing-timeout defect I report.**

**Deliberately not reported as a missing timeout:** `tools/__init__.py:318`
(`launch_detached`'s `subprocess.Popen`). A bare `Popen` is not awaited, so there
is no bound to exceed and `subprocess.run(timeout=)` has no `Popen` equivalent.
The real open question there is **process lifetime**, not timeout: with
`start_new_session=True` and `DEVNULL` streams nothing reaps the child and
nothing bounds its lifetime. Recorded as an open question, with no reproduction
claimed — and it is currently unreachable anyway, since `launch_detached`
returns `False` before the `Popen` unless a broker executor exists, and
`_broker_owned_system_executor_available()` is `False`.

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

## Owner decisions — ANSWERED (and D6 is new)

| ID | Decision |
| --- | --- |
| **D1** | **(b)** — do not edit `approval.py` or any hash manifest. Client built behind a default-off setting; `approval_broker_available()` stays `False`. |
| **D2** | **Yes** — A3-01 + A3-03 + the screenshot timeout, in a **separate PR from `main`**, with fail-before/pass-after tests and every caller re-checked. Not on this branch. |
| **D3** | **No caching** of the handshake. |
| **D4** | `health` is **liveness only**, never enables approval. |
| **D5** | **Yes** — checklist written: `macubuntu/GATE47_AGENT3_HOST_VERIFICATION.md`. |
| **D6** | **OPEN — blocking.** Authorize a dedicated `celina-approval` system user (and ideally a separately confined UI)? Without it the isolation claim cannot be made and same-UID forgery stays open. |

### D5 deliverable

`macubuntu/GATE47_AGENT3_HOST_VERIFICATION.md` — 10 sections for the owner to run
on a target host. Load-bearing items are §1.3 and §1.6 (the assistant must not be
able to read the UI secret or connect to the UI channel) and §8 (two negative
controls that must fail, to prove the harness can actually go red). Verdict is
**INCOMPLETE** unless every step ran; absence of a completed checklist means
sensitive actions stay disabled.

---

## Correction — the "rebuilt main" claim was wrong

An earlier revision of this handoff said `main` had been "rebuilt as an orphan
commit" and that `792feb9` was "garbage collected" because
`git cat-file -t 792feb9` failed. **Both false.**

The sandbox checkout is a **shallow clone**
(`git rev-parse --is-shallow-repository` → `true`), so older commits were never
downloaded. `cat-file` failing and `git rev-list --count origin/main` returning
`1` were shallowness artifacts, not evidence of a history rewrite. After
`git fetch --depth=50 origin main`:

```
$ git log -3 --format='%h %p %s' origin/main
f8c724b 792feb9 0af20dd Merge pull request #117 from .../arena/024b1175-rayanos
792feb9 15f02e4 5309bf3 Merge pull request #120 from .../arena/f1b18ffe-rayanos

$ git rev-list --count origin/main
354
```

`f8c724b`'s first parent is `792feb9`, one intact history. The claim is removed
from the design doc, this handoff, and PR #125's description. The findings are
unaffected — they were reproduced against `f8c724b`, a superset of the baseline.

## Correction — A3-05 narrowed

Only **`visual_intelligence.py:53`** (`gnome-screenshot`, no `timeout=`) is
reported as a missing-timeout defect. `tools/__init__.py:318` (`Popen`) is
**not** a missing timeout — a bare `Popen` is never awaited, so there is no bound
to exceed. It is recorded separately as a **process-lifetime** question (nothing
reaps a `start_new_session=True` child), with no reproduction claimed, and it is
unreachable today because `launch_detached` returns `False` before the `Popen`.

## Revision — separate broker identity (peer UID is not isolation)

Owner's correction, applied. Design §1A is rewritten around identities, not UIDs.

Measured in code:

| Fact | Evidence |
| --- | --- |
| Both channels authenticate by UID comparison only | `approval_broker_daemon.py:229,268` → `:233,272` |
| Command channel has **no per-message authentication** | `:384-387` |
| Client **never** authenticates the broker | `approval_transport.py:4,177` |
| Broker defaults to the caller's own uid | `:191` — makes the check vacuous |
| Sockets bind at **0600** with `st_uid == os.getuid()` | `:134,140` |

That last row is the design constraint most people miss: **a broker on a
separate uid cannot be reached by the session user at 0600**, so separating the
identity requires a deliberate channel redesign, not just `User=` in the unit.

Target design: three identities (`session`, `celina-ui`, `celina-approval`); a
`0750` `/run` directory with `cmd.sock` at `0660` for the assistant and `ui.sock`
delivered to the UI by launcher-created **socketpair** (no filesystem name the
assistant can reach); per-boot client token so SO_PEERCRED alone is not enough;
broker→client **challenge–response** so a decoy broker cannot answer; and
`lstat` + owner/mode checks before connecting.

Stated limits: a `celina-ui` process can forge consent (it is the trusted party);
a process that can ptrace the assistant can *request* but still cannot approve; a
root attacker is outside every boundary; the broker's own confinement remains
deployment work.

**D6 (dedicated system uid) is now a prerequisite**, not a nice-to-have. Without
it, checks (1)–(3) collapse back into the UID comparison this revision rejects.

## Test coverage honesty (recounted, corrects an earlier error)

I previously reported "29 marks / 521 tests" — **that was wrong**. Recounted with
pytest collection:

```
$ cd macubuntu && pytest tests/ -q --collect-only                     → 5331 tests collected
$ pytest tests/ -q --collect-only -m fail_closed_boundary             → 114/5331 (5217 deselected)
$ pytest tests/ -q --collect-only -m "not fail_closed_boundary"       → 5217/5331 (114 deselected)
```

**5217 of 5331 (97.9%) run with `approval._trusted_issuer_available` stubbed to
`True`** by the `autouse` fixture at `tests/conftest.py:62-84` (it also patches
`_trusted_mcp_broker_available` and twelve `_BROKER_EXECUTOR_SEAMS`). Only the
**114** tests marked `fail_closed_boundary` exercise the real seam. The two
selections sum to 5331.

## D2 delivered — PR #126 (separate branch, separate PR)

A3-01, A3-03, A3-05 are **fixed** on branch
`agent3/a3-01-03-05-env-and-timeouts` (from `main` @ `f8c724b`), PR **#126**,
**not merged**. This design branch remains design-only.

| ID | Fix | Evidence |
| --- | --- | --- |
| A3-01 | `run_capture` children get `landlock_policy.scrubbed_child_env(extra={WAYLAND_DISPLAY})` | before: `5 failed` incl. `AssertionError: AWS_SECRET_ACCESS_KEY leaked`; after: `10 passed` |
| A3-03 | both streams returned; stdout-only output byte-identical | before/after compared on `uptime`, `free`, `ps`, `echo` |
| A3-05 | `_capture_via_gnome_screenshot()` with a 10 s bound | expiry raises `RuntimeError`, not `TimeoutExpired` |

Caller audit (done first, as required): ten `run_capture` sites. Only `wl-paste`
needed anything beyond the shared helper — `WAYLAND_DISPLAY`, proven by a stub
that exits 1 without it. `DBUS_SESSION_BUS_ADDRESS`, `DISPLAY`, `XAUTHORITY`
are **not** granted: no caller uses them.

`landlock_policy.py` (protected) was **not** edited; the extra var goes through
the existing `scrubbed_child_env(extra=...)` parameter.

Manifest: `landlock_policy` inbound `1 → 2` (tools now imports it), generator
output, counts unchanged, boundary violations 0.

Gates on #126: ruff check exit 0, ruff format exit 0, bandit exit 0, new tests
10 passed, full suite `8 failed, 5321 passed` — the **same 8** pre-existing
failures, diffed by test id, zero new. `verify_layer.sh` exit 0.

Mutation-checked: removing `env=` → 2 fail; reverting to `stdout or stderr` → 2
fail; removing the screenshot timeout → 1 fail.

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
