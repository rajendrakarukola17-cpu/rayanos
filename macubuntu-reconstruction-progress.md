# macubuntu reconstruction and hardening progress

**Incomplete; not ready to deploy.** This workspace is a reconstructed working copy, not a verified Git checkout. The user explicitly chose source-only cleanup and then authorized restoring missing files from the public repository as a reference without replacing existing source. No actual host deployment or live service was performed.

## Reconstruction

- Reference: public commit `6d4d9ae9908d5b1bc059a59e3e5254d6124ef653`.
- **209 missing files restored**, 462 existing files identical, 84 existing files different and preserved, two prebuilt binaries (`celina_gear0_ffi.so` and the packaged `.deb`) deliberately not restored pending provenance and security review. All **590 pre-existing project file contents** matched their pre-restore hashes immediately after reconstruction. Full file-level manifest: `/home/user/macubuntu-reconstruction-manifest.csv`.
- Restored configs and capability manifests passed the respective offline integrity checks; the manifest verifier still reports a version warning (`manifest_version=1.0 != version.toml version=4.4`) whose semantics must be reviewed.
- Git metadata/history, removed backups and deleted earlier audit evidence were not restored. Do not infer this is a clean commit or that deleted unpublished history can be recovered.

## Changes after reconstruction

- `features/celina/celina_pkg/mcp_client.py`: an explicit MCP tool-name allowlist no longer bypasses the bound-approval path. With the current unavailable issuer, direct external MCP calls are denied, including previously allowlisted ones. This does **not** establish broker authentication, prevent other MCP paths from bypassing the gate, or prove process isolation.
- New `tests/test_mcp_explicit_allow_fail_closed.py`: four fake-only, temporary-config scenarios reproduced the pre-fix bypass (4 failed); after the fix they pass. No server or command ran.
- Revised the MCP HTTP SSRF regression to separately assert denial at the direct call and actual network-policy rejection through the transport helper, with the HTTP request function stubbed to fail if reached. This preserves the SSRF assertion without fabricating an approval issuer.
- Reapplied the already-reviewed web-watch AC condition move, keeping the public timer schedule unchanged. Timer-to-service binding, opt-in, installation and system/user context are still unresolved; no claim that the watcher runs.
- Restored user execute permission to `tools/celina-vi-hotkey.sh`, a previously authorized mode restoration. The full suite was run in the reconstructed workspace and some installer-oriented tests changed other script modes; later test runs were moved to a disposable copy. Review file modes against the intended deployment baseline before packaging.

## Tests

- Focused safety run on a disposable copy: **45 passed, 1 warning**, isolated network namespace, seccomp offline launcher, disposable HOME and no live services; `/home/user/macubuntu-reconstruction-selected.log`.
- Full isolated suite run **before** the subsequent web-watch/mode fixes: **289 failed, 3,356 passed, 2 skipped, 10 warnings, 2 errors**; `/home/user/macubuntu-reconstructed-full-test.log`. Two errors were live loopback SSRF test fixtures blocked by offline socket isolation. Failures include unavailable trusted approval, missing pytest-asyncio, protected-hash mismatches, missing/deleted Git context and other issues; not every failure is classified. These results are not a release pass. The full suite modified some script modes in the working copy despite isolated HOME; future full runs must use a disposable copy.
- PyGObject, pytest-asyncio and bubblewrap are absent in the current environment. No Ubuntu desktop, model-backed session, actual bwrap isolation, live MCP or target-hardware verification was performed.

## Latest full-suite recheck (offline disposable copy)

Following the connector change and three re-pins, a fresh complete offline run reports **282 failed, 3,373 passed, 2 skipped, 10 warnings, 2 errors** in 116 seconds: `/home/user/macubuntu-offline-full-recheck.log`. Disposable HOME remained empty. These are not all unique underlying defects and have not been individually classified. The six protected-write-boundary cases and protected-core hash test now pass. The error categories still include unavailable approval authority, missing async-plugin support and offline network restrictions; no test result constitutes target-host proof. The largest failure groups are the `test_tools_coverage*` files (e.g. 34, 28, 25, 20 in four files), requiring case-by-case investigation rather than bulk overrides. A sampled workspace-write failure explicitly reports `Denied: trusted approval issuer unavailable`; a self-improvement security probe expects an approval that the current deny-only engine cannot issue.

The full recheck also failed the hotkey executable check: the workspace file was again mode 0644 at the start of this turn, despite its earlier 0744 restoration. It was reset to 0744 after the recheck, but persistence across workspace snapshots is uncertain and must be verified; review modes as part of packaging. The suite result reflects the pre-reset state, and no untested reduction in failure count is claimed.

## Authorized connector merge and protected pins

The user authorized the targeted connector merge and only these three hash updates. `connectors/base.py` now invokes `validate_public_url` after the enabled/host-allowlist checks; the existing fail-closed Boolean callback behavior was retained. Before the edit, four offline URL cases reached the forbidden fake HTTP opener (red); after, focused tests cover explicitly allowlisted insecure schemes, loopback, metadata, internal hostname, mixed DNS results, embedded credentials, a fake-DNS public hostname, the independent allowlist and a Boolean callback on a sensitive fake action. No live network request was made. Connector/MCP/approval/SSRF selected tests: **66 passed, 1 warning**, `/home/user/macubuntu-connector-validation-green.log`.

After review, only the three explicitly authorized manifest values were updated:

- `approval.py`: `a0a67a94633ff1ff03c4e1c3f66fb453fa08a60a540c6e674edd9747c94d3e68` (deny-only draft).
- `config.py`: `24b72381fb67fe19732ad19ba131310667e914535f91a551fed28f8935818ebd` (retains local SmolLM default, not a tested model availability claim).
- `connectors/base.py`: `ca0cf3783f8b728f31ecd68855560b4b4127f696d4606031b5476e387f987149` (additional URL validation while retaining fail-closed approval).

The three other manifest values were verified unchanged from the recorded pre-edit manifest, and all six match file bytes: `/home/user/macubuntu-protected-repin-verification.log`. The earlier temporary public archive was no longer present, so this comparison used the recorded pre-edit values, not a fresh archive. Protected core/tamper/boundary and connector/MCP tests: **24 passed, 1 warning**, `/home/user/macubuntu-protected-repin-tests.log`. These pins record accepted exact bytes; they do **not** prove security, authorship or trustworthiness of the manifest.

**Critical limitation:** URL validation is a preconnection check; `_http_request` subsequently uses `urllib` and does not pin the resolved address or verify the peer, leaving DNS rebinding/TOCTOU and proxy behavior unproven. It blocks redirects by default, but when `allow_redirects=True` is explicitly requested the standard opener is used without documented per-hop validation. No explicit such call site was found in the connector directory, but the API permits it. Do not treat this as an SSRF-safe network boundary.

## Remaining work

Preserve current source and independently review the accepted protected bytes; remediate connector network TOCTOU/redirect risks under an appropriately scoped protected-file authorization. Audit both MCP loaders and all direct actions, including skill persistence. Implement an independently trusted launcher, authenticated IPC and derived principal, isolated worker, accessible approval view and broker-owned dispatch; current availability checks are not a process security boundary. Classify full-suite failures, restore legitimate behavior without blanket test overrides, address tool-risk parity, dependency/provenance and executable modes, reconcile timer design and opt-in, then run required isolated audits and explicit real-host gates. There is no basis to claim complete functionality or deployment readiness.

## Latest pending-work check

See `/home/user/macubuntu-pending-work.md` for the prioritized outstanding work and `/home/user/macubuntu-pending-test-failures.csv` for the previous full-run test IDs with mechanical triage signals. Direct autonomy MCP calls now deny without a broker; requested bubblewrap no longer silently falls back when absent. This does not secure MCP startup, discovery, lower-level transport or same-process code. With explicit user authorization, the security-owned manifest verifier now compares each manifest version to the corresponding TOML section, while preserving hash/signature checks. Focused regression: 46 passed, one warning; unsigned verifier reports matching hashes and copies, without the false drift warning. These are not release or signature-authenticity proofs.

Final complete offline run after the authorized verifier fix: **282 failed, 3,385 passed, 2 skipped, 10 warnings, 2 errors**; `/home/user/macubuntu-final-offline-full.log`. Failure IDs were identical to the prior 282-failure run.
