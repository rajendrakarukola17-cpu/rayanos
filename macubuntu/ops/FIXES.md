# FIXES — prioritized fix backlog

Only issues **verified in this tree** are listed. Each row names the file and
line where the defect lives, so an agent can act without re-auditing.
Severity: **blocker** (breaks deploy) · **high** (silent wrong behaviour) ·
**medium** (operational risk) · **low** (hygiene).

Status: `fixed` = addressed on this branch · `open` = needs a maintainer
decision or a change outside this layer.

---

## Blockers

| ID | Severity | Area | Root cause | Fix | Files | Status |
| --- | --- | --- | --- | --- | --- | --- |
| F-01 | blocker | Celina install | `features/celina/install.sh:188` looks for units at `${CELINA_DIR}/system/systemd/<unit>.service`, but the units live at `macubuntu/system/systemd/`. Every unit is "missing", so `fail()` fires. | Join to the repo root (`$REPO_DIR/../system/systemd`), or accept both paths. | `features/celina/install.sh:186-200` | **open** (worked around in `ops/`: it renders the units it needs from the correct path) |
| F-02 | blocker | Celina install | Same block: `sed -e "s|%h|${HOME}|g"` substitutes `%h` **before** the venv-python rule that also starts with `%h` (`:193`), so the second `-e` can never match. | Reverse the `-e` order, or substitute the venv path first. | `features/celina/install.sh:191-193` | **open** |
| F-03 | blocker | Deploy plan | `install.sh --core-only/--enable` did not exist; the deploy plan referenced flags the repo never had. | Added `ops/bin/install_features.sh` with the full verb set, registry-driven. | `ops/bin/install_features.sh` | **fixed** |
| F-04 | blocker | CI | The only workflow is `macubuntu/.github/workflows/ci.yml`; GitHub reads `.github/` **at the repo root**, so nothing runs on push today. | Add a root workflow that runs `macubuntu/ops/bin/verify_layer.sh` (and optionally the in-tree suite with `working-directory: macubuntu`). | `.github/workflows/` (absent) | **open** |
| F-05 | blocker | Secrets | GPG keyring, Celina `memory.db` (28 real rows), evidence anchors and local config are **tracked at the repo root**. | See `AUDIT_SECRETS.md` §4: untrack + rotate + history rewrite. | `.gnupg/`, `.celina/`, `.config/` | **open** (detector added: `ops/bin/preflight.sh` now fails on this) |

## High

| ID | Severity | Area | Root cause | Fix | Files | Status |
| --- | --- | --- | --- | --- | --- | --- |
| F-06 | high | Units | `celina-proactive.service:11` runs `~/.local/bin/celina-proactive`, which `features/celina/install.sh` never creates (`make_wrapper` list at `:159-171`). The unit can only crash-loop. | Add `make_wrapper celina-proactive celina_pkg.proactive.daemon` (+ `--daemon` flag support) or delete the unit. | `system/systemd/celina-proactive.service`, `features/celina/install.sh` | **open** |
| F-07 | high | Units | `celina-npu@.service:27` and `celina-web-watch@.service:11` run `/usr/bin/python3` with `celina_pkg` on the path — the **system** interpreter, which does not have the pinned deps and is PEP 668-managed. | Run through the Celina venv (`%h/.local/share/celina/venv/bin/python3`), as the other units do. | both units | **open** |
| F-08 | high | Installed unit | `celina-voice.service:19` passes `--voice-daemon`, but `island_ui.py:1825-1832` only understands `--toggle/--voice/--quit/--auth-anim`. The flag is silently ignored. | Implement `--voice-daemon` or change the unit to `--voice`. | `system/systemd/celina-voice.service`, `celina_pkg/island_ui.py` | **open** |
| F-09 | high | Consistency | Two independent switches for the same features: `ENABLE_*` in `core/common.sh:245-300` (stages) and the new `ops` registry. Enabling a feature in one place leaves the other unaware → real drift risk. | Make stage 40 read `ops/features.registry.json` for its package lists, or generate the `ENABLE_*` defaults *from* the registry. | `core/common.sh`, `stages/40-continuity-audio.sh` | **open** (documented in `ops/README.md`) |
| F-10 | high | Silent failure | `stages/40-continuity-audio.sh:122` installs `libimobiledevice-utils ifuse usbmuxd v4l2loopback-dkms …` with `\|\| true`. A total apt failure is swallowed and stage 40 still exits 0. | Route through `record_manual`/`record_fail` so a failed install is visible in the run summary. | `stages/40-continuity-audio.sh:115-132` | **open** |
| F-11 | high | Embedded HTTP | `celina_pkg/embeddings.py` issues raw `requests.post` with **no retry and no backoff** (`:389` offload, `:286` embed). Transient 5xx ⇒ silent fallback to a weaker backend for the whole cooldown window. | Reuse the bounded-retry helper already in `connectors/base.py:380-460` (`_http_request`, 3 attempts on 429/5xx) instead of calling `requests` directly. | `celina_pkg/embeddings.py` | **open** |
| F-12 | high | Advisory | The Celina spec in the deploy plan described `uvicorn celina_pkg.api:app`, FastAPI and pydantic as core. Celina is a D-Bus daemon; there is no `api.py`. Following that spec would add an unauthenticated HTTP surface. | Kept D-Bus. `ops/bin/health_check.sh` now **fails** if `fastapi/uvicorn/pydantic/starlette` ever appear in the registry or manifest. | `ops/features.registry.json`, `ops/bin/health_check.sh` | **fixed** |

## Medium

| ID | Severity | Area | Root cause | Fix | Files | Status |
| --- | --- | --- | --- | --- | --- | --- |
| F-13 | medium | Rollback | `install.sh --rollback` restores stage snapshots, but nothing reverses *feature* installs (apt packages, flatpak apps, rendered units). | `ops/bin/rollback.sh` — marker-driven, dependent-aware, apt-in-use aware, protected floor. | `ops/bin/rollback.sh` | **fixed** |
| F-14 | medium | Health | No post-deploy gate existed; a half-installed feature looked identical to a working one. | `ops/bin/health_check.sh` (FAIL/WARN/PASS, drift detection, `--json`, `--quiet`). | `ops/bin/health_check.sh` | **fixed** |
| F-15 | medium | Dependencies | Only `pip-audit` on requirements existed; nothing validated the *host* (binaries, versions, OS). | `ops/bin/preflight.sh` + `ops/deps.manifest.json` + `ops/bin/check_deps.py`. | `ops/bin/*`, `ops/deps.manifest.json` | **fixed** |
| F-16 | medium | Docs | Root `README.md` is 9 bytes; the real documentation is `macubuntu/README.md` and is not discoverable. | Do **not** overwrite the project README — add a root pointer (next commit) that links to `macubuntu/` and the ops layer. | `README.md` | **fixed in follow-up commit** |
| F-17 | medium | Repo hygiene | 136 tracked files outside `macubuntu/`: ~120 logs (≤143 KB each), 2.3 MB `macubuntu-step1-backup.tar.gz`, ad-hoc inventory scripts. 2.9 MB of an 11 MB repo. | Move to `notes/` or drop. Not done: moving 136 paths would break references in `macubuntu-reconstruction-manifest.csv`. | repo root | **open** |
| F-18 | medium | Units | `celina-web-watch.timer` has no `Unit=`; the matching unit is `celina-web-watch@.service` (needs an instance). Already tracked in `macubuntu-pending-work.md:35`. | Explicit opt-in model; do not enable by default. | `system/systemd/celina-web-watch.*` | **open** (pre-existing) |
| F-19 | medium | apt | `stages/40:47` installs `scrcpy` whenever `ENABLE_ANDROID_MIRROR` is on, but `99-verify` treats scrcpy as an *Android* mirror while the deploy plan calls the feature `iphone-mirror`. Naming implies iPhone support that scrcpy does not provide (iOS devices are handled by libimobiledevice/ifuse instead). | Keep the registry name `iphone-mirror` (deploy-plan compatibility) but document: scrcpy = Android, ifuse/libimobiledevice = iPhone. | `ops/features.registry.json` (`notes`) | **fixed** (documented) |

## Low

| ID | Severity | Area | Root cause | Fix | Files | Status |
| --- | --- | --- | --- | --- | --- | --- |
| F-20 | low | Installer UX | `features/celina/install.sh:15` sets `set -uo pipefail` **without `-e`**, so a failing `run` continues unless `fail()` is called; several `run` calls are unguarded. | Add `-e` with explicit `\|\| fail` on the intended-tolerated commands. | `features/celina/install.sh` | **open** |
| F-21 | low | CI | `macubuntu/.github/workflows/ci.yml` installs `pytest pytest-cov …` unpinned, contradicting the repo's own P4-D5 "zero unpinned" rule. | Pin CI tool versions in a `ci-requirements.txt` (mirrors `tools/requirements-tier-b.lock`). | `macubuntu/.github/workflows/ci.yml` | **open** |
| F-22 | low | Template | `features/celina/config/env.template` ships `OPENROUTER_API_KEY="PASTE_YOUR_KEY_HERE"`; a user can mistake it for a working default. | Use an empty string like every other key. | `features/celina/config/env.template` | **open** |
| F-23 | low | Backups | `macubuntu-step1-backup.tar.gz` (2.3 MB) is versioned. | Store outside git (release asset) or drop. | repo root | **open** |
| F-24 | low | Installer exits | `install.sh` exit code 3 means "rollback completed"; tooling that treats non-zero as failure cannot distinguish it from an error. | Documented in `install.sh` header already; leave, but callers must special-case 3. | `install.sh:10` | **n/a** |

---

## Already committed on this branch

Everything marked **fixed** above, plus `ops/README.md` (deviations table),
`ops/AUDIT_INVENTORY.md`, `ops/AUDIT_SECRETS.md`, and the `.gitignore` additions
(`ops/state/`, `ops/logs/`, `macubuntu/logs/`, `macubuntu/state/`, `.gnupg/`).

## Verification hooks

```bash
./macubuntu/ops/bin/preflight.sh          # host + repo shape + tracked secrets
python3 macubuntu/ops/bin/check_deps.py   # dependency floors
./macubuntu/ops/tests/smoke_test.sh       # integrations
./macubuntu/ops/bin/verify_layer.sh       # the layer's own merge gate
```
