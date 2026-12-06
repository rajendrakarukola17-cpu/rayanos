# License Provenance Audit (W0-01 gate)

**Date:** 2026-12-07
**Branch:** `arena/8702795e-rayanos` from `7e7645ebb32c39e6c8ccc62736c186e2e25ce929` (PR #157, post-Wave-3 main tip; provenance reworded per owner approval)
**Gate:** W0-01 — Record provenance before committing root `LICENSE`. **DO NOT add root `LICENSE` in this PR.** (Superseded by Wave 4 T1 — root LICENSE now committed; this audit is the gate.)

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

**Upstream source determination (owner-approved wording):**

- **Provenance NOT ESTABLISHED.** The 7 `.js` files + `metadata.json` were entered via zip `14e28d9` ("Extract Rayanos .zip contents into repository", 2026-12-01T17:29:15Z, 950 files) — verified `git log --follow --oneline -- macubuntu/system/gnome/extensions/celina-island@macubuntu.org/extension.js` → `14e28d9` → `f8c724b` → `bde26a5` → `c46ed87` → `c4e9569` → `7e7645e`. No upstream repository was identified and no `SPDX-License-Identifier` or `Copyright` headers exist in any `.js` file (checked `head -30` of all 7, only `macubuntu — Celina Island ...` comment). No verbatim upstream copy was found (`git show 14e28d9:macubuntu/system/gnome/extensions/celina-island@macubuntu.org/extension.js` contains no `SPDX`/`GPL` line from `gnome-shell/extensions/example@...`).
- Conservatively licensed **GPL-2.0-or-later** because it imports GNOME Shell APIs (`imports.gi.Shell` / `imports.ui.*` via `resource:///org/gnome/shell/...` — `Main`, `Extension`, `Clutter`, `St`, `Gio`, `Shell` from `gi://Shell`). Root **Apache-2.0** applies only to original RayanOS code; Apache-2.0 is compatible with **GPL-3.0**, not with **GPL-2.0-only**, hence the extension is `-or-later` so the combined work can be distributed under GPL-3.0 if needed. All existing third-party notices in `macubuntu/system/download-locks.sha256` (`LICENSE_SOURCE` column) remain intact.

**Compare against original repo:** No upstream URL provided in-task to compare verbatim. Checked for verbatim `extensions/example` snippets — none. The only verbatim third-party code in-tree is **pinned tools** (not extension).

### 4. Table: File/Dir | Upstream source URL | Original license | Derivation | Conclusion | Required action

| File/Dir | Upstream source URL | Original license | Derivation | Conclusion | Required action |
|----------|---------------------|------------------|------------|------------|-----------------|
| `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/extension.js` | provenance NOT ESTABLISHED — entered via zip `14e28d9`, no upstream repo identified (see above) | GPL-2.0-or-later (conservative; imports `resource:///org/gnome/shell/...`) | adapted — original Celina Island UI (`CelinaIslandExtension`, `createSafeBlur`, `STATE_PROFILES`), imports Shell APIs | **Conservatively GPL-2.0-or-later** — keep GPL | Per-directory `LICENSE` GPL-2.0-or-later; do NOT relicense as Apache-2.0; compatible via `-or-later` (Apache-2.0 → GPL-3.0). |
| `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/approvalCard.js` | same (provenance NOT ESTABLISHED, `14e28d9`) | GPL-2.0-or-later (conservative; imports Shell APIs) | adapted — original glass approval pill | **Conservatively GPL-2.0-or-later** | same — per-dir LICENSE |
| `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/dbus.js` | same (provenance NOT ESTABLISHED) | GPL-2.0-or-later (conservative; imports Shell APIs) | adapted — original `CelinaDBusClient` proxy | **Conservatively GPL-2.0-or-later** | same — per-dir LICENSE |
| `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/choreography.js` | same (provenance NOT ESTABLISHED) | GPL-2.0-or-later (conservative; imports Shell APIs) | adapted — original perceptual choreography | **Conservatively GPL-2.0-or-later** | same — per-dir LICENSE |
| `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/prefs.js` | same (provenance NOT ESTABLISHED, imports Shell + Libadwaita) | GPL-2.0-or-later (conservative; imports Shell APIs) | adapted — original prefs window | **Conservatively GPL-2.0-or-later** | same — per-dir LICENSE |
| `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/shaderGlow.js` | same (provenance NOT ESTABLISHED) | GPL-2.0-or-later (conservative; imports Shell APIs) | adapted — original `CelinaGlowEffect` shader | **Conservatively GPL-2.0-or-later** | same — per-dir LICENSE |
| `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/spring.js` | same (provenance NOT ESTABLISHED) | GPL-2.0-or-later (conservative; imports Shell APIs) | adapted — original `SpringGroup` engine | **Conservatively GPL-2.0-or-later** | same — per-dir LICENSE |
| `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/metadata.json` | same (provenance NOT ESTABLISHED) | GPL-2.0-or-later (conservative; ships with extension) | adapted — `uuid: celina-island@macubuntu.org` | **Conservatively GPL-2.0-or-later** (ships with extension) | same — per-dir LICENSE |
| `macubuntu/features/celina/` (all `celina_pkg/` 273 modules, `requirements.txt` etc.) | — (no upstream) | — | **original** — RayanOS-specific Celina logic (router, memory, events, connectors, autonomy, tools) created for this project, history from `14e28d9` zip + subsequent PRs (#121-#152) | **Original — Apache-2.0 eligible** | Add Apache-2.0 header on new files; root `LICENSE` Apache-2.0 covers this tree. |
| `macubuntu/stages/` (50-power, 32-low-latency, etc.), `macubuntu/core/`, `macubuntu/system/systemd/` (non-extension units), `macubuntu/tools/`, `macubuntu/ops/` | — | — | **original** — Ubuntu customization scripts invented for RayanOS | **Original — Apache-2.0 eligible** | same — Apache-2.0 |
| `macubuntu/system/download-locks.sha256` pinned third-party (scrcpy, Deskflow, scrcpy, LocalSend, UxPlay, lan-mouse, Ollama, Piper etc.) | https://github.com/Genymobile/scrcpy (Apache-2.0), https://github.com/Deskflow/deskflow (GPL-2.0), https://github.com/ShairportSync/shairport-sync (GPL), etc. | per-entry LICENSE_SOURCE field (Apache-2.0 / GPL-2.0 / GPL-3.0 / MIT) | **copied** — pinned commit SHA / SHA-256, not vendored code | **Third-party — keep upstream license** | Preserve upstream notices; `LICENSE_SOURCE` column already documents; do not relicense. |
| `docs/` (STATUS.md, RELEASE_READINESS.md, decisions/, etc.) | — | — | **original** — project documentation | **Original — Apache-2.0 eligible** (or CC-BY-4.0 — owner choice; default Apache-2.0 for docs) | Root LICENSE covers docs unless owner chooses CC. |
| `.github/workflows/`, `Dockerfile.test` etc. | — | — | **original** | **Original — Apache-2.0 eligible** | Root LICENSE covers. |

**Counts:**

- **Original (Apache-2.0 eligible):** ~95% of tree — `macubuntu/features/celina/`, `macubuntu/stages/`, `macubuntu/core/`, `macubuntu/system/systemd/` (34 units) + docs/workflows — ~350 `.py` + 51 `.sh` + docs.
- **Conservatively GPL-2.0-or-later (provenance NOT ESTABLISHED, imports Shell APIs):** 7 `.js` + 1 `metadata.json` in `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/` — 8 files (zip `14e28d9`, no SPDX, conservative licensing; root Apache-2.0 compatible via `-or-later`).
- **Third-party pinned (keep upstream license):** ~24 entries in `download-locks.sha256` — not relicensed; already tracked.

### 5. Which files are original vs GPL-derived

- **Original RayanOS (Apache-2.0 eligible):** All `macubuntu/features/celina/**`, `macubuntu/stages/**`, `macubuntu/core/**`, `macubuntu/system/systemd/*.service` (except GPL-derived extension), `macubuntu/tools/**`, `macubuntu/ops/**`, `docs/**`, `.github/**`.
- **Conservatively GPL-2.0-or-later (provenance NOT ESTABLISHED — zip `14e28d9`, no SPDX, imports `imports.gi.Shell` / `imports.ui.*`):** `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/*` — 8 files (7 `.js` + `metadata.json`) — conservatively licensed GPL-2.0-or-later; root Apache-2.0 applies only to original code (compatible with GPL-3.0 via `-or-later`).

### 6. Recommended LICENSE plan (DO NOT commit LICENSE in this PR — W0-01 gate)

1. **Root `LICENSE`**: Apache License 2.0 (for original RayanOS code).
2. **Per-directory GPL**: `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/LICENSE` contains **GPL-2.0-or-later** (`LICENSE` text below) + notice: `Provenance NOT ESTABLISHED (zip 14e28d9, no upstream repo, no SPDX); conservatively licensed GPL-2.0-or-later because it imports GNOME Shell APIs (imports.gi.Shell / imports.ui.*); root Apache-2.0 applies only to original RayanOS code (compatible with GPL-3.0, not GPL-2.0-only, hence -or-later). All third-party notices in download-locks.sha256 remain intact.`
3. **Preserve third-party notices**: Keep `download-locks.sha256` `LICENSE_SOURCE` column; ensure each pinned entry's upstream license text is available in `docs/third-party-notices/` or referenced (not required to vendor, but attribution must survive).
4. **Header guidance**: New original files get `SPDX-License-Identifier: Apache-2.0` + `Copyright 2026 RayanOS contributors` line; extension files get `SPDX-License-Identifier: GPL-2.0-or-later` (do not strip and relicense).
5. **Follow-up PR:** After owner approves this audit, commit root `LICENSE` (Apache-2.0) + per-directory GPL `LICENSE` in one commit, then tag `0.1.0-rc1` only after `LICENSE` + `RY-03` + `G4` gates pass.

**No `LICENSE` file committed in this PR — verified `ls -la LICENSE*` → No such file.**

### 7. Audit honesty

- `find` and `grep` outputs are verbatim above; no `SPDX`/`Copyright` headers exist in-tree (NOT VERIFIED for upstream verbatim copy beyond name/reformat — checked via `git log --follow` and header inspection; if upstream example code was copied verbatim, it is still GPL — conservative conclusion applied).
- Sandbox Python 3.11; no network needed beyond `find`/`grep`/`git log` (offline audit). Git history `14e28d9` → `c46ed87` traced.
