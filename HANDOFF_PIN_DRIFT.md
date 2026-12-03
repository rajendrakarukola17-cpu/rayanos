# Handoff: Python pin drift, the tool-pins guard, and the three red CI jobs

Written 2026-12-01. Branch `arena/3f701a95-rayanos`, PR #112.
Every number below was produced by a command in this repo; the command is quoted
next to it so it can be re-run rather than trusted.

## 1. The one thing still missing from `main`

`celina_pkg/control.py:212` calls `subprocess.run` without `timeout=`:

```
macubuntu/features/celina/celina_pkg/control.py:212
return int(subprocess.run(cmd, check=False).returncode)
```

Check: `test_python_codebase_static_security_hygiene`.

It fails two CI jobs on every PR: `macubuntu test suite` and
`lint-and-security-tests`. Reproduced locally against the exact CI command:

```
cd macubuntu && PYTHONPATH=features/celina pytest -q -W ignore tests/
=> 1 failed, 4988 collected
   FAILED tests/test_installer_dryrun_rollback.py::TestRepoWideIntegrityAndHygiene::test_python_codebase_static_security_hygiene
```

That is the **only** failure. No other test fails.

The line was introduced by `c5ecdaf` (PR #102). The caller runs
`populate_models.sh --profile=...`, which can take minutes, and the repo's other
`timeout=` values in `celina_pkg` are mostly 2-15s. A value must be chosen
deliberately rather than guessed small, which is why this was not bundled into
any of the PRs below.

## 2. What this branch fixes

Two commits on top of `f0ec702`:

| Commit | Scope | Why |
| --- | --- | --- |
| `4746968` | `modules.manifest.json` + `CELINA_MODULES.md` | PR #102 added `celina_pkg.control` without regenerating the manifest, so `test_module_boundaries` fails on `main`. Regenerated with `tools/classify_modules.py`. |
| `daf64c9` | `check_tool_pins_sync.py`, its test file, `tools/requirements-ci.txt` | Guard never read `requirements-ci.txt`; six pins had drifted. |

`4746968` was originally its own PR #112 and `daf64c9` was meant to be separate.
Both live on the session branch, and this session may only push that one branch,
so #112 holds both. They do not depend on each other and can be reviewed
independently; `4746968` is the one that unblocks `main`.

## 3. The pin drift that was live on `main`

`ops/bin/check_tool_pins_sync.py` read `requirements-dev.txt`, `ci.yml` and
`celina-ci.yml`, and never read `tools/requirements-ci.txt` — the file
`ops-layer.yml` actually installs, and whose own header asks that it not drift
from `ci.yml`. Six pins had rotted apart:

| Package | `requirements-ci.txt` | `requirements-dev.txt` / `ci.yml` |
| --- | --- | --- |
| pytest | 9.2.0 | 9.0.3 |
| pytest-cov | 7.1.0 | 6.0.0 |
| pytest-asyncio | 1.5.0 | 1.3.0 |
| PyYAML | 6.0.4 | 6.0.2 |
| httpx | 0.29.0 | 0.28.1 |
| filelock | 4.3.2 | 3.16.1 |

Cause: Dependabot writes to `macubuntu/tools` on its own schedule
(`8a70a93`, #90, #92) while `ci.yml` and `requirements-dev.txt` are advanced by
hand. Nothing compared the two.

Fix: the guard now compares `requirements-ci.txt` against each of the other
three over `set(a) & set(b)`, so detection is file-driven. The pre-existing
hardcoded tool list is what let `jsonschema` and `requests` drift through before.
Alignment moves the six pins toward the value the other files already agreed on
in every case (1-vs-3 or 1-vs-2), so no new version is chosen.

`requirements-ci.txt` is deliberately **not** compared against
`features/celina/requirements.txt`: different tier, never installed together.

## 4. PR #109 overlaps this and should probably be closed

Title: `fix(ci): sync requests==2.34.2, pytest==9.0.3, httpx==0.28.1 & audit
requirements-ci.txt`. It is `37` commits behind `main`
(`git rev-list --count pr109..origin/main`) and now reports
`mergeable: CONFLICTING` against `main` for reasons that predate this branch.

Three independent problems:

1. **It regresses coverage.** It replaces the `set(dev) & set(runtime)` check
   with a hardcoded list of seven packages. Verified: with `jsonschema==9.9.9`
   in `requirements-ci.txt` and `4.26.0` in the runtime file, its guard prints
   `tool_pins_sync: OK` and exits 0. The same drift on `main` is caught.
2. **It loses the jsonschema dev-vs-runtime check.** Injecting
   `jsonschema==4.25.1` into `requirements-dev.txt` against `4.26.0` in the
   runtime file makes its guard print `OK`, exit 0. That is the exact bug the
   check was added for (it happened twice: 4.23.0/4.25.1, then 4.25.1/4.26.0),
   and `baseline.yml` installs those two files in one `pip install` call.
3. **It is red for a stale-basis reason.** Its `baseline` job fails because its
   branch predates `003b474`, which aligned the dev `jsonschema` pin to 4.26.0.
   On its branch `jsonschema` is 4.26.0 (runtime) vs 4.25.1 (dev) — the
   unsatisfiable pair. It was never a code defect, but it cannot go green
   without a rebase.

Recommendation: close #109. Everything it was trying to do is done here, and it
does its version alignment by downgrading `requirements-ci.txt` on the same
file `daf64c9` touches.

## 5. Evidence for the fixes

Guard on the tree, real invocation from repo root:
`python3 macubuntu/ops/bin/check_tool_pins_sync.py` => `tool_pins_sync: OK`, exit 0.

Full CI gate script: `cd macubuntu && bash ops/bin/verify_layer.sh` =>
`tool pins sync PASS`, `verify_layer: all gates passed`.

New tests: `pytest tests/test_ci_pin_and_version_checks.py` => 9 passed.
Four of the seven new tests fail against the previous guard (verified by
restoring it from `git show HEAD:`), so they are regression tests and not
decoration.

CI on `daf64c9` for PR #112: `baseline`, `install / rollback / health layer`,
`lint`, `security`, `test`, `CodeQL` all pass. The two red jobs are
`macubuntu test suite` and `lint-and-security-tests`, both failing only on the
`control.py:212` check described in section 1.

Note `baseline` **passes** here while it **fails** on #109, which is the
practical difference the pin alignment makes.

## 6. Suggested order

1. Merge #112 (`4746968` is what unblocks `main`).
2. Fix `control.py:212` with a deliberate timeout; that alone makes
   `macubuntu test suite` and `lint-and-security-tests` green.
3. Close #109.
