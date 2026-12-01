"""Candidate GTK3 review view; not wired or verified on a real desktop.

A trusted launcher must supply authenticated transport and isolate untrusted
workers. This view only supplies controls to ApprovalReviewService and does
not prove a human read, understood, or intended any decision. Approve is
intentionally disabled: GTK layout and review behavior are not yet verified.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .approval_broker import ApprovalProtocolError
from .approval_transport import ReviewRequest, validate_card_for_display


class GtkApprovalView:
    """Plain-text, scrollable full-request view with per-request controls.

    Construct and invoke only on the GTK main thread. ``Gtk`` is injected so
    the service can be tested headlessly; the production UI must supply GTK3.
    A separately authenticated host must call ``on_close`` to cancel the
    review service if the window is closed.
    """

    def __init__(self, Gtk: Any, *, on_close: Callable[[], None]) -> None:
        if not callable(on_close):
            raise ValueError("close handler required")
        self._gtk = Gtk
        self._on_close = on_close
        self._window = Gtk.Window(title="Celina action review")
        self._window.set_default_size(720, 520)
        self._window.connect("delete-event", self._delete)
        self._panel = None
        self._token: object | None = None
        self._request_id: str | None = None
        self._closed = False

    def _delete(self, *_args: Any) -> bool:
        self._on_close()
        return True

    def show(
        self,
        request: ReviewRequest,
        mark_end: Callable[..., bool],
        acknowledge: Callable[[bool], bool],
        choose: Callable[[bool], bool],
    ) -> None:
        if self._closed or type(request) is not ReviewRequest:
            raise ValueError("review view unavailable")
        if request.display_text != validate_card_for_display(request.card):
            raise ApprovalProtocolError("review text does not match the full card")
        Gtk = self._gtk
        if self._panel is not None:
            self._window.remove(self._panel)
            self._panel.destroy()
        token = object()
        self._token = token
        self._request_id = request.card.request_id
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        panel.set_border_width(12)
        self._panel = panel
        self._window.add(panel)

        heading = Gtk.Label(
            label="Review preview only — approval is unavailable until the trusted UI is verified. You may deny."
        )
        heading.set_xalign(0)
        heading.set_line_wrap(True)
        panel.pack_start(heading, False, False, 0)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        text = Gtk.TextView()
        text.set_editable(False)
        text.set_cursor_visible(False)
        text.set_wrap_mode(Gtk.WrapMode.CHAR)
        text.set_monospace(True)
        # set_text is plain text, not Pango markup; do not truncate the card.
        text.get_buffer().set_text(request.display_text)
        scroll.add(text)
        panel.pack_start(scroll, True, True, 0)
        ack = Gtk.CheckButton(label="I have reviewed the complete request")
        ack.set_sensitive(False)
        panel.pack_start(ack, False, False, 0)
        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        approve = Gtk.Button(label="Approve")
        deny = Gtk.Button(label="Deny")
        approve.set_sensitive(False)
        buttons.pack_start(deny, False, False, 0)
        buttons.pack_start(approve, False, False, 0)
        panel.pack_start(buttons, False, False, 0)
        adjustment = scroll.get_vadjustment()
        reached = False

        def current() -> bool:
            return not self._closed and self._token is token

        def update_scroll(*_args: Any) -> None:
            nonlocal reached
            if not current():
                return
            page = adjustment.get_page_size()
            upper = adjustment.get_upper()
            value = adjustment.get_value()
            # Zero-sized/unlaid-out views must never unlock approval. Revoke
            # acknowledgement if the viewport moves or content is relaid out.
            at_end = (
                scroll.get_mapped() and page > 0 and upper >= page and value + page >= upper - 0.5
            )
            if at_end and not reached:
                if mark_end(True) is True:
                    reached = True
                    ack.set_sensitive(True)
            elif not at_end and reached:
                reached = False
                mark_end(False)
                ack.set_active(False)
                ack.set_sensitive(False)
                approve.set_sensitive(False)

        def toggled(*_args: Any) -> None:
            if not current():
                return
            checked = bool(ack.get_active())
            if checked and not reached:
                ack.set_active(False)
                approve.set_sensitive(False)
                return
            if acknowledge(checked) is not True:
                if checked:
                    ack.set_active(False)
                approve.set_sensitive(False)
                return
            # A fake toolkit cannot establish that GTK has finished laying
            # out the complete text. Keep approval disabled until a reviewed,
            # real-host implementation establishes the display invariant.
            approve.set_sensitive(False)

        def decide(value: bool) -> None:
            if value:
                return  # No positive decision from this unverified view.
            if current() and choose(value) is True:
                approve.set_sensitive(False)
                deny.set_sensitive(False)
                ack.set_sensitive(False)

        adjustment.connect("changed", update_scroll)
        adjustment.connect("value-changed", update_scroll)
        scroll.connect("map", update_scroll)
        scroll.connect("unmap", update_scroll)
        ack.connect("toggled", toggled)
        approve.connect("clicked", lambda *_: decide(True))
        deny.connect("clicked", lambda *_: decide(False))
        self._window.show_all()
        self._window.present()
        update_scroll()

    def hide(self, request_id: str) -> None:
        """A delayed hide for an older card cannot hide the current card."""
        if not self._closed and request_id == self._request_id:
            self._token = None
            self._request_id = None
            self._window.hide()

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._token = None
            self._request_id = None
            self._window.destroy()
