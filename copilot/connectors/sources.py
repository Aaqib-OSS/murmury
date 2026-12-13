"""The MCP document servers as the Sources page shows them (#201): list, add, check, remove.

The servers live where they always have: the person's mcp.json, and "mcp_servers" in the company's managed.json
(see mcp.py). This module only reads and edits the person's own file. A token pasted with a server never stays in
the file: it moves to the credential store and the file gets ${keychain:NAME} in its place.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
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
        topics = [str((c.get("arguments") or {}).get("query") or c.get("name")) for c in self.spec.get("tools") or []
                  if isinstance(c, dict)]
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
    for part in ("headers", "env"):
        for value in (spec.get(part) or {}).values():
            match = _PLACEHOLDER.fullmatch(str(value))
            if match and match.group(1) == "keychain" and match.group(2).startswith(
                    re.sub(r"[^A-Za-z0-9_.-]", "-", name) + "-"):
                save_secret("mcp", match.group(2), None)


def check(name: str, spec: dict, timeout: float = 10) -> Status:
    """Connect to the server and count what Murmury can read from it. Runs the server's program if it has one."""
    from ..mcp_client import Client, McpError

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
    except (McpError, OSError) as error:
        return Status(False, str(error)[:120] or "Could not connect")
    read_only = {t.get("name") for t in tools if (t.get("annotations") or {}).get("readOnlyHint") is True}
    searches = [c if isinstance(c, dict) else {"name": c} for c in spec.get("tools") or []]
    missing = [str(c.get("name")) for c in searches if c.get("name") not in read_only]
    if missing:
        return Status(False, f"The server has no read-only tool called {missing[0]}")
    parts = []
    if resources or not searches:
        parts.append(f"{len(resources)} document{'s' * (len(resources) != 1)}")
    if searches:
        parts.append(f"{len(searches)} lookup{'s' * (len(searches) != 1)} before each call")
    if not resources and not searches:
        return Status(False, "Connected, but it lists no documents and no lookup is set, so Murmury reads nothing")
    return Status(True, "Connected · " + ", ".join(parts))


def lookup(server: str, tool: str, topic: str) -> dict:
    """A read-only tool call made before each call, as mcp.json writes it: the server searched for a topic."""
    topic = " ".join(topic.split())[:120]
    if not topic:
        raise ValueError("Say what to look up")
    return {"name": tool, "arguments": {"query": topic}, "title": topic}
