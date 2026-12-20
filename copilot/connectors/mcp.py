"""MCP servers as read-only connectors: the company's folders, SharePoint, mail or wiki become call material.

The servers are listed in mcp.json, in the shape other MCP apps use:

  {
    "mcpServers": {
      "handbook": {                                   a server Murmury starts on this computer
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-filesystem", "/Users/me/Handbook"],
        "resources": ["file:///Users/me/Handbook/pricing.md"]
      },
      "wiki": {                                       a server running somewhere else
        "url": "https://mcp.example.com/mcp",
        "headers": {"Authorization": "Bearer ${keychain:wiki-token}"},
        "tools": [{"name": "search", "arguments": {"query": "pricing"}, "title": "Pricing pages"}]
      }
    }
  }

For each server Murmury reads every resource it lists, the resources named in "resources", and the output of the
tools named in "tools", calling a tool only when the server marks it read-only. Each user connects with their
own credentials, so they see in a call what they may already see. ${env:NAME} takes a value from the environment,
${keychain:NAME} from the credential store (service "murmury-connectors", account "mcp:NAME"), so no token sits
in the file.

mcp.json lives in Murmury's settings folder (MURMURY_MCP_CONFIG points to another file). A company's managed
configuration can list the servers instead ("mcp_servers" in managed.json, same shape as "mcpServers"); when it
does and is locked, the user's own file is ignored.
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from ..material import Source
from . import ConfigField, get_secret, register, registered, unregister

MAX_RESOURCES = 50          # per server: a call needs the key documents, not a whole drive
MAX_CHARS = 300_000         # per server, about 75k tokens: the rest is cut, with a warning
_PLACEHOLDER = re.compile(r"\$\{(env|keychain):([A-Za-z0-9_.-]+)\}")


def config_path() -> Path:
    if override := os.environ.get("MURMURY_MCP_CONFIG"):
        return Path(override)
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Murmury" / "mcp.json"
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", Path.home())) / "Murmury" / "mcp.json"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "murmury" / "mcp.json"


def expand(value: str) -> str:
    """Put secrets in place of ${env:NAME} and ${keychain:NAME}. A missing one raises KeyError."""
    def replace(match: re.Match) -> str:
        source, name = match.groups()
        found = os.environ.get(name) if source == "env" else get_secret("mcp", name)
        if not found:
            raise KeyError(f"{source}:{name}")
        return found
    return _PLACEHOLDER.sub(replace, value)


@dataclass
class McpServer:
    """One configured server, as a connector."""

    server: str
    spec: dict
    config_fields: tuple[ConfigField, ...] = field(default=())

    @property
    def id(self) -> str:
        return f"mcp:{self.server}"

    @property
    def name(self) -> str:
        return f"{self.server} (MCP)"

    def transport(self):
        from ..mcp_client import HttpTransport, StdioTransport

        spec = self.spec
        if spec.get("url"):
            from ..mcp_oauth import access_token

            headers = {str(k): expand(str(v)) for k, v in (spec.get("headers") or {}).items()}
            url = expand(str(spec["url"]))
            if not any(k.lower() == "authorization" for k in headers) and (token := access_token(self.server, url)):
                headers["Authorization"] = f"Bearer {token}"  # the person signed in on the Sources page
            return HttpTransport(url, headers)
        if spec.get("command"):
            env = {str(k): expand(str(v)) for k, v in (spec.get("env") or {}).items()}
            return StdioTransport(expand(str(spec["command"])), [expand(str(a)) for a in spec.get("args") or []],
                                  env, spec.get("cwd"))
        raise ValueError("needs a command or a url")

    def fetch(self, config: Mapping[str, str]) -> list[Source]:
        import base64
        import binascii
        import logging
        from ..material import load_bytes, suffix_for_mime
        from ..mcp_client import Client, McpError, NeedsSignIn

        sources: list[Source] = []
        problems: list[str] = []
        unsupported_types: list[str] = []
        used = 0

        def add(title: str, text: str) -> None:
            nonlocal used
            if not text.strip():
                return
            room = MAX_CHARS - used
            if room <= 0:
                problems.append(f"{title} left out: over {MAX_CHARS:,} characters from this server")
                return
            warning = None
            if len(text) > room:
                text, warning = text[:room], f"cut at {MAX_CHARS:,} characters from this server"
            used += len(text)
            sources.append(Source(name=f"{self.server}: {title}", kind="mcp", text=text, warning=warning))

        try:
            transport = self.transport()
        except KeyError as missing:
            return [Source(self.name, "mcp", "", warning=f"missing secret {missing.args[0]}")]
        except (ValueError, McpError) as error:
            return [Source(self.name, "mcp", "", warning=str(error))]
        try:
            with Client(transport, timeout=float(self.spec.get("timeout", 20))) as client:
                wanted = [str(u) for u in self.spec.get("resources") or []]
                listed = [] if self.spec.get("list_resources") is False else client.list_resources()
                seen: set[str] = set()
                limit_noted = False

                def read_item(item: dict) -> bool:
                    nonlocal limit_noted
                    uri = str(item.get("uri") or "")
                    if not uri or uri in seen:
                        return True
                    if len(seen) >= MAX_RESOURCES:
                        if not limit_noted:
                            problems.append(f"only the first {MAX_RESOURCES} resources were read")
                            limit_noted = True
                        return False
                    seen.add(uri)
                    try:
                        title = str(item.get("name") or item.get("title") or uri.rstrip("/").rsplit("/", 1)[-1] or uri)
                        parts = client.read_resource_parts(uri)
                        collected: list[str] = [
                            p["text"] for p in parts if isinstance(p.get("text"), str) and p["text"].strip()
                        ]
                        for part in parts:
                            blob = part.get("blob")
                            if not isinstance(blob, str):
                                continue
                            mime_type = str(part.get("mimeType") or "")
                            if suffix_for_mime(mime_type) is None:
                                unsupported_types.append(mime_type or "unknown")
                                continue
                            try:
                                raw = base64.b64decode(blob, validate=True)
                            except (binascii.Error, ValueError):
                                problems.append(f"{title}: invalid base64 data")
                                continue
                            text, warning = load_bytes(raw, mime_type, title)
                            if warning:
                                problems.append(f"{title}: {warning}")
                            if text.strip():
                                collected.append(text)
                        if collected:
                            add(title, "\n\n".join(collected))
                    except McpError as error:
                        problems.append(f"{uri}: {error}")
                    return True

                for item in [{"uri": u} for u in wanted] + listed:
                    if not read_item(item):
                        break
                tools = None
                for call in self.spec.get("tools") or []:
                    call = {"name": call} if isinstance(call, str) else call
                    name = str(call.get("name", ""))
                    try:
                        tools = client.list_tools() if tools is None else tools
                        text, links = client.call_read_only_tool_result(name, call.get("arguments") or {}, tools)
                        add(str(call.get("title") or name), text)
                        if "resources" in client.capabilities:
                            for link in links:
                                if not read_item(link):
                                    break
                    except McpError as error:
                        problems.append(str(error))
        except NeedsSignIn:
            return sources + [Source(self.name, "mcp", "", warning="sign in first, on the Sources page")]
        except McpError as error:
            return sources + [Source(self.name, "mcp", "", warning=str(error))]
        if unsupported_types:
            n = len(unsupported_types)
            types = ", ".join(dict.fromkeys(unsupported_types))
            problems.append(f"left out {n} {'part' if n == 1 else 'parts'} of unsupported type {types}")
        if problems:
            more = f"; and {len(problems) - 2} more" if len(problems) > 2 else ""
            sources.append(Source(self.name, "mcp", "", warning="; ".join(problems[:2]) + more))
        return sources


def configured() -> tuple[dict[str, dict], str | None]:
    """The servers to read before a call, and a problem with the configuration if there is one."""
    from .. import managed

    company = managed.load()
    if company and company.error:  # a broken company file: read nothing, the call stops anyway
        return {}, None
    servers: dict[str, dict] = {}
    if company and company.mcp_servers is not None:
        servers.update(company.mcp_servers)
        if company.locked:
            return servers, None
    path = config_path()
    if not path.exists():
        return servers, None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        found = data.get("mcpServers", {}) if isinstance(data, dict) else None
        if not isinstance(found, dict) or not all(isinstance(v, dict) for v in found.values()):
            raise ValueError('needs {"mcpServers": {"name": {...}}}')
    except (OSError, ValueError) as error:
        return servers, f"{path.name}: {error}"
    for name, spec in found.items():
        servers.setdefault(str(name), spec)  # the company's server of the same name wins
    return servers, None


class _ConfigProblem:
    """Reports a broken mcp.json as a warning when the call starts."""

    id = "mcp:config"
    name = "MCP servers"
    config_fields: tuple[ConfigField, ...] = ()

    def __init__(self, problem: str):
        self.problem = problem

    def fetch(self, config: Mapping[str, str]) -> list[Source]:
        return [Source(self.name, "mcp", "", warning=self.problem)]


def register_configured() -> int:
    """Register one connector per configured server, replacing the ones from an earlier call. How many."""
    for connector in registered():
        if connector.id.startswith("mcp:"):
            unregister(connector.id)
    servers, problem = configured()
    if problem:
        register(_ConfigProblem(problem))
    for name, spec in servers.items():
        register(McpServer(name, spec))
    return len(servers)
