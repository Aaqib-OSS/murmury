"""Settings a company's IT department fixes for everyone: the managed configuration.

IT puts one JSON file on each computer (with their usual tools: MDM, Intune, Group Policy, a script):

  macOS    /Library/Application Support/Murmury/managed.json
  Windows  %ProgramData%\\Murmury\\managed.json
  Linux    /etc/murmury/managed.json

MURMURY_MANAGED_CONFIG points to another file (tests, trials). Without a file nothing changes.

  {
    "provider": "custom",                          the AI service everyone uses
    "address": "https://llm.example.internal/v1",  the company's OpenAI-compatible server
    "model": "qwen3-32b",                          optional: the model to preselect
    "allowed_providers": ["custom"],               optional: the services people may pick (default: provider only)
    "ca_bundle": "/path/to/company-ca.pem",        optional: the company's certificate authority, for https
    "locked": true,                                optional (default true): people cannot change service or address
    "block_outside_requests": true,                optional (default true): no request to murmury.pages.dev
    "mcp_servers": {"handbook": {"url": "..."}}    optional: the MCP servers to read (see connectors/mcp.py)
    "mcp_server": {"enabled": false}               optional: other apps may not connect to Murmury; or
                                                   {"tools": ["call_status"]}, the tools they may use (mcp_server.py)
  }

A file that exists but cannot be read fails closed: no service is allowed and the setup screen says why,
so a typo never sends a company's documents to a cloud service by accident.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

KEYS = {"provider", "address", "model", "allowed_providers", "ca_bundle", "locked", "block_outside_requests",
        "mcp_servers", "mcp_server"}


@dataclass(frozen=True)
class Managed:
    path: str
    provider: str | None = None
    address: str = ""
    model: str = ""
    allowed: tuple[str, ...] = ()
    ca_bundle: str = ""
    locked: bool = True
    block_outside_requests: bool = True
    mcp_servers: dict | None = None  # None: the company lists none, people may add their own
    mcp_server: dict | None = None  # None: people decide whether other apps may connect to Murmury
    error: str = ""  # set when the file exists but is not valid: then nothing is allowed
    unknown: tuple[str, ...] = field(default=())  # keys we did not recognise, reported but not fatal

    def allows(self, provider_id: str) -> bool:
        return not self.error and provider_id in self.allowed


def default_path() -> Path:
    if override := os.environ.get("MURMURY_MANAGED_CONFIG"):
        return Path(override)
    if sys.platform == "darwin":
        return Path("/Library/Application Support/Murmury/managed.json")
    if sys.platform == "win32":
        return Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Murmury" / "managed.json"
    return Path("/etc/murmury/managed.json")


def _read(path: Path) -> Managed | None:
    if not path.exists():
        return None
    from . import providers  # here, not at import time: providers asks this module first

    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError("the file must hold one JSON object")
        provider = data.get("provider")
        if provider not in providers.BY_ID:
            raise ValueError(f"unknown provider {provider!r}: use one of {', '.join(providers.BY_ID)}")
        allowed = data.get("allowed_providers", [provider])
        if not isinstance(allowed, list) or not all(a in providers.BY_ID for a in allowed):
            raise ValueError("allowed_providers must be a list of provider ids")
        if provider not in allowed:
            allowed = [provider, *allowed]
        address = str(data.get("address") or "").strip()
        if address:
            address = providers.normalize_address(address, "")
        elif providers.BY_ID[provider].base_url == "":
            raise ValueError(f"provider {provider!r} needs an address")
        ca_bundle = str(data.get("ca_bundle") or "").strip()
        if ca_bundle and not Path(ca_bundle).is_file():
            raise ValueError(f"ca_bundle not found: {ca_bundle}")
        servers = data.get("mcp_servers")
        if servers is not None and (not isinstance(servers, dict)
                                    or not all(isinstance(v, dict) for v in servers.values())):
            raise ValueError('mcp_servers must look like {"name": {"command": ...} or {"url": ...}}')
        server = data.get("mcp_server")
        if server is not None:
            from .mcp_server import TOOLS
            if not isinstance(server, dict) or set(server) - {"enabled", "tools"}:
                raise ValueError('mcp_server must look like {"enabled": false} or {"tools": ["call_status"]}')
            if "enabled" in server and not isinstance(server["enabled"], bool):
                raise ValueError("mcp_server.enabled must be true or false")
            if "tools" in server and (not isinstance(server["tools"], list)
                                      or not all(t in TOOLS for t in server["tools"])):
                raise ValueError(f"mcp_server.tools must be a list of {', '.join(TOOLS)}")
        for flag in ("locked", "block_outside_requests"):
            if flag in data and not isinstance(data[flag], bool):
                raise ValueError(f"{flag} must be true or false")
        return Managed(str(path), provider, address, str(data.get("model") or "").strip(), tuple(allowed),
                       ca_bundle, data.get("locked", True), data.get("block_outside_requests", True),
                       servers, server, unknown=tuple(sorted(set(data) - KEYS)))
    except (OSError, ValueError) as error:  # json.JSONDecodeError is a ValueError
        return Managed(str(path), error=f"{path}: {error}")


_cached: tuple[str, Managed | None] | None = None


def load() -> Managed | None:
    """The managed configuration, or None when the computer has none. Read once per path."""
    global _cached
    path = default_path()
    if _cached is None or _cached[0] != str(path):
        _cached = (str(path), _read(path))
    return _cached[1]


def reset() -> None:
    """Forget the cached file (tests, or after IT changed it)."""
    global _cached
    _cached = None


def apply_environment(managed: Managed | None = None) -> None:
    """Make https requests trust the company's certificate authority, when the file names one."""
    managed = managed if managed is not None else load()
    if managed and managed.ca_bundle and not managed.error:
        os.environ["SSL_CERT_FILE"] = managed.ca_bundle
        os.environ["REQUESTS_CA_BUNDLE"] = managed.ca_bundle


def outside_requests_allowed() -> bool:
    managed = load()
    return not (managed and (managed.error or managed.block_outside_requests))
