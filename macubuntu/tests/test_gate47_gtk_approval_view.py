"""Candidate GTK view logic with a fake toolkit; not real GTK/rendering tests."""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "features/celina"))
from celina_pkg.approval_broker import ActionSpec, ApprovalBroker
from celina_pkg.approval_gtk_view import GtkApprovalView
from celina_pkg.approval_transport import ReviewRequest, validate_card_for_display


class Widget:
    def __init__(self, *args, **kwargs):
        self.label = kwargs.get("label")
        self.children = []
        self.signals = {}
        self.sensitive = True
        self.mapped = True
        self.destroyed = False
    def connect(self, event, fn):
        self.signals.setdefault(event, []).append(fn)
    def emit(self, event):
        for fn in self.signals.get(event, []):
            fn(self)
    def add(self, child): self.children.append(child)
    def remove(self, child): self.children.remove(child)
    def pack_start(self, child, *_): self.children.append(child)
    def set_sensitive(self, val): self.sensitive = val
    def set_border_width(self, *_): pass
    def set_xalign(self, *_): pass
    def set_line_wrap(self, *_): pass
    def set_default_size(self, *_): pass
    def set_policy(self, *_): pass
    def set_editable(self, *_): pass
    def set_cursor_visible(self, *_): pass
    def set_wrap_mode(self, *_): pass
    def set_monospace(self, *_): pass
    def show_all(self): pass
    def present(self): pass
    def hide(self): self.mapped = False
    def destroy(self): self.destroyed = True
    def get_mapped(self): return self.mapped


class Adjustment(Widget):
    def __init__(self):
        super().__init__()
        self.page, self.upper, self.value = 0, 0, 0
    def get_page_size(self): return self.page
    def get_upper(self): return self.upper
    def get_value(self): return self.value


class Scroll(Widget):
    def __init__(self):
        super().__init__()
        self.adjustment = Adjustment()
    def get_vadjustment(self): return self.adjustment


class TextView(Widget):
    def __init__(self):
        super().__init__()
        self.buffer = SimpleNamespace(text=None)
        self.buffer.set_text = lambda text: setattr(self.buffer, "text", text)
    def get_buffer(self): return self.buffer


class CheckButton(Widget):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.active = False
    def get_active(self): return self.active
    def set_active(self, active):
        if self.active != active:
            self.active = active
            self.emit("toggled")


class FakeGtk:
    Orientation = SimpleNamespace(VERTICAL=0, HORIZONTAL=1)
    PolicyType = SimpleNamespace(AUTOMATIC=0)
    WrapMode = SimpleNamespace(CHAR=0)
    Window = Widget
    Box = Widget
    Label = Widget
    ScrolledWindow = Scroll
    TextView = TextView
    CheckButton = CheckButton
    Button = Widget


def request(text):
    spec = ActionSpec(validate=lambda x: x, target=lambda _: "fixture", may_display=lambda _: True,
                      execute=lambda _: None, risk="test", scope="fixture")
    broker = ApprovalBroker({"test": spec})
    card = broker.create_request("test", {"text": text}, principal="fixture")
    return ReviewRequest(card, validate_card_for_display(card))


def controls(view):
    panel = view._panel
    scroll = panel.children[1]
    ack = panel.children[2]
    deny, approve = panel.children[3].children
    return scroll, ack, deny, approve


def test_plain_full_text_and_explicit_controls_with_no_initial_layout():
    closed = []
    view = GtkApprovalView(FakeGtk, on_close=lambda: closed.append(True))
    req = request("x" * 900 + "\u202e")
    ended, acknowledged, choices = [], [], []
    view.show(req, lambda v=True: ended.append(v) or True,
              lambda v: acknowledged.append(v) or True, lambda v: choices.append(v) or True)
    scroll, ack, _, approve = controls(view)
    assert scroll.children[0].buffer.text == req.display_text
    assert req.card.canonical_bytes.decode("ascii") in scroll.children[0].buffer.text
    assert not ack.sensitive and not approve.sensitive
    approve.emit("clicked")  # programmatic event does not bypass local gating
    ack.set_active(True)
    assert not ack.get_active() and choices == [] and not ended
    scroll.adjustment.page, scroll.adjustment.upper, scroll.adjustment.value = 10, 100, 50
    scroll.adjustment.emit("value-changed")
    assert not ack.sensitive
    scroll.adjustment.value = 90
    scroll.adjustment.emit("value-changed")
    assert ended == [True] and ack.sensitive and not approve.sensitive
    ack.set_active(True)
    assert acknowledged[-1] is True and not approve.sensitive
    approve.emit("clicked")
    assert choices == [] and not approve.sensitive
    view.close()
    assert view._window.destroyed and closed == []


def test_scroll_away_revokes_ack_and_old_widget_events_are_stale():
    view = GtkApprovalView(FakeGtk, on_close=lambda: None)
    one, two = request("first"), request("second")
    ends, acks, choices = [], [], []
    callbacks = (lambda v=True: ends.append(v) or True, lambda v: acks.append(v) or True,
                 lambda v: choices.append(v) or True)
    view.show(one, *callbacks)
    scroll, ack, deny, approve = controls(view)
    scroll.adjustment.page, scroll.adjustment.upper, scroll.adjustment.value = 10, 100, 90
    scroll.adjustment.emit("value-changed")
    ack.set_active(True)
    assert not approve.sensitive
    scroll.adjustment.value = 0
    scroll.adjustment.emit("value-changed")
    assert ends == [True, False] and not ack.get_active() and not approve.sensitive
    approve.emit("clicked")
    assert not choices
    view.show(two, *callbacks)
    view.hide(one.card.request_id)
    assert view._request_id == two.card.request_id
    deny.emit("clicked")
    approve.emit("clicked")
    assert not choices
    _, _, current_deny, _ = controls(view)
    current_deny.emit("clicked")
    assert choices == [False]
    view.close()


def test_window_close_delegates_to_review_service():
    closed = []
    view = GtkApprovalView(FakeGtk, on_close=lambda: closed.append(True))
    view._window.emit("delete-event")
    assert closed == [True]
    view.close()


def test_fake_gtk_through_real_review_and_broker_protocol():
    import queue
    import socket
    from concurrent.futures import ThreadPoolExecutor
    from celina_pkg.approval_coordinator import ApprovalCoordinator
    from celina_pkg.approval_review import ApprovalReviewService
    from celina_pkg.approval_transport import BrokerUIChannel, UIApprovalChannel

    calls = []
    action = ActionSpec(validate=lambda x: x, target=lambda _: "fixture", may_display=lambda _: True,
                        execute=lambda x: calls.append(x) or "done", risk="test", scope="fixture")
    broker = ApprovalBroker({"test": action})
    host, ui = socket.socketpair()
    host.settimeout(2)
    ui.settimeout(2)
    channel, responder = BrokerUIChannel(host), UIApprovalChannel(ui)
    coordinator = ApprovalCoordinator(broker, channel, principal="fixture")
    scheduled = queue.Queue()
    holder = {}
    view = GtkApprovalView(FakeGtk, on_close=lambda: holder["service"].close())
    service = ApprovalReviewService(responder, scheduled.put, view, review_timeout=1)
    holder["service"] = service
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            worker = pool.submit(service.serve)
            result = pool.submit(coordinator.review_and_execute, "test", {"text": "hello"})
            scheduled.get(timeout=2)()  # run show on this fake UI/main thread
            scroll, ack, deny, approve = controls(view)
            approve.emit("clicked")
            assert calls == []
            scroll.adjustment.page, scroll.adjustment.upper, scroll.adjustment.value = 10, 100, 90
            scroll.adjustment.emit("value-changed")
            ack.set_active(True)
            approve.emit("clicked")
            assert calls == [] and not approve.sensitive
            deny.emit("clicked")
            assert not result.result(timeout=2).dispatched
            assert calls == []
            service.close()
            worker.result(timeout=2)
            while not scheduled.empty():
                scheduled.get_nowait()()
        assert view._window.destroyed
    finally:
        service.close()
        channel.close()


def test_view_refuses_truncated_or_changed_review_text():
    import pytest
    from celina_pkg.approval_broker import ApprovalProtocolError
    view = GtkApprovalView(FakeGtk, on_close=lambda: None)
    req = request("x" * 900)
    callbacks = (lambda *_: True, lambda *_: True, lambda *_: True)
    for text in (req.display_text[:100], req.display_text + "changed"):
        with pytest.raises(ApprovalProtocolError):
            view.show(ReviewRequest(req.card, text), *callbacks)
        assert view._panel is None
    view.close()
