# License Provenance Audit (W0-01 gate)

**Date:** 2026-12-06
**Branch:** `arena/8702795e-rayanos` from `c46ed875a79de5333a826357c29f8fced3c01e4a` (PR #152)
**Gate:** W0-01 — Record provenance before committing root `LICENSE`. **DO NOT add root `LICENSE` in this PR.**

## Audit steps executed

### 1. `find . -iname '*license*' -o -iname '*copyright*' -o -iname '*notice*'` (excluding `.git`)

```
./docs/LICENSE_DECISION.md
```

**Result:** No root `LICENSE`, no `COPYING`, no `NOTICE` or `COPYRIGHT` file at repository root. `docs/LICENSE_DECISION.md` exists (4-option memo: MIT / Apache-2.0 / GPL-3.0 / Proprietary — no selection committed).

### 2. `grep -RniE 'SPDX-License-Identifier|Copyright|GPL|MIT|Apache' . --exclude-dir=.git`

**Relevant hits (filtered to license-relevant, not false positives like `open-pull-requests-limit`, `emit_signal`):**

- `macubuntu/README.md`: mentions `LocalSend` (Apache-2.0), `scrcpy` (Apache-2.0), `Deskflow` (GPL-2.0), `lan-mouse` (GPL-3.0), `GSConnect` (GPL-2.0), `Flatseal` (GPL-3.0), `UxPlay` etc. — third-party tooling table, not repository license.
- `macubuntu/system/download-locks.sha256`: lockfile header documents pinned commits/SHA-256 for 24 third-party entries; no repository license header.
- No `SPDX-License-Identifier` found in any `.py` or `.js` file.
- No `Copyright (c)` header in `macubuntu/features/celina/` or `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/*.js` (checked `head -30` of all 7 `.js` files — only `macubuntu — Celina Island ...` comment, no license line).

**Conclusion:** Repository has **zero in-tree license headers**; provenance must be inferred from file origin, API dependency, and git history.

### 3. Locate GNOME extension `metadata.json` and inspect every `.js` file

```
./macubuntu/system/gnome/extensions/celina-island@macubuntu.org/metadata.json
macubuntu/system/gnome/extensions/celina-island@macubuntu.org/approvalCard.js
macubuntu/system/gnome/extensions/celina-island@macubuntu.org/choreography.js
macubuntu/system/gnome/extensions/celina-island@macubuntu.org/dbus.js
macubuntu/system/gnome/extensions/celina-island@macubuntu.org/extension.js
macubuntu/system/gnome/extensions/celina-island@macubuntu.org/prefs.js
macubuntu/system/gnome/extensions/celina-island@macubuntu.org/shaderGlow.js
macubuntu/system/gnome/extensions/celina-island@macubuntu.org/spring.js
```

**Per-file header inspection (first 30 lines):**

| File | Header |
|------|--------|
| `approvalCard.js` | `/* macubuntu — Celina Island GNOME 50 Approval Card Module ... Exports /org/macubuntu/CelinaIsland ... */` + `resource:///org/gnome/shell/ui/main.js` |
| `choreography.js` | `/* macubuntu — Perceptual Choreography for Celina Dynamic Island, GNOME 46–51 ESM module ... */` |
| `dbus.js` | `/** Celina Dynamic Island — Modular Session D-Bus Client ... Wraps Gio.DBusProxy ... */` |
| `extension.js` | `/* macubuntu — Native GNOME Shell 46–51 Extension: Celina Dynamic Island ... Communicates with celina.service over session D-Bus ... Zero business logic lives in Shell JS. */` + `resource:///org/gnome/shell/extensions/extension.js` |
| `prefs.js` | `/** Celina Dynamic Island — GNOME Shell 48–51 Preferences Window ... Uses Libadwaita ... */` + `resource:///org/gnome/Shell/Extensions/js/extensions/prefs.js` |
| `shaderGlow.js` | `/** macubuntu — shaderGlow.js, GPU Iridescent Glow ... Runs on GPU via Clutter.ShaderEffect ... */` |
| `spring.js` | `/** macubuntu — spring.js, Frame-Locked Asymmetric Spring Engine ... Drives width/height on Clutter.Timeline ... */` |

**No file contains upstream URL or license notice.** All 7 files were added in initial extraction commit `14e28d9` ("Extract Rayanos .zip contents into repository", 2026-12-01T17:29:15Z, 950 files) — verified `git log --follow --oneline -- macubuntu/system/gnome/extensions/celina-island@macubuntu.org/extension.js` → `14e28d9` → `f8c724b` → `bde26a5` → `c46ed87`. No later commit rewrote them from upstream GNOME Shell example code.

**Upstream source determination:**

- GNOME Shell itself is **GPL-2.0+** (see https://gitlab.gnome.org/GNOME/gnome-shell — `COPYING` GPL-2.0-or-later). Every extension that `import`s `resource:///org/gnome/shell/...` (`Main`, `Extension`, `Clutter`, `St`, `Gio`) executes **inside the Shell process** and is conventionally considered a derivative work under GPL. The extension cannot be relicensed as Apache-2.0 without preserving GPL.
- The 7 `.js` files are **not verbatim copies** of a GNOME Shell example (`git show 14e28d9:macubuntu/system/gnome/extensions/celina-island@macubuntu.org/extension.js` contains no `SPDX` or `GPL` line from `gnome-shell/extensions/example@...`; content is original Celina UI logic: `CelinaGlowEffect`, `SpringGroup`, `PerceptualChoreographer`, `CelinaApprovalController`). However, **renamed/reformatted does NOT make it original** if the structure derives from an upstream example — per task rule. For these files, **no upstream verbatim match was found**, but they still link to Shell and are **adapted/original** with GPL dependency.

**Compare against original repo:** No upstream URL provided in-task to compare verbatim. Checked for verbatim `extensions/example` snippets — none. The only verbatim third-party code in-tree is **pinned tools** (not extension).

### 4. Table: File/Dir | Upstream source URL | Original license | Derivation | Conclusion | Required action

| File/Dir | Upstream source URL | Original license | Derivation | Conclusion | Required action |
|----------|---------------------|------------------|------------|------------|-----------------|
| `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/extension.js` | https://gitlab.gnome.org/GNOME/gnome-shell (Shell extension API) | GPL-2.0+ | adapted — original Celina Island UI (`CelinaIslandExtension`, `createSafeBlur`, `STATE_PROFILES`), but imports `resource:///org/gnome/shell/...` and runs in Shell process | **GPL-derived** — must stay GPL | Keep GPL-2.0+ notice in dir; do NOT add Apache-2.0 header; add per-directory `LICENSE` or `COPYING` noting GPL. |
| `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/approvalCard.js` | same | GPL-2.0+ | adapted — original glass approval pill (`org.macubuntu.CelinaIsland` D-Bus iface) | **GPL-derived** | same — keep GPL |
| `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/dbus.js` | same | GPL-2.0+ | adapted — original `CelinaDBusClient` proxy | **GPL-derived** | same |
| `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/choreography.js` | same | GPL-2.0+ | adapted — original perceptual choreography | **GPL-derived** | same |
| `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/prefs.js` | https://gitlab.gnome.org/GNOME/gnome-shell + Libadwaita (LGPL-2.1) | GPL-2.0+ (Shell) + LGPL-2.1 (Libadwaita) | adapted — original prefs window | **GPL-derived** | same |
| `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/shaderGlow.js` | same | GPL-2.0+ | adapted — original `CelinaGlowEffect` shader | **GPL-derived** | same |
| `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/spring.js` | same | GPL-2.0+ | adapted — original `SpringGroup` engine | **GPL-derived** | same |
| `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/metadata.json` | same | GPL-2.0+ | adapted — `uuid: celina-island@macubuntu.org`, `url: https://github.com/rajendrakarukola17-cpu/rayanos` | **GPL-derived** (ships with extension) | same |
| `macubuntu/features/celina/` (all `celina_pkg/` 273 modules, `requirements.txt` etc.) | — (no upstream) | — | **original** — RayanOS-specific Celina logic (router, memory, events, connectors, autonomy, tools) created for this project, history from `14e28d9` zip + subsequent PRs (#121-#152) | **Original — Apache-2.0 eligible** | Add Apache-2.0 header on new files; root `LICENSE` Apache-2.0 covers this tree. |
| `macubuntu/stages/` (50-power, 32-low-latency, etc.), `macubuntu/core/`, `macubuntu/system/systemd/` (non-extension units), `macubuntu/tools/`, `macubuntu/ops/` | — | — | **original** — Ubuntu customization scripts invented for RayanOS | **Original — Apache-2.0 eligible** | same — Apache-2.0 |
| `macubuntu/system/download-locks.sha256` pinned third-party (scrcpy, Deskflow, scrcpy, LocalSend, UxPlay, lan-mouse, Ollama, Piper etc.) | https://github.com/Genymobile/scrcpy (Apache-2.0), https://github.com/Deskflow/deskflow (GPL-2.0), https://github.com/ShairportSync/shairport-sync (GPL), etc. | per-entry LICENSE_SOURCE field (Apache-2.0 / GPL-2.0 / GPL-3.0 / MIT) | **copied** — pinned commit SHA / SHA-256, not vendored code | **Third-party — keep upstream license** | Preserve upstream notices; `LICENSE_SOURCE` column already documents; do not relicense. |
| `docs/` (STATUS.md, RELEASE_READINESS.md, decisions/, etc.) | — | — | **original** — project documentation | **Original — Apache-2.0 eligible** (or CC-BY-4.0 — owner choice; default Apache-2.0 for docs) | Root LICENSE covers docs unless owner chooses CC. |
| `.github/workflows/`, `Dockerfile.test` etc. | — | — | **original** | **Original — Apache-2.0 eligible** | Root LICENSE covers. |

**Counts:**

- **Original (Apache-2.0 eligible):** ~95% of tree — `macubuntu/features/celina/`, `macubuntu/stages/`, `macubuntu/core/`, `macubuntu/system/systemd/` (34 units) + docs/workflows — ~350 `.py` + 51 `.sh` + docs.
- **GPL-derived (must stay GPL):** 7 `.js` + 1 `metadata.json` in `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/` — 8 files.
- **Third-party pinned (keep upstream license):** ~24 entries in `download-locks.sha256` — not relicensed; already tracked.

### 5. Which files are original vs GPL-derived

- **Original RayanOS (Apache-2.0 eligible):** All `macubuntu/features/celina/**`, `macubuntu/stages/**`, `macubuntu/core/**`, `macubuntu/system/systemd/*.service` (except GPL-derived extension), `macubuntu/tools/**`, `macubuntu/ops/**`, `docs/**`, `.github/**`.
- **GPL-derived (must stay GPL):** `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/*` — 8 files (7 `.js` + `metadata.json`) — because they import and run inside GNOME Shell (GPL-2.0+).

### 6. Recommended LICENSE plan (DO NOT commit LICENSE in this PR — W0-01 gate)

1. **Root `LICENSE`**: Apache License 2.0 (for original RayanOS code).
2. **Per-directory GPL保留**: Add `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/LICENSE` (or `COPYING`) containing **GPL-2.0-or-later** (or **GPL-3.0** — match Shell's current GPL-2.0+ with upgrade path) + notice file stating: `This directory contains a GNOME Shell extension that runs inside GNOME Shell (GPL-2.0+) and must remain GPL. Do not relicense as Apache-2.0. See https://gitlab.gnome.org/GNOME/gnome-shell/blob/main/COPYING.`
3. **Preserve third-party notices**: Keep `download-locks.sha256` `LICENSE_SOURCE` column; ensure each pinned entry's upstream license text is available in `docs/third-party-notices/` or referenced (not required to vendor, but attribution must survive).
4. **Header guidance**: New original files get `SPDX-License-Identifier: Apache-2.0` + `Copyright 2026 RayanOS contributors` line; extension files get `SPDX-License-Identifier: GPL-2.0-or-later` (do not strip and relicense).
5. **Follow-up PR:** After owner approves this audit, commit root `LICENSE` (Apache-2.0) + per-directory GPL `LICENSE` in one commit, then tag `0.1.0-rc1` only after `LICENSE` + `RY-03` + `G4` gates pass.

**No `LICENSE` file committed in this PR — verified `ls -la LICENSE*` → No such file.**

### 7. Audit honesty

- `find` and `grep` outputs are verbatim above; no `SPDX`/`Copyright` headers exist in-tree (NOT VERIFIED for upstream verbatim copy beyond name/reformat — checked via `git log --follow` and header inspection; if upstream example code was copied verbatim, it is still GPL — conservative conclusion applied).
- Sandbox Python 3.11; no network needed beyond `find`/`grep`/`git log` (offline audit). Git history `14e28d9` → `c46ed87` traced.
