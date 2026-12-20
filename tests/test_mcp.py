"""The read-only MCP client (copilot/mcp_client.py) and MCP servers as connectors (copilot/connectors/mcp.py).

The servers are real: tests/fake_mcp_server.py started as a program (stdio), and the same logic behind a local
HTTP server. Nothing leaves this computer, and the user's own mcp.json or managed.json are never read.
"""

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from copilot import connectors, managed
from copilot.connectors import mcp
from copilot.mcp_client import Client, HttpTransport, McpError, StdioTransport, _events

sys.path.insert(0, str(Path(__file__).parent))
import fake_mcp_server  # noqa: E402

SERVER = str(Path(__file__).parent / "fake_mcp_server.py")


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("MURMURY_MCP_CONFIG", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("MURMURY_MANAGED_CONFIG", str(tmp_path / "managed.json"))
    monkeypatch.setenv("FAKE_MCP_MARKER", str(tmp_path / "write-tool-called"))
    monkeypatch.setitem(sys.modules, "keyring", SimpleNamespace(get_password=lambda service, account: None))
    connectors._keychain_cache.clear()
    managed.reset()
    yield
    for connector in connectors.registered():
        if connector.id.startswith("mcp:"):
            connectors.unregister(connector.id)
    connectors._keychain_cache.clear()
    managed.reset()


def stdio():
    return StdioTransport(sys.executable, [SERVER])


# the client over stdio

def test_stdio_lists_and_reads_resources_across_pages():
    with Client(stdio()) as client:
        assert client.server["name"] == "fake"
        resources = client.list_resources()
        assert [r["uri"] for r in resources] == ["note://pricing", "note://support"]
        assert client.read_resource("note://pricing") == "The Pro plan costs 49 euro per seat per month."


def test_a_read_only_tool_is_called(tmp_path):
    with Client(stdio()) as client:
        assert client.call_read_only_tool("lookup", {"query": "Acme"}) == "Found for Acme: renewal on 1 March."


@pytest.mark.parametrize("tool", ["delete_all", "unmarked", "missing"])
def test_other_tools_are_never_called(tmp_path, tool):
    with Client(stdio()) as client:
        with pytest.raises(McpError):
            client.call_read_only_tool(tool)
    assert not (tmp_path / "write-tool-called").exists()


def test_a_server_error_becomes_mcp_error():
    with Client(stdio()) as client:
        with pytest.raises(McpError, match="Resource not found"):
            client.read_resource("note://nope")


def test_a_program_that_does_not_exist():
    with pytest.raises(McpError, match="could not start"):
        StdioTransport("/no/such/mcp-server")


def test_a_server_that_exits_at_once():
    with pytest.raises(McpError, match="stopped"):
        with Client(StdioTransport(sys.executable, ["-c", "pass"]), timeout=5):
            pass


def test_a_server_that_never_answers():
    silent = StdioTransport(sys.executable, ["-c", "import time; time.sleep(30)"])
    with pytest.raises(McpError, match="no answer to initialize"):
        with Client(silent, timeout=0.5):
            pass


# the client over HTTP

class _Handler(BaseHTTPRequestHandler):
    sse = False
    seen: list = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        type(self).seen.append({k: self.headers.get(k) for k in ("Authorization", "Mcp-Session-Id",
                                                                    "MCP-Protocol-Version")})
        if self.headers.get("Authorization") != "Bearer secret-token":
            self.send_response(401)
            self.end_headers()
            return
        message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        reply = fake_mcp_server.handle(message)
        if reply is None:
            self.send_response(202)
            self.end_headers()
            return
        if type(self).sse:
            body = (": keep-alive\n\nevent: message\ndata: " + json.dumps(reply) + "\n\n").encode()
            kind = "text/event-stream"
        else:
            body, kind = json.dumps(reply).encode(), "application/json"
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Mcp-Session-Id", "session-1")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_DELETE(self):
        type(self).seen.append({"deleted": self.headers.get("Mcp-Session-Id")})
        self.send_response(200)
        self.end_headers()


@pytest.fixture(params=[False, True], ids=["json", "event-stream"])
def http_server(request):
    handler = type("Handler", (_Handler,), {"sse": request.param, "seen": []})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/mcp", handler
    server.shutdown()


def test_http_reads_resources_and_keeps_the_session(http_server):
    url, handler = http_server
    with Client(HttpTransport(url, {"Authorization": "Bearer secret-token"})) as client:
        assert client.read_resource("file:///secret.md") == "Discount ceiling: 15 percent."
    assert handler.seen[0]["Mcp-Session-Id"] is None
    assert handler.seen[-2]["Mcp-Session-Id"] == "session-1"
    assert handler.seen[-2]["MCP-Protocol-Version"] == "2025-06-18"
    assert handler.seen[-1] == {"deleted": "session-1"}


def test_http_without_the_right_token(http_server):
    url, _ = http_server
    with pytest.raises(McpError, match="HTTP 401"):
        with Client(HttpTransport(url)):
            pass


def test_http_needs_an_http_address():
    with pytest.raises(McpError, match="http://"):
        HttpTransport("file:///etc/passwd")


def test_event_stream_parsing():
    body = b'data: {"id": 1}\n\nid: 7\ndata: {"id":\ndata:  2}\n\ndata: not json\n\n'
    assert _events(body) == [{"id": 1}, {"id": 2}]


# servers as connectors

def write_config(tmp_path, servers):
    (tmp_path / "mcp.json").write_text(json.dumps({"mcpServers": servers}))


def test_configured_server_becomes_call_material(tmp_path):
    write_config(tmp_path, {"handbook": {"command": sys.executable, "args": [SERVER],
                                         "resources": ["file:///secret.md"],
                                         "tools": [{"name": "lookup", "arguments": {"query": "Acme"}, "title": "Acme account"},
                                                   "delete_all"]}})

    assert mcp.register_configured() == 1
    sources = connectors.load_all()

    texts = {s.name: s.text for s in sources if s.text}
    assert texts == {
        "handbook: secret.md": "Discount ceiling: 15 percent.",
        "handbook: Pricing": "The Pro plan costs 49 euro per seat per month.",
        "handbook: Support": "Support answers within 4 hours, 24/7.",
        "handbook: Acme account": "Found for Acme: renewal on 1 March.",
    }
    assert all(s.kind == "mcp" for s in sources)
    warnings = [s.warning for s in sources if s.warning]
    assert len(warnings) == 1
    assert warnings[0].startswith("delete_all is not marked read-only by the server, so Murmury does not call it")
    assert not (tmp_path / "write-tool-called").exists()


def test_secrets_come_from_the_environment_and_the_keychain(tmp_path, monkeypatch, http_server):
    url, handler = http_server
    monkeypatch.setitem(sys.modules, "keyring", SimpleNamespace(
        get_password=lambda service, account: "token" if (service, account) == ("murmury-connectors",
                                                                               "mcp:wiki-token") else None))
    monkeypatch.setenv("WIKI_URL", url)
    write_config(tmp_path, {"wiki": {"url": "${env:WIKI_URL}", "list_resources": False,
                                     "headers": {"Authorization": "Bearer secret-${keychain:wiki-token}"},
                                     "resources": ["file:///secret.md"]}})
    mcp.register_configured()

    sources = connectors.load_all()

    assert [s.text for s in sources if s.text] == ["Discount ceiling: 15 percent."]


def test_a_missing_secret_is_a_warning_not_a_crash(tmp_path):
    write_config(tmp_path, {"wiki": {"url": "https://mcp.example.com", "headers": {"X": "${env:NOT_SET_ANYWHERE}"}}})
    mcp.register_configured()

    sources = connectors.load_all()

    assert [s.warning for s in sources] == ["missing secret env:NOT_SET_ANYWHERE"]


def test_text_beyond_the_limit_is_cut_with_a_warning(tmp_path, monkeypatch):
    monkeypatch.setattr(mcp, "MAX_CHARS", 60)
    write_config(tmp_path, {"handbook": {"command": sys.executable, "args": [SERVER]}})
    mcp.register_configured()

    sources = connectors.load_all()

    assert sum(len(s.text) for s in sources) == 60
    assert any("cut at 60" in (s.warning or "") for s in sources)


def test_a_broken_mcp_json_is_reported(tmp_path):
    (tmp_path / "mcp.json").write_text('{"mcpServers": ["not", "a", "map"]}')
    mcp.register_configured()

    sources = connectors.load_all()

    assert len(sources) == 1 and "mcpServers" in sources[0].warning


def test_registering_again_replaces_the_servers(tmp_path):
    write_config(tmp_path, {"a": {"url": "https://a.example.com"}, "b": {"url": "https://b.example.com"}})
    assert mcp.register_configured() == 2
    write_config(tmp_path, {"c": {"url": "https://c.example.com"}})
    assert mcp.register_configured() == 1
    assert [c.id for c in connectors.registered() if c.id.startswith("mcp:")] == ["mcp:c"]


# the company's servers

def test_locked_company_servers_replace_the_users_own(tmp_path):
    write_config(tmp_path, {"mine": {"url": "https://mine.example.com"}})
    (tmp_path / "managed.json").write_text(json.dumps({"provider": "ollama",
                                                       "mcp_servers": {"company": {"url": "https://co.example.com"}}}))

    servers, problem = mcp.configured()

    assert problem is None and list(servers) == ["company"]


def test_unlocked_company_servers_add_to_the_users_own(tmp_path):
    write_config(tmp_path, {"mine": {"url": "https://mine.example.com"}, "company": {"url": "https://other"}})
    (tmp_path / "managed.json").write_text(json.dumps({"provider": "ollama", "locked": False,
                                                       "mcp_servers": {"company": {"url": "https://co.example.com"}}}))

    servers, _ = mcp.configured()

    assert servers == {"company": {"url": "https://co.example.com"}, "mine": {"url": "https://mine.example.com"}}


def test_a_broken_company_file_reads_no_server(tmp_path):
    write_config(tmp_path, {"mine": {"url": "https://mine.example.com"}})
    (tmp_path / "managed.json").write_text("{broken")

    assert mcp.configured() == ({}, None)


def test_company_mcp_servers_must_be_a_map(tmp_path):
    (tmp_path / "managed.json").write_text(json.dumps({"provider": "ollama", "mcp_servers": ["x"]}))

    assert "mcp_servers must look like" in managed.load().error


def test_tool_result_keeps_text_embedded_resource_and_link():
    with Client(stdio()) as client:
        text = client.call_read_only_tool("search_mixed")
    assert "Search summary for Acme." in text
    assert "## note://embedded\nEmbedded contract: 24 months." in text
    assert "Secret discount" in text and "file:///secret.md" in text


def test_tool_result_formats_structured_content_as_readable_text():
    with Client(stdio()) as client:
        text = client.call_read_only_tool("search_structured")
    assert "account: Acme" in text
    assert "owner:" in text
    assert "  name: Ada" in text
    assert "  region: EMEA" in text
    assert "tags:" in text
    assert "  - enterprise" in text
    assert not text.lstrip().startswith("{")


def test_tool_result_caps_deep_and_large_structured_content():
    with Client(stdio()) as client:
        deep = client.call_read_only_tool("search_structured", {"mode": "deep"})
        large = client.call_read_only_tool("search_structured", {"mode": "large"})
    assert "level_39:" in deep
    assert "leaf:" not in deep
    assert "truncated" in deep or "..." in deep
    assert len(large) <= 100_000
    assert "truncated" in large


def test_tool_result_is_error_still_raises():
    with Client(stdio()) as client:
        with pytest.raises(McpError, match="backend unavailable"):
            client.call_read_only_tool("search_error")


def test_connector_follows_resource_links_and_warns_on_refused_link(tmp_path):
    write_config(tmp_path, {"handbook": {
        "command": sys.executable, "args": [SERVER], "list_resources": False,
        "tools": [{"name": "search_mixed", "title": "Mixed"},
                  {"name": "search_refused_link", "title": "Refused"},
                  {"name": "search_structured", "title": "Structured"}]}})
    mcp.register_configured()

    sources = connectors.load_all()

    texts = {s.name: s.text for s in sources if s.text}
    assert "Embedded contract: 24 months." in texts["handbook: Mixed"]
    assert texts["handbook: Secret discount"] == "Discount ceiling: 15 percent."
    assert "account: Acme" in texts["handbook: Structured"]
    warnings = [s.warning for s in sources if s.warning]
    assert any("note://forbidden" in w for w in warnings)


def test_connector_resource_links_respect_max_resources(tmp_path, monkeypatch):
    monkeypatch.setattr(mcp, "MAX_RESOURCES", 1)
    write_config(tmp_path, {"handbook": {
        "command": sys.executable, "args": [SERVER], "list_resources": False,
        "resources": ["note://pricing"],
        "tools": [{"name": "search_mixed", "title": "Mixed"}]}})
    mcp.register_configured()

    sources = connectors.load_all()

    names = [s.name for s in sources if s.text]
    assert "handbook: pricing" in names
    assert "handbook: Secret discount" not in names
    assert any(f"only the first 1 resources" in (s.warning or "") for s in sources)

