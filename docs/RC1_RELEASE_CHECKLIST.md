# `0.1.0-rc1` Owner Release Gate — Checklist to Tag (from `7e7645e`)

**Current tip:** `7e7645ebb32c39e6c8ccc62736c186e2e25ce929` (`7e7645e`, PR #157 `d8400ea` onto `c4e9569` → `7e7645e`)
**Branch:** `arena/8702795e-rayanos` (docs+LICENSE+tidy, `NOT RELEASE-VERIFIED` holds until you flip)
**Gates on `7e7645e`:** Celina CI `47692552805` `success`, ops-layer `47692552802` `success`, macubuntu Security `47692552801` `success`, CodeQL `47692552854` `success`, Codacy `47692552804` `failure` (non-required). Prior `c4e9569` `47681462624/522/525/517` + `0f676a1` `47668518928` all `success`.

> **Do not tag until all 3 mandatory steps + branch protection are verified. The verdict in `docs/STATUS.md`/`docs/RELEASE_READINESS.md`/`README.md` stays `NOT RELEASE-VERIFIED` + `NO-GO` until you flip it after Step 3.**

---

## 1. Confirm `main` branch protection ruleset (W0-04) is Active — 7 required checks

**Why:** So no PR can land without the 4 core + 3 quality checks. Owner-only.

**Run (owner, on GitHub UI or `gh`):**

```bash
gh api repos/rajendrakarukola17-cpu/rayanos/rulesets --jq '.[] | "\(.name) \(.enforcement) target=\(.target) \(.id)"'
# Expect one ruleset targeting `main` with enforcement `active`, bypass list limited to owner.
gh api repos/rajendrakarukola17-cpu/rayanos/rulesets/ID --jq '.rules[] | "\(.type) \(.parameters)"'
# Required status checks must include (exact jobs):
```

**7 required checks (must be `required` + `strict`):**

1. `Celina CI / test` (from `celina-ci.yml` — runs `ruff` + `bandit` + `mypy --strict` + `pytest`)
2. `Celina CI / lint` (ruff format --check)
3. `Celina CI / security` (bandit)
4. `macubuntu Security, Reliability & Hardware CI / lint-and-security-tests` (from `macubuntu Security` workflow)
5. `ops-layer / macubuntu test suite`
6. `ops-layer / install / rollback / health layer`
7. `CodeQL Advanced / Analyze (python)` (and `javascript`, `actions`, `c-cpp`, `rust` as configured in `codeql.yml`)

**Also require:** `Require pull request before merging` (1 approval), `Block force pushes`, `Restrict deletions`.

**If inactive:** Create it via UI `Settings → Branches → Add branch protection rule` or `gh api POST /repos/.../rulesets` (see `docs/BRANCH_PROTECTION.md`). Do not merge further PRs until `enforcement: active`.

---

## 2. Run the RY-03 model-pinning runbook on a networked machine — no `--allow-unpinned`

**Why:** `models/pins.proposed.json` has 32 `BLOCKED` entries (offline TLS EOF on `7e7645e`); G0 stays `CONDITIONAL` until HF commit hashes are pinned. `_trusted_issuer_available()` must stay `False` until G4.

**Run (on a networked Ubuntu 26.04 machine with Hugging Face access):**

```bash
git fetch origin && git checkout 7e7645e  # or latest main tip after you merge this branch
cat models/RY03_PINNING_RUNBOOK.md        # read exact steps + no --allow-unpinned rule
python3 macubuntu/tools/update_protected_hashes.py --root macubuntu --check  # 6/6 OK before
python3 models/pin_models.py --manifest models/pins.proposed.json --output models/pins.json
# Verify at least one SHA-256 per model is now pinned (not BLOCKED) and matches download-locks.sha256
cat models/pins.json | jq '.[] | .sha256' | head -5
python3 macubuntu/tools/update_protected_hashes.py --root macubuntu --check  # still 6/6
# Commit mirrors the runbook's expected commit message; open PR, wait for 4 core checks green.
```

**Do not:** Run with `--allow-unpinned`, flip `_trusted_issuer_available()` to `True`, or commit unpinned URLs. The PR must show `Celina CI` + `ops-layer` + `macubuntu Security` + `CodeQL` all `success` on the new SHA before this step is `VERIFIED`.

---

## 3. Run the G4 Ubuntu 26.04 VM + 8 GB hardware checklist (including live GNOME 46–49 card, live D-04 foreign-UID, live systemd socket activation)

**Why:** G4 has never passed on real hardware; `NOT VERIFIED` blocks `0.1.0-rc1`. Must include the 3 new live checks.

**Run (on a clean Ubuntu 26.04 LTS VM + 8 GB Intel/AMD desktop, not Docker):**

```bash
git checkout 7e7645e  # must be the same SHA that passed RY-03
cat docs/VM_HARDWARE_VERIFICATION_CHECKLIST.md   # full G4-1..G4-8 steps
bash macubuntu/tools/vm-verification-checklist.sh --dry-run  # expect 0 failures dry-run
sudo bash macubuntu/install.sh --profile minimal --dry-run    # or --profile macos-only per checklist
# Then on real hardware (not dry-run), per-checklist:
# G4-1 install + reboot + G4-2 memory switching RSS/swap logs + G4-3 voice E2E +
# G4-4 cross-UID D-Bus + G4-5 live GNOME 46–49 approval card (44s auto-dismiss on 46, 45s on 50) +
# G4-6 live D-04 foreign-UID rejection (D-Bus GetConnectionCredentials → AccessDenied for other UID) +
# G4-7 live systemd socket activation (celina-approval-broker.socket 0600, LISTEN_FDS, --expected-uid, revoke_all) +
# G4-8 rollback/uninstall + archive logs under macubuntu/gate45-baseline/ (see checklist).
```

**Collect:** `gate45-baseline/` logs, `vm-*.log`, `dmesg` + `oomd` + `broker` + `GNOME` screenshots. Attach to a PR or `docs/history/` — no `N/A — NOT VERIFIED` remains. Until logs exist, `G4` stays `NOT VERIFIED` and `_trusted_issuer_available() == False` (fail-closed).

---

## 4. Optional: align `pytest-cov` to `7.1.0` and configure `CODACY_PROJECT_TOKEN` (or leave Codacy non-required)

**Why not blocking:** `pytest-cov` is `6.0.0` in `macubuntu/tools/requirements-ci.txt` + `macubuntu/requirements-dev.txt` vs `7.1.0` in `macubuntu/tests/audit/requirements-tools.txt`; `check_tool_pins_sync.py` enforces the first two, the third is a separate audit tool (see `docs/STATUS.md#G0`). `Codacy` has failed on every `7e7645e` run with empty SARIF (token not configured) — it is **non-required**.

**If you choose to align (one docs+pin commit before tag):**

```bash
# Edit both files to 7.1.0, then:
python3 macubuntu/ops/bin/check_tool_pins_sync.py  # must pass
pip install -r macubuntu/tools/requirements-ci.txt  # verify no break
```

**If you choose to enable Codacy:** Add `CODACY_PROJECT_TOKEN` to `Settings → Secrets → Actions` (from codacy.com project), re-run workflows — `Codacy Security Scan` should flip `failure` → `success`. Do not make it `required` until it has passed once.

**If you leave as-is:** Document "optional, not blocking `0.1.0-rc1`" in the PR body — this matches `STATUS.md` G0 note.

---

## 5. Flip `NOT RELEASE-VERIFIED` → `RELEASE-VERIFIED` and tag `0.1.0-rc1`

**Only after Steps 1–3 are green on the same SHA.**

**In a final docs-only PR from `main`:**

1. Edit the 3 truth docs to flip the verdict:
   - `docs/STATUS.md`: `Overall Release Verdict: **NOT RELEASE-VERIFIED**` → `**RELEASE-VERIFIED**` (add SHA + date of G4 logs)
   - `docs/RELEASE_READINESS.md`: `Overall Verdict: **NOT RELEASE-VERIFIED**` → `**RELEASE-VERIFIED**` + `Go: 0.x ops+installer` → `GO`
   - `README.md`: `**NOT RELEASE-VERIFIED** — NO-GO` → `**RELEASE-VERIFIED** — GO for 0.1.0-rc1`
2. Keep the gates table: G0 `CONDITIONAL` → `PASS` (once RY-03 32 pinned), G4 `NOT VERIFIED` → `VERIFIED` (once logs attached).
3. Merge the PR (requires the 7 checks from Step 1 to be green).

**Tag:**

```bash
git checkout main && git pull origin main  # SHA must be the RY-03+G4 SHA
git tag -a 0.1.0-rc1 -m "0.1.0-rc1: ops+installer+Celina read-only, actuation fail-closed. G0 RY-03 32 pinned, G4 VM+8GB logs. Branch protection 7 checks active. See docs/RC1_RELEASE_CHECKLIST.md."
git push origin 0.1.0-rc1
gh release create 0.1.0-rc1 --title "0.1.0-rc1 (ops+installer+read-only)" --notes "See docs/RELEASE_READINESS.md + docs/STATUS.md at tag. G4 logs: gate45-baseline/. Actuation remains fail-closed."
```

**After tag:** `docs/decisions/WAVE-0-DECISIONS.md` W0-01→W0-04 remain, `docs/decisions/LICENSE_PROVENANCE.md` provenance NOT ESTABLISHED stays, next lane is `1.0.0` (Celina actuation + G4 live re-check).

