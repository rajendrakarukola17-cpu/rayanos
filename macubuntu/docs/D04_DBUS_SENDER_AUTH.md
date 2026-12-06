# D-04 — D-Bus Sender Authentication (Wave-0 decision W0-02)

Status: implemented for the Celina island approval export; **live
GNOME Shell behaviour NOT VERIFIED** (no live GNOME host in CI; the
contract is verified by a stubbed node harness and structural guards).

## Seam

`macubuntu/system/gnome/extensions/celina-island@macubuntu.org/approvalCard.js`
exports `/org/macubuntu/CelinaIsland` (`org.macubuntu.CelinaIsland.RequestApproval`).
Previously it used `Gio.DBusExportedObject.wrapJSObject`, whose method
handlers never learn who called them: **any** same-session process
could ask the island to render an approval card. That is the D-04 gap.

## Contract (W0-02)

1. The object is registered with `Gio.DBusConnection.register_object`
   and an explicit dispatcher (`_onMethodCall`), so the
   `Gio.DBusMethodInvocation` — and therefore the sender — is visible.
2. On **every** method call, before any method body runs, the
   dispatcher asks the bus daemon itself for the caller's credentials:
   `org.freedesktop.DBus.GetConnectionCredentials(sender)` → `a{sv}`
   with `UnixUserID`. **The UID is never taken from a caller-supplied
   argument** (there is no UID argument, by design).
3. The pure validator (`senderAuth.js`, no GI imports) authorizes iff
   `UnixUserID` is a non-negative integer exactly equal to the
   expected UID. The expected UID is the approval UI's own session UID
   (`Gio.Credentials().get_unix_user()` of the Shell process): the
   island is a same-UID user-session component, so the only legitimate
   caller is a process of the same UID.
4. Failure modes, all fail-closed, all rejected **before** dispatch:
   missing sender · `GetConnectionCredentials` error (treated as
   missing) · `UnixUserID` absent (`missing-credentials`) · non-integer/
   negative/string UID (`malformed-credentials`) · different UID
   (`uid-mismatch`) · expected UID unavailable
   (`expected-uid-unavailable`). Rejection returns the D-Bus error
   `org.macubuntu.CelinaIsland.AccessDenied`.
5. Unknown methods are authenticated first, then answered with
   `UnknownMethod` — authentication is not conditional on the method
   being known.

## Audit behaviour

Denial takes priority over logging (revocation-first rule): the
dispatcher returns the error to the caller first, then logs one line
(`CelinaIsland D-04 denied <method> (<reason>)`). No approval card is
rendered, no `ApprovalResolved` signal is emitted, and no request
state is created for a denied call. Accepted calls follow the normal
card flow; the eventual user decision (approve/dismiss/timeout) is
what `ApprovalResolved` reports — sender-auth acceptance is not an
approval.

## Adding a method

Add it to the interface XML **and** to `AUTHENTICATED_METHODS` in
`senderAuth.js` (with review). `tests/test_d04_sender_auth.py` fails
if the interface gains a method that is not listed/dispatch-guarded,
so an unauthenticated export cannot land silently.

## Broker D-Bus export

None exists: the approval broker daemon speaks AF_UNIX sockets with
SO_PEERCRED `--expected-uid` checks (`approval_broker_daemon.py`), not
D-Bus. If a D-Bus export is ever added to the broker, this same
contract applies to it.

## Verification

- `tests/js/run_sender_auth_tests.mjs` under node (stubbed harness):
  same-UID accepted; different-UID, missing, malformed and
  expected-UID-unavailable rejected.
- `tests/test_d04_sender_auth.py`: runs the node harness (skips if
  node is absent), checks both JS files parse, and structurally
  guards that dispatch happens only after the credentials call.
- Live GNOME Shell (real Shell, real session bus, foreign-UID caller):
  **NOT VERIFIED** — requires a live host (G4).
