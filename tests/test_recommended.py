import io
import json

import pytest

from copilot import providers


@pytest.fixture(autouse=True)
def reset_recommended_cache():
    providers._recommended = (0.0, {})
    yield
    providers._recommended = (0.0, {})


def fake_urlopen(monkeypatch, payload, calls):
    def _fake(request, timeout=None):
        calls.append((request, timeout))
        return io.StringIO(json.dumps(payload))

    monkeypatch.setattr("urllib.request.urlopen", _fake)


def test_first_call_fetches_recommended_models(monkeypatch):
    calls = []
    payload = {"recommended": {"openai": ["gpt-5-mini"], "anthropic": ["claude-sonnet-4-5"]}}
    fake_urlopen(monkeypatch, payload, calls)
    monkeypatch.setattr("time.time", lambda: 1_000_000.0)

    assert providers.recommended() == payload["recommended"]
    assert len(calls) == 1
    request, timeout = calls[0]
    assert request.full_url == providers.RECOMMENDED_URL
    assert request.get_header("User-agent") == "Murmury"
    assert timeout == 3


def test_second_call_within_a_day_uses_cache(monkeypatch):
    calls = []
    payload = {"recommended": {"openai": ["gpt-5-mini"]}}
    fake_urlopen(monkeypatch, payload, calls)
    monkeypatch.setattr("time.time", lambda: 1_000_000.0)

    first = providers.recommended()
    second = providers.recommended()
    assert first == second == payload["recommended"]
    assert len(calls) == 1
