/*
 * macubuntu — Celina Island GNOME 50 Approval Card Module
 * Exports /org/macubuntu/CelinaIsland on the session D-Bus, rendering an
 * interactive glass approval pill for Visual Intelligence actions and
 * FastMCP Tier-2 tool confirmations.
 */

import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const DBUS_IFACE = `
<node>
  <interface name="org.macubuntu.CelinaIsland">
    <method name="RequestApproval">
      <arg type="s" direction="in" name="request_id"/>
      <arg type="s" direction="in" name="title"/>
      <arg type="s" direction="in" name="summary"/>
      <arg type="s" direction="in" name="action_label"/>
    </method>
    <signal name="ApprovalResolved">
      <arg type="s" name="request_id"/>
      <arg type="b" name="accepted"/>
    </signal>
  </interface>
</node>`;

/**
 * Animate `actor` towards `props` over `durationMs`, then call `onDone`.
 *
 * `actor.easeAsync()` is GNOME 50+ (Clutter 17). On 46-49 it does not exist,
 * and the old code called it unguarded -- which threw inside
 * RequestApproval(), so on 46-49 the card never animated *and* the code path
 * that arms the auto-dismiss timer was never reached. That is why both symptoms
 * shared one cause.
 *
 * `actor.ease()` exists on 46-51 and has the same start/end/duration shape, so
 * it is used when present. `easeAsync` is preferred on 50+ because it reports
 * completion; `ease()` reports none, so the completion callback is scheduled
 * with a plain GLib timeout instead. If neither exists (headless or a future
 * Clutter), the final values are applied immediately and `onDone` still runs --
 * the card must always end up rendered, and must always end up destroyed.
 */
function _tween(actor, props, durationMs, onDone = null) {
    let finished = false;
    const finish = () => {
        if (finished)
            return;
        finished = true;
        if (onDone)
            onDone();
    };

    if (typeof actor.easeAsync === 'function') {
        actor.easeAsync(Object.assign({ duration: durationMs }, props))
            .catch(() => {})
            .finally(finish);
        return;
    }

    if (typeof actor.ease === 'function') {
        actor.ease(Object.assign({ duration: durationMs }, props));
        GLib.timeout_add(GLib.PRIORITY_DEFAULT, durationMs + 20, () => {
            finish();
            return GLib.SOURCE_REMOVE;
        });
        return;
    }

    for (const [key, value] of Object.entries(props))
        actor[key] = value;
    finish();
}

export class CelinaApprovalController {
    constructor() {
        this._activeCard = null;
        this._timeoutId = 0;
        // D-04 (W0-02): register the object with an explicit method
        // dispatcher instead of wrapJSObject, whose handlers never see
        // the sender. Every call is authenticated against the bus-
        // reported sender UID before any method body runs.
        this._connection = Gio.DBus.session;
        const nodeInfo = Gio.DBusNodeInfo.new_for_xml(DBUS_IFACE);
        this._objectId = this._connection.register_object(
            '/org/macubuntu/CelinaIsland',
            nodeInfo.interfaces[0],
            invocation => this._onMethodCall(invocation),
            null,
            null
        );
    }

    _expectedUid() {
        // The approval UI runs inside the user's GNOME Shell, so the
        // only legitimate caller is a process of the same session UID.
        try {
            return new Gio.Credentials().get_unix_user();
        } catch (e) {
            return null; // fail closed: no expected UID, no dispatch
        }
    }

    _deny(invocation, reason) {
        // Revocation/denial takes priority over logging: deny first.
        invocation.return_dbus_error(
            'org.macubuntu.CelinaIsland.AccessDenied',
            `D-04 sender authentication failed: ${reason}`
        );
        log(`CelinaIsland D-04 denied ${invocation.get_method_name()} (${reason})`);
    }

    _onMethodCall(invocation) {
        const method = invocation.get_method_name();
        const sender = invocation.get_sender();
        if (!sender) {
            this._deny(invocation, 'missing-sender');
            return;
        }
        const expectedUid = this._expectedUid();
        this._connection.call(
            'org.freedesktop.DBus',
            '/org/freedesktop/DBus',
            'org.freedesktop.DBus',
            'GetConnectionCredentials',
            new GLib.Variant('(s)', [sender]),
            new GLib.VariantType('(a{sv})'),
            Gio.DBusCallFlags.NONE,
            -1,
            null,
            (conn, res) => {
                let uid = null;
                try {
                    const reply = conn.call_finish(res);
                    uid = extractUidFromCredentials(reply.deep_unpack());
                } catch (e) {
                    uid = null; // missing/malformed credentials -> reject below
                }
                const verdict = isAuthorizedSender(uid, expectedUid);
                if (!verdict.ok) {
                    this._deny(invocation, verdict.reason);
                    return;
                }
                // Authenticated. Dispatch — the only exposed method.
                if (method === 'RequestApproval') {
                    const [requestId, title, summary, actionLabel] =
                        invocation.get_parameters().deep_unpack();
                    this.RequestApproval(requestId, title, summary, actionLabel);
                    invocation.return_value(null);
                } else {
                    invocation.return_dbus_error(
                        'org.freedesktop.DBus.Error.UnknownMethod',
                        `Unknown method ${method}`
                    );
                }
            }
        );
    }

    RequestApproval(requestId, title, summary, actionLabel) {
        this._dismissCurrent(null, false);

        const card = new St.BoxLayout({
            vertical: true,
            style_class: 'celina-island-card',
            reactive: true,
            opacity: 0,
            translation_y: -16,
        });

        card.add_child(new St.Label({
            text: title,
            style_class: 'celina-island-title',
        }));

        card.add_child(new St.Label({
            text: summary,
            style_class: 'celina-island-summary',
        }));

        const btnRow = new St.BoxLayout({
            style_class: 'celina-island-actions',
            x_expand: true,
        });

        const approveBtn = new St.Button({
            label: actionLabel || 'Approve',
            style_class: 'celina-btn-approve',
            can_focus: true,
            reactive: true,
        });
        approveBtn.connect('clicked', () => this._resolve(requestId, true));

        const denyBtn = new St.Button({
            label: 'Dismiss',
            style_class: 'celina-btn-deny',
            can_focus: true,
            reactive: true,
        });
        denyBtn.connect('clicked', () => this._resolve(requestId, false));

        btnRow.add_child(approveBtn);
        btnRow.add_child(denyBtn);
        card.add_child(btnRow);

        const monitor = Main.layoutManager.primaryMonitor;
        Main.layoutManager.addChrome(card, { affectsInputRegion: true });
        card.set_position(
            Math.round(monitor.x + (monitor.width - 380) / 2),
            monitor.y + Main.panel.height + 10
        );
        this._activeCard = card;

        _tween(card, { opacity: 255, translation_y: 0 }, 220);

        // Auto-dismiss after 45s.
        //
        // `GLib.timeout_add_seconds_once` is GNOME 50+ (GLib 2.86+). On 46-49 it
        // does not exist, so the timer never armed and a card with no decision
        // stayed on screen forever -- the shell-version claim of 46+ was false
        // for exactly the behaviour a user relies on.
        //
        // `GLib.timeout_add_seconds` is available on every supported release.
        // The callback returns SOURCE_REMOVE so it behaves as a one-shot, and
        // the id is cleared before resolving so _dismissCurrent() cannot try to
        // remove an already-removed source.
        this._timeoutId = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 45, () => {
            this._timeoutId = 0;
            this._resolve(requestId, false);
            return GLib.SOURCE_REMOVE;
        });
    }

    _resolve(requestId, accepted) {
        this._connection.emit_signal(
            null,
            '/org/macubuntu/CelinaIsland',
            'org.macubuntu.CelinaIsland',
            'ApprovalResolved',
            new GLib.Variant('(sb)', [requestId, accepted])
        );
        this._dismissCurrent(requestId, accepted);
    }

    _dismissCurrent() {
        if (this._timeoutId) {
            GLib.Source.remove(this._timeoutId);
            this._timeoutId = 0;
        }
        if (!this._activeCard)
            return;

        const card = this._activeCard;
        this._activeCard = null;
        _tween(card, { opacity: 0, translation_y: -12 }, 160, () => {
            Main.layoutManager.removeChrome(card);
            card.destroy();
        });
    }

    destroy() {
        this._dismissCurrent();
        if (this._objectId) {
            this._connection.unregister_object(this._objectId);
            this._objectId = 0;
        }
    }
}
