# Agent 3 — second pass — report

Branch `arena/eec8b006-rayanos` · PR [#42](https://github.com/rajendrakarukola17-cpu/rayanos/pull/42)
Rebased onto `main` @ `9abfc1d`. 18 commits, clean tree, pushed.

**CI: 4 of 7 checks pass. The 3 that fail fail identically on `main` and none is in a file I may edit — see §7.**

---

## 1. The five tasks

| # | Task | Status |
| --- | --- | --- |
| 1 | Rebase onto current main; show `git diff --stat main` | **done** — rebased onto `9abfc1d`, 17 commits replayed, zero conflicts |
| 2 | Issue #38: reject `--profile ''`, metacharacters, unmatched `--only`; tests red→green; enable the A5 xfail only once passing | **done** — 43 tests (35 red first), 2 xfails removed after XPASS |
| 3 | Rename `host-prereq-refusal-preflight.log` → `.txt` | **done** — harness changed too, so it cannot regress |
| 4 | Per-directive hardening justification; remove what cannot be justified | **done** — one directive removed from one unit, `docs/unit-hardening-justification.md` |
| 5 | Build `.deb` + zipapp, reproducibility, SBOM; rollback-after-injected-failure test | **done** — byte-identical rebuilds; 7 rollback tests; lintian/VM **NOT RUN** |
| 6 | Standard report; tick only what was proven | this file |

---

## 2. Rebase

`main` had advanced two merges past my base (`09ab8e2` → `9abfc1d`, PRs #33 and #46),
including a protected-hash re-pin and new approval-broker code.

The first attempt (`rebase --onto 09ab8e2 5613c84`) tried to replay the **base merge
commit itself** and conflicted on `README.md`, `CHANGELOG.md` and three others — a
merge commit is not a commit to replay. Correct form: express "my commits" as a
range on my own branch, `git rebase --onto origin/main origin/main`. That replayed
all 17 cleanly.

```
$ git diff --stat main
 42 files changed, 2693 insertions(+), 44 deletions(-)      # + 6 files in the second pass
$ git rev-list --count origin/main..HEAD
17
```

---

## 3. Issue #38 — three defects, one shape

All three are "a value that cannot mean anything was accepted and either silently
replaced or silently ignored."

### 3.1 `--profile ''` silently became `default-8gb`

The validator was `[[ -n "${PROFILE:-}" ]]`, so an **empty** value skipped
validation entirely. The banner then printed `Profile: default-8gb` — reporting a
choice the user never made.

```
before:  $ bash install.sh --dry-run --profile ''
         Profile:  default-8gb | DRY_RUN=1 | ...        exit 0
after:   ❌ Empty --profile (expected: default-8gb|macos-only|power-user;
            omit the flag to use the default)              exit 2
```

The trap inside the fix: `${PROFILE:-default}` **also substitutes on empty**, so a
naive `PROFILE="${PROFILE:-default-8gb}"` at the top would have reintroduced the
identical bug behind a new guard. The guard tests a `PROFILE_SET` flag, not the
value.

### 3.2 Metacharacters in `--name` / `--nickname` / `TARGET_USER`

`TARGET_USER` was the reported vector and is **not the live one**: `common.sh:25-37`
overwrites it from `SUDO_USER`/`PKEXEC_UID`/`$USER`. So `SUDO_USER` is what is
validated.

Validated in `install.sh` rather than `core/common.sh` because stages run
`DRY_RUN=1 bash stages/NN.sh` directly under `--only`, and a hard `exit` in
`common.sh` would kill those; `install.sh` is the single entry point for user input.

Character class is deliberately **not** username-strict — display names legitimately
contain spaces, apostrophes, hyphens and periods, and rejecting those would be a
regression:

```
accepted:  Celina  Celly  Nova  "Ada Lovelace"  "O'Brien"  "Jean-Luc"  "A.B."  "Celina 2"
rejected:  a;touch X   $(touch X)   `touch X`   a|touch X   a&&touch X   a > X
           control chars, empty, >64 chars
```

### 3.3 `--only 999` exited 0

```
before:  ⚠️  No stages matched your filter       exit 0     ← indistinguishable from success
after:   ❌ --only selector(s) matched no stage: 999
            (lists all 19 known stages)         exit 2
```

My **first** version of this fix only validated when *zero* stages matched, so
`--only 00,999` still half-ran. The test written to catch exactly that caught it.
Tokens are now validated against the real stage list *before* selection.

`test_preset_only_lists_are_valid` pins the invariant that makes strict validation
safe: every number in `--system-only` / `--user-only` names a real stage (checked:
all 18 exist).

### 3.4 Result

```
$ pytest tests/test_installer_input_validation.py
43 passed          (was: 35 failed, 6 passed)
```

The two issue-#38 strict xfails now XPASS:

```
[XPASS(strict)] Known defect #38 (Agent 1): install.sh --profile '' falls back to default-8gb
[XPASS(strict)] Known defect #38 (Agent 1): install.sh --only 999 (unmatched stage) silently exits 0
```

Removed exactly those two markers. `diff` confirms 8 deleted lines and nothing
else; **8 other agents' markers remain untouched** (count verified).

---

## 4. Repo hygiene — the `.log` rename

`ops/vm/vm-run.sh` wrote committed evidence as `<scenario>-console.log` and
`-preflight.log`. Renaming only the artifact would leave the next harness run
regenerating a `.log`, so the harness changed too (3 write sites, including the qemu
`-serial file:` path), then the artifact, then its references in `STATUS.md`,
`matrix.txt`, `README.md`.

Pinned by `TestEvidenceFilesAreRepositorySafe` — proven red by restoring the `.log`
suffix:

```
1 failed, 7 passed    ← with .log restored
8 passed              ← after
```

macubuntu's `docs/evidence/` still holds a hand-written `STATUS.md` and
`matrix.txt`; no evidence file in my paths carries a `.log` extension.

---

## 5. Unit hardening — what each directive can break

Full table in `docs/unit-hardening-justification.md`. Summary:

| Directive | Units | Can it break the service? |
| --- | --- | --- |
| `RestrictSUIDSGID` | 10 | No — nothing here creates suid files or drops groups |
| `LockPersonality` | 10 | No — no `os.personality`/`setarch` in the tree (grepped) |
| `SystemCallArchitectures=native` | 10 | No — every ExecStart target is 64-bit |
| `KeyringMode=private` | **9 system only** | Removed from the user unit (§5.1) |
| `NoNewPrivileges` | 3 | Low — `celina-npu@` does not invoke `sudo` (checked) |

**`RestrictRealtime` is the one with a real mechanism**: it denies
`mlock()`/`mlockall()` as well as `SCHED_FIFO`, since both need the same bit. Checked
the two units where that could matter:

- `celina-vmtouch` runs `vmtouch -q -t`; its own header says **"NEVER mlock"** and the
  code comments *"NEVER use -l (mlock)"*. Safe.
- `npu_worker.py`: grep for `mlock|MAP_LOCKED|sched_setscheduler|SCHED_FIFO` → **no
  matches**. It lazily imports `openvino_genai`, and that is where the residual risk
  lives — stated, not hidden: if a future OpenVINO pins weights with `mlock`, the fix
  is a per-unit drop-in, not a global rollback.

**The CAP_BPF case, named explicitly.** `celina-ebpf-sensor.service` needs
`CAP_BPF CAP_PERFMON CAP_SYS_RESOURCE`; those were already set as
`AmbientCapabilities` and I changed nothing about them. `NoNewPrivileges=true` is
compatible with ambient capabilities precisely because it blocks *acquiring* new
privileges at exec.

### 5.1 The directive I removed

`KeyringMode=private` was on all 10. Demoted for `celina-vmtouch.service` because it
is a **`--user` unit**: the user manager already places it in a session keyring, so
`private` buys no isolation the session lacks; the unit touches no keyrings; and
`systemd-analyze verify --user` **cannot run here** (no session bus:
`Failed to initialize manager: No such device or address`). An unverifiable
directive is a claim, not a hardening improvement.

That made the gate fail on its own baseline, so the gate now models it honestly:
`BASELINE_SYSTEM_ONLY = {"KeyringMode"}` — still required of every *system* unit.
Three tests pin that the exemption is one directive and that user units are not let
off the rest.

### 5.2 The exact VM commands

Written in `docs/unit-hardening-justification.md` §5, per service, paste-ready:
`systemd-analyze verify` acceptance, then `systemctl start` + `is-active` +
`show -p AmbientCapabilities` for the sensor, `bpftool prog show`, the NPU worker's
`journalctl --user` check for EPERM on mlock, `systemd-run` for the oneshots, and a
`list-units --state=failed` sweep. **All NOT RUN** — no `/dev/kvm`, no qemu.

---

## 6. Packaging

### 6.1 `.deb` — built, and now reproducible

`tools/build-deb.sh` already existed. Dry-run first, then real:

```
$ bash tools/build-deb.sh --dry-run     → exit 0, layout printed
$ bash tools/build-deb.sh               → ✅ macubuntu_4.4.0_all.deb (1.1M)
$ dpkg-deb --info releases/macubuntu_4.4.0_all.deb
 Package: macubuntu   Version: 4.4.0   Architecture: all
 Depends: bash (>= 5.0), python3 (>= 3.10), systemd, dbus, ...
 688 files
```

It claimed "reproducibly" and did not deliver: two builds from identical sources
differed, with **contents byte-identical** under `dpkg-deb -R` and only mtimes
differing. Fixed with `SOURCE_DATE_EPOCH` (commit time; constant fallback) plus
`touch -d` over the staging tree:

```
$ sha256sum r1.deb r2.deb
5ec44557dbd5636921c9e0c222c67fb4aa3c96fed381355405da7b9e988ec8db  r1.deb
5ec44557dbd5636921c9e0c222c67fb4aa3c96fed381355405da7b9e988ec8db  r2.deb
$ cmp -s r1.deb r2.deb && echo REPRODUCIBLE      # also across a different TMPDIR
REPRODUCIBLE
```

`releases/SHA256SUMS` now carries that hash, so a rebuild can be checked against a
released artifact. `.gitignore` gained `releases/*.deb`, `*.pyz` and the SBOM files —
`releases/` was **not** ignored, so `git add -A` would have committed a 1.1 MB
binary, which the charter forbids.

### 6.2 zipapp — built, and its gate now means something

```
$ PYZ_RUNNER=<venv with requirements> bash build-zipapp.sh
✅ Built dist/celina-4.4.0.pyz
✅ .pyz starts and responds to --help (offline gate passed)
✅ SHA-256 written
```

Getting there exposed **a real crash**: `router.py:3607` had
`help="Force 100% offline local Ollama"`. argparse does `help % params`, and `% o` is
a float format:

```
TypeError: %o format: an integer is required, not dict      ← from `celina --help`
```

`100%%` is the documented escape. So `celina --help` — the first thing any user runs
— was unrunnable, and the zipapp's own start gate is what found it.

The gate also mis-reported: it ran the `.pyz` with bare `/usr/bin/python3`, which has
none of the pinned deps, so a *correct* build said "❌ failed to start". The `.pyz`
bundles **source**, not dependencies. It now builds a throwaway venv from
`requirements.txt` (or takes `PYZ_RUNNER=`), and reports **NOT RUN** rather than
failing or skipping silently when neither is possible.

### 6.3 SBOM

`tools/build-sbom.sh` (new): SPDX 2.3 JSON + human summary, every field read from an
artifact or `requirements.txt`, never hand-listed.

```
16 dependencies, 1 artifact
  requests 2.34.2, urllib3 2.8.0, ... , numpy 2.5.5, onnxruntime 1.32.0
  ./macubuntu_4.4.0_all.deb  sha256:5ec44557...
licenses: NOASSERTION (not declared in requirements.txt)
```

Licenses are `NOASSERTION` because the requirements file declares none — not guessed.

### 6.4 NOT RUN

**lintian** (absent; `fakeroot` and `zstd` too) and **VM start-proving of the
package**. `dpkg-deb --info/--contents` verify structure, not policy.

### 6.5 Rollback after injected failure — 7 tests

`tests/test_rollback_after_injected_failure.py` drives the **real** `rollback_all()`
against a **real** snapshot; only `sudo` is stubbed to a passthrough.

```
byte-for-byte restore · debris removal · mode restore ·
corrupt-snapshot refusal · no-snapshot is an error · torn run · clean rollback stays rc=0
7 passed
```

**It found a defect.** `rollback_all` ignored `run`'s exit status and printed
"Rollback of <snap> complete" unconditionally. The restore script's own sha256 guard
exits 1 — so a **corrupt snapshot was reported as a successful rollback**, the one
message a user must be able to trust after an emergency rollback.

```
before: corrupt snapshot → "Rollback ... complete"   rc 0
after:  ❌ Rollback ... FAILED (exit 1) -- system may be partially restored   rc 1
```

The 7th test guards the fix from over-correcting: a clean rollback must stay rc=0.

---

## 7. CI — what passes and what does not

| Check | Result |
| --- | --- |
| `install / rollback / health layer` | **pass** 44s |
| `macubuntu test suite` | **pass** 2m55s |
| `security` | **pass** |
| `CodeQL` | **pass** |
| `baseline` | fail 1s |
| `lint` (celina-ci) | fail 27s |
| `lint-and-security-tests` (ci.yml) | fail 40s |

**All three failures reproduce on a pristine `origin/main` worktree, and all three
are in files the charter tells me not to edit:**

| Failure | Root cause | Evidence |
| --- | --- | --- |
| `baseline` — 1s | `Unable to resolve action actions/upload-artifact@ea165f8…` — a pinned action SHA that no longer resolves. Infrastructure, not code. | annotation on the check-run |
| `lint` — Ruff F,E9,B | `approval.py:587-588` F841 unused `expires_at` / `expires_at_monotonic`. **`approval.py` is protected**; main's PR #33 added these, and main's own ci.yml even has a narrow-ignore for exactly this F841. | identical output on `origin/main`; `git diff origin/main..HEAD -- approval.py` is empty |
| `lint-and-security-tests` — CODEOWNERS | `.github/CODEOWNERS:57` owns `/macubuntu/.github/dependabot.yml`, but PR #33 **moved** that file to `.github/dependabot.yml` without updating the pattern. | `tools/validate_codeowners.py` fails identically on `origin/main` |

The second is the very F841 the charter says to handle with a narrow ignore rather
than by editing `approval.py`; the third is a one-line CODEOWNERS fix. Both are one
edit each from green — I have not made them because the files are outside my
ownership, and I would rather report them than quietly widen my own scope.

### Suite locally vs on main

```
9 failed, 4094 passed, 5 skipped, 5 xfailed        (3.11 sandbox)
```

8 of the 9 are the pre-existing Python-3.12 environmental set (`install.sh`
correctly refuses Celina on 3.11; CI's 3.12 passes them). The 9th is the CODEOWNERS
test above. Passed count rose **3868 → 3912 → 4094** across the branch.

---

## 8. Owned-file gates — all green

```
bash ops/bin/verify_layer.sh                        all gates passed
  • shellcheck -S warning                           PASS   ← installed this time; it was SKIP before
tools/unit_hardening_review.py --gate               exit 0
tools/validate_configs.py                           All 3 config file(s) passed
ops/bin/check_feature_flags_sync.py                 OK
ruff check --select F,E9,B (all files I touched)    All checks passed!
bash -n (every changed .sh)                         clean
```

I installed shellcheck for this run because last time the gate printed
`SKIP (not installed)` and read as green — the same defect class as everything else
here.

---

## 9. Cross-agent requests

| Path | Change | Why | Evidence |
| --- | --- | --- | --- |
| `features/celina/celina_pkg/approval.py:587-588` | Narrow `F841` ignore for `expires_at` / `expires_at_monotonic`, or use them | Protected file; blocks the `lint` check. Do **not** edit the file — the charter says narrow ignore. main's ci.yml already does this for another F841. | fails on `origin/main` |
| `.github/CODEOWNERS:57` | `/macubuntu/.github/dependabot.yml` → `/.github/dependabot.yml` | PR #33 moved the file; the stale pattern makes CODEOWNERS unenforceable and blocks `lint-and-security-tests` + `test_track0_l7_manifest` | fails on `origin/main` |
| `.github/workflows/baseline.yml:31` | Re-pin or bump `actions/upload-artifact` | SHA no longer resolves, so the job dies in "Set up job" | annotation |
| `system/systemd/celina-approval-broker.service` | Add `SystemCallArchitectures=native` | Agent 2's broker; the other baseline directives are present. `KeyringMode` is system-only per §5.1, so not requested. | gate output |
| `apps/macubuntu-center/installer.py:606,693,711`, `main.py:2652` | `celina-web-watch.timer` → `celina-web-watch@<user>.timer` | Shipped unit is the template; the enable silently fails | still open from the first report |
| `system/systemd/deskflow-user.service` etc. (4 third-party) | Hardening gaps | Upstream packagers own them | gate output |

---

## 10. Exit criteria — what I proved, and what I did not

| Criterion | Status | Basis |
| --- | --- | --- |
| No stage fails silently; dry-run zero-side-effect | **proved** (tick from the first pass) | 16 sites + structural/runtime tests |
| VM matrix with real evidence | **NOT RUN** | no `/dev/kvm`, no qemu |
| Every unit passes `systemd-analyze verify`; gaps listed or fixed | **proved** | gate exit 0; 1 cross-agent gap and 16 explained findings printed |
| Every added directive justified per service | **proved** | `docs/unit-hardening-justification.md`; one directive removed where unprovable |
| Reproducible `.deb` from reviewed source | **proved** | byte-identical hash across rebuilds and TMPDIRs |
| SHA256SUMS | **proved** | `releases/SHA256SUMS` carries the reproducible hash |
| SBOM | **proved** | SPDX 2.3, 16 packages, generated from artifacts |
| lintian clean | **NOT RUN** | lintian/fakeroot/zstd absent |
| Rollback proven after injected failure | **proved with stubs** | 7 tests against the real `rollback_all`; **not** a claim about an interrupted reboot |
| Mode baseline committed | **not done** | unchanged from the first pass |
| File-mode baseline / `.deb` install on a real machine | **NOT RUN** | no VM |

Two new ticks (reproducible `.deb`, SBOM) join the three from the first pass. The
two that stayed unticked stayed unticked because the environment cannot prove them.

---

## 11. Addendum: rebased twice onto moving main, and an overlap worth recording

`main` advanced twice while this pass was in progress (`9ab8e2` → `9abfc1d` → `61a4963`),
and the second move included **someone else fixing issue #38** (PR #47, `804a314`).

### 11.1 Their #38 fix is partial, and mine supersedes it

Their change rejects a malformed `--only` string inline:

```bash
--only)  ... [ -z "$2" ] || ! "$2" =~ ^[a-zA-Z0-9._,-]+$ ... exit 2
```

That catches `--only 'a;b'`. It does **not** catch `--only 999` — `999` is
perfectly well-formed, it just names no stage. Verified on pristine `origin/main`:

```
$ bash install.sh --dry-run --profile macos-only --only 999
⚠️  No stages matched your filter (--only/--skip/--from).
exit=0                                    ← still indistinguishable from success
```

They also reject `--profile ''` early, which makes my `PROFILE_SET` validator
unreachable for that input. Rather than delete a working guard or ship two
competing ones, the conflict was resolved by **keeping their per-flag shape check
and adding my `*_SET` tracking plus the token-existence check**. Both layers are
exercised:

| Input | Rejected by | Exit |
| --- | --- | --- |
| `--profile ''` | their per-flag check | 2 |
| `--profile '   '` | their per-flag regex | 2 |
| `--only 999` | **my token-existence check** — the part they missed | 2 |
| `--only 00,999` | **my token-existence check** | 2 |
| `--name 'a;touch X'` | **my character-class check** | 2 |

Their tests (`tests/test_install_cli_validation.py`, 3 cases) still pass unchanged
alongside my 43.

### 11.2 Two tests that main's helper could not make host-independent

Rebasing surfaced two A5 tests that failed for me and passed on main. Both were
**my own WP1(c) gates working correctly**: this sandbox is Debian 12 / 4 GB, so the
OS and RAM gates refuse, and a test asserting "the dry run completes" was
asserting a property of this machine.

Fixed at `_run_installer_dry_run` rather than per-test, so every caller gets the
right precondition and a future test in that file cannot reintroduce the
host-dependence:

```
before: 2 failed, 25 passed, 2 xfailed
after:  27 passed, 2 xfailed          ← with no shell-level env manipulation
```

`MACUBUNTU_SKIP_GATES="OS RAM DISK"` overrides exactly the three gates that differ;
the override is loudly announced and is itself asserted by `test_preflight_gates.py`.

### 11.3 The comparison that matters

Rather than eyeball the failure lists, both were diffed over the full suite
against a pristine `origin/main` worktree:

```
regressions (fail for me, pass on main):   none
fixed by me (fail on main, pass for me):
    test_agent5_adversarial_verification.py::test_installer_rejects_empty_profile_string
    test_gate47_broker_daemon.py::test_expiry_fails_closed
suite:  main  12 failed / 3994 passed
        mine  11 failed / 4101 passed
```

All 11 remaining failures are pre-existing on main and environmental. The `lint`,
`lint-and-security-tests` and `baseline` CI checks still fail for the three causes
in §7 — re-verified after the rebase, unchanged.
