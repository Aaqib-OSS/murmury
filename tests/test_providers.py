import pytest

from copilot import providers


def test_local_providers_use_openai_compatible_endpoints_without_keys():
    expected = {
        "ollama": "http://localhost:11434/v1",
        "lm-studio": "http://localhost:1234/v1",
    }

    for provider_id, base_url in expected.items():
        service = providers.provider(provider_id)
        assert service.base_url == base_url
        assert service.key_required is False
        assert providers.api_key(provider_id) == (None, "")


def test_local_provider_model_listing_uses_placeholder_key(monkeypatch):
    calls = {}

    class Models:
        def list(self):
            return [type("Model", (), {"id": "llama3.2"})()]

    class Client:
        def __init__(self, **kwargs):
            calls.update(kwargs)
            self.models = Models()

    monkeypatch.setattr("openai.OpenAI", lambda **kwargs: Client(**kwargs))

    assert providers.list_models("ollama") == ["llama3.2"]
    assert calls["api_key"] == "local"
    assert calls["base_url"] == "http://localhost:11434/v1"


def test_local_provider_suggestions_do_not_fetch_remote_recommendations(monkeypatch):
    def unexpected_network_call():
        raise AssertionError("local provider suggestions must work offline")

    monkeypatch.setattr(providers, "recommended", unexpected_network_call)
    assert providers.suggest("ollama", ["llama3.2"]) == "llama3.2"


OLLAMA = "http://localhost:11434/v1"


def test_address_empty_keeps_localhost_default():
    assert providers.normalize_address("", OLLAMA) == OLLAMA
    assert providers.normalize_address("   ", OLLAMA) == OLLAMA
    assert providers.normalize_address(None, OLLAMA) == OLLAMA
    assert providers.with_address(providers.provider("ollama"), "").base_url == OLLAMA
    assert (
        providers.with_address(providers.provider("lm-studio"), None).base_url
        == "http://localhost:1234/v1"
    )


@pytest.mark.parametrize(
    "typed",
    [
        "http://ollama-host.local:11434",
        "http://ollama-host.local:11434/",
        "http://ollama-host.local:11434/v1",
        "http://ollama-host.local:11434/v1/",
        "  http://ollama-host.local:11434  ",
        "HTTP://ollama-host.local:11434",
    ],
)
def test_valid_addresses_all_give_the_same_base_url(typed):
    assert (
        providers.normalize_address(typed, OLLAMA) == "http://ollama-host.local:11434/v1"
    )


def test_addresses_with_other_hosts_ports_and_https():
    assert (
        providers.normalize_address("http://192.168.1.20:11434", OLLAMA)
        == "http://192.168.1.20:11434/v1"
    )
    assert (
        providers.normalize_address("https://gpu-box.example.com", OLLAMA)
        == "https://gpu-box.example.com/v1"
    )
    assert (
        providers.normalize_address("https://gpu-box.example.com/ollama/", OLLAMA)
        == "https://gpu-box.example.com/ollama/v1"
    )


@pytest.mark.parametrize(
    "typed",
    [
        "ollama-host.local:11434",  # no scheme
        "ftp://ollama-host.local",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "http://",
        "http://mac mini.local:11434",
        "http://ollama-host.local:abc",
    ],
)
def test_invalid_addresses_are_refused(typed):
    with pytest.raises(ValueError, match="http://"):
        providers.normalize_address(typed, OLLAMA)


def test_only_local_providers_take_an_address():
    openai = providers.provider("openai")
    assert providers.with_address(openai, "http://ollama-host.local:11434") is openai
    anthropic = providers.provider("anthropic")
    assert providers.with_address(anthropic, "http://ollama-host.local:11434") is anthropic
    ollama = providers.with_address(
        providers.provider("ollama"), "http://ollama-host.local:11434"
    )
    assert ollama.base_url == "http://ollama-host.local:11434/v1"
    assert (
        providers.provider("ollama").base_url == OLLAMA
    )  # the shared definition is not changed


def test_model_list_comes_from_the_given_address(monkeypatch):
    calls = {}

    class Models:
        def list(self):
            return [type("Model", (), {"id": "gemma3:12b"})()]

    class Client:
        def __init__(self, **kwargs):
            calls.update(kwargs)
            self.models = Models()

    monkeypatch.setattr("openai.OpenAI", lambda **kwargs: Client(**kwargs))

    assert providers.list_models("ollama", address="http://ollama-host.local:11434") == [
        "gemma3:12b"
    ]
    assert calls["base_url"] == "http://ollama-host.local:11434/v1"
    assert calls["api_key"] == "local"
    with pytest.raises(ValueError):
        providers.list_models("ollama", address="ftp://ollama-host.local")


def test_answers_use_the_given_address():
    from copilot.openai_copilot import OpenAICopilot

    service = providers.with_address(
        providers.provider("ollama"), "http://ollama-host.local:11434"
    )
    copilot = OpenAICopilot("doc", "a call", service, "local", "gemma3:12b")
    assert str(copilot.client.base_url).rstrip("/") == "http://ollama-host.local:11434/v1"


def test_unknown_or_missing_ids_fall_back_to_default():
    """A renamed id, or one saved by an older version, quietly gives Anthropic instead of breaking setup."""
    assert providers.provider(None) is providers.BY_ID[providers.DEFAULT]
    assert providers.provider("") is providers.BY_ID[providers.DEFAULT]
    assert providers.provider("not-a-service") is providers.BY_ID[providers.DEFAULT]


def test_every_provider_id_resolves_to_itself_and_is_unique():
    ids = [p.id for p in providers.PROVIDERS]
    assert len(ids) == len(set(ids))
    for service in providers.PROVIDERS:
        assert providers.provider(service.id) is service


def test_suggest_empty_model_list_gives_none(monkeypatch):
    monkeypatch.setattr(providers, "recommended", lambda: {"openai": ["gpt-5-mini"]})
    assert providers.suggest("openai", []) is None


def test_suggest_recommended_id_wins_even_if_newer_exists(monkeypatch):
    monkeypatch.setattr(providers, "recommended", lambda: {"openai": ["gpt-4.1-mini"]})
    models = ["gpt-5-mini", "gpt-4.1-mini", "gpt-4o-mini"]
    assert providers.suggest("openai", models) == "gpt-4.1-mini"


def test_suggest_recommended_pattern_picks_newest_matching_model(monkeypatch):
    monkeypatch.setattr(
        providers,
        "recommended",
        lambda: {"anthropic": [r"claude-sonnet-\d"]},
    )
    models = [
        "claude-sonnet-4-5-20250929",
        "claude-haiku-4-5-20251001",
        "claude-sonnet-4-6",
    ]
    assert providers.suggest("anthropic", models) == "claude-sonnet-4-6"


def test_suggest_falls_back_to_newest_preferred_then_first(monkeypatch):
    monkeypatch.setattr(providers, "recommended", lambda: {})
    models = ["gpt-4o", "gpt-4o-mini", "gpt-5-mini"]
    # openai prefers gpt-*-mini first; newest matching mini is gpt-5-mini
    assert providers.suggest("openai", models) == "gpt-5-mini"

    # no prefer match at all -> first model in the list
    assert providers.suggest("openai", ["some-custom-model", "another-model"]) == "some-custom-model"


def test_version_ignores_date_so_newer_model_wins():
    older = "claude-sonnet-4-5-20250929"
    newer = "claude-sonnet-4-6"
    assert providers._version(older) == (4, 5)
    assert providers._version(newer) == (4, 6)
    assert providers._version(newer) > providers._version(older)


def test_recommended_returns_empty_when_fetch_fails_and_caches_for_a_day(monkeypatch):
    monkeypatch.setattr(providers, "_recommended", (0.0, {}))
    monkeypatch.setattr("copilot.managed.outside_requests_allowed", lambda: True)

    calls = {"count": 0}

    def failing_urlopen(*args, **kwargs):
        calls["count"] += 1
        raise OSError("no network")

    monkeypatch.setattr(providers.urllib.request, "urlopen", failing_urlopen)

    assert providers.recommended() == {}
    assert calls["count"] == 1

    # cached for a day: no second fetch
    assert providers.recommended() == {}
    assert calls["count"] == 1

    # after the cache expires, it fetches again
    monkeypatch.setattr(providers, "_recommended", (0.0, {}))
    assert providers.recommended() == {}
    assert calls["count"] == 2
