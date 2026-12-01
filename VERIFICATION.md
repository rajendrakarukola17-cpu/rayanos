# Verification report — branch `arena/2842532e-rayanos`

Base `44e82ec3` → HEAD `65a5962`, 13 commits. Measured on this host
(Ubuntu, Python 3.11, no `ollama`, no `bwrap`, no `node`).

```
cd macubuntu && PYTHONPATH=features/celina PATH="/tmp/wv/bin:/usr/bin:/bin" \
  /tmp/wv/bin/python -m pytest -W ignore tests/ tests/audit/unit/ -o addopts="" -q
```

## Result

| | count |
|---|---|
| **passed** | **3841** |
| **failed** | **10** |
| **skipped** | **18** |

Failures at the base commit (clean checkout, same command): **31**.
So this branch fixes 21 tests and introduces **zero** new failures — every one
of the 10 remaining failures was already failing at `44e82ec3`, verified test by
test with `comm` against the recorded baseline set.

## Remaining 10 failures, by cause (all pre-existing)

**A. Real security finding — pinned file, not fixed (1)**
- `audit/unit/test_ssrf_dns.py::test_is_forbidden_public_ip[::ffff:93.184.216.34-False]`
  `net_policy.py:241` calls `is_reserved` on the IPv6 *wrapper*.
  `IPv6Address('::ffff:93.184.216.34').is_reserved` is `True` while
  `IPv4Address('93.184.216.34').is_reserved` is `False`, so a legitimate public
  host that answers with an IPv4-mapped AAAA is rejected:
  `Blocked resolved IP ::ffff:93.184.216.34 for 'example.com': reserved IP`.
  Classification: **fail-closed over-blocking (availability), not an SSRF bypass.**
  `::ffff:127.0.0.1`, `::ffff:10.0.0.1` and `::ffff:169.254.169.254` still block
  correctly. `net_policy.py` is hash-pinned and was not edited; the test was not
  weakened. Needs a separate decision: the fix is to test `is_reserved` on the
  embedded IPv4 for `::ffff:` addresses, which changes a pinned file.

**B. Production intentionally fails closed; the test expects success (4)**
- `test_v5_autonomy_core.py::test_autonomy_engine_observe_only_approval_checkpoint_and_evidence_tamper`
- `test_v5_autonomy_core.py::test_legato_gui_executor_and_retry_exhaustion`
- `test_autonomy_engine_and_checkpoint.py::test_agentfuse_retry_cap_stops_at_max_attempts`
- `test_autonomy_engine_and_checkpoint.py::test_no_stuck_running_on_timeout`

  The first needs a *successful* autonomy mutation. `approval.py:490` —
  `request_sync` ends in an unconditional `return False` ("This legacy callback
  cannot supply authenticated broker authority"), so the only route is the
  engine's own `_trusted_autonomy_dispatch_available` monkeypatch, which stands
  in for a broker that does not exist yet.
  The other three expect `pending`, but the engine now marks `blocked` — either
  `world_model_blocked` or `approval_broker_unavailable` (exit 126). These tests
  describe behaviour from before that gate existed.

**C. Needs an external binary absent on this host (3)**
- `test_ecosystem_hardening.py::test_sharness_ai_jail_bwrap_ro_git_and_self_healing_executor`
  (needs `bwrap`; the two `bwrap` tests in `test_code_sandbox.py` skip honestly)
- `test_mcp_loader.py::test_celina_config_cli_add_revoke_remove_mcp` — the CLI
  returns `1`, the test expects `0`
- `test_mcp_perception_actuation.py::test_mcp_loader_live_stdio_and_http_roundtrip`
  — live MCP stdio/HTTP roundtrip asserts `False is True` on transport setup

**D. Unrelated pre-existing behaviour (2)**
- `audit/unit/test_tools_coverage_11.py::test_edit_file_stat_oserror` — the test
  forces a `stat` failure but `edit_file` still reports success with a backup;
  the failure-injection no longer reaches the code path under test.
- `test_audit_fixes_and_parity.py::test_llm_pipeline_tool_routing_qwen3_think_coercion_and_privacy`
  — focus-mode string reaches a privacy filter that returns `None`; pre-existing.

None of A–D is caused by this branch, and none was papered over: no assertion
was deleted or loosened, no test was skipped to go green, and no production
`except` was widened.

## 18 skips, by marker and reason (never silent)

| count | marker / reason |
|---|---|
| 9 | `requires_trusted_issuer` — the test drives a real **child process** calling `approval.request_bound_approval`; production has no authenticated issuer so the child correctly refuses, and a pytest-only fake cannot cross a process boundary without an env var or `sitecustomize` hook that mints tokens (forbidden). `tests/selfimprove/test_wiring_worker_fails_closed.py` asserts the child really refuses. |
| 5 | `requires_python_312` — `host python3 is 3.11`; stages 00/70 gate on `>= 3.12` and that gate is a real product check, so it is neither overridden nor lied to. |
| 2 | `bwrap is not installed` |
| 1 | `dpkg-deb or glib-compile-schemas not installed in environment` |
| 1 | `node not available for JS syntax check` |

Split by marker: 14 by marker (`requires_trusted_issuer` 9 + `requires_python_312` 5),
4 by missing host tool.

## Protected / sensitive files whose hash changed

`selfimprove/protected_hashes.json` — **all 6 entries MATCH**:

| file | sha256 (first 12) | status |
|---|---|---|
| `approval.py` | `a0a67a94633f` | match |
| `config.py` | `24b72381fb67` | match |
| `connectors/base.py` | `ca0cf3783f8b` | match |
| `evidence.py` | `f2666d703d68` | match |
| `landlock_policy.py` | `1ae8540a951d` | match |
| `net_policy.py` | `f22025c0993d` | match |

Cross-checked against the literal content of `2fbe42c` — byte identical, dead
code included.

But measured against **base `44e82ec3`**, six files listed in
`selfimprove/l7_sensitive_paths.json` do differ, and the reason matters:

| file | base | now | why |
|---|---|---|---|
| `features/celina/celina_pkg/approval.py` | `78161668d24f` | `a0a67a94633f` | was **drifted at base**, restored to its pin |
| `features/celina/celina_pkg/config.py` | `f11c7853b2bb` | `24b72381fb67` | drifted at base, restored to pin |
| `features/celina/celina_pkg/connectors/base.py` | `b2809c8fd769` | `ca0cf3783f8b` | drifted at base, restored to pin |
| `features/celina/celina_pkg/evidence.py` | `f278bbbadff0` | `f2666d703d68` | drifted at base, restored to pin |
| `features/celina/celina_pkg/net_policy.py` | `6784f7215d81` | `f22025c0993d` | drifted at base, restored to pin |
| `pyproject.toml` | `ccb926afcd39` | `b2249623025f` | intentional: formatter-only exclusion for the six pinned files + lint config conflict fixes |

So five sensitive files changed *because the pins were wrong at base and item 1
restored them*; `landlock_policy.py` was already correct. `pyproject.toml` is
the only sensitive-listed file edited for a different reason, and it is config,
not runtime logic. `protected_hashes.json`, `_sensitive_paths.py` and
`l7_sensitive_paths.json` were **not** edited; nothing was re-pinned.

## Item 2 — the history split, and one correction

13 commits, each self-describing with the rationale in the body:

```
65a5962 style(tests): apply ruff format to the broker test helpers
49842d7 test(broker): make the test-only broker impossible to activate outside pytest
c8c90ac refactor(selfimprove): satisfy the 40-line rule without behaviour change
e0bf14d fix(ci): remove the preflight interpreter override; mark installer tests
6a6f081 test(ci): fix the bwrap probe test and the Landlock interpreter-prefix failure
d772b58 fix(l7): resolve the nested .github/workflows entry from the repo root
9bd265a fix(tools): validate outbound URLs before consulting the executor gate
246a994 test(audit): fix the stale pre-migration approval stub (36 tests)
5052ec1 test(skip): register the skip markers and gate installer tests on the real python3
e9bec53 test(broker): test-only trusted issuer, scoped verify_for, fail-closed opt-out
03b1cae build(l7): stop the formatter rewriting hash-pinned files, and test the pins
1c08df8 fix(l7): restore the five drifted files to their pinned bytes
3bf61e2 style(tests): ruff format only -- tests/audit/unit (53 files)
```

The split reproduces the pre-split backup tree exactly (`git diff 91af3738` vs
the split point was reviewed; the 8-file delta is entirely item 3's deliberate
work — `pytest.ini` markers, the `conftest.py` skip hooks and the
`requires_python_312` markers on five test modules).

**Correction made while verifying:** `6f8394b` was labelled
`docs(sh): ... comment/whitespace-only` while it actually carried the
`pytest.ini` marker block and ~59 lines of real Python in `tests/conftest.py`.
The commit was reworded to `test(skip): register the skip markers and gate
installer tests on the real python3` with a body describing what it really does.
`git commit-tree` was used to keep every tree byte-identical — the resulting
HEAD `c8c90ac` had a tree identical to the old `9b8625f` (verified with
`git diff --quiet`). No other commit's message/content pair was found to
disagree.
