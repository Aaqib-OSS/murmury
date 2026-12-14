"""Murmury as an MCP server, step 2 (#196): sessions, resources, live updates, and the person's Allow or Deny.

A real server on a free port, real HTTP and event streams; the window's part with Qt offscreen. No real keychain,
no real preferences, nothing written to disk.
"""

import json
import os
import socket
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from copilot import mcp_server
from copilot.mcp_server import Access, CallState, Options, Server, Sessions, handle

sys.path.insert(0, str(Path(__file__).parent))
from test_mcp_server import TOKEN, open_session, post  # noqa: E402

QUESTIONS = "murmury://call/questions"


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("MURMURY_MANAGED_CONFIG", str(tmp_path / "managed.json"))
    monkeypatch.setenv("MURMURY_TEST_SETTINGS", "1")
    monkeypatch.setattr(mcp_server, "COALESCE", 0.05)
    monkeypatch.setattr(mcp_server, "KEEPALIVE", 0.5)


@pytest.fixture
def call():
    state = CallState()
    state.ready("Ollama", "gemma3:12b", ["pricing.pdf"])
    return state


def serve(call, access=None, transcript=False, changes=None):
    return Server(TOKEN, port=0, call=call, options=Options(transcript=transcript), access=access,
                  on_change=(lambda: changes.append(1)) if changes is not None else None).start()


def rpc(url, session, method, params=None, id=1):
    status, body = post(url, {"jsonrpc": "2.0", "id": id, "method": method, **({"params": params} if params else {})},
                        session)
    assert status == 200, body
    return json.loads(body)


class Stream:
    """The session's event stream over a plain socket, read line by line."""

    def __init__(self, server, session):
        self.sock = socket.create_connection(("127.0.0.1", server.port), timeout=5)
        headers = "".join(f"{k}: {v}\r\n" for k, v in {"Host": f"127.0.0.1:{server.port}", "Accept": "text/event-stream",
                                                     "Authorization": f"Bearer {TOKEN}", **session}.items())
        self.sock.sendall(f"GET /mcp HTTP/1.1\r\n{headers}\r\n".encode())
        self.file = self.sock.makefile("rb")
        self.status = int(self.file.readline().split()[1])
        self.headers = {}
        while (line := self.file.readline().strip()):
            name, _, value = line.decode().partition(":")
            self.headers[name.lower()] = value.strip()
        self.sock.settimeout(0.2)

    def _line(self):
        """The next line, None when nothing came in 0.2 s, b"" when the server closed the stream."""
        try:
            return self.file.readline()
        except (TimeoutError, socket.timeout):
            return None
        except OSError:
            return b""

    def notes(self, seconds):
        """The notifications that arrive within `seconds`."""
        found, end = [], time.time() + seconds
        while time.time() < end:
            line = self._line()
            if line == b"":
                break
            if line and line.startswith(b"data: "):
                found.append(json.loads(line[6:]))
        return found

    def closed(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            if self._line() == b"":
                return True
        return False

    def close(self):
        self.file.close()
        self.sock.close()


# --- resources -----------------------------------------------------------------------------------------------

def test_resources_mirror_the_tools_and_follow_the_same_switches(call):
    names = lambda options: [r["uri"] for r in handle(
        {"jsonrpc": "2.0", "id": 1, "method": "resources/list"}, call, options)["result"]["resources"]]
    assert names(Options()) == ["murmury://call/status", QUESTIONS]
    assert names(Options(transcript=True))[-1] == "murmury://call/transcript"
    assert names(Options(allowed=("call_status",))) == ["murmury://call/status"]
    read = handle({"jsonrpc": "2.0", "id": 1, "method": "resources/read", "params": {"uri": "murmury://call/status"}},
                  call, Options())["result"]["contents"][0]
    assert read["mimeType"] == "application/json" and json.loads(read["text"])["model"] == "gemma3:12b"
    hidden = handle({"jsonrpc": "2.0", "id": 1, "method": "resources/read",
                     "params": {"uri": "murmury://call/transcript"}}, call, Options())
    assert hidden["error"]["code"] == -32002
    nosession = handle({"jsonrpc": "2.0", "id": 1, "method": "resources/subscribe", "params": {"uri": QUESTIONS}},
                       call, Options())
    assert "session" in nosession["error"]["message"]


# --- live updates --------------------------------------------------------------------------------------------

def test_a_subscribed_app_hears_about_each_new_answer(call):
    server = serve(call)
    try:
        session = open_session(server.url)
        assert rpc(server.url, session, "resources/subscribe", {"uri": QUESTIONS})["result"] == {}
        stream = Stream(server, session)
        assert stream.status == 200 and stream.headers["content-type"] == "text/event-stream"
        time.sleep(0.2)
        call.question(1, "What's the price per seat?")
        notes = stream.notes(1)
        assert notes and notes[0] == {"jsonrpc": "2.0", "method": "notifications/resources/updated",
                                      "params": {"uri": QUESTIONS}}
        call.heard("small talk")  # the transcript is not subscribed: nothing
        assert stream.notes(0.6) == []
        rpc(server.url, session, "resources/unsubscribe", {"uri": QUESTIONS})
        call.answer(1, "SAY: 40 euros.")
        assert stream.notes(0.6) == []
        stream.close()
    finally:
        server.stop()


def test_the_stream_works_with_actions_on(call):
    """The event stream goes over the data resources only, not the action tools (found end to end)."""
    server = Server(TOKEN, port=0, call=call, options=Options(actions=True)).start()
    try:
        session = open_session(server.url)
        rpc(server.url, session, "resources/subscribe", {"uri": QUESTIONS})
        stream = Stream(server, session)
        time.sleep(0.2)
        call.question(1, "Any discount?")
        assert stream.notes(1)[0]["params"]["uri"] == QUESTIONS
        stream.close()
    finally:
        server.stop()


def test_a_streaming_answer_sends_few_notifications(call, monkeypatch):
    monkeypatch.setattr(mcp_server, "COALESCE", 0.3)
    server = serve(call)
    try:
        session = open_session(server.url)
        rpc(server.url, session, "resources/subscribe", {"uri": QUESTIONS})
        stream = Stream(server, session)
        time.sleep(0.2)
        call.question(1, "And churn?")
        for n in range(40):  # an answer streaming in 40 chunks over about 0.8 s
            call.answer(1, "SAY: 2%" + "." * n)
            time.sleep(0.02)
        notes = stream.notes(1.5)
        assert 1 <= len(notes) <= 6, len(notes)
        stream.close()
    finally:
        server.stop()


def test_one_stream_per_session_and_none_without_a_session(call):
    server = serve(call)
    try:
        session = open_session(server.url)
        first = Stream(server, session)
        assert first.status == 200
        assert post(server.url, None, {"Accept": "text/event-stream", **session}, method="GET")[0] == 409
        assert post(server.url, None, {"Accept": "text/event-stream"}, method="GET")[0] == 400
        first.close()
    finally:
        server.stop()


def test_stopping_the_server_closes_the_streams(call):
    server = serve(call)
    session = open_session(server.url)
    stream = Stream(server, session)
    time.sleep(0.1)
    server.stop()
    assert stream.closed(3)


# --- the person's Allow or Deny ------------------------------------------------------------------------------

def test_an_app_waits_until_the_person_allows_it(call):
    asked, remembered = [], []
    access = Access(on_ask=asked.append, on_change=remembered.append, wait=5)
    server = serve(call, access)
    try:
        session = open_session(server.url, "Claude Code")
        assert asked == ["Claude Code"]  # asked at initialize, while the app starts
        assert rpc(server.url, session, "tools/list")["result"]["tools"]  # the list is not the call
        threading.Timer(0.3, lambda: access.decide("Claude Code", True)).start()
        started = time.time()
        reply = rpc(server.url, session, "tools/call", {"name": "call_status"})["result"]
        assert reply["isError"] is False and reply["structuredContent"]["model"] == "gemma3:12b"
        assert 0.2 < time.time() - started < 3
        assert remembered == [{"Claude Code"}] and asked == ["Claude Code"]  # asked once
        assert server.connected() == ["Claude Code"]
    finally:
        server.stop()


def test_a_denied_app_reads_nothing_and_is_told_why(call):
    access = Access(on_ask=lambda app: access.decide(app, False), wait=5)
    server = serve(call, access)
    try:
        session = open_session(server.url, "Some Agent")
        reply = rpc(server.url, session, "tools/call", {"name": "questions"})["result"]
        assert reply["isError"] is True and "did not allow Some Agent" in reply["content"][0]["text"]
        assert "structuredContent" not in reply
        error = rpc(server.url, session, "resources/read", {"uri": QUESTIONS})["error"]
        assert error["code"] == mcp_server.NOT_ALLOWED
        assert server.connected() == []
    finally:
        server.stop()


def test_without_an_answer_the_app_is_asked_to_wait(call):
    access = Access(wait=0.2)
    server = serve(call, access)
    try:
        session = open_session(server.url, "Cursor")
        reply = rpc(server.url, session, "tools/call", {"name": "call_status"})["result"]
        assert reply["isError"] is True and "Waiting for the user to allow Cursor" in reply["content"][0]["text"]
    finally:
        server.stop()


def test_an_app_allowed_before_is_not_asked_again(call):
    asked = []
    server = serve(call, Access(allowed=["Claude Code"], on_ask=asked.append))
    try:
        session = open_session(server.url, "Claude Code")
        assert rpc(server.url, session, "tools/call", {"name": "call_status"})["result"]["isError"] is False
        assert asked == []
    finally:
        server.stop()


def test_stop_ends_the_apps_sessions_and_refuses_it_from_then_on(call):
    changes, remembered = [], []
    access = Access(allowed=["Claude Code"], on_change=remembered.append)
    server = serve(call, access, changes=changes)
    try:
        session = open_session(server.url, "Claude Code")
        rpc(server.url, session, "resources/subscribe", {"uri": QUESTIONS})
        stream = Stream(server, session)
        time.sleep(0.2)
        assert server.connected() == ["Claude Code"] and changes
        server.stop_app("Claude Code")
        assert stream.closed(3)
        assert server.connected() == [] and remembered == [set()]
        assert post(server.url, {"jsonrpc": "2.0", "id": 1, "method": "ping"}, session)[0] == 404
        again = open_session(server.url, "Claude Code")
        assert rpc(server.url, again, "tools/call", {"name": "call_status"})["result"]["isError"] is True
    finally:
        server.stop()


def test_sessions_expire_and_never_pile_up(monkeypatch):
    sessions, now = Sessions(), [1000.0]
    monkeypatch.setattr(mcp_server.time, "time", lambda: now[0])
    first = sessions.new("A")
    for n in range(mcp_server.MAX_SESSIONS + 5):
        now[0] += 1
        sessions.new(f"app {n}")
    assert sessions.get(first.id) is None and len(sessions._by_id) == mcp_server.MAX_SESSIONS
    kept = sessions.new("B")
    kept.streams = 1  # an open stream keeps its session
    now[0] += mcp_server.SESSION_IDLE + 1
    sessions.new("C")
    assert sessions.get(kept.id) is kept and len(sessions._by_id) == 2
    assert sessions.connected(None) == ["B", "C"]
    now[0] += mcp_server.CONNECTED_FOR + 1
    kept.streams = 0
    assert sessions.connected(None) == []


# --- the window ----------------------------------------------------------------------------------------------

@pytest.fixture
def window(monkeypatch):
    from PySide6.QtWidgets import QApplication
    from copilot import app

    QApplication.instance() or QApplication([])
    bridge = app.Bridge()
    win = app.Window(bridge, ask=lambda text: None)
    decided, stopped = [], []
    fake = SimpleNamespace(tools=["call_status", "questions"], connected=lambda: list(fake.apps), apps=[],
                           access=SimpleNamespace(decide=lambda name, allow: decided.append((name, allow))),
                           stop_app=lambda name: (stopped.append(name), fake.apps.remove(name)))
    win.set_mcp(fake)
    yield win, fake, decided, stopped
    win.close()


def test_the_window_asks_allow_or_deny_one_app_at_a_time(window):
    win, fake, decided, _ = window
    assert win.access_bar.isHidden() and win.apps_row.isHidden()
    win.on_access("Claude Code")
    win.on_access("Cursor")
    win.on_access("Claude Code")  # asked once
    assert not win.access_bar.isHidden()
    assert win.access_text.text() == "Claude Code wants to read this call: the questions and answers."
    win.answer_access(True)
    assert decided == [("Claude Code", True)] and win.access_text.text().startswith("Cursor wants")
    fake.tools.append("transcript")
    win.show_access()
    assert "the questions, the answers and what is said" in win.access_text.text()
    win.answer_access(False)
    assert decided[-1] == ("Cursor", False) and win.access_bar.isHidden()


def list_texts(win) -> list[str]:
    """The list's rows as laid out now: each row's text, then its button."""
    texts = []
    for i in range(win.apps_list_box.count()):
        line = win.apps_list_box.itemAt(i).widget().layout()
        texts += [line.itemAt(j).widget().text() for j in range(line.count())]
    return texts


def test_the_window_shows_who_reads_the_call_in_one_line_and_stop_ends_it(window):
    win, fake, _, stopped = window
    fake.apps.extend(["Claude Code", "n8n"])
    win.refresh_apps()
    assert not win.apps_row.isHidden() and win.apps_text.text() == "2 apps reading"
    assert win.apps_list.isHidden() and win.apps_toggle.text() == "Show"  # compact until asked

    win.toggle_apps_list()
    assert not win.apps_list.isHidden() and win.apps_toggle.text() == "Hide"
    assert list_texts(win) == ["Claude Code is reading this call", "Stop", "n8n is reading this call", "Stop"]
    win.stop_app("n8n")
    assert stopped == ["n8n"] and win.apps_text.text() == "Claude Code is reading"
    win.stop_apps()
    assert stopped == ["n8n", "Claude Code"] and win.apps_row.isHidden() and win.apps_list.isHidden()


def test_apps_and_what_they_added_share_the_line(window):
    win, fake, _, _ = window
    fake.apps.append("Claude Code")
    win.refresh_apps()
    win.on_added(1, "Claude Code", "Acme account")
    win.on_added(2, "Claude Code", "Price list")
    assert win.apps_text.text() == "Claude Code is reading · 2 added"
    win.toggle_apps_list()
    assert "Claude Code added “Price list”" in list_texts(win)
    win.remove_added(1)
    assert win.apps_text.text() == "Claude Code is reading · 1 added" and list(win.added_rows) == [2]
    fake.apps.clear()
    win.refresh_apps()
    assert win.apps_text.text() == "1 added" and not win.apps_row.isHidden()  # material stays until removed


def test_the_folded_window_hides_the_line_and_unfolding_brings_it_back(window):
    win, fake, _, _ = window
    fake.apps.append("Cursor")
    win.refresh_apps()
    win.toggle_apps_list()
    win.toggle_compact()
    assert win.apps_row.isHidden() and win.apps_list.isHidden()
    win.toggle_compact()
    assert not win.apps_row.isHidden() and not win.apps_list.isHidden()


def test_a_question_unfolds_the_folded_window(window):
    win, *_ = window
    win.toggle_compact()
    win.on_access("Claude Code")
    assert not win.compact and not win.access_bar.isHidden()


def test_the_allowed_apps_are_read_back_safely():
    from copilot.app import allowed_apps

    prefs = lambda value: SimpleNamespace(value=lambda key, default=None: value)
    assert allowed_apps(prefs('["Claude Code", "Cursor"]')) == ["Claude Code", "Cursor"]
    for broken in (None, "", "not json", '{"a": 1}', '[1, "n8n"]'):
        assert allowed_apps(prefs(broken)) in ([], ["n8n"])
