"""Murmury as an MCP server: other apps on this computer follow the call (issue #196).

Claude Code, Cursor, n8n or a company's own agent connect to http://127.0.0.1:PORT/mcp with a token and read,
as tools and as resources they can subscribe to:

  call_status   murmury://call/status       is a call running, which service and model answer, which documents
  questions     murmury://call/questions    the questions heard in this call and Murmury's answers, with sources
  transcript    murmury://call/transcript   the last minutes of the call as text; a separate switch, off by default

With a second switch (actions, off by default) apps can also act, and each action shows in Murmury's window:

  add_material  text or a document becomes call material, after the documents; the person can remove it
  ask           a question to the harness, answered from the call's documents, shown as a card (6 a minute)

Nothing is saved: the call lives in memory (CallState) and is gone when Murmury closes.

The rules:
- Off by default. It starts only when the person turns it on (the "mcp_server/enabled" preference, or
  --mcp-server), and never when the company's managed.json says {"mcp_server": {"enabled": false}}.
- This computer only: the server listens on 127.0.0.1, and refuses a Host or Origin that is not this computer,
  so a web page cannot reach it through DNS rebinding.
- Every request carries "Authorization: Bearer <token>". The token is made once and kept in the Keychain or
  Windows Credential Manager (service "Murmury", account "mcp-server-token"), never in a file.
- The first time an app connects, Murmury's window asks the person to allow or deny it (Access). Until they
  allow it, the app sees the list of tools and nothing of the call. The name is the one the app gives; the token
  is what keeps other programs out, the question is so the person always knows who is reading.
- managed.json can also list the tools other apps may use: {"mcp_server": {"tools": ["call_status"]}}.
- The actions switch is the person's ("mcp_server/actions", or --mcp-actions): asking spends their key, and added
  material changes the answers.

Transport: Streamable HTTP with sessions. Each POST gets one JSON body; a GET opens the session's event stream,
which carries notifications/resources/updated for the resources the app subscribed to, at most about three times
a second while an answer streams. Standard library only, like mcp_client.py.
`python -m copilot.mcp_server config` prints the settings to paste into another app.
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
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Iterable
from urllib.parse import urlsplit

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")  # newest first
SERVER_INFO = {"name": "Murmury", "version": "0.2"}
DEFAULT_PORT = 47811
KEYCHAIN_SERVICE = "Murmury"
TOKEN_ACCOUNT = "mcp-server-token"
MAX_BODY = 1_000_000            # bytes: a request is a few hundred, this only stops a runaway client
TRANSCRIPT_MINUTES = 30         # kept in memory, older lines are dropped
TRANSCRIPT_LINES = 3000
MAX_SESSIONS = 32               # the oldest goes when a 33rd app connects
SESSION_IDLE = 3600             # seconds without a request or an open stream before a session ends
CONNECTED_FOR = 120             # an app that asked something in the last 2 minutes shows as reading the call
KEEPALIVE = 15                  # seconds between comments on a quiet event stream, to notice a closed app
COALESCE = 0.3                  # seconds between two notifications on one stream: a streaming answer sends few
ASKS_PER_MINUTE = 6             # per app: each question costs the person a model call
MAX_ADDED_TEXT = 100_000        # characters in one add_material
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
REF = re.compile(r"\[([^\]]{1,60})\]\s*$")  # a fact's source tag, as the window reads it (app.REF)

INSTRUCTIONS = ("Murmury listens to the user's call and answers the questions it hears from the user's documents. "
                "Use call_status to see whether a call is running, questions for the questions and Murmury's "
                "answers with their sources, and transcript (when the user allows it) for what was said. Subscribe "
                "to murmury://call/questions to hear about each new answer. When the user turned actions on, "
                "add_material gives Murmury facts for this call (a CRM record, notes) and ask puts a question "
                "to it; both show in the user's Murmury window.")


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
    """What other apps may read about the call. In memory only; every method is safe from any thread.
    Each change raises the version of what it changed, and wakes the event streams waiting in wait()."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._changed = threading.Condition(self._lock)
        self._versions = {"call_status": 0, "questions": 0, "transcript": 0}
        self.reset()

    def _bump(self, *names: str) -> None:  # with the lock held
        for name in names:
            self._versions[name] += 1
        self._changed.notify_all()

    def reset(self) -> None:
        with self._lock:
            self.listening = False
            self.started = 0.0
            self.service = ""
            self.model = ""
            self.documents: list[str] = []
            self.added: list[dict] = []  # material other apps added: {"id", "title", "by"}
            self._questions: dict[int, Question] = {}
            self._transcript: deque[tuple[float, str]] = deque(maxlen=TRANSCRIPT_LINES)
            self._bump("call_status", "questions", "transcript")

    def ready(self, service: str, model: str, documents: list[str]) -> None:
        with self._lock:
            self.listening, self.started = True, time.time()
            self.service, self.model, self.documents = service, model, list(documents)
            self._bump("call_status")

    def set_added(self, added: list[dict]) -> None:
        with self._lock:
            self.added = [dict(item) for item in added]
            self._bump("call_status")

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
            self._bump("transcript")

    def question(self, number: int, text: str) -> None:
        with self._lock:
            if (q := self._questions.get(number)) is None:
                self._questions[number] = Question(number, text, time.time())
                self._bump("questions", "call_status")
            else:
                q.question, q.done = text, False
                self._bump("questions")

    def answer(self, number: int, text: str, done: bool = False) -> None:
        with self._lock:
            if q := self._questions.get(number):
                q.answer, q.done = text, done
                self._bump("questions")

    def clear(self) -> None:
        """The person cleared the window: other apps lose the questions and the transcript too."""
        with self._lock:
            self._questions.clear()
            self._transcript.clear()
            self._bump("questions", "transcript", "call_status")

    def versions(self) -> dict[str, int]:
        with self._lock:
            return dict(self._versions)

    def wait(self, seen: dict[str, int], timeout: float) -> dict[str, int]:
        """Wait until something changed since `seen`, or `timeout` seconds; the versions now."""
        with self._lock:
            self._changed.wait_for(lambda: self._versions != seen, timeout)
            return dict(self._versions)

    def wake(self) -> None:
        """Wake every waiting stream, so it can see the server stopping or its session gone."""
        with self._lock:
            self._changed.notify_all()

    def status(self) -> dict:
        with self._lock:
            return {"listening": self.listening, "started_at": _iso(self.started) if self.started else None,
                    "service": self.service, "model": self.model, "documents": list(self.documents),
                    "added": [dict(item) for item in self.added], "questions": len(self._questions)}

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
                       "loaded for the call, the material other apps added, and how many questions it heard.",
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
    "add_material": {
        "title": "Add call material",
        "description": "Give Murmury facts for the rest of this call: a CRM record, meeting notes, a price list. "
                       "Send `text`, or `path` to a document on this computer (PDF, Word, Excel, PowerPoint, "
                       "ODT, RTF, CSV, text). Murmury answers from it after the user's own documents, names it as "
                       "the source, and shows it in its window, where the user can remove it. Kept in memory only.",
        "inputSchema": {"type": "object", "properties": {
            "title": {"type": "string", "maxLength": 80, "description": "A short name, shown as the source."},
            "text": {"type": "string", "maxLength": MAX_ADDED_TEXT, "description": "The material as text."},
            "path": {"type": "string", "description": "A document on this computer, instead of text."},
        }, "additionalProperties": False},
    },
    "ask": {
        "title": "Ask Murmury",
        "description": "Put a question to Murmury: it answers from the call's documents and added material, with "
                       "a source on each line, and shows the question and answer as a card in the user's window. "
                       "Uses the user's AI service; at most 6 questions a minute.",
        "inputSchema": {"type": "object", "properties": {
            "question": {"type": "string", "minLength": 1, "maxLength": 1000},
        }, "required": ["question"], "additionalProperties": False},
    },
}
ACTIONS = ("add_material", "ask")  # off unless the person turned actions on

RESOURCES = {  # the same data as the tools, for apps that subscribe instead of asking again
    "call_status": "murmury://call/status",
    "questions": "murmury://call/questions",
    "transcript": "murmury://call/transcript",
}
BY_URI = {uri: name for name, uri in RESOURCES.items()}


@dataclass(frozen=True)
class Options:
    """Which tools other apps may use: the person's transcript switch, then the company's list, if any."""

    transcript: bool = False
    allowed: tuple[str, ...] | None = None
    actions: bool = False

    def tool_names(self) -> list[str]:
        return [name for name in TOOLS
                if (name != "transcript" or self.transcript) and (name not in ACTIONS or self.actions)
                and (self.allowed is None or name in self.allowed)]


def tool_list(options: Options) -> list[dict]:
    hints = {"add_material": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False,
                              "openWorldHint": False},
             "ask": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": True}}
    return [{"name": name, **TOOLS[name],
             "annotations": hints.get(name, {"readOnlyHint": True, "openWorldHint": False})}
            for name in options.tool_names()]


def resource_list(options: Options) -> list[dict]:
    return [{"uri": RESOURCES[name], "name": name, "title": TOOLS[name]["title"],
             "description": TOOLS[name]["description"], "mimeType": "application/json"}
            for name in options.tool_names() if name in RESOURCES]


class Actions:
    """What the app does for add_material and ask. `add(app, title, text, path)` and `ask(app, question)` return
    what the tool answers, or raise ValueError with a message for the app. Questions are limited per app."""

    def __init__(self, add: Callable[[str, str, str | None, str | None], dict], ask: Callable[[str, str], dict]):
        self._add, self._ask = add, ask
        self._lock = threading.Lock()
        self._asked: dict[str, deque[float]] = {}

    def add(self, app: str, arguments: dict) -> dict:
        title, text, path = arguments.get("title", ""), arguments.get("text"), arguments.get("path")
        if not isinstance(title, str) or len(title) > 80:
            raise ValueError("title must be text of at most 80 characters")
        if (text is None) == (path is None):
            raise ValueError("send either text or path")
        if text is not None and (not isinstance(text, str) or not text.strip() or len(text) > MAX_ADDED_TEXT):
            raise ValueError(f"text must be from 1 to {MAX_ADDED_TEXT:,} characters")
        if path is not None and (not isinstance(path, str) or not path.strip()):
            raise ValueError("path must name a document on this computer")
        return self._add(app, title, text, path)

    def ask(self, app: str, arguments: dict) -> dict:
        question = arguments.get("question")
        if not isinstance(question, str) or not question.strip() or len(question) > 1000:
            raise ValueError("question must be from 1 to 1,000 characters")
        now = time.time()
        with self._lock:
            times = self._asked.setdefault(app, deque())
            while times and times[0] < now - 60:
                times.popleft()
            if len(times) >= ASKS_PER_MINUTE:
                raise ValueError(f"at most {ASKS_PER_MINUTE} questions a minute: try again in "
                                 f"{int(times[0] + 61 - now)} s")
            times.append(now)
        return self._ask(app, " ".join(question.split()))


class Access:
    """Which apps the person allowed. The first request of an app it does not know asks the person (on_ask);
    until they answer, a request waits up to `wait` seconds. Allowed apps are remembered (on_change); a denied or
    stopped one is refused until Murmury restarts. Safe from any thread."""

    def __init__(self, allowed: Iterable[str] = (), on_ask: Callable[[str], None] | None = None,
                 on_change: Callable[[set[str]], None] | None = None, wait: float = 30):
        self._lock = threading.Lock()
        self._decided = threading.Condition(self._lock)
        self.allowed, self.denied, self.asking = set(allowed), set(), set()
        self.on_ask, self.on_change, self.wait = on_ask, on_change, wait

    def check(self, app: str, wait: bool = False) -> str:
        """"allowed", "denied" or "asking"; asks the person the first time, and with `wait` gives them time."""
        with self._lock:
            if app in self.allowed:
                return "allowed"
            if app in self.denied:
                return "denied"
            first = app not in self.asking
            self.asking.add(app)
        if first and self.on_ask:
            self.on_ask(app)
        if wait:
            with self._lock:
                self._decided.wait_for(lambda: app not in self.asking, self.wait)
            return self.check_quiet(app)
        return "asking"

    def check_quiet(self, app: str) -> str:
        """Like check(), without asking the person."""
        with self._lock:
            return "allowed" if app in self.allowed else "denied" if app in self.denied else "asking"

    def decide(self, app: str, allow: bool) -> None:
        with self._lock:
            self.asking.discard(app)
            (self.allowed if allow else self.denied).add(app)
            (self.denied if allow else self.allowed).discard(app)
            remembered = set(self.allowed)
            self._decided.notify_all()
        if self.on_change:
            self.on_change(remembered)

    def revoke(self, app: str) -> None:
        """The person pressed Stop: the app is refused from now on, and forgotten as allowed."""
        self.decide(app, False)


@dataclass
class Session:
    id: str
    app: str
    seen: float
    subscribed: set[str] = field(default_factory=set)
    streams: int = 0


class Sessions:
    """The apps connected now, one session per initialize. In memory only."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_id: dict[str, Session] = {}

    def new(self, app: str) -> Session:
        with self._lock:
            self._expire()
            while len(self._by_id) >= MAX_SESSIONS:
                oldest = min(self._by_id.values(), key=lambda s: s.seen)
                del self._by_id[oldest.id]
            session = Session(secrets.token_urlsafe(24), app, time.time())
            self._by_id[session.id] = session
            return session

    def get(self, session_id: str, touch: bool = True) -> Session | None:
        with self._lock:
            session = self._by_id.get(session_id)
            if session and touch:
                session.seen = time.time()
            return session

    def end(self, session_id: str) -> bool:
        with self._lock:
            return self._by_id.pop(session_id, None) is not None

    def end_app(self, app: str) -> None:
        with self._lock:
            for key in [key for key, s in self._by_id.items() if s.app == app]:
                del self._by_id[key]

    def _expire(self) -> None:  # with the lock held
        limit = time.time() - SESSION_IDLE
        for key in [key for key, s in self._by_id.items() if s.seen < limit and not s.streams]:
            del self._by_id[key]

    def connected(self, access: Access | None) -> list[str]:
        """The allowed apps reading the call now: an open stream, or a request in the last 2 minutes."""
        recent = time.time() - CONNECTED_FOR
        with self._lock:
            return sorted({s.app for s in self._by_id.values() if (s.streams or s.seen >= recent)
                           and (access is None or access.check_quiet(s.app) == "allowed")})


class RpcError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


NOT_ALLOWED = -32001  # an application error code: the person has not allowed this app (yet)


def _read(name: str, arguments: dict, call: CallState) -> Any:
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


def _allowed(name: str, options: Options) -> None:
    if name not in options.tool_names():
        raise RpcError(-32602, f"Unknown tool: {name}" if name not in TOOLS else f"{name} is turned off in Murmury")


def _refusal(app: str, state: str) -> str:
    if state == "denied":
        return f"The user did not allow {app} to read this call in Murmury."
    return f"Waiting for the user to allow {app} in Murmury's window. Ask them to click Allow, then try again."


def handle(message: Any, call: CallState = CALL, options: Options = Options(), *,
           app: str = "", access: Access | None = None, session: Session | None = None,
           actions: Actions | None = None) -> dict | None:
    """One JSON-RPC message in, the response out; None for a notification or a response, which get no answer.
    Without `access` every app is allowed (tests); with it, the call's data waits for the person's answer."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
    if "method" not in message or "id" not in message:
        return None
    request_id, method, params = message["id"], message["method"], message.get("params") or {}
    state = lambda: access.check(app, wait=True) if access else "allowed"
    try:
        if not isinstance(params, dict):
            raise RpcError(-32602, "params must be an object")
        if method == "initialize":
            asked = params.get("protocolVersion")
            result: Any = {"protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                           "capabilities": {"tools": {"listChanged": False},
                                            "resources": {"subscribe": True, "listChanged": False}},
                           "serverInfo": SERVER_INFO, "instructions": INSTRUCTIONS}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": tool_list(options)}
        elif method == "tools/call":
            name, arguments = str(params.get("name")), params.get("arguments") or {}
            _allowed(name, options)
            if not isinstance(arguments, dict):
                raise RpcError(-32602, "arguments must be an object")
            if (now := state()) != "allowed":
                result = {"content": [{"type": "text", "text": _refusal(app, now)}], "isError": True}
            elif name in ACTIONS:
                if unknown := set(arguments) - set(TOOLS[name]["inputSchema"]["properties"]):
                    raise RpcError(-32602, f"unknown argument: {sorted(unknown)[0]}")
                try:
                    if actions is None:
                        raise ValueError("Murmury cannot do this right now")
                    data = (actions.add if name == "add_material" else actions.ask)(app or "An app", arguments)
                except ValueError as error:  # the app gets the reason, as a tool error it can act on
                    result = {"content": [{"type": "text", "text": str(error)}], "isError": True}
                else:
                    result = {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
                              "structuredContent": data, "isError": False}
            else:
                data = _read(name, arguments, call)
                result = {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
                          "structuredContent": data, "isError": False}
        elif method == "resources/list":
            result = {"resources": resource_list(options)}
        elif method == "resources/templates/list":
            result = {"resourceTemplates": []}
        elif method in ("resources/read", "resources/subscribe", "resources/unsubscribe"):
            uri = params.get("uri")
            if uri not in BY_URI or BY_URI[uri] not in options.tool_names():
                raise RpcError(-32002, f"Resource not found: {uri}")
            if method != "resources/unsubscribe" and (now := state()) != "allowed":
                raise RpcError(NOT_ALLOWED, _refusal(app, now))
            if method == "resources/read":
                data = _read(BY_URI[uri], {}, call)
                result = {"contents": [{"uri": uri, "mimeType": "application/json",
                                        "text": json.dumps(data, ensure_ascii=False)}]}
            elif session is None:
                raise RpcError(-32600, "subscriptions need a session: send initialize first")
            else:
                (session.subscribed.add if method == "resources/subscribe" else session.subscribed.discard)(uri)
                result = {}
        else:
            raise RpcError(-32601, f"Method not found: {method}")
    except RpcError as error:
        return {"jsonrpc": "2.0", "id": request_id, "error": {"code": error.code, "message": str(error)}}
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


KNOWN = {"initialize", "ping", "tools/list", "tools/call", "resources/list", "resources/templates/list",
         "resources/read", "resources/subscribe", "resources/unsubscribe"}


def _local(value: str | None) -> bool:
    """A Host or Origin header that names this computer. A missing Origin is fine: apps that are not browsers
    send none."""
    if value is None:
        return True
    host = urlsplit(value if "//" in value else f"//{value}").hostname
    return host in LOCAL_HOSTS


def _app_name(message: dict) -> str:
    info = (message.get("params") or {}).get("clientInfo") or {}
    name = str(info.get("title") or info.get("name") or "").strip()
    return name[:60] or "An app"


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

    def _session(self, required: bool) -> tuple[bool, Session | None]:
        """(go on, session): a missing session id is refused when `required`, an unknown one always (404 tells
        the app to initialize again)."""
        session_id = self.headers.get("Mcp-Session-Id")
        if session_id is None:
            if required:
                self._send(400, {"error": "Mcp-Session-Id needed: send initialize first"})
            return not required, None
        session = self.server.sessions.get(session_id)
        if session is None:
            self._send(404, {"error": "unknown or ended session: send initialize again"})
            return False, None
        return True, session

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
        method = message.get("method") if isinstance(message, dict) else None
        server = self.server
        if method == "initialize":
            app = _app_name(message)
            response = handle(message, server.call, server.options, app=app, access=server.access)
            if response and "result" in response:
                session = server.sessions.new(app)
                if server.access:
                    server.access.check(app)  # ask the person now, while the app is still starting
                self._send(200, response, {"Mcp-Session-Id": session.id})
                server.changed()
            else:
                self._send(200, response)
            return
        # an unknown method needs no session, so a newer client's probe gets "method not found" and falls back
        go, session = self._session(required=method in KNOWN or (isinstance(method, str) and method.startswith("notifications/")))
        if not go:
            return
        response = handle(message, server.call, server.options, app=session.app if session else "An app",
                          access=server.access if session else None, session=session,
                          actions=server.actions if session else None)
        if response is None:
            self._send(202)
        else:
            self._send(200, response)

    def do_GET(self) -> None:
        """The session's event stream: notifications/resources/updated for what the app subscribed to."""
        if self._refused():
            return
        if "text/event-stream" not in self.headers.get("Accept", ""):
            self._send(405, {"error": "GET opens an event stream: send Accept: text/event-stream"}, {"Allow": "POST"})
            return
        go, session = self._session(required=True)
        if not go or session is None:
            return
        server = self.server
        if session.streams:
            self._send(409, {"error": "this session already has an event stream open"})
            return
        session.streams += 1
        server.changed()
        self.close_connection = True
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(b": connected\n\n")
            self.wfile.flush()
            seen = server.call.versions()
            while not server.stopping.is_set() and server.sessions.get(session.id, touch=False) is session:
                now = server.call.wait(seen, KEEPALIVE)
                if server.stopping.is_set() or server.sessions.get(session.id, touch=False) is not session:
                    break
                allowed = server.access is None or server.access.check_quiet(session.app) == "allowed"
                changed = [RESOURCES[name] for name in server.options.tool_names() if name in RESOURCES
                           and now[name] != seen[name] and RESOURCES[name] in session.subscribed] if allowed else []
                seen = now
                for uri in changed:
                    note = {"jsonrpc": "2.0", "method": "notifications/resources/updated", "params": {"uri": uri}}
                    self.wfile.write(f"event: message\ndata: {json.dumps(note)}\n\n".encode())
                if not changed:
                    self.wfile.write(b": keepalive\n\n")
                self.wfile.flush()
                server.stopping.wait(COALESCE)  # the chunks of a streaming answer arrive as one notification
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass  # the app closed the stream
        finally:
            session.streams -= 1
            server.changed()

    def do_DELETE(self) -> None:
        """The app ends its session."""
        if self._refused():
            return
        go, session = self._session(required=True)
        if go and session is not None:
            self.server.sessions.end(session.id)
            self.server.call.wake()
            self.server.changed()
            self._send(200, {})


class _HTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # never share the port with another program

    def __init__(self, port: int, token: str, call: CallState, options: Options, access: Access | None,
                 on_change: Callable[[], None] | None, actions: Actions | None):
        self.token, self.call, self.options, self.access, self.actions = token, call, options, access, actions
        self.sessions, self.stopping, self._on_change = Sessions(), threading.Event(), on_change
        super().__init__(("127.0.0.1", port), _Handler)

    def changed(self) -> None:
        if self._on_change:
            self._on_change()


class Server:
    """The running server; port 0 picks a free one (tests). `on_change` is called (from any thread) when the
    apps reading the call may have changed: the window then asks connected()."""

    def __init__(self, token: str, port: int = DEFAULT_PORT, call: CallState = CALL, options: Options = Options(),
                 access: Access | None = None, on_change: Callable[[], None] | None = None,
                 actions: Actions | None = None):
        if len(token) < 16:
            raise ValueError("the token must be at least 16 characters")
        self.access, self.tools = access, options.tool_names()
        self._http = _HTTPServer(port, token, call, options, access, on_change, actions)
        self.port = self._http.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/mcp"
        self._thread = threading.Thread(target=self._http.serve_forever, name="murmury-mcp-server", daemon=True)

    def start(self) -> "Server":
        self._thread.start()
        return self

    def connected(self) -> list[str]:
        """The apps the person allowed that are reading the call now."""
        return self._http.sessions.connected(self.access)

    def stop_app(self, app: str) -> None:
        """Stop pressed: the app is refused from now on and its sessions end, closing its event stream."""
        if self.access:
            self.access.revoke(app)
        self._http.sessions.end_app(app)
        self._http.call.wake()
        self._http.changed()

    def stop(self) -> None:
        self._http.stopping.set()
        self._http.call.wake()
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


def decide(asked: bool, transcript: bool, company, actions: bool = False) -> tuple[Options | None, str]:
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
    options = Options(transcript=transcript, allowed=allowed, actions=actions)
    if not options.tool_names():
        return None, "your organization allows none of the tools"
    return options, ""


def client_config(url: str, secret: str) -> dict:
    """The settings to paste into another app: the mcp.json shape Claude Code and Cursor read. "type" tells Claude
    Code this is a server over HTTP, not a program to start."""
    return {"mcpServers": {"murmury": {"type": "http", "url": url,
                                       "headers": {"Authorization": f"Bearer {secret}"}}}}


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args != ["config"]:
        print("usage: python -m copilot.mcp_server config   (prints the settings to paste into another app)")
        return 2
    print(json.dumps(client_config(f"http://127.0.0.1:{DEFAULT_PORT}/mcp", token() or ""), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
