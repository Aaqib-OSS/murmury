"""Signing in to an MCP server (copilot/mcp_oauth.py), against a fake server on this computer.

The fake is an MCP server that answers 401 until it gets a token, its protected resource metadata, and a sign-in
server with dynamic registration, PKCE and refresh. The "browser" is a function that follows the sign-in address
and lands on Murmury's callback, as a person signing in would. Nothing leaves this computer; the credential store
is a dict.
"""

import base64
import hashlib
import json
import os
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from copilot import connectors, managed, mcp_oauth
from copilot.connectors import mcp, sources

sys.path.insert(0, str(Path(__file__).parent))
import fake_mcp_server


class Fake:
    """The state of the fake servers, so tests can look and change it."""

    def __init__(self):
        self.base = ""
        self.registered: list[dict] = []
        self.authorize: list[dict] = []
        self.token_calls: list[dict] = []
        self.codes: dict[str, dict] = {}
        self.access = {"t-1"}
        self.refresh = {"r-1"}
        self.next = 1
        self.s256 = True
        self.refuse_refresh = False


@pytest.fixture
def fake():
    state = Fake()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, code: int, body: dict, headers: dict | None = None) -> None:
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            base = state.base
            if self.path == "/.well-known/oauth-protected-resource/mcp":
                return self.reply(200, {"resource": f"{base}/mcp", "authorization_servers": [base],
                                        "scopes_supported": ["notes.read"]})
            if self.path == "/.well-known/oauth-authorization-server":
                return self.reply(200, {
                    "issuer": base, "authorization_endpoint": f"{base}/authorize", "token_endpoint": f"{base}/token",
                    "registration_endpoint": f"{base}/register", "scopes_supported": ["notes.read", "offline_access"],
                    "code_challenge_methods_supported": ["S256"] if state.s256 else ["plain"]})
            self.reply(404, {})

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if self.path == "/mcp":
                token = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
                if token not in state.access:
                    return self.reply(401, {}, {"WWW-Authenticate": f'Bearer resource_metadata="{state.base}'
                                                                    f'/.well-known/oauth-protected-resource/mcp"'})
                answer = fake_mcp_server.handle(json.loads(body))
                if answer is None:
                    self.send_response(202)
                    self.end_headers()
                    return None
                return self.reply(200, answer)
            if self.path == "/register":
                state.registered.append(json.loads(body))
                return self.reply(201, {"client_id": f"client-{len(state.registered)}"})
            if self.path == "/token":
                form = {k: v[0] for k, v in urllib.parse.parse_qs(body.decode()).items()}
                state.token_calls.append(form)
                if form["grant_type"] == "authorization_code":
                    asked = state.codes.pop(form.get("code"), None)
                    good = asked and base64.urlsafe_b64encode(hashlib.sha256(
                        form["code_verifier"].encode()).digest()).rstrip(b"=").decode() == asked["code_challenge"]
                    if not good or form.get("redirect_uri") != asked["redirect_uri"]:
                        return self.reply(400, {"error": "invalid_grant"})
                elif form["grant_type"] == "refresh_token":
                    if state.refuse_refresh or form.get("refresh_token") not in state.refresh:
                        return self.reply(400, {"error": "invalid_grant", "error_description": "refresh refused"})
                    state.refresh.discard(form["refresh_token"])  # refresh tokens rotate
                state.next += 1
                access, refresh = f"t-{state.next}", f"r-{state.next}"
                state.access.add(access)
                state.refresh.add(refresh)
                return self.reply(200, {"access_token": access, "refresh_token": refresh, "expires_in": 3600,
                                        "token_type": "Bearer"})
            return self.reply(404, {})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    state.base = f"http://127.0.0.1:{server.server_address[1]}"
    state.access = set()  # no token is valid until someone signs in
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield state
    server.shutdown()


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("MURMURY_MCP_CONFIG", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("MURMURY_MANAGED_CONFIG", str(tmp_path / "managed.json"))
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


def browser(fake: Fake, answer=None):
    """A person signing in: the sign-in server sends the browser back to Murmury's callback with a code."""
    def open_url(address: str) -> None:
        query = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(address).query).items()}
        fake.authorize.append(query)
        code = f"code-{len(fake.authorize)}"
        fake.codes[code] = query
        back = answer(query, code) if answer else {"code": code, "state": query["state"], "iss": fake.base}
        target = query["redirect_uri"] + "?" + urllib.parse.urlencode(back)
        def land() -> None:
            try:
                urllib.request.urlopen(target, timeout=5).read()
            except OSError:  # a forged answer gets 404: that is the point
                pass
        threading.Thread(target=land, daemon=True).start()
    return open_url


def spec(fake: Fake, **more) -> dict:
    return {"url": f"{fake.base}/mcp", **more}


# --- the whole sign-in ----------------------------------------------------------------------------------------

def test_a_server_that_needs_an_account_says_so_on_check(fake):
    status = sources.check("Notes", spec(fake))
    assert not status.ok and status.sign_in and status.text == "Sign in to connect"
    assert "resource_metadata=" in status.challenge


def test_signing_in_registers_murmury_uses_pkce_and_connects(fake, isolated, tmp_path):
    status = sources.check("Notes", spec(fake))

    sources.sign_in("Notes", spec(fake), status.challenge, browser(fake))

    asked = fake.authorize[0]
    assert fake.registered[0]["redirect_uris"] == [asked["redirect_uri"]]
    assert fake.registered[0]["token_endpoint_auth_method"] == "none"
    assert asked["redirect_uri"].startswith("http://127.0.0.1:") and asked["redirect_uri"].endswith("/callback")
    assert asked["code_challenge_method"] == "S256" and asked["resource"] == f"{fake.base}/mcp"
    assert asked["scope"] == "notes.read offline_access" and asked["client_id"] == "client-1"
    assert fake.token_calls[0]["resource"] == f"{fake.base}/mcp"
    assert sources.signed_in("Notes", spec(fake))
    after = sources.check("Notes", spec(fake))
    assert after.ok and after.text == "Connected · 2 documents"
    # the tokens are in the credential store, never in a file
    assert not (tmp_path / "mcp.json").exists()
    stored = isolated[("murmury-connectors", "mcp-oauth:Notes")]
    assert json.loads(stored)["access_token"] == "t-2"


def test_the_registration_is_kept_and_reused(fake):
    status = sources.check("Notes", spec(fake))
    sources.sign_in("Notes", spec(fake), status.challenge, browser(fake))
    sources.sign_out("Notes")
    sources.sign_in("Notes", spec(fake), status.challenge, browser(fake))
    assert len(fake.registered) == 1 and fake.authorize[1]["client_id"] == "client-1"


def test_a_client_id_from_it_is_used_instead_of_registering(fake, isolated):
    isolated[("murmury-connectors", "mcp:Notes-secret")] = "s3cret"
    server = spec(fake, oauth={"clientId": "from-it", "clientSecret": "${keychain:Notes-secret}"})
    sources.sign_in("Notes", server, sources.check("Notes", server).challenge, browser(fake))
    assert fake.registered == [] and fake.authorize[0]["client_id"] == "from-it"
    assert fake.token_calls[0]["client_secret"] == "s3cret"


def test_the_token_goes_with_every_request_and_call_material_arrives(fake):
    server = spec(fake)
    sources.sign_in("Notes", server, sources.check("Notes", server).challenge, browser(fake))
    found = mcp.McpServer("Notes", server).fetch({})
    assert [s.name for s in found] == ["mcp:Notes: Pricing", "mcp:Notes: Support"] or \
        [s.text for s in found if s.text]


def test_a_call_before_signing_in_gets_a_warning_not_a_crash(fake):
    found = mcp.McpServer("Notes", spec(fake)).fetch({})
    assert len(found) == 1 and "sign in" in found[0].warning


def test_an_expired_token_is_refreshed_once_and_the_new_refresh_token_kept(fake, isolated):
    server = spec(fake)
    sources.sign_in("Notes", server, sources.check("Notes", server).challenge, browser(fake))
    account = ("murmury-connectors", "mcp-oauth:Notes")
    kept = json.loads(isolated[account])
    kept["expires_at"] = time.time() - 10
    connectors.save_secret("mcp-oauth", "Notes", json.dumps(kept))

    token = mcp_oauth.access_token("Notes", server["url"])

    assert token == "t-3"
    refresh = fake.token_calls[-1]
    assert refresh["grant_type"] == "refresh_token" and refresh["refresh_token"] == "r-2"
    assert refresh["resource"] == f"{fake.base}/mcp"
    assert json.loads(isolated[account])["refresh_token"] == "r-3"
    assert sources.check("Notes", server).ok


def test_a_refused_refresh_signs_out_but_a_network_problem_does_not(fake, isolated):
    server = spec(fake)
    sources.sign_in("Notes", server, sources.check("Notes", server).challenge, browser(fake))
    kept = json.loads(isolated[("murmury-connectors", "mcp-oauth:Notes")])
    kept["expires_at"] = time.time() - 10

    unreachable = dict(kept, token_endpoint="http://127.0.0.1:9/token")
    connectors.save_secret("mcp-oauth", "Notes", json.dumps(unreachable))
    assert mcp_oauth.access_token("Notes", server["url"]) is None
    assert sources.signed_in("Notes", server)  # still signed in: it tries again next time

    fake.refuse_refresh = True
    connectors.save_secret("mcp-oauth", "Notes", json.dumps(kept))
    assert mcp_oauth.access_token("Notes", server["url"]) is None
    assert not sources.signed_in("Notes", server)


def test_a_sign_in_for_another_address_is_not_used(fake):
    server = spec(fake)
    sources.sign_in("Notes", server, sources.check("Notes", server).challenge, browser(fake))
    assert not sources.signed_in("Notes", {"url": f"{fake.base}/other"})


def test_removing_the_server_forgets_the_sign_in(fake, tmp_path):
    server = spec(fake)
    sources.add({"Notes": server})
    sources.sign_in("Notes", server, sources.check("Notes", server).challenge, browser(fake))
    sources.remove("Notes")
    assert not sources.signed_in("Notes", server)


# --- what must not be accepted --------------------------------------------------------------------------------

def test_an_answer_from_another_sign_in_server_is_refused(fake):
    server = spec(fake)
    lying = browser(fake, lambda query, code: {"code": code, "state": query["state"], "iss": "https://evil.example"})
    with pytest.raises(mcp_oauth.SignInError, match="different sign-in server"):
        sources.sign_in("Notes", server, sources.check("Notes", server).challenge, lying)
    assert not sources.signed_in("Notes", server)


def test_an_answer_with_the_wrong_state_is_ignored(fake):
    server = spec(fake)
    forged = browser(fake, lambda query, code: {"code": code, "state": "not-the-one"})
    cancel = threading.Event()
    threading.Timer(1, cancel.set).start()  # Murmury keeps waiting for the real answer, so the test stops it
    with pytest.raises(mcp_oauth.SignInError, match="cancelled"):
        sources.sign_in("Notes", server, sources.check("Notes", server).challenge, forged, cancel)
    assert fake.token_calls == [] and not sources.signed_in("Notes", server)


def test_a_refused_sign_in_is_said_plainly(fake):
    server = spec(fake)
    refused = browser(fake, lambda query, code: {"error": "access_denied", "error_description": "The user said no",
                                                 "state": query["state"]})
    with pytest.raises(mcp_oauth.SignInError, match="The user said no"):
        sources.sign_in("Notes", server, sources.check("Notes", server).challenge, refused)


def test_a_sign_in_server_without_s256_is_not_used(fake):
    fake.s256 = False
    with pytest.raises(mcp_oauth.SignInError, match="S256"):
        sources.sign_in("Notes", spec(fake), sources.check("Notes", spec(fake)).challenge, browser(fake))


def test_signing_in_can_be_cancelled(fake):
    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    with pytest.raises(mcp_oauth.SignInError, match="cancelled"):
        sources.sign_in("Notes", spec(fake), sources.check("Notes", spec(fake)).challenge,
                        lambda address: None, cancel)


def test_no_registration_and_no_client_id_asks_for_it():
    found = mcp_oauth.Discovery("https://x.example/mcp", "https://x.example", {"token_endpoint": "t"}, [])
    with pytest.raises(mcp_oauth.SignInError, match="client ID from your IT"):
        mcp_oauth.client_for(found, {}, str)


def test_a_pasted_client_secret_goes_to_the_credential_store(isolated, tmp_path):
    sources.add({"Drive": {"url": "https://drive.example/mcp", "oauth": {"clientId": "id", "clientSecret": "abc"}}})
    text = (tmp_path / "mcp.json").read_text()
    assert "abc" not in text and "${keychain:Drive-clientSecret}" in text
    assert isolated[("murmury-connectors", "mcp:Drive-clientSecret")] == "abc"
    sources.remove("Drive")
    assert ("murmury-connectors", "mcp:Drive-clientSecret") not in isolated


# --- the screen -----------------------------------------------------------------------------------------------

@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_a_ready_server_signs_in_then_asks_what_to_look_up(fake, qapp, tmp_path, monkeypatch):
    from copilot.sources_page import SourcesPage

    monkeypatch.setattr(sources, "icon", lambda spec, server_icons=None: None)
    page = SourcesPage(ask=lambda name: "renewal", open_browser=browser(fake))
    page.add_ready("Notes", spec(fake, list_resources=False))

    for _ in range(300):
        qapp.processEvents()
        tools = json.loads((tmp_path / "mcp.json").read_text())["mcpServers"]["Notes"].get("tools")
        status = page.state.get("Notes")
        if tools and status and status.ok:
            break
        time.sleep(0.02)

    assert tools == [{"name": "lookup", "arguments": {"query": "renewal"}, "title": "renewal"}]
    assert status.ok and status.text == "Connected · 1 lookup before each call"
    assert sources.signed_in("Notes", spec(fake)) and "Notes" not in page.setting_up
    from PySide6.QtWidgets import QPushButton
    assert {b.text() for b in page.list.findChildren(QPushButton)} >= {"Sign out", "Change lookup", "Check", "Remove"}
    page.deleteLater()


def test_icons_come_from_the_server_first_and_never_when_the_company_blocks_outside_requests(tmp_path):
    png = base64.b64encode(b"\x89PNG fake").decode()
    assert sources.icon({"command": "x"}, [{"src": f"data:image/png;base64,{png}"}]) == b"\x89PNG fake"
    (tmp_path / "managed.json").write_text(json.dumps({"provider": "ollama"}))  # blocks outside requests
    managed.reset()
    assert sources.icon({"url": "https://example.com/mcp"}) is None


def test_a_server_without_an_icon_gets_its_first_letter(qapp):
    from copilot.sources_page import picture

    drawn = picture("notion", None)
    assert not drawn.isNull() and drawn.width() == 56
    assert not picture("x", b"not an image").isNull()
