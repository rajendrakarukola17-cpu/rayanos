# AUDIT_SECRETS — tracked secrets, user state and leak paths

Scope: repository **root** (`/`), which is where the leaks are. `macubuntu/`
itself is clean apart from the two items marked ⚠️ below.

**Contents of no file were read for this report** except where a *schema* was
needed to judge risk; values are never reproduced. Paths and sizes only.

---

## 1. Confirmed: user state and key material are tracked at the repo root

| Path | Size | What it is | Risk |
| --- | --- | --- | --- |
| `.gnupg/pubring.kbx` | keyring | GPG public keyring | **High** — anything encrypted *to* these keys is now public; if a vault key is in the ring, ciphertext is readable |
| `.gnupg/trustdb.gpg` | trust DB | GPG trust database | **High** — same ring |
| `.celina/storage/shared/memory.db` | 192 KB, **33 tables, 28 rows** | Celina's live memory: `conversations` (`role`, `content`, timestamps), `facts`, `reminders`, `skills`, FTS indexes | **High** — personal assistant conversation history in a public repo |
| `.celina/storage/shared/{cache,habits,routines,self_heal}.db` | 12–32 KB each | behaviour caches, habits, routines (empty in this copy) | Medium — schema reveals what the assistant records |
| `.celina/storage/shared/backend_state.json` | 102 B | backend selection state | Low |
| `.celina/storage/.storage_lock` | 0 B | lock artifact | None — but proves a *running instance* wrote into the repo |
| `.config/celina/evidence_anchors/b4d27ed87dc1a6e3.anchor` | hash | tamper-evident ledger anchor | **High** — publishing anchors lets an attacker recompute/validate a forged ledger; the anchor's whole purpose is to live outside the repo |
| `.config/celina/models.ini` | config | model backend config | Medium — may name private endpoints/models |
| `.config/systemd/user/celina{,-eventd}.service` | units | rendered user units with absolute `$HOME` paths | Low — leaked username/host layout |
| `.profile`, `.sudo_as_admin_successful` | dotfiles | shell profile; sudo marker | Low — but `.sudo_as_admin_successful` leaking is a "this user has sudo" hint |

Corroborating sample (schema-level only, from `memory.db`): the `conversations`
table holds rows such as a normal assistant request — i.e. **real usage data**,
not seeded fixtures.

## 2. Not tracked, but one `.gitignore` away from being tracked

`macubuntu/features/celina/.gitignore` and the repo-root `.gitignore` (added/
extended in this branch) cover `__pycache__/`, `*.db` (root only), `.venv/`,
`.env`. What the root `.gitignore` **does not** cover yet: `.gnupg/` (added in
this branch), `.config/`, `.celina/`.

## 3. Secrets *referenced* (correctly, not leaked)

* `features/celina/config/env.template` — provider keys are **empty strings**
  (`GROQ_API_KEY=""` …). One placeholder survives: `OPENROUTER_API_KEY="PASTE_YOUR_KEY_HERE"`.
  That is a placeholder, not a key, but it invites a user to paste a real key
  into a 0600 file — the template should say so explicitly.
* `macubuntu/apps/macubuntu-center/backend.py:38` references the keyring entry
  `org.macubuntu.celina.apikey` (Secret Service). Good: keys live in the
  keyring, not in `.env`.
* `ci.yml` runs `detect-secrets scan --baseline .secrets.baseline` on every
  push — the mechanism to catch future leaks exists and is aggressive.

## 4. Recommended remediation (needs maintainer sign-off)

Untracking changes what every clone checks out, so it is **not** done
automatically in this branch:

```bash
cd macubuntu/../            # repository root
git rm -r --cached .gnupg .config .celina .profile .sudo_as_admin_successful
git commit -m "chore: stop tracking user state, keyrings and local config"
```

Then, because the blobs remain in history:

1. **Rotate** anything the GPG ring protects, and re-issue anchors.
2. If the repo is public, treat `memory.db` contents as published (rewriting
   history with `git filter-repo` removes it from `main`, but forks and caches
   may retain it).
3. Add to `.gitignore` (done for `.gnupg/` in this branch):
   `.gnupg/`, `.config/`, `.celina/`, `.sudo_as_admin_successful`.

`ops/bin/preflight.sh` now fails when any of these paths is tracked, so the
regression cannot silently return.
