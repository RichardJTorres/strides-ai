"""Deterministic admission and worker lifecycle tests (no provider calls)."""

import threading

import pytest
from fastapi import HTTPException

from strides_ai import db
from strides_ai.api.conversations import ConversationCoordinator


class FakeBackend:
    label = "captured-model"

    def __init__(self, entered, finish, fail=False):
        self.entered, self.finish, self.fail = entered, finish, fail

    def stream_turn(self, system, message, on_token, attachments=None):
        self.entered.set()
        assert self.finish.wait(5)
        if self.fail:
            raise RuntimeError("provider failed")
        on_token(message)
        return "reply:" + message, [], []


def test_admission_and_parallel_modes(tmp_db):
    entered, finish = threading.Event(), threading.Event()
    histories = []

    def factory(mode):
        histories.append((mode, db.get_recent_messages(mode=mode)))
        return FakeBackend(entered, finish)

    coordinator = ConversationCoordinator(factory)
    running = coordinator.acquire("running")
    coordinator.start(running, "running prompt", "run", "run", None)
    assert entered.wait(2)
    with pytest.raises(HTTPException) as exc:
        coordinator.acquire("running")
    assert exc.value.status_code == 409
    with pytest.raises(HTTPException) as exc:
        coordinator.acquire("invalid")
    assert exc.value.status_code == 400
    cycling = coordinator.acquire("cycling")
    coordinator.start(cycling, "cycling prompt", "ride", "ride", None)
    assert [m["content"] for m in db.get_recent_messages(mode="running")] == ["run"]
    assert len(histories) == 2
    assert all(history == [] for _, history in histories)
    finish.set()
    running.worker.join(3)
    cycling.worker.join(3)
    assert [m["content"] for m in db.get_recent_messages(mode="running")] == ["run", "reply:run"]
    assert [m["content"] for m in db.get_recent_messages(mode="cycling")] == ["ride", "reply:ride"]
    next_turn = coordinator.acquire("running")
    assert len(histories[-1][1]) == 2
    assert next_turn.backend is not running.backend
    coordinator.release(next_turn)


@pytest.mark.parametrize("cancel", [False, True])
def test_failure_and_delayed_cancellation(tmp_db, cancel):
    entered, finish = threading.Event(), threading.Event()
    coordinator = ConversationCoordinator(
        lambda mode: FakeBackend(entered, finish, fail=not cancel)
    )
    turn = coordinator.acquire("running")
    coordinator.start(turn, "prompt", "hello", "hello", None)
    assert entered.wait(2)
    if cancel:
        turn.cancel.set()
    with pytest.raises(HTTPException):
        coordinator.acquire("running")
    finish.set()
    turn.worker.join(3)
    assert not turn.worker.is_alive()
    history = db.get_recent_messages(mode="running")
    # The app's note is stored beside the reply, never in it.
    assert [m["content"] for m in history] == ["hello", ""]
    assert history[-1]["notice"] == ("cancelled" if cancel else "failed")
    coordinator.release(coordinator.acquire("running"))


def test_snapshot_survives_configuration_refresh(tmp_db):
    entered, finish = threading.Event(), threading.Event()
    config = {"model": "old"}

    def factory(mode):
        backend = FakeBackend(entered, finish)
        backend.label = config["model"]
        return backend

    coordinator = ConversationCoordinator(factory)
    turn = coordinator.acquire("running")
    coordinator.start(turn, "old profile", "hi", "hi", None)
    assert entered.wait(2)
    config["model"] = "new"
    assert turn.backend.label == "old"
    finish.set()
    turn.worker.join(3)
    next_turn = coordinator.acquire("running")
    assert next_turn.backend.label == "new"
    assert db.get_recent_messages(mode="running")[-1]["model"] == "old"
    coordinator.release(next_turn)


@pytest.mark.parametrize("mode, busy, status", [("invalid", False, 400), ("running", True, 409)])
def test_http_rejection_precedes_attachments_and_persistence(
    tmp_db, monkeypatch, mode, busy, status
):
    from unittest.mock import AsyncMock

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from strides_ai.api.routers import chat

    factory_calls = []
    coordinator = ConversationCoordinator(lambda mode: factory_calls.append(mode))
    if busy:
        coordinator.acquire("running")
    app = FastAPI()
    app.state.conversations = coordinator
    app.include_router(chat.router)
    process = AsyncMock()
    monkeypatch.setattr(chat, "_process_attachment", process)
    client = TestClient(app)
    response = client.post(
        "/chat",
        data={"message": "reject me", "mode": mode},
        files={"files": ("photo.png", b"fake", "image/png")},
    )
    assert response.status_code == status
    process.assert_not_called()
    assert factory_calls == (["running"] if busy else [])
    assert db.get_recent_messages(mode="running") == []


def test_chat_attaches_activity_card_and_persists_short_display(tmp_db, sample_activity):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from strides_ai.api.routers import chat

    db.upsert_activity(sample_activity)
    captured = {}
    entered, finish = threading.Event(), threading.Event()

    class CapturingBackend:
        label = "fake"

        def stream_turn(self, system, message, on_token, attachments=None):
            captured["attachments"] = attachments
            captured["message"] = message
            entered.set()
            assert finish.wait(5)
            on_token("ok")
            return "ok", [], []

    coordinator = ConversationCoordinator(lambda mode: CapturingBackend())
    app = FastAPI()
    app.state.conversations = coordinator
    app.include_router(chat.router)
    client = TestClient(app)

    response = client.post(
        "/chat",
        data={"message": "how did this one go?", "mode": "running", "activity_ids": "1001"},
    )
    assert response.status_code == 200
    assert entered.wait(2)
    finish.set()

    # The card travels in the message text, so providers without attachment support read it too.
    assert captured["attachments"] is None
    assert captured["message"].startswith("## Attached Activity: Morning Run")
    assert captured["message"].endswith("how did this one go?")

    saved = db.get_recent_messages(mode="running")
    assert saved[0]["content"] == "how did this one go?\n\n📎 Activity: Morning Run (2025-06-15)"


def test_chat_unknown_activity_id_rejects_before_persisting(tmp_db):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from strides_ai.api.routers import chat

    factory_calls = []
    coordinator = ConversationCoordinator(lambda mode: factory_calls.append(mode))
    app = FastAPI()
    app.state.conversations = coordinator
    app.include_router(chat.router)
    client = TestClient(app)

    response = client.post(
        "/chat",
        data={"message": "hi", "mode": "running", "activity_ids": "999999"},
    )
    assert response.status_code == 404
    assert db.get_recent_messages(mode="running") == []
    # Turn was released despite the mid-handler rejection — a retry isn't blocked by a stale lock.
    coordinator.release(coordinator.acquire("running"))


def test_refresh_does_not_replace_coordinator_or_active_backend(tmp_db, monkeypatch):
    from types import SimpleNamespace
    from strides_ai.api import deps

    entered, finish = threading.Event(), threading.Event()
    config = {"label": "old"}

    def build(app, mode):
        backend = FakeBackend(entered, finish)
        backend.label = config["label"]
        backend.mode = mode
        return backend

    monkeypatch.setattr(deps, "build_backend", build)
    app = SimpleNamespace(state=SimpleNamespace())
    deps.init_backend(app, mode="cycling", provider="claude")
    coordinator = app.state.conversations
    turn = coordinator.acquire("running")
    coordinator.start(turn, "running profile", "hi", "hi", None)
    assert entered.wait(2)
    config["label"] = "new"
    deps.init_backend(app, mode="cycling", provider="openai")
    deps.init_backend(app)  # profile/sync refresh
    assert app.state.conversations is coordinator
    assert turn.backend.mode == "running"
    assert turn.backend.label == "old"
    finish.set()
    turn.worker.join(3)
    next_turn = coordinator.acquire("running")
    assert next_turn.backend.label == "new"
    coordinator.release(next_turn)


def test_stream_close_does_not_cancel_and_turn_completes(tmp_db):
    import asyncio
    from strides_ai.api.routers.chat import _sse_event_stream
    from strides_ai.db import chat_turns
    from sqlmodel import Session

    entered, finish = threading.Event(), threading.Event()

    class Backend:
        label = "fake"

        def stream_turn(self, system, message, on_token, attachments=None):
            on_token("first")
            entered.set()
            assert finish.wait(3)
            on_token(" second")
            return "first second", [("fact", "likes hills")], []

    coordinator = ConversationCoordinator(lambda mode: Backend())
    turn = coordinator.acquire("running")
    coordinator.start(turn, "prompt", "hello", "hello", None)
    assert entered.wait(2)

    async def disconnect():
        stream = _sse_event_stream(turn.tokens, None)
        assert await anext(stream) == "data: first\n\n"
        await stream.aclose()

    asyncio.run(disconnect())
    assert not turn.cancel.is_set()
    finish.set()
    turn.worker.join(3)
    assert db.get_recent_messages(mode="running")[-1]["content"] == "first second"
    with Session(db.get_engine()) as session:
        row = chat_turns.latest(session, "running")
        info = chat_turns.to_dict(row)
    assert info["status"] == "done" and not info["delivered"]
    assert info["events"]["memories"] == [{"category": "fact", "content": "likes hills"}]
    assert info["assistant_message_id"] is not None


def test_explicit_cancel_keeps_partial_text(tmp_db):
    entered = threading.Event()

    class Backend:
        label = "fake"

        def stream_turn(self, system, message, on_token, attachments=None):
            on_token("partial")
            entered.set()
            assert self.cancel_event.wait(3)
            on_token("more")

    coordinator = ConversationCoordinator(lambda mode: Backend())
    turn = coordinator.acquire("running")
    coordinator.start(turn, "prompt", "hello", "hello", None)
    assert entered.wait(2)
    assert coordinator.cancel("running") is True
    turn.worker.join(3)
    last = db.get_recent_messages(mode="running")[-1]
    assert (last["content"], last["notice"]) == ("partial", "cancelled")
    events = [str(c) for c in turn.tokens.queue]
    assert any(
        e.startswith("[NOTICE]")
        and '"code": "cancelled"' in e
        and "You stopped this response." in e
        for e in events
    )
    assert coordinator.cancel("running") is False


def test_startup_recovery_marks_running_turns_interrupted(tmp_db):
    from sqlmodel import Session
    from strides_ai.api.conversations import recover_interrupted_turns
    from strides_ai.db import chat_turns

    with Session(db.get_engine()) as session:
        turn_id = chat_turns.create(session, "running", None)
        chat_turns.update(session, turn_id, partial_text="half a reply")
    recover_interrupted_turns()
    with Session(db.get_engine()) as session:
        assert chat_turns.to_dict(chat_turns.latest(session, "running"))["status"] == "interrupted"
    last = db.get_recent_messages(mode="running")[-1]
    assert (last["content"], last["notice"]) == ("half a reply", "interrupted")


def test_active_endpoint_returns_finished_turn_once(tmp_db):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from strides_ai.api.routers import chat

    app = FastAPI()
    app.include_router(chat.router, prefix="/api")
    app.state.conversations = ConversationCoordinator(
        lambda mode: FakeBackend(*(threading.Event() for _ in range(2)))
    )
    client = TestClient(app)
    assert client.get("/api/chat/active?mode=running").json() == {"turn": None}

    entered, finish = threading.Event(), threading.Event()
    finish.set()
    coordinator = ConversationCoordinator(lambda mode: FakeBackend(entered, finish))
    turn = coordinator.acquire("running")
    coordinator.start(turn, "p", "hi", "hi", None)
    turn.worker.join(3)
    first = client.get("/api/chat/active?mode=running").json()["turn"]
    assert first["status"] == "done" and first["events"]["model"] == "captured-model"
    assert client.get("/api/chat/active?mode=running").json() == {"turn": None}


def test_pending_modes_lists_running_and_unseen_turns(tmp_db):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from strides_ai.api.routers import chat

    entered, finish = threading.Event(), threading.Event()
    coordinator = ConversationCoordinator(lambda mode: FakeBackend(entered, finish))
    app = FastAPI()
    app.include_router(chat.router, prefix="/api")
    app.state.conversations = coordinator
    client = TestClient(app)
    assert client.get("/api/chat/pending").json() == {"modes": []}

    turn = coordinator.acquire("cycling")
    coordinator.start(turn, "p", "hi", "hi", None)
    assert entered.wait(2)
    assert client.get("/api/chat/pending").json() == {"modes": ["cycling"]}
    finish.set()
    turn.worker.join(3)
    assert client.get("/api/chat/pending").json() == {"modes": ["cycling"]}  # done, not yet seen
    client.get("/api/chat/active?mode=cycling")  # reading it marks it delivered
    assert client.get("/api/chat/pending").json() == {"modes": []}


@pytest.mark.parametrize("error_cls", [InterruptedError, RuntimeError])
def test_cancel_before_admission_returns_499_without_persisting(tmp_db, error_cls):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from strides_ai.api.routers import chat

    entered = threading.Event()

    class SlowPrepareBackend:
        label = "fake"

        def prepare_turn(self, system, message, attachments=None):
            entered.set()
            assert self.cancel_event.wait(3)
            # Covers both direct InterruptedError and SDK-wrapped errors (e.g. APIConnectionError).
            raise error_cls("cancelled")

    coordinator = ConversationCoordinator(lambda mode: SlowPrepareBackend())
    app = FastAPI()
    app.state.conversations = coordinator
    app.include_router(chat.router, prefix="/api")
    client = TestClient(app)

    response_box = []

    def send():
        response_box.append(
            client.post("/api/chat", data={"message": "cancel me", "mode": "running"})
        )

    worker = threading.Thread(target=send)
    worker.start()
    assert entered.wait(2)
    assert client.post("/api/chat/cancel?mode=running").json() == {"cancelled": True}
    worker.join(3)
    assert response_box and response_box[0].status_code == 499
    assert db.get_recent_messages(mode="running") == []
    # Lock was released cleanly so the next turn is accepted.
    coordinator.release(coordinator.acquire("running"))


def test_backstop_timeout_records_deadline_notice(tmp_db, monkeypatch):
    from strides_ai.api import conversations as conv_mod

    monkeypatch.setattr(conv_mod, "_backstop_seconds", lambda _turn: -1.0)

    class SlowBackend:
        label = "fake"

        def stream_turn(self, system, message, on_token, attachments=None):
            on_token("partial")
            return "partial", [], []

    coordinator = ConversationCoordinator(lambda mode: SlowBackend())
    turn = coordinator.acquire("running")
    coordinator.start(turn, "prompt", "hello", "hello", None)
    turn.worker.join(3)
    last = db.get_recent_messages(mode="running")[-1]
    assert (last["content"], last["notice"]) == ("", "deadline")


def test_cancelled_notice_text_is_distinct_from_interrupted():
    from strides_ai.turn_notice import notice_text

    assert notice_text("cancelled") == "You stopped this response."
    assert notice_text("cancelled") != notice_text("interrupted")


def test_cancellable_transport_aborts_blocked_reads_and_preserves_timeouts():
    import socket
    import time

    import httpx
    from httpcore._backends.sync import SyncStream

    from strides_ai.backends.base import _attach_cancellable_transport

    for case in ("before_headers", "mid_stream", "timeout"):
        s1, s2 = socket.socketpair()
        cancel = threading.Event()

        class PairBackend:
            def connect_tcp(self, *args, **kwargs):
                return SyncStream(s1)

        client = httpx.Client(timeout=0.25 if case == "timeout" else 10.0)
        client._transport._pool._network_backend = PairBackend()
        _attach_cancellable_transport(client, lambda: cancel)

        def server(sock=s2, kind=case):
            try:
                sock.recv(4096)
                if kind == "mid_stream":
                    sock.sendall(
                        b"HTTP/1.1 200 OK\r\n"
                        b"Content-Type: text/event-stream\r\n"
                        b"Transfer-Encoding: chunked\r\n\r\n"
                        b"7\r\ndata: a\r\n"
                    )
                time.sleep(2.0)
            finally:
                sock.close()

        threading.Thread(target=server, daemon=True).start()
        seen = []
        started = time.monotonic()

        def worker():
            try:
                with client.stream("GET", "http://example.com/") as resp:
                    for chunk in resp.iter_bytes():
                        seen.append(("chunk", chunk))
            except BaseException as exc:
                seen.append(("exc", type(exc).__name__, time.monotonic() - started))

        thread = threading.Thread(target=worker)
        thread.start()
        if case != "timeout":
            time.sleep(0.08)
            cancel.set()
        thread.join(2.0)
        client.close()
        assert not thread.is_alive()
        if case == "timeout":
            assert seen[-1][0] == "exc" and seen[-1][1] == "ReadTimeout"
        else:
            if case == "mid_stream":
                assert ("chunk", b"data: a") in seen
            assert seen[-1][0] == "exc" and seen[-1][1] == "InterruptedError"
            assert seen[-1][2] < 0.8


def test_bounded_turn_classifies_error_after_cancel_as_cancelled():
    from strides_ai.backends.base import BaseBackend

    class StallOnCancelBackend(BaseBackend):
        label = "fake"
        supports_attachments = False

        def __init__(self):
            self._history = []

        def stream_turn(self, system, user_input, on_token, attachments=None):
            self.cancel_event.set()
            raise TimeoutError("socket timed out during cancel")

        def _stateless_turn(self, system, user_input, on_token):
            return "", None

    backend = StallOnCancelBackend()
    backend.cancel_event = threading.Event()
    with pytest.raises(TimeoutError):
        backend.stream_turn("system", "hi", lambda _: None)
    assert backend._budget.stop_reason == "cancelled"
    assert backend._budget.notice is None
