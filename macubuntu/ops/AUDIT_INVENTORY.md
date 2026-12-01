# AUDIT_INVENTORY — repository inventory before the deploy plan

Generated from the working tree at `152258e` (branch `arena/f9021181-rayanos`).
Scope: **`macubuntu/`** (the actual project). The repository root also holds ~140
loose `macubuntu-*.log`, `.csv`, `.tar.gz` and one-off `*.py` files that are
*outputs* of earlier sessions, not source. They are listed separately at the end.

Every line below is verified against the tree; commands to reproduce are inline.

---

## 0. Shape

```
rayanos/
├── .celina/storage/shared/*.db        ← TRACKED user databases (see AUDIT_SECRETS.md)
├── .config/{celina,systemd}/          ← TRACKED local config   (see AUDIT_SECRETS.md)
├── .gnupg/{pubring,trustdb}.{kbx,gpg} ← TRACKED GPG keyring    (see AUDIT_SECRETS.md)
├── macubuntu/                         ← THE PROJECT (11 MB, 3 000+ files)
│   ├── install.sh                     ← 18-stage orchestrator (entry point #1)
│   ├── uninstall.sh                   ← symmetric teardown (entry point #2)
│   ├── version.toml                   ← single version source (celina 4.4 / release 4.4.0)
│   ├── stages/                        ← 19 pipeline stages (00-preflight … 99-verify)
│   ├── core/{common,detect}.sh        ← shared engine (2 600 lines, no-eval profile loader)
│   ├── features/celina/               ← Celina subsystem (240 python files)
│   ├── system/                        ← drop-ins: 25 units, sshd/udev/modprobe/sysctl/gnome…
│   ├── ops/                           ← NEW: install/rollback/health layer (this branch)
│   ├── tools/                         ← 27 operator scripts (doctor, enroll-mok, build-deb…)
│   ├── tests/                         ← 120+ pytest modules + acceptance/audit suites
│   └── .github/workflows/ci.yml       ← the real CI gate (see §6)
└── README.md                          ← 9 bytes ("# rayanos")
```

---

## 1. Entry points

| Kind | Path | Notes |
| --- | --- | --- |
| Orchestrator | `macubuntu/install.sh` | 519 lines. `--dry-run`, `--profile`, `--only/--skip/--from`, `--rollback`, `--doctor`, `--locale`, `--verify`, `--upgrade`… Exit contract 0/1/2/3 documented in its header. |
| Teardown | `macubuntu/uninstall.sh` | `--dry-run`, `--purge-data`; mirrors every `system/` drop-in. |
| Feature installer | `macubuntu/features/celina/install.sh` | Own venv at `~/.local/share/celina/venv`, hash-pinned deps, wrappers, units. **Called by both stage 70 and `ops/bin/install_features.sh`.** |
| Ops layer (new) | `macubuntu/ops/bin/install_features.sh` | `--core-only`, `--enable <f>`, `--list`, `--status`, `--dry-run`. |
| Operator tools | `macubuntu/tools/{doctor,enroll-mok,build-deb,build-release,hardware-release-gate,experimental-deep-stack}.sh` | `doctor.sh` is exposed as `install.sh --doctor`. |
| GUI installer | `macubuntu/apps/macubuntu-center/installer.py` | Spawns stages; separate surface, not CI-covered. |
| Python CLIs | `celina` (+15 wrappers) created by `features/celina/install.sh` | `celina`, `celly`, `celina-{island,dbus,npu-runner,memory,autonomy,writing-tools,live-text,voice,spotlight,train,turbo,login-save,ocr}` |

**No console_scripts / pyproject entry points.** `macubuntu/pyproject.toml` is
config-only (`[project]` metadata + ruff config); `celina_pkg` is shipped by the
installer as a copied tree, not a wheel.

---

## 2. Pipeline stages (`macubuntu/stages/`)

`00-preflight` `10-base-deps` `20-appearance` `25-desktop-dock` `30-input-typography`
`32-low-latency-kernel` `33-preload` `34-snap-removal` `35-memory-zram`
`40-continuity-audio` `45-apps-backups-search` `46-browser-tuning`
`49-cpu-mitigations-off` `50-power` `55-security-biometrics` `60-extras`
`61-recovery-polish` `70-feature-celina` `99-verify`

Stage 00 is a **hard gate**: it runs a zero-side-effect 7-way tool-parity check
and aborts the whole install even under `--continue-on-error`.

---

## 3. External integrations (what actually gets installed, and where)

| Integration | Installed by | Mechanism | Declared in `ops/` registry |
| --- | --- | --- | --- |
| LocalSend (AirDrop) | `stages/40:22` | **Flatpak** `org.localsend.localsend_app` + autostart `.desktop` | ✅ `airdrop` |
| Shairport-Sync (AirPlay audio) | `stages/40:51` | apt + `shairport-sync-user.service` (enabled) | ✅ `airplay` |
| UxPlay (AirPlay video) | `stages/40:68` | apt **only if `apt-cache show uxplay`**; else manual/pinned source | ✅ `airplay` |
| scrcpy + adb | `stages/40:47` | apt, gated on `ENABLE_ANDROID_MIRROR` | ✅ `iphone-mirror` |
| libimobiledevice / ifuse / usbmuxd | `stages/40:122` | apt (`apt_install_each … \|\| true` — never fails the stage) | ✅ `iphone-mirror` |
| v4l2loopback-dkms → `/dev/video10` | `stages/40:126-132` | DKMS + modprobe; **blocked by Secure Boot until MOK enrolled** | ✅ `iphone-mirror` |
| GSConnect | `stages/40:41` | GNOME extension (`systems/gnome/extensions`) | ❌ not in registry |
| Syncthing / Deskflow / Weylus / KeePassXC / Distrobox / Flatseal | stages 40/60 | apt or flatpak, each behind an `ENABLE_*` flag | ❌ not in registry |

`core/common.sh` defines the enable flags (`ENABLE_AIRPLAY_VIDEO`,
`ENABLE_ANDROID_MIRROR`, `ENABLE_SYNCTHING`, `ENABLE_UNIVERSAL_CONTROL`, …) —
these and the `ops` registry are two separate switches for overlapping work; see
`FIXES.md` F-09.

---

## 4. systemd units (`macubuntu/system/systemd/`, 25 units)

**Templates needing substitution:** `shairport-sync-user.service` (`@AUDIO_BACKEND@`),
`uxplay-user.service`, `ollama-*.conf`, `celina-*` (`%h`).

**Units whose `ExecStart` references a wrapper that `features/celina/install.sh`
never creates** (verified: `make_wrapper` list vs. `ExecStart`):

| Unit | ExecStart | Wrapper created? |
| --- | --- | --- |
| `celina-proactive.service:11` | `~/.local/bin/celina-proactive` | ❌ **missing** (`celina_pkg/proactive/daemon.py` exists; no wrapper) |
| `celina-voice.service:19` | `~/.local/bin/celina-island --voice-daemon` | ⚠️ wrapper exists, but `island_ui.py:1825-1832` only parses `--toggle/--voice/--quit/--auth-anim` — `--voice-daemon` is ignored |
| `celina-npu@.service:27` | `/usr/bin/python3 -m celina_pkg.neural.npu_worker` | ⚠️ runs from the **system** interpreter, not the Celina venv → `ImportError` unless deps are distro-installed |
| `celina-web-watch@.service:11` | `/home/%i/macubuntu/...` | ⚠️ hard-codes a repo checkout path; already flagged in `macubuntu-pending-work.md:35` |

---

## 5. External tool expectations (from `ops/deps.manifest.json`)

python `3.12–3.15` · git `≥2.43` · curl `≥8.5` · jq `≥1.6` · flatpak `≥1.14`
shairport-sync `≥4.3` · uxplay `≥1.69` · scrcpy `≥2.4` · adb `≥34` ·
idevice_id `≥1.3` · ifuse `≥1.1`

These floors are **expectations, not measurements** — none of them has been
verified against a real Ubuntu 26.04 host in this session.

---

## 6. Test & CI surface

* `macubuntu/tests/` — 120+ pytest modules (`test_audit_p0_p1_fixes.py` alone is
  66 KB), `acceptance/`, `audit/`, `selfimprove/`.
* `macubuntu/.github/workflows/ci.yml` — the **real** gate: ruff `S,B,ASYNC`,
  `mypy --strict` on 7 security modules, bandit `-lll`, `pip-audit`,
  `detect-secrets`, config/manifest/version integrity, 7-way tool parity,
  zero-unpinned-reference scan, **zero-side-effect `--dry-run` across 3 profiles
  + 7 flag combos**, `.deb` build, GNOME schema compile, eBPF check.
* `macubuntu/ops/tests/` — **new**: `smoke_test.sh`, `test_ops_layer.sh`
  (57 assertions), run by `ops/bin/verify_layer.sh`.
* Root-level CI (`.github/workflows/`) does **not** exist; GitHub therefore runs
  nothing on this repository today (the project's workflow lives inside
  `macubuntu/` and GitHub only reads `.github/` at the repo root).

---

## 7. Repository-root noise (not source)

136 tracked files outside `macubuntu/`: ~120 `macubuntu-*.log` (up to 143 KB
each), `macubuntu-pending-test-failures.csv`, `macubuntu-reconstruction-manifest.csv`,
`macubuntu-step1-backup.tar.gz` (2.3 MB — a backup archive in version control),
`macubuntu-workspace-*.csv`, and helper scripts (`create_macubuntu_merge_inventory.py`,
`macubuntu-deployment-map.py`, `macubuntu-stability-inventory.py`,
`celina-approval-inventory.py`).

Recommendation: move to a `notes/` or `archive/` folder, or drop — 2.9 MB of the
repo's 11 MB is root-level logs/archives. Not changed in this branch.
