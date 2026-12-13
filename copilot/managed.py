"""Settings a company's IT department fixes for everyone: the managed configuration.

IT delivers them the way it delivers policy to other apps, and Murmury reads the first place that has them:

  macOS    a configuration profile for the dev.murmury.app preference domain (Jamf, Intune, Kandji, any MDM),
           installed in /Library/Managed Preferences; else /Library/Application Support/Murmury/managed.json
  Windows  the registry value HKLM\\SOFTWARE\\Policies\\Murmury\\Settings, holding the JSON below (Group Policy,
           Intune); else %ProgramFiles%\\Murmury\\managed.json
  Linux    /etc/murmury/managed.json

All of them need an administrator to write, so a program running as the person cannot change them. Values are
not merged: the first place found is the whole configuration, as with other apps' policies. A managed.json in
%ProgramData%, read before, now stops every service and says where to move it, because any user can write there.
See docs/managed-settings.md.

MURMURY_MANAGED_CONFIG points to another file (tests, trials). Without any of them nothing changes.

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

Settings that exist but cannot be read fail closed: no service is allowed and the setup screen says why,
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


DOMAIN = "dev.murmury.app"  # the macOS bundle identifier, and the preference domain of its profile
REGISTRY_KEY = r"SOFTWARE\Policies\Murmury"
REGISTRY_VALUE = "Settings"
PROFILE = "configuration profile"
REGISTRY = "Group Policy (registry)"
FILE = "file"


@dataclass(frozen=True)
class Managed:
    path: str  # where the settings were found: a file, a profile's plist, or the registry value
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
    source: str = FILE  # PROFILE, REGISTRY or FILE

    def allows(self, provider_id: str) -> bool:
        return not self.error and provider_id in self.allowed


def default_path() -> Path:
    """The managed.json file of this system (or MURMURY_MANAGED_CONFIG)."""
    if override := os.environ.get("MURMURY_MANAGED_CONFIG"):
        return Path(override)
    if sys.platform == "darwin":
        return Path("/Library/Application Support/Murmury/managed.json")
    if sys.platform == "win32":
        return Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Murmury" / "managed.json"
    return Path("/etc/murmury/managed.json")


def profile_paths() -> list[Path]:
    """Where macOS puts a configuration profile's settings for Murmury: for this computer, then for this user."""
    base = Path("/Library/Managed Preferences")
    user = os.environ.get("USER") or ""
    return [base / f"{DOMAIN}.plist", *([base / user / f"{DOMAIN}.plist"] if user else [])]


def registry_settings() -> str | None:
    """The JSON IT put in HKLM\\SOFTWARE\\Policies\\Murmury\\Settings, or None."""
    import winreg  # Windows only

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, REGISTRY_KEY) as key:
            value, kind = winreg.QueryValueEx(key, REGISTRY_VALUE)
    except OSError:
        return None
    if kind == winreg.REG_MULTI_SZ:  # some tools write JSON over several lines
        value = "\n".join(value)
    return str(value)


def legacy_path() -> Path:
    return Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Murmury" / "managed.json"


def _parse(data: object, where: str, source: str) -> Managed:
    """The settings, checked; a problem gives a Managed that allows nothing and says why."""
    from . import (
        providers,  # here, not at import time: providers asks this module first
    )

    try:
        if not isinstance(data, dict):
            raise ValueError("the settings must be one JSON object")  # noqa: TRY004 (one kind of error for every problem)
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
        return Managed(where, provider, address, str(data.get("model") or "").strip(), tuple(allowed),
                       ca_bundle, data.get("locked", True), data.get("block_outside_requests", True),
                       servers, server, unknown=tuple(sorted(k for k in set(data) - KEYS if not (source == PROFILE and str(k).startswith("Payload")))),
                       source=source)
    except ValueError as error:
        return Managed(where, error=f"{where}: {error}", source=source)


def _read(path: Path) -> Managed | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:  # json.JSONDecodeError is a ValueError
        return Managed(str(path), error=f"{path}: {error}")
    return _parse(data, str(path), FILE)


def _read_profile(path: Path) -> Managed | None:
    import plistlib

    if not path.exists():
        return None
    try:
        with path.open("rb") as handle:
            data = plistlib.load(handle)
    except (OSError, ValueError, plistlib.InvalidFileException) as error:
        return Managed(str(path), error=f"{path}: {error}", source=PROFILE)
    return _parse(data, str(path), PROFILE)


def _find() -> Managed | None:
    """The first place that has settings, in the order other apps' policies use."""
    if os.environ.get("MURMURY_MANAGED_CONFIG"):
        return _read(default_path())
    if sys.platform == "darwin":
        for path in profile_paths():
            if found := _read_profile(path):
                return found
    if sys.platform == "win32":
        where = rf"HKEY_LOCAL_MACHINE\{REGISTRY_KEY}\{REGISTRY_VALUE}"
        if (text := registry_settings()) is not None:
            try:
                data = json.loads(text)
            except ValueError as error:
                return Managed(where, error=f"{where}: {error}", source=REGISTRY)
            return _parse(data, where, REGISTRY)
    if found := _read(default_path()):
        return found
    if sys.platform == "win32" and legacy_path().exists():  # fail closed: someone meant to manage this computer
        return Managed(str(legacy_path()), error=f"{legacy_path()} is no longer read, because any user can write "
                       f"there: move it to {default_path()} or to the registry ({REGISTRY_KEY})")
    return None


_cached: tuple[str, Managed | None] | None = None


def load() -> Managed | None:
    """The managed configuration, or None when the computer has none. Read once (again when the override changes)."""
    global _cached
    path = os.environ.get("MURMURY_MANAGED_CONFIG", "")
    if _cached is None or _cached[0] != path:
        _cached = (path, _find())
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
