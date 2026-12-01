# `macubuntu/ops` — Install & Operations Layer

Registry-driven, idempotent install / rollback / health-check layer for the
optional features that sit around the Celina core. It is the executable half of
the deploy plan: every command in **DEPLOY.md** is one of the scripts below.

> **This layer does not replace `macubuntu/install.sh`.**
> `install.sh` remains the 18-stage system orchestrator (appearance, kernel,
> ZRAM, security, stage 70 Celina, stage 99 verify). This layer owns *feature
> enablement*: apt/flatpak/pip/unit work for the optional integrations, with
> markers, dependency resolution and a reversible trail. Stage 70 and this layer
> both call `features/celina/install.sh`, which is idempotent by design.

---

## One registry, three consumers

```
ops/features.registry.json  ──┬──► ops/bin/install_features.sh   (install)
                              ├──► ops/bin/rollback.sh           (reverse)
                              └──► ops/bin/health_check.sh       (verify)
```

Adding a feature = adding one JSON block. No script hard-codes a package, unit
or binary list, so the install path and the rollback path **cannot drift**.

| Feature | requires | What it installs | Notes |
| --- | --- | --- | --- |
| `core` | — | `python3`, `python3-pip`, `python3-venv`; then `features/celina/install.sh` (hash-pinned venv + package tree + units) | The only place Python deps are installed. `pip` in the registry is deliberately empty. |
| `celina-ai` | `core` | enables `celina.service` + `celina-eventd.service` | Units are rendered by `features/celina/install.sh`; this feature only decides enablement. |
| `airdrop` | `core` | `flatpak` + `org.localsend.localsend_app` | LocalSend is a GUI Flatpak — there is **no `localsend` CLI** to probe (the original spec assumed one). |
| `airplay` | `core` | `shairport-sync`, `uxplay`, `avahi-daemon` + two user units | `shairport-sync-user.service` enabled; `uxplay-user.service` installed but **not** enabled (it takes over the display). |
| `iphone-mirror` | `core` | `scrcpy`, `adb`, `libimobiledevice-utils`, `ifuse`, `usbmuxd`, `v4l2loopback-dkms` + best-effort `modprobe` | `/dev/video10` needs MOK enrolment + reboot; health reports it as a WARN, not a FAIL. |

---

## Commands

```bash
# deploy plan step A — pre-flight gate
./ops/bin/preflight.sh --strict
python3 ops/bin/check_deps.py
./ops/tests/smoke_test.sh

# deploy plan step B — core only
./ops/bin/install_features.sh --core-only

# deploy plan step C — feature rollout, one at a time
./ops/bin/install_features.sh --enable airdrop
./ops/bin/install_features.sh --enable airplay
./ops/bin/install_features.sh --enable iphone-mirror

# everyday
./ops/bin/install_features.sh --list      # features + descriptions
./ops/bin/install_features.sh --status    # marker vs live-state drift
./ops/bin/install_features.sh --dry-run --enable airplay
./ops/bin/health_check.sh                 # deploy plan step E
./ops/bin/health_check.sh --json
./ops/bin/rollback.sh airplay             # deploy plan step D
./ops/bin/rollback.sh --all --dry-run

# gate the layer itself before merging
./ops/bin/verify_layer.sh                 # bash -n, shellcheck, JSON, deps, self-test, smoke
```

Exit codes for `install_features.sh`: `0` ok · `1` feature failed · `2` misuse
· `3` environment refused (wrong OS, root, preflight) · `4` post-install
health gate failed.

---

## What "idempotent" means here, precisely

| Action | Second run |
| --- | --- |
| install a feature | marker exists → prints `already installed`, no apt/flatpak/systemctl calls |
| apt package | `dpkg-query` says installed → skipped, `apt-get` never called |
| flatpak app | `flatpak info --user` succeeds → skipped |
| unit file | rendered to a temp file, `cmp`-compared, written only if changed → no `daemon-reload` churn |
| `--dry-run` | zero writes: no marker, no log dir, no unit dir, no apt/pip/flatpak/systemctl. Only read-only probes (`dpkg-query`, `apt-cache`, `command -v`, `jq`) run. |

## Markers

`ops/state/<feature>.installed`, one JSON object per feature (gitignored):

```json
{"feature":"airplay","installed_at":"2026-12-01T10:00:00+00:00","version":"1",
 "units":["shairport-sync-user.service","uxplay-user.service"],
 "apt":["shairport-sync","uxplay","avahi-daemon"],"flatpak":[]}
```

`rollback.sh` reads only the marker, so it reverses what was actually installed
— never what the registry says *today*. Legacy plain-text markers are tolerated
(`marker_field` simply yields nothing).

## Safety rules baked into rollback

1. **Dependents block removal** — `rollback.sh core` refuses while `airplay` is
   installed. (`--all` skips the check because everything is going.)
2. **Shared packages survive** — a package is purged only if no *other*
   installed feature lists it.
3. **Hard floor** — `OPS_APT_NEVER_REMOVE` in `ops/lib/common.sh` (python3,
   sudo, systemd, gnome-shell, network-manager, …) is refused even if a
   hand-edited registry asks for it.
4. **User data is never touched** — the venv survives `--all` unless
   `--purge-venv`; `~/.local/share/celina` (memory.db, evidence ledger, vault)
   needs `--purge-data` *and* typing `DELETE` twice.
5. **Dry-run is a no-op** even on a populated state.

## Health check semantics

* FAIL — a marker's binary is gone, a live probe fails, a unit a marker created
  is missing, `celina_pkg` won't import, or **drift** (a binary is present but
  its feature has no marker: the machine and the registry disagree).
* WARN — unit present but not enabled; `/dev/video10` absent (Secure Boot);
  stale apt version below the manifest floor.
* `--quiet` prints only failures and the summary (the install gate uses it);
  `--json` prints only the JSON object.

## Test seams

Everything is overridable, which is how `ops/tests/test_ops_layer.sh` runs the
real scripts with stubbed `apt-get`/`dpkg-query`/`systemctl`/`flatpak` and a
synthetic registry:

| Variable | Default | Purpose |
| --- | --- | --- |
| `OPS_REGISTRY` | `ops/features.registry.json` | alternate registry |
| `OPS_STATE_DIR` | `ops/state` | alternate marker dir |
| `OPS_LOG_DIR` | `ops/logs` | alternate log dir |
| `XDG_CONFIG_HOME` | `~/.config` | redirects systemd **user** unit dir |
| `CELINA_VENV` / `CELINA_APP` | `~/.local/share/celina/{venv,app}` | Celina layout |
| `OPS_SUDO` | `sudo` | privilege wrapper |
| `OPS_ALLOW_ANY_OS` | `0` | skip the Ubuntu 26.04+ gate |
| `OPS_SKIP_PREFLIGHT` | `0` | same as `--no-preflight` |

## Deliberate deviations from the original spec

| Spec said | This repo does | Why |
| --- | --- | --- |
| replace `install.sh` | kept it; added `ops/bin/install_features.sh` | `install.sh` is a 500-line staged orchestrator that CI exercises with a zero-side-effect invariant; replacing it would break the deploy plan it is meant to serve. |
| `celina.service` → `uvicorn celina_pkg.api:app` | kept the existing D-Bus unit (`celina_pkg.dbus_service`) | there is no `celina_pkg/api.py`; Celina is a session D-Bus service (`org.macubuntu.Celina`). Installing FastAPI/uvicorn would add an HTTP attack surface the architecture explicitly avoids. `health_check.sh` fails if such a dependency ever reappears. |
| `pip: fastapi, uvicorn, pydantic` | `pip: []` | Celina's deps are hash-pinned in `features/celina/requirements.lock` and enforced with `--require-hashes` (repo rule P4-D5). Floating specs here would bypass that. |
| `external: ["localsend"]` | `external: ["flatpak"]` + flatpak app id | LocalSend has no CLI binary. |
| `apt: [...]` + `sudo apt-get update` | no implicit `update`; `apt-cache show` availability check, fail-closed after install | the repo never runs a bare `apt-get update` in stages; callers refresh mirrors explicitly. |
| `systemctl --user enable --now` unconditionally | bus-aware: defers with a warning when no user bus | SSH installs would otherwise fail at the last step. |
| `health_check` scanned logs for `ERROR` by default | opt-in via `--include-logs` | a log line containing "ERROR" is not a health signal; false failures erode the gate. |
| `--all` also deletes `.venv` | keeps it; `--purge-venv` opts in | destroying a multi-GB venv by default makes rollback feel destructive. |
| `eval` on registry strings (`run`) | argv arrays + isolated `bash -c` for `post_install` only | `eval` on JSON-sourced strings is remote-code-execution-by-config. |

## Unresolved upstream issues this layer surfaces (not fixed here)

1. `features/celina/install.sh` looks for unit templates at
   `features/celina/system/systemd/*.service`, but they live at
   `macubuntu/system/systemd/*.service` (it joins `$HOME` with a repository
   path). This layer works around it by rendering the units it needs from the
   correct path; the standalone installer still needs that path fixed.
2. `.gnupg/`, `.config/`, `.celina/` and `.sudo_as_admin_successful` are tracked
   at the repository root. `preflight.sh` reports them; untracking is a
   history-hygiene decision for the maintainer (`git rm -r --cached` changes what
   every clone checks out).
3. `macubuntu/requirements`-style floating specs in the CI job (`pip install
   packaging`, `pytest ...`) predate the repo's own zero-unpinned rule — out of
   scope here, flagged for the maintainer.
