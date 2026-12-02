# Approval issuer-key custody (issue #41 follow-up)

## Broker ENABLED (CELINA_APPROVAL_BROKER_MODE=1 in the assistant process)
- The broker daemon is the only holder of the issuer key
  (CELINA_APPROVAL_ISSUER_KEY, provisioned by the trusted launcher to the
  broker process only; the daemon already scrubs its env after reading
  CELINA_BROKER_UI_SECRET, and the same discipline applies to the issuer key).
- The assistant process holds NO issuer key: `approval._issuer_key()` returns
  None in broker mode and ignores CELINA_APPROVAL_ISSUER_KEY even if one is
  leaked into the assistant's environment.
- Consequences: `mint_approval_token()` in the assistant produces unsigned
  tokens that can never verify; self-constructed ApprovalToken instances are
  rejected; the assistant must request one-use, argument-bound grants over
  the broker command socket (see approval_broker_daemon.py).
- NOT protected even in broker mode: a compromised host/OS or a same-UID
  process that can ptrace/impersonate the broker or UI process; a human who
  approves without reading; launcher/deployment mistakes (wrong UID, key
  leaked by the launcher). SO_PEERCRED proves UID, not intent.

## Broker DISABLED (default today)
- `_trusted_issuer_available()` is False, so EVERY bound approval denies,
  regardless of signatures. That fail-closed denial — not the HMAC — is the
  production protection in this mode.
- The HMAC signature + per-process fallback key exist so tests and the
  simulated issuer can mint/verify inside one process. They provide NO
  production protection while the broker is disabled, and must not be cited
  as a trust boundary.
- Nothing is enabled by default: no Tier-2 tool executes without the broker
  (tools.execute_tool denies Tier-2 when approval_broker_available() is
  False, i.e. broker down or disabled).
