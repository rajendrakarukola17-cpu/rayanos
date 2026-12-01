"""Review lifecycle integration using fake UI and local sockets, not real GTK."""
import queue
import socket
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "features/celina"))
from celina_pkg.approval_broker import ActionSpec, ApprovalBroker
from celina_pkg.approval_coordinator import ApprovalCoordinator
from celina_pkg.approval_review import ApprovalReviewService
from celina_pkg.approval_transport import BrokerUIChannel, UIApprovalChannel


class FakeView:
    def __init__(self):
        self.shown = queue.Queue()
        self.hidden = []
        self.closed = threading.Event()
    def show(self, request, mark_end, acknowledge, choose):
        self.shown.put((request, mark_end, acknowledge, choose))
    def hide(self, request_id):
        self.hidden.append(request_id)
    def close(self):
        self.closed.set()


def schedule(fn):
    fn()


def setup(timeout=1):
    calls = []
    action = ActionSpec(validate=lambda x: x, target=lambda _: "fixture", may_display=lambda _: True,
                        execute=lambda x: calls.append(x) or "done", risk="test", scope="fixture")
    broker = ApprovalBroker({"test": action})
    host, ui = socket.socketpair()
    host.settimeout(2)
    ui.settimeout(2)
    channel = BrokerUIChannel(host)
    responder = UIApprovalChannel(ui)
    coordinator = ApprovalCoordinator(broker, channel, principal="fixture")
    view = FakeView()
    service = ApprovalReviewService(responder, schedule, view, review_timeout=timeout)
    return broker, channel, coordinator, view, service, calls


def test_full_review_requires_end_and_ack_then_dispatches_exact_request():
    broker, channel, coordinator, view, service, calls = setup()
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            worker = pool.submit(service.serve)
            result = pool.submit(coordinator.review_and_execute, "test", {"text": "hello"})
            req, end, ack, choose = view.shown.get(timeout=2)
            assert req.card.canonical_bytes.decode("ascii") in req.display_text
            assert req.card.payload_hash in req.display_text
            assert not choose(True)
            assert not ack(True)
            assert end()
            assert not choose(True)
            assert ack(True)
            assert choose(True)
            assert not choose(True)
            assert result.result(timeout=2).value == "done"
            assert calls == [{"text": "hello"}]
            service.close()
            worker.result(timeout=2)
        assert view.closed.is_set() and not broker._pending and not broker._grants
    finally:
        service.close()
        channel.close()


def test_old_callbacks_cannot_approve_new_review():
    broker, channel, coordinator, view, service, calls = setup()
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            worker = pool.submit(service.serve)
            first = pool.submit(coordinator.review_and_execute, "test", {"n": 1})
            _, old_end, old_ack, old_choose = view.shown.get(timeout=2)
            assert old_choose(False)
            assert not first.result(timeout=2).dispatched
            second = pool.submit(coordinator.review_and_execute, "test", {"n": 2})
            _, end, ack, choose = view.shown.get(timeout=2)
            assert not old_end() and not old_ack(True) and not old_choose(True)
            assert end() and ack(True) and choose(True)
            assert second.result(timeout=2).dispatched
            assert calls == [{"n": 2}]
            service.close()
            worker.result(timeout=2)
        assert not broker._pending and not broker._grants
    finally:
        service.close()
        channel.close()


def test_review_timeout_closes_and_ignores_late_callbacks():
    _, channel, coordinator, view, service, calls = setup(timeout=0.1)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            worker = pool.submit(service.serve)
            result = pool.submit(coordinator.review_and_execute, "test", {})
            _, end, ack, choose = view.shown.get(timeout=2)
            assert not result.result(timeout=2).dispatched
            worker.result(timeout=2)
            assert not end() and not ack(True) and not choose(True)
            assert not calls and view.closed.is_set()
    finally:
        service.close()
        channel.close()


def test_view_error_fails_closed():
    broker, channel, coordinator, view, service, calls = setup()
    def broken(*_):
        raise RuntimeError("display failed")
    view.show = broken
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            worker = pool.submit(service.serve)
            result = pool.submit(coordinator.review_and_execute, "test", {})
            assert not result.result(timeout=2).dispatched
            worker.result(timeout=2)
        assert view.closed.is_set() and not calls and not broker._grants
    finally:
        service.close()
        channel.close()


def test_close_while_reviewing_cancels_without_decision():
    _, channel, coordinator, view, service, calls = setup()
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            worker = pool.submit(service.serve)
            result = pool.submit(coordinator.review_and_execute, "test", {})
            _, end, ack, choose = view.shown.get(timeout=2)
            service.close()
            assert not end() and not ack(True) and not choose(True)
            assert not result.result(timeout=2).dispatched
            worker.result(timeout=2)
        assert not calls
    finally:
        service.close()
        channel.close()


def test_ack_can_be_revoked_and_non_boolean_responses_do_not_count():
    _, channel, coordinator, view, service, calls = setup()
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            worker = pool.submit(service.serve)
            result = pool.submit(coordinator.review_and_execute, "test", {})
            _, end, ack, choose = view.shown.get(timeout=2)
            assert end() and ack(True)
            assert not choose(1) and not ack(1)
            assert ack(False)
            assert not choose(True)
            assert choose(False)
            assert not result.result(timeout=2).dispatched
            service.close()
            worker.result(timeout=2)
        assert not calls
    finally:
        service.close()
        channel.close()


def test_lost_end_position_revokes_prior_acknowledgement():
    _, channel, coordinator, view, service, calls = setup()
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            worker = pool.submit(service.serve)
            result = pool.submit(coordinator.review_and_execute, "test", {})
            _, end, ack, choose = view.shown.get(timeout=2)
            assert end() and ack(True)
            assert end(False)
            assert not choose(True) and not ack(True)
            assert end() and not choose(True)
            assert ack(True) and choose(True)
            assert result.result(timeout=2).dispatched
            service.close()
            worker.result(timeout=2)
        assert calls == [{}]
    finally:
        service.close()
        channel.close()


def test_delayed_scheduled_show_is_ignored_after_timeout():
    broker, channel, coordinator, view, old_service, calls = setup()
    old_service.close()
    # Use a fresh socket/channel; the old service owns and closed its channel.
    host, ui = socket.socketpair()
    host.settimeout(2)
    ui.settimeout(2)
    channel.close()
    channel = BrokerUIChannel(host)
    responder = UIApprovalChannel(ui)
    coordinator = ApprovalCoordinator(broker, channel, principal="fixture")
    scheduled = queue.Queue()
    view = FakeView()
    service = ApprovalReviewService(responder, scheduled.put, view, review_timeout=0.1)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            worker = pool.submit(service.serve)
            result = pool.submit(coordinator.review_and_execute, "test", {})
            delayed_show = scheduled.get(timeout=2)
            assert not result.result(timeout=2).dispatched
            worker.result(timeout=2)
            delayed_show()
            assert view.shown.empty()
            while not scheduled.empty():
                scheduled.get_nowait()()
        assert view.closed.is_set() and not calls
    finally:
        service.close()
        channel.close()


def test_scheduler_failure_closes_channel_and_denies():
    broker, channel, _, view, old_service, calls = setup()
    old_service.close()
    host, ui = socket.socketpair()
    host.settimeout(2)
    ui.settimeout(2)
    channel.close()
    channel = BrokerUIChannel(host)
    responder = UIApprovalChannel(ui)
    coordinator = ApprovalCoordinator(broker, channel, principal="fixture")
    def broken_schedule(_):
        raise RuntimeError("scheduler unavailable")
    service = ApprovalReviewService(responder, broken_schedule, view, review_timeout=1)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            worker = pool.submit(service.serve)
            result = pool.submit(coordinator.review_and_execute, "test", {})
            assert not result.result(timeout=2).dispatched
            worker.result(timeout=2)
        assert not calls and not broker._pending and not broker._grants
    finally:
        service.close()
        channel.close()


def test_only_one_concurrent_choice_resolves_review():
    _, channel, coordinator, view, service, calls = setup()
    try:
        with ThreadPoolExecutor(max_workers=12) as pool:
            worker = pool.submit(service.serve)
            result = pool.submit(coordinator.review_and_execute, "test", {})
            _, end, ack, choose = view.shown.get(timeout=2)
            assert end() and ack(True)
            barrier = threading.Barrier(8)
            def vote(_):
                barrier.wait()
                return choose(True)
            votes = list(pool.map(vote, range(8)))
            assert votes.count(True) == 1
            assert result.result(timeout=2).dispatched
            service.close()
            worker.result(timeout=2)
        assert calls == [{}]
    finally:
        service.close()
        channel.close()


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf"), 301, True, "60"])
def test_invalid_review_timeout_rejected(timeout):
    host, ui = socket.socketpair()
    host.settimeout(1)
    ui.settimeout(1)
    responder = UIApprovalChannel(ui)
    try:
        with pytest.raises(ValueError):
            ApprovalReviewService(responder, schedule, FakeView(), review_timeout=timeout)
    finally:
        responder.close()
        host.close()
