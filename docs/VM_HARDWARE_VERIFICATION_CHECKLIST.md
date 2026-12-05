# Desktop Audit & Clean Ubuntu 26.04 VM / 8 GB Hardware Verification Checklist (Phase 3)

**Author:** Agent 5 (Independent Verifier & Release)  
**Baseline Audited:** `origin/main @ f8c724bd8ba4e95b35bdd34e0e4510a340938ed1`  
**Status of Real-Hardware / VM Execution (Gate G4):** **`NOT VERIFIED`**  
**Companion Runnable Harness:** [`macubuntu/tools/vm-verification-checklist.sh`](../macubuntu/tools/vm-verification-checklist.sh) *(defaults to `--dry-run`; run live ONLY inside a disposable clean Ubuntu 26.04 LTS VM or dedicated 8 GB test machine)*

---

## Part A — Static Desktop & Hardware Subsystem Audit (Line-by-Line Findings)

Agent 5 does **not** edit product code; all product findings below are recorded with exact `file:line` references for the owning agents.

### 1. `macubuntu/apps/macubuntu-center/` (5,301 LOC across `main.py`, `installer.py`, `backend.py`, `style.css`)
- **Finding D-01 (P1 — Unverified Downloads & `fsync`-per-8KB Stall):** `macubuntu/apps/macubuntu-center/installer.py:100-130` (`download_file()`) enforces `https://` and atomic `.part` rename with a 30s timeout, but performs **zero SHA-256 verification**, **zero `net_policy` SSRF/allowlist check**, and calls `os.fsync()` on every 8 KiB chunk (severe I/O amplification on multi-MB downloads).
- **Finding D-02 (P1 — Unscoped `pkexec rm -rf` Outside Polkit Helper):** `macubuntu/apps/macubuntu-center/installer.py:765-780` (`_run_as_root`) and `824-833` (`_execute_wipe_target`) execute `["pkexec", "rm", "-rf", str(p)]` directly rather than delegating to the scoped Polkit helper annotated in `macubuntu/polkit/org.macubuntu.center.policy` (`/usr/local/libexec/macubuntu-updater-helper`). `_is_safe_absolute_path()` checks `not p.is_symlink()` only on the leaf path, not intermediate symlink parents or an explicit allowlist of macubuntu-owned paths.
- **Finding D-03 (P2 — Placeholder Hostname):** `macubuntu/apps/macubuntu-center/backend.py:228` hardcodes `base_url="http://llama.local"` (non-loopback placeholder hostname).
- **Positive:** `macubuntu/apps/macubuntu-center/main.py:2745-2771` fails closed against unsigned update bundles before calling `pkexec /usr/local/libexec/macubuntu-updater-helper`; `org.macubuntu.center.policy` requires `auth_admin` / `auth_admin_keep` (no `yes` passwordless elevation).

### 2. GNOME Shell Extension (`macubuntu/system/gnome/extensions/celina-island@macubuntu.org/`, 1,410 LOC JS)
- **Finding D-04 (P1 — GNOME 46–49 Runtime Crash Risk & Unscoped D-Bus Approval Card):** `approvalCard.js:34-43` exports `/org/macubuntu/CelinaIsland` (`org.macubuntu.CelinaIsland.RequestApproval`) on the session bus without a matching `<policy>` entry in `macubuntu/system/dbus/org.macubuntu.Celina.conf` and without caller peer-UID verification; line 91 invokes GNOME 50-specific `card.easeAsync(...)` while `metadata.json` declares `shell-version` `"46"`–`"51"` (will throw `TypeError` on Ubuntu 24.04 / GNOME 46).
- **Finding D-05 (P3 — Stale Repo URL):** `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/metadata.json:15` still points to `"https://github.com/raj32/macubuntu"` instead of `https://github.com/rajendrakarukola17-cpu/rayanos`.
- **Positive:** `extension.js:313+`, `dbus.js:313+`, and `choreography.js:245+` implement disciplined `disable()`/`destroy()` teardown (`_destroyed` flags, signal disconnections, timer removal).

### 3. D-Bus (`macubuntu/system/dbus/`, `celina_pkg/dbus_service.py`)
- **Positive:** `org.macubuntu.Celina.conf` and `org.macubuntu.Celina.TierB.conf` use modern session-bus `<policy context="default">` syntax (zero deprecated `at_console` attributes). `celina_pkg/dbus_service.py:409-425` resolves peer UID via `org.freedesktop.DBus.GetConnectionUnixUser` and denies cross-UID callers fail-closed.
- **Gap:** `org.macubuntu.Celina.conf` does not cover `org.macubuntu.CelinaIsland` (see D-04). Live multi-UID cross-session rejection is **`NOT VERIFIED`** (G4).

### 4. Systemd Units (`macubuntu/system/systemd/`, 34 unit/D-Bus files)
- **Verified via `python3 macubuntu/tools/unit_hardening_review.py`:** 34 units audited (31 user, 2 system, 1 D-Bus activation); **0 unexplained findings**; **1 open cross-agent hardening gap**: `macubuntu/system/systemd/celina-approval-broker.service` lacks `SystemCallArchitectures=native`.
- **Caveat:** Offline `systemd-analyze security --offline` scores user units as system units (upper bound only). Live `systemd-analyze security` scores on Ubuntu 26.04 remain **`NOT VERIFIED`** (G4).

### 5. Backup, Rollback & Uninstall (`macubuntu/uninstall.sh`, `macubuntu/ops/bin/rollback.sh`)
- **Finding D-06 (P1 — Broken Directory Removal & Unit Name Typos in `uninstall.sh`):**
  - `macubuntu/uninstall.sh:165`: `run sudo rm -f /etc/macubuntu/` uses `rm -f` (missing `-r`) on a directory, failing when `/etc/macubuntu/` exists.
  - `macubuntu/uninstall.sh:167`: typo `/etc/systemd/system/celina-ebpf-sense.service` — actual unit file is `celina-ebpf-sensor.service`.
  - `macubuntu/uninstall.sh:52`: typo `ydotool.service` — actual unit file is `ydotoold.service`.
  - `macubuntu/uninstall.sh:52-60` and `133-168` omit cleanup of `celina-approval-broker.service`, `celina-npu@.service`, `celina-web-watch@.service`, `celina-web-watch@.timer`, `macubuntu-ram-change.service`, `/etc/dbus-1/session.d/org.macubuntu.Celina*.conf`, `/usr/share/dbus-1/services/org.macubuntu.Celina.service`, and `/usr/share/polkit-1/actions/org.macubuntu.center.policy`.
- **Positive:** Both `uninstall.sh --dry-run` and `ops/bin/rollback.sh --dry-run` default to zero mutations and preserve `~/.config/celina` & `~/.local/share/celina` unless `--purge-data` is explicitly passed.

### 6. Accessibility (`stages/00-preflight.sh`, `stages/45-apps-backups-search.sh`, `celina_pkg/automation.py`)
- **Positive:** `stages/00-preflight.sh:426-435` explicitly audits missing `at-spi2-core.mo` translation catalogs; `celina_pkg/automation.py:289-427` guards `Atspi.get_desktop(0)` with a one-time `RLIMIT_CORE=0` subprocess canary (preventing GLib `g_error()` crash on headless sessions) and resolves integer `Atspi.role_get_name()` enums (`automation.py:775-782`) instead of localized strings.
- **Caveat:** Live Orca screen reader, KMagnifier, and live AT-SPI2 GUI actuation remain **`NOT VERIFIED`** (G4).

### 7. Audit of `macubuntu/tools/hardware-release-gate.sh` (452 lines)
- **Finding H-01 (P1 — Does Not Test `llama-server` / `main_brain` / `dispatch` Switching):** All three gates hardcode `ollama run qwen3:4b` / `qwen3:1.7b` and `systemctl show ollama`; there is zero test of `llama-server` start/stop, port separation (`8080` vs specialist port), or `main_brain.sleep()`/`wake()` under memory pressure.
- **Finding H-02 (P2 — Missing Live `zramctl` & RSS/Swap Time-Series Log):** Line 103 advertises `zramctl + PSI` in `--dry-run`, but the live `run_model_load_gate()` body (lines 116–185) never invokes `zramctl`, `free -m`, or records an RSS/swap time-series log.
- **Finding H-03 (P2 — Incomplete G4 Coverage & Stale `v4.4.0` Header):** Does not exercise reboot persistence, voice end-to-end, cross-session D-Bus authorization, partial-install rollback, or clean uninstall; Gate 4/4 (fresh-user VM test) is print-only instructions; header/messages still reference `v4.4.0`.
- **Positive:** Uses `mktemp` + `EXIT` trap (no predictable `/tmp` files), linear-regression RSS leak slope check (`<= 2.0 MB/h`), `MainPID` + `NRestarts` invariance, and strict 50W+50R SQLite WAL concurrency verification.

---

## Part B — Step-by-Step Clean Ubuntu 26.04 LTS VM & 8 GB Hardware Checklist (G4)

> **Execution Status of All 8 Steps Below:** **`NOT VERIFIED`** (must be run on a real 8 GB Ubuntu 26.04 LTS desktop VM / bare-metal host; attach terminal logs, RSS/swap CSVs, and `journalctl` excerpts before changing G4 from `NOT VERIFIED`).
>
> **VM / Hardware Prerequisites:** Clean Ubuntu 26.04 LTS Desktop (GNOME Wayland), 8 GB RAM (exact 8192 MiB VM cap or 8 GB laptop), 40+ GB disk, non-root sudo user, Python >= 3.12, snapshot taken BEFORE Step 1.

| Step | Scenario | Exact Command(s) | Objective Pass Criterion | Status |
| --- | --- | --- | --- | --- |
| **G4-1** | **Clean Install & Doctor** | `git clone https://github.com/rajendrakarukola17-cpu/rayanos.git && cd rayanos/macubuntu && ./install.sh --dry-run --profile default-8gb && ./install.sh --fail-fast --profile default-8gb && ./install.sh --doctor && ./ops/bin/verify_layer.sh` | Dry-run exits `0` with 0 mutations; live install exits `0`; `--doctor` exits `0` with 0 `FAILED` rows; `verify_layer.sh` exits `0` with **0 skipped host gates**. | **NOT VERIFIED** |
| **G4-2** | **Reboot Persistence** | `sudo reboot` → log back into GNOME Wayland → `systemctl --user is-active celina.service celina-eventd.service && busctl --user status org.macubuntu.Celina && gnome-extensions info celina-island@macubuntu.org && zramctl` | After reboot, `celina.service` & `celina-eventd.service` are `active`, `org.macubuntu.Celina` answers on session bus, `celina-island@macubuntu.org` state is `ENABLED` (zero GNOME Shell JS tracebacks in `journalctl --user -u org.gnome.Shell* --since boot -p err`), and ZRAM swap is active. | **NOT VERIFIED** |
| **G4-3** | **`llama-server` Start / Stop Lifecycle** | `cd ~/rayanos/macubuntu && ./tools/vm-verification-checklist.sh --step llama-lifecycle --live` *(starts `llama-server` on loopback port `8080`, verifies `/health` HTTP 200, runs 1 prompt, stops cleanly, checks `ss -ltnp` & `pgrep -a llama-server`)* | Health returns `200` within startup timeout; single inference returns non-empty response; after `unload()`/`stop()`, **0** orphan `llama-server` PIDs remain and port `8080` is no longer bound. | **NOT VERIFIED** |
| **G4-4** | **Model Switching Under 8 GB Memory Pressure (RSS & Swap Logs)** | `cd ~/rayanos/macubuntu && ./tools/vm-verification-checklist.sh --step memory-pressure --live --log-dir ~/g4-logs && ./tools/hardware-release-gate.sh --test all --minutes 60` | Continuous 1s RSS/swap/PSI CSV log captured (`~/g4-logs/rss-swap-*.csv` via `free -m`, `zramctl`, `/proc/pressure/memory`, `ps -eo pid,rss,vsz,comm`) across Main Brain → `sleep()` → Specialist load on distinct port → `unload()` → `wake()`: **Main Brain & Specialist never coexist at peak RSS**, `gnome-shell` & `celina-eventd` PIDs survive (`kill -0`), `journalctl -u systemd-oomd` shows **0** desktop kills, 60-min soak RSS slope `<= 2.0 MB/h`, 50W+50R `memory.db` has 0 lock errors & WAL `< 10 MB`. | **NOT VERIFIED** |
| **G4-5** | **Voice End-to-End (Wake-Word → ASR → Emotion → Router → TTS)** | `cd ~/rayanos/macubuntu && CELINA_VOICE_REAL=1 PYTHONPATH=features/celina python3 -m celina_pkg.voice --self-test --wav /path/to/test-utterance.wav` *(plus live mic check with PipeWire loopback)* | Real SenseVoice binary transcribes WAV with non-empty text + emotion tag (`voice.last_user_emotion()` populated), router passes `emotion_tag=` to Piper/Svara TTS, output audio WAV is non-empty (`> 4096` bytes), and SQLite `request_log` records `resolved_at` + `latency_ms`. | **NOT VERIFIED** |
| **G4-6** | **Cross-Session / Multi-UID D-Bus Authorization** | Create secondary user `sudo useradd -m -s /bin/bash celina_probe`; run same-UID `busctl --user call org.macubuntu.Celina /org/macubuntu/Celina org.macubuntu.Celina1 GetStatus` AND cross-UID attempt `sudo -u celina_probe DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$(id -u)/bus" busctl call org.macubuntu.Celina /org/macubuntu/Celina org.macubuntu.Celina1 GetStatus` | Same-UID call succeeds with valid JSON; cross-UID call is **rejected fail-closed** (socket `0600` permission denied OR D-Bus `AccessDenied` / `GetConnectionUnixUser` mismatch) and emits zero unintended state mutations. Also verify Tier-2 `AskPrompt` without running `celina-approval-broker.service` returns `"Denied: trusted approval issuer unavailable."`. | **NOT VERIFIED** |
| **G4-7** | **Partial-Install Rollback** | On a fresh VM snapshot: `cd ~/rayanos/macubuntu && ./install.sh --only 00,10,20 --profile default-8gb && ./ops/bin/rollback.sh --dry-run && ./ops/bin/rollback.sh --all --yes` | Partial 3-stage install completes cleanly; rollback dry-run lists exact artifacts with 0 writes; live rollback exits `0`, removes staged files/units, and leaves host bootable and clean. | **NOT VERIFIED** |
| **G4-8** | **Clean Uninstall & Data Purge** | `cd ~/rayanos/macubuntu && ./uninstall.sh --dry-run && ./uninstall.sh && test -d ~/.config/celina && test -d ~/.local/share/celina && ./uninstall.sh --purge-data` → reboot → verify residual state | `--dry-run` exits `0` with 0 deletions; standard `./uninstall.sh` removes units/drop-ins/GNOME extension while **preserving** `~/.config/celina` and `~/.local/share/celina`; `--purge-data` removes Celina state dirs cleanly; after reboot, `systemctl --user list-units 'celina*'` shows 0 active units, `gnome-extensions list` omits `celina-island@macubuntu.org`, and Ubuntu desktop boots cleanly. *(Note: fix Finding D-06 in `uninstall.sh` before running live!)* | **NOT VERIFIED** |
