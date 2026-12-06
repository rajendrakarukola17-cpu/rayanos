// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * D-04 D-Bus sender authentication (Wave-0 decision W0-02).
 *
 * Pure functions, no GI imports, so the contract can be unit-tested
 * outside GNOME Shell (node harness in macubuntu/tests/js/). The
 * GNOME side (approvalCard.js) obtains the caller's credentials from
 * the bus daemon itself via GetConnectionCredentials(sender) — never
 * from a caller-supplied argument — and passes the unpacked a{sv}
 * dict here.
 *
 * Contract: a sender is authorized iff the bus reports a UnixUserID
 * that is a non-negative integer exactly equal to the expected UID
 * (the session UID the approval UI runs as). Missing, malformed or
 * mismatched credentials are rejected. See
 * macubuntu/docs/D04_DBUS_SENDER_AUTH.md.
 */

export function extractUidFromCredentials(creds) {
    if (!creds || typeof creds !== 'object')
        return null;
    const uid = creds.UnixUserID;
    if (typeof uid !== 'number' || !Number.isInteger(uid) || uid < 0)
        return null;
    return uid;
}

export function isAuthorizedSender(uid, expectedUid) {
    if (typeof expectedUid !== 'number' || !Number.isInteger(expectedUid) || expectedUid < 0)
        return {ok: false, reason: 'expected-uid-unavailable'};
    if (uid === null || uid === undefined)
        return {ok: false, reason: 'missing-credentials'};
    if (typeof uid !== 'number' || !Number.isInteger(uid) || uid < 0)
        return {ok: false, reason: 'malformed-credentials'};
    if (uid !== expectedUid)
        return {ok: false, reason: 'uid-mismatch'};
    return {ok: true, reason: 'ok'};
}

// Every D-Bus method the island interface exposes. The dispatcher in
// approvalCard.js authenticates BEFORE dispatching, so membership
// here is defence-in-depth bookkeeping: the guard test fails if the
// interface gains a method that is not listed (and therefore not
// reviewed) here.
export const AUTHENTICATED_METHODS = Object.freeze(['RequestApproval']);
