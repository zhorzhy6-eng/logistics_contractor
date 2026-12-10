# -*- coding: utf-8 -*-
"""Общая фабрика клиента GigaChat (ETRN-56, ui/gigachat_factory.py)."""

from __future__ import annotations

import core.secrets_store as secrets_store
import ui.gigachat_factory as factory


class FakeSettings:
    """Настройки по умолчанию (значения фабрике не важны)."""

    def get_str(self, key, default=""):
        return default

    def get_int(self, key, default=0):
        return default

    def get_bool(self, key, default=True):
        return default


class FakeClient:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


def test_missing_key_returns_code(monkeypatch):
    monkeypatch.setattr(secrets_store, "get_gigachat_key", lambda: "  ")

    client, code, message = factory.build_gigachat_client()

    assert client is None
    assert code == factory.ERROR_MISSING
    assert message == secrets_store.MISSING_KEY_MESSAGE


def test_non_ascii_key_is_rejected_with_position(monkeypatch):
    """HTTP-заголовок Authorization допускает только latin-1."""
    monkeypatch.setattr(secrets_store, "get_gigachat_key", lambda: "ключ-1")

    client, code, message = factory.build_gigachat_client()

    assert client is None
    assert code == factory.ERROR_NON_ASCII
    assert "не-ASCII" in message and "позиция" in message


def test_client_is_built_from_settings(monkeypatch):
    monkeypatch.setattr(secrets_store, "get_gigachat_key", lambda: "abc-key")
    monkeypatch.setattr(factory, "GigaChatClient", FakeClient)
    monkeypatch.setattr(factory, "get_settings_service", lambda: FakeSettings())

    client, code, message = factory.build_gigachat_client()

    assert isinstance(client, FakeClient)
    assert code == "" and message == ""
    assert client.kwargs["auth_key"] == "abc-key"


def test_client_creation_error_is_reported(monkeypatch):
    monkeypatch.setattr(secrets_store, "get_gigachat_key", lambda: "abc-key")

    def broken(**kwargs):
        raise RuntimeError("нет библиотеки")

    monkeypatch.setattr(factory, "GigaChatClient", broken)
    monkeypatch.setattr(factory, "get_settings_service", lambda: FakeSettings())

    client, code, message = factory.build_gigachat_client()

    assert client is None
    assert code == factory.ERROR_CREATE
    assert "Не удалось инициализировать GigaChat" in message


def test_dialog_message_adds_storage_hint_only_for_missing_key():
    text = factory.dialog_message(factory.ERROR_MISSING, "Нет ключа")
    assert text.startswith("Нет ключа")
    assert factory.KEY_STORAGE_HINT in text

    other = factory.dialog_message(factory.ERROR_CREATE, "Ошибка")
    assert other == "Ошибка"
