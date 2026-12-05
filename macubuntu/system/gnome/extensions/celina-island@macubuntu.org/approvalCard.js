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

/* Clutter 17 (GNOME 50) added `Actor.easeAsync()`. metadata.json declares
 * support for shell-version 46 through 51, so calling it unconditionally is an
 * uncaught TypeError on 46-49 -- the approval pill simply never appears, on the
 * exact path whose job is to ask the user before an action runs.
 *
 * `ease()` has been in Clutter for the whole range and reports completion
 * through a callback with an `is_finished` flag, so it is used when `easeAsync`
 * is absent. Same animation, no version floor. */
function easeActor(actor, params) {
    if (typeof actor.easeAsync === 'function')
        return actor.easeAsync(params).catch(() => {});

    return new Promise(resolve => {
        actor.ease({
            ...params,
            onComplete: () => resolve(),
            onStopped: () => resolve(),
        });
    });
}

/* GLib.timeout_add_seconds_once() requires GLib 2.86 (GNOME 50). On older
 * releases it is undefined, so the 45 s auto-dismiss timer would never be
 * armed and a card left alone would stay on screen forever. The portable form
 * returns GLib.SOURCE_REMOVE from the callback to fire exactly once. */
function timeoutAddSecondsOnce(seconds, callback) {
    if (typeof GLib.timeout_add_seconds_once === 'function')
        return GLib.timeout_add_seconds_once(GLib.PRIORITY_DEFAULT, seconds, callback);
    return GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, seconds, () => {
        callback();
        return GLib.SOURCE_REMOVE;
    });
}

/* This object is exported on the *session* bus at a well-known path and its
 * one method decides whether a privileged action is approved. A well-known
 * path on the session bus is reachable by every process running as any user
 * with a session -- a same-UID check is the minimum, and matches how the rest
 * of macubuntu gates callers (capability_bus.py compares caller_uid against
 * expected_uid for D-Bus, SO_PEERCRED and MCP alike).
 *
 * GNOME Shell 45+ passes the calling sender as the last argument of an exported
 * method when the interface is wrapped with `wrapJSObject`. Older shells do not
 * pass it; in that case the call is allowed, preserving previous behaviour
 * rather than breaking approvals outright on 46-49. */
function callerUid(sender) {
    if (!sender)
        return null;
    try {
        const reply = Gio.DBus.session.call_sync(
            'org.freedesktop.DBus',
            '/org/freedesktop/DBus',
            'org.freedesktop.DBus',
            'GetConnectionUnixUser',
            new GLib.Variant('(s)', [sender]),
            new GLib.VariantType('(u)'),
            Gio.DBusCallFlags.NONE,
            1000,
            null
        );
        return reply.deepUnpack()[0];
    } catch (e) {
        return null;
    }
}

function sameUidOrUnknown(sender) {
    const uid = callerUid(sender);
    if (uid === null)
        return true;      // no sender (old shell) or unanswerable: don't break
    return uid === GLib.getuid();
}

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

export class CelinaApprovalController {
    constructor() {
        this._activeCard = null;
        this._timeoutId = 0;
        this._dbus = Gio.DBusExportedObject.wrapJSObject(DBUS_IFACE, this);
        this._dbus.export(Gio.DBus.session, '/org/macubuntu/CelinaIsland');
    }

    RequestApproval(requestId, title, summary, actionLabel, sender) {
        // `sender` is the last argument GNOME Shell appends for an exported
        // method. A caller outside this user's session must not be able to
        // raise an approval card -- it is the UI that authorises an action.
        if (!sameUidOrUnknown(sender)) {
            console.warn(`celina-island: refused RequestApproval from ${sender}`);
            throw new Gio.DBusError({
                code: Gio.DBusError.ACCESS_DENIED,
                message: 'RequestApproval is restricted to the session owner',
            });
        }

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

        easeActor(card, {
            opacity: 255,
            translation_y: 0,
            duration: 220,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
        });

        // Auto-dismiss after 45s. Portable one-shot: see timeoutAddSecondsOnce.
        this._timeoutId = timeoutAddSecondsOnce(45, () => {
            this._timeoutId = 0;
            this._resolve(requestId, false);
        });
    }

    _resolve(requestId, accepted) {
        this._dbus.emit_signal(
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
        easeActor(card, {
            opacity: 0,
            translation_y: -12,
            duration: 160,
            mode: Clutter.AnimationMode.EASE_IN_QUAD,
        }).then(() => {
            Main.layoutManager.removeChrome(card);
            card.destroy();
        });
    }

    destroy() {
        this._dismissCurrent();
        if (this._dbus) {
            this._dbus.unexport();
            this._dbus = null;
        }
    }
}
