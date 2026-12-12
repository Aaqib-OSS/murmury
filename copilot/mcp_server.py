"""Murmury as an MCP server: other apps on this computer follow the call (issue #196, step 1).

Claude Code, Cursor, n8n or a company's own agent connect to http://127.0.0.1:PORT/mcp with a token and read:

  call_status   is a call running, which service and model answer, which documents are loaded
  questions     the questions heard in this call and Murmury's answers, each with its source tags
  transcript    the last minutes of the call as text; a separate switch, off by default

All three are read-only. Nothing is saved: the call lives in memory (CallState) and is gone when Murmury closes.

The rules:
- Off by default. It starts only when the person turns it on (the "mcp_server/enabled" preference, or
  --mcp-server), and never when the company's managed.json says {"mcp_server": {"enabled": false}}.
- This computer only: the server listens on 127.0.0.1, and refuses a Host or Origin that is not this computer,
  so a web page cannot reach it through DNS rebinding.
- Every request carries "Authorization: Bearer <token>". The token is made once and kept in the Keychain or
  Windows Credential Manager (service "Murmury", account "mcp-server-token"), never in a file.
- managed.json can also list the tools other apps may use: {"mcp_server": {"tools": ["call_status"]}}.

Transport: Streamable HTTP, answering every request with one JSON body (no event stream yet). Standard library
only, like mcp_client.py. `python -m copilot.mcp_server config` prints the settings to paste into another app.
"""

from __future__ import annotations

import hmac
import json
import re
import secrets
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")  # newest first
SERVER_INFO = {"name": "Murmury", "version": "0.2"}
DEFAULT_PORT = 47811
KEYCHAIN_SERVICE = "Murmury"
TOKEN_ACCOUNT = "mcp-server-token"
MAX_BODY = 1_000_000            # bytes: a request is a few hundred, this only stops a runaway client
TRANSCRIPT_MINUTES = 30         # kept in memory, older lines are dropped
TRANSCRIPT_LINES = 3000
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
REF = re.compile(r"\[([^\]]{1,60})\]\s*$")  # a fact's source tag, as the window reads it (app.REF)

INSTRUCTIONS = ("Murmury listens to the user's call and answers the questions it hears from the user's documents. "
                "Use call_status to see whether a call is running, questions for the questions and Murmury's "
                "answers with their sources, and transcript (when the user allows it) for what was said.")


def _iso(at: float) -> str:
    return datetime.fromtimestamp(at, timezone.utc).isoformat(timespec="seconds")


@dataclass
class Question:
    number: int
    question: str
    asked: float
    answer: str = ""
    done: bool = False

    def as_dict(self) -> dict:
        lines = [line.strip() for line in self.answer.splitlines() if line.strip()]
        sources = []
        for line in lines:
            if (ref := REF.search(line)) and ref.group(1) not in sources:
                sources.append(ref.group(1))
        return {"number": self.number, "asked_at": _iso(self.asked), "question": self.question,
                "answer": "\n".join(lines), "sources": sources, "done": self.done}


class CallState:
    """What other apps may read about the call. In memory only; every method is safe from any thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self.listening = False
            self.started = 0.0
            self.service = ""
            self.model = ""
            self.documents: list[str] = []
            self._questions: dict[int, Question] = {}
            self._transcript: deque[tuple[float, str]] = deque(maxlen=TRANSCRIPT_LINES)

    def ready(self, service: str, model: str, documents: list[str]) -> None:
        with self._lock:
            self.listening, self.started = True, time.time()
            self.service, self.model, self.documents = service, model, list(documents)

    def heard(self, line: str, continued: bool = False) -> None:
        """A final line of the call; `continued` replaces the previous line, which it extends."""
        now = time.time()
        with self._lock:
            if continued and self._transcript:
                self._transcript[-1] = (self._transcript[-1][0], line)
            else:
                self._transcript.append((now, line))
            while self._transcript and self._transcript[0][0] < now - TRANSCRIPT_MINUTES * 60:
                self._transcript.popleft()

    def question(self, number: int, text: str) -> None:
        with self._lock:
            if (q := self._questions.get(number)) is None:
                self._questions[number] = Question(number, text, time.time())
            else:
                q.question, q.done = text, False

    def answer(self, number: int, text: str, done: bool = False) -> None:
        with self._lock:
            if q := self._questions.get(number):
                q.answer, q.done = text, done

    def clear(self) -> None:
        """The person cleared the window: other apps lose the questions and the transcript too."""
        with self._lock:
            self._questions.clear()
            self._transcript.clear()

    def status(self) -> dict:
        with self._lock:
            return {"listening": self.listening, "started_at": _iso(self.started) if self.started else None,
                    "service": self.service, "model": self.model, "documents": list(self.documents),
                    "questions": len(self._questions)}

    def questions(self, after: int = 0, limit: int = 20) -> list[dict]:
        with self._lock:
            chosen = [q for number, q in sorted(self._questions.items()) if number > after]
            return [q.as_dict() for q in chosen[-limit:]]

    def transcript(self, minutes: float = 5) -> list[dict]:
        since = time.time() - minutes * 60
        with self._lock:
            return [{"at": _iso(at), "text": text} for at, text in self._transcript if at >= since]


CALL = CallState()

TOOLS = {
    "call_status": {
        "title": "Call status",
        "description": "Whether Murmury is listening to a call, which AI service and model answer, the documents "
                       "loaded for the call and how many questions it heard.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    "questions": {
        "title": "Questions and answers",
        "description": "The questions heard in the current call and Murmury's answers, oldest first. Each answer "
                       "line ends with its source tag, listed again in `sources`. Pass `after` (a question "
                       "number) to get only newer ones.",
        "inputSchema": {"type": "object", "properties": {
            "after": {"type": "integer", "minimum": 0, "description": "Only questions numbered higher than this."},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100, "description": "At most this many, newest kept (default 20)."},
        }, "additionalProperties": False},
    },
    "transcript": {
        "title": "Call transcript",
        "description": "What was said in the last minutes of the call, as text lines with their time. Murmury "
                       "keeps at most the last 30 minutes, in memory only.",
        "inputSchema": {"type": "object", "properties": {
            "minutes": {"type": "number", "exclusiveMinimum": 0, "maximum": TRANSCRIPT_MINUTES,
                        "description": "How far back to go (default 5)."},
        }, "additionalProperties": False},
    },
}


@dataclass(frozen=True)
class Options:
    """Which tools other apps may use: the person's transcript switch, then the company's list, if any."""

    transcript: bool = False
    allowed: tuple[str, ...] | None = None

    def tool_names(self) -> list[str]:
        return [name for name in TOOLS
                if (name != "transcript" or self.transcript) and (self.allowed is None or name in self.allowed)]


def tool_list(options: Options) -> list[dict]:
    return [{"name": name, **TOOLS[name], "annotations": {"readOnlyHint": True, "openWorldHint": False}}
            for name in options.tool_names()]


class RpcError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def _call_tool(name: str, arguments: dict, call: CallState, options: Options) -> Any:
    if name not in options.tool_names():
        raise RpcError(-32602, f"Unknown tool: {name}" if name not in TOOLS else
                       f"{name} is turned off in Murmury")
    if not isinstance(arguments, dict):
        raise RpcError(-32602, "arguments must be an object")
    if unknown := set(arguments) - set(TOOLS[name]["inputSchema"]["properties"]):
        raise RpcError(-32602, f"unknown argument: {sorted(unknown)[0]}")
    if name == "call_status":
        return call.status()
    if name == "questions":
        after, limit = arguments.get("after", 0), arguments.get("limit", 20)
        if not (isinstance(after, int) and after >= 0 and isinstance(limit, int) and 1 <= limit <= 100):
            raise RpcError(-32602, "after must be a whole number from 0, limit from 1 to 100")
        return {"questions": call.questions(after, limit)}
    minutes = arguments.get("minutes", 5)
    if isinstance(minutes, bool) or not isinstance(minutes, (int, float)) or not 0 < minutes <= TRANSCRIPT_MINUTES:
        raise RpcError(-32602, f"minutes must be more than 0 and at most {TRANSCRIPT_MINUTES}")
    return {"lines": call.transcript(minutes)}


def handle(message: Any, call: CallState = CALL, options: Options = Options()) -> dict | None:
    """One JSON-RPC message in, the response out; None for a notification or a response, which get no answer."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
    if "method" not in message or "id" not in message:
        return None
    request_id, method, params = message["id"], message["method"], message.get("params") or {}
    try:
        if not isinstance(params, dict):
            raise RpcError(-32602, "params must be an object")
        if method == "initialize":
            asked = params.get("protocolVersion")
            result: Any = {"protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                           "capabilities": {"tools": {"listChanged": False}},
                           "serverInfo": SERVER_INFO, "instructions": INSTRUCTIONS}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": tool_list(options)}
        elif method == "tools/call":
            data = _call_tool(str(params.get("name")), params.get("arguments") or {}, call, options)
            result = {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
                      "structuredContent": data, "isError": False}
        else:
            raise RpcError(-32601, f"Method not found: {method}")
    except RpcError as error:
        return {"jsonrpc": "2.0", "id": request_id, "error": {"code": error.code, "message": str(error)}}
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _local(value: str | None) -> bool:
    """A Host or Origin header that names this computer. A missing Origin is fine: apps that are not browsers
    send none."""
    if value is None:
        return True
    host = urlsplit(value if "//" in value else f"//{value}").hostname
    return host in LOCAL_HOSTS


class _Handler(BaseHTTPRequestHandler):
    server: "_HTTPServer"
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args) -> None:  # nothing about other apps' requests is written anywhere
        pass

    def _send(self, status: int, body: dict | None = None, headers: dict | None = None) -> None:
        data = json.dumps(body).encode() if body is not None else b""
        self.send_response(status)
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        if body is not None:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _refused(self) -> bool:
        if urlsplit(self.path).path != "/mcp":
            self._send(404, {"error": "not found"})
            return True
        if not _local(self.headers.get("Host")) or not _local(self.headers.get("Origin")):
            self._send(403, {"error": "only apps on this computer may connect"})
            return True
        sent = self.headers.get("Authorization", "")
        if not (sent.startswith("Bearer ") and hmac.compare_digest(sent[7:].strip().encode(), self.server.token.encode())):
            self._send(401, {"error": "missing or wrong token"}, {"WWW-Authenticate": 'Bearer realm="Murmury"'})
            return True
        # The MCP-Protocol-Version header is not checked: newer clients first probe with a newer version
        # (server/discover, 2026-07-28) and fall back to initialize when the method is not found. A 400 here
        # would stop them (measured with Claude Code 2.1.330); the version that counts is the one initialize agreed.
        return False

    def do_POST(self) -> None:
        if self._refused():
            return
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self._send(411, {"error": "Content-Length needed"})
            return
        if not 0 <= length <= MAX_BODY:
            self._send(413, {"error": "request too large"})
            return
        try:
            message = json.loads(self.rfile.read(length) or b"null")
        except ValueError:
            self._send(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            return
        if isinstance(message, list):  # batches left the protocol in 2025-06-18
            self._send(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Batches are not supported"}})
            return
        response = handle(message, self.server.call, self.server.options)
        if response is None:
            self._send(202)
        else:
            self._send(200, response)

    def do_GET(self) -> None:  # no event stream yet: the client then only uses POST, as the protocol allows
        if not self._refused():
            self._send(405, {"error": "use POST"}, {"Allow": "POST"})

    def do_DELETE(self) -> None:  # sessions are not used, so there is none to end
        if not self._refused():
            self._send(405, {"error": "use POST"}, {"Allow": "POST"})


class _HTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # never share the port with another program

    def __init__(self, port: int, token: str, call: CallState, options: Options):
        self.token, self.call, self.options = token, call, options
        super().__init__(("127.0.0.1", port), _Handler)


class Server:
    """The running server; port 0 picks a free one (tests)."""

    def __init__(self, token: str, port: int = DEFAULT_PORT, call: CallState = CALL, options: Options = Options()):
        if len(token) < 16:
            raise ValueError("the token must be at least 16 characters")
        self._http = _HTTPServer(port, token, call, options)
        self.port = self._http.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/mcp"
        self._thread = threading.Thread(target=self._http.serve_forever, name="murmury-mcp-server", daemon=True)

    def start(self) -> "Server":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._http.shutdown()
        self._http.server_close()


def token(create: bool = True) -> str | None:
    """The token other apps send, from the credential store; made the first time when `create`."""
    import keyring

    try:
        stored = keyring.get_password(KEYCHAIN_SERVICE, TOKEN_ACCOUNT)
    except Exception:
        stored = None
    if stored or not create:
        return stored
    made = secrets.token_urlsafe(32)
    keyring.set_password(KEYCHAIN_SERVICE, TOKEN_ACCOUNT, made)
    return made


def decide(asked: bool, transcript: bool, company) -> tuple[Options | None, str]:
    """Whether to start the server and with which tools: (options, "") to start, (None, why) not to.
    `company` is managed.load(): a file with an error allows nothing, {"enabled": false} blocks it."""
    policy = company.mcp_server if company else None
    if company and company.error:
        return None, "your organization's settings file has an error"
    if policy is not None and policy.get("enabled") is False:
        return None, "your organization turned off connections from other apps"
    if not asked:
        return None, "turned off"
    allowed = tuple(policy["tools"]) if policy is not None and "tools" in policy else None
    options = Options(transcript=transcript, allowed=allowed)
    if not options.tool_names():
        return None, "your organization allows none of the tools"
    return options, ""


def client_config(url: str, secret: str) -> dict:
    """The settings to paste into another app: Cursor's mcp.json shape, which most apps accept."""
    return {"mcpServers": {"murmury": {"url": url, "headers": {"Authorization": f"Bearer {secret}"}}}}


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args != ["config"]:
        print("usage: python -m copilot.mcp_server config   (prints the settings to paste into another app)")
        return 2
    print(json.dumps(client_config(f"http://127.0.0.1:{DEFAULT_PORT}/mcp", token() or ""), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
