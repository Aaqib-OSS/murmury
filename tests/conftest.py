"""What every test gets: a credential store in memory, so no test can read or write the real Keychain or
Credential Manager (and a new Python never makes macOS ask for access). A test that needs its own fake still
installs it with monkeypatch.setitem(sys.modules, "keyring", ...), which replaces this one for that test."""

import sys
from types import SimpleNamespace

import pytest


@pytest.fixture(autouse=True)
def no_real_keychain(monkeypatch):
    store: dict[tuple[str, str], str] = {}

    def delete(service: str, account: str) -> None:
        if (service, account) not in store:
            raise KeyError(account)  # like keyring's PasswordDeleteError: nothing to delete
        del store[(service, account)]

    monkeypatch.setitem(sys.modules, "keyring", SimpleNamespace(
        get_password=lambda service, account: store.get((service, account)),
        set_password=lambda service, account, value: store.__setitem__((service, account), value),
        delete_password=delete))
    from copilot import connectors, providers

    providers._keychain_cache.clear()
    connectors._keychain_cache.clear()
    yield store
    providers._keychain_cache.clear()
    connectors._keychain_cache.clear()
