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

## 4. Recommended remediation — DONE for the untrack half

> **Superseded by §5.** The command below is incomplete — it misses
> `.config/celina/models.ini` and lists paths that were never tracked.
> §5.2 is the authoritative untrack; run that.

**Status: the untrack has landed; only the history purge remains.** This
section is kept for the reasoning; §5 is the plan to actually run.

Two corrections to what this section originally prescribed:

* The pathspec below listed `.profile` and `.sudo_as_admin_successful`, which
  are not tracked in this repo, and omitted `.config/celina/models.ini`, which
  is. The four paths actually used were `.gnupg`, `.celina/storage`,
  `.config/celina/evidence_anchors` and `.config/celina/models.ini`.
* It also read `.config` as a single unit; only the anchors and `models.ini`
  under `.config/celina/` were ever tracked, so `.config/` was too broad and
  `models.ini` was missed.

```bash
cd macubuntu/../            # repository root
git rm -r --cached .gnupg .celina/storage \
    .config/celina/evidence_anchors .config/celina/models.ini
git commit -m "chore: stop tracking user state, keyrings and local config"
```

Then, because the blobs remain in history:

1. **Rotate** anything the GPG ring protects, and re-issue anchors.
2. If the repo is public, treat `memory.db` contents as published (rewriting
   history with `git filter-repo` removes it from `main`, but forks and caches
   may retain it).
3. Add to `.gitignore` (done for `.gnupg/` in this branch):
   `.gnupg/`, `.config/`, `.celina/`, `.sudo_as_admin_successful`.

`ops/bin/preflight.sh` fails when any of these paths is tracked, and
`verify_layer.sh` now runs that check as an unconditional gate rather than
through `host_gate` — so it cannot silently return in CI either, on any host.

---

## 5. Remediation — purge plan (current, verified against this tree)

Steps 1-2 are done (the untrack landed; see FIXES.md F-05). Steps 3-5 are the
post-merge history purge and should be run as one coordinated operation on
`main`, not on a branch with an open PR — a rewrite gives every commit a new
SHA, which makes an in-flight review unreviewable.

Two findings that shape the plan:

* `verify_layer.sh` used to run the secret check through `host_gate`, which
  SKIPs on anything that is not Ubuntu 26.04+. On an `ubuntu-24.04` runner the
  tracked files were **skipped, not passed**. The check is now an unconditional
  `gate`; it routes through `preflight.sh --secrets-only`, which deliberately
  omits the host-specific sections.
* `git check-ignore` returns 1 for any *tracked* file regardless of the
  `.gitignore`, so it cannot be used to test the rules while the files are
  still indexed. Use `--no-index`.

### 5.1 Scope — the 4 paths, 11 files

```bash
git ls-files -- .gnupg .celina/storage .config/celina/evidence_anchors \
                .config/celina/models.ini | sort
# expect 0 once untracked; 11 before
```

Four paths. `.config/celina/models.ini` is included on purpose: it was tracked
but never matched the secret regex, so the check was already "green" on it
while it was still committed environment state. Omitting it here is the
failure mode where the working tree looks clean and the blob lives in history
forever.

### 5.2 Rotation gate — decided, recorded

Already run. Verdict: **public ring only, no rotation.**

```bash
gpg --homedir .gnupg --list-secret-keys 2>/dev/null | grep -q '^sec' \
  && echo ">>> LIVE KEY — rotate first" || echo "public material only"
```

Tracked material was `pubring.kbx` and `trustdb.gpg`. No `private-keys-v1.d/`,
no `secring.gpg`, no `random_seed` was ever in the index. `grep -rl 'PRIVATE
KEY' .gnupg/` is a false-positive trap here: `pubring.kbx` is binary and
contains that string as a structural field name regardless of key type.

If a future audit finds a key **live**, rotation comes before everything else,
including this rewrite. A `filter-repo` leaves the original objects reachable
by SHA on GitHub until its own GC runs, and forks retain them indefinitely.

### 5.3 Preconditions

```bash
git checkout main && git pull --ff-only
git status --porcelain        # must print nothing — filter-repo aborts otherwise
gh pr list --base main        # must be empty; a rewrite diverges open PRs
```

Post a SHA-rewrite notice (pinned issue or Discussions) **before** pushing.
Every existing clone diverges hard on next pull.

### 5.4 Rewrite

```bash
pip install git-filter-repo
git filter-repo --invert-paths \
  --path .gnupg \
  --path .celina/storage \
  --path .config/celina/evidence_anchors \
  --path .config/celina/models.ini \
  --force
```

These four `--path` values must match 5.1 exactly. A mismatch is how you end up
with anchors purged and the ledger they anchor retained — a broken evidence
chain, worse than purging neither.

`filter-repo` removes `origin` on completion. Re-add, then fetch so
`--force-with-lease` has a tracking ref to compare against:

```bash
git remote add origin https://github.com/rajendrakarukola17-cpu/rayanos.git
git fetch origin
git push --force-with-lease origin main
```

If the lease fails because no tracking ref exists yet, use `--force` once, then
normal pushes afterward.

### 5.5 Verification

```bash
# 1. Nothing reachable in history (expect no output)
git log --all --oneline -- .gnupg .celina/storage \
    .config/celina/evidence_anchors .config/celina/models.ini
git rev-list --all --objects \
  | grep -E '(\.gnupg|\.celina/storage|\.config/celina/(evidence_anchors|models\.ini))/'
# (both empty = unreachable from any ref in this clone)

# 2. Files intentionally remain on the local disk — "purge" means "from
#    history", not "delete from the working tree"
ls -la .gnupg/pubring.kbx .celina/storage/shared/memory.db .config/celina/models.ini

# 3. .gitignore still prevents re-tracking — --no-index evaluates the rules
#    regardless of whether the path is currently tracked
git check-ignore --no-index -v .gnupg/pubring.kbx     # expect .gitignore:9:.gnupg/
git check-ignore --no-index -v .config/celina/models.ini  # expect .gitignore:11:.config/
```

**The check that actually closes this** is a clone test from the remote:

```bash
cd /tmp && rm -rf rayanos-verify
git clone https://github.com/rajendrakarukola17-cpu/rayanos.git rayanos-verify
cd rayanos-verify
python3 -V                                  # must report >= 3.12
./macubuntu/ops/bin/verify_layer.sh | tee /tmp/vl.log
```

**This test passes only if the output contains the module count.** On success
the gate prints:

```
imports: static OK (257 modules, 160 third-party import statements)
```

Assert on it:

```bash
grep -qE 'imports: static OK \([0-9]+ modules' /tmp/vl.log \
  && echo "F-27 genuinely ran" \
  || { echo "F-27 SKIPPED or failed — this green is hollow"; exit 1; }
```

If instead you see:

```
• imports: celina_pkg internal resolution (F-27)SKIP (needs python >= 3.12)
```

the gate never ran. A green from a SKIPped F-27 is the same failure mode as a
green from a `host_gate`-routed secret check, in a new location: the layer
reports clean because nothing was checked. Rerun on an interpreter that
reports 3.12+ and confirm the module-count line appears.

Every other check runs against a local tree that was already clean. Only a
fresh clone proves the leak is closed on the remote.
