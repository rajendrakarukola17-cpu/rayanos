# Agent 3 — Clear-Chat UI Safety + GNOME 46–49 Approval-Card Compat

**PR:** [#156](https://github.com/rajendrakarukola17-cpu/rayanos/pull/156) · **Head:** `0320e71` · **State:** **MERGED** as `8726258` (2026-12-06T20:10:11Z) · **CI at merge:** 13 pass, 1 fail (Codacy — known-red)

---

## 1. Baseline + protected-hash gate

| Item | Value |
|---|---|
| `origin/main` at start | `c4e95691b88ebbddbc6e6edb793203e702207a6c` (PR #154 merge) |
| Branch base | `arena/aec2c88e-rayanos` |
| Protected hashes **before** | `OK: all 6 protected hashes match` (6/6), exit 0 |
| Protected hashes **after** | `OK: all 6 protected hashes match` (6/6), exit 0 |
| Hardening gate | `✅ No unexplained unit findings`, exit 0 |

Main did **not** move during this task. The branch was initially 154 commits behind `main`; it is now rebased onto `c4e9569` with **0 behind** (see §6 — this mattered a great deal).

---

## 2. Per-task status

### T1 — Clear-chat UI wiring → **DONE**

`island_ui.py`: one control per real scope, destructive ones confirmed, messages truthful.

- `_new_chat` → `start_conversation()`, deletes nothing
- `_clear_chat` → confirm → `db.clear_history(conversation_id)` (scoped)
- `_reset_all_memory` → confirm → `db.clear_all_history()` if present, else `clear_history(None)`
- `_confirm()` — GTK3 `MessageDialog`, `set_default_response(CANCEL)`

**Evidence:** `tests/test_clear_chat_actions.py` — **13 tests pass**. Bite proven: replacing `clear_history(conversation_id)` with `clear_history()` produced `AssertionError: clearing one conversation destroyed another — the call is not scoped`; restored from backup.

`clear_all_history` does **not** exist on main (only `clear_history(self, conversation_id=None)`), so the `clear_history(None)` fallback is the live path — as anticipated.

### T2 — GNOME 46–49 approval-card compat → **DONE** (live desktop **NOT VERIFIED**)

`approvalCard.js`: `timeout_add_seconds_once` → `timeout_add_seconds` + `GLib.SOURCE_REMOVE`; id cleared before resolve; new `_tween()` helper (`easeAsync` → `ease` + completion timer → direct assign).

**Root cause, proven:** against the pre-change file the harness reproduces
```
TypeError: card.easeAsync is not a function
    at CelinaApprovalController.RequestApproval
```
The throw is *inside* `RequestApproval()`, **upstream** of the timer call — so animation and auto-dismiss were one cause, two symptoms. This is now a regression test (`tests/test_gnome_approval_card_compat.py`, **5 tests pass**), which fails with that exact TypeError against the old file and passes against the new one. It also asserts 50+ still takes the `easeAsync` path and that a manual dismiss cancels the timer.

`metadata.json` shell-version is **46–51**, and 46 is now genuinely backed by a passing test rather than by hope.

### T3 — D-04 seam → **DONE (documented only)**

Exact seam recorded in a comment at `approvalCard.js:82`, and in `AGENT3_REVIEW_D04_DBUS.md`:
- export: `Gio.DBusExportedObject.wrapJSObject(DBUS_IFACE, this)` → `export(Gio.DBus.session, '/org/macubuntu/CelinaIsland')` (`CelinaApprovalController.constructor`)
- interface `org.macubuntu.CelinaIsland`; method `RequestApproval(requestId, title, summary, actionLabel)`; signal `ApprovalResolved(request_id, accepted)`
- **No sender-UID check anywhere in the file** — verified: the only `GetConnectionCredentials` occurrence is the word inside my own comment. **No check was added.**

---

## 3. Clear-chat behavior

| Action | Backend call | Scope | Confirm? | Message |
|---|---|---|---|---|
| New chat | `router.start_conversation()` | none — deletes nothing | No | "New conversation started. Nothing was deleted." |
| Clear this chat | `db.clear_history(conversation_id)` + `start_conversation()` | one conversation | **Yes** | "This conversation's turns were deleted. Compacted summaries of this chat, and knowledge learned from it, are kept." |
| Reset all | `db.clear_all_history()` else `db.clear_history(None)` + `start_conversation()` | every conversation | **Yes** (separate dialog) | "All conversations were deleted across every chat on this machine. Summaries and learned knowledge are kept." |
| Declined | none | none | — | "Nothing was deleted." |

Both destructive dialogs have distinguishable titles and default to **CANCEL**. No message matches `\ball memory (cleared|deleted|erased)\b`. Episodes/`memory_fts`/`knowledge_triples`/facts survive `clear_history()` (`DESIGN_CLEAR_CHAT.md` §2.2) — so the messages now say summaries are *kept* instead of implying the chat is gone.

---

## 4. GNOME compat

**Changed:** `timeout_add_seconds_once` → `timeout_add_seconds` (+ `SOURCE_REMOVE`); `easeAsync` → `_tween()`.

**46-safe APIs used:** `GLib.timeout_add_seconds`, `GLib.timeout_add`, `GLib.SOURCE_REMOVE`, `GLib.Source.remove`, `St.BoxLayout/Label/Button`, `Main.layoutManager.addChrome/removeChrome`, `Clutter.AnimationMode` (passed only to `ease`). `easeAsync` is emitted only behind a `typeof` guard.

**Verification status:**
- Simulated GNOME 46 (no `easeAsync`, no `timeout_add_seconds_once`): **PASSES** — timer armed at 45 s, card animated, auto-dismiss fired once, chrome removed, card destroyed.
- Simulated GNOME 50: **PASSES** — `easeAsync` path used, unchanged.
- **Live GNOME 46/47/48/49 desktop: NOT VERIFIED.** No host available and `gjs` is not installed in this sandbox. The test is a stubbed-GI logic check run under Node; it proves no crash and correct timer/tween dispatch, but **not** rendering, CSS, input regions, or `addChrome` behaviour. This claim must not be upgraded without a real host.

---

## 5. PR

- **[#156](https://github.com/rajendrakarukola17-cpu/rayanos/pull/156)** — **MERGED**, merge commit `8726258`, 6 files
- CI: **13 pass / 1 fail**. The sole failure is **Codacy** (known-red: no token → empty SARIF, fails every run). `macubuntu test suite`, `security`, `lint`, `baseline`, `test`, `install/rollback/health`, all 5 CodeQL analyses: **pass**.
- Merged by the owner on request; current `main` is `d66e1e2`.
- Earlier this session: PR **#154** merged to main as `c4e9569` (one line, not re-reported).

---

## 6. Discrepancies + handoff

**Discrepancy 1 — the branch was 154 commits behind `main`. This was the real story of this task.**
Its `memory.py` predated `c4e9569` (`clear_history(self)` vs main's `clear_history(self, conversation_id=None)`), so my own test file passed on `c4e9569` but **errored** on the branch, and `macubuntu test suite` failed on the first PR push. I rebased onto `c4e9569`; conflicts were benign and resolved conservatively:
- `AGENT3_TASK_REPORT_27b9254.md` — spurious add/add, byte-identical both sides.
- `GATE47_AGENT3_DESIGN.md` — the incoming commit carried the **pre-correction** G3 text ("audit precedes effect"); main already has the owner's correction. **Main's version kept — the owner correction was not reverted.**
- `island_ui.py` — main's scoped-but-unconfirmed `_clear_chat` vs this PR's three-action design; kept mine on top of main's `conversation_id` API.

Post-rebase `macubuntu test suite` went green, confirming the stale base was the cause and not a code defect.

**Discrepancy 2 — the PR carries 2 prior-round doc files** (`AGENT3_REVIEW_D04_DBUS.md`, `HANDOFF_R2_AGENT3.md`) from earlier commits on this branch. Rebase skipped `bf8840f`/`0e69ee4`/`94d4e6f` as already-applied; I verified by `git cherry` + content that all three survive in main (including `Environment=PYTHONPATH=...` at service line 39). **Nothing dropped.**

**Discrepancy 3 — 8 test failures in the full suite are pre-existing.** Verified by running the same 8 against unmodified `c4e9569`: all 8 fail identically (sandbox artifacts, e.g. `numpy==2.5.5` has no py3.11 wheel). Not caused by this PR. `pip-audit` likewise cannot resolve `numpy==2.5.5`/`av==19.0.2` on py3.11 — **NOT RUN**, not "passed".

**→ Agent 2 (broker/D-Bus security):** the D-04 seam is live and unchanged. `approvalCard.js` exports `org.macubuntu.CelinaIsland` to the whole session bus with **no sender-UID check**; any process on the session can call `RequestApproval`. Enforcement belongs in `RequestApproval()` before the card is drawn. A same-UID check is the floor, not isolation. Note also `AGENT3_REVIEW_D04_DBUS.md` A-4: `ApprovalResolved` is unverified on the consuming side, and A-8 notes it is not broker-minted — a third party can resolve a pending card. My compat changes are orthogonal to all of this.

**→ Agent 1 (core/memory):** UI now calls `clear_history(conversation_id)` and relies on `clear_history(None)` for global reset. If `clear_all_history()` lands, `_reset_all_memory` picks it up automatically via `hasattr`. The `episodes.conversation_id` migration (W0-05) remains deferred — until it lands, "Reset all" cannot clear compacted summaries, and the UI now says so explicitly rather than implying otherwise.

**→ Agent 5 (docs/release):** two user-visible label changes ("Clear this chat", "Reset all") and rewritten status messages; both destructive paths now confirm with CANCEL as the default. The `shell-version: 46-51` claim in `metadata.json` is now backed by a test for 46, but **live-desktop verification on 46–49 is still outstanding** and should stay unclaimed until someone runs it on a real host.
