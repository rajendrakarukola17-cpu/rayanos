# macOS-Linux proposal vs. MacUbuntu/Celina — initial review

**Scope:** source inspection of `/home/user/macubuntu`, the script shared in chat, and upstream project documentation. This is an initial comparison, not an installation test or a security audit of all upstream code. The proposed bootstrap and installers were not run; no project files or host settings were changed for this review. Step 1 of the earlier plan remains paused and incomplete.

## Recommendation

Use established upstream projects as desktop building blocks while keeping a smaller, distinct Celina layer. Do **not** replace the current project wholesale with the submitted generated installer: most of its major components already appear in the current tree, while its installation, rollback and dependency handling introduce serious risks. Existing source references demonstrate intended integration, not successful installed behavior.

## Component comparison

| Area | Existing project evidence | Suggested direction |
|---|---|---|
| GTK/Shell appearance, icons, cursors, wallpaper | `stages/20-appearance.sh` already uses MacTahoe as primary and WhiteSur as fallback, plus WhiteSur icons, cursors and wallpapers. `system/download-locks.sha256` records commit pins, but this review did not verify all provenance. | Retain a reviewed WhiteSur/MacTahoe option; choose one default and test GTK4/libadwaita and GNOME-version compatibility. WhiteSur itself describes its libadwaita approach as imperfect [1](https://awesome.ecosyste.ms/projects/github.com/vinceliuice/WhiteSur-gtk-theme). |
| Dock, blur and panels | `stages/25-desktop-dock.sh` already refers to Dash to Dock, Blur My Shell and Just Perfection; default profile selects Ubuntu Dock. | Choose one dock implementation, not multiple simultaneously. Make blur adaptive and optional; validate each extension against the exact target GNOME version. |
| Magic Lamp/genie, tray and user theme | The proposed script names extensions for these effects. Existing stage 25 should be compared in detail by extension UUID and functionality before adding anything. | Treat effects and tray as optional candidates, not automatic replacements or verified compatibility. |
| Keyboard shortcuts | `stages/60-extras.sh` already optionally installs keyd and warns that another remapper can conflict; existing config is in `system/keyd/`. | Prefer one opt-in, tested keyd setup. keyd operates at the system input layer, and application-specific mapping has separate requirements [1](https://github.com/rvaiya/keyd). Preserve terminal behavior, user settings and a recovery path. |
| Spotlight and Quick Look | `stages/45-apps-backups-search.sh` offers Ulauncher and installs GNOME Sushi; Celina has `spotlight_index.py`, and the 8GB profile selects Celina Spotlight. | Evaluate Ulauncher as the mature general-purpose launcher, with a separately controlled Celina integration; compare existing file/semantic search capabilities before deleting them. Wayland global shortcuts need session-specific configuration [2](https://newreleases.io/project/github/Ulauncher/Ulauncher/release/5.16.0). |
| Device sharing | `stages/40-continuity-audio.sh` already declares LocalSend and GSConnect. | Use LocalSend for cross-platform local file sharing, with explicit receive confirmation; it is not Apple's AirDrop protocol. Upstream describes local cross-platform transfer [1](https://github.com/localsend/localsend). Verify iOS features separately instead of promising Android parity. |
| Speech and models | `voice.py` references faster-whisper, Piper, and optional Kokoro; `gear0_voice.py` also references Whisper and Vosk. Their presence is not proof a working installed pipeline. | Keep Celina as the assistant; benchmark a single supported STT/TTS path against the user's EN/TE/HI needs, rather than install a second disconnected 'Siri' stack. English-only `base.en` is not a multilingual replacement. Benchmark whisper.cpp as an optional backend [1](https://github.com/ggml-org/whisper.cpp). Check model and runtime licenses separately; the old Piper repo is archived and identifies its successor [1](https://github.com/rhasspy/piper). |
| Memory and performance | `stages/35-memory-zram.sh` already configures ZRAM and VM tuning; profiles provide hardware tiers. | Keep one resource policy. Start conservatively and benchmark; do not assume earlyoom, preload, or aggressive sysctls are universally safe or fast. |
| Fonts | `stages/30-input-typography.sh` already lists Inter, Open Sans, Roboto and Noto. | Prefer Inter/Noto or other properly licensed fonts. Do not adopt the script's claim that SF Pro is generally permitted on Linux for personal use. Font license text imposes narrow Apple-platform/mockup conditions; seek a proper license review [2](https://thelioncape.github.io/San-Francisco-family/website_resources/pages/prod.html). Verify rights separately for each proposed sound and artwork asset. |
| Shell aliases | The proposal adds `open`, `pbcopy`, `pbpaste`, `ql` and `softwareupdate`, plus oh-my-zsh. | Optional conveniences only; never change the default login shell or install shell frameworks without explicit consent. `softwareupdate` should not silently execute a system upgrade. |

## Why the submitted bootstrap should not be run as-is

1. **Not a true reversible installer.** Its backup captures a few files but not prior service states, package ownership, shell choice or all changed resources. Uninstall disables keyd, preload and earlyoom, removes `/etc/keyd/default.conf`, but does not restore its backed-up keyd configuration. It can delete pre-existing fonts, sounds, autostart entries and aliases, and does not reliably remove or restore every setting and newly installed artifact. A dconf dump/load is not a complete reversible system transaction.
2. **Bootstrap dry-run still writes.** Generating the project overwrites named files in an existing target directory. `--run --dry-run` still creates/overwrites the generated project before the inner installer prints its plan.
3. **Supply-chain risks.** Floating clones, `git pull`, latest releases, unverified archives and remote shell execution lack reproducible verified inputs. The proposed voice script also uses `curl | sh`. Pin independently reviewed sources and hashes; a recorded hash by itself does not prove authorship.
4. **Unsafe assumptions and silent failure.** The script continues after many package, extension and service errors, may enable extension UUIDs that were not successfully installed, and still prints success. Desktop and system settings are modified even if dependencies failed. The Arch path uses `pacman -Sy` without a full system upgrade, risking a partial upgrade.
5. **Host-wide changes without clear consent.** Root-level keyboard remapping (`[ids] *`), zram configuration, earlyoom, preload, sysctls, shell changes, system extensions and sound/theme overrides have broad effects. The optional Fusuma instructions add the user to the sensitive `input` group. Confirm per feature and provide tested recovery.
6. **Compatibility and IP claims are unproven.** The stated percentage of macOS parity, broad distro/GNOME matrix, universal idempotence and full rollback are not demonstrated. The SF Pro personal-use claim is not a reliable license grant. Avoid instructing users to disable GNOME extension version validation; test supported versions instead. The proposed keyboard map uses an Alt layer while other shortcuts use Super, so physical-key behavior must be tested rather than assumed.

## Celina architecture to preserve the vision

- **Desktop foundation:** one supported GNOME/Ubuntu target first; mature, pinned desktop packages with optional appearance and effects.
- **Celina shell:** a small, responsive Dynamic Island/panel for voice, conversation, notifications and approvals, with a clear privacy indicator and accessibility.
- **Celina runtime:** one stable service/API for dialogue, memory, model routing and opt-in local speech; bounded resources and a visible offline/cloud mode.
- **Capabilities:** adapt mature components via narrow APIs. Keep real user approval and broker-owned execution for sensitive actions; do not treat an extension, model output, or UI signal as authorization.
- **Data:** preserve user data and overrides. Two distinct legacy `memory.db` stores must remain separate; cutover, checkpoints and restore are unresolved and must not be silently migrated.
- **Release quality:** pick one target OS/GNOME version, test in disposable VMs, provide a real change journal and rollback, measure RAM/latency on target hardware, and review every third-party license and model. Git history is absent from this reconstructed workspace, and the current isolated test suite is red; neither project nor new proposal is certified deploy-ready.

## Suggested decision sequence

1. Gather the rest of the user's repository list and desired Ubuntu/GNOME/hardware targets.
2. Produce a detailed keep/replace/remove matrix, separately for desktop, Celina and installer, with license and maintenance checks.
3. Agree on a narrow minimum viable system and explicit opt-ins before modifying or removing components.
4. Prototype the desktop in a disposable VM and compare Celina adapters using mocks/temporary data; implement reversible migration only after review.
