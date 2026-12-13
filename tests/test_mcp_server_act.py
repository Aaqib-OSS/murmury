"""Murmury as an MCP server, step 3 (#196): other apps add call material and ask Murmury questions.

The server is real; the model is not (a fake respond() or copilot), so nothing leaves this computer. No real
keychain or preferences, and added material lives in memory only.
"""

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from copilot import material, mcp_server
from copilot.mcp_server import Access, Actions, CallState, Options, Server, handle

sys.path.insert(0, str(Path(__file__).parent))
from test_mcp_server import TOKEN, open_session, post  # noqa: E402

ACTING = Options(actions=True)


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("MURMURY_MANAGED_CONFIG", str(tmp_path / "managed.json"))
    monkeypatch.setenv("MURMURY_TEST_SETTINGS", "1")
    mcp_server.CALL.reset()
    yield
    mcp_server.CALL.reset()


def call_tool(name, arguments, actions=None, options=ACTING, app="Cursor"):
    message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
    return handle(message, CallState(), options, app=app, actions=actions)


def recorder():
    done = []
    actions = Actions(add=lambda app, title, text, path: done.append(("add", app, title, text, path)) or {"id": 1},
                      ask=lambda app, question: done.append(("ask", app, question)) or {"answer": "SAY: Yes."})
    return actions, done


# --- the tools -----------------------------------------------------------------------------------------------

def test_actions_are_off_unless_the_person_turned_them_on():
    names = lambda options: [t["name"] for t in handle(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, CallState(), options)["result"]["tools"]]
    assert "ask" not in names(Options()) and "add_material" not in names(Options(transcript=True))
    assert names(ACTING) == ["call_status", "questions", "add_material", "ask"]
    assert names(Options(actions=True, allowed=("questions", "ask"))) == ["questions", "ask"]
    assert call_tool("ask", {"question": "Price?"}, options=Options())["error"]["message"] == "ask is turned off in Murmury"
    tools = {t["name"]: t for t in handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, CallState(),
                                         ACTING)["result"]["tools"]}
    assert tools["add_material"]["annotations"]["readOnlyHint"] is False
    assert tools["ask"]["annotations"]["openWorldHint"] is True
    assert tools["questions"]["annotations"]["readOnlyHint"] is True
    resources = handle({"jsonrpc": "2.0", "id": 1, "method": "resources/list"}, CallState(), ACTING)
    assert [r["name"] for r in resources["result"]["resources"]] == ["call_status", "questions"]  # actions aren't data


def test_the_app_name_and_arguments_reach_the_actions():
    actions, done = recorder()
    reply = call_tool("add_material", {"title": "Acme account", "text": "Plan: Business, 40 seats"}, actions)
    assert reply["result"]["isError"] is False and reply["result"]["structuredContent"] == {"id": 1}
    call_tool("ask", {"question": "  How many   seats? "}, actions)
    assert done == [("add", "Cursor", "Acme account", "Plan: Business, 40 seats", None),
                    ("ask", "Cursor", "How many seats?")]


def test_wrong_arguments_come_back_as_a_reason_the_app_can_act_on():
    actions, done = recorder()
    for arguments in ({}, {"text": "a", "path": "/tmp/a.md"}, {"text": "   "}, {"title": "x" * 81, "text": "a"},
                      {"text": "a" * (mcp_server.MAX_ADDED_TEXT + 1)}, {"path": ""}, {"text": 5}):
        reply = call_tool("add_material", arguments, actions)["result"]
        assert reply["isError"] is True and reply["content"][0]["text"]
    for question in ("", "   ", "x" * 1001, 3):
        assert call_tool("ask", {"question": question}, actions)["result"]["isError"] is True
    assert call_tool("ask", {"question": "a", "model": "x"}, actions)["error"]["code"] == -32602
    assert done == []
    assert "cannot do this" in call_tool("ask", {"question": "Price?"}, None)["result"]["content"][0]["text"]


def test_each_app_may_ask_six_questions_a_minute(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(mcp_server.time, "time", lambda: now[0])
    actions, done = recorder()
    for _ in range(6):
        assert call_tool("ask", {"question": "Price?"}, actions)["result"]["isError"] is False
    limited = call_tool("ask", {"question": "Price?"}, actions)["result"]
    assert limited["isError"] is True and "6 questions a minute" in limited["content"][0]["text"]
    assert call_tool("ask", {"question": "Price?"}, actions, app="Claude Code")["result"]["isError"] is False
    now[0] += 61
    assert call_tool("ask", {"question": "Price?"}, actions)["result"]["isError"] is False
    assert len(done) == 8


def test_a_denied_app_cannot_act():
    actions, done = recorder()
    access = Access()
    access.decide("Cursor", False)
    message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "ask", "arguments": {"question": "a"}}}
    reply = handle(message, CallState(), ACTING, app="Cursor", access=access, actions=actions)["result"]
    assert reply["isError"] is True and "did not allow Cursor" in reply["content"][0]["text"] and done == []


def test_over_http_an_allowed_app_adds_material_and_asks(tmp_path):
    actions, done = recorder()
    server = Server(TOKEN, port=0, call=CallState(), options=ACTING, access=Access(allowed=["Claude Code"]),
                    actions=actions).start()
    try:
        session = open_session(server.url, "Claude Code")
        for name, arguments in (("add_material", {"text": "Renewal: March"}), ("ask", {"question": "When?"})):
            status, body = post(server.url, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                             "params": {"name": name, "arguments": arguments}}, session)
            assert status == 200 and json.loads(body)["result"]["isError"] is False
        assert [d[0] for d in done] == ["add", "ask"] and done[0][1] == "Claude Code"
    finally:
        server.stop()


# --- the app: added material ---------------------------------------------------------------------------------

class FakeCopilot:
    def __init__(self):
        self.added = []

    def set_added(self, text):
        self.added.append(text)


@pytest.fixture
def materials():
    from copilot import app

    emitted = []
    holder = {"copilot": FakeCopilot()}
    bridge = SimpleNamespace(added=SimpleNamespace(emit=lambda *a: emitted.append(a)))
    return app.AddedMaterial(holder, bridge), holder, emitted


def test_added_text_goes_to_the_model_after_the_documents_and_can_be_removed(materials):
    added, holder, emitted = materials
    reply = added.add("Claude Code", "  Acme   account ", "Plan: Business, 40 seats", None)
    assert reply == {"id": 1, "title": "Acme account", "source": "Acme account (from Claude Code)", "characters": 24}
    assert emitted == [(1, "Claude Code", "Acme account")]
    text = holder["copilot"].added[-1]
    assert text == material.as_prompt([material.Source("Acme account (from Claude Code)", "text",
                                                       "Plan: Business, 40 seats")])
    assert mcp_server.CALL.status()["added"] == [{"id": 1, "title": "Acme account", "by": "Claude Code"}]
    added.add("n8n", "", "Renewal in March", None)
    assert "Notes (from n8n)" in holder["copilot"].added[-1] and "Acme account" in holder["copilot"].added[-1]
    assert added.remove(1) is True and added.remove(1) is False
    assert "Acme" not in holder["copilot"].added[-1] and len(mcp_server.CALL.status()["added"]) == 1
    added.remove(2)
    assert holder["copilot"].added[-1] == "" and mcp_server.CALL.status()["added"] == []


def test_a_document_on_this_computer_can_be_added(materials, tmp_path):
    added, holder, _ = materials
    notes = tmp_path / "acme notes.md"
    notes.write_text("Champion: Dana, VP Sales", encoding="utf-8")
    assert added.add("Cursor", "", None, str(notes))["title"] == "acme notes.md"
    assert "Champion: Dana" in holder["copilot"].added[-1]
    (tmp_path / "tool.exe").write_bytes(b"MZ")
    (tmp_path / "empty.md").write_text("  ", encoding="utf-8")
    for path, reason in ((tmp_path / "missing.pdf", "no document"), (tmp_path / "tool.exe", "Murmury reads"),
                         (tmp_path / "empty.md", "could not read"), (tmp_path, "no document")):
        with pytest.raises(ValueError, match=reason):
            added.add("Cursor", "", None, str(path))


def test_added_material_has_limits(materials, monkeypatch):
    added, holder, _ = materials
    for n in range(added.MAX_ITEMS):
        added.add("Cursor", f"item {n}", "x", None)
    with pytest.raises(ValueError, match="at most 10"):
        added.add("Cursor", "one more", "x", None)
    for n in range(1, added.MAX_ITEMS + 1):
        added.remove(n)
    monkeypatch.setattr(added, "MAX_CHARS", 10)
    with pytest.raises(ValueError, match="under 10 characters"):
        added.add("Cursor", "big", "x" * 11, None)
    holder.clear()
    with pytest.raises(ValueError, match="not in a call yet"):
        added.add("Cursor", "early", "x", None)


def test_the_real_copilots_keep_their_cached_documents_first():
    from copilot.answer import Copilot
    from copilot.openai_copilot import OpenAICopilot

    anthropic = Copilot("DOCS", api=SimpleNamespace())
    before = [dict(block) for block in anthropic.system]
    anthropic.set_added("ADDED")
    assert anthropic.system[:2] == before and anthropic.system[2] == {"type": "text", "text": "ADDED"}
    assert "cache_control" in anthropic.system[1]  # the documents keep their cache breakpoint
    anthropic.set_added("")
    assert anthropic.system == before
    service = SimpleNamespace(id="ollama", base_url="http://127.0.0.1:11434/v1", key_required=False, options={})
    local = OpenAICopilot("DOCS", "a call", service, "local", "gemma3:12b")
    start = local.system
    local.set_added("ADDED")
    assert local.system.startswith(start) and local.system.endswith("\n\nADDED")
    local.set_added("")
    assert local.system == start


# --- the app: ask --------------------------------------------------------------------------------------------

def test_another_apps_question_is_answered_on_a_card_that_says_who_asked(monkeypatch):
    from copilot import app
    from copilot.pipeline import Show

    shows = [Show("live-chunk", "SAY: 40 seats.", 1.0), Show("live-done", "SAY: 40 seats.\n- Seats: 40 [crm]", 1.2)]
    monkeypatch.setattr(app, "respond", lambda copilot, line, before: iter(shows))
    metas = []
    signal = lambda: SimpleNamespace(emit=lambda *a: None)
    bridge = SimpleNamespace(card=signal(), answer=signal(), timing=signal(),
                             meta=SimpleNamespace(emit=lambda card, text: metas.append(text)))
    holder = {"copilot": SimpleNamespace(remember=lambda q, a: None)}
    reply = app.ask_from_app(holder, bridge, "Cursor", "How many seats?")
    assert reply["question"] == "How many seats?" and reply["sources"] == ["crm"] and reply["done"] is True
    assert "asked by Cursor" in metas[-1]
    monkeypatch.setattr(app, "respond", lambda copilot, line, before: iter([Show("dropped", "", 1.0)]))
    with pytest.raises(ValueError, match="did not take this as a question"):
        app.ask_from_app(holder, bridge, "Cursor", "thanks!")
    with pytest.raises(ValueError, match="not listening"):
        app.ask_from_app({}, bridge, "Cursor", "How many seats?")


def test_actions_start_only_with_their_own_switch(monkeypatch):
    from copilot import app

    made = []
    monkeypatch.setattr(mcp_server, "token", lambda create=True: TOKEN)
    monkeypatch.setattr(mcp_server, "Server", lambda token, **kw: made.append(kw) or SimpleNamespace(**kw))
    noop = SimpleNamespace(emit=lambda *a: None)
    bridge = SimpleNamespace(status=noop, access=noop, apps=noop, added=noop)
    holder = {}
    materials = app.AddedMaterial(holder, bridge)
    app.start_mcp_server(SimpleNamespace(mcp_server=True, mcp_transcript=False, mcp_actions=False), bridge,
                         holder, materials)
    app.start_mcp_server(SimpleNamespace(mcp_server=True, mcp_transcript=False, mcp_actions=True), bridge,
                         holder, materials)
    assert made[0]["actions"] is None and made[0]["options"].actions is False
    assert made[1]["actions"] is not None and made[1]["options"].tool_names()[-2:] == ["add_material", "ask"]


# --- the window ----------------------------------------------------------------------------------------------

def test_the_window_lists_added_material_and_removes_it(monkeypatch):
    from PySide6.QtWidgets import QApplication
    from copilot import app

    QApplication.instance() or QApplication([])
    win = app.Window(app.Bridge(), ask=lambda text: None)
    removed = []
    server = SimpleNamespace(tools=["call_status", "questions", "add_material", "ask"], connected=lambda: [],
                             access=SimpleNamespace(decide=lambda *a: None))
    win.set_mcp(server, SimpleNamespace(remove=removed.append))
    win.on_added(3, "Claude Code", "Acme account")
    row = win.added_rows[3]
    assert not row.isHidden() and "Claude Code added “Acme account”" in row.findChild(app.QLabel).text()
    win.remove_added(3)
    assert removed == [3] and 3 not in win.added_rows
    win.on_access("Cursor")
    assert win.access_text.text().endswith("the questions and answers, and to add material and ask questions.")
    win.close()
