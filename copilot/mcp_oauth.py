"""Signing in to an MCP server that needs it (Notion, Microsoft 365, Google Workspace...), standard library only.

This follows the MCP authorization spec, the way other MCP apps do it:

1. The server answers 401. Its protected resource metadata (RFC 9728) names the sign-in server.
2. The sign-in server's metadata (RFC 8414, or OpenID discovery) gives its addresses.
3. Murmury uses the client ID the configuration gives ("oauth": {"clientId": ...}, usually set by IT for
   Microsoft or Google), or registers itself (dynamic client registration) and remembers that registration.
4. The browser opens the sign-in page. The person signs in there, never in Murmury, and the answer comes back to
   a one-time address on this computer (http://127.0.0.1:PORT/callback). PKCE (S256) and a random state make sure
   the answer is the one Murmury asked for.
5. The tokens go to the credential store, never to a file, and are refreshed when they expire.

Each person signs in with their own account, so Murmury sees only what that person may already see.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer

from .connectors import get_secret, save_secret

TOKENS = "mcp-oauth"            # credential store: account "mcp-oauth:<server name>", the tokens as JSON
CLIENTS = "mcp-oauth-client"    # account "mcp-oauth-client:<issuer>", a registration Murmury made itself
SIGN_IN_MINUTES = 5
_locks: dict[str, threading.Lock] = {}
_locks_lock = threading.Lock()


class SignInError(RuntimeError):
    """Signing in could not finish: said in words the person can act on. refused: the server said no (not a
    network problem), so a stored sign-in is no longer good."""

    def __init__(self, message: str, refused: bool = False):
        super().__init__(message)
        self.refused = refused


@dataclass
class Discovery:
    resource: str           # the server's address, sent as "resource" (RFC 8707)
    issuer: str
    metadata: dict          # the sign-in server's metadata
    scopes: list[str]


# --- small HTTP helpers ------------------------------------------------------------------------------------------

def _get_json(url: str, timeout: float = 10) -> dict | None:
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "Murmury"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read() or b"null")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _post(url: str, fields: dict | None = None, body: dict | None = None, timeout: float = 20) -> dict:
    data = json.dumps(body).encode() if body is not None else urllib.parse.urlencode(fields or {}).encode()
    kind = "application/json" if body is not None else "application/x-www-form-urlencoded"
    request = urllib.request.Request(url, data=data, method="POST", headers={
        "Content-Type": kind, "Accept": "application/json", "User-Agent": "Murmury"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            answer = json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error:
        try:
            answer = json.loads(error.read() or b"{}")
        except ValueError:
            answer = {}
        raise SignInError(answer.get("error_description") or answer.get("error") or f"HTTP {error.code}",
                          refused=400 <= error.code < 500) from error
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        raise SignInError(f"could not reach the sign-in server ({getattr(error, 'reason', error)})") from error
    if not isinstance(answer, dict):
        raise SignInError("the sign-in server gave an answer Murmury could not read")
    return answer


def _challenge_value(challenge: str, key: str) -> str | None:
    match = re.search(rf'{key}="([^"]*)"', challenge) or re.search(rf"{key}=([^\s,]+)", challenge)
    return match.group(1) if match else None


# --- discovery ---------------------------------------------------------------------------------------------------

def _well_known(base: str, name: str) -> list[str]:
    """The addresses to try for a well-known document, with the path inserted (RFC 8414, RFC 9728)."""
    url = urllib.parse.urlsplit(base)
    origin, path = f"{url.scheme}://{url.netloc}", url.path.rstrip("/")
    return [f"{origin}/.well-known/{name}{path}", f"{origin}/.well-known/{name}"] if path else \
        [f"{origin}/.well-known/{name}"]


def server_metadata(issuer: str) -> dict:
    url = urllib.parse.urlsplit(issuer)
    origin, path = f"{url.scheme}://{url.netloc}", url.path.rstrip("/")
    tries = ([f"{origin}/.well-known/oauth-authorization-server{path}", f"{origin}/.well-known/openid-configuration{path}",
              f"{origin}{path}/.well-known/openid-configuration"] if path else
             [f"{origin}/.well-known/oauth-authorization-server", f"{origin}/.well-known/openid-configuration"])
    for address in tries:
        if (found := _get_json(address)) and found.get("authorization_endpoint") and found.get("token_endpoint"):
            return found
    raise SignInError("the server does not say where to sign in")


def discover(url: str, challenge: str = "", oauth: dict | None = None) -> Discovery:
    """Where and how to sign in to the MCP server at url. challenge is the WWW-Authenticate of its 401."""
    oauth = oauth or {}
    resource_meta = None
    if pointer := _challenge_value(challenge, "resource_metadata"):
        resource_meta = _get_json(pointer)
    if resource_meta is None:
        for address in _well_known(url, "oauth-protected-resource"):
            if resource_meta := _get_json(address):
                break
    servers = (resource_meta or {}).get("authorization_servers") or []
    issuer = str(oauth.get("issuer") or (servers[0] if servers else ""))
    if not issuer:  # an older server: the sign-in server sits at the MCP server's own address
        parts = urllib.parse.urlsplit(url)
        issuer = f"{parts.scheme}://{parts.netloc}"
    metadata = server_metadata(issuer)
    if "S256" not in (metadata.get("code_challenge_methods_supported") or ["S256"]):
        raise SignInError("the sign-in server does not support PKCE with S256, so Murmury does not use it")
    if oauth.get("scopes"):
        scopes = [str(s) for s in oauth["scopes"]]
    elif scope := _challenge_value(challenge, "scope"):
        scopes = scope.split()
    else:
        scopes = [str(s) for s in (resource_meta or {}).get("scopes_supported") or []]
    if "offline_access" in (metadata.get("scopes_supported") or []) and "offline_access" not in scopes:
        scopes.append("offline_access")
    resource = str((resource_meta or {}).get("resource") or url)
    return Discovery(resource=resource, issuer=str(metadata.get("issuer") or issuer), metadata=metadata,
                     scopes=scopes)


# --- the client Murmury signs in as ------------------------------------------------------------------------------

def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def client_for(found: Discovery, oauth: dict, expand: Callable[[str], str]) -> dict:
    """client_id, client_secret (or None) and the callback port: from the configuration, or registered once."""
    if oauth.get("clientId"):
        secret = expand(str(oauth["clientSecret"])) if oauth.get("clientSecret") else None
        return {"client_id": str(oauth["clientId"]), "client_secret": secret,
                "port": int(oauth.get("callbackPort") or _free_port())}
    if saved := get_secret(CLIENTS, found.issuer):
        try:
            return json.loads(saved)
        except ValueError:
            pass
    endpoint = found.metadata.get("registration_endpoint")
    if not endpoint:
        raise SignInError("this server needs a client ID from your IT: add \"oauth\": {\"clientId\": ...} to it")
    port = int(oauth.get("callbackPort") or _free_port())
    answer = _post(str(endpoint), body={
        "client_name": "Murmury", "redirect_uris": [f"http://127.0.0.1:{port}/callback"],
        "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
        "token_endpoint_auth_method": "none"})
    if not answer.get("client_id"):
        raise SignInError("the sign-in server did not register Murmury")
    client = {"client_id": answer["client_id"], "client_secret": answer.get("client_secret"), "port": port}
    save_secret(CLIENTS, found.issuer, json.dumps(client))  # registering again would orphan earlier sign-ins
    return client


# --- signing in --------------------------------------------------------------------------------------------------

_DONE_PAGE = (b"<!doctype html><meta charset=utf-8><title>Murmury</title><body style='font:15px system-ui;"
              b"margin:15vh auto;max-width:28em;text-align:center'><h2>%s</h2><p>%s</p>")


def _wait_for_code(port: int, state: str, open_url: Callable[[], object], minutes: float,
                   cancel: threading.Event | None = None) -> dict:
    """Serve http://127.0.0.1:port/callback once and return its query: the browser lands there after sign-in."""
    got: dict = {}

    class Callback(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urllib.parse.urlsplit(self.path)
            query = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
            if url.path != "/callback" or query.get("state") != state:
                self.send_response(404)
                self.end_headers()
                return
            got.update(query)
            ok = "code" in query
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(_DONE_PAGE % ((b"Signed in", b"You can close this tab and go back to Murmury.") if ok
                                           else (b"Not signed in", b"Go back to Murmury and try again.")))

        def log_message(self, *args):  # nothing about the sign-in goes to the console
            pass

    try:
        server = HTTPServer(("127.0.0.1", port), Callback)
    except OSError as error:
        raise SignInError(f"port {port} on this computer is busy; try again") from error
    server.timeout = 0.5
    try:
        open_url()
        deadline = time.monotonic() + minutes * 60
        while not got and time.monotonic() < deadline and not (cancel and cancel.is_set()):
            server.handle_request()
    finally:
        server.server_close()
    if cancel and cancel.is_set() and not got:
        raise SignInError("sign-in was cancelled")
    if not got:
        raise SignInError("no answer from the browser in time; try again")
    return got


def sign_in(name: str, url: str, challenge: str = "", oauth: dict | None = None,
            expand: Callable[[str], str] = str, open_browser: Callable[[str], object] = webbrowser.open,
            minutes: float = SIGN_IN_MINUTES, cancel: threading.Event | None = None) -> None:
    """Open the browser to sign in to the server, wait for the answer, keep the tokens. Raises SignInError."""
    oauth = oauth or {}
    found = discover(url, challenge, oauth)
    client = client_for(found, oauth, expand)
    verifier = secrets.token_urlsafe(48)
    challenge_s256 = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(24)
    redirect = f"http://127.0.0.1:{client['port']}/callback"
    query = {"response_type": "code", "client_id": client["client_id"], "redirect_uri": redirect,
             "code_challenge": challenge_s256, "code_challenge_method": "S256", "state": state,
             "resource": found.resource}
    if found.scopes:
        query["scope"] = " ".join(found.scopes)
    address = found.metadata["authorization_endpoint"] + ("&" if "?" in found.metadata["authorization_endpoint"]
                                                           else "?") + urllib.parse.urlencode(query)
    answer = _wait_for_code(client["port"], state, lambda: open_browser(address), minutes, cancel)
    if "code" not in answer:
        raise SignInError(answer.get("error_description") or answer.get("error") or "sign-in was cancelled")
    if answer.get("iss") and answer["iss"] != found.issuer:  # RFC 9207: the answer came from the expected server
        raise SignInError("the answer came from a different sign-in server, so Murmury did not use it")
    fields = {"grant_type": "authorization_code", "code": answer["code"], "redirect_uri": redirect,
              "client_id": client["client_id"], "code_verifier": verifier, "resource": found.resource}
    if client.get("client_secret"):
        fields["client_secret"] = client["client_secret"]
    tokens = _post(found.metadata["token_endpoint"], fields)
    _keep(name, url, found, client, tokens)


def _keep(name: str, url: str, found: Discovery, client: dict, tokens: dict, old: dict | None = None) -> None:
    if not tokens.get("access_token"):
        raise SignInError("the sign-in server gave no access token")
    kept = {"url": url, "resource": found.resource, "token_endpoint": found.metadata["token_endpoint"],
            "client_id": client["client_id"], "client_secret": client.get("client_secret"),
            "access_token": tokens["access_token"],
            "refresh_token": tokens.get("refresh_token") or (old or {}).get("refresh_token"),
            "expires_at": time.time() + float(tokens["expires_in"]) if tokens.get("expires_in") else None}
    save_secret(TOKENS, name, json.dumps(kept))


def _lock(name: str) -> threading.Lock:
    with _locks_lock:
        return _locks.setdefault(name, threading.Lock())


def stored(name: str, url: str) -> dict | None:
    raw = get_secret(TOKENS, name)
    try:
        kept = json.loads(raw) if raw else None
    except ValueError:
        return None
    return kept if isinstance(kept, dict) and kept.get("url") == url else None


def signed_in(name: str, url: str) -> bool:
    return stored(name, url) is not None


def access_token(name: str, url: str) -> str | None:
    """A valid access token for the server, refreshed if it is about to expire; None when not signed in."""
    with _lock(name):  # one refresh at a time: refresh tokens rotate, and replaying an old one can end the grant
        kept = stored(name, url)
        if not kept:
            return None
        if not kept.get("expires_at") or kept["expires_at"] - 60 > time.time():
            return kept["access_token"]
        if not kept.get("refresh_token"):
            sign_out(name)
            return None
        fields = {"grant_type": "refresh_token", "refresh_token": kept["refresh_token"],
                  "client_id": kept["client_id"], "resource": kept["resource"]}
        if kept.get("client_secret"):
            fields["client_secret"] = kept["client_secret"]
        try:
            tokens = _post(kept["token_endpoint"], fields)
        except SignInError as error:
            if error.refused:  # revoked or expired for good: the person signs in again
                sign_out(name)
            return None
        found = Discovery(kept["resource"], "", {"token_endpoint": kept["token_endpoint"]}, [])
        _keep(name, url, found, kept, tokens, old=kept)
        return tokens["access_token"]


def sign_out(name: str) -> None:
    save_secret(TOKENS, name, None)
