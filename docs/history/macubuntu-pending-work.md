# macubuntu pending-work check

**Status: test suite green on a supported interpreter; do not yet deploy or enable sensitive integrations.** The suite passes (see baseline below), but the P0 items are architectural — the trusted broker, MCP confinement and connector egress work are still outstanding, and the suite passing does not certify them. This is a snapshot of known work, not proof that every possible defect has been discovered. No Ubuntu host, network service or real external MCP server was operated as part of this check. Agents could not be spawned; the work was performed in scoped tracks.

## Changes made during this check

1. **Autonomy MCP direct execution — mitigated, functionality disabled.** `features/celina/celina_pkg/autonomy/mcp_loader.py::MCPLoader.call_tool` formerly started a server and sent `tools/call` without an authenticated broker. Three fake-only red tests demonstrated direct stdio, HTTP and routed domain execution; the method now returns a denial receipt without starting a server or sending an RPC. `execute_domain_tool` flows through this denial. `/home/user/macubuntu-autonomy-mcp-red.log`; `tests/test_autonomy_mcp_fail_closed.py`.
2. **Missing bubblewrap — mitigated for the requested-sandbox path.** `build_sandboxed_stdio_cmd` used to silently return the unsandboxed command if bubblewrap was absent, despite sandboxing being requested. It now raises `MCPPolicyError` before spawn. Two fake-only red tests reproduced the former behavior, and the opt-out path is explicitly tested. `tests/test_autonomy_mcp_sandbox_fail_closed.py`; `/home/user/macubuntu-mcp-sandbox-red.log`.
3. **Manifest version mapping — fixed with explicit user authorization.** `tools/manifest_integrity.py` now parses TOML and compares `celina_version` with `[celina].version` and `manifest_version` with `[manifest].version`. Genuine drift remains a warning; malformed/unreadable TOML produces an advisory. Canonical-hash and signature checks were not changed. `tests/test_manifest_version_mapping.py` covers correct distinct versions, both mismatches, canonical-hash tampering, malformed TOML and incomplete signature arguments. `/home/user/macubuntu-manifest-version-red.log` and `/home/user/macubuntu-manifest-version-green.log`.
4. **Focused offline runs:** 52 passed for MCP/integrity checks (`/home/user/macubuntu-current-focused.log`); 46 passed for manifest/MCP/protected-hash checks and unsigned manifest verification succeeded (`/home/user/macubuntu-manifest-version-green.log`). Each had one missing-asyncio-plugin warning, disposable repo/HOME and offline network isolation. No protected-hash entry or capability manifest was edited during this check. Verification without a public key and signature does not establish manifest authenticity.

**Important limitations:** direct `call_tool` denial does not protect other APIs or hostile code in the same process. `MCPLoader.start_server`, `start_all`, `list_tools`, `_stdio_rpc` and `_http_rpc`, and the separate `MCPManager.list_tools`/`_dispatch`, can still launch a configured process or communicate. The public `use_sandbox=False` opt-out remains possible, and even bwrap command construction is not proof of effective confinement. `MCPLoader` passes the ambient environment to servers; its shadow-vision mode does not unshare the network, and its generic HTTP RPC uses a requests session. Review and confine the entire startup/discovery/transport surface before enabling MCP. The user-facing consequence is that autonomy MCP tool execution is currently unavailable, including routed GUI/domain calls.

## Current test baseline and triage

**Re-measured on `main` at `b0ce4f2` (supersedes the 282-failure snapshot below).**

- Full run, this checkout, `PYTHONPATH=features/celina`, 3.11 interpreter:
  **6 failed, 3866 passed, 5 skipped**. The 282 figure in the previous snapshot
  was accurate when recorded and is now obsolete — the trusted-broker and
  test-broker work (`tests/_test_broker.py`, `tests/audit/unit/conftest.py`)
  closed the bulk of it, and the issuer/broker denials it counted are no longer
  the dominant cause.
- All 6 remaining failures are **environmental, not code**: `install.sh`'s
  preflight correctly refuses to proceed on Python < 3.12, and this sandbox has
  only 3.11. They are the dry-run/zero-side-effect installer tests
  (`test_installer_dryrun_rollback`, `test_install_uninstall_root`,
  `test_perceptual_stack`, `test_ai_os_boundaries`,
  `test_operational_trust`, `test_soak_and_concurrency`). CI runs 3.13 and its
  `lint-and-security-tests` job — which executes this same suite plus the 80%
  per-module coverage floors — is green.
- The 5 skips, enumerated (not estimated): 1 blocked on the trusted-issuer
  design — `test_resolve_pending_approved`, which asserts the allow branch of
  `AllowDenyGate.resolve_pending`, unreachable by design and documented in
  `ops/FIXES.md`; 2 needing `bwrap`; 1 needing `dpkg-deb` +
  `glib-compile-schemas`; 1 needing `node`. The second issuer-blocked test that
  used to be skipped here was rewritten to call `_record_execution` directly
  and now runs.

**Do not read this as "no functional defects".** It says the suite as written
passes on a supported interpreter. The P0 items below are architectural: they
are about whether the *right* things are tested, not whether the tests pass.

## Owner review queue (2026-12-02, updated 2026-12-02 post-#65/#82)

- [x] **Repins done (PR #65):** `evidence.py` manifest is now `2c1955a1911f0b124d4a61ad540b45cc57f1c972cf9f9b7cda2d15731261c991` and `landlock_policy.py` is `fa3e03b795658db56fb799299005bc811c4174b4609e9ddaee0d4e7e9f3b98f9` in `protected_hashes.json`, both matching the files on `main`; `tests/selfimprove/test_gate47_boundaries.py` passes (verified 2026-12-02). The older `5c748832...` figure above was superseded when `ruff format` ran in PR #62.
- [x] **Verified fixed on `main`, closure via PR keywords:** #50 (CODEOWNERS validator: `CODEOWNERS OK`), #53 (dependabot directories prefixed `/macubuntu/`, `pytest==9.0.3` in `requirements-dev.txt` + `tools/requirements-ci.txt`, `pip-audit --no-deps -r requirements-dev.txt` -> "No known vulnerabilities found"), #45 (`tests/test_gear0_utils_dispatch.py` passes), #41 and #34 (Agent-5 acceptance + broker + SSRF suites pass). The GitHub App token still gets 403 on direct issue writes, so these close via `Fixes` keywords on a merged PR. #36 already closed.
- [ ] **Remaining blocker:** #66 — remove `|| true` from `ops-layer.yml` only after the 9 listed failures are verified on a real Ubuntu CI host. In this sandbox they reproduce only as host-environment failures (preflight correctly refuses Debian/4 GB/Python 3.11; one needs `httpx`/pytest on PATH), so the gate must not be enabled from here. #67 items 1-3 are fixed (#65, #82); item 4 is #66.
- [ ] **Review open PRs:** #83 is a duplicate of merged #82 (installer validation) and is CONFLICTING/superseded — its owner should close it. Dependabot PRs #68-#81 await owner review. #16 (test-only broker) still open.

## Prioritized outstanding tasks

### P0 — before enabling actuation or release

- [ ] Build an independently protected launcher, authenticated UI–broker channel and principal/session binding, confined worker, broker-owned actuator dispatch, and one-use exact-argument authorization. Keep sensitive operations unavailable until the boundary is independently verified. The existing same-process Boolean callbacks are not sufficient. See `GATE47_APPROVAL_SECURITY_DESIGN.md` for a proposal, not a completed or approved deployment.
- [ ] Audit and constrain **both** MCP implementations, including startup, tool discovery, lower-level RPC, background launch, use_sandbox opt-out, environment/credential inheritance, configuration reload/revocation, remote transport, schema pin enforcement and child processes. The two direct `call_tool` checks are only partial mitigations. Review design choices before restoring functionality.
- [ ] Protect connector egress against DNS-rebinding/connection TOCTOU and proxy behavior **Progress (WP4, merged PR #46):** connector egress routes through `net_policy.safe_request` — per-hop redirect revalidation, fail-closed peer-IP check against the validated IP set, direct-only sessions (env proxies ignored), content-type allowlist; covered by `tests/test_connector_ssrf_toctou.py` and the Agent-5 acceptance suite (#35 closed). Still open: literal connect-time IP pinning (connection still dials the hostname; the peer is verified immediately post-connect before the body is read), and any further change to protected `connectors/base.py` requires new explicit scoped authorization.
- [ ] Audit skill persistence and provenance **Progress (WP5):** `skills.source_trust` column added with fail-closed `unknown` default and legacy migration; all persistence entry points (`learn_skill`, `save_last_actions_as_skill`, `recorder.stop_and_save`, `update_skill`, `heal_skill_from_last_trace`, builtin/everyday seeding) now declare and enforce provenance, and `run_skill` refuses replay of rows without persisted `user_direct` provenance. Covered by `tests/test_skill_provenance.py`. Still open: broker-owned replay remains unavailable by design, and provenance is caller-declared (not authenticated) until the trusted broker exists — do not treat this as a trust boundary. `learn_skill` defaults `source_trust` to `user_direct` and saves to SQLite; `update_skill`, trace healing and recording persistence require caller/provenance review. `run_skill` currently denies before replay because no broker-owned executor is available; this does not itself prevent unsafe persistence or establish a trust boundary.
- [ ] Verify package and tool provenance **Progress (WP6):** registry launchers (uvx/npx) now require an exact pin + real sha256 in `validate_server_policy`, and both spawn paths (MCPLoader, MCPManager) refuse to fall through to an unverified registry download when hash-verified cached resolution fails (`tests/test_mcp_registry_provenance.py`). All recorded pins re-verified live against PyPI/npm 2026-12-01 (wheels + tarballs match, incl. legacy section). Still open: `mcp_tools.lock.json` stays empty until a reviewed server run populates it (by design), registry signatures are not checked, and no server is enabled. Static configuration inventory: 30 configured MCP entries across two maps, zero enabled; eight have `@latest` and eight placeholder integrity indicators (counts overlap), and `mcp_tools.lock.json` contains no reviewed tool hashes. Inventory `/home/user/macubuntu-workspace-mcp-map.csv`; these are declarations, not verified installed servers.

### P1 — correctness and integration

- [x] Classify and resolve the failed test cases against the current expected safety behaviour without bypassing approval or disabling checks. **Resolved:** 282 -> 6, and the 6 are the Python-3.12 host-preflight gate, not code (see baseline above). The two socket fixtures were re-run under CI with normal networking and pass.
- [ ] Still worth doing: run the suite once on a real Python 3.12/3.13 Ubuntu host with bubblewrap, PyGObject and D-Bus installed, so the 5 environment skips and the 6 preflight failures are actually exercised rather than reasoned about.
- [ ] Install/verify dependencies in a disposable representative Python 3.12 Ubuntu environment, including pytest-asyncio, PyGObject, D-Bus and bubblewrap. Record provenance and avoid changing the user's system without authorization.
- [x] Resolve the web-watch unit design. `celina-web-watch@.timer` now sets `Unit=celina-web-watch@%i.service` and `WantedBy=timers.target` (explicit opt-in, not enabled by default); `celina-web-watch@.service` keeps `ConditionACPower=true`.
- [x] Correct the version-check mapping with explicit authorization; keep actual drift visible and preserve the integrity checks. The tool is security-owned and needs the appropriate independent review before release.
- [x] Diagnose the `artemis_run_task` risk-map-only extra. **Diagnosed and now gated:** it is not a count mismatch, it is a capability with a risk classification and an approval gate but no schema, handler, tier-2 entry, tool_domain or manifest entry. `stages/00-preflight.sh` now checks the reverse direction (`risk_names - schema_names`), which nothing did before, with the one reviewed case held in an explicit `KNOWN_UNCLASSIFIED_RISK` set. Full write-up in `macubuntu/ops/FIXES.md`.
- [ ] **Open, needs a product decision:** decide whether Celina exposes Android automation (Artemis: install APKs, send SMS, place calls, delete data) to the model at all. Exposing it means adding a `TOOL_SCHEMAS` entry, an `_APPROVAL_TOOL_MAP` handler, `tier2_approval_tools`, `tool_domains` and a signed manifest entry. Keeping it internal means removing it from `TOOL_RISK_MAP` and `ALWAYS_RECONFIRM_TOOLS`. Either way, then shrink `KNOWN_UNCLASSIFIED_RISK` to empty so the gate tightens by itself.
- [x] Review script executable modes against an authoritative baseline. **Resolved:** git records 9 files as `100755` and 847 as `100644`, with no other modes; every `100755` file is a script (`ops/bin/*.sh`, `ops/bin/check_deps.py`, `ops/tests/*.sh`, `tools/celina-vi-hotkey.sh`), and `find` reports no `.sh` outside 644/755/700. The 0744 hotkey is now 755. No non-Git history or mixed source remains to reconcile.

### P2 — release evidence and host gates

- [ ] Run configuration/integrity validation and relevant security tests in the representative environment; verify signed manifests using trusted independently provisioned keys, not merely matching local hashes. The existing hashes record accepted bytes, not security or authorship.
- [ ] Build from reviewed source, not the skipped prebuilt `.so` or `.deb`; validate reproducibility/provenance and safely package. Test install/upgrade/uninstall only on a disposable authorized Ubuntu target.
- [ ] Verify real target desktop/session behavior, accessible full-payload approval UI, actual sandbox/IPC isolation, model availability, hardware integrations, timer scheduling, recovery and representative user workflows. No target-host readiness claim is currently justified.

## Linear check

Read-only searches found no project named with `macubuntu` or `celina` and no open issue whose **title** contains those terms. These searches do not establish that the workspace has no relevant tasks: differently named projects or issues and descriptions were not exhaustively searched. No Linear records were modified.
