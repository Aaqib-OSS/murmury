from pathlib import Path

from copilot.setup import TOUR


ROOT = Path(__file__).resolve().parents[1]


def test_windows_source_run_steps_are_documented():
    guide = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "## Run the app from source on Windows" in guide
    assert "uv sync" in guide
    assert "uv run --with pytest python -m pytest tests -q" in guide
    assert "audiotap/windows/main.cpp" in guide
    assert "scripts/check_audiotap_windows.py" in guide
    assert "scripts/check_hidden_windows.py" in guide
    assert "Meet, Zoom or Teams" in guide


def test_first_run_tour_uses_platform_neutral_credential_store_wording():
    ai_step = next(description for heading, description in TOUR if heading == "Your AI")
    assert "credential store" in ai_step.lower()
    assert "Mac" not in ai_step
    assert "Keychain" not in ai_step

def test_saved_credential_controls_use_the_shared_source_key():
    setup_source = (ROOT / "copilot" / "setup.py").read_text(encoding="utf-8")
    assert '"credential_store": source == providers.CREDENTIAL_STORE' in setup_source
    assert 'result.get("credential_store")' in setup_source
