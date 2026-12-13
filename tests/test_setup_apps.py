"""The setup screen's "Other apps can follow the call" rows (Murmury as an MCP server, issue #196)."""
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from copilot import managed, mcp_server, theme
from copilot.setup import SetupDialog, settings_store


@pytest.fixture(scope="module")
def application():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def test_settings(monkeypatch):
    """Keep tests isolated from the user's real preferences."""
    monkeypatch.setenv("MURMURY_TEST_SETTINGS", "1")
    store = settings_store()
    store.clear()
    store.setValue("tour_done", "true")
    store.sync()
    yield store
    store.clear()
    store.sync()


@pytest.fixture
def make(application, monkeypatch, tmp_path):
    monkeypatch.setattr(SetupDialog, "check_connection", lambda self: None)
    monkeypatch.setattr(theme, "watch", lambda callback: None)
    monkeypatch.setenv("MURMURY_MANAGED_CONFIG", str(tmp_path / "none.json"))  # never the real managed.json
    monkeypatch.setattr(managed, "_cached", None)
    made = []

    def build(company: dict | None = None) -> SetupDialog:
        if company is not None:
            (tmp_path / "managed.json").write_text(json.dumps(company))
            monkeypatch.setenv("MURMURY_MANAGED_CONFIG", str(tmp_path / "managed.json"))
            monkeypatch.setattr(managed, "_cached", None)
        dialog = SetupDialog()
        dialog.new_call()
        dialog.show()
        made.append(dialog)
        return dialog

    yield build
    for dialog in made:
        dialog.close()
        dialog.deleteLater()
    application.processEvents()


def test_off_by_default_with_the_extra_row_hidden(make):
    dialog = make()
    assert not dialog.apps_on.isChecked()
    assert dialog.apps_on.isEnabled()
    assert dialog.apps_more.isHidden() and dialog.apps_copy.isHidden() and dialog.apps_note.isHidden()


def test_the_switches_are_saved_at_once_and_come_back(make, test_settings):
    dialog = make()
    dialog.apps_on.setChecked(True)
    assert not dialog.apps_more.isHidden() and not dialog.apps_copy.isHidden()
    assert dialog.apps_transcript.isEnabled() and dialog.apps_actions.isEnabled()
    assert "next call" in dialog.apps_note.text()
    dialog.apps_transcript.setChecked(True)
    assert test_settings.value("mcp_server/enabled") == "true"
    assert test_settings.value("mcp_server/transcript") == "true"
    assert test_settings.value("mcp_server/actions") == "false" or test_settings.value("mcp_server/actions") is None

    again = make()
    assert again.apps_on.isChecked() and again.apps_transcript.isChecked() and not again.apps_actions.isChecked()

    again.apps_on.setChecked(False)
    assert test_settings.value("mcp_server/enabled") == "false"
    assert again.apps_more.isHidden() and not again.apps_transcript.isEnabled()
    assert again.apps_transcript.isChecked()  # the choice is kept for when it is turned on again


def test_the_app_reads_the_same_switches(make, test_settings):
    """What the setup screen saves is what app.start_mcp_server reads."""
    dialog = make()
    dialog.apps_on.setChecked(True)
    dialog.apps_actions.setChecked(True)
    on = {key: str(test_settings.value(f"mcp_server/{key}", "false")).lower() == "true"
          for key in ("enabled", "transcript", "actions")}
    options, why = mcp_server.decide(on["enabled"], on["transcript"], None, actions=on["actions"])
    assert why == "" and options.tool_names() == ["call_status", "questions", "add_material", "ask"]


def test_the_company_can_turn_it_off(make, test_settings):
    test_settings.setValue("mcp_server/enabled", "true")
    dialog = make({"provider": "anthropic", "locked": False, "mcp_server": {"enabled": False}})
    assert not dialog.apps_on.isEnabled() and not dialog.apps_on.isChecked()
    assert dialog.apps_more.isHidden() and dialog.apps_copy.isHidden()
    assert "organization turned off" in dialog.apps_note.text() and not dialog.apps_note.isHidden()
    assert test_settings.value("mcp_server/enabled") == "true"  # the person's own choice is not overwritten


def test_a_broken_company_file_turns_it_off(make, tmp_path):
    dialog = make({"mcp_server": {"enabled": False}})  # no provider: the file has an error
    assert not dialog.apps_on.isEnabled()
    assert "error" in dialog.apps_note.text()


def test_the_company_can_limit_the_tools(make, test_settings):
    test_settings.setValue("mcp_server/enabled", "true")
    dialog = make({"provider": "anthropic", "locked": False, "mcp_server": {"tools": ["call_status", "questions"]}})
    assert dialog.apps_on.isEnabled() and dialog.apps_on.isChecked()
    assert not dialog.apps_transcript.isEnabled() and not dialog.apps_actions.isEnabled()
    assert "organization" in dialog.apps_transcript.toolTip()

    dialog = make({"provider": "anthropic", "locked": False, "mcp_server": {"tools": ["questions", "transcript"]}})
    assert dialog.apps_transcript.isEnabled() and not dialog.apps_actions.isEnabled()


def test_copy_settings_puts_the_client_config_on_the_clipboard(make, monkeypatch):
    monkeypatch.setattr(mcp_server, "token", lambda create=True: "test-token")
    dialog = make()
    dialog.apps_on.setChecked(True)
    dialog.apps_copy.click()
    copied = json.loads(QGuiApplication.clipboard().text())
    assert copied == {"mcpServers": {"murmury": {
        "type": "http", "url": f"http://127.0.0.1:{mcp_server.DEFAULT_PORT}/mcp",
        "headers": {"Authorization": "Bearer test-token"}}}}
    assert "test-token" not in dialog.apps_note.text() and "Copied" in dialog.apps_note.text()
    QGuiApplication.clipboard().clear()


def test_copy_settings_says_so_when_the_credential_store_refuses(make, monkeypatch):
    def refuse(create=True):
        raise RuntimeError("keychain locked")

    monkeypatch.setattr(mcp_server, "token", refuse)
    QGuiApplication.clipboard().setText("before")
    dialog = make()
    dialog.apps_on.setChecked(True)
    dialog.apps_copy.click()
    assert "keychain locked" in dialog.apps_note.text()
    assert QGuiApplication.clipboard().text() == "before"
    QGuiApplication.clipboard().clear()
