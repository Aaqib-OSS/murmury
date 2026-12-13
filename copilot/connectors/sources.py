"""The MCP document servers as the Sources page shows them (#201): list, add, check, remove.

The servers live where they always have: the person's mcp.json, and "mcp_servers" in the company's managed.json
(see mcp.py). This module only reads and edits the person's own file. A token pasted with a server never stays in
the file: it moves to the credential store and the file gets ${keychain:NAME} in its place.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

from . import save_secret
from .mcp import _PLACEHOLDER, McpServer, config_path

NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,39}$")


@dataclass
class Entry:
    """One server on the Sources page."""

    name: str
    spec: dict
    company: bool                # from managed.json: shown, never edited here
    ignored: bool = False        # the person's own server, unused because the company's list is locked

    @property
    def where(self) -> str:
        """Where the server runs, for the second line of its row. Never a secret."""
        topics = [str(next(iter((c.get("arguments") or {}).values()), None) or c.get("name"))
                  for c in self.spec.get("tools") or [] if isinstance(c, dict)]
        looks = f" · looks up: {', '.join(topics)}"[:90] if topics else ""
        if self.spec.get("url"):
            url = urlparse(str(self.spec["url"]))
            return (url.netloc or str(self.spec["url"])[:60]) + looks
        if self.spec.get("command"):
            return "Runs on this computer: " + " ".join([str(self.spec["command"])] +
                                                         [str(a) for a in self.spec.get("args") or []])[:80]
        return "No address or command"


@dataclass
class Status:
    ok: bool
    text: str
    sign_in: bool = False                            # the server needs the person to sign in first
    challenge: str = ""                              # its WWW-Authenticate, where sign-in starts
    icons: list = field(default_factory=list)        # the icons the server gives for itself (MCP serverInfo)
    search: list = field(default_factory=list)       # (tool, argument) pairs Murmury can use as a lookup


def _read_file() -> dict:
    path = config_path()
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or not isinstance(data.get("mcpServers", {}), dict):
        raise ValueError('needs {"mcpServers": {"name": {...}}}')  # noqa: TRY004 (a bad file, shown to the person)
    return data


def _write_file(data: dict) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)  # all or nothing: a crash never leaves half a file


def entries() -> tuple[list[Entry], str | None, bool]:
    """The servers to show, a problem to show above them if any, and whether the person can add their own."""
    from .. import managed

    company = managed.load()
    if company and company.error:
        return [], f"Your organization's settings could not be read: {company.error}", False
    found: list[Entry] = []
    locked = bool(company and company.mcp_servers is not None and company.locked)
    if company and company.mcp_servers is not None:
        found += [Entry(str(n), s, company=True) for n, s in company.mcp_servers.items()]
    try:
        own = _read_file().get("mcpServers", {})
    except (OSError, ValueError) as error:
        return found, f"{config_path().name} could not be read: {error}", False
    names = {e.name for e in found}
    for name, spec in own.items():
        if isinstance(spec, dict):
            found.append(Entry(str(name), spec, company=False, ignored=locked or str(name) in names))
    return found, None, not locked


def parse(text: str, name: str = "") -> dict[str, dict]:
    """What the person pasted, as {name: spec}: an address, one server's JSON, or several in the mcp.json shape."""
    text = text.strip()
    if not text:
        raise ValueError("Paste an address or the server's settings")
    if text.startswith(("http://", "https://")) and " " not in text:
        url = urlparse(text)
        if url.scheme == "http" and url.hostname not in ("localhost", "127.0.0.1", "::1"):
            raise ValueError("Use https for a server on another computer")
        return {name.strip() or (url.hostname or "server").split(".")[0]: {"url": text}}
    try:
        data = json.loads(text)
    except ValueError:
        raise ValueError("Not an address (https://…) or JSON") from None
    if not isinstance(data, dict):
        raise ValueError("The JSON needs to be an object")  # noqa: TRY004 (shown to the person)
    if isinstance(data.get("mcpServers"), dict):
        data = data["mcpServers"]
    if "url" in data or "command" in data:
        if not name.strip():
            raise ValueError("Give this server a name")
        data = {name.strip(): data}
    servers = {str(k).strip(): v for k, v in data.items()}
    if not servers or not all(isinstance(v, dict) and (v.get("url") or v.get("command")) for v in servers.values()):
        raise ValueError("Each server needs a url or a command")
    return servers


def runs_programs(servers: dict[str, dict]) -> list[str]:
    """The commands these servers would start on this computer: the person confirms them before adding."""
    return [" ".join([str(s["command"])] + [str(a) for a in s.get("args") or []])
            for s in servers.values() if s.get("command") and not s.get("url")]


def _move_secrets(name: str, spec: dict) -> dict:
    """Header and environment values go to the credential store; the file keeps ${keychain:NAME}."""
    spec = json.loads(json.dumps(spec))
    oauth = spec.get("oauth")
    if isinstance(oauth, dict) and oauth.get("clientSecret") and not _PLACEHOLDER.fullmatch(str(oauth["clientSecret"])):
        secret = re.sub(r"[^A-Za-z0-9_.-]", "-", f"{name}-clientSecret")[:60]
        save_secret("mcp", secret, str(oauth["clientSecret"]))
        oauth["clientSecret"] = f"${{keychain:{secret}}}"
    for part in ("headers", "env"):
        values = spec.get(part)
        if not isinstance(values, dict):
            continue
        for key, value in values.items():
            value = str(value)
            if not value or _PLACEHOLDER.fullmatch(value) or (part == "headers" and key.lower() in
                                                                ("accept", "content-type", "user-agent")):
                continue
            secret = re.sub(r"[^A-Za-z0-9_.-]", "-", f"{name}-{key}")[:60]
            save_secret("mcp", secret, value)
            values[key] = f"${{keychain:{secret}}}"
    return spec


def add(servers: dict[str, dict]) -> list[str]:
    """Save the servers in the person's mcp.json; their names. A name already used is refused, not replaced."""
    shown, problem, can_add = entries()
    if problem:
        raise ValueError(problem)
    if not can_add:
        raise ValueError("Your organization fixes the list of servers")
    taken = {e.name.lower() for e in shown}
    for name in servers:
        if not NAME.match(name):
            raise ValueError(f"“{name[:40]}” can't be a name: letters, numbers, spaces, - and _ only")
        if name.lower() in taken:
            raise ValueError(f"There is already a server called “{name}”")
    data = _read_file()
    own = data.setdefault("mcpServers", {})
    for name, spec in servers.items():
        own[name] = _move_secrets(name, spec)
    _write_file(data)
    return list(servers)


def remove(name: str) -> None:
    """Take one of the person's own servers out of mcp.json, and its secrets out of the credential store."""
    data = _read_file()
    spec = data.get("mcpServers", {}).pop(name, None)
    if spec is None:
        raise ValueError(f"No server of yours is called “{name}”")
    _write_file(data)
    sign_out(name)
    for value in [*(spec.get("headers") or {}).values(), *(spec.get("env") or {}).values(),
                  (spec.get("oauth") or {}).get("clientSecret", "")]:
        match = _PLACEHOLDER.fullmatch(str(value))
        if match and match.group(1) == "keychain" and match.group(2).startswith(
                re.sub(r"[^A-Za-z0-9_.-]", "-", name) + "-"):
            save_secret("mcp", match.group(2), None)


def check(name: str, spec: dict, timeout: float = 10) -> Status:
    """Connect to the server and count what Murmury can read from it. Runs the server's program if it has one."""
    from ..mcp_client import Client, McpError, NeedsSignIn

    try:
        transport = McpServer(name, spec).transport()
    except KeyError as missing:
        return Status(False, f"Missing secret {missing.args[0]}")
    except (ValueError, McpError) as error:
        return Status(False, str(error)[:120])
    try:
        with Client(transport, timeout=min(float(spec.get("timeout", timeout)), timeout)) as client:
            listed = [] if spec.get("list_resources") is False else client.list_resources()
            resources = {str(r.get("uri")) for r in listed} | {str(u) for u in spec.get("resources") or []}
            tools = client.list_tools()
            icons = [i for i in (client.server.get("icons") or []) if isinstance(i, dict)]
    except KeyError as missing:  # a secret went missing while connecting
        return Status(False, f"Missing secret {missing.args[0]}")
    except NeedsSignIn as needs:
        return Status(False, "Sign in to connect", sign_in=True, challenge=needs.challenge)
    except (McpError, OSError) as error:
        return Status(False, str(error)[:120] or "Could not connect")
    read_only = {t.get("name") for t in tools if (t.get("annotations") or {}).get("readOnlyHint") is True}
    search = search_tools(tools)
    searches = [c if isinstance(c, dict) else {"name": c} for c in spec.get("tools") or []]
    missing = [str(c.get("name")) for c in searches if c.get("name") not in read_only]
    if missing:
        return Status(False, f"The server has no read-only tool called {missing[0]}", icons=icons, search=search)
    parts = []
    if resources or not searches:
        parts.append(f"{len(resources)} document{'s' * (len(resources) != 1)}")
    if searches:
        parts.append(f"{len(searches)} lookup{'s' * (len(searches) != 1)} before each call")
    if not resources and not searches:
        if search:
            return Status(False, "Connected · choose what to look up before each call", icons=icons, search=search)
        return Status(False, "Connected, but it lists no documents and no read-only search, so Murmury reads "
                      "nothing", icons=icons)
    return Status(True, "Connected · " + ", ".join(parts), icons=icons, search=search)


TOPIC_ARGUMENTS = ("query", "q", "question", "search", "search_query", "keywords", "text", "prompt")


def search_tools(tools: list[dict]) -> list[tuple[str, str]]:
    """The read-only tools that take a few words to search for: (tool name, the argument for the words).
    Search tools come first. Murmury never calls a tool the server does not mark read-only."""
    found = []
    for tool in tools:
        if (tool.get("annotations") or {}).get("readOnlyHint") is not True:
            continue
        schema = tool.get("inputSchema") or {}
        properties = schema.get("properties") or {}
        required = [str(r) for r in schema.get("required") or []]
        arg = next((a for a in TOPIC_ARGUMENTS if (properties.get(a) or {}).get("type") == "string"), None)
        if arg and all(r == arg for r in required):
            name = str(tool.get("name") or "")
            found.append((0 if "search" in name.lower() else 1, name, arg))
    return [(name, arg) for _, name, arg in sorted(found)]


def sign_in(name: str, spec: dict, challenge: str = "", open_browser=None, cancel=None) -> None:
    """Sign the person in to the server in their browser (see mcp_oauth.py). Raises SignInError."""
    import webbrowser

    from .. import mcp_oauth
    from .mcp import expand

    mcp_oauth.sign_in(name, expand(str(spec["url"])), challenge, spec.get("oauth") or {}, expand,
                      open_browser or webbrowser.open, cancel=cancel)


def signed_in(name: str, spec: dict) -> bool:
    from .. import mcp_oauth
    from .mcp import expand

    try:
        return bool(spec.get("url")) and mcp_oauth.signed_in(name, expand(str(spec["url"])))
    except KeyError:
        return False


def sign_out(name: str) -> None:
    from .. import mcp_oauth

    mcp_oauth.sign_out(name)


def lookup(server: str, tool: str, topic: str, argument: str = "query") -> dict:
    """A read-only tool call made before each call, as mcp.json writes it: the server searched for a topic."""
    topic = " ".join(topic.split())[:120]
    if not topic:
        raise ValueError("Say what to look up")
    return {"name": tool, "arguments": {argument: topic}, "title": topic}


def set_lookups(name: str, calls: list[dict]) -> None:
    """Replace what Murmury looks up on one of the person's own servers before each call."""
    data = _read_file()
    spec = data.get("mcpServers", {}).get(name)
    if not isinstance(spec, dict):
        raise ValueError(f"No server of yours is called “{name}”")
    spec["tools"] = calls
    _write_file(data)


# --- icons -------------------------------------------------------------------------------------------------------

ICON_BYTES = 256_000
_icon_cache: dict[str, bytes | None] = {}
_IMAGE_STARTS = (b"\x89PNG", b"\x00\x00\x01\x00", b"GIF8", b"\xff\xd8", b"RIFF", b"<svg", b"<?xml")


def _base_domain(host: str) -> str:
    return ".".join(host.split(".")[-2:])


def _download(url: str) -> bytes | None:
    """An image at url, or None. Kept in memory for this run only."""
    import urllib.request

    if url in _icon_cache:
        return _icon_cache[url]
    found = None
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "Murmury", "Accept": "image/*"})
        with urllib.request.urlopen(request, timeout=5) as response:
            data = response.read(ICON_BYTES + 1)
        if len(data) <= ICON_BYTES and data.lstrip().startswith(_IMAGE_STARTS):
            found = data
    except Exception:  # noqa: BLE001 (an icon is decoration: any failure means no icon)
        found = None
    _icon_cache[url] = found
    return found


def icon(spec: dict, server_icons: list | None = None) -> bytes | None:
    """The picture for a server's row: the icon the server gives for itself, else its website's favicon, else
    None (the screen draws its first letter). Uses the network: call it from a worker thread. Nothing is fetched
    when the company's settings block requests outside the configured servers."""
    import base64

    from .. import managed

    host = urlparse(str(spec.get("url") or "")).hostname or ""
    for item in server_icons or []:
        src = str(item.get("src") or "")
        if src.startswith("data:image/") and ";base64," in src:
            try:
                data = base64.b64decode(src.split(",", 1)[1], validate=False)
            except ValueError:
                continue
            if len(data) <= ICON_BYTES:
                return data
    if not managed.outside_requests_allowed():
        return None
    if str(spec.get("icon") or "").startswith("https://"):  # "icon": an image or a website, in mcp.json
        chosen = str(spec["icon"])
        for url in [chosen, *_declared_icons(chosen), f"https://{urlparse(chosen).hostname}/favicon.ico"]:
            if data := _download(url):
                return data
    for item in server_icons or []:
        src = urlparse(str(item.get("src") or ""))
        if (src.scheme == "https" and host and _base_domain(src.hostname or "") == _base_domain(host)
                and (data := _download(src.geturl()))):
            return data
    if not host or urlparse(str(spec["url"])).scheme != "https":
        return None
    base = _base_domain(host)
    for url in dict.fromkeys([f"https://{host}/favicon.ico", f"https://www.{base}/favicon.ico",
                              f"https://{base}/favicon.ico"]):
        if data := _download(url):
            return data
    for page in dict.fromkeys([f"https://www.{base}/", f"https://{host}/"]):
        for url in _declared_icons(page):
            if data := _download(url):
                return data
    return None


def _declared_icons(page: str) -> list[str]:
    """The icons a website's home page declares (<link rel="apple-touch-icon"> first, then rel="icon")."""
    import urllib.request
    from urllib.parse import urljoin

    try:
        request = urllib.request.Request(page, headers={"User-Agent": "Murmury", "Accept": "text/html"})
        with urllib.request.urlopen(request, timeout=5) as response:
            html = response.read(400_000).decode("utf-8", "replace")
    except Exception:  # noqa: BLE001 (an icon is decoration)
        return []
    found: list[tuple[int, str]] = []
    for tag in re.findall(r"<link\b[^>]*>", html, re.IGNORECASE):
        rel = re.search(r'rel=["\']([^"\']+)["\']', tag, re.IGNORECASE)
        href = re.search(r'href=["\']([^"\']+)["\']', tag, re.IGNORECASE)
        if rel and href and "icon" in rel.group(1).lower():
            found.append((0 if "apple" in rel.group(1).lower() else 1, urljoin(page, href.group(1))))
    return [url for _, url in sorted(found) if url.startswith("https://")][:4]
