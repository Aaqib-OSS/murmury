"""Where IT's settings come from (copilot/managed.py), and the Model and Organization pages (issue #201, step 4).

Profiles, the registry and the files are all fakes in a temporary folder: the real /Library/Managed Preferences,
registry and managed.json are never read. No network, no real keyring, no real preferences.
"""

import json
import os
import plistlib
import sys
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from copilot import managed, providers, theme

COMPANY = {"provider": "custom", "address": "https://llm.example.internal/v1", "model": "qwen3-32b"}


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    """No override: managed.py looks in its real order, but every place points into tmp_path."""
    monkeypatch.delenv("MURMURY_MANAGED_CONFIG", raising=False)
    monkeypatch.setenv("MURMURY_MCP_CONFIG", str(tmp_path / "no-mcp.json"))
    monkeypatch.setenv("MURMURY_TEST_SETTINGS", "1")
    monkeypatch.setattr(managed, "default_path", lambda: tmp_path / "file" / "managed.json")
    monkeypatch.setattr(managed, "profile_paths", lambda: [tmp_path / "profiles" / "dev.murmury.app.plist",
                                                           tmp_path / "profiles" / "me" / "dev.murmury.app.plist"])
    monkeypatch.setattr(managed, "legacy_path", lambda: tmp_path / "programdata" / "managed.json")
    monkeypatch.setattr(managed, "registry_settings", lambda: None)
    monkeypatch.setitem(sys.modules, "keyring", SimpleNamespace(get_password=lambda service, account: None))
    providers._keychain_cache.clear()
    managed.reset()
    yield
    managed.reset()


def put(path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".plist":
        path.write_bytes(data if isinstance(data, bytes) else plistlib.dumps(data))
    else:
        path.write_text(data if isinstance(data, str) else json.dumps(data))


# --- where the settings come from -----------------------------------------------------------------------------

def test_nothing_anywhere_means_nothing_is_managed(monkeypatch):
    for platform in ("darwin", "win32", "linux"):
        monkeypatch.setattr(managed.sys, "platform", platform)
        managed.reset()
        assert managed.load() is None


def test_a_mac_configuration_profile_is_read_and_wins_over_the_file(monkeypatch, tmp_path):
    monkeypatch.setattr(managed.sys, "platform", "darwin")
    put(tmp_path / "file" / "managed.json", {"provider": "ollama"})
    put(tmp_path / "profiles" / "dev.murmury.app.plist",
        {**COMPANY, "block_outside_requests": False, "PayloadUUID": "x", "mcp_servers": {"wiki": {"url": "https://w"}}})

    found = managed.load()

    assert found.source == managed.PROFILE and found.path.endswith("profiles/dev.murmury.app.plist")
    assert found.provider == "custom" and found.model == "qwen3-32b" and found.locked
    assert not found.block_outside_requests and found.mcp_servers == {"wiki": {"url": "https://w"}}
    assert found.unknown == ()  # the profile's own Payload keys are not reported


def test_a_profile_for_this_user_counts_when_there_is_none_for_the_computer(monkeypatch, tmp_path):
    monkeypatch.setattr(managed.sys, "platform", "darwin")
    put(tmp_path / "profiles" / "me" / "dev.murmury.app.plist", COMPANY)
    assert managed.load().source == managed.PROFILE


def test_a_broken_profile_allows_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(managed.sys, "platform", "darwin")
    put(tmp_path / "profiles" / "dev.murmury.app.plist", b"not a plist")
    found = managed.load()
    assert found.error and found.source == managed.PROFILE and not found.allows("custom")
    assert providers.available() == []


def test_group_policy_in_the_registry_is_read_and_wins_over_the_file(monkeypatch, tmp_path):
    monkeypatch.setattr(managed.sys, "platform", "win32")
    monkeypatch.setattr(managed, "registry_settings", lambda: json.dumps(COMPANY))
    put(tmp_path / "file" / "managed.json", {"provider": "ollama"})

    found = managed.load()

    assert found.source == managed.REGISTRY and found.provider == "custom"
    assert found.path == r"HKEY_LOCAL_MACHINE\SOFTWARE\Policies\Murmury\Settings"


def test_broken_json_in_the_registry_allows_nothing(monkeypatch):
    monkeypatch.setattr(managed.sys, "platform", "win32")
    monkeypatch.setattr(managed, "registry_settings", lambda: "{nope")
    found = managed.load()
    assert found.error.startswith(r"HKEY_LOCAL_MACHINE\SOFTWARE\Policies\Murmury\Settings: ")
    assert found.source == managed.REGISTRY and not found.allows("custom")


def test_without_policy_windows_reads_the_file_in_program_files(monkeypatch, tmp_path):
    monkeypatch.setattr(managed.sys, "platform", "win32")
    put(tmp_path / "file" / "managed.json", COMPANY)
    assert managed.load().source == managed.FILE


def test_the_old_programdata_file_stops_everything_and_says_where_to_move_it(monkeypatch, tmp_path):
    """Any user can write in ProgramData: a file there could send the documents to someone's server."""
    monkeypatch.setattr(managed.sys, "platform", "win32")
    put(tmp_path / "programdata" / "managed.json", COMPANY)
    found = managed.load()
    assert "no longer read" in found.error and "registry" in found.error
    assert not found.allows("custom")


def test_the_program_files_path_is_the_windows_default(monkeypatch):
    monkeypatch.undo()  # the real default_path, with a fake ProgramFiles
    monkeypatch.delenv("MURMURY_MANAGED_CONFIG", raising=False)
    monkeypatch.setattr(managed.sys, "platform", "win32")
    monkeypatch.setenv("ProgramFiles", r"C:\Program Files")
    assert str(managed.default_path()).replace("/", "\\").endswith(r"Program Files\Murmury\managed.json")


# --- the Organization page's words ----------------------------------------------------------------------------

def test_the_page_says_what_each_setting_fixes(monkeypatch, tmp_path):
    from copilot.organization_page import lines

    monkeypatch.setattr(managed.sys, "platform", "darwin")
    put(tmp_path / "profiles" / "dev.murmury.app.plist",
        {**COMPANY, "allowed_providers": ["ollama"], "mcp_server": {"tools": ["call_status"]}, "colour": "red"})

    shown = dict(lines(managed.load()))

    assert shown["Set by"] == "A configuration profile (MDM)"
    assert shown["AI service"] == "Your own server · https://llm.example.internal/v1"
    assert shown["Model"] == "qwen3-32b, chosen first"
    assert shown["Services you may pick"] == "Your own server, Ollama"
    assert shown["You can change the service"] == "No"
    assert shown["Requests outside the company"] == "Blocked"
    assert shown["Document sources"] == "None set: you add your own on Sources"
    assert shown["Other apps"] == "Allowed to use only: call_status"
    assert shown["Not recognised"] == "colour (ignored)"


def test_a_problem_is_shown_with_what_it_means(monkeypatch):
    from copilot.organization_page import lines

    monkeypatch.setattr(managed.sys, "platform", "win32")
    monkeypatch.setattr(managed, "registry_settings", lambda: json.dumps({"provider": "nope"}))
    shown = dict(lines(managed.load()))
    assert shown["Set by"] == "Group Policy (registry)" and "unknown provider" in shown["Problem"]
    assert shown["Meanwhile"] == "No AI service can be used until IT fixes it"


# --- the screens ----------------------------------------------------------------------------------------------

@pytest.fixture
def dialog(monkeypatch):
    from PySide6.QtWidgets import QApplication

    from copilot.setup import SetupDialog, settings_store

    app = QApplication.instance() or QApplication([])
    store = settings_store()
    store.clear()
    store.setValue("tour_done", "true")
    monkeypatch.setattr(SetupDialog, "check_connection", lambda self: None)
    monkeypatch.setattr(theme, "watch", lambda callback: None)
    made = SetupDialog()
    made.show()
    yield made
    made.close()
    made.deleteLater()
    app.processEvents()
    store.clear()


def page_values(page) -> dict[str, str]:
    from PySide6.QtWidgets import QLabel

    return {label.accessibleName().removeprefix("org:"): label.text()
            for label in page.findChildren(QLabel) if label.accessibleName().startswith("org:")}


def test_the_organization_page_without_settings_says_so(dialog):
    dialog.show_home_page(4)
    assert "sets nothing on this computer" in dialog.organization_page.intro.text()
    assert dialog.organization_page.group.isHidden()


def test_the_organization_page_lists_what_it_fixed(monkeypatch, tmp_path):
    monkeypatch.setattr(managed.sys, "platform", "darwin")
    put(tmp_path / "profiles" / "dev.murmury.app.plist", COMPANY)
    from PySide6.QtWidgets import QApplication

    from copilot.organization_page import OrganizationPage

    QApplication.instance() or QApplication([])
    page = OrganizationPage()
    values = page_values(page)
    assert values["Set by"] == "A configuration profile (MDM)" and values["You can change the service"] == "No"
    assert "ask your IT department" in page.intro.text()
    page.deleteLater()


def test_the_service_rows_live_on_the_model_page_and_the_call_form_has_one_line(dialog):
    dialog.show_home_page(3)
    page = dialog.home_pages.currentWidget()
    assert page.isAncestorOf(dialog.provider) and page.isAncestorOf(dialog.model)
    assert page.isAncestorOf(dialog.conn_box)

    dialog.new_call()
    assert "not connected" in dialog.ai_summary.text()
    dialog.model.addItem("claude-sonnet-5-5", "claude-sonnet-5-5")
    dialog.model.setCurrentIndex(0)
    dialog.set_connection("Anthropic key works · 1 model", True)
    assert dialog.ai_summary.text() == "Anthropic · claude-sonnet-5-5"

    dialog.open_model_page()
    assert dialog.pages.currentIndex() == 0 and dialog.home_pages.currentIndex() == 3


def test_a_locked_service_says_so_on_the_model_page(monkeypatch, tmp_path):
    monkeypatch.setattr(managed.sys, "platform", "darwin")
    put(tmp_path / "profiles" / "dev.murmury.app.plist", COMPANY)
    from PySide6.QtWidgets import QApplication

    from copilot.setup import SetupDialog, settings_store

    QApplication.instance() or QApplication([])
    settings_store().setValue("tour_done", "true")
    monkeypatch.setattr(SetupDialog, "check_connection", lambda self: None)
    monkeypatch.setattr(theme, "watch", lambda callback: None)
    made = SetupDialog()
    assert "fixed the AI service" in made.model_note.text() and not made.provider.isEnabled()
    made.deleteLater()
    settings_store().clear()
