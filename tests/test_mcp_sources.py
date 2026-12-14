"""The Sources page of the Control center (#201): MCP servers listed, added, checked and removed.

The servers are real where it matters: tests/fake_mcp_server.py started as a program. Nothing leaves this computer;
mcp.json, managed.json and the credential store are files and a dict in a temporary folder.
"""

import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from copilot import connectors, managed
from copilot.connectors import mcp, sources

SERVER = str(Path(__file__).parent / "fake_mcp_server.py")
FAKE = {"command": sys.executable, "args": [SERVER]}


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("MURMURY_MCP_CONFIG", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("MURMURY_MANAGED_CONFIG", str(tmp_path / "managed.json"))
    monkeypatch.setenv("FAKE_MCP_MARKER", str(tmp_path / "write-tool-called"))
    store: dict[tuple[str, str], str] = {}
    monkeypatch.setitem(sys.modules, "keyring", SimpleNamespace(
        get_password=lambda service, account: store.get((service, account)),
        set_password=lambda service, account, value: store.__setitem__((service, account), value),
        delete_password=lambda service, account: store.pop((service, account))))
    connectors._keychain_cache.clear()
    managed.reset()
    yield store
    connectors._keychain_cache.clear()
    managed.reset()


def saved(tmp_path) -> dict:
    return json.loads((tmp_path / "mcp.json").read_text())["mcpServers"]


def company(tmp_path, servers, locked=True):
    (tmp_path / "managed.json").write_text(json.dumps({"provider": "ollama", "locked": locked,
                                                       "mcp_servers": servers}))
    managed.reset()


# --- what the person pastes ----------------------------------------------------------------------------------

def test_an_address_becomes_a_server_named_after_its_host():
    assert sources.parse("https://wiki.example.com/mcp") == {"wiki": {"url": "https://wiki.example.com/mcp"}}
    assert sources.parse(" https://wiki.example.com/mcp ", "Team wiki") == {
        "Team wiki": {"url": "https://wiki.example.com/mcp"}}


def test_plain_http_is_only_for_this_computer():
    assert sources.parse("http://127.0.0.1:9000/mcp", "local")
    with pytest.raises(ValueError, match="https"):
        sources.parse("http://wiki.example.com/mcp")


def test_json_from_other_mcp_apps_is_taken_as_it_is():
    one = sources.parse('{"command": "npx", "args": ["-y", "server"]}', "Handbook")
    many = sources.parse(json.dumps({"mcpServers": {"a": {"url": "https://a.example.com"},
                                                    "b": {"command": "uvx", "args": ["b"]}}}))
    assert one == {"Handbook": {"command": "npx", "args": ["-y", "server"]}}
    assert list(many) == ["a", "b"]


@pytest.mark.parametrize("text, name, error", [
    ("", "", "Paste"),
    ("not json", "", "Not an address"),
    ("[1, 2]", "", "object"),
    ('{"url": "https://a.example.com"}', "", "name"),
    ('{"a": {"headers": {}}}', "", "url or a command"),
])
def test_what_cannot_be_a_server_is_said_plainly(text, name, error):
    with pytest.raises(ValueError, match=error):
        sources.parse(text, name)


def test_servers_that_run_a_program_are_named_for_the_person_to_confirm():
    servers = {"a": {"url": "https://a.example.com"}, "b": {"command": "npx", "args": ["-y", "pkg"]}}
    assert sources.runs_programs(servers) == ["npx -y pkg"]


# --- the person's own mcp.json -------------------------------------------------------------------------------

def test_adding_writes_mcp_json_in_the_shape_murmury_reads(tmp_path):
    sources.add({"Handbook": FAKE})

    assert saved(tmp_path) == {"Handbook": FAKE}
    servers, problem = mcp.configured()
    assert problem is None and servers == {"Handbook": FAKE}


def test_a_pasted_token_goes_to_the_credential_store_never_the_file(tmp_path, isolated):
    sources.add({"Wiki": {"url": "https://wiki.example.com/mcp",
                          "headers": {"Authorization": "Bearer abc123", "Accept": "application/json"}},
                 "Drive": {"command": "npx", "env": {"DRIVE_TOKEN": "xyz789", "MODE": "${env:MODE}"}}})

    text = (tmp_path / "mcp.json").read_text()
    assert "abc123" not in text and "xyz789" not in text
    wiki, drive = saved(tmp_path)["Wiki"], saved(tmp_path)["Drive"]
    assert wiki["headers"] == {"Authorization": "${keychain:Wiki-Authorization}", "Accept": "application/json"}
    assert drive["env"] == {"DRIVE_TOKEN": "${keychain:Drive-DRIVE_TOKEN}", "MODE": "${env:MODE}"}
    assert isolated[("murmury-connectors", "mcp:Wiki-Authorization")] == "Bearer abc123"
    # and Murmury reads it back when it connects
    assert mcp.McpServer("Wiki", wiki).transport().headers["Authorization"] == "Bearer abc123"


def test_a_name_already_used_is_refused_not_replaced(tmp_path):
    sources.add({"Handbook": FAKE})
    with pytest.raises(ValueError, match="already"):
        sources.add({"handbook": {"url": "https://other.example.com"}})
    with pytest.raises(ValueError, match="can't be a name"):
        sources.add({"../../etc": {"url": "https://other.example.com"}})
    assert saved(tmp_path) == {"Handbook": FAKE}


def test_other_settings_in_mcp_json_are_kept(tmp_path):
    (tmp_path / "mcp.json").write_text(json.dumps({"note": "mine", "mcpServers": {"old": FAKE}}))
    sources.add({"new": {"url": "https://new.example.com"}})
    data = json.loads((tmp_path / "mcp.json").read_text())
    assert data["note"] == "mine" and list(data["mcpServers"]) == ["old", "new"]


def test_removing_takes_out_the_server_and_its_secrets(tmp_path, isolated):
    sources.add({"Wiki": {"url": "https://wiki.example.com/mcp", "headers": {"Authorization": "Bearer abc123"}},
                 "Wiki2": {"url": "https://wiki2.example.com/mcp", "headers": {"Authorization": "Bearer def"}}})

    sources.remove("Wiki")

    assert list(saved(tmp_path)) == ["Wiki2"]
    assert ("murmury-connectors", "mcp:Wiki-Authorization") not in isolated
    assert ("murmury-connectors", "mcp:Wiki2-Authorization") in isolated
    with pytest.raises(ValueError):
        sources.remove("Wiki")


def test_a_broken_mcp_json_is_shown_and_not_overwritten(tmp_path):
    (tmp_path / "mcp.json").write_text("{ broken")
    _, problem, can_add = sources.entries()
    assert "could not be read" in problem and not can_add
    with pytest.raises(ValueError):
        sources.add({"x": {"url": "https://x.example.com"}})
    assert (tmp_path / "mcp.json").read_text() == "{ broken"


# --- the company's servers -----------------------------------------------------------------------------------

def test_company_servers_are_shown_and_locked_ones_stop_adding(tmp_path):
    sources.add({"mine": FAKE})
    company(tmp_path, {"Company wiki": {"url": "https://co.example.com/mcp"}})

    shown, problem, can_add = sources.entries()

    assert problem is None and not can_add
    assert [(e.name, e.company, e.ignored) for e in shown] == [("Company wiki", True, False), ("mine", False, True)]
    with pytest.raises(ValueError, match="organization"):
        sources.add({"more": FAKE})


def test_unlocked_company_servers_sit_beside_the_persons_own(tmp_path):
    company(tmp_path, {"Company wiki": {"url": "https://co.example.com/mcp"}}, locked=False)
    sources.add({"mine": FAKE})
    shown, _, can_add = sources.entries()
    assert can_add and [(e.name, e.company, e.ignored) for e in shown] == [("Company wiki", True, False),
                                                                          ("mine", False, False)]
    with pytest.raises(ValueError, match="already"):
        sources.add({"company wiki": FAKE})


def test_a_broken_company_file_allows_nothing(tmp_path):
    (tmp_path / "managed.json").write_text("{ broken")
    managed.reset()
    shown, problem, can_add = sources.entries()
    assert shown == [] and "organization" in problem and not can_add


# --- checking a server ---------------------------------------------------------------------------------------

def test_check_counts_what_murmury_can_read():
    status = sources.check("Handbook", FAKE)
    assert status.ok and status.text == "Connected · 2 documents"


def test_check_counts_the_lookups_and_refuses_a_tool_that_is_not_read_only():
    good = sources.check("Handbook", {**FAKE, "list_resources": False, "tools": [
        {"name": "lookup", "arguments": {"query": "x"}}]})
    bad = sources.check("Handbook", {**FAKE, "tools": ["delete_all"]})
    assert good.ok and "1 lookup before each call" in good.text
    assert not bad.ok and "delete_all" in bad.text


def test_check_offers_a_lookup_when_a_server_only_searches():
    status = sources.check("Search only", {**FAKE, "list_resources": False})
    assert not status.ok and "choose what to look up" in status.text
    assert status.search == [("lookup", "query")]


@pytest.mark.parametrize("tools, found", [
    ([{"name": "search", "annotations": {"readOnlyHint": True},
       "inputSchema": {"properties": {"q": {"type": "string"}}, "required": ["q"]}}], [("search", "q")]),
    ([{"name": "search", "annotations": {"readOnlyHint": False},
       "inputSchema": {"properties": {"query": {"type": "string"}}}}], []),
    ([{"name": "fetch", "annotations": {"readOnlyHint": True},
       "inputSchema": {"properties": {"query": {"type": "string"}, "id": {"type": "string"}}, "required": ["id"]}}],
     []),
    ([{"name": "ask", "annotations": {"readOnlyHint": True}, "inputSchema": {"properties": {"question": {
        "type": "string"}}}}, {"name": "docs_search", "annotations": {"readOnlyHint": True},
                               "inputSchema": {"properties": {"query": {"type": "string"}}}}],
     [("docs_search", "query"), ("ask", "question")]),
])
def test_only_read_only_tools_that_take_words_can_be_a_lookup(tools, found):
    assert sources.search_tools(tools) == found


def test_check_reports_a_server_that_does_not_start():
    status = sources.check("Gone", {"command": "/no/such/program-murmury"})
    assert not status.ok and status.text


def test_check_reports_a_missing_secret_without_connecting():
    status = sources.check("Wiki", {"url": "https://wiki.example.com", "headers": {"A": "${keychain:none}"}})
    assert not status.ok and "Missing secret" in status.text


def test_a_lookup_is_a_search_with_the_persons_words():
    assert sources.lookup("Microsoft Learn", "microsoft_docs_search", "  Teams   Rooms ") == {
        "name": "microsoft_docs_search", "arguments": {"query": "Teams Rooms"}, "title": "Teams Rooms"}
    with pytest.raises(ValueError):
        sources.lookup("Microsoft Learn", "microsoft_docs_search", "  ")


def test_the_row_says_where_a_server_runs_and_what_it_looks_up_never_a_secret():
    wiki = sources.Entry("Wiki", {"url": "https://wiki.example.com/mcp?token=secret", "tools": [
        {"name": "search", "arguments": {"query": "pricing"}}]}, company=False)
    assert wiki.where == "wiki.example.com · looks up: pricing"
    assert sources.Entry("H", FAKE, company=False).where.startswith("Runs on this computer: ")


# --- the screen ----------------------------------------------------------------------------------------------

@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.fixture
def page(qapp, monkeypatch):
    from copilot.sources_page import SourcesPage

    monkeypatch.setattr(sources, "icon", lambda spec, server_icons=None: None)  # no network for icons

    asked = []
    page = SourcesPage(confirm=lambda programs: asked.append(programs) or True, ask=lambda title: "Teams Rooms")
    page.asked = asked
    yield page
    page.deleteLater()


def wait_checked(qapp, page, name):
    for _ in range(200):
        qapp.processEvents()
        if page.state.get(name):
            return page.state[name]
        time.sleep(0.05)
    raise AssertionError(f"{name} was never checked")


def texts(widget) -> list[str]:
    from PySide6.QtWidgets import QLabel

    return [label.text() for label in widget.findChildren(QLabel) if label.text()]


def test_the_page_starts_empty_with_microsoft_learn_ready(page):
    assert "No servers yet. Add one, or pick a ready one below." in texts(page.list)
    assert "Microsoft Learn" in texts(page.ready) and not page.ready.isHidden()
    assert not page.add_btn.isHidden()


def test_pasting_a_server_adds_it_after_the_person_confirms_the_program(page, qapp, tmp_path):
    page.show_form(True)
    page.paste.setPlainText(json.dumps(FAKE))
    page.name.setText("Handbook")
    page.add_pasted()

    assert page.asked == [[f"{sys.executable} {SERVER}"]]
    assert saved(tmp_path) == {"Handbook": FAKE}
    assert page.form.isHidden() and "Handbook" in texts(page.list)
    page.check("Handbook")
    status = wait_checked(qapp, page, "Handbook")
    assert status.ok and status.text == "Connected · 2 documents"
    assert "Connected · 2 documents" in texts(page.list)


def test_a_declined_program_is_not_added(page, tmp_path):
    page.confirm = lambda programs: False
    page.show_form(True)
    page.paste.setPlainText(json.dumps(FAKE))
    page.name.setText("Handbook")
    page.add_pasted()
    assert not (tmp_path / "mcp.json").exists() and not page.form.isHidden()


def test_a_bad_paste_is_explained_in_the_form(page):
    page.show_form(True)
    page.paste.setPlainText("hello")
    page.add_pasted()
    assert "Not an address" in page.form_note.text() and not page.form.isHidden()


def test_a_ready_server_is_added_then_asks_what_to_look_up(page, qapp, tmp_path, monkeypatch):
    checked = []
    monkeypatch.setattr(page, "check", checked.append)  # no network in the tests
    from copilot.sources_page import READY

    page.add_ready(READY[0][0], READY[0][2])
    assert saved(tmp_path)["Microsoft Learn"]["url"] == "https://learn.microsoft.com/api/mcp"
    assert checked == ["Microsoft Learn"] and "Notion" in texts(page.ready)

    # the check finds a read-only search tool and no lookup yet: Murmury asks, unasked
    page._checked("Microsoft Learn", sources.Status(False, "Connected · choose what to look up before each call",
                                                    search=[("microsoft_docs_search", "query")]))
    assert saved(tmp_path)["Microsoft Learn"]["tools"] == [
        {"name": "microsoft_docs_search", "arguments": {"query": "Teams Rooms"}, "title": "Teams Rooms"}]
    assert "learn.microsoft.com · looks up: Teams Rooms" in texts(page.list)


def test_removing_from_the_page(page, tmp_path):
    sources.add({"Handbook": FAKE})
    page.refresh()
    page.remove("Handbook")
    assert saved(tmp_path) == {} and "Handbook" not in texts(page.list)


def test_company_servers_have_no_remove_and_a_locked_list_has_no_add(page, tmp_path):
    from PySide6.QtWidgets import QPushButton

    company(tmp_path, {"Company wiki": {"url": "https://co.example.com/mcp"}})
    page.refresh()

    buttons = [b.text() for b in page.list.findChildren(QPushButton)]
    assert "Set by your organization" in texts(page.list)
    assert buttons == ["Check"] and page.add_btn.isHidden() and page.ready.isHidden()
    assert not page.locked_note.isHidden()


def test_the_home_screen_has_a_sidebar_with_its_five_pages(qapp, monkeypatch):
    from copilot.setup import SetupDialog

    from copilot import theme

    monkeypatch.setattr(SetupDialog, "show_tour", lambda self: None)  # a modal that would wait forever
    monkeypatch.setattr(SetupDialog, "check_connection", lambda self: None)  # no key check, no network
    monkeypatch.setattr(theme, "watch", lambda callback: None)  # no dialog left behind in the theme watcher
    dialog = SetupDialog()
    assert [b.text() for b in dialog.nav] == ["Calls", "Sources", "Apps", "Model", "Organization"]
    dialog.show_home_page(1)
    assert dialog.home_pages.currentWidget() is dialog.sources_page and dialog.nav[1].isChecked()
    dialog.show_home_page(0)
    assert dialog.home_pages.currentIndex() == 0 and not dialog.nav[1].isChecked()
    dialog.deleteLater()
