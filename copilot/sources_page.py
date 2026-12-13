"""The Sources page of the Control center (#201): the MCP servers Murmury reads company documents from.

Each server shows where it comes from (yours, or set by your organization), whether it connects, and what Murmury
can read from it. Servers are added by pasting an address or the server's JSON, or from a short list of ready ones,
and removed with one click. The logic is in connectors/sources.py; this file is only the screen.
"""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Qt, Signal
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

# Ready servers that work without signing in: (name, what it is, settings, the read-only search tool to run before
# each call, or None when the server lists its documents itself). Sign-in (Microsoft 365, Google, Notion) comes in a
# later step of #201.
READY = [
    ("Microsoft Learn", "Microsoft's official documentation, searched before each call",
     {"url": "https://learn.microsoft.com/api/mcp"}, "microsoft_docs_search"),
]


class _Checks(QObject):
    done = Signal(str, bool, str)  # server name, ok, text: emitted from a worker thread, shown on the screen's


class SourcesPage(QWidget):
    def __init__(self, confirm=None, ask=None):
        super().__init__()
        self.confirm = confirm or self._confirm  # asks before adding a server that runs a program
        self.ask = ask or self._ask  # asks what a ready server should look up
        self.state: dict[str, tuple[bool | None, str]] = {}  # name -> (ok, text); None while checking
        self.checks = _Checks()
        self.checks.done.connect(self._checked)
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
        self.name = QLineEdit(placeholderText="A name, like Handbook")
        self.name.setMaxLength(40)
        self.name.setMinimumWidth(260)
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
        self.problem.setText(problem or "")
        self.problem.setVisible(bool(problem))
        self.add_btn.setVisible(can_add and self.form.isHidden())
        self.locked_note.setVisible(not can_add and not problem)
        for entry in found:
            self.list.add(*self._row(entry))
        if not found:
            self.list.add(QLabel("No servers yet. Add one, or pick a ready one below.", objectName="muted"))
        names = {e.name.lower() for e in found}
        ready = [r for r in READY if r[0].lower() not in names] if can_add else []
        for title, about, spec, tool in ready:
            text = QWidget()
            lines = QVBoxLayout(text)
            lines.setContentsMargins(0, 0, 0, 0)
            lines.setSpacing(1)
            lines.addWidget(QLabel(title, objectName="call_title"))
            lines.addWidget(QLabel(about, objectName="muted"))
            add = QPushButton("Add", objectName="link", cursor=Qt.CursorShape.PointingHandCursor)
            add.clicked.connect(lambda _=False, t=title, s=spec, k=tool: self.add_ready(t, s, k))
            self.ready.add(text, add)
        self.ready.setVisible(bool(ready))
        self.ready_title.setVisible(bool(ready))

    def _row(self, entry: sources.Entry) -> list[QWidget]:
        text = QWidget()
        lines = QVBoxLayout(text)
        lines.setContentsMargins(0, 0, 0, 0)
        lines.setSpacing(1)
        lines.addWidget(QLabel(entry.name, objectName="call_title"))
        where = QLabel(entry.where, objectName="muted")
        lines.addWidget(where)
        ok, said = self.state.get(entry.name, (None, ""))
        if entry.ignored:
            status = "Not used: your organization's server list wins"
        elif entry.name not in self.state:
            status = "Not checked"
        else:
            status = "Checking…" if ok is None else said
        state = QLabel(status, objectName={True: "ok", False: "bad"}.get(ok, "muted"))
        state.setAccessibleName(f"state:{entry.name}")
        lines.addWidget(state)
        controls: list[QWidget] = [text]
        if entry.company:
            controls.append(QLabel("Set by your organization", objectName="muted"))
        if not entry.ignored:
            check = QPushButton("Check", objectName="link", cursor=Qt.CursorShape.PointingHandCursor)
            check.setToolTip("Connect to the server and count what Murmury can read"
                             + (" (this starts its program on your computer)" if "command" in entry.spec
                                and "url" not in entry.spec else ""))
            check.clicked.connect(lambda _=False, n=entry.name: self.check(n))
            controls.append(check)
        if not entry.company:
            remove = QPushButton("Remove", objectName="link", cursor=Qt.CursorShape.PointingHandCursor)
            remove.clicked.connect(lambda _=False, n=entry.name: self.remove(n))
            controls.append(remove)
        return controls

    def showEvent(self, event):
        """Opening the page checks the servers over the network; a server that is a program waits for Check."""
        super().showEvent(event)
        for name, entry in getattr(self, "entries", {}).items():
            if name not in self.state and not entry.ignored and entry.spec.get("url"):
                self.check(name)

    # --- acting ----------------------------------------------------------------------------------------------

    def check(self, name: str) -> None:
        entry = self.entries.get(name)
        if not entry or self.state.get(name, (True,))[0] is None:
            return
        self.state[name] = (None, "")
        self.refresh()

        def run() -> None:
            status = sources.check(name, entry.spec)
            try:
                self.checks.done.emit(name, status.ok, status.text)
            except RuntimeError:  # the window was closed while the server answered
                pass

        threading.Thread(target=run, daemon=True).start()

    def _checked(self, name: str, ok: bool, text: str) -> None:
        self.state[name] = (ok, text)
        self.refresh()

    def show_form(self, show: bool) -> None:
        self.form.setVisible(show)
        self.add_btn.setVisible(not show and self.can_add)
        self.form_note.setText("")
        if show:
            self.paste.setFocus()
        else:
            self.paste.clear()
            self.name.clear()
            self.refresh()

    def add_pasted(self) -> None:
        try:
            servers = sources.parse(self.paste.toPlainText(), self.name.text())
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

    def add_ready(self, title: str, spec: dict, tool: str | None) -> bool:
        spec = dict(spec)
        if tool:
            topic = self.ask(title)
            if topic is None:
                return False
            try:
                spec["tools"] = [sources.lookup(title, tool, topic)]
            except ValueError as error:
                self.problem.setText(str(error))
                self.problem.show()
                return False
        return self.add_servers({title: spec})

    def remove(self, name: str) -> None:
        try:
            sources.remove(name)
        except (ValueError, OSError) as error:
            self.problem.setText(str(error))
            self.problem.show()
            return
        self.state.pop(name, None)
        self.refresh()

    def _ask(self, title: str) -> str | None:
        from PySide6.QtWidgets import QInputDialog

        topic, ok = QInputDialog.getText(self, f"Add {title}", f"What should Murmury look up in {title} before "
                                         "each call? For example: Microsoft 365 licensing, Teams Rooms")
        return topic if ok else None

    def _confirm(self, programs: list[str]) -> bool:
        listed = "\n".join(f"• {p}" for p in programs)
        answer = QMessageBox.question(
            self, "Run a program on this computer?",
            f"This server is a program Murmury starts on your computer before each call:\n\n{listed}\n\n"
            "Add it only if you trust where it comes from.")
        return answer == QMessageBox.StandardButton.Yes
