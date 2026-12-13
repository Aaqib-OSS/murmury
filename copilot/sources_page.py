"""The Sources page of the Control center (#201): the MCP servers Murmury reads company documents from.

Each server shows its icon, where it comes from (yours, or set by your organization), whether it connects, and what
Murmury can read from it. Servers are added by pasting an address or the server's JSON, or from a short list of
ready ones. A server that needs an account gets a Sign in button: the browser opens, the person signs in there, and
the tokens go to the credential store. The logic is in connectors/sources.py and mcp_oauth.py; this file is only
the screen.
"""

from __future__ import annotations

import threading
import zlib

from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .connectors import sources
from .setup import Group

# Ready servers: (name, what it is, settings). Each one is checked once added; Murmury then asks the person to sign
# in if the server needs it, and what to look up if the server searches rather than lists documents.
READY = [
    ("Microsoft Learn", "Microsoft's official documentation, searched before each call. No account needed.",
     {"url": "https://learn.microsoft.com/api/mcp", "icon": "https://learn.microsoft.com"}),
    ("Notion", "Your Notion pages, searched before each call. Sign in with your Notion account.",
     {"url": "https://mcp.notion.com/mcp", "icon": "https://www.notion.com"}),
]
ICON = 28
MONOGRAM_COLOURS = ["#1fa463", "#3b82f6", "#a855f7", "#f97316", "#0ea5e9", "#e11d48", "#64748b"]


class _Events(QObject):
    checked = Signal(str, object)   # server name, sources.Status: emitted from a worker thread
    signed = Signal(str, str)       # server name, the problem ("" when signed in)
    icon = Signal(str, object)      # server name, image bytes or None


def monogram(name: str, size: int = ICON) -> QPixmap:
    """A rounded square with the server's first letter, for servers without an icon."""
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(MONOGRAM_COLOURS[zlib.crc32(name.lower().encode()) % len(MONOGRAM_COLOURS)]))
    painter.drawRoundedRect(QRectF(0, 0, size, size), 7, 7)
    font = QFont()
    font.setPixelSize(int(size * 0.5))
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QColor("white"))
    painter.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, (name.strip()[:1] or "?").upper())
    painter.end()
    return pixmap


def picture(name: str, data: bytes | None, size: int = ICON) -> QPixmap:
    """The server's own image scaled into a square, or its monogram when there is none or it does not load."""
    image = QPixmap()
    if data and image.loadFromData(data) and not image.isNull():
        scaled = image.scaled(size * 2, size * 2, Qt.AspectRatioMode.KeepAspectRatio,
                              Qt.TransformationMode.SmoothTransformation)
        scaled.setDevicePixelRatio(2)
        return scaled
    return monogram(name, size)


class SourcesPage(QWidget):
    def __init__(self, confirm=None, ask=None, open_browser=None):
        super().__init__()
        self.confirm = confirm or self._confirm  # asks before adding a server that runs a program
        self.ask = ask or self._ask  # asks what to look up in a server that searches
        self.open_browser = open_browser  # None: the system's browser
        self.state: dict[str, sources.Status | None] = {}  # name -> the last check; None while checking
        self.signing: dict[str, threading.Event] = {}  # name -> cancels the sign-in waiting in the browser
        self.setting_up: set[str] = set()  # ready servers just added: sign in, then choose a lookup, unasked
        self.icons: dict[str, bytes | None] = {}
        self.icon_asked: set[str] = set()
        self.events = _Events()
        self.events.checked.connect(self._checked)
        self.events.signed.connect(self._signed)
        self.events.icon.connect(self._icon)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        head = QHBoxLayout()
        head.addWidget(QLabel("Sources", objectName="title"))
        head.addStretch(1)
        self.add_btn = QPushButton("+  Add a server", objectName="start", cursor=Qt.CursorShape.PointingHandCursor)
        self.add_btn.clicked.connect(lambda: self.show_form(True))
        head.addWidget(self.add_btn)
        v.addLayout(head)
        v.addWidget(QLabel("Company documents Murmury reads for your calls, through MCP servers. Read-only, with "
                           "your own sign-in.", objectName="muted", wordWrap=True))
        self.problem = QLabel("", objectName="bad", wordWrap=True)
        self.problem.hide()
        v.addWidget(self.problem)
        self.locked_note = QLabel("Your organization fixes the list of servers.", objectName="muted")
        self.locked_note.hide()
        v.addWidget(self.locked_note)

        self.form = Group()
        self.paste = QPlainTextEdit(placeholderText='https://mcp.example.com/mcp\n\nor the server\'s JSON, as other '
                                                    'MCP apps take it: {"url": "…"} or {"command": "npx", "args": […]}')
        self.paste.setFixedHeight(84)
        self.form.add(self.paste, stretch=True)
        self.client_id = QLineEdit(placeholderText="Client ID, only if your IT gave you one")
        self.client_secret = QLineEdit(placeholderText="Client secret, if any", echoMode=QLineEdit.EchoMode.Password)
        self.client_id.setMinimumWidth(300)
        self.form.add(self.client_id, self.client_secret)
        self.name = QLineEdit(placeholderText="A name, like Handbook")
        self.name.setMaxLength(40)
        self.name.setMinimumWidth(300)
        save = QPushButton("Add", objectName="start", cursor=Qt.CursorShape.PointingHandCursor)
        save.clicked.connect(self.add_pasted)
        cancel = QPushButton("Cancel", objectName="cancel", cursor=Qt.CursorShape.PointingHandCursor)
        cancel.clicked.connect(lambda: self.show_form(False))
        self.form.add(self.name, cancel, save)
        self.form_note = QLabel("", objectName="bad", wordWrap=True)
        self.form.box.addWidget(self.form_note)
        self.form.hide()
        v.addWidget(self.form)

        self.list = Group()
        v.addWidget(self.list)
        self.ready_title = QLabel("Ready to add", objectName="section")
        v.addWidget(self.ready_title)
        self.ready = Group()
        v.addWidget(self.ready)
        v.addStretch(1)
        self.refresh()

    # --- showing ---------------------------------------------------------------------------------------------

    def refresh(self) -> None:
        """Rebuild the list from the files, as they are now."""
        for group in (self.list, self.ready):
            while group.box.count():
                item = group.box.takeAt(0)
                if widget := item.widget():
                    widget.setParent(None)
                    widget.deleteLater()
            group.rows.clear()
        found, problem, can_add = sources.entries()
        self.entries = {e.name: e for e in found}
        self.can_add = can_add
        if problem:
            self.problem.setText(problem)
        self.problem.setVisible(bool(problem))
        self.add_btn.setVisible(can_add and self.form.isHidden())
        self.locked_note.setVisible(not can_add and not problem)
        for entry in found:
            self.list.add(*self._row(entry))
            self._want_icon(entry.name, entry.spec)
        if not found:
            self.list.add(QLabel("No servers yet. Add one, or pick a ready one below.", objectName="muted"))
        names = {e.name.lower() for e in found}
        ready = [r for r in READY if r[0].lower() not in names] if can_add else []
        for title, about, spec in ready:
            add = QPushButton("Add", objectName="link", cursor=Qt.CursorShape.PointingHandCursor)
            add.clicked.connect(lambda _=False, t=title, s=spec: self.add_ready(t, s))
            self.ready.add(self._described(title, about), add)
            self._want_icon(title, spec)
        self.ready.setVisible(bool(ready))
        self.ready_title.setVisible(bool(ready))

    def _described(self, title: str, *lines: str | QLabel) -> QWidget:
        """The icon, then the name and the lines under it."""
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        image = QLabel()
        image.setFixedSize(ICON, ICON)
        image.setPixmap(picture(title, self.icons.get(title)))
        image.setAccessibleName(f"icon:{title}")
        row.addWidget(image, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(1)
        text.addWidget(QLabel(title, objectName="call_title"))
        for line in lines:
            text.addWidget(line if isinstance(line, QLabel) else QLabel(line, objectName="muted"))
        row.addLayout(text, 1)
        return holder

    def _row(self, entry: sources.Entry) -> list[QWidget]:
        status = self.state.get(entry.name, False)  # False: not checked yet
        kind = "muted"
        if entry.ignored:
            said = "Not used: your organization's server list wins"
        elif entry.name in self.signing:
            said = "Waiting for you to sign in, in your browser…"
        elif status is False:
            said = "Not checked"
        elif status is None:
            said = "Checking…"
        else:
            said, kind = status.text, "ok" if status.ok else ("muted" if status.sign_in or status.search else "bad")
        state = QLabel(said, objectName=kind)
        state.setAccessibleName(f"state:{entry.name}")
        controls: list[QWidget] = [self._described(entry.name, entry.where, state)]
        if entry.company:
            controls.append(QLabel("Set by your organization", objectName="muted"))

        def button(text: str, action, tip: str = "") -> None:
            widget = QPushButton(text, objectName="link", cursor=Qt.CursorShape.PointingHandCursor)
            widget.setToolTip(tip)
            widget.clicked.connect(lambda _=False: action(entry.name))
            controls.append(widget)

        if entry.ignored:
            return controls
        if entry.name in self.signing:
            button("Cancel", self.cancel_sign_in)
        elif status and status.sign_in:
            button("Sign in", self.sign_in, "Opens your browser: you sign in there, never in Murmury")
        elif entry.spec.get("url") and sources.signed_in(entry.name, entry.spec):
            button("Sign out", self.sign_out, "Forget this sign-in on this computer")
        if status and status.search and not entry.company:
            button("Change lookup" if entry.spec.get("tools") else "Choose lookup", self.choose_lookup,
                   "What Murmury searches this server for before each call")
        button("Check", self.check, "Connect to the server and count what Murmury can read"
               + (" (this starts its program on your computer)" if "command" in entry.spec
                  and "url" not in entry.spec else ""))
        if not entry.company:
            button("Remove", self.remove)
        return controls

    def showEvent(self, event):
        """Opening the page checks the servers over the network; a server that is a program waits for Check."""
        super().showEvent(event)
        for name, entry in getattr(self, "entries", {}).items():
            if name not in self.state and not entry.ignored and entry.spec.get("url"):
                self.check(name)

    # --- icons -----------------------------------------------------------------------------------------------

    def _want_icon(self, name: str, spec: dict, server_icons: list | None = None) -> None:
        key = f"{name}\n{spec.get('url') or spec.get('command')}\n{bool(server_icons)}"
        if key in self.icon_asked:
            return
        self.icon_asked.add(key)

        def run() -> None:
            data = sources.icon(spec, server_icons)
            try:
                self.events.icon.emit(name, data)
            except RuntimeError:  # the window was closed meanwhile
                pass

        threading.Thread(target=run, daemon=True).start()

    def _icon(self, name: str, data: bytes | None) -> None:
        if data is None and self.icons.get(name):
            return
        self.icons[name] = data
        for label in self.findChildren(QLabel):
            if label.accessibleName() == f"icon:{name}":
                label.setPixmap(picture(name, data))

    # --- acting ----------------------------------------------------------------------------------------------

    def check(self, name: str) -> None:
        entry = self.entries.get(name)
        if not entry or (name in self.state and self.state[name] is None):
            return
        self.state[name] = None
        self.refresh()

        def run() -> None:
            status = sources.check(name, entry.spec)
            try:
                self.events.checked.emit(name, status)
            except RuntimeError:  # the window was closed while the server answered
                pass

        threading.Thread(target=run, daemon=True).start()

    def _checked(self, name: str, status: sources.Status) -> None:
        self.state[name] = status
        entry = self.entries.get(name)
        if entry and status.icons:
            self._want_icon(name, entry.spec, status.icons)
        if name in self.setting_up:  # a ready server just added: carry on with its next step, unasked
            if status.sign_in:
                self.refresh()
                self.sign_in(name)
                return
            self.setting_up.discard(name)
            if status.search and not (entry and entry.spec.get("tools")):
                self.refresh()
                self.choose_lookup(name)
                return
        self.refresh()

    def sign_in(self, name: str) -> None:
        entry = self.entries.get(name)
        status = self.state.get(name)
        if not entry or name in self.signing:
            return
        cancel = threading.Event()
        self.signing[name] = cancel
        self.refresh()

        def run() -> None:
            from .mcp_oauth import SignInError

            try:
                sources.sign_in(name, entry.spec, status.challenge if status else "", self.open_browser, cancel)
                problem = ""
            except SignInError as error:
                problem = str(error)
            except Exception as error:  # noqa: BLE001 (shown to the person, never a crash)
                problem = f"Sign-in failed: {error}"
            try:
                self.events.signed.emit(name, problem)
            except RuntimeError:
                pass

        threading.Thread(target=run, daemon=True).start()

    def _signed(self, name: str, problem: str) -> None:
        self.signing.pop(name, None)
        if problem:
            self.setting_up.discard(name)
            self.state[name] = sources.Status(False, problem[:1].upper() + problem[1:200], sign_in=True,
                                              challenge=getattr(self.state.get(name), "challenge", ""))
            self.refresh()
            return
        self.state.pop(name, None)
        self.check(name)

    def cancel_sign_in(self, name: str) -> None:
        if event := self.signing.get(name):
            event.set()

    def sign_out(self, name: str) -> None:
        sources.sign_out(name)
        self.state.pop(name, None)
        self.check(name)

    def choose_lookup(self, name: str) -> None:
        status = self.state.get(name)
        if not status or not status.search:
            return
        topic = self.ask(name)
        if topic is None:
            return
        tool, argument = status.search[0]
        try:
            sources.set_lookups(name, [sources.lookup(name, tool, topic, argument)])
        except (ValueError, OSError) as error:
            self.problem.setText(str(error))
            self.problem.show()
            return
        self.state.pop(name, None)
        self.refresh()
        self.check(name)

    def show_form(self, show: bool) -> None:
        self.form.setVisible(show)
        self.add_btn.setVisible(not show and self.can_add)
        self.form_note.setText("")
        if show:
            self.paste.setFocus()
        else:
            for field in (self.paste, self.name, self.client_id, self.client_secret):
                field.clear()
            self.refresh()

    def add_pasted(self) -> None:
        try:
            servers = sources.parse(self.paste.toPlainText(), self.name.text())
            if client := self.client_id.text().strip():
                if len(servers) != 1 or not next(iter(servers.values())).get("url"):
                    raise ValueError("A client ID goes with one server that has an address")
                oauth = {"clientId": client}
                if secret := self.client_secret.text().strip():
                    oauth["clientSecret"] = secret
                next(iter(servers.values()))["oauth"] = oauth
        except ValueError as error:
            self.form_note.setText(str(error))
            return
        if self.add_servers(servers):
            self.show_form(False)

    def add_servers(self, servers: dict[str, dict]) -> bool:
        programs = sources.runs_programs(servers)
        if programs and not self.confirm(programs):
            return False
        try:
            added = sources.add(servers)
        except (ValueError, OSError) as error:
            if not self.form.isHidden():
                self.form_note.setText(str(error))
            else:
                self.problem.setText(str(error))
                self.problem.show()
            return False
        self.refresh()
        for name in added:
            if servers[name].get("url"):
                self.check(name)
        return True

    def add_ready(self, title: str, spec: dict) -> bool:
        self.setting_up.add(title)
        if self.add_servers({title: dict(spec)}):
            return True
        self.setting_up.discard(title)
        return False

    def remove(self, name: str) -> None:
        self.cancel_sign_in(name)
        try:
            sources.remove(name)
        except (ValueError, OSError) as error:
            self.problem.setText(str(error))
            self.problem.show()
            return
        self.state.pop(name, None)
        self.refresh()

    def _ask(self, name: str) -> str | None:
        from PySide6.QtWidgets import QInputDialog

        topic, ok = QInputDialog.getText(self, f"What to look up in {name}",
                                         f"Before each call, Murmury searches {name} for these words and reads "
                                         "what it finds.\nFor example: pricing, onboarding, Acme account")
        return topic if ok else None

    def _confirm(self, programs: list[str]) -> bool:
        listed = "\n".join(f"• {p}" for p in programs)
        answer = QMessageBox.question(
            self, "Run a program on this computer?",
            f"This server is a program Murmury starts on your computer before each call:\n\n{listed}\n\n"
            "Add it only if you trust where it comes from.")
        return answer == QMessageBox.StandardButton.Yes
