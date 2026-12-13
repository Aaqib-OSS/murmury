"""Murmury as an MCP server (copilot/mcp_server.py): other apps on this computer read the call.

The server is real: it listens on 127.0.0.1 on a free port, and Murmury's own MCP client talks to it. No real
keychain, no real preferences, no managed.json from the machine running the tests, nothing written to disk.
"""

import builtins
import json
import os
import pathlib
import sys
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from copilot import managed, mcp_server
from copilot.mcp_client import Client, HttpTransport, McpError
from copilot.mcp_server import CallState, Options, Server, decide, handle

TOKEN = "test-token-0123456789abcdef"


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("MURMURY_MANAGED_CONFIG", str(tmp_path / "managed.json"))
    monkeypatch.setenv("MURMURY_MCP_CONFIG", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("MURMURY_TEST_SETTINGS", "1")
    managed.reset()
    mcp_server.CALL.reset()
    yield
    managed.reset()
    mcp_server.CALL.reset()


@pytest.fixture
def call():
    state = CallState()
    state.ready("Anthropic", "claude-sonnet-5-5", ["pricing.pdf", "plan.xlsx"])
    state.question(1, "What's your CAC payback?")
    state.answer(1, "SAY: About 14 months.\n- CAC payback: 14 months [plan.xlsx Metrics!B4]\n"
                    "- Target: 12 months by Q3 [pricing.pdf p.2]", done=True)
    state.question(2, "And churn?")
    state.answer(2, "SAY: 2% a month.\n- Churn: 2% monthly [plan.xlsx Metrics!B7]")
    state.heard("What's your CAC")
    state.heard("What's your CAC payback?", continued=True)
    state.heard("And churn?")
    return state


@pytest.fixture
def server(call):
    running = Server(TOKEN, port=0, call=call, options=Options(transcript=True)).start()
    yield running
    running.stop()


def rpc(method, params=None, id=1, call=None, options=Options()):
    message = {"jsonrpc": "2.0", "id": id, "method": method, **({"params": params} if params else {})}
    return handle(message, call or CallState(), options)


def open_session(url, app="Claude Code"):
    status, body, headers = post(url, {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "claude-code", "title": app}}},
        full=True)
    assert status == 200 and json.loads(body)["result"]["serverInfo"]["name"] == "Murmury"
    return {"Mcp-Session-Id": headers["Mcp-Session-Id"]}


def post(url, body, headers=None, method="POST", full=False):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {TOKEN}", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            reply = response.status, response.read()
            return (*reply, response.headers) if full else reply
    except urllib.error.HTTPError as error:
        reply = error.code, error.read()
        return (*reply, error.headers) if full else reply


# --- the protocol --------------------------------------------------------------------------------------------

def test_initialize_answers_the_clients_version_when_supported_else_the_newest():
    result = rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}})["result"]
    assert result["protocolVersion"] == "2025-03-26"
    assert result["serverInfo"]["name"] == "Murmury"
    assert result["capabilities"] == {"tools": {"listChanged": False},
                                      "resources": {"subscribe": True, "listChanged": False}}
    assert rpc("initialize", {"protocolVersion": "1999-01-01"})["result"]["protocolVersion"] == "2025-06-18"


def test_notifications_and_responses_get_no_answer_and_bad_messages_an_error():
    assert handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert handle({"jsonrpc": "2.0", "id": 4, "result": {}}) is None
    assert handle({"id": 1, "method": "ping"})["error"]["code"] == -32600
    assert handle("hello")["error"]["code"] == -32600
    assert rpc("ping") == {"jsonrpc": "2.0", "id": 1, "result": {}}
    assert rpc("prompts/list")["error"]["code"] == -32601


def test_tools_are_read_only_and_the_transcript_is_listed_only_when_switched_on():
    names = lambda options: [t["name"] for t in rpc("tools/list", options=options)["result"]["tools"]]
    assert names(Options()) == ["call_status", "questions"]
    assert names(Options(transcript=True)) == ["call_status", "questions", "transcript"]
    assert names(Options(transcript=True, allowed=("questions",))) == ["questions"]
    for tool in rpc("tools/list", options=Options(transcript=True))["result"]["tools"]:
        assert tool["annotations"]["readOnlyHint"] is True
        assert tool["inputSchema"]["type"] == "object"


def test_call_status_says_what_answers_and_which_documents_are_loaded(call):
    result = rpc("tools/call", {"name": "call_status"}, call=call)["result"]
    data = result["structuredContent"]
    assert json.loads(result["content"][0]["text"]) == data
    assert data["listening"] is True and data["service"] == "Anthropic" and data["model"] == "claude-sonnet-5-5"
    assert data["documents"] == ["pricing.pdf", "plan.xlsx"] and data["questions"] == 2
    assert CallState().status()["listening"] is False


def test_questions_come_with_their_answers_and_sources(call):
    data = rpc("tools/call", {"name": "questions"}, call=call)["result"]["structuredContent"]
    first, second = data["questions"]
    assert first["number"] == 1 and first["question"] == "What's your CAC payback?" and first["done"] is True
    assert first["sources"] == ["plan.xlsx Metrics!B4", "pricing.pdf p.2"]
    assert first["answer"].startswith("SAY: About 14 months.")
    assert second["done"] is False and second["sources"] == ["plan.xlsx Metrics!B7"]
    newer = rpc("tools/call", {"name": "questions", "arguments": {"after": 1}}, call=call)["result"]
    assert [q["number"] for q in newer["structuredContent"]["questions"]] == [2]
    last = rpc("tools/call", {"name": "questions", "arguments": {"limit": 1}}, call=call)["result"]
    assert [q["number"] for q in last["structuredContent"]["questions"]] == [2]


def test_a_continued_question_updates_its_card_and_a_continued_line_replaces_the_last():
    state = CallState()
    state.question(3, "How much")
    state.answer(3, "SAY: partial", done=True)
    state.question(3, "How much does it cost a seat?")
    assert state.questions()[0]["question"] == "How much does it cost a seat?"
    assert state.questions()[0]["done"] is False  # the answer is being redone on the whole question
    state.heard("How much")
    state.heard("How much does it cost a seat?", continued=True)
    assert [line["text"] for line in state.transcript()] == ["How much does it cost a seat?"]


def test_transcript_is_refused_when_switched_off_and_drops_lines_older_than_30_minutes(call, monkeypatch):
    off = rpc("tools/call", {"name": "transcript"}, call=call)
    assert off["error"]["code"] == -32602 and "turned off" in off["error"]["message"]
    on = rpc("tools/call", {"name": "transcript"}, call=call, options=Options(transcript=True))
    assert [line["text"] for line in on["result"]["structuredContent"]["lines"]] == [
        "What's your CAC payback?", "And churn?"]
    state, now = CallState(), [1_000_000.0]
    monkeypatch.setattr(mcp_server.time, "time", lambda: now[0])
    state.heard("early")
    now[0] += 31 * 60
    state.heard("late")
    assert [line["text"] for line in state.transcript(30)] == ["late"]


def test_wrong_tools_and_arguments_are_refused(call):
    options = Options(transcript=True)
    assert "Unknown tool" in rpc("tools/call", {"name": "send_email"}, call=call)["error"]["message"]
    for arguments in ({"after": -1}, {"limit": 0}, {"limit": "5"}, {"since": 3}):
        assert rpc("tools/call", {"name": "questions", "arguments": arguments}, call=call)["error"]["code"] == -32602
    for minutes in (0, 31, True, "5"):
        reply = rpc("tools/call", {"name": "transcript", "arguments": {"minutes": minutes}}, call=call, options=options)
        assert reply["error"]["code"] == -32602
    assert rpc("tools/call", {"name": "questions", "arguments": [1]}, call=call)["error"]["code"] == -32602


def test_clearing_the_window_clears_what_other_apps_can_read(call):
    call.clear()
    assert call.questions() == [] and call.transcript() == []
    assert call.status()["documents"] == ["pricing.pdf", "plan.xlsx"]  # the call itself goes on


# --- over HTTP, with Murmury's own MCP client ----------------------------------------------------------------

def test_an_mcp_client_connects_lists_the_tools_and_reads_the_questions(server):
    assert server.url.startswith("http://127.0.0.1:") and server.url.endswith("/mcp")
    with Client(HttpTransport(server.url, {"Authorization": f"Bearer {TOKEN}"})) as client:
        assert client.server["name"] == "Murmury"
        assert [t["name"] for t in client.list_tools()] == ["call_status", "questions", "transcript"]
        text = client.call_read_only_tool("questions", {"after": 1})
    assert json.loads(text)["questions"][0]["question"] == "And churn?"


def test_a_request_without_the_right_token_is_refused(server):
    for headers in ({"Authorization": ""}, {"Authorization": "Bearer wrong-token-0123456789"},
                    {"Authorization": TOKEN}):
        status, body = post(server.url, {"jsonrpc": "2.0", "id": 1, "method": "ping"}, headers)
        assert status == 401 and b"token" in body
    with pytest.raises(McpError, match="401"):
        with Client(HttpTransport(server.url)):
            pass


def test_only_this_computer_may_connect(server):
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    host = f"127.0.0.1:{server.port}"
    assert post(server.url, ping, {"Origin": "https://evil.example"})[0] == 403  # a web page, through the browser
    assert post(server.url, ping, {"Host": f"evil.example:{server.port}"})[0] == 403  # DNS rebinding
    session = open_session(server.url)
    assert post(server.url, ping, {"Origin": f"http://localhost:{server.port}", "Host": host, **session})[0] == 200


def test_the_http_details(server):
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    session = open_session(server.url)
    assert post(server.url, {"jsonrpc": "2.0", "method": "notifications/initialized"}, session) == (202, b"")
    assert post(server.url, ping)[0] == 400  # every request after initialize names its session
    assert post(server.url, ping, {"Mcp-Session-Id": "made-up"})[0] == 404  # 404: initialize again
    assert post(server.url, [ping])[0] == 400  # no batches since 2025-06-18
    # a newer client probes first and falls back to initialize when the method is not found
    status, body = post(server.url, {"jsonrpc": "2.0", "id": "probe", "method": "server/discover"},
                        {"MCP-Protocol-Version": "2026-07-28"})
    assert status == 200 and json.loads(body)["error"]["code"] == -32601
    assert post(server.url, None, session, method="GET")[0] == 405  # GET without Accept: text/event-stream
    assert post(server.url, None, method="DELETE")[0] == 400
    assert post(server.url, None, session, method="DELETE")[0] == 200
    assert post(server.url, ping, session)[0] == 404  # the app ended its session
    assert post(server.url.replace("/mcp", "/other"), ping)[0] == 404
    request = urllib.request.Request(server.url, data=b"{not json", method="POST",
                                     headers={"Authorization": f"Bearer {TOKEN}"})
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(request, timeout=5)
    assert error.value.code == 400


def test_the_server_listens_on_this_computer_only_and_wants_a_real_token(server):
    assert server._http.server_address[0] == "127.0.0.1"
    with pytest.raises(ValueError):
        Server("short", port=0)


def test_nothing_is_written_to_disk_while_other_apps_read_the_call(server, call, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError(f"wrote to disk: {args[:1]}")

    real_open = builtins.open

    def read_only_open(file, mode="r", *args, **kwargs):
        if any(flag in mode for flag in "wax+"):
            refuse(file)
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", read_only_open)
    monkeypatch.setattr(pathlib.Path, "write_text", refuse)
    monkeypatch.setattr(pathlib.Path, "write_bytes", refuse)
    with Client(HttpTransport(server.url, {"Authorization": f"Bearer {TOKEN}"})) as client:
        for name in ("call_status", "questions", "transcript"):
            client.call_read_only_tool(name)
    call.question(3, "Any discount?")
    call.answer(3, "SAY: No.", done=True)
    call.heard("Any discount?")


def test_many_apps_at_once(server):
    results, errors = [], []

    def read():
        try:
            with Client(HttpTransport(server.url, {"Authorization": f"Bearer {TOKEN}"})) as client:
                results.append(json.loads(client.call_read_only_tool("call_status"))["questions"])
        except Exception as error:  # pragma: no cover - reported below
            errors.append(error)

    threads = [threading.Thread(target=read) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert errors == [] and results == [2] * 8


# --- when it starts ------------------------------------------------------------------------------------------

def company(**policy):
    return SimpleNamespace(error="", mcp_server=policy or None)


def test_off_by_default_and_the_company_decides_first():
    assert decide(False, False, None) == (None, "turned off")
    options, why = decide(True, False, None)
    assert why == "" and options.tool_names() == ["call_status", "questions"]
    assert decide(True, True, company(enabled=False))[0] is None
    assert decide(True, True, SimpleNamespace(error="bad file", mcp_server=None))[0] is None
    assert decide(True, True, company(tools=["call_status"]))[0].tool_names() == ["call_status"]
    assert decide(True, False, company(tools=["transcript"]))[0] is None  # the person kept the transcript off
    assert decide(False, True, company(enabled=True))[0] is None  # the company allows it, the person decides


def write_managed(tmp_path, data):
    (tmp_path / "managed.json").write_text(json.dumps({"provider": "anthropic", **data}), encoding="utf-8")
    managed.reset()
    return managed.load()


def test_managed_json_can_block_the_server_or_limit_its_tools(tmp_path):
    assert write_managed(tmp_path, {}).mcp_server is None
    blocked = write_managed(tmp_path, {"mcp_server": {"enabled": False}})
    assert blocked.error == "" and blocked.mcp_server == {"enabled": False}
    assert decide(True, True, blocked)[0] is None
    limited = write_managed(tmp_path, {"mcp_server": {"tools": ["call_status", "questions"]}})
    assert decide(True, True, limited)[0].tool_names() == ["call_status", "questions"]
    for bad in ({"enabled": "no"}, {"tools": ["send_email"]}, {"tools": "questions"}, {"port": 1}, ["x"]):
        broken = write_managed(tmp_path, {"mcp_server": bad})
        assert "mcp_server" in broken.error
        assert decide(True, True, broken)[0] is None  # a broken file allows nothing


def test_the_token_is_made_once_and_kept_in_the_credential_store(monkeypatch):
    store = {}
    monkeypatch.setitem(sys.modules, "keyring", SimpleNamespace(
        get_password=lambda service, account: store.get((service, account)),
        set_password=lambda service, account, value: store.__setitem__((service, account), value)))
    assert mcp_server.token(create=False) is None
    made = mcp_server.token()
    assert len(made) >= 32 and store == {("Murmury", "mcp-server-token"): made}
    assert mcp_server.token() == made
    config = mcp_server.client_config("http://127.0.0.1:47811/mcp", made)
    assert config["mcpServers"]["murmury"] == {"type": "http", "url": "http://127.0.0.1:47811/mcp",
                                               "headers": {"Authorization": f"Bearer {made}"}}


# --- the app feeds the call state ----------------------------------------------------------------------------

def test_the_app_records_questions_and_answers_as_they_stream(monkeypatch):
    from copilot import app
    from copilot.pipeline import Show

    shows = [Show("live-chunk", "SAY: 14 months.", 1.0), Show("live-chunk", "\n- CAC: 14 months [plan.xlsx]", 1.1),
             Show("live-done", "SAY: 14 months.\n- CAC: 14 months [plan.xlsx]", 1.2)]
    monkeypatch.setattr(app, "respond", lambda copilot, line, before: iter(shows))
    signal = lambda: SimpleNamespace(emit=lambda *a: None)
    bridge = SimpleNamespace(card=signal(), answer=signal(), meta=signal(), timing=signal())
    copilot = SimpleNamespace(remember=lambda line, text: None)
    app.run_answer(copilot, bridge, 7, "What's the CAC payback?", "", 0.5)
    [question] = mcp_server.CALL.questions()
    assert question["number"] == 7 and question["done"] is True and question["sources"] == ["plan.xlsx"]


def test_the_app_starts_no_server_unless_asked(monkeypatch):
    from copilot import app

    started = []
    monkeypatch.setattr(mcp_server, "Server", lambda *a, **k: started.append(1))
    statuses = []
    bridge = SimpleNamespace(status=SimpleNamespace(emit=statuses.append))
    assert app.start_mcp_server(SimpleNamespace(mcp_server=False, mcp_transcript=False), bridge) is None
    assert started == [] and statuses == []


def test_the_app_starts_the_server_when_asked_and_says_why_when_it_cannot(monkeypatch, tmp_path):
    from copilot import app

    monkeypatch.setattr(mcp_server, "token", lambda create=True: TOKEN)
    real = mcp_server.Server
    monkeypatch.setattr(mcp_server, "Server", lambda token, **kw: real(token, port=0, **kw))
    statuses, asked = [], []
    bridge = SimpleNamespace(status=SimpleNamespace(emit=statuses.append), access=SimpleNamespace(emit=asked.append),
                             apps=SimpleNamespace(emit=lambda: None))
    running = app.start_mcp_server(SimpleNamespace(mcp_server=True, mcp_transcript=False), bridge)
    try:
        assert running is not None and statuses == []
        session = open_session(running.url)
        assert post(running.url, {"jsonrpc": "2.0", "id": 1, "method": "ping"}, session)[0] == 200
        assert asked == ["Claude Code"]  # the window asks the person as soon as the app connects
    finally:
        running.stop()
    write_managed(tmp_path, {"mcp_server": {"enabled": False}})
    assert app.start_mcp_server(SimpleNamespace(mcp_server=True, mcp_transcript=False), bridge) is None
    assert statuses == ["Other apps can't connect: your organization turned off connections from other apps"]
