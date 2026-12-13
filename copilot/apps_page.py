"""The Apps page of the home screen (issue #201, step 3): whether other apps can follow the call, and the apps the
person allowed, each with what it may do, when it last connected, and Remove.

The switches are built by SetupDialog.build_apps, as before; this page holds them and the list. The list is the
same setting the call reads when it starts (mcp_server/allowed_apps), so Remove takes effect from the next call:
the app is asked about again the first time it connects. Nothing about the calls themselves is kept here, only the
apps' names and when each last connected.
"""

import json
from collections.abc import Callable
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from .setup import Group, settings_store

ALLOWED = "mcp_server/allowed_apps"
LAST_SEEN = "mcp_server/last_seen"


def _read(key: str, kind: type):
    try:
        value = json.loads(settings_store().value(key, "") or ("[]" if kind is list else "{}"))
    except (TypeError, ValueError):
        return kind()
    return value if isinstance(value, kind) else kind()


def allowed() -> list[str]:
    return sorted(app for app in _read(ALLOWED, list) if isinstance(app, str))


def last_seen() -> dict[str, str]:
    return {k: v for k, v in _read(LAST_SEEN, dict).items() if isinstance(k, str) and isinstance(v, str)}


def remember_seen(apps: list[str], now: datetime | None = None) -> None:
    """The apps reading the call now: their time is kept, so the Apps page can say when each last connected."""
    if not apps:
        return
    seen = last_seen()
    at = (now or datetime.now()).isoformat(timespec="minutes")
    seen.update(dict.fromkeys(apps, at))
    settings_store().setValue(LAST_SEEN, json.dumps(seen, sort_keys=True))


def forget(app: str) -> None:
    """Remove: the app is no longer allowed and its time is dropped. It is asked about again next time."""
    settings_store().setValue(ALLOWED, json.dumps([a for a in allowed() if a != app]))
    seen = last_seen()
    seen.pop(app, None)
    settings_store().setValue(LAST_SEEN, json.dumps(seen, sort_keys=True))


def when(iso: str | None, now: datetime | None = None) -> str:
    if not iso:
        return "Not connected yet"
    try:
        at = datetime.fromisoformat(iso)
    except ValueError:
        return "Not connected yet"
    now = now or datetime.now()
    if at.date() == now.date():
        return f"Last connected today at {at:%H:%M}"
    return f"Last connected {at.day} {at:%b %Y}"


class AppsPage(QWidget):
    def __init__(self, switches: Group, may: Callable[[], str]):
        """`switches` holds the rows built by SetupDialog.build_apps; `may()` says what apps may do now."""
        super().__init__()
        self.may = may
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        v.addWidget(QLabel("Apps", objectName="title"))
        v.addWidget(QLabel("Claude Code, Cursor or your own agent, on this computer, can follow your calls. Each app "
                           "asks you the first time it connects; nothing it reads is saved.", objectName="muted",
                           wordWrap=True))
        v.addWidget(switches)
        v.addWidget(QLabel("Allowed apps", objectName="section"))
        self.list = Group()
        v.addWidget(self.list)
        v.addStretch(1)
        self.refresh()

    def refresh(self) -> None:
        while self.list.box.count():
            item = self.list.box.takeAt(0)
            if widget := item.widget():
                widget.setParent(None)
                widget.deleteLater()
        self.list.rows.clear()
        apps, seen = allowed(), last_seen()
        if not apps:
            self.list.add(QLabel("None yet. The first time an app connects during a call, Murmury asks you to "
                                 "allow it.", objectName="muted", wordWrap=True), stretch=True)
            return
        may = self.may()
        for app in apps:
            holder = QWidget()
            text = QVBoxLayout(holder)
            text.setContentsMargins(0, 0, 0, 0)
            text.setSpacing(1)
            text.addWidget(QLabel(app, objectName="call_title"))
            detail = QLabel(f"{may} · {when(seen.get(app))}", objectName="muted")
            detail.setAccessibleName(f"app:{app}")
            text.addWidget(detail)
            remove = QPushButton("Remove", objectName="link", cursor=Qt.CursorShape.PointingHandCursor)
            remove.setToolTip(f"{app} is asked about again the next time it connects")
            remove.clicked.connect(lambda _=False, a=app: self.remove(a))
            self.list.add(holder, remove)

    def remove(self, app: str) -> None:
        forget(app)
        self.refresh()
