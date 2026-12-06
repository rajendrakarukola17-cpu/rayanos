// Stubbed-GI node harness for D-04 sender authentication.
// senderAuth.js has no GI imports, so plain node can exercise the
// exact contract approvalCard.js enforces inside GNOME Shell.
// Live GNOME Shell behaviour remains NOT VERIFIED (docs/D04_DBUS_SENDER_AUTH.md).
import {extractUidFromCredentials, isAuthorizedSender, AUTHENTICATED_METHODS}
    from '../../system/gnome/extensions/celina-island@macubuntu.org/senderAuth.js';

let failures = 0;
function check(name, cond) {
    if (cond) {
        console.log(`ok ${name}`);
    } else {
        failures++;
        console.log(`FAIL ${name}`);
    }
}

// (a) same-UID accepted
check('same-uid accepted',
    isAuthorizedSender(extractUidFromCredentials({UnixUserID: 1000, ProcessId: 7}), 1000).ok);
// (b) different-UID rejected
check('different-uid rejected',
    isAuthorizedSender(extractUidFromCredentials({UnixUserID: 1001}), 1000).reason === 'uid-mismatch');
// (c) missing / malformed credentials rejected
check('missing credentials rejected',
    isAuthorizedSender(extractUidFromCredentials({}), 1000).reason === 'missing-credentials');
check('null credentials rejected',
    isAuthorizedSender(extractUidFromCredentials(null), 1000).reason === 'missing-credentials');
check('string uid malformed',
    isAuthorizedSender(extractUidFromCredentials({UnixUserID: '1000'}), 1000).reason === 'missing-credentials' ||
    !isAuthorizedSender(extractUidFromCredentials({UnixUserID: '1000'}), 1000).ok);
check('negative uid malformed',
    !isAuthorizedSender(-1, 1000).ok);
check('fractional uid malformed',
    !isAuthorizedSender(1000.5, 1000).ok);
// (d) unauthorized sender (root is a different UID here) rejected
check('root sender rejected when session uid expected',
    isAuthorizedSender(extractUidFromCredentials({UnixUserID: 0}), 1000).reason === 'uid-mismatch');
// expected UID unavailable -> fail closed
check('expected-uid unavailable fails closed',
    isAuthorizedSender(1000, null).reason === 'expected-uid-unavailable');
// (e) bookkeeping: the exposed method is listed for authenticated dispatch
check('RequestApproval listed', AUTHENTICATED_METHODS.includes('RequestApproval'));

if (failures > 0) {
    console.log(`${failures} FAILURES`);
    process.exit(1);
}
console.log('ALL PASS');
