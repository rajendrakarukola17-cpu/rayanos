# RY-03 — Owner runbook: pin the 32 model hashes (do this on a networked machine)

Status: **BLOCKED from the CI/sandbox environment** (huggingface.co is
unreachable there — TLS connection closed). Nothing in `MANIFEST` may be
pinned from memory or guesswork; every value below comes from the Hugging
Face API responses the tool records. This runbook is the exact procedure.

## 1. Run the pinning tool

From a checkout of this repository, on a machine with normal internet
access:

```bash
cd rayanos
python3 macubuntu/tools/pin_models.py            # all 32 entries
# or a subset while debugging:
python3 macubuntu/tools/pin_models.py --only bekko-embedding-a8m.onnx
```

What it does per entry (recorded source: the HF API, never a guess):

- `GET https://huggingface.co/api/models/{repo}` → repo commit `sha` (the revision)
- `GET https://huggingface.co/api/models/{repo}/tree/main?recursive=true` → the file's LFS `oid` (its SHA-256) and size
- licence from the model card (`cardData.license`) when published

It writes two files (proposals only — it does **not** edit `MANIFEST`):

- `models/pins.proposed.json`
- `models/PROVENANCE.md`

## 2. Expected output

One line per entry, then a summary:

```
[RESOLVED] bekko-embedding-a8m.onnx: 0123456789abcdef...   (full commit sha)
[BLOCKED]  some-model.gguf: <exact error from the API call>
...
31 resolved, 1 BLOCKED. See /path/to/rayanos/models/PROVENANCE.md
```

Exit code is **0 only if every entry resolved**, 1 if any is BLOCKED.
Do not proceed to step 4 while any entry is BLOCKED; a BLOCKED line names
the exact API error (repo moved, path renamed, file not LFS, …) — fix the
manifest entry or record the blocker, never substitute a hash by hand.

## 3. Review the hashes and licences (owner, human step)

In `models/pins.proposed.json`, check every entry:

- [ ] `revision` is a 40-hex commit sha; `sha256` is 64-hex. Anything else is malformed.
- [ ] `size` is plausible for the model class (a few hundred MB–GB for GGUF; not 130 bytes — that would be an LFS pointer, not a model).
- [ ] Spot-check at least 2–3 entries in the HF web UI: open `https://huggingface.co/{repo}/blob/main/{hf_path}` and confirm the SHA-256 shown there matches `sha256` in the proposal.
- [ ] Independently verify one file end-to-end: download it, run `sha256sum <file>`, compare with the proposal.
- [ ] `license`: if it says `NOT PUBLISHED IN MODEL CARD`, the licence is **not verified** — determine it from the repo's licence file / upstream project before accepting that model. Do not ship a model whose licence is unknown.
- [ ] Redistributability: confirm each licence permits bundling/redistribution in this project; record any that are research/non-commercial only in `models/PROVENANCE.md`.

## 4. Land the pins (separate reviewed PR)

1. Create a branch; apply the reviewed values to `MANIFEST` in
   `macubuntu/features/celina/celina_pkg/download_models.py` (pinned
   revision + SHA-256 + exact size per entry), and keep
   `models/PROVENANCE.md` from the reviewed run.
2. `cd macubuntu && PYTHONPATH=features/celina python3 -m pytest -q tests/test_download_models.py` — the default (no `--allow-unpinned`) path must now accept the pinned entries.
3. `python3 macubuntu/tools/update_protected_hashes.py --check` → expect `OK: all 6 protected hashes match.` (If it doesn't, stop — do not regenerate the hashes to make it pass.)
4. Open the PR as the model-pinning change on its own; RY-03 closes only when all 32 entries are pinned and the default download path verifies them.

## Sandbox evidence for the BLOCKED status

From the sandboxed environment the tool reports `0 resolved, 32 BLOCKED`
with `URLError: <urlopen error TLS/SSL connection has been closed (EOF)>`
for every entry. That is an egress restriction, not a tool defect — the
same script on a networked host is the fix.
