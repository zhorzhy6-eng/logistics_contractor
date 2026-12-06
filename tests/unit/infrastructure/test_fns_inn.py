#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты клиента сервиса ФНС «Узнать ИНН».

Сеть подменяется: проверяется протокол (согласие → find → get), разбор
всех состояний, капча и недоступность сервиса. Настоящие запросы в ФНС
в тестах не выполняются — иначе тест зависел бы от чужого сервиса и
отправлял персональные данные.

Данные синтетические.
"""

import json

import pytest

from infrastructure.api import fns_inn


class FakeResponse:
    """Минимальный ответ urllib: read() и контекстный менеджер."""

    def __init__(self, payload):
        self._payload = payload

    def read(self):
        return json.dumps(self._payload, ensure_ascii=False).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeOpener:
    """Подменяет opener: помнит запросы и отдаёт заранее заданные ответы."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []

    def open(self, request, timeout=None):
        body = request.data.decode("utf-8") if request.data else ""
        self.calls.append((request.full_url, body))
        return FakeResponse(self.answers.pop(0))


def make_client(answers):
    opener = FakeOpener(answers)
    return fns_inn.FnsInnClient(opener=opener), opener


# ─────────────────────────────────────────────────────────────
# Формат данных
# ─────────────────────────────────────────────────────────────

def test_format_passport_with_spaces():
    assert fns_inn.format_passport("45 09", "123456") == "45 09 123456"


def test_format_passport_digits_only():
    assert fns_inn.format_passport("4509", "123456") == "45 09 123456"


def test_format_passport_too_short():
    assert fns_inn.format_passport("45", "123") == ""


def test_validate_inn_accepts_correct_checksum():
    # ИНН физлица с корректной контрольной суммой (тестовый, не реальный).
    assert fns_inn.validate_inn("500100732259") is True


def test_validate_inn_rejects_wrong_length():
    assert fns_inn.validate_inn("7701234567") is False
    assert fns_inn.validate_inn("") is False


def test_validate_inn_rejects_wrong_checksum():
    assert fns_inn.validate_inn("500100732258") is False


# ─────────────────────────────────────────────────────────────
# Протокол: согласие → find → get
# ─────────────────────────────────────────────────────────────

def test_find_inn_returns_inn():
    client, opener = make_client([
        {},                                        # согласие
        {"requestId": "RID", "token1": "T", "captchaRequired": False},
        {"state": 1, "inn": "500100732259", "token2": "T2"},
    ])

    result = client.find_inn(
        "Иванов Иван Иванович", "01.01.1990", "45 09", "123456", "01.01.2010",
        poll_interval=0,
    )

    assert result == {"state": 1, "inn": "500100732259"}
    assert opener.calls[0][0].endswith("personal-data-proc.json")
    assert "c=find" in opener.calls[1][1]
    assert "docno=45+09+123456" in opener.calls[1][1]
    assert "c=get" in opener.calls[2][1]
    assert "requestId=RID" in opener.calls[2][1]


def test_find_inn_not_found():
    client, _ = make_client([
        {},
        {"requestId": "RID", "captchaRequired": False},
        {"state": 0},
    ])

    result = client.find_inn(
        "Иванов Иван Иванович", "01.01.1990", "45 09", "123456",
        poll_interval=0,
    )

    assert result["state"] == fns_inn.STATE_NOT_FOUND
    assert result["inn"] == ""


def test_find_inn_waits_while_pending():
    """state -1 — сервис ещё ищет; клиент переспрашивает и получает ответ."""
    client, opener = make_client([
        {},
        {"requestId": "RID", "captchaRequired": False},
        {"state": -1},
        {"state": 1, "inn": "500100732259"},
    ])

    result = client.find_inn(
        "Иванов Иван Иванович", "01.01.1990", "45 09", "123456",
        poll_interval=0,
    )

    assert result["state"] == 1
    gets = [body for _url, body in opener.calls if "c=get" in body]
    assert len(gets) == 2


def test_find_inn_gives_up_after_attempts():
    client, _ = make_client([
        {},
        {"requestId": "RID", "captchaRequired": False},
        {"state": -1}, {"state": -1},
    ])

    result = client.find_inn(
        "Иванов Иван Иванович", "01.01.1990", "45 09", "123456",
        poll_attempts=2, poll_interval=0,
    )

    assert result["state"] == fns_inn.STATE_PENDING


def test_find_inn_service_error_state():
    client, _ = make_client([
        {},
        {"requestId": "RID", "captchaRequired": False},
        {"state": -2},
    ])

    result = client.find_inn(
        "Иванов Иван Иванович", "01.01.1990", "45 09", "123456",
        poll_interval=0,
    )

    assert result["state"] == fns_inn.STATE_ERROR


def test_find_inn_requires_captcha():
    client, _ = make_client([
        {},
        {"requestId": "RID", "captchaRequired": True},
    ])

    with pytest.raises(fns_inn.FnsCaptchaRequired):
        client.find_inn(
            "Иванов Иван Иванович", "01.01.1990", "45 09", "123456",
            poll_interval=0,
        )


def test_find_inn_without_request_id_fails():
    client, _ = make_client([{}, {"captchaRequired": False}])

    with pytest.raises(fns_inn.FnsInnError):
        client.find_inn(
            "Иванов Иван Иванович", "01.01.1990", "45 09", "123456",
            poll_interval=0,
        )


def test_find_inn_without_passport_fails():
    client, _ = make_client([])

    with pytest.raises(ValueError):
        client.find_inn("Иванов Иван Иванович", "01.01.1990", "", "")


def test_find_inn_network_error():
    class BrokenOpener:
        def open(self, request, timeout=None):
            raise fns_inn.urllib.error.URLError("нет сети")

    client = fns_inn.FnsInnClient(opener=BrokenOpener())

    with pytest.raises(fns_inn.FnsInnError):
        client.find_inn(
            "Иванов Иван Иванович", "01.01.1990", "45 09", "123456",
            poll_interval=0,
        )


def test_consent_is_sent_once():
    """Согласие отправляется один раз за сессию, не на каждый поиск."""
    client, opener = make_client([
        {},
        {"requestId": "R1", "captchaRequired": False},
        {"state": 0},
        {"requestId": "R2", "captchaRequired": False},
        {"state": 0},
    ])

    client.find_inn("Иванов Иван Иванович", "01.01.1990", "45 09", "123456",
                    poll_interval=0)
    client.find_inn("Петров Пётр Петрович", "02.02.1991", "46 10", "654321",
                    poll_interval=0)

    consents = [url for url, _body in opener.calls if "personal-data" in url]
    assert len(consents) == 1
