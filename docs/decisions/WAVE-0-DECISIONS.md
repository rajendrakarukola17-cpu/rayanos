# Wave 0 Architecture Decisions
Project: RayanOS
Target: 0.1.0-rc1, followed by 1.0.0
Status: Approved direction; implementation and verification remain tracked separately
Release verdict: NOT RELEASE-VERIFIED

## W0-01 — Project License
Decision: Adopt Apache License 2.0 for original RayanOS code, subject to a source-provenance and compatibility audit.
- Preserve all third-party license notices and attribution.
- Do not relicense GPL-derived GNOME extension code as Apache-2.0.
- Files/directories derived from GPL-licensed upstream code must retain the applicable GPL license and notices.
- Record provenance and license conclusions before changing the repository's top-level LICENSE.
Owner: Agent 5. Gate: License/provenance audit complete.

## W0-02 — D-04 D-Bus Sender Authentication
Decision: Use GetConnectionCredentials to obtain the caller's UID and validate it on every D-Bus method invocation.
- Authenticate the actual D-Bus sender, not a caller-supplied UID argument.
- Reject missing, malformed, or mismatched credentials.
- Apply the check to every exposed method, including future methods.
- Document the design; add tests for same-UID acceptance, different-UID rejection, missing credentials, unauthorized senders.
- Defer polkit integration.
Owner: Agent 2 / security. Gate: D-04 tests and review pass.

## W0-03 — D6 Broker Deployment
Decision: For 1.0, use a same-UID systemd user service with socket activation.
- Retain mandatory --expected-uid; connection-bound grants; revoke-all.
- Apply D-04 sender authentication to every method.
- Keep broker availability fail-closed until G4 passes.
- Defer a dedicated broker user (and its install/permission complexity) to 1.1.
- Document that same-UID deployment is NOT a dedicated-user isolation boundary.
Owner: Agent 2 / security. Gate: D-04 and G4 pass; broker unavailable until then.

## W0-04 — Main Branch Protection (R3-02)
Decision: Protect main with required CI checks and prohibit force-pushes.
- Require the four core workflows' job checks; require PRs before merging.
- Block force-pushes and branch deletion; do not weaken checks to get green.
- Keep owner-controlled merge authority.
Owner: Repository owner. Gate: GitHub ruleset/branch protection active and verified.

## Release Integrity
These decisions do not constitute release verification. The verdict remains NOT RELEASE-VERIFIED until the owner approves the release after all required gates pass.
