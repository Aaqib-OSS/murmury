"""The floating window: always on top, movable and resizable, hidden from screen sharing.

    uv run python -m copilot.app --docs plan.pdf model.xlsx --situation "a seed pitch to an investor"

Without --docs, a file dialog asks for the documents. Nothing is saved.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import threading
import time
from pathlib import Path, PurePosixPath
from urllib.parse import parse_qs, quote, urlsplit

from PySide6.QtCore import QObject, QPoint, QRect, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenuBar, QPushButton,
                               QScrollArea, QSizeGrip, QVBoxLayout, QWidget)

from . import managed, material, mcp_server
from . import connectors
from . import providers
from .answer import PreparedCopilot
from .openai_copilot import OpenAICopilot
from .listen import AudioHelperError, StreamingTranscriber
from . import theme
from .chrome import AppearanceButton, TrafficLights
from .hotkeys import HotKeyError, HotKeys
from .pipeline import respond
from .viewer import SourceViewer, after_name
from .setup import settings_store

JOIN_SECONDS = 6.0  # a line this soon after the last one continues the same question

STYLE = """
#panel { background: $glass; border: 1px solid $panel_border; border-radius: 12px; }
QLabel { color: $text; }
#bar { color: $secondary; font-size: 11px; }
#heard { color: $secondary; font-size: 12px; border-left: 2px solid $accent; padding-left: 8px; }
#question { color: $text; font-size: 14px; font-weight: 600; }
#keys { color: $tertiary; font-size: 11px; }
QScrollArea, #cards { background: transparent; border: none; }
#card { background: $card; border: 1px solid $card_border; border-radius: 8px; }
#cardq { color: $secondary; font-size: 12px; font-weight: 400; border-left: 2px solid $quote_bar; padding-left: 8px; }
#carda { color: $text; font-size: 14px; }
#cardmeta { color: $tertiary; font-size: 11px; }
#notice { background: $card; border: 1px solid $card_border; border-radius: 6px; }
#noticetext { color: $secondary; font-size: 11px; }
#noticelink { color: $link; font-size: 11px; padding: 0 2px; }
#noticelink:hover { color: $link_hover; }
#noticeclose { color: $tertiary; font-size: 12px; padding: 0 2px; }
#noticeclose:hover { color: $text; }
QLineEdit { background: $input; border: 1px solid $input_border; border-radius: 6px; color: $text; padding: 4px 8px; }
QPushButton { background: transparent; border: none; color: $secondary; font-size: 13px; padding: 0 4px; }
QPushButton:hover { color: $link; }
"""

REF = re.compile(r"\[([^\]]{1,60})\]\s*$")


def source_index(reference: str, paths: list[Path]) -> int | None:
    """Resolve a citation only when its document is unambiguous.
    The prompt gives names escaped (material.as_prompt), so a tag may echo 'Offer &quot;final&quot;.pdf':
    it matches the file as written, or once unescaped."""
    if len(paths) == 1:
        return 0
    names = [PurePosixPath(str(path).replace("\\", "/")).name for path in paths]
    for tag in dict.fromkeys((reference, html.unescape(reference))):
        for index, name in enumerate(names):
            if after_name(tag, name) is not None:
                return index
    return None


def parse_source_link(link: str) -> tuple[int, str, str] | None:
    """The file index, the tag text and the fact line in a source link, or None if the link is not one of ours.
    The tag and the line are only text to look for; the file is always chosen by the index."""
    parts = urlsplit(link)
    if parts.scheme != "murmury-source" or not parts.path.isdecimal():
        return None
    query = parse_qs(parts.query)
    return int(parts.path), query.get("tag", [""])[0], query.get("line", [""])[0]


MAX_LINES = 3  # fact lines a card shows under the SAY line: the answer style's limit, set at start
ANSWERED = threading.Event()  # set once a card is shown: the next setup screen may then ask for a star
FORMAT = "talking"  # the answer style's format: "script" lines show as one paragraph, the others as bullets


def card_lines(text: str) -> list[str]:
    """The lines a card shows: the SAY line and at most MAX_LINES facts.
    Closing remarks and stray text are dropped. Copy uses the same lines."""
    lines, say, facts = [], False, 0
    for line in text.splitlines():
        line = line.strip()
        if not line or not (line.upper().startswith("SAY:") or line[0] in "-•*"):
            continue
        if line.upper().startswith("SAY:"):
            if say:
                continue
            say = True
        else:
            if facts >= (MAX_LINES if say else MAX_LINES + 1):
                break
            facts += 1
        lines.append(line)
    return lines


def answer_html(text: str, source_paths: list[Path] | None = None) -> str:
    """The SAY line large and bold; the facts as bullets with their source as a small tag."""
    c = theme.palette()
    head, items = "", []
    for line in card_lines(text):
        if line.upper().startswith("SAY:"):
            head = f'<p style="font-size:15px; font-weight:600; color:{c['text']}; margin:0 0 6px 0;">{html.escape(line[4:].strip(), quote=False)}</p>'
            continue
        line = line.lstrip("-•* ").strip()
        ref = REF.search(line)
        body = html.escape(line[: ref.start()].strip() if ref else line)
        plain = html.unescape(body)
        label = re.match(r"^([A-Za-z0-9][\w /&'’-]{0,40}):\s", plain)
        rest = plain[label.end():] if label else plain
        # the one number of the line stands out, so the eye finds it first. quote=False: an apostrophe
        # escaped as &#x27; would put digits inside the text, and the number below would match them
        rest = html.escape(rest, quote=False)
        rest = re.sub(r"([€$£]?\d[\d.,]*\s?(?:%|×|(?:x|m|bn|k|million|billion)\b)?)", rf'<b style="color:{c["text"]};">\1</b>', rest, count=1)
        body = (f'<b style="color:{c["text"]};">{html.escape(label.group(1), quote=False)}:</b> ' if label else "") + rest
        index = source_index(ref.group(1), source_paths or []) if ref else None
        tag_text = (f'&nbsp;{html.escape(ref.group(1), quote=False)}&nbsp;' if ref else "")
        if index is not None:
            href = f"murmury-source:{index}?tag={quote(ref.group(1), safe='')}&line={quote(plain, safe='')}"
            tag = (f' <a href="{html.escape(href)}" style="color:{c["link"]}; text-decoration:underline;">'
                   f'<span style="background:{c["tag_bg"]}; font-size:11px;">{tag_text}</span></a>')
        else:
            tag = (f' <span style="color:{c["tag_fg"]}; background:{c["tag_bg"]}; font-size:11px;">{tag_text}</span>'
                   if ref else "")
        items.append((body, tag))
    if FORMAT == "script":  # one paragraph, read on from the SAY line
        text = " ".join(f"{body}{'' if body.rstrip().endswith(('.', '!', '?')) else '.'}{tag}" for body, tag in items)
        return head + (f'<p style="margin:0; color:{c['text']}; line-height:140%;">{text}</p>' if items else "")
    rows = "".join(f'<li style="margin-bottom:4px; color:{c['text']};">{body}{tag}</li>' for body, tag in items)
    return head + (f'<ul style="margin-left:-20px; margin-top:0;">{rows}</ul>' if items else "")


def force_light_appearance() -> None:
    """Murmury is designed light; native controls would turn dark in Dark Mode on its white panels."""
    try:
        from AppKit import NSAppearance, NSApplication
        NSApplication.sharedApplication().setAppearance_(NSAppearance.appearanceNamed_("NSAppearanceNameAqua"))
    except Exception:
        pass


def _configure_macos(widget: QWidget, hide_from_capture: bool = True) -> bool:
    """Keep the window visible when another app is in front, on every Space and over full-screen apps,
    and (unless testing) out of screen sharing and screenshots. Returns whether it is hidden from capture."""
    try:
        import objc
        from AppKit import (NSFloatingWindowLevel, NSWindowCollectionBehaviorCanJoinAllSpaces,
                            NSWindowCollectionBehaviorFullScreenAuxiliary, NSWindowSharingNone,
                            NSWindowSharingReadOnly)

        window = objc.objc_object(c_void_p=int(widget.winId())).window()
        window.setHidesOnDeactivate_(False)  # a Qt tool window is a panel, which macOS hides on app switch
        window.setLevel_(NSFloatingWindowLevel)
        window.setCollectionBehavior_(NSWindowCollectionBehaviorCanJoinAllSpaces
                                      | NSWindowCollectionBehaviorFullScreenAuxiliary)
        window.setSharingType_(NSWindowSharingNone if hide_from_capture else NSWindowSharingReadOnly)
        return window.sharingType() == NSWindowSharingNone
    except Exception:
        return False


WDA_NONE = 0x0
WDA_EXCLUDEFROMCAPTURE = 0x11  # Windows 10 version 2004 and later


def _set_display_affinity(hwnd: int, flag: int) -> bool:
    """Call SetWindowDisplayAffinity on a window handle. False if Windows refuses (for example before 10 2004)."""
    import ctypes
    user32 = ctypes.windll.user32
    user32.SetWindowDisplayAffinity.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    user32.SetWindowDisplayAffinity.restype = ctypes.c_int
    return bool(user32.SetWindowDisplayAffinity(hwnd, flag))


def _configure_windows(widget: QWidget, hide_from_capture: bool = True) -> bool:
    """Exclude the window from screen capture on Windows. Returns whether it is hidden from capture."""
    try:
        flag = WDA_EXCLUDEFROMCAPTURE if hide_from_capture else WDA_NONE
        done = _set_display_affinity(int(widget.winId()), flag)
        return done and hide_from_capture
    except Exception:
        return False


def configure_native_window(widget: QWidget, hide_from_capture: bool = True) -> bool:
    """Set up the window for this platform and (unless testing) hide it from screen sharing and screenshots.
    Returns whether it is hidden from capture."""
    if sys.platform == "win32":
        return _configure_windows(widget, hide_from_capture)
    return _configure_macos(widget, hide_from_capture)


def make_viewer(hide_from_capture: bool = True) -> tuple[SourceViewer, bool]:
    """The source viewer, set up for this platform before its first show, so not a single frame of it reaches a
    shared screen. It is reused for every click: hiding keeps its native window and this setup. Returns the viewer
    and whether it is hidden from capture."""
    viewer = SourceViewer()
    return viewer, configure_native_window(viewer, hide_from_capture)


class Bridge(QObject):
    status = Signal(str)
    warning = Signal(str)
    heard = Signal(str)
    card = Signal(int, str)  # create or update the card for a question
    answer = Signal(int, str)  # the card's answer so far
    meta = Signal(int, str)  # the card's timing line
    timing = Signal(str)  # status bar after an answer
    hotkey = Signal(str)  # a global hotkey was pressed: "ask" or "clear"
    sources = Signal(object)  # selected document paths, used to resolve source tags
    loaded = Signal(object)  # the loaded documents (material.Source), in the same order as `sources`
    access = Signal(str)  # another app asks to read the call (mcp_server.Access): the window asks the person
    apps = Signal()  # the apps reading the call may have changed
    added = Signal(int, str, str)  # another app added material: its id, the app, the title


class Window(QWidget):
    def restore_window_position(self) -> None:
        """Put the window where it was left, unless that spot is no longer on a screen."""
        from .setup import settings_store

        saved = settings_store().value("window_geometry")
        if isinstance(saved, QPoint):
            window = QRect(saved, self.size())
            if any(screen.availableGeometry().intersects(window) for screen in QApplication.screens()):
                self.move(saved)
                return
        screen = QApplication.primaryScreen()
        if screen:
            self.move(screen.availableGeometry().topRight() - QPoint(470, -40))

    def save_window_position(self) -> None:
        """Remember where the window is, for the next call."""
        from .setup import settings_store

        settings = settings_store()
        settings.setValue("window_geometry", self.pos())
        settings.sync()

    def __init__(self, bridge: Bridge, ask):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("Murmury")
        self.resize(430, 330)
        self.drag: QPoint | None = None
        self.ask = ask
        self.source_paths: list[Path] = []
        self.loaded: list[material.Source] = []  # the documents' text, in the order of source_paths
        self.viewer: SourceViewer | None = None  # set by main(); without it, sources open in their own app
        self.restore_window_position()

        panel = QFrame(self, objectName="panel")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(panel)
        box = QVBoxLayout(panel)
        box.setContentsMargins(14, 10, 14, 8)
        box.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(10)
        lights = TrafficLights()
        lights.close_clicked.connect(QApplication.quit)
        lights.minimize_clicked.connect(self.toggle_compact)
        lights.zoom_clicked.connect(self.toggle_zoom)
        top.addWidget(lights)
        self.bar = QLabel("Starting…", objectName="bar")
        top.addWidget(self.bar, 1)
        top.addWidget(AppearanceButton())
        box.addLayout(top)
        self.compact, self.zoomed, self.normal_size = False, False, None

        self.heard = QLabel("", objectName="heard", wordWrap=True)
        self.heard.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.cards: dict[int, tuple[QFrame, QLabel, QLabel, QLabel]] = {}
        self.plain: dict[int, str] = {}  # each card's answer as text, for Copy
        holder = QWidget(objectName="cards")
        self.stack = QVBoxLayout(holder)
        self.stack.setContentsMargins(0, 0, 4, 0)
        self.stack.setSpacing(8)
        self.stack.addStretch(1)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(holder)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.input = QLineEdit(placeholderText="Type a question and press Enter")
        self.input.hide()
        self.input.returnPressed.connect(self.ask_typed)
        keys = QHBoxLayout()
        keys.addWidget(QLabel("⌥Space ask · ⌥K clear · scroll for earlier answers", objectName="keys"), 1)
        copy_all = QPushButton("Copy all")
        copy_all.setCursor(Qt.CursorShape.PointingHandCursor)
        copy_all.clicked.connect(self.copy_all)
        keys.addWidget(copy_all)
        keys.addWidget(QSizeGrip(panel), 0, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight)
        box.addWidget(self.heard)
        # notice: reminder to tell others that Murmury is transcribing
        self.notice = QFrame(objectName="notice")
        nrow = QHBoxLayout(self.notice)
        nrow.setContentsMargins(8, 4, 8, 4)
        nrow.setSpacing(6)
        self.notice_text = QLabel("Let the others on the call know Murmury is transcribing.", objectName="noticetext")
        self.notice_dont_show = QPushButton("Don't show again", objectName="noticelink")
        self.notice_dont_show.setCursor(Qt.CursorShape.PointingHandCursor)
        self.notice_dont_show.clicked.connect(self.dismiss_notice_permanently)
        self.notice_close = QPushButton("✕", objectName="noticeclose")
        self.notice_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.notice_close.clicked.connect(self.dismiss_notice_session)
        nrow.addWidget(self.notice_text, 1)
        nrow.addWidget(self.notice_dont_show)
        nrow.addWidget(self.notice_close)
        box.addWidget(self.notice)
        # another app asks to read the call (mcp_server.py). The question sits in this window, which screen sharing
        # doesn't show; a dialog of its own would be a window the others on the call could see.
        self.mcp: mcp_server.Server | None = None
        self.asking: list[str] = []
        self.access_bar, self.access_text = self.notice_row(("Allow", lambda: self.answer_access(True)),
                                                            ("Deny", lambda: self.answer_access(False)))
        box.addWidget(self.access_bar)
        # the apps reading the call and the material they added: one compact line, its list opens below it
        self.apps_row, self.apps_text = self.notice_row(("Show", self.toggle_apps_list))
        self.apps_toggle = self.apps_row.findChild(QPushButton)
        box.addWidget(self.apps_row)
        self.apps_list = QFrame(objectName="notice")
        self.apps_list_box = QVBoxLayout(self.apps_list)
        self.apps_list_box.setContentsMargins(8, 2, 8, 2)
        self.apps_list_box.setSpacing(0)
        self.apps_list.hide()
        box.addWidget(self.apps_list)
        self.apps_open = False
        self.reading: list[str] = []
        self.apps_timer = QTimer(self, interval=10_000)  # an app idle for 2 minutes leaves the list
        self.apps_timer.timeout.connect(self.refresh_apps)
        bridge.access.connect(self.on_access)
        bridge.apps.connect(self.refresh_apps)
        # material other apps added, listed with the apps, each with Remove
        self.materials: AddedMaterial | None = None
        self.added: dict[int, tuple[str, str]] = {}  # number: (app, title)
        self.added_rows: dict[int, QWidget] = {}
        bridge.added.connect(self.on_added)
        self._notice_session_closed = False
        dismissed = settings_store().value("transcription_notice_dismissed") == "true"
        self.notice.setVisible(not dismissed)
        box.addWidget(self.scroll, 1)
        box.addWidget(self.input)
        self.keys = QWidget()
        self.keys.setLayout(keys)
        keys.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.keys)
        self.apply_theme()
        theme.watch(self.apply_theme)

        # in-window shortcuts; main() turns one off once its global hotkey is registered, so a key never fires twice
        self.shortcuts = {"ask": QShortcut(QKeySequence("Alt+Space"), self, self.toggle_input),
                          "clear": QShortcut(QKeySequence("Alt+K"), self, self.clear)}
        bridge.hotkey.connect(self.on_hotkey)

        self.warning_text = ""
        bridge.status.connect(self.set_status)
        bridge.warning.connect(self.set_warning)
        bridge.heard.connect(lambda t: self.heard.setText(f"them: {t}"))
        bridge.card.connect(self.on_card)
        bridge.answer.connect(self.on_answer)
        bridge.meta.connect(self.on_meta)
        bridge.timing.connect(self.set_status)
        bridge.sources.connect(self.set_source_paths)
        bridge.loaded.connect(self.set_loaded)

    def notice_row(self, *buttons) -> tuple[QFrame, QLabel]:
        """A hidden line in the notice's style: a text and its buttons."""
        row = QFrame(objectName="notice")
        line = QHBoxLayout(row)
        line.setContentsMargins(8, 4, 8, 4)
        line.setSpacing(6)
        text = QLabel("", objectName="noticetext", wordWrap=True)
        line.addWidget(text, 1)
        for label, action in buttons:
            button = QPushButton(label, objectName="noticelink")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(action)
            line.addWidget(button)
        row.hide()
        return row, text

    def set_mcp(self, server: mcp_server.Server, materials: AddedMaterial | None = None) -> None:
        self.mcp, self.materials = server, materials
        self.apps_timer.start()
        self.refresh_apps()

    def on_access(self, app: str) -> None:
        if app not in self.asking:
            self.asking.append(app)
        if self.compact:  # the question must be seen
            self.toggle_compact()
        self.show_access()

    def show_access(self) -> None:
        if self.asking:
            tools = self.mcp.tools if self.mcp else []
            what = ("the questions, the answers and what is said" if "transcript" in tools
                    else "the questions and answers")
            act = ", and to add material and ask questions" if "ask" in tools or "add_material" in tools else ""
            self.access_text.setText(f"{self.asking[0]} wants to read this call: {what}{act}.")
        self.access_bar.setVisible(bool(self.asking))

    def answer_access(self, allow: bool) -> None:
        if not self.asking:
            return
        app = self.asking.pop(0)
        if self.mcp and self.mcp.access:
            self.mcp.access.decide(app, allow)
        self.show_access()
        self.refresh_apps()

    def refresh_apps(self) -> None:
        from .apps_page import remember_seen

        self.reading = self.mcp.connected() if self.mcp else []
        remember_seen(self.reading)  # for "Last connected" on the Apps page; never what the app read
        self.show_apps()

    def apps_line(self) -> str:
        """The compact line: who reads the call and how much they added, like "2 apps · 1 added"."""
        parts = []
        if len(self.reading) == 1:
            parts.append(f"{self.reading[0]} is reading")
        elif self.reading:
            parts.append(f"{len(self.reading)} apps reading")
        if self.added:
            parts.append(f"{len(self.added)} added")
        return " · ".join(parts)

    def show_apps(self) -> None:
        """The line, and its list rebuilt: each app with Stop, each added material with Remove."""
        while self.apps_list_box.count():
            if widget := self.apps_list_box.takeAt(0).widget():
                widget.deleteLater()
        self.added_rows.clear()
        for name in self.reading:
            self.apps_list_box.addWidget(self.list_row(f"{name} is reading this call", "Stop",
                                                       lambda _=False, n=name: self.stop_app(n)))
        for number, (name, title) in self.added.items():
            row = self.list_row(f"{name} added \u201c{title}\u201d", "Remove",
                                lambda _=False, n=number: self.remove_added(n))
            self.added_rows[number] = row
            self.apps_list_box.addWidget(row)
        line = self.apps_line()
        self.apps_text.setText(line)
        shown = bool(line) and not self.compact
        self.apps_row.setVisible(shown)
        self.apps_list.setVisible(shown and self.apps_open)
        self.apps_toggle.setText("Hide" if self.apps_open else "Show")

    def list_row(self, text: str, action: str, slot) -> QWidget:
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 2, 0, 2)
        line.setSpacing(6)
        line.addWidget(QLabel(text, objectName="noticetext", wordWrap=True), 1)
        button = QPushButton(action, objectName="noticelink")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(slot)
        line.addWidget(button)
        return row

    def toggle_apps_list(self) -> None:
        self.apps_open = not self.apps_open
        self.show_apps()

    def on_added(self, number: int, app: str, title: str) -> None:
        self.added[number] = (app, title)
        self.show_apps()

    def remove_added(self, number: int) -> None:
        if self.materials:
            self.materials.remove(number)
        self.added.pop(number, None)
        self.show_apps()

    def stop_app(self, app: str) -> None:
        """Stop: the app is refused until Murmury restarts, and its connection ends."""
        if self.mcp:
            self.mcp.stop_app(app)
        self.refresh_apps()

    def stop_apps(self) -> None:
        for app in self.mcp.connected() if self.mcp else []:
            self.mcp.stop_app(app)
        self.refresh_apps()

    def set_source_paths(self, paths: list[Path]) -> None:
        self.source_paths = [Path(path) for path in paths]

    def set_loaded(self, sources: list[material.Source]) -> None:
        """The documents as material.py loaded them, in the order of source_paths: the viewer shows text files from them."""
        self.loaded = list(sources)

    def dismiss_notice_session(self) -> None:
        self._notice_session_closed = True
        self.notice.setVisible(False)

    def dismiss_notice_permanently(self) -> None:
        settings_store().setValue("transcription_notice_dismissed", "true")
        self.notice.setVisible(False)

    def set_warning(self, warning: str) -> None:
        self.warning_text = warning
        if warning:
            self.bar.setText(f"{self.bar.text()} | {warning}")

    def set_status(self, status: str) -> None:
        if self.warning_text:
            status = f"{status} | {self.warning_text}"
        self.bar.setText(status)
        if "Listening" in status and not self._notice_session_closed and not self.compact:
            dismissed = settings_store().value("transcription_notice_dismissed") == "true"
            if not dismissed:
                self.notice.setVisible(True)

    def toggle_compact(self) -> None:
        """Yellow: fold to the status bar only (a floating panel cannot go to the Dock); again to unfold."""
        self.compact = not self.compact
        dismissed = settings_store().value("transcription_notice_dismissed") == "true"
        for w in (self.heard, self.scroll, self.keys):
            w.setVisible(not self.compact)
        self.refresh_apps()
        self.notice.setVisible(not self.compact and not self._notice_session_closed and not dismissed)
        if self.compact:
            self.normal_size = self.size()
            self.setMinimumHeight(0)
            self.resize(self.width(), 44)
        elif self.normal_size:
            self.resize(self.normal_size)

    def toggle_zoom(self) -> None:
        """Green: grow to most of the screen height and a little wider; again to go back."""
        if self.compact:
            self.toggle_compact()
        screen = self.screen().availableGeometry()
        if not self.zoomed:
            self.normal_size = self.size()
            self.resize(max(self.width(), 520), int(screen.height() * 0.8))
            self.move(self.x(), screen.top() + int(screen.height() * 0.1))
        elif self.normal_size:
            self.resize(self.normal_size)
        self.zoomed = not self.zoomed

    # drag anywhere on the window
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event):
        if self.drag is not None:
            self.move(event.globalPosition().toPoint() - self.drag)

    def mouseReleaseEvent(self, event):
        self.drag = None

    MAX_CARDS = 30  # older answers drop off; nothing is written to disk

    def apply_theme(self) -> None:
        self.setStyleSheet(theme.fill(STYLE))
        theme.refresh_native(self)
        for card, (_, _, label, _) in getattr(self, "cards", {}).items():  # answers carry inline colours
            if self.plain.get(card):
                label.setText(answer_html(self.plain[card], self.source_paths))

    def on_card(self, card: int, question: str) -> None:
        if card not in self.cards:
            frame = QFrame(objectName="card")
            inner = QVBoxLayout(frame)
            inner.setContentsMargins(10, 8, 10, 8)
            inner.setSpacing(4)
            q, a, meta = (QLabel("", objectName="cardq", wordWrap=True), QLabel("", objectName="carda", wordWrap=True),
                          QLabel("", objectName="cardmeta"))
            a.setTextFormat(Qt.TextFormat.RichText)
            for label in (q, a):  # text can be selected and copied
                label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            a.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction
                                      | Qt.TextInteractionFlag.TextSelectableByMouse)
            a.setOpenExternalLinks(False)
            a.linkActivated.connect(self.open_source)
            copy = QPushButton("Copy")
            copy.setCursor(Qt.CursorShape.PointingHandCursor)
            copy.clicked.connect(lambda _=False, c=card: self.copy_card(c))
            footer = QHBoxLayout()
            footer.addWidget(meta, 1)
            footer.addWidget(copy)
            inner.addWidget(q)
            inner.addSpacing(4)  # the question, quiet; then the answer, which is what the eye looks for
            inner.addWidget(a)
            inner.addLayout(footer)
            self.stack.insertWidget(0, frame)  # newest on top
            self.cards[card] = (frame, q, a, meta)
            for old in sorted(self.cards)[: max(0, len(self.cards) - self.MAX_CARDS)]:
                self.cards.pop(old)[0].deleteLater()
            self.scroll.verticalScrollBar().setValue(0)
        self.cards[card][1].setText(question)
        self.cards[card][2].setText("")

    def on_answer(self, card: int, text: str) -> None:
        if card in self.cards:
            self.cards[card][2].setText(answer_html(text, self.source_paths))
            self.plain[card] = text

    def open_source(self, link: str) -> None:
        """Show the cited passage in the viewer (PDF, Markdown or text), or open the file in its own app when the
        viewer cannot show it. The file is always chosen by index from the selected documents, never by a model path."""
        parsed = parse_source_link(link)
        if parsed is None:
            return
        index, tag, line = parsed
        if index >= len(self.source_paths):
            return
        path = self.source_paths[index]
        if not path.is_file():
            self.set_status(f"Source file is no longer available: {path.name}")
            return
        kind = self.loaded[index].kind if index < len(self.loaded) else None
        if self.viewer is not None and kind == "pdf":
            self.viewer.show_pdf(path, tag)
        elif self.viewer is not None and kind == "text":
            self.viewer.show_text(path, tag, line, self.loaded[index].text)
        elif not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self.set_status(f"Could not open {path.name}")

    def copy_card(self, card: int) -> None:
        if card in self.cards:
            question = self.cards[card][1].text()
            shown = "\n".join(card_lines(self.plain.get(card, "")))
            QApplication.clipboard().setText(f"{question}\n{shown}".strip())
            self.cards[card][3].setText(self.cards[card][3].text().split(" · copied")[0] + " · copied")

    def copy_all(self) -> None:
        """Copy every card, oldest first, as Markdown: question as heading, answer lines as bullets."""
        if not self.cards:
            return
        parts = []
        for card in sorted(self.cards):
            question = self.cards[card][1].text().strip()
            lines = card_lines(self.plain.get(card, ""))
            if not question and not lines:
                continue
            md = f"## {question}" if question else ""
            bullets = "\n".join(f"- {line[4:].strip() if line.upper().startswith('SAY:') else line.lstrip('-•* ').strip()}"
                                for line in lines)
            if md and bullets:
                parts.append(f"{md}\n\n{bullets}")
            elif md:
                parts.append(md)
            elif bullets:
                parts.append(bullets)
        text = "\n\n".join(parts).strip()
        if text:
            QApplication.clipboard().setText(text)
            self.set_status("Copied all")

    def on_meta(self, card: int, text: str) -> None:
        if card in self.cards:
            self.cards[card][3].setText(text)

    def on_hotkey(self, name: str) -> None:
        """A global hotkey, pressed while any app has focus. Runs on the main thread (it arrives as a Qt signal)."""
        if name == "ask":
            if not self.input.isVisible():  # opening the box: the typing has to land here, not in the call app
                bring_to_front()
                self.raise_()
            self.toggle_input()
        elif name == "clear":
            self.clear()

    def toggle_input(self) -> None:
        self.input.setVisible(not self.input.isVisible())
        if self.input.isVisible():
            self.activateWindow()
            self.input.setFocus()

    def ask_typed(self) -> None:
        text = self.input.text().strip()
        if text:
            self.input.clear()
            self.input.hide()
            self.ask(text)

    def clear(self) -> None:
        self.heard.setText("")
        for frame, *_ in self.cards.values():
            frame.deleteLater()
        self.cards.clear()
        mcp_server.CALL.clear()  # other apps lose what the person cleared


RUNS: dict[int, int] = {}  # card -> newest run; an older run for the same card stops updating it
CARDS = {"next": 0}


def new_card() -> int:
    CARDS["next"] += 1
    return CARDS["next"]


def run_answer(copilot: PreparedCopilot, bridge: Bridge, card: int, line: str, before: str, heard_at: float,
               by: str = "") -> None:
    """Answer one line on its card; `by` names the app that asked it (mcp_server ask), shown on the card."""
    run = RUNS[card] = RUNS.get(card, 0) + 1
    live = ""
    first = None
    for show in respond(copilot, line, before):
        if RUNS[card] != run:
            return
        if show.kind == "dropped":
            return
        if first is None:
            first = show.at - heard_at
            bridge.card.emit(card, line)
            mcp_server.CALL.question(card, line)
            ANSWERED.set()
        if show.kind == "prepared":
            bridge.answer.emit(card, show.text)
            mcp_server.CALL.answer(card, show.text)
        elif show.kind == "live-chunk":
            live += show.text
            bridge.answer.emit(card, live)
            mcp_server.CALL.answer(card, live)
        elif show.kind == "live-done":
            bridge.answer.emit(card, show.text)
            mcp_server.CALL.answer(card, show.text, done=True)
            copilot.remember(line, show.text)
            asked = f"asked by {by} · " if by else ""
            bridge.meta.emit(card, f"{time.strftime('%H:%M')} · {asked}first text {first:.2f}s after transcript")
            bridge.timing.emit("Listening · nothing saved")


def start(copilot_ready: threading.Event, holder: dict, bridge: Bridge, args) -> None:
    bridge.status.emit("Loading documents…")
    sources = material.load([Path(p) for p in args.docs])
    from .connectors import mcp, sqlite
    if mcp.register_configured():
        bridge.status.emit("Reading your MCP servers…")
    sqlite.register_configured()
    sources.extend(connectors.load_all())
    bridge.sources.emit([Path(p) for p in args.docs])
    bridge.loaded.emit(sources)

    warnings = [
        f"{source.name}: {source.warning}"
        for source in sources
        if source.warning
    ]

    if warnings:
        summary = "; ".join(warnings[:2])
        if len(warnings) > 2:
            summary += f"; and {len(warnings) - 2} more"
        bridge.warning.emit(summary)

    text = material.as_prompt(sources)
    company = managed.load()
    if company and not company.allows(args.provider):  # the setup screen enforces it too; this is the last check
        bridge.status.emit(company.error or f"Your organization doesn't allow {providers.provider(args.provider).name}")
        return
    if company and company.locked and company.provider == args.provider and company.address:
        args.address = company.address
    try:
        service = providers.with_address(providers.provider(args.provider), args.address)
    except ValueError as error:  # an address that is not http:// or https://
        bridge.status.emit(str(error))
        return
    try:
        if service.id == "anthropic":
            copilot = PreparedCopilot(text, situation=args.situation, model=args.model, style=args.style)
        else:
            key = providers.api_key(service.id)[0]
            if service.key_required and not key:
                raise RuntimeError(f"no {service.name} key: add one on the setup screen")
            copilot = OpenAICopilot(text, args.situation, service, key or "local", args.model, args.style)
    except Exception as error:
        bridge.status.emit(f"Could not reach the model: {str(error)[:120]}")
        return
    bridge.status.emit("Caching documents…" if service.id == "anthropic" else f"Connecting to {args.model}…")
    try:
        usage = copilot.warm()
    except Exception as error:  # no key, no network, a model the key cannot use: say it in the window
        bridge.status.emit(f"Could not reach {service.name.split(' ·')[0]}: {str(error)[:120]}")
        return
    if service.id == "anthropic":
        per_million = {"claude-sonnet-5-5": 4.0, "claude-haiku-4-5": 2.0}.get(args.model)  # 1-hour cache write
        cost = f" (${usage.cache_write * per_million / 1e6:.2f})" if per_million else ""
        bridge.status.emit(f"{usage.cache_write + usage.cache_read:,} tokens cached{cost}")
    else:
        bridge.status.emit(f"Ready · {args.model}")
        read = usage.input + usage.cache_read
        # a local server keeps only what fits its context length and cuts the rest without saying so
        # (measured: 2,051 of ~27,000 tokens at Ollama's default); documents run 2-4 characters a token
        if not service.key_required and 0 < read < len(copilot.system) / 6:
            name, card = service.name.split(" ·")[0], new_card()
            bridge.card.emit(card, f"{name} cut your documents")
            bridge.answer.emit(card, f"Only the last {read:,} tokens reached the model, so answers will miss most "
                                     f"of them. Raise the context length in {name} and start again.")
    if args.prepare and isinstance(copilot, PreparedCopilot):
        bridge.status.emit(f"Preparing answers to {args.prepare} expected questions…")
        copilot.prepare(copilot.expected_questions(args.prepare))
    holder["copilot"] = copilot
    copilot_ready.set()
    mcp_server.CALL.ready(service.name.split(" ·")[0], args.model, [source.name for source in sources])
    bridge.status.emit("Loading speech model…")
    before, pending, last_final, card = "", "", 0.0, 0
    listener = StreamingTranscriber("system", vocabulary=args.vocabulary)
    try:
        for event in listener.events(on_ready=lambda: bridge.status.emit("Listening · nothing saved"),
                                     on_restart=lambda why: bridge.status.emit(f"Reconnecting audio… ({why})")):
            # a pause inside a long question splits it: a line that STARTS within JOIN_SECONDS of the end of the
            # previous one continues it (measuring end to end split long second halves)
            joined = (f"{pending} {event.text}".strip() if event.started - last_final < JOIN_SECONDS
                      else event.text)
            bridge.heard.emit(joined)
            if event.kind == "final":
                continued = bool(joined != event.text and card)
                if continued:
                    line = joined  # same question, continued: same card, answer redone on the whole
                else:
                    line, before, card = event.text, pending or before, new_card()
                mcp_server.CALL.heard(line, continued)
                pending, last_final = line, event.at
                threading.Thread(target=run_answer, args=(copilot, bridge, card, line, before, event.at),
                                 daemon=True).start()
    except AudioHelperError as error:
        bridge.status.emit(str(error))
        return


def keep_awake() -> None:
    """Keep the display awake while the copilot runs (macOS only).

    `caffeinate` exists only on macOS; on Windows and Linux this is a no-op
    so `main()` can start on any OS.
    """
    if sys.platform != "darwin":
        return
    import os
    import subprocess
    subprocess.Popen(["caffeinate", "-di", "-w", str(os.getpid())])


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Live answers from your documents during a call")
    parser.add_argument("--docs", nargs="*", default=[], help="PDF, Excel or text files")
    parser.add_argument("--situation", default="a meeting where the user is asked questions",
                        help='what the call is, e.g. "a seed pitch to an investor"')
    parser.add_argument("--vocabulary", default="", help="names the transcription should get right, comma separated")
    parser.add_argument("--prepare", type=int, default=0, help="prepare answers to N expected questions first")
    parser.add_argument("--provider", choices=[p.id for p in providers.PROVIDERS], default=None,
                        help="the AI service whose API key answers (default: as on the setup screen)")
    parser.add_argument("--model", default=None, help="answer model (default: as on the setup screen)")
    parser.add_argument("--address", default=None,
                        help="Ollama or LM Studio on another computer, e.g. http://ollama-host.local:11434, or your "
                             "own OpenAI-compatible server (default: as on the setup screen, else this computer)")
    parser.add_argument("--mcp-server", action="store_true",
                        help="let other apps on this computer read the call (default: as in the preferences)")
    parser.add_argument("--mcp-transcript", action="store_true",
                        help="with --mcp-server: let them read the transcript too")
    parser.add_argument("--mcp-actions", action="store_true",
                        help="with --mcp-server: let them add material to the call and ask Murmury questions")
    parser.add_argument("--show-in-screenshots", action="store_true",
                        help="testing only: let screenshots and screen sharing see the window")
    args = parser.parse_args(argv)

    import os

    managed.apply_environment()  # the company's certificate authority, if its IT set one
    # keep the display awake while the copilot runs: a sleeping display stops the audio capture
    keep_awake()
    app = QApplication(sys.argv)
    font = QFont()
    if sys.platform == "darwin":
        font.setFamily(".AppleSystemUIFont")
    elif sys.platform == "win32":
        font.setFamily("Segoe UI")
    font.setPointSize(13)
    app.setFont(font)
    theme.apply_saved()
    if sys.platform == "darwin":
        from .setup import REPO_URL
        menu_bar = QMenuBar()  # macOS puts the menu bar at the top of the screen
        star = menu_bar.addMenu("Help").addAction("Star Murmury on GitHub")
        star.triggered.connect(lambda: QDesktopServices.openUrl(QUrl(REPO_URL)))
    if not args.docs:
        from .setup import SetupDialog

        dialog = SetupDialog()
        if dialog.exec() != SetupDialog.DialogCode.Accepted:
            return
        config = dialog.config()
        args.docs, args.situation, args.vocabulary = config.docs, config.situation, config.vocabulary
        args.prepare, args.model, args.style = config.prepare, config.model, config.style
        args.provider = config.provider
        args.address = config.address
    else:
        from .setup import default_provider, load_style, settings_store
        args.style = load_style()
        args.provider = args.provider or default_provider()
        company = managed.load()
        fixed_model = company.model if company and company.provider == args.provider else ""
        args.model = (args.model or fixed_model or settings_store().value(f"model_{args.provider}")
                      or "claude-sonnet-5-5")
        args.address = args.address or settings_store().value(f"address_{args.provider}") or ""
    global MAX_LINES, FORMAT
    MAX_LINES = args.style.lines
    FORMAT = args.style.format

    bridge = Bridge()
    ready = threading.Event()
    holder: dict = {}

    def ask(text: str) -> None:
        if ready.is_set():
            threading.Thread(target=run_answer, args=(holder["copilot"], bridge, new_card(), text, "",
                                                      time.perf_counter()), daemon=True).start()

    window = Window(bridge, ask)
    app.aboutToQuit.connect(window.save_window_position)
    window.show()
    import os

    if snapshot := os.environ.get("COPILOT_SNAPSHOT"):  # testing: save the window after each answer
        bridge.timing.connect(lambda _t: window.grab().save(snapshot))
    hidden = configure_native_window(window, hide_from_capture=not args.show_in_screenshots)
    if not hidden and not args.show_in_screenshots:
        bridge.status.emit("Warning: this window may be visible when you share your screen")
    viewer, viewer_hidden = make_viewer(hide_from_capture=not args.show_in_screenshots)
    if viewer_hidden or args.show_in_screenshots:  # otherwise sources keep opening in their own app
        screen = app.primaryScreen().availableGeometry()
        viewer.move(max(screen.left(), window.x() - viewer.width() - 12), window.y())  # left of the floating window
        window.viewer = viewer
    hotkeys = register_global_hotkeys(window, bridge)
    app.aboutToQuit.connect(hotkeys.unregister_all)
    materials = AddedMaterial(holder, bridge)
    if server := start_mcp_server(args, bridge, holder, materials):
        window.set_mcp(server, materials)
        app.aboutToQuit.connect(server.stop)
    threading.Thread(target=start, args=(ready, holder, bridge, args), daemon=True).start()
    app.aboutToQuit.connect(count_answered_call)
    app.exec()


class AddedMaterial:
    """Material other apps added during the call (mcp_server add_material): in memory only, read by the model after
    the documents, listed in the window, where the person can remove each one."""

    MAX_ITEMS = 10
    MAX_CHARS = 300_000  # all added material together, about 75k tokens: the same bound as one MCP server
    MAX_FILE = 50_000_000  # bytes

    def __init__(self, holder: dict, bridge: Bridge):
        self.holder, self.bridge = holder, bridge
        self.items: dict[int, tuple[str, str, material.Source]] = {}  # id -> (app, title, source)
        self.next = 0
        self.lock = threading.Lock()

    def add(self, app: str, title: str, text: str | None, path: str | None) -> dict:
        from .setup import SUFFIXES

        if self.holder.get("copilot") is None:
            raise ValueError("Murmury is not in a call yet: add material once it is listening")
        title = " ".join(title.split())
        if path is not None:
            file = Path(path).expanduser()
            if not file.is_file():
                raise ValueError(f"no document at {path}")
            if file.suffix.lower() not in SUFFIXES:
                raise ValueError(f"Murmury reads {', '.join(sorted(SUFFIXES))}, not {file.suffix or 'this file'}")
            if file.stat().st_size > self.MAX_FILE:
                raise ValueError("the document is larger than 50 MB")
            [source] = material.load([file])
            if not source.text.strip():
                raise ValueError(f"could not read {file.name}: {source.warning or 'no text found'}")
            text, title = source.text, title or file.name
        text = (text or "").strip()
        title = title or "Notes"
        with self.lock:
            if len(self.items) >= self.MAX_ITEMS:
                raise ValueError(f"at most {self.MAX_ITEMS} added items in a call: ask the user to remove one")
            if sum(len(s.text) for _, _, s in self.items.values()) + len(text) > self.MAX_CHARS:
                raise ValueError(f"all added material together must stay under {self.MAX_CHARS:,} characters")
            self.next += 1
            number = self.next
            self.items[number] = (app, title, material.Source(f"{title} (from {app})", "text", text))
            self._apply()
        self.bridge.added.emit(number, app, title)
        return {"id": number, "title": title, "source": f"{title} (from {app})", "characters": len(text)}

    def remove(self, number: int) -> bool:
        with self.lock:
            if self.items.pop(number, None) is None:
                return False
            self._apply()
            return True

    def _apply(self) -> None:  # with the lock held
        if copilot := self.holder.get("copilot"):
            copilot.set_added(material.as_prompt([source for _, _, source in self.items.values()]))
        mcp_server.CALL.set_added([{"id": number, "title": title, "by": app}
                                   for number, (app, title, _) in self.items.items()])


def ask_from_app(holder: dict, bridge: Bridge, app: str, question: str) -> dict:
    """Another app's question (mcp_server ask): answered like a typed one, on a card that says who asked."""
    copilot = holder.get("copilot")
    if copilot is None:
        raise ValueError("Murmury is not listening to a call yet")
    card = new_card()
    run_answer(copilot, bridge, card, question, "", time.perf_counter(), by=app)
    answered = [q for q in mcp_server.CALL.questions(after=card - 1, limit=100) if q["number"] == card]
    if not answered:
        raise ValueError("Murmury did not take this as a question to answer from the documents")
    return answered[0]


def allowed_apps(prefs) -> list[str]:
    """The apps the person allowed before, as saved; nothing when the value is missing or not a list of names."""
    try:
        apps = json.loads(prefs.value("mcp_server/allowed_apps", "[]") or "[]")
    except (TypeError, ValueError):
        return []
    return [app for app in apps if isinstance(app, str)] if isinstance(apps, list) else []


def start_mcp_server(args, bridge: Bridge, holder: dict | None = None,
                     materials: AddedMaterial | None = None) -> mcp_server.Server | None:
    """Let other apps on this computer read the call, when the person turned it on and the company allows it."""
    prefs = settings_store()
    asked = args.mcp_server or str(prefs.value("mcp_server/enabled", "false")).lower() == "true"
    transcript = args.mcp_transcript or str(prefs.value("mcp_server/transcript", "false")).lower() == "true"
    acting = (getattr(args, "mcp_actions", False) or str(prefs.value("mcp_server/actions", "false")).lower() == "true")
    options, why = mcp_server.decide(asked, transcript, managed.load(), actions=acting and holder is not None)
    if options is None:
        if asked:
            bridge.status.emit(f"Other apps can't connect: {why}")
        return None

    def remember(apps: set[str]) -> None:  # the apps the person allowed, for the next call; never what they read
        settings_store().setValue("mcp_server/allowed_apps", json.dumps(sorted(apps)))

    access = mcp_server.Access(allowed_apps(prefs), on_ask=bridge.access.emit, on_change=remember)
    try:
        actions = (mcp_server.Actions(materials.add, lambda app, question: ask_from_app(holder, bridge, app, question))
                   if options.actions and holder is not None and materials is not None else None)
        server = mcp_server.Server(mcp_server.token() or "", options=options, access=access,
                                   on_change=bridge.apps.emit, actions=actions).start()
    except Exception as error:  # the port is taken, or the credential store refused the token
        bridge.status.emit(f"Other apps can't connect: {str(error)[:100]}")
        return None
    print(f"Murmury: other apps on this computer can connect at {server.url}", file=sys.stderr)
    return server


def bring_to_front() -> None:
    """Make Murmury the active app, so typed text goes to it and not to the call app. Tries the calls newest
    first: each can be missing or deprecated on some macOS versions, and none of them may stop the hotkey."""
    try:
        from AppKit import NSApplication, NSApplicationActivateIgnoringOtherApps, NSRunningApplication
    except Exception:
        return
    for attempt in (lambda: NSApplication.sharedApplication().activateIgnoringOtherApps_(True),
                    lambda: NSRunningApplication.currentApplication().activateWithOptions_(
                        NSApplicationActivateIgnoringOtherApps)):
        try:
            attempt()
            return
        except Exception:
            continue


DEFAULT_HOTKEYS = {"ask": "option+space", "clear": "option+k"}


def register_global_hotkeys(window: Window, bridge: Bridge) -> HotKeys:
    """Make Option+Space and Option+K work while another app is in front (the combinations can be changed with the
    `hotkey_ask` and `hotkey_clear` preferences). One that cannot be registered keeps its in-window shortcut."""
    from .setup import settings_store

    hotkeys = HotKeys(bridge.hotkey.emit)
    if not hotkeys.available:
        return hotkeys
    settings = settings_store()
    problems = []
    for name, default in DEFAULT_HOTKEYS.items():
        combo = str(settings.value(f"hotkey_{name}", default) or default)
        try:
            hotkeys.register(name, combo)
            window.shortcuts[name].setEnabled(False)
        except HotKeyError as error:
            problems.append(str(error))
    if problems:
        bridge.status.emit(f"Global shortcut off: {'; '.join(problems)}. It works while Murmury is in front.")
    return hotkeys


def count_answered_call() -> None:
    """One more call in which Murmury answered something (the setup screen asks for a star after the first)."""
    if ANSWERED.is_set():
        from .setup import answered_calls, settings_store
        settings = settings_store()
        settings.setValue("answered_calls", answered_calls(settings) + 1)


if __name__ == "__main__":
    main()
