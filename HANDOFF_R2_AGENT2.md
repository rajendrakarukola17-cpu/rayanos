# HANDOFF R2 — Agent 2 (Model Supply Chain & Scripts)

Baseline: `792feb9fec32a4a153a4ec0779e62827f536a0ea` (audit baseline; branch
started at de4cb16 and was moved to origin/main 792feb9 before editing —
PR #120's changes do not touch download_models).
Branch: `arena/873f7c55-rayanos`

## Checklist

| ID | Pri | Status | Evidence |
|----|-----|--------|----------|
| RY-03 | P1 | **BLOCKED** (mitigation already on main) | `MANIFEST` count on 792feb9: 32 entries, 32 unpinned, `UNVERIFIED_FILENAMES` lists 32. Pinning requires fetching real files from Hugging Face to compute true SHA-256s; HF is unreachable from this sandbox (probed 000 previously) and inventing hashes is prohibited (R6). Fail-closed mitigation from PR #110 is on main: `--verify-sha` refuses unpinned entries unless `--allow-unpinned`, downloads are atomic via `.part`. Owner action: run `./populate_models.sh --all --verify-sha --allow-unpinned` on a networked host, review computed hashes, then pin them in MANIFEST (download_models.py) in a follow-up PR. |
| NEW-06a | P1 | **FIXED** | Existing unpinned file whose digest differs from its `SHA256SUMS.gear0` record was accepted and the record silently overwritten. Now fail-closed (exit 1, record preserved, delete-file-and-entry is the documented acceptance path). Test `test_existing_file_changed_since_recorded_fails_closed`: FAILED before, passes after. Same compare guards freshly downloaded files before `os.replace`. |
| NEW-06b | P1 | **FIXED** | `urlretrieve` (no timeout) replaced with streaming `urllib.request.urlopen(url, timeout=DOWNLOAD_TIMEOUT_SECONDS=120)` into the `.part` file. Test `test_download_uses_explicit_timeout`: FAILED before, passes after. |
| NEW-06c | P1 | **FIXED** | Manifest approx-size field was unused; a download smaller than half the expected approx size now fails as truncated (`.part` deleted, no dest). Test `test_truncated_download_below_size_floor_fails`: FAILED before, passes after. |
| NEW-06d | P1 | **PARTIALLY MITIGATED / NOT VERIFIED** | URLs still use mutable `resolve/main` — pinning an upstream revision requires knowing a real commit SHA (R6: cannot invent, cannot fetch). Mitigations now in code: pinned entries fail closed on mismatch, unpinned entries are caught by the recorded-hash compare on any later change, and a code comment at the fetch site states this. Full fix lands with RY-03 pinning. |

## Gates (final commit)

- `pytest -q macubuntu/tests/test_download_models.py` — 13 passed (3 new NEW-06 tests RED before, GREEN after).
- Full suite `PYTHONPATH=features/celina pytest -q -W ignore tests/`: **5329 tests, 1 failure, 11 skipped** — the single failure (`test_bandit_ll_is_clean`, B608 at `celina_pkg/telemetry.py:565`) fails identically on the unmodified baseline (verified via `git stash`), so zero new failures.
- `ruff check --select F,E9,B celina_pkg/ tools/ ../../tools/` — All checks passed.
- `ruff format --check celina_pkg/ tools/` — 283 files already formatted.
- `bandit -r macubuntu/features/celina/celina_pkg/download_models.py -ll -q` — exit 0.
- `bash macubuntu/ops/bin/verify_layer.sh` — all gates passed (2 host gates skipped, not a target host).

Environment note: sandbox Python is 3.11 (CI uses 3.12) and tests ran as the
sandbox user with a venv at /tmp/venv (ruff==0.17.6, bandit==1.8.0 pinned).

## Requests to other agents

- **Agent 1/5 (telemetry owner):** `celina_pkg/telemetry.py:565` triggers
  bandit B608 (hardcoded SQL expression) at -ll, failing
  `test_bandit_ll_is_clean` on the baseline. Please parameterize or justify;
  it is the only full-suite failure on 792feb9.

## Found, not fixed

- `docs/STATUS.md` still cites #105 as open/failing-open; #105 is closed and
  fixed by PR #110 (Agent 5's file — doc update requested, not edited here).

## NOT VERIFIED

- Real Hugging Face downloads, real SHA-256 pinning, Git LFS behaviour, and
  `populate_models.sh` end-to-end — all need a networked host.
- Hardware/desktop paths — not a target host.

## Owner decisions needed

- RY-03 unblocking: provision one networked-host run of populate_models.sh
  and approve pinning the resulting 32 hashes (and ideally upstream revision
  pins for NEW-06d) in MANIFEST.

## Addendum (expanded Agent 2 scope: supply chain, CI, installer)

| Item | Status | Evidence |
|---|---|---|
| 1. Release refuses unpinned by default | DONE | `--verify-sha` fails closed on unpinned (PR #110/#123); `--allow-unpinned` now prints a visible "unverified development mode" warning (stderr). populate_models.sh states this honestly. |
| 2. Pin revision + SHA-256 from a real source | TOOLING DONE, VALUES BLOCKED | `macubuntu/tools/pin_models.py` fetches repo commit sha + LFS oid + licence from the HF API. Sandbox run: **0 resolved, 32 BLOCKED** (real URLErrors in `models/pins.proposed.json`). Nothing guessed. |
| 3. Size + format + LFS checks | DONE | Size floor (existing + downloaded), GGUF magic, ONNX protobuf head, LFS-pointer detection; tests added. |
| 4. Re-verify existing; timeouts; resume/cleanup | DONE | Recorded-hash compare (#123) + explicit 120s timeout + Range resume (206 append / 200 restart) + .part cleanup. |
| 5. Licence/provenance manifest | DONE (values NOT VERIFIED offline) | `models/PROVENANCE.md` table for all 32 entries: repo/path, revision BLOCKED, sha BLOCKED, licence NOT VERIFIED — to be filled by the networked pin run. |
| 6. CI | AUDITED | pip-audit clean on all 6 requirements files; `check_tool_pins_sync.py` OK; remaining `|| true` steps are labelled informational (ops-layer preflight/check_deps on non-target runners, baseline.yml failure recorder, ci.yml doctor probe) — the real pytest gate is unmasked since #88. Ruff check/format over celina_pkg+tools: PASS (294 files). |
| 7. Installer prerequisites | DONE | Matrix in stage 00 (sched_ext/btrfs/snapper/grub-btrfs/bwrap-userns/Landlock -> SUPPORTED/DEGRADED/UNSUPPORTED), read-only, never gates, states it is a report not enforcement. `tests/test_prereq_matrix.py`. |
| 8. Dry-run / rollback / data safety | VERIFIED EXISTING | `test_installer_dryrun_rollback.py`, `test_install_uninstall_root.py`, `test_preflight_gates.py` pass on this branch. No new code. |

## Owner decision needed (product)

Default install behaviour while models are unpinned: currently an install
that needs models will find Gear 0 on deterministic fallbacks (honest
`backend_status`), and `populate_models.sh --verify-sha` refuses to fetch.
Options: (a) keep fail-closed + fallbacks (current), (b) installer offers
the explicit `--allow-unpinned` download during setup with the warning
shown to the user, (c) block install until models are pinned. Recommendation:
(a) until the networked pinning run lands, then re-evaluate.

## Review round 2 (PR #123) — disposition

1. Default fail-closed — FIXED. `download_all()` and the CLI with no flags now
   refuse any selected unpinned entry by name; unverified mode requires the
   explicit `--allow-unpinned` opt-in (with its warning). `populate_models.sh`
   already passed `--all --verify-sha` with no opt-in, so it fails closed
   unchanged. Tests: `test_main_no_flags_refuses_unpinned`,
   `test_download_all_default_refuses_unpinned` (6 of the 7 new tests failed
   on bd9a4f0 before this change; the hash-deletion one already passed).
2. Resume — FIXED. `.part` is kept after a transient network error only when
   the entry has a pinned SHA-256 (which also pins the expected size; pinned
   revision is recorded by tools/pin_models.py once RY-03 lands — MANIFEST
   has no revision field yet, NOT VERIFIED). Unpinned entries restart from
   zero. Content-Range is validated against the resume offset; a mismatch or
   HTTP 416 deletes the partial and restarts from zero. Hash/format/size
   failures always delete `.part`. Tests:
   `test_transient_error_keeps_part_only_when_pinned`,
   `test_hash_failure_deletes_part`, `test_content_range_mismatch_restarts_from_zero`,
   `test_416_restarts_from_zero`.
3. `except TypeError` fallback in `main()` — REMOVED. No in-repo caller uses
   the old signature (callers are the CLI itself and populate_models.sh;
   model_health.py imports MANIFEST only), so nothing was named to justify it.
4. Size — FIXED. Pinned entries enforce the exact expected size; unpinned
   entries keep the approx-size floor, which detects gross truncation only —
   it cannot detect a same-size substitution, a wrong-but-complete file, or
   upstream drift (documented in code). Test: `test_pinned_exact_size_enforced`.
5. `tools/unit_hardening_review.py` — EXPLAINED, kept. The change in 096b2e4
   is ruff-format only: one implicitly-concatenated string joined onto one
   line and one set literal reflowed; no logic, strings, or data changed. It
   was the last unformatted file in the `tools/` scope of the format gate.
   Its own suite (tests/test_unit_hardening_review.py) passes.
6. Rebase/Python — branch rebased onto main f8c724b (PR #117). Python 3.12
   is NOT available in this sandbox (3.11.2 only): 3.12 gate run is
   NOT VERIFIED; CI must confirm.
