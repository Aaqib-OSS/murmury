"""The Organization page of the home screen (issue #201, step 4): what the company's IT fixed, read-only.

It shows where the settings came from (a configuration profile, Group Policy, or a file), whether they were read
without errors, and each thing they fix. Nothing here can be changed: IT changes it where it set it.
"""

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from . import managed, providers
from .setup import REPO_URL, Group

GUIDE = f"{REPO_URL}/blob/main/docs/managed-settings.md"
SOURCES = {managed.PROFILE: "A configuration profile (MDM)", managed.REGISTRY: "Group Policy (registry)",
           managed.FILE: "A settings file"}


def service_name(provider_id: str) -> str:
    return providers.BY_ID[provider_id].name.split(" ·")[0]


def lines(company: managed.Managed | None) -> list[tuple[str, str]]:
    """The page's rows, as (label, value): what the settings fix, in words."""
    if company is None:
        return []
    rows = [("Set by", SOURCES.get(company.source, company.source)), ("Where", company.path)]
    if company.error:
        return [*rows, ("Problem", company.error.removeprefix(f"{company.path}: ")),
                ("Meanwhile", "No AI service can be used until IT fixes it")]
    service = service_name(company.provider)
    rows.append(("AI service", f"{service} · {company.address}" if company.address else service))
    if company.model:
        rows.append(("Model", f"{company.model}, chosen first"))
    others = [service_name(p) for p in company.allowed if p != company.provider]
    rows.append(("Services you may pick", ", ".join([service, *others]) if others else f"Only {service}"))
    rows.append(("You can change the service", "No" if company.locked else "Yes, among those"))
    if company.ca_bundle:
        rows.append(("Company certificate", company.ca_bundle))
    rows.append(("Requests outside the company", "Blocked" if company.block_outside_requests else "Allowed"))
    if company.mcp_servers is None:
        rows.append(("Document sources", "None set: you add your own on Sources"))
    else:
        names = ", ".join(sorted(company.mcp_servers)) or "none"
        rows.append(("Document sources", f"Set by IT: {names}"))
    server = company.mcp_server
    if server is None:
        rows.append(("Other apps", "You decide, on Apps"))
    elif server.get("enabled") is False:
        rows.append(("Other apps", "Turned off"))
    else:
        tools = server.get("tools")
        rows.append(("Other apps", f"Allowed to use only: {', '.join(tools)}" if tools is not None else "You decide, on Apps"))
    if company.unknown:
        rows.append(("Not recognised", f"{', '.join(company.unknown)} (ignored)"))
    return rows


class OrganizationPage(QWidget):
    def __init__(self):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        v.addWidget(QLabel("Organization", objectName="title"))
        self.intro = QLabel("", objectName="muted", wordWrap=True)
        v.addWidget(self.intro)
        self.group = Group()
        v.addWidget(self.group)
        guide = QPushButton("How IT sets this up", objectName="link", cursor=Qt.CursorShape.PointingHandCursor)
        guide.setToolTip("Configuration profiles, Group Policy, and every setting")
        guide.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(GUIDE)))
        v.addWidget(guide, 0, Qt.AlignmentFlag.AlignLeft)
        v.addStretch(1)
        self.refresh()

    def refresh(self) -> None:
        while self.group.box.count():
            item = self.group.box.takeAt(0)
            if widget := item.widget():
                widget.setParent(None)
                widget.deleteLater()
        self.group.rows.clear()
        company = managed.load()
        if company is None:
            self.intro.setText("Your organization sets nothing on this computer: you choose everything. IT can fix "
                               "the AI service, the document sources and more for everyone, with a configuration "
                               "profile, Group Policy or a file.")
            self.group.hide()
            return
        self.intro.setText("Your organization fixed these settings for everyone. To change them, ask your IT "
                           "department." if not company.error else
                           "Your organization's settings could not be read, so nothing may be used until IT "
                           "fixes them.")
        self.group.show()
        for label, value in lines(company):
            shown = QLabel(value, objectName="bad" if label == "Problem" else "muted", wordWrap=True)
            shown.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            shown.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            shown.setAccessibleName(f"org:{label}")
            self.group.add(label, shown, stretch=True)
