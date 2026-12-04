#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Учёт токенов GigaChat: клиент → подписчик (core/api_usage.py).

Зачем
-----
Учётная запись оператора рассчитана на 361,5 млн токенов до 23.09.2027, а
программа расход не считала. Шаг 04.12.2026: клиент GigaChat разбирает блок
`usage` из ответа и передаёт запись подписчику (в приложении — таблица
`api_usage`, см. tests/integration/db/test_db_api_usage.py).

Что проверяется:

1. `recognize_text` и `complete_chat` передают расход с операцией и моделью;
2. ответ без `usage` — записи нет (честное «нет данных», а не нули);
3. сбой подписчика НЕ ломает запрос: ответ возвращается как обычно;
4. в журнал не попадают текст документа и промпт (логи без ПДн).

Сеть не используется: транспорт клиента подменяется фейком.
"""

import logging

import pytest

from core import api_usage
from core.gigachat_client import GigaChatClient


class _FakeChatResponse:
    """Ответ GigaChat: содержимое + необязательный блок usage."""

    status_code = 200

    def __init__(self, content: str, usage=None):
        self._content = content
        self._usage = usage
        self.text = content

    def json(self):
        payload = {"choices": [{"message": {"content": self._content}}]}
        if self._usage is not None:
            payload["usage"] = self._usage
        return payload


@pytest.fixture(autouse=True)
def clean_listeners():
    """Подписчики не протекают между тестами."""
    api_usage.clear_listeners()
    yield
    api_usage.clear_listeners()


@pytest.fixture
def client_and_answer(monkeypatch):
    """Клиент с подменённым транспортом; ответ задаётся в тесте."""
    import core.gigachat_client as module

    client = GigaChatClient(auth_key="synthetic-key", ca_bundle="")
    monkeypatch.setattr(client, "_get_token", lambda force=False: "TOKEN-12345")

    state = {"answer": _FakeChatResponse("{}")}

    def fake_post(url, **kwargs):
        return state["answer"]

    monkeypatch.setattr(module.requests, "post", fake_post)
    return client, state


def test_recognize_text_reports_usage(client_and_answer):
    """Распознавание текста: операция, модель и числа токенов."""
    client, state = client_and_answer
    state["answer"] = _FakeChatResponse(
        '{"driver": {}}',
        usage={"prompt_tokens": 1200, "completion_tokens": 300, "total_tokens": 1500},
    )
    records = []
    api_usage.add_listener(records.append)

    client.recognize_text("ВОДИТЕЛЬ Иванов Иван Иванович")

    assert len(records) == 1
    record = records[0]
    assert record["operation"] == "recognize_text"
    assert record["model"] == client.model
    assert (record["prompt_tokens"], record["completion_tokens"],
            record["total_tokens"]) == (1200, 300, 1500)


def test_answer_without_usage_reports_nothing(client_and_answer):
    """В ответе нет usage — записи нет (не выдумываем нули)."""
    client, state = client_and_answer
    state["answer"] = _FakeChatResponse('{"driver": {}}')
    records = []
    api_usage.add_listener(records.append)

    client.recognize_text("ВОДИТЕЛЬ")

    assert records == []


def test_agent_chat_reports_usage(client_and_answer):
    """Максимилиан: отдельная операция «agent»."""
    client, state = client_and_answer
    state["answer"] = _FakeChatResponse(
        "Здравствуйте!",
        usage={"prompt_tokens": 4000, "completion_tokens": 120},
    )
    records = []
    api_usage.add_listener(records.append)

    client.complete_chat([{"role": "user", "content": "Привет"}])

    assert len(records) == 1
    assert records[0]["operation"] == "agent"
    assert records[0]["total_tokens"] == 4120


def test_listener_failure_does_not_break_answer(client_and_answer):
    """Упавший подписчик (нет базы) не мешает распознаванию."""
    client, state = client_and_answer
    state["answer"] = _FakeChatResponse(
        '{"driver": {"full_name": "Иванов Иван Иванович"}}',
        usage={"prompt_tokens": 10, "completion_tokens": 5},
    )

    def broken(record):
        raise RuntimeError("database is locked")

    api_usage.add_listener(broken)

    parsed = client.recognize_text("ВОДИТЕЛЬ Иванов Иван Иванович")

    assert parsed["driver"]["full_name"] == "Иванов Иван Иванович"


def test_usage_logs_have_no_document_text(client_and_answer, caplog):
    """В журнале — операции и числа, без текста документа и промпта."""
    client, state = client_and_answer
    state["answer"] = _FakeChatResponse(
        '{"driver": {}}',
        usage={"prompt_tokens": 7, "completion_tokens": 3},
    )
    api_usage.add_listener(lambda record: None)

    with caplog.at_level(logging.INFO, logger="core.api_usage"):
        client.recognize_text("ВОДИТЕЛЬ Секретова Мария Петровна")

    text = "\n".join(record.getMessage() for record in caplog.records)
    assert "расход" in text
    assert "Секретова" not in text
    assert "ВОДИТЕЛЬ" not in text
