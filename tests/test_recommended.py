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


def test_stale_cache_refetches_after_more_than_a_day(monkeypatch):
    calls = []
    first_payload = {"recommended": {"openai": ["gpt-5-mini"]}}
    second_payload = {"recommended": {"openai": ["gpt-5.1"]}}
    now = [1_000_000.0]

    def _fake(request, timeout=None):
        calls.append((request, timeout))
        payload = first_payload if len(calls) == 1 else second_payload
        return io.StringIO(json.dumps(payload))

    monkeypatch.setattr("urllib.request.urlopen", _fake)
    monkeypatch.setattr("time.time", lambda: now[0])

    assert providers.recommended() == first_payload["recommended"]
    now[0] += 86401  # more than a day later
    assert providers.recommended() == second_payload["recommended"]
    assert len(calls) == 2


def test_network_error_returns_empty_dict(monkeypatch):
    def _failing(request, timeout=None):
        raise OSError("network down")

    monkeypatch.setattr("urllib.request.urlopen", _failing)
    monkeypatch.setattr("time.time", lambda: 1_000_000.0)

    assert providers.recommended() == {}


def test_timeout_returns_empty_dict(monkeypatch):
    def _timing_out(request, timeout=None):
        raise TimeoutError("timed out")

    monkeypatch.setattr("urllib.request.urlopen", _timing_out)
    monkeypatch.setattr("time.time", lambda: 1_000_000.0)

    assert providers.recommended() == {}


def test_non_json_response_returns_empty_dict(monkeypatch):
    def _fake(request, timeout=None):
        return io.StringIO("not json")

    monkeypatch.setattr("urllib.request.urlopen", _fake)
    monkeypatch.setattr("time.time", lambda: 1_000_000.0)

    assert providers.recommended() == {}


def _fake_openai_client(monkeypatch, model_ids):
    class Models:
        def list(self):
            return [type("Model", (), {"id": model_id})() for model_id in model_ids]

    class Client:
        def __init__(self, **kwargs):
            self.models = Models()

    monkeypatch.setattr("openai.OpenAI", lambda **kwargs: Client(**kwargs))


def test_list_models_drops_models_prefix(monkeypatch):
    _fake_openai_client(monkeypatch, ["models/gemma3:12b", "llama3.2"])

    assert providers.list_models("ollama") == ["gemma3:12b", "llama3.2"]


def test_list_models_hides_ids_matching_hide_patterns(monkeypatch):
    _fake_openai_client(
        monkeypatch, ["llama3.2", "nomic-embed-text", "whisper-large-v3"]
    )

    assert providers.list_models("ollama") == ["llama3.2"]


def test_list_models_dedupes_and_sorts(monkeypatch):
    _fake_openai_client(
        monkeypatch,
        ["llama3.2", "gemma3:12b", "llama3.2", "models/gemma3:12b"],
    )

    assert providers.list_models("ollama") == ["gemma3:12b", "llama3.2"]
