# Celina — Security Boundary Threat Model

Status: engineering threat model for the approval boundary work (Agent 2, Gate 47
follow-on). **Not an audit, not a certification, not production authorization.**
Nothing in this document enables any capability; every sensitive path remains
fail-closed (default-deny) unless and until the boundary described here is built
and independently verified on the target host.

Scope: `macubuntu/features/celina/celina_pkg` (router, approval, broker, MCP,
connectors, skills), the Celina daemons and helpers they spawn, and the
installer's security-relevant stages. Reviewed against commit-by-skill
`arena/6fd47dc5` branch state; tool classifications are generated from
`approval.TOOL_RISK_MAP` / `tools.TOOL_SCHEMAS` at the commit that introduces
this file, and the parity test `tests/test_risk_map_parity.py` keeps them equal.

## 1. Assets

| # | Asset | Examples | Why it matters |
|---|-------|----------|----------------|
| A1 | Host integrity & user data | filesystem, installed software, credentials, tokens | An action without consent is a compromise of the account |
| A2 | Approval integrity | approval UI, broker, grants, re-confirmation | The approval path is the only thing between a model turn and real action |
| A3 | Secrets | API keys, keyring, MCP server credentials, wallet material | Leaking secrets persists across sessions and machines |
| A4 | Tool availability boundaries | tier1 auto-tools vs tier2 approval-gated tools | Silent widening of auto-run tools defeats the consent model |
| A5 | Audit trail | broker/append-only logs, evidence ledger | Non-repudiation and post-incident analysis |
| A6 | Quarantine & skill trust | `list/approve/reject_quarantined_skill`, `learn_skill` | Persistence of untrusted code with elevated trust is self-propagation |

## 2. Trust boundaries

```
[ human ]            ← only source of approval authority
   │ (trusted UI, rendered by trusted process; full payload, accessible)
══════════════ TRUSTED BOUNDARY (target design) ══════════════
[ approval UI ]  ⇄  [ approval broker ]  →  [ action adapters → OS actuators ]
   ▲ authenticated, private channel (socketpair/socket 0600, SO_PEERCRED)
   │ grants: one-use, exact-argument, session-bound, expiry, nonce
══════════════ UNTRUSTED BELOW THIS LINE (today: everything same-process) ═══
[ Celina router / models / tools / MCP servers / connectors / web content ]
```

- The **human** is the approver; GUI screenshots are not proof of comprehension.
- The **broker** (when built and isolated per `GATE47_APPROVAL_SECURITY_DESIGN.md`)
  is the only component allowed to turn a matchable approval into a grant and
  consume it atomically at dispatch.
- **Today** the boundary is *not* established: the island UI, router and executors
  share a process, `approval._trusted_issuer_available()` is permanently `False`,
  and every sensitive path denies. That is the honest current posture.
- **MCP servers**, **connectors**, **web content**, **messages**, **documents** and
  **model output** are untrusted input, never authority.

## 3. Attackers

1. **Malicious or compromised web content** (a page telling the model to exfiltrate
   files, open URLs, run shell).
2. **Malicious MCP server** (declared but hostile server; server returns crafted
   tool results; server attempts rebinding/SSRF when Celina calls out).
3. **Prompt injection** via any retrieved content (docs, email, OCR, calendar,
   contacts, clipboard, tool output).
4. **Compromised same-user process** (another process running as the user, or
   in-process compromise inside the Celina process itself).
5. **Malicious local model/tool output** attempting confused-deputy behavior.

## 4. What a same-user attacker can and cannot do

Can (today, without any fix in this document):

- Read anything the user can read (this is inherent; the approval boundary does
  not confine a process that already has the user's authority).
- Call any Celina *denial* path; every sensitive path answers "Denied: …".
- Potentially invoke **tier1 read-only/local-mutation tools directly** if they are
  exposed without approval by design (see classification table; tiering is in
  `approval.py`, `config.py`, `neural-schema.json` and is parity-gated).
- Send nominally "read-only" data to network endpoints configured for those tools
  (e.g. `get_weather`, `web_search`) — read-only tools are *not* egress-free.

Cannot (by design, *when this boundary is complete and the broker is isolated*):

- Mint, forge, replay or swap an approval grant without the trusted broker.
- Turn a Boolean callback (or the absence of errors) into an authorization.
- Persist a skill at elevated trust without the provenance path (WP5) and, for
  executable skills, a broker grant.
- Reach `/proc`, keyrings, sockets or devices through tools that are not
  schema-registered; MCP servers stay quarantined until pinned (WP3).

Explicit non-claims:

- The broker design does **not** protect against a compromised/root host, a
  malicious compositor/UI, input injection on the real desktop, or attacks on
  the OS itself. It protects the *authorization decision* and the *exact
  argument binding*, not the machine.
- `SO_PEERCRED` authenticates a UID, not a same-UID process; isolation strength
  depends on the deployment (systemd sandboxing, separate user/namespace where
  chosen) — that verification is a host gate, not a code gate.
- Passing tests are scoped evidence. Nothing here certifies production readiness.

## 5. What is explicitly out of scope

- Defending the user from a malicious Ubuntu system, kernel, boot chain or firmware.
- Remote attestation, TPM-backed key storage, reproducible builds (tracked elsewhere).
- Multi-user/multi-principal authorization (single-user desktop model).
- Enterprises/MDM deployment, policy push, remote wipe.
- Verifying that a human *understood* an approval (acknowledgement is recorded,
  comprehension cannot be proven).

## 6. Tool classification (106 schema tools, generated from TOOL_RISK_MAP)

### read_only — 32
`audit_app_permissions`, `cache_status`, `diagnose_systemd_service`, `find_text_on_screen`, `get_clipboard`, `get_continuity_status`, `get_hardware_capabilities`, `get_highlighted_text`, `get_secret_vault_status`, `get_system_stats`, `get_upcoming_events`, `grep_code`, `inspect_ui_elements`, `list_files`, `list_quarantined_skills`, `list_running_apps`, `list_skills`, `mcp_list_servers`, `mcp_list_tools`, `prepare_meeting_context`, `read_document`, `read_file`, `read_function_signatures`, `read_lines`, `read_screen`, `search_active_app_menus`, `search_browser_bookmarks`, `search_contacts`, `search_files`, `search_in_files`, `search_memory`, `spotlight_query`

### local_mutation — 36
`clear_cache`, `close_application`, `control_airplay_mirror`, `control_connectivity`, `control_media`, `forget_skill`, `launch_android_mirror`, `learn_skill`, `link_knowledge`, `live_text_ocr`, `manage_default_apps`, `manage_goal`, `mount_ios_device`, `open_application`, `open_document`, `ponytail_evaluate`, `reject_quarantined_skill`, `remember_fact`, `respond_ios_notification`, `route_app_audio`, `save_last_actions_as_skill`, `save_workspace_snapshot`, `set_assistant_identity`, `set_brightness`, `set_clipboard`, `set_focus_mode`, `set_timer`, `set_volume`, `start_ios_continuity_camera`, `start_ipad_sidecar_weylus`, `start_recording`, `stop_recording`, `submit_goal`, `toggle_app_nap`, `update_skill`, `writing_tool_transform`

### file_write — 9
`convert_document`, `create_calendar_event`, `create_document`, `edit_document`, `edit_file`, `libreoffice_edit`, `move_file`, `trash_file`, `write_file`

### desktop_input — 11
`autonomous_gui_task`, `click_on_text`, `click_position`, `computer_click`, `computer_type`, `drag_and_drop`, `ghostdesk_click`, `press_hotkey`, `run_skill`, `scroll_screen`, `type_text`

### network_request — 9
`fetch_url_text`, `fetch_webpage`, `get_current_time_zone`, `get_news_headlines`, `get_weather`, `install_community_skill`, `mcp_call_tool`, `trigger_iot_webhook`, `web_search`

### message_send — 1
`compose_message`

### shell_host — 3
`code_sandbox`, `run_python_sandbox`, `run_shell_command`

### security_sensitive — 5
`approve_quarantined_skill`, `skilspector_scan`, `transcribe_system_audio`, `vision_analyze`, `vision_ocr`

**Credential-touching (by inspection, not a separate tier today):** `get_secret_vault_status` (status only, no secret material), `approve_quarantined_skill` (trust elevation), `install_community_skill` (code acquisition), `mcp_call_tool`/`mcp_list_*` (MCP credentials may flow through server env), `compose_message` (may embed user secrets in payload), `read_screen`/`vision_*` (may render secrets). None of these may be treated as "harmless" for exfiltration purposes.

### Reconciliation: `artemis_run_task` (107 ≠ 106)

`artemis_run_task` (Android automation over ADB: install APKs, send SMS, place
calls, delete data) had a `TOOL_RISK_MAP` entry and was in
`ALWAYS_RECONFIRM_TOOLS`, but **no schema, handler, tier2 entry, tool_domain or
capability-manifest entry** — invisible to the model, ungated at dispatch, and
the sole exception in the preflight reverse-parity check
(`KNOWN_UNCLASSIFIED_RISK`). It is not internal-versus-exposed; it is *not wired
at all*.

Resolution (this commit series): the `TOOL_RISK_MAP` and `ALWAYS_RECONFIRM_TOOLS`
entries are removed (the tool is not reachable, so nothing model-visible changes
and re-confirmation for it was already implied by the `SECURITY_SENSITIVE`
default class), `KNOWN_UNCLASSIFIED_RISK` is now empty so the preflight gate
tightens to zero exceptions, and `tests/test_risk_map_parity.py` enforces
|risk map| == |TOOL_SCHEMAS| == 106 forever. Registering the tool instead would
have exposed Android automation to the model, which is not authorized; if product
decides to expose it, that is a deliberate PR adding schema + handler + tier2 +
tool_domains + signed manifest entry + this test updated in one change.

## 7. Approval decision integrity (WP2 reference)

- Grants are one-use, exact-argument (canonical hash of tool + normalized args +
  principal/session + nonce + expiry), minted only after a matching approved
  response, consumed inside the broker at dispatch. Replay, argument-swap,
  wrong-session, expiry, forged handles and constructed grants all deny.
- The UI receives full canonical bytes; the broker/UI verify the same hash; no
  truncation is acceptable for security-relevant fields.
- Audit is append-only and hash-chained; verification re-derives the chain.
- Failure, uncertainty, unavailable broker or malformed input ⇒ deny. Denial is
  the safe state, not an error to be retried around.

## 8. Residual risks (accepted, recorded)

- Read-only tools can leak what they read (OCR, screenshots) if a caller with
  valid approval invokes them on sensitive content.
- Skill persistence: even provenance-checked skills are code; catalog hygiene and
  quarantine shipment policy remain the owner's responsibility.
- Connector egress: until WP4 lands, redirect handling validates the initial URL
  only; redirect chains and connection TOCTOU are documented residual risk.
- MCP: until WP3 lands, configured (disabled) servers are declarations only; the
  lock file is empty and must stay so until real hashes exist.
- Availability: fail-closed means sensitive features are simply unusable until
  each boundary is built and host-verified. That is intended.
