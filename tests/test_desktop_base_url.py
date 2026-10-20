import os

from flashcard_guru_remote.desktop.base_url import (
    DEFAULT_BASE_URL,
    ENV_VAR,
    resolve_base_url,
)


def test_default_base_url(monkeypatch):
    monkeypatch.delenv(ENV_VAR, raising=False)
    assert resolve_base_url() == DEFAULT_BASE_URL
    assert resolve_base_url({}) == DEFAULT_BASE_URL


def test_env_overrides_config(monkeypatch):
    monkeypatch.setenv(ENV_VAR, "http://localhost:3000/")
    assert (
        resolve_base_url({"guruowl_base_url": "https://other.example"})
        == "http://localhost:3000"
    )


def test_config_override(monkeypatch):
    monkeypatch.delenv(ENV_VAR, raising=False)
    assert (
        resolve_base_url({"guruowl_base_url": "http://127.0.0.1:8787/"})
        == "http://127.0.0.1:8787"
    )
