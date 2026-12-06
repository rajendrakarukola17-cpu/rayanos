# D6 — Broker Deployment for 1.0 (Wave-0 decision W0-03)

## Decision

For 1.0 the approval broker runs as a **same-UID systemd user service
with socket activation**:

- `system/systemd/celina-approval-broker.socket` binds the two
  AF_UNIX sockets (`approval-broker-cmd.sock`, `approval-broker-ui.sock`,
  mode 0600) and starts the service on first connection, passing the
  sockets as fds in ListenStream order (command first, ui second).
- `system/systemd/celina-approval-broker.service` runs the daemon.
  `approval_broker_daemon._bind_private_socket` adopts the passed fds
  when systemd provides them (`LISTEN_FDS`), and binds directly
  otherwise (the pre-existing deliberate manual-start path).
- Retained unchanged: mandatory `--expected-uid` (no `os.getuid()`
  fallback), connection-bound grants, `revoke_all()`, SO_PEERCRED peer
  checks, default-off posture (neither unit is installed/enabled by
  the installer; enabling either is the owner's deliberate, reviewed,
  per-host action per the service unit's header).

## Security limitation — read before enabling

**Same-UID deployment is NOT a dedicated-user isolation boundary.**
Any compromised process running as the desktop user's UID can attempt
to connect to the broker sockets. The controls that still bind are:
SO_PEERCRED `--expected-uid` peer binding, UI-secret authentication on
the UI socket, connection-bound (non-transferable) grants, and
`revoke_all()`. What same-UID deployment does *not* give you is
kernel-enforced separation between the broker and other user
processes. A **dedicated broker user is deferred to 1.1**; until then
this limitation is explicit and accepted for 1.0, not silently
implied away.

## Fail-closed posture

`_trusted_issuer_available()` in `celina_pkg/approval.py` remains
`False`: with the broker default-off, Tier-2 actuation stays
fail-closed. It must not be flipped until G4 live-host verification
passes (peer-UID checks, socket modes, audit chain, full-payload UI
on a real host). Socket activation does not change this: it changes
*who binds the sockets*, not whether an issuer is trusted.

## Client wiring

Unchanged: clients connect to the same socket paths
(`%h/.local/state/celina/…`). Socket activation is transparent to
them; the first connection simply also starts the daemon.

## Verification

- Daemon fd adoption: `tests/test_broker_socket_activation.py`
  (LISTEN_FDS parsing; adopting a real listening fd; direct-bind
  behaviour unchanged when no fds are passed).
- `tools/unit_hardening_review.py --gate`: the `.socket` unit must
  produce 0 unexplained findings.
- Live systemd user-session activation on a real host: **NOT
  VERIFIED** (G4).
