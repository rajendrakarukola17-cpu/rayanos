# DEPLOY — staged rollout & rollback

The deploy plan's five stages (A–E) mapped to commands that exist and are tested
on this branch. Read `README.md` in this folder first for what each script
guarantees.

**Precondition:** run everything as your desktop user (never root), from
`macubuntu/`.

---

## A. Pre-flight gate

```bash
cd macubuntu

./ops/bin/preflight.sh --strict          # host + repo + tracked-secret gate
python3 ops/bin/check_deps.py            # pinned dependency floors
./ops/tests/smoke_test.sh                # per-integration probes
./ops/bin/verify_layer.sh                # the layer's own merge gate (CI runs this)
```

| Result | Meaning |
| --- | --- |
| all exit 0 | cleared for step B |
| `preflight.sh` exit 1 | a blocker (wrong OS, Python < 3.12, **secrets tracked in git**) — fix before continuing |
| `preflight.sh` exit 2 | warnings only, `--strict` promoted them; decide per warning |
| `check_deps.py` exit 1 | a *required* binary is below its floor |

On a non-target host (any non-Ubuntu-26.04 CI box) the OS/Python gates **skip**
instead of failing, so the same command sequence is CI-safe.

## B. Core install

```bash
./ops/bin/install_features.sh --dry-run --core-only   # inspect first: zero writes
./ops/bin/install_features.sh --core-only
```

What happens: `apt` python3/pip/venv (already-present packages are skipped) →
`features/celina/install.sh` (hash-pinned venv, copied package tree, wrappers,
user units) → marker `ops/state/core.installed` → **post-install health gate**
(exit code 4 if it fails).

Verify by hand:

```bash
./ops/bin/health_check.sh
systemctl --user status celina.service celina-eventd.service
~/.local/bin/celina --help
```

## C. Feature rollout — one at a time, gate after each

Order matters only through the registry's `requires`; each command resolves
dependencies itself and is safe to re-run.

```bash
./ops/bin/install_features.sh --enable airdrop
./ops/tests/smoke_test.sh
./ops/bin/health_check.sh

./ops/bin/install_features.sh --enable airplay
./ops/tests/smoke_test.sh
./ops/bin/health_check.sh

./ops/bin/install_features.sh --enable iphone-mirror
./ops/bin/health_check.sh        # /dev/video10 may WARN until reboot + MOK
```

Notes that change the outcome:

* **airplay** — `uxplay` is not in every Ubuntu archive. If apt cannot supply it
  the feature fails closed with a hint pointing at `system/download-locks.sha256`
  (pinned v1.73.7 source). The audio half (`shairport-sync`) still installs; the
  marker is **not** written, so re-running after adding UxPlay completes it.
* **iphone-mirror** — `/dev/video10` requires either a reboot (modprobe drop-ins
  from Stage 40) or MOK enrolment (`tools/enroll-mok.sh`). Until then health
  reports a **WARN**, not a FAIL; everything else about the feature works.
* **airdrop** — LocalSend is a Flatpak GUI app; it has no CLI to probe. The
  feature's live check is `flatpak info --user org.localsend.localsend_app`.

## D. Rollback

```bash
./ops/bin/rollback.sh airplay --dry-run    # show exactly what would go
./ops/bin/rollback.sh airplay              # interactive confirmation
./ops/bin/rollback.sh --all                # everything this layer installed
```

What it will and will not do:

| Will | Will not |
| --- | --- |
| disable + delete units created by the feature's marker | touch markers it did not write |
| `apt-get remove --purge` packages **no other installed feature needs** | purge a package in `OPS_APT_NEVER_REMOVE` (python3, sudo, systemd, gnome-shell…) |
| uninstall Flatpak apps recorded in the marker | delete `~/.local/share/celina` (memory.db, ledger, vault) — needs `--purge-data` + typing `DELETE` twice |
| delete the marker **last**, so an interrupted rollback is resumable | remove the Celina venv unless `--purge-venv` |

A feature still required by another installed feature is **refused**
(`rollback.sh core` while `airplay` exists → exit 1 with the reason).

Full teardown of the stage pipeline is still `./uninstall.sh --dry-run` then
`./uninstall.sh`; the two are complementary, not alternatives.

## E. Post-deploy verification

```bash
./ops/bin/health_check.sh --include-logs    # + recent install-log scan
./ops/bin/health_check.sh --json            # machine-readable, for a dashboard
./install.sh --verify                       # the project's own stage-99 contract
```

Health semantics: **FAIL** = a marker's binary is gone, a live probe fails, a
unit a marker created is missing, `celina_pkg` won't import, or a binary exists
without a marker (drift). **WARN** = unit present but not enabled, `/dev/video10`
absent, apt version below the manifest floor.

---

## Failure playbook

| Symptom | First move |
| --- | --- |
| install exits **3** | environment refused: wrong OS (`OPS_ALLOW_ANY_OS=1` overrides), run as root, or preflight failed |
| install exits **4** | the post-install health gate failed; the failing lines are printed above it |
| install exits **1** | the named feature failed; output says which step (apt / external / unit / post_install). Re-run — it resumes |
| `--status` shows `MARKER=yes LIVE=no` | drift: run `health_check.sh --fix-hint` |
| rollback says "still required by installed feature" | roll back the dependents first (they are listed) |
| apt refused `uxplay` | expected on some releases; install from the pinned source, then re-run the feature |

## What is *not* automated (by design)

1. MOK enrolment / Secure Boot (`tools/enroll-mok.sh` is interactive on purpose).
2. Model pulls beyond the hardware-matched default (`./install.sh --model …`).
3. Apple-ID-adjacent Tier B tooling — runs only via
   `tools/experimental-deep-stack.sh` with an explicit burner-account override.
4. Untracking the root-level secrets (`AUDIT_SECRETS.md` §4) — a history rewrite
   must be a maintainer decision.
