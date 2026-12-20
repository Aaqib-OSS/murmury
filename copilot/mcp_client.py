"""A small, read-only Model Context Protocol (MCP) client, standard library only.

Murmury asks an MCP server for context before a call: the resources it lists, the resources the configuration
names (a file:// URI, a SharePoint page...), and the tools the configuration names, called only when the server
marks them read-only (annotations.readOnlyHint). It never calls any other tool, so it cannot write, send or delete
anything through a server.

Two transports: stdio (Murmury starts the server as a program on this computer) and Streamable HTTP (the server
runs somewhere else; each request is a POST, the answer is JSON or an event stream).
"""

from __future__ import annotations

import json
import queue
import subprocess
import threading
import urllib.error
import urllib.request
from typing import Any

PROTOCOL_VERSION = "2025-06-18"
CLIENT_INFO = {"name": "Murmury", "version": "0.2"}
_MAX_STRUCTURED_DEPTH = 12
_MAX_STRUCTURED_CHARS = 80_000


class McpError(RuntimeError):
    """The server answered with an error, did not answer in time, or broke the protocol."""


class NeedsSignIn(McpError):
    """The server answered 401: the person has to sign in (see mcp_oauth.py). Carries its WWW-Authenticate."""

    def __init__(self, challenge: str = ""):
        super().__init__("the server answered HTTP 401: sign in needed")
        self.challenge = challenge


class _Transport:
    def request(self, message: dict, timeout: float) -> dict:
        raise NotImplementedError

    def notify(self, message: dict) -> None:
        raise NotImplementedError

    def close(self) -> None:
        pass


class StdioTransport(_Transport):
    """One JSON-RPC message per line on the server's stdin and stdout."""

    def __init__(self, command: str, args: list[str] | None = None, env: dict[str, str] | None = None,
                 cwd: str | None = None):
        import os

        try:
            self.process = subprocess.Popen(
                [command, *(args or [])], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                env={**os.environ, **(env or {})}, cwd=cwd, text=True, encoding="utf-8", bufsize=1)
        except OSError as error:
            raise McpError(f"could not start {command}: {error.strerror or error}") from error
        self.messages: queue.Queue[dict | None] = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        for line in self.process.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except ValueError:
                continue  # a server that logs to stdout: skip what is not JSON
            if isinstance(message, dict):
                self.messages.put(message)
        self.messages.put(None)  # the server exited

    def _send(self, message: dict) -> None:
        try:
            self.process.stdin.write(json.dumps(message) + "\n")
            self.process.stdin.flush()
        except (BrokenPipeError, OSError, ValueError) as error:
            raise McpError("the server stopped") from error

    def request(self, message: dict, timeout: float) -> dict:
        self._send(message)
        while True:
            try:
                reply = self.messages.get(timeout=timeout)
            except queue.Empty:
                raise McpError(f"no answer to {message['method']} within {timeout:.0f} s") from None
            if reply is None:
                raise McpError("the server stopped")
            if reply.get("id") == message["id"] and ("result" in reply or "error" in reply):
                return reply
            if "method" in reply and "id" in reply:  # the server asks us something: ping, or a feature we lack
                answer = {"result": {}} if reply["method"] == "ping" else \
                    {"error": {"code": -32601, "message": "not supported by Murmury"}}
                self._send({"jsonrpc": "2.0", "id": reply["id"], **answer})

    def notify(self, message: dict) -> None:
        self._send(message)

    def close(self) -> None:
        try:
            self.process.stdin.close()
            self.process.wait(timeout=2)
        except Exception:
            self.process.kill()


class HttpTransport(_Transport):
    """Streamable HTTP: POST each message; the answer is application/json or a text/event-stream."""

    def __init__(self, url: str, headers: dict[str, str] | None = None):
        if not url.lower().startswith(("http://", "https://")):
            raise McpError("an MCP server address must start with http:// or https://")
        self.url = url
        self.headers = dict(headers or {})
        self.session: str | None = None
        self.protocol: str | None = None

    def _post(self, message: dict, timeout: float) -> tuple[str, bytes]:
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                   "User-Agent": "Murmury", **self.headers}
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        if self.protocol:
            headers["MCP-Protocol-Version"] = self.protocol
        request = urllib.request.Request(self.url, data=json.dumps(message).encode(), headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                self.session = response.headers.get("Mcp-Session-Id") or self.session
                return response.headers.get("Content-Type", ""), response.read()
        except urllib.error.HTTPError as error:
            if error.code == 401:
                raise NeedsSignIn(error.headers.get("WWW-Authenticate", "")) from error
            raise McpError(f"the server answered HTTP {error.code}") from error
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            reason = getattr(error, "reason", error)
            raise McpError(f"could not reach the server ({reason})") from error

    def request(self, message: dict, timeout: float) -> dict:
        kind, body = self._post(message, timeout)
        replies = _events(body) if "text/event-stream" in kind else [json.loads(body or b"null")]
        for reply in replies:
            for item in reply if isinstance(reply, list) else [reply]:
                if isinstance(item, dict) and item.get("id") == message["id"]:
                    return item
        raise McpError(f"no answer to {message['method']}")

    def notify(self, message: dict) -> None:
        self._post(message, 10)

    def close(self) -> None:
        if not self.session:
            return
        request = urllib.request.Request(self.url, method="DELETE",
                                         headers={"Mcp-Session-Id": self.session, **self.headers})
        try:
            urllib.request.urlopen(request, timeout=3).close()
        except Exception:
            pass  # ending the session is a courtesy: the server times it out anyway


def _events(body: bytes) -> list[Any]:
    """The JSON messages in a server-sent event stream: one per event, its data lines joined."""
    messages, data = [], []
    for line in body.decode("utf-8", "replace").splitlines() + [""]:
        if line.startswith("data:"):
            data.append(line[5:].removeprefix(" "))
        elif not line and data:
            try:
                messages.append(json.loads("\n".join(data)))
            except ValueError:
                pass
            data = []
    return messages


class Client:
    """A session with one MCP server. Use it in a with block, so the server is closed."""

    def __init__(self, transport: _Transport, timeout: float = 20):
        self.transport = transport
        self.timeout = timeout
        self.next_id = 0
        self.server: dict = {}
        self.capabilities: dict = {}

    def __enter__(self) -> "Client":
        try:
            result = self.call("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                                              "clientInfo": CLIENT_INFO})
            self.server = result.get("serverInfo") or {}
            self.capabilities = result.get("capabilities") or {}
            if isinstance(self.transport, HttpTransport):
                self.transport.protocol = result.get("protocolVersion") or PROTOCOL_VERSION
            self.transport.notify({"jsonrpc": "2.0", "method": "notifications/initialized"})
        except BaseException:
            self.transport.close()
            raise
        return self

    def __exit__(self, *exc) -> None:
        self.transport.close()

    def call(self, method: str, params: dict | None = None) -> dict:
        self.next_id += 1
        message = {"jsonrpc": "2.0", "id": self.next_id, "method": method, **({"params": params} if params else {})}
        reply = self.transport.request(message, self.timeout)
        if "error" in reply:
            error = reply["error"] if isinstance(reply["error"], dict) else {}
            raise McpError(f"{method}: {error.get('message', 'error')}")
        return reply.get("result") or {}

    def _pages(self, method: str, key: str, limit: int) -> list[dict]:
        items, cursor = [], None
        while len(items) < limit:
            result = self.call(method, {"cursor": cursor} if cursor else None)
            items.extend(i for i in result.get(key, []) if isinstance(i, dict))
            cursor = result.get("nextCursor")
            if not cursor:
                break
        return items[:limit]

    def list_resources(self, limit: int = 200) -> list[dict]:
        if "resources" not in self.capabilities:
            return []
        return self._pages("resources/list", "resources", limit)

    def read_resource_parts(self, uri: str) -> list[dict]:
        """Return all content parts (text and binary) of a resource."""
        contents = self.call("resources/read", {"uri": uri}).get("contents", [])
        return [c for c in contents if isinstance(c, dict)]

    def read_resource(self, uri: str) -> str:
        """The text of a resource; binary parts are left out."""
        return "\n".join(
            c["text"]
            for c in self.read_resource_parts(uri)
            if isinstance(c.get("text"), str)
        )

    def list_tools(self, limit: int = 500) -> list[dict]:
        if "tools" not in self.capabilities:
            return []
        return self._pages("tools/list", "tools", limit)

    def call_read_only_tool_result(self, name: str, arguments: dict | None = None,
                                    tools: list[dict] | None = None) -> tuple[str, list[dict[str, str]]]:
        """Call a tool only if the server marks it read-only; return (formatted text, resource links)."""
        tools = self.list_tools() if tools is None else tools
        tool = next((t for t in tools if t.get("name") == name), None)
        if tool is None:
            raise McpError(f"the server has no tool called {name}")
        if (tool.get("annotations") or {}).get("readOnlyHint") is not True:
            raise McpError(f"{name} is not marked read-only by the server, so Murmury does not call it")
        result = self.call("tools/call", {"name": name, "arguments": arguments or {}})
        text, links = _format_tool_result(result)
        if result.get("isError"):
            raise McpError(f"{name}: {text[:120] or 'error'}")
        return text, links

    def call_read_only_tool(self, name: str, arguments: dict | None = None,
                            tools: list[dict] | None = None) -> str:
        """Call a tool only if the server marks it read-only; its text output."""
        text, _ = self.call_read_only_tool_result(name, arguments, tools)
        return text


def _format_scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _format_structured(value: Any, max_depth: int = _MAX_STRUCTURED_DEPTH,
                       max_chars: int = _MAX_STRUCTURED_CHARS) -> str:
    """Render structuredContent as indented key: value lines, bounded by depth and character count."""
    lines: list[str] = []
    used = 0
    truncated = False

    def emit(line: str) -> bool:
        nonlocal used, truncated
        cost = len(line) + (1 if lines else 0)
        if used + cost > max_chars:
            truncated = True
            return False
        lines.append(line)
        used += cost
        return True

    def walk(node: Any, indent: int, depth: int) -> bool:
        pad = "  " * indent
        if depth > max_depth:
            return emit(f"{pad}... (truncated)")
        if isinstance(node, dict):
            if not node:
                return emit(f"{pad}(empty)")
            for k, v in node.items():
                if isinstance(v, (dict, list)):
                    if not v:
                        if not emit(f"{pad}{k}: {'{}' if isinstance(v, dict) else '[]'}"):
                            return False
                    elif not emit(f"{pad}{k}:") or not walk(v, indent + 1, depth + 1):
                        return False
                else:
                    if not emit(f"{pad}{k}: {_format_scalar(v)}"):
                        return False
            return True
        if isinstance(node, list):
            for item in node:
                if isinstance(item, (dict, list)):
                    if not emit(f"{pad}-") or not walk(item, indent + 1, depth + 1):
                        return False
                else:
                    if not emit(f"{pad}- {_format_scalar(item)}"):
                        return False
            return True
        return emit(f"{pad}{_format_scalar(node)}")

    walk(value, 0, 0)
    if truncated:
        lines.append("... (truncated)")
    return "\n".join(lines)


def _format_tool_result(result: dict) -> tuple[str, list[dict[str, str]]]:
    """Extract readable text and resource links from an MCP tools/call result."""
    parts: list[str] = []
    links: list[dict[str, str]] = []
    has_text = False
    for item in result.get("content") or []:
        if not isinstance(item, dict):
            continue
        kind = item.get("type")
        if kind == "text" and isinstance(item.get("text"), str):
            has_text = True
            parts.append(item["text"])
        elif kind == "resource":
            resource = item.get("resource")
            if isinstance(resource, dict) and isinstance(resource.get("text"), str):
                uri = str(resource.get("uri") or "")
                parts.append(f"## {uri}\n{resource['text']}" if uri else resource["text"])
        elif kind == "resource_link":
            uri = str(item.get("uri") or "")
            if uri:
                name = str(item.get("title") or item.get("name") or "")
                parts.append(f"- {name} ({uri})" if name else f"- {uri}")
                links.append({"uri": uri, "name": str(item.get("name") or ""), "title": str(item.get("title") or "")})
    if not has_text and result.get("structuredContent") is not None:
        formatted = _format_structured(result["structuredContent"])
        if formatted:
            parts.append(formatted)
    return "\n".join(parts), links
