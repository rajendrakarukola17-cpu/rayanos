# Repo Tidy + Branch Prune Plan — `c46ed87` (`0f676a1` → `c46ed87` via PR #152)

**Status: PROPOSAL — no deletions or moves have been performed. Owner approves before anything is moved or deleted.**
**Last verified: 2026-12-06 @ `c46ed87` (`c46ed875a79de5333a826357c29f8fced3c01e4a`) which contains `0f676a11c3a46d270902efabf9c9bd748ce17604` (`0f676a1`) via `1abfc07` (PR #151).**

---

## 1. Root artifact files (12 HANDOFF_* + 3 others = 15) → `docs/history/`

**Current location:** repository root (`/`)

| # | File (root) | Size | Proposed destination | INDEX.md entry |
|---|-------------|------|----------------------|----------------|
| 1 | `HANDOFF_AGENT1.md` | 1.3K | `docs/history/HANDOFF_AGENT1.md` | Agent 1 handoff — historical |
| 2 | `HANDOFF_AGENT2.md` | 4.6K | `docs/history/HANDOFF_AGENT2.md` | Agent 2 handoff — historical |
| 3 | `HANDOFF_AGENT3.md` | 18K | `docs/history/HANDOFF_AGENT3.md` | Agent 3 handoff — historical |
| 4 | `HANDOFF_AGENT4.md` | 15K | `docs/history/HANDOFF_AGENT4.md` | Agent 4 handoff — historical |
| 5 | `HANDOFF_AGENT5.md` | 20K (incl. 2026-12-06 addendum) | `docs/history/HANDOFF_AGENT5.md` | Agent 5 handoff — current + addendum |
| 6 | `HANDOFF_AGENT6.md` | 9.5K | `docs/history/HANDOFF_AGENT6.md` | Agent 6 handoff — historical |
| 7 | `HANDOFF_AGENT7_SESSION2.md` | 9.2K | `docs/history/HANDOFF_AGENT7_SESSION2.md` | Agent 7 session 2 handoff — historical |
| 8 | `HANDOFF_PIN_DRIFT.md` | 6.0K | `docs/history/HANDOFF_PIN_DRIFT.md` | Pin drift handoff — historical |
| 9 | `HANDOFF_R2_AGENT1.md` | 29K | `docs/history/HANDOFF_R2_AGENT1.md` | R2 Agent 1 handoff — historical |
| 10 | `HANDOFF_R2_AGENT2.md` | 8.9K | `docs/history/HANDOFF_R2_AGENT2.md` | R2 Agent 2 handoff — historical |
| 11 | `HANDOFF_R2_AGENT3.md` | — | `docs/history/HANDOFF_R2_AGENT3.md` | R2 Agent 3 handoff — historical |
| 12 | `HANDOFF_R2_AGENT5.md` | — | `docs/history/HANDOFF_R2_AGENT5.md` | R2 Agent 5 handoff — historical |
| 13 | `AGENT3_TASK_REPORT_27b9254.md` | — | `docs/history/AGENT3_TASK_REPORT_27b9254.md` | Agent3 task report @ `27b9254` — historical evidence |
| 14 | `EVIDENCE_R2_AGENT1.md` | — | `docs/history/EVIDENCE_R2_AGENT1.md` | Evidence bundle R2 Agent1 — historical |
| 15 | `RUNBOOK_R2_AGENT1_NEW01_NEW05.md` | — | `docs/history/RUNBOOK_R2_AGENT1_NEW01_NEW05.md` | Runbook NEW01/NEW05 — historical |

**Action:** `git mv` each file into `docs/history/` in a single docs-only commit. Update `docs/history/INDEX.md` to add 15 new rows (keep existing 9 entries, append these). Update any references in `docs/STATUS.md`/`docs/RELEASE_READINESS.md`/`README.md` that still point to root paths (search `HANDOFF_`/`AGENT3_TASK`/`EVIDENCE_`/`RUNBOOK_` — currently none in `docs/` point to root except historical mentions). No code changes.

**Risks:** Git history preserves old paths; `git log --follow` still finds them. No file deletion, only move.

---

## 2. `macubuntu-pending-tests/` → relocate into real test tree or archive

**Current:** `macubuntu-pending-tests/test_manifest_version_mapping.py` (1 file, 1.2K)

| Current | Proposed | Rationale |
|---------|----------|-----------|
| `macubuntu-pending-tests/test_manifest_version_mapping.py` | `macubuntu/tests/test_manifest_version_mapping.py` **or** `macubuntu/tests/audit/test_manifest_version_mapping.py` **or** archive to `docs/history/` if test is stale | The name suggests a manifest version mapping test. Check if it duplicates `macubuntu/tools/manifest_integrity.py` / `check_version_consistency.py` coverage. If duplicate, archive with note; if unique, relocate into `macubuntu/tests/` with proper `pytest` collection and CI wiring (`celina-ci.yml`/`ops-layer.yml` discover `macubuntu/tests/`). Currently `macubuntu-pending-tests/` is not collected by CI (`pytest -q tests/` only looks under `macubuntu/tests/`), so the test is **not verified** on green `0f676a1`. |

**Action:** Inspect test content, decide relocation vs archive, move in docs-only commit, verify `pytest` collects it (or note archival reason). Owner approves.

---

## 3. `macubuntu-tools-package-plan.md` + `macubuntu-tools-package-proposed.diff` → delete (zip-extraction leftovers)

| File | Size | Reason to delete | Verify before delete |
|------|------|-----------------|---------------------|
| `macubuntu-tools-package-plan.md` | 1.6K | Step 1 dispatcher package conversion atomic plan — extracted from `/home/user/macubuntu-step1-backup.tar.gz` (content: `tools.py` → `tools/__init__.py` relative import fixes). Plan was executed; file is a working note, not documentation. | Confirm `macubuntu/features/celina/celina_pkg/tools/__init__.py` exists and `l7_sensitive_paths.json` already updated — done on `0f676a1` (verified `ls macubuntu/features/celina/celina_pkg/tools/` shows `__init__.py`). Plan file no longer needed. |
| `macubuntu-tools-package-proposed.diff` | 1.1K | Proposed dispatcher diff — same origin, same execution status. | Same verify. |

**Action:** `git rm` both files in same docs-only commit as §1 (or separate small commit). No code impact.

---

## 4. Every non-main branch (~70: `arena/*`, `agent3/*`, `coderabbit/*`, `dependabot/*`) with merged-into-main YES/NO evidence

**Method:** `git branch -r --merged origin/main` is **unreliable** for this repo because every PR is squash-merged (`Merge pull request #NN` creates a new merge-commit, not a fast-forward of the branch tip). Instead evidence is `gh pr list --state merged` + `git merge-base --is-ancestor` check where applicable. Below table uses `gh pr list --state merged` (100 most recent merged PRs, 2026-12-01 → 2026-12-06) plus `git branch -r` 83 branches on 2026-12-06.

**Counts on `c46ed87` (2026-12-06):** 83 remote branches total; 8 `agent3/*`, 77 `arena/*` (incl. `arena/8702795e-rayanos` current), 1 `coderabbit/*`, 5 `dependabot/*`.

| Branch (short) | `gh pr` record (merged) | `git branch --merged` says | Merged-into-`main` evidence | Recommendation |
|----------------|------------------------|---------------------------|-----------------------------|--------------|
| `agent3/a3-01-03-05-env-and-timeouts` | PR #126 merged 2026-12-04 (`351d419` + `cd5293e`) | NO (squash) | YES — commits `351d419` etc. now on `main` via squash merge; diff no longer needed | **DELETE after owner approves** (content on `main`) |
| `agent3/b608-and-unit-hardening` | PR #131 merged 2026-12-06 `538d060` + PR #135 merged `a78c074` superseded | NO | YES — `SystemCallArchitectures=native` on `main` via `#135`/`#131` duplicate (see `celina-approval-broker.service` on `0f676a1`) | **DELETE** (duplicate, on `main`) |
| `agent3/g1-g4-design-revision` | PR #136 merged (docs-only) | NO | YES — docs on `main` | **DELETE** |
| `agent3/g2-g3-uid` | PR #138 merged `f358166` + PR #147 merged `3efc0a7` | NO | YES — `APPROVAL_BROKER_EXPECTED_UID.md` + broker unit on `main` | **DELETE** |
| `agent3/p1-mypy-no-any-return` | PR #129 merged `cd5293e` | NO | YES — on `main` | **DELETE** |
| `agent3/truth-doc-ids` | PR #149 merged `dc96d52` | NO | YES — test change on `main` via `0f676a1` → `c46ed87` chain | **DELETE** (history kept) |
| `agent3/truth-doc-labels` | PR #150 merged `4d5db36` | NO | YES — on `main` | **DELETE** |
| `agent3/w1-w2-wayland-and-stderr` | PR #127/#130 merged | NO | YES — `W-1`/`W-2`/`W-3` on `main` via `ba6bd28` | **DELETE** |
| `arena/002a87ed-rayanos` | no PR in recent 100 | NO | NOT on `main` — check `git log --all --oneline --grep=002a87` empty | **REVIEW** — ask owner, likely stale arena experiment |
| `arena/024b1175-rayanos` | PR #117 merged `f8c724b` | NO | YES — on `main` | **DELETE** |
| `arena/06372151-rayanos` | no recent PR | NO | Unknown — check commits | **REVIEW** |
| `arena/073e5f31-rayanos` | no recent PR | NO | Unknown | **REVIEW** |
| `arena/0cdb4bf1-rayanos` | PR #116 merged | NO | YES — on `main` | **DELETE** |
| `arena/108846b4-rayanos` | no PR | NO | Unknown | **REVIEW** |
| `arena/12c407be-rayanos` | PR #27 merged 2026-12-02 | NO | YES — early, on `main` via squash | **DELETE** |
| ... (all other `arena/*` follow same pattern — 77 total) | see `gh pr list --state merged --limit 100 --json headRefName,number,mergedAt` | all NO due squash | Most have a merged PR record and are **YES merged-into-main via squash** | **DELETE if PR merged record exists; REVIEW if no PR record** |
| `arena/8702795e-rayanos` (current) | PR #152 merged `c46ed87` 2026-12-06 | NO | YES — tip `97066b7` merged into `c46ed87`; branch can be deleted after this PR lands, but keep until owner merges docs-sync | **KEEP until docs-sync PR merges, then DELETE** |
| `arena/7eb83390-rayanos` | PR #144 merged `0f676a1` + PR #137 etc. | NO | YES — on `main` | **DELETE** |
| `arena/873f7c55-rayanos` | PR #123 merged | NO | YES | **DELETE** |
| `coderabbit/stability-local-fixes` | no PR | NO | Unknown — no merge evidence | **REVIEW** — check if coderabbit still active |
| `dependabot/pip/macubuntu/features/celina/jsonschema-4.26.0` | PR #81 open/merged | NO | KEEP per task | **KEEP — Agent 2 triages** |
| `dependabot/pip/macubuntu/features/celina/model2vec-0.11.0` | — | NO | KEEP | **KEEP — Agent 2 triages** |
| `dependabot/pip/macubuntu/tools/cryptography-50.0.2` | — | NO | KEEP | **KEEP — Agent 2 triages** |
| `dependabot/pip/macubuntu/tools/pycryptodomex-3.24.2` | — | NO | KEEP | **KEEP — Agent 2 triages** |
| `dependabot/pip/macubuntu/tools/pytest-cov-7.1.0` | — | NO | KEEP | **KEEP — Agent 2 triages** |
| `dependabot/*` (5 total) | all have open PRs | NO | — | **KEEP — Agent 2 triages (do NOT delete)** |

**Full branch list (83 on 2026-12-06):** `git branch -r` output:

```
origin/agent3/a3-01-03-05-env-and-timeouts
origin/agent3/b608-and-unit-hardening
origin/agent3/g1-g4-design-revision
origin/agent3/g2-g3-uid
origin/agent3/p1-mypy-no-any-return
origin/agent3/truth-doc-ids
origin/agent3/truth-doc-labels
origin/agent3/w1-w2-wayland-and-stderr
origin/arena/002a87ed-rayanos ... (77 arena/*)
origin/coderabbit/stability-local-fixes
origin/dependabot/pip/macubuntu/features/celina/jsonschema-4.26.0
origin/dependabot/pip/macubuntu/features/celina/model2vec-0.11.0
origin/dependabot/pip/macubuntu/tools/cryptography-50.0.2
origin/dependabot/pip/macubuntu/tools/pycryptodomex-3.24.2
origin/dependabot/pip/macubuntu/tools/pytest-cov-7.1.0
```

**Evidence note:** Because squash merges create a new merge-commit rather than adopting the branch tip, `git branch --merged` reports **only 2** branches as merged (those that were fast-forwarded). The reliable evidence is `gh pr list --state merged` showing a merge commit SHA now on `main` (e.g., `0f676a1` contains `7404d3d` via `538d060`). The table above uses that.

**Action:** Owner approves list; then `gh api -X DELETE /repos/.../git/refs/heads/<branch>` or `git push origin --delete <branch>` for each **DELETE** candidate, in batches. Keep 5 `dependabot/*` untouched.

---

## 5. How to approve and execute

1. Owner reviews this file on PR (docs-only, no code).
2. If approved, a single tidy commit does: `git mv` 15 root files → `docs/history/`, update `docs/history/INDEX.md`, `git mv` or `git rm` pending-tests + tools leftovers, all in one PR labeled `docs(tidy): repo hygiene — moves, not code`.
3. Branch prune is a **separate** post-merge action: `gh pr list --state merged` already confirms most `arena/*`/`agent3/*` are merged; delete via `git push --delete` after owner +1.
4. No deletions occur until this doc is approved — this PR itself deletes nothing.
