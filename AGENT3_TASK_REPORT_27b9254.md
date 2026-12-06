# Agent 3 — task report against `main` @ 27b9254

**Recorded base:** `27b925401898c7bfa0639ac2005ece5090374120`
(`Merge pull request #134 from rajendrakarukola17-cpu/arena/b6f04ece-rayanos`)

**Method note.** Every claim below is from a command run in this sandbox against
that SHA. Where a claim needs a live host, systemd, or a second UID, it says
**NOT VERIFIED**. `gh api .../logs` returns `EOF` for every job in this repo
(Azure blob storage unreachable here), so CI statements come from **step
conclusions and annotations**, never from log text.

---

# TASK 1 — PR #131

## Result

| Item | Value |
|---|---|
| Base | `27b9254` |
| **New head** | **`7404d3d`** (1 commit, 7 insertions, 0 deletions) |
| Blank-line commit | **dropped** — main fixed it in `e7f4daf` |
| Kept | `SystemCallArchitectures=native` on `celina-approval-broker.service` only |

Verified before dropping: main's `tools/__init__.py` has two blank lines where the
branch previously had three.

**A real hazard I avoided.** I rebuilt from **main's** copy of the unit instead of
carrying my old file over. Main has since added
`Environment=PYTHONPATH=%h/.local/share/celina/app`; my old file lacked it, so
copying wholesale would have silently **deleted** that line. Staged diff before
commit was 8 insertions / **1 deletion** — that deletion was the pre-existing line.
After rebuilding: 7 insertions / **0 deletions**.

## CI on `7404d3d`

| check | result |
|---|---|
| `lint` | **pass** — Ruff format, Ruff check, Bandit all `success` |
| `macubuntu test suite` | **pass** |
| `lint-and-security-tests` | **pass** (all steps) |
| security | **pass** |
| baseline, install/rollback/health, test, CodeQL, Analyze ×4 | **pass** |
| **Codacy Security Scan** | **fail** |

Codacy fails at step **`Upload SARIF results file`**, and the **same step fails on
`main` @ `27b9254`**. Not caused by this PR; not fixed by it.

Local: `unit_hardening_review.py --gate` exit 0 · `test_unit_hardening_review.py`
15 passed · `test_audit_p0_p1_fixes.py` 13 passed · protected hashes **6/6 OK** ·
`ruff format --check` 283 clean · `ruff check --select F,E9,B` clean ·
`bandit -r celina_pkg/ -ll -q` exit 0, 0 issues.

## Diagnostic PR #133

| Item | State |
|---|---|
| PR #133 | **CLOSED** at `2026-12-05T09:09:10Z` |
| Branch `tmp/diag-ruff-format` | **deleted** — `git ls-remote --heads origin tmp/diag-ruff-format` → **0 refs** |

No further throwaway PRs. The diagnostic was opened before this instruction
arrived; it is now cleaned up. I will ask before doing anything like it again.

---

# TASK 2 — report only, nothing changed

## 2a. `CROSS_AGENT_PENDING` — owner and exact edit

**File:** `macubuntu/tools/unit_hardening_review.py` (lines 103–107).
**Owner:** the unit-hardening reviewer, which this entry attributes to
**Agent 2 (approval broker)**. I do not own this file.

Current content:

```python
CROSS_AGENT_PENDING = {
    "celina-approval-broker.service": (
        "Agent 2 (approval broker): lacks SystemCallArchitectures=native; reported, not edited"
    ),
}
```

**Why it must change.** `_apply_cross_agent_exemptions()` (line ~259) does:

```python
for gap in unit.gaps:
    if gap.startswith("HARDENING:"):
        moved.append(gap)      # <-- EVERY hardening gap, not just the named one
```

so for this unit the exemption absorbs **all** `HARDENING:` gaps, not only the
one it names. With the directive now present the entry is dead weight; if a
**future, different** hardening regression appears on this unit, the gate will
still print `No unexplained unit findings` and exit 0. Measured:

```
delete SystemCallArchitectures=native from the unit
  findings printed: 1  ("HARDENING: missing SystemCallArchitectures=native")
  unit_hardening_review.py --gate  ->  exit 0     <-- absorbed by the exemption
```

**Exact edit** (delete the entry, keep the type annotation):

```diff
-CROSS_AGENT_PENDING = {
-    "celina-approval-broker.service": (
-        "Agent 2 (approval broker): lacks SystemCallArchitectures=native; reported, not edited"
-    ),
-}
+CROSS_AGENT_PENDING: dict[str, str] = {}
```

**The test that pins it** —
`macubuntu/tests/test_unit_hardening_review.py`,
`TestCrossAgentRequestsStayVisible::test_exempted_gap_is_moved_not_deleted`
(line ~217). It constructs a `Unit` named `celina-approval-broker.service`,
injects `["HARDENING: missing SystemCallArchitectures=native"]`, calls
`_apply_cross_agent_exemptions`, and asserts the gap **is** moved:

```python
self.assertEqual(unit.gaps, [], "gap should leave the gate-failing list")
self.assertEqual(unit.cross_agent, [...], "gap must be preserved for the report")
```

So deleting the entry alone **fails that test** — measured: `1 failed, 14 passed`.
Two viable fixes, and the choice is the owner's:

1. **Preferred:** rewrite the test to build its own fixture exemption
   (monkeypatch `CROSS_AGENT_PENDING` inside the test) instead of relying on a
   production entry. The mechanism then stays covered without a live exemption.
2. Delete the entry **and** the test.

Option 1 keeps the coverage that test exists for. I am not making either edit.

**Second, separate finding:** **no workflow runs `unit_hardening_review.py`.**
`grep -rn unit_hardening_review .github/workflows/` → no matches. It is a manual
gate, and `--gate` is not enforced by CI at all.

## 2b. #129's mypy gate — is anything guarding it?

**No. Nothing on current `main` guards it.**

Evidence:

| Search | Result |
|---|---|
| `grep -rn "no-any-return\|_run_capture_env" macubuntu/tests/` | **no matches** |
| `grep -rln "mypy" macubuntu/tests/` | 5 files, **none run mypy** |
| of those, the 4 `tests/selfimprove/*` | reference `"mypy"` only as a **simulated** verifier name (`_simulated_verifier(["mypy"], ...)`), not a real invocation |
| `tests/audit/requirements-tools.txt` | pins `mypy==2.4.1` — **verified to exist on PyPI, see the correction below**; still only a pin, not a test |
| real `mypy` invocations in tests | **none** |

The gate lives **only** in CI: `.github/workflows/ci.yml:60-69`.

Consequence: the exact regression that turned `main` red — `tools/__init__.py:314
no-any-return` — would go undetected by `pytest` again, and #129 shipped without
adding coverage. My closed #128 had such a test; it was **not** part of the
owner's unit-hardening-only rebase, so it is not in #131 either.

### Proposed test — for the owner to approve, not written by me

**Proposed file:** `macubuntu/tests/test_mypy_strict_gate.py` (**new file**).
**File owner:** whoever owns `macubuntu/tests/` CI-mirroring tests. It is a new
file, so no existing owner's file is edited; if a home is preferred inside an
existing module, `macubuntu/tests/test_audit_p0_p1_fixes.py` already asserts
CI-enforced properties and would be the natural host — **that file is another
agent's**, hence the request.

Proposed shape (runs the CI command itself, so it cannot drift from CI silently):

```python
CI_TARGETS = (
    "features/celina/celina_pkg/approval.py",
    "features/celina/celina_pkg/evidence.py",
    "features/celina/celina_pkg/config.py",
    "features/celina/celina_pkg/connectors/base.py",
    "features/celina/celina_pkg/net_policy.py",
    "features/celina/celina_pkg/tools/__init__.py",
    "features/celina/celina_pkg/cli_bridge.py",
)

def test_mypy_strict_reports_no_no_any_return():
    # skipif mypy absent; assert a positive control first so a gate that
    # cannot run does not read as passing; assert "no-any-return" not in output
    # and returncode == 0, with cwd = macubuntu/ and PYTHONPATH=features/celina.
```

Three properties it must have, all learned from the failure:
1. **Positive control** — assert `"error:"` or `"Success:"` appears, so a mypy
   that failed to run is not read as a pass.
2. **Skip only when mypy is genuinely absent** — CI always has it.
3. **Assert the target list matches the tree**, so a stale list fails loudly.

**Do not lower the gate to make it pass.** The regression was a *visibility*
problem under `--follow-imports=skip`, not a wrong annotation
(`landlock_policy.scrubbed_child_env` really is `-> dict[str, str]`), so the fix
belongs in `tools/__init__.py`, never in mypy config.

**CORRECTION — my earlier claim about `mypy==2.4.1` was wrong.**

I previously wrote that `mypy==2.4.1` "does not exist on PyPI (mypy is 1.x)".
That was false, and I asserted it without checking. Verified against PyPI on
2026-12-05:

```
curl -s -o /dev/null -w "%{http_code}" https://pypi.org/pypi/mypy/2.4.1/json
  200

GET https://pypi.org/pypi/mypy/2.4.1/json
  version       : 2.4.1
  requires_python: >=3.10
  files         : 52
  uploaded      : 2026-10-28T19:22:56.488296Z

GET https://pypi.org/pypi/mypy/json
  info.version  : 2.4.1        <-- the pin is the current release
  releases      2.1.0 2.2.0 2.3.0 2.3.1 2.4.0 2.4.1
```

So the pin is **valid and current**, there is no defect here, and **no pin is
changed**. My reasoning error was assuming the 1.x series was still current; it
is not. Recorded rather than quietly deleted, because the wrong claim was already
in a committed heading that said "not mine".

---

# TASK 3 — broker design audit

Design document: `macubuntu/GATE47_AGENT3_DESIGN.md` (807 lines, merged via #125).

## Verdict per requirement

| Requirement | Answered? | Where | Notes |
|---|---|---|---|
| **Separate broker identity** | **Yes** | **§1A** | Four-party identity table; `celina-approval` (broker), `celina-ui` (UI), session user, assistant. Distinct from the rejected same-UID model. |
| **Client ⇐ broker authenticate broker** | **Yes** | §1A auth **direction 3** | `SO_PEERCRED` = `celina-approval`'s uid + **challenge–response** `HMAC(k_broker, nonce)`; explicitly rejects a shared secret because it proves nothing about the server. |
| **Broker ⇐ client authenticate client** | **Yes** | §1A auth **direction 1** | Socket activation proves the *name*; `SO_PEERCRED` + per-boot client token bound per connection; token channel specified (`$XDG_RUNTIME_DIR/celina/approval-client.token`, 0600, HMAC-only in broker). |
| **Broker ⇐ UI authenticate UI** | **Yes** | §1A auth **direction 2** + UI fd path | UI channel is an inherited `socketpair` fd, **no filesystem name**; plus `ui_hello` secret compared with `hmac.compare_digest` (`:299-303`, verified in code). |
| **Client ⇒ UI** | **Yes** | §1A auth **direction 4** | The client never talks to the UI. |
| **Why a same-user process cannot forge approval** | **Yes** | §1A "How a same-user process is stopped from forging approval" (7-row attack table) + "What this still does NOT close" | Honest about the residual: same-user can *request* (DoSs), not approve; `celina-ui` can forge consent; root is out of scope. |
| **Grant bound to tool, target, argument hash, expiry** | **Mostly** | §0 table line 61–62; code `approval_broker.py:132` | See gap **G1**. |
| **Single use + replay protection** | **Yes** | §1A row "replay a consumed grant"; §6 test matrix row "replayed grant" | `execute_checked` does `self._grants.pop(...)`, so second use finds nothing. Verified in code. |
| **Revocation** | **Partially — documented as a side effect, never as a requirement** | §1A row "persist a grant across a broker restart"; §6 last paragraph | See gap **G2**. |
| **Broker down ⇒ deny** | **Yes** | §6 (5-condition `True`, "Any failure ⇒ False"); §6 matrix "broker down → `approval_broker_available()` False"; code `approval.py:50-58` | `approval_broker_available()` returns `False` today. |
| **Deadline / expiry (TTL)** | **Yes** | §0 line 62; code `:319`, `:399` | `if not self._clock() < deadline` → deny. |

**No requirement is unaddressed.** Four are not answered *cleanly*, listed below.

## What is missing

**G1 — the grant binding is by hash, not by field.**
The grant tuple is `(canonical_bytes, deadline, principal, session)`
(`approval_broker.py:319`) and the `Grant` object carries only `handle`. Tool,
target and argument-hash are reachable only by re-parsing `canonical_bytes`
inside `execute_checked`, which re-derives `current_target` and re-runs
`may_display`. That is a *re-derivation* check, not a stored per-field binding.
It works, but the design section the owner asked about should say so explicitly:
"I bound tool + target + argument hash + expiry" is true *because the canonical
bytes are frozen and hashed*, not because each field is stored and compared.

**G2 — revocation exists in code but is absent from the design as a requirement.**
`grep -in "revoc" GATE47_AGENT3_DESIGN.md` → **0 hits**. It appears only
incidentally (restart invalidation, test matrix). The mechanism is real:

- `ApprovalBroker.revoke_session()` (`:331`) drops every unspent grant for the
  session;
- `_session_live_locked()` (`:209`) revokes on a dead peer *or on any exception*
  from the liveness probe — fail-closed on uncertainty;
- the daemon revokes on UI disconnect (`approval_broker_daemon.py:342`, audited
  `ui_disconnected`).

**Critical detail the design does not state:** the session revoked on UI
disconnect is the **UI's** session (`:284`, `:357` — the *only* `_new_session`
call is on the UI path). The **command client** never gets a session: the daemon
calls `execute_checked(...)` with no session, so `_session_live_locked(None)`
returns `True` (`:211-213`). Consequence:

> **A grant approved for the assistant survives the assistant's disconnect until
> TTL expires** (default 60 s, max 300 s). It cannot be *used* by the assistant,
> which holds only a handle with no channel, so the practical exposure is a grant
> still valid inside the broker for up to 300 s with no session to revoke it.

That should be a stated design gap, not a discovery two sections apart.

**G3 — there is no explicit "revoke all" / admin revocation path.** Only
per-session revocation. No way for the owner to cancel every outstanding grant
(a panic button) without stopping the broker. Stopping the broker is memory-only
so state is lost — that is the de facto mechanism, and it should be written down
as such.

**G4 — the four authentication directions are design-only.** As §1A says itself,
`--ui-fd` **does not exist** (`--ui-socket` is required at `:485`), and
`--expected-uid` still defaults to `None` at `:488` (I re-verified both on
`27b9254`). No client-token code, no challenge–response code
(`grep challenge|nonce` on the daemon/transport → no hits beyond unrelated
`compare_digest` uses). Direction 3 in particular is what stops a **decoy
broker**, and it does not exist yet.

## Protected-file edits required to implement this

`approval.py` is protected and **is not edited by me**; authorization stays
`False`. To implement §1A Phase 2, these protected files need owner-approved
edits:

| # | File | Exact edit | Why |
|---|---|---|---|
| 1 | `celina_pkg/approval.py` | `approval_broker_available()` must **store** a verified handshake result instead of `return False`; it may return `True` only after the §6 five-condition check passes. Keep the literal `return False` as the fallback. | Today it is hard `False`; flipping it is the whole point of D6-gated Phase 2. |
| 2 | `celina_pkg/approval.py` | `_trusted_issuer_available()` likewise — only after challenge–response verification against a **`celina-approval`**-uid peer. | Same seam; a Boolean callback is not proof of a grant. |
| 3 | `celina_pkg/approval.py` | add the client-token read (`$XDG_RUNTIME_DIR/celina/approval-client.token`, 0600, `hmac.compare_digest`) and the broker `SO_PEERCRED` uid check. | Direction 1 + 3. |
| 4 | `celina_pkg/landlock_policy.py` | **No change required.** The child-env grant already goes through the existing `extra=` parameter. | Recorded so it is not touched "for symmetry". |
| 5 | Protected hash manifest | Regenerate **once**, by the owner, **after** 1–3 land. | R2: never regenerate a manifest to make a check pass. |
| 6 | `celina_pkg/approval_broker_daemon.py` | **Not protected**, but required: `--ui-fd` (replace `--ui-socket`, no fallback), `--listen-fd`, `--expected-uid` mandatory (refuse to start if unset), delete `_bind_private_socket` (`:126-146`) from the trusted path. | §1A. |
| 7 | `celina_pkg/approval_broker.py` | **Not protected**: give the **command client** a `_new_session(...)` bound to its connection so `G2` closes. | The one-line gap above. |
| 8 | `celina_pkg/config.py` | Protected — only if the token path / `CELINA_APPROVAL_BROKER_ENABLED` becomes config-driven rather than hardcoded. | Not needed if paths stay fixed. |
| 9 | systemd | New **system** unit + socket unit (§1A), `sysusers.d`, ordered uninstall. | Not a protected Python file. |

Still blocked on **D6** (dedicated `celina-approval` uid). Without it,
directions 1–3 collapse back into the UID comparison §1A rejects.

---

# NOT VERIFIED

- Any live `SO_PEERCRED` behaviour against a **real second UID** — this sandbox
  has one UID and no second account.
- systemd **socket activation**, `SocketUser`/`SocketGroup`, `RemoveOnStop`,
  `RuntimeDirectory` — no systemd here (and user-manager acceptance of
  `SystemCallArchitectures=native` is asserted from precedent in sibling units,
  not from a live `systemd-analyze` run).
- The GTK approval UI and any human-in-the-loop behaviour — no display.
- CI **log text** for any job — `gh api .../logs` returns `EOF`; only step
  conclusions and annotations were readable.
- Codacy's failure cause beyond the step name (`Upload SARIF results file`).
- Whether `0770`-group access to `cmd.sock` behaves as designed on a real host.

# Errors I made during this task, recorded

1. My first rebase attempt copied my whole unit file over main's and staged a
   **deletion of `Environment=PYTHONPATH=`**. Caught by reading the staged diff
   before committing; rebuilt from main's copy.
2. Earlier I wrote that the `--gate` mutation "bites". On the current tree it
   **does not** (exit 0) because `CROSS_AGENT_PENDING` absorbs it. Corrected here
   and in the PR body.
3. Earlier I reported `revoc` as entirely undocumented; the design does mention
   it passively and the code implements it. The precise gap is **G2**, stated
   above, not "missing".
