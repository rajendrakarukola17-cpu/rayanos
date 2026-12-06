# HANDOFF — Agent 3 (Security Core & Approval Broker)

**Branch:** `arena/aec2c88e-rayanos` (design docs)
**Fix branches:** `agent3/a3-01-03-05-env-and-timeouts` (merged), `agent3/w1-w2-wayland-and-stderr` (PR #127, open)
**Baseline:** `main` @ `f8c724b` for the original audit; **current `main` is `351d419`**
**Phase:** 1 (design) + revision — **complete, STOPPED for review.**
D1–D5 answered by the owner; D6 open and blocking.
**Status:** A3-01/A3-03/A3-05 and follow-ups W-1..W-3 shipped as PRs. Design + audit only on this branch.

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

## D2 delivered and MERGED — PR #126

A3-01, A3-03, A3-05 were fixed on branch `agent3/a3-01-03-05-env-and-timeouts`
(from `main` @ `f8c724b`), PR **#126**. **It was merged before review** as
`351d419`; I am recording that rather than disputing it. The review that followed
returned four follow-ups (W-1..W-4), handled in the next section.

A previous revision of this section said "not merged". That is now stale.

| ID | Fix | Evidence |
| --- | --- | --- |
| A3-01 | `run_capture` children get `landlock_policy.scrubbed_child_env(extra=...)` | before: `5 failed` incl. `AssertionError: AWS_SECRET_ACCESS_KEY leaked`; after: `10 passed` |
| A3-03 | both streams returned; stdout-only output byte-identical | before/after compared on `uptime`, `free`, `ps`, `echo` |

**Both of those were partly superseded by review** — A3-01 granted the variable
module-wide and A3-03 returned stderr even on success. See W-1 and W-2 below.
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

## Follow-ups W-1..W-4 (review of #126)

New branch `agent3/w1-w2-wayland-and-stderr` from `main` @ `351d419`, **PR #127,
opened as a draft and deliberately left open** until Agent 5 signs off. One
finding per commit.

### W-1 — scope `WAYLAND_DISPLAY` to the two `wl-paste` sites

The module-wide `_RUN_CAPTURE_ENV_EXTRA` is **deleted**. `run_capture` takes
`extra_env=`, passed through to the protected `landlock_policy.scrubbed_child_env(extra=...)`;
`_clipboard_child_env()` is the only thing that builds it, and only
`get_clipboard` / `get_highlighted_text` call it.

Proof of the original problem, before the change — every child, including `ps`,
`rg`, `fd`:

```
keys=['HOME','LC_CTYPE','LOGNAME','PATH','USER','WAYLAND_DISPLAY']
```

The old test `test_wayland_display_is_preserved_for_clipboard` was split into
three: present for clipboard children (positive control), **absent** for
non-display children, and an AST check that *both* call sites pass `extra_env`.
Failing-before: **3 failed, 9 passed** on `351d419`. After: **12 passed**.

### W-2 — stderr appended only when `returncode != 0`

I checked the callers before choosing, and the hazard is concrete: `find_files`
(fd) and `grep_in_files` (rg) both do `for line in out.splitlines()` and treat
each line as a **file path**. Appending a successful command's stderr therefore
reports a sentence to the user as a matched file. `rg` exiting 0 while warning
about an unreadable subdirectory is the everyday case.

Contract: success ⇒ stdout only; failure ⇒ both, stdout first, so `rg` exit 2
with matches on stdout *and* a permission error on stderr keeps both.

| case | output |
| --- | --- |
| exit 0, stdout `RESULT`, stderr `WARNING: noisy` | `RESULT` |
| exit 2, stdout `PARTIAL`, stderr `boom` | `PARTIAL` + `boom` |

The A3-03 test was **renamed** to `test_failing_command_keeps_stderr_when_stdout_is_non_empty`
and now exits 1. It is the one place a reader should look harder, so it is called
out here and in the PR body: the assertion was narrowed to the failure path
because that is the half W-2 keeps. Four new tests cover the contract
(`TestStderrContract`). Failing-before on the W-1 commit: **1 failed, 15 passed**.

**All 10 callers re-verified on success.** My first comparison against live
`ps`/`rg` reported differences; that was volatile process data, not behaviour.
Re-run on deterministic children plus line-count and prefix comparison: identical,
no injected stderr line.

### W-3 — clipboard data-control residual, read **and** write

`LIMITATIONS.md` gains one section: the read path (copied secrets reaching a
prompt), the write path as an **egress-capable** action needing the same approval
tier as a network send, an explicit statement of what W-1 does *not* cover, and
`NOT VERIFIED` against a real compositor — the sandbox has no display, so the
clipboard tests model the socket lookup with a stub, not real content flow.

### W-4 — design §1A amended (docs only)

Socket activation is now the **primary** anti-decoy control with client-side
`lstat` demoted to defence-in-depth; a **system** unit (not `--user`) with
`SocketUser`/`SocketGroup`/`SocketMode`, `DirectoryMode=0750`, `RuntimeDirectory`
under `/run`, `RemoveOnStop`; daemon receives fds and must not `bind()`, deleting
`_bind_private_socket` from the trusted path. The **UI fd** is a launcher
socketpair at fd 4 with no filesystem name, and the doc states plainly that
`--ui-fd` **does not exist yet** — `--ui-socket` is required at `:485` and must be
*replaced*, since a fallback keeps the reachable path. Per-boot **client token**
channel specified (`$XDG_RUNTIME_DIR/celina/approval-client.token`, 0600, HMAC
only in the broker) and kept distinct from the UI secret. `expected_uid` becomes
**mandatory** — no default is correct, because `:488` defaults to `None` and
`:191` substitutes `os.getuid()`, making the check vacuous. `sysusers.d`
provisioning + ordered uninstall incl. `usermod -rG`, and the group blast radius
stated as **request forgery, not approval forgery**.

**No client code.** `_trusted_issuer_available()` and `approval_broker_available()`
stay **False**; D1=(b) holds.

### Gates on PR #127

| gate | result |
| --- | --- |
| `pytest -q -W ignore tests/` | **8 failed, 5327 passed, 11 skipped, 1 xfailed** |
| ruff check `--select F,E9,B` | All checks passed |
| ruff format `--check` | 283 files already formatted |
| bandit `-ll -q` | 1 finding, `telemetry.py:565` B608 — pre-existing, identical on base |
| `verify_layer.sh` | all gates passed (2 host gates skipped) |

**`main` is red at `351d419` — before my work.** This surprised me and I only
found it after opening #127, because my local gate run passed. Check runs on that
commit:

| job | failing step |
| --- | --- |
| `lint` | Bandit security scan |
| `macubuntu test suite` | Pytest |
| `lint-and-security-tests` | mypy --strict on critical modules |

Causes, each reproduced locally with CI's pins:

- **bandit** — `telemetry.py:565` B608, exit 1 on a pristine `351d419` worktree
  too (`1 issue` either side, same location, 283 `nosec` warnings both sides).
  This is also why **#125 fails `lint` despite changing only Markdown**, and why
  `test_bandit_ll_is_clean` is red. Repo-wide, not per-PR.
- **mypy --strict** — `tools/__init__.py` is in the target list, so I checked:
  `3 errors` on base and `3` here, identical text, one line shift
  (`:314` → `:322`). The error is `_run_capture_env` returning the untyped
  `scrubbed_child_env(...)`. Pre-existing; **found, not fixed** — a `cast` is a
  separate finding.
- **pytest** — `NOT VERIFIED` against CI: `gh api .../logs` returned `EOF` from
  the artifact store, so I will not claim CI's failures are exactly my 8. Locally
  the id lists are identical to base.

I corrected the PR body after opening it rather than leaving the first version's
implication that CI was green.

Zero new failures was **proved** by running the 3 affected files on a pristine
worktree at `351d419` and diffing the failure id lists — `IDENTICAL`. The 8
pre-existing failures are the four `agent5_adversarial_verification` tests, the
three `phase3b_remediation` lifecycle tests, and `test_bandit_ll_is_clean`.

Test count, collected not estimated: base **5341** → branch **5347** ids, i.e.
**+8 added, −2 renamed, net +6.**

Mutation checks, each restored byte-identical: module-wide grant → 1 fail;
drop `extra_env` from one site → 1 fail; always append stderr → 1 fail.

Note: 21 shell files appeared modified during gate runs. They were `100644 →
100755` **mode changes caused by the gate scripts**, not by me. Reverted; the
commits and the PR contain no mode changes.

## P1 — mypy --strict regression on `main` (fixed in PR #128)

`main` @ `351d419` was red on `lint-and-security-tests` →
*Security: mypy --strict on critical modules*:

```
features/celina/celina_pkg/tools/__init__.py:314: error: Returning Any from
function declared to return "dict[str, str]"  [no-any-return]
```

Introduced by #126 (my own change), and it was failing on **every** open PR.
I had reported `main` as red on three jobs in the previous revision but had
**not** traced this one — the earlier note attributed the mypy job to something
else. It is mine, and it is fixed in **#128**.

**Cause.** `_run_capture_env` imports `scrubbed_child_env` inside the function
body and the gate uses `--follow-imports=skip`, so mypy never reads
`landlock_policy`, types the call `Any`, and rejects returning it as
`dict[str, str]`. The helper's real signature *is* `-> dict[str, str]`
(`landlock_policy.py:585`) — a gate-visibility problem, not a wrong annotation.

**Fix.** `return dict(scrubbed_child_env(extra=extra))`. Measured all four
candidates with the exact CI command: `dict(...)` and an annotated local both
give `Success: no issues found in 7 source files`; a module-scope import adds a
`name-defined` error; `# type: ignore` was not used. `dict(...)` was chosen
because the annotated local asserts a type the object was not checked to have,
whereas building the dict makes the declared type true — and it keeps the lazy
import.

**The gate had no test.** mypy is a separate CI step, so nothing under `pytest`
noticed. Added `TestMypyStrictGate`, which runs the CI command itself:
**before `1 failed`, after `11 passed`**, with a positive control so a gate that
cannot run does not read as passing.

**Confirmed in real CI, not just locally:**

| check | on `351d419` / #124 / #125 / #127 | on #128 |
| --- | --- | --- |
| mypy --strict step | `failure` | **`success`** |
| bandit step | `failure` | `failure` (pre-existing B608) |

### Also fixed: `SystemCallArchitectures=native`

Added to `system/systemd/celina-approval-broker.service` (flagged by
`tools/unit_hardening_review.py`, and requested in my own earlier report). It is
a per-process syscall-ABI restriction, accepted by user managers — several other
celina user units already carry it.

I also **removed the `CROSS_AGENT_PENDING` entry** that excused the finding as
"reported, not edited". That matters for the record: **`--gate` passed on
`351d419` only because of that entry.** With the directive in place and the entry
gone, the tool verifies the unit for real. Mutation check: deleting the directive
makes `--gate` exit 1. Note the tool is **not run by any workflow**, so this is a
manual-gate fix, not CI-green.

### Applied to #127 as well

#127 carried the same `no-any-return` at `:322`. Fixed there too, so it does not
depend on #128 landing first; CI confirms the mypy step is `success` on #127.

### What is still red on `main`, and it is not this

- **`lint`** — `bandit -r celina_pkg/ -ll -q`: `telemetry.py:565` B608.
  Pre-existing, untouched file, `1 issue` on base too. This is also why **#125
  fails `lint` while changing only Markdown**.
- **`macubuntu test suite`** — failing step is `Pytest` on `351d419` **and** here.
  Locally: 5 failed / 5325 passed against 5 failed / 5324 on base, failure ids
  identical. CI's own log could not be read (`EOF` from the artifact store), so
  the identity of CI's 5 remains **NOT VERIFIED**; the step-level comparison is
  verified.
- Do **not** read "P1 fixed" as "CI green". Three jobs were red on `main`; one is
  fixed here, two are pre-existing and in files I do not own.

## P1 follow-up — what `main` was actually red on, and what fixed it

`main` moved three times while this was being chased: `351d419` → `05898b1`
(#125 merged) → `9ec4618` (#132 merged). Recording the corrected sequence,
because two of my earlier attributions were wrong.

### Corrected: #128 was closed, not merged

#128 was **closed as a duplicate** by the owner: the mypy fix landed via **#129**
(`d44a87c`) using an annotated local rather than `dict(...)`. The instruction was
to rebase **only the unit hardening** onto current main in a fresh PR. That is
PR **#131**. The `TestMypyStrictGate` regression test from #128 was **not**
carried over (it is not part of the unit-hardening ask); #129 has no test
covering that gate either, so a regression there would again only show up as a
red CI step. Flagged, not silently dropped.

### What #131 fixes

1. **`Celina CI` → `lint` → Ruff format check.** `main` @ `9ec4618` was red on a
   single extra blank line at `tools/__init__.py:331` (three blank lines where
   PEP 8 wants two), introduced with W-1 via the #132/#125 merge.
   Reproduced at ruff 0.17.6 with the exact CI command: `1 file would be
   reformatted, EXIT=1`. `ruff format --diff` showed the whole defect. After: 283
   files already formatted, EXIT=0.
2. **`SystemCallArchitectures=native`** on the approval broker unit — the #128
   carry-over.

### Corrected: #131's earlier failure at that step was not mine

I first assumed the `Ruff format check` failure on #131 was caused by my change,
spent time trying to reproduce it locally (where it passed), and could not read
the log. **It was `main`'s defect present in the PR merge ref.** I only got the
actual diff after bisecting the gate per commit: `05898b1` = success,
`9ec4618` = failure. Less generalising, more bisecting.

### Corrected: two findings I reported were already fixed by #132

The B608 `telemetry` fix (literal SQL statements instead of an f-string) and the
`llama_server` loopback justification restoration were both real, both fixed, and
both then **superseded by #132**. They are no longer in #131 and the PR body says
so. The B608 work did prove itself first: CI reported
`Security: bandit Medium+ severity scan = success` on that head.

### Verified in real CI on #131 (`5508349`)

| check | `main` @ 9ec4618 | #131 |
| --- | --- | --- |
| `lint` | failure (Ruff format) | **pass** |
| `macubuntu test suite` | failure (Pytest) | **pass** |
| `lint-and-security-tests` | failure | **pass** |
| Codacy Security Scan | failure (SARIF upload) | failure — same, pre-existing |

Local full suite, isolated HOME/TMPDIR, both trees: 8 failed / 5430 passed on
base **and** on the branch; failure-id diff **identical**.

### One honest limitation, again

`gh api .../logs` returns `EOF` for **every** job in this repo — Azure blob
storage is unreachable from this sandbox. All CI conclusions above come from step
conclusions and annotations, not log text. Where I could not verify, it says so.

### R1 request outstanding

`tools/unit_hardening_review.py` still lists `CROSS_AGENT_PENDING
["celina-approval-broker.service"]`. The entry is now inert (it is keyed on the
observed finding), but `test_exempted_gap_is_moved_not_deleted` pins it by unit
name, so removing it fails another agent's test. **Request to the unit-review
owner:** delete the entry or update that test. I tried and reverted.

## Merge policy (owner instruction)

**PR #127 stays open until Agent 5 signs off.** It is a draft; I will not mark it
ready, will not self-merge, and will not force-push. PR #126 was merged before
review, so this one waits deliberately. **D6 remains open and blocking** — the
dedicated `celina-approval` uid is a prerequisite for the §1A design.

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
  `test_bandit_ll_is_clean` red at baseline and keeps `main`'s `lint` job red.
  Not my file. **Still open.**
- ~~`_run_capture_env` mypy `no-any-return`~~ — **fixed in #128** with
  `dict(...)` rather than a `cast`, so the declared type is true rather than
  asserted.
- ~~`run_capture()` drops stderr when stdout is non-empty~~ — fixed in #126, then
  narrowed by W-2 (#127) so stderr is appended only on failure.
