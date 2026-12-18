# -*- coding: utf-8 -*-
"""
Единый HTTP-клиент GigaChat/DaData (PLAN-A S3.4).

Сеть не трогается: Session подменяется двойниками. Проверяются политика
Retry на адаптере, единые пары таймаутов, обработка 429/500/таймаута,
передача verify и отсутствие секретов/ПДн в журнале транспорта.
"""

from __future__ import annotations

import logging

import pytest
import requests
from requests.adapters import HTTPAdapter

from infrastructure.api import http


class FakeSession:
    """Минимальный двойник requests.Session для транспорта."""

    def __init__(self, response=None, error: BaseException | None = None):
        self.response = response
        self.error = error
        self.calls: list[tuple[str, dict]] = []
        self.closed = False

    def post(self, url: str, **kwargs):
        self.calls.append((url, kwargs))
        if self.error is not None:
            raise self.error
        return self.response

    def close(self) -> None:
        self.closed = True


class FakeResponse:
    def __init__(self, status_code: int = 200, text: str = ""):
        self.status_code = status_code
        self.text = text


def test_request_timeout_is_single_connect_read_pair():
    assert http.request_timeout(http.GIGACHAT_TIMEOUT) == (15.0, 300.0)
    assert http.request_timeout(http.AUTH_TIMEOUT) == (15.0, 30.0)
    assert http.request_timeout(http.DADATA_TIMEOUT) == (10.0, 10.0)
    assert http.request_timeout(http.VISION_MAX_READ_TIMEOUT) == (15.0, 90.0)


def test_default_session_mounts_retry_adapter_for_post_statuses():
    session = http.create_session()
    try:
        for prefix in ("https://", "http://"):
            adapter = session.get_adapter(prefix + "api.example.test")
            assert isinstance(adapter, HTTPAdapter)
            retry = adapter.max_retries
            assert retry.total == http.RETRY_TOTAL == 3
            assert retry.status == 3
            assert retry.connect == 3
            assert retry.read == 0
            assert "POST" in retry.allowed_methods
            assert set(retry.status_forcelist) == set(http.RETRYABLE_STATUSES)
            assert retry.raise_on_status is False
            assert retry.respect_retry_after_header is False
            for status in (429, 500, 502, 503, 504):
                assert retry.is_retry("POST", status)
            assert not retry.is_retry("POST", 400)
            assert not retry.is_retry("POST", 401)
    finally:
        session.close()


def test_zero_retry_policy_is_used_when_client_retries_itself():
    retry = http.make_retry(total=0)

    assert retry.total == 0
    assert not retry.is_retry("POST", 429)

    session = http.create_session(retry=retry)
    try:
        assert session.get_adapter("https://api.example.test").max_retries.total == 0
    finally:
        session.close()


def test_gigachat_and_dadata_use_distinct_sessions_with_expected_policies():
    from infrastructure.api.dadata import DadataClient
    from infrastructure.api.gigachat import GigaChatClient

    giga = GigaChatClient(auth_key="c3ludGhldGljLWtleQ==", ca_bundle="")
    dada = DadataClient(api_key="synthetic-dadata-key")
    try:
        assert giga._http.session is not dada._http.session
        assert giga._http.session.get_adapter(
            "https://api.giga.chat/"
        ).max_retries.total == 0
        assert dada._http.session.get_adapter(
            "https://suggestions.dadata.ru/"
        ).max_retries.total == 3
    finally:
        giga._http.close()
        dada._http.close()


def test_http_client_posts_with_session_defaults():
    response = FakeResponse(200)
    session = FakeSession(response=response)
    client = http.HttpClient(
        timeout=http.AUTH_TIMEOUT, verify="/tmp/ca.pem", session=session
    )

    actual = client.post(
        "https://api.giga.chat/v1/chat/completions?token=secret",
        headers={"Authorization": "Bearer SECRET"},
        json={"text": "Иванов Иван Иванович"},
    )

    assert actual is response
    assert len(session.calls) == 1
    url, kwargs = session.calls[0]
    assert url.endswith("?token=secret")
    assert kwargs["timeout"] == (15.0, 30.0)
    assert kwargs["verify"] == "/tmp/ca.pem"
    assert kwargs["headers"] == {"Authorization": "Bearer SECRET"}
    assert kwargs["json"] == {"text": "Иванов Иван Иванович"}


def test_http_client_returns_429_and_500_to_caller():
    for status in (429, 500):
        session = FakeSession(response=FakeResponse(status))
        client = http.HttpClient(timeout=http.DADATA_TIMEOUT, session=session)

        response = client.post("https://suggestions.dadata.ru/party", json={})

        assert response.status_code == status
        assert len(session.calls) == 1


def test_http_client_propagates_timeout_for_caller_mapping():
    error = requests.exceptions.ReadTimeout("timed out")
    session = FakeSession(error=error)
    client = http.HttpClient(timeout=http.DADATA_TIMEOUT, session=session)

    with pytest.raises(requests.exceptions.Timeout) as caught:
        client.post("https://suggestions.dadata.ru/party", json={})

    assert caught.value is error
    assert len(session.calls) == 1


def test_http_client_overrides_timeout_and_verify_per_call():
    session = FakeSession(response=FakeResponse(200))
    client = http.HttpClient(timeout=http.GIGACHAT_TIMEOUT, session=session)

    client.post(
        "https://api.giga.chat/v1/files",
        timeout=45,
        verify="/custom/ca.pem",
    )

    _, kwargs = session.calls[0]
    assert kwargs["timeout"] == (15.0, 45.0)
    assert kwargs["verify"] == "/custom/ca.pem"


def test_http_client_logs_service_data_only_via_one_transport_logger(caplog):
    session = FakeSession(response=FakeResponse(200))
    client = http.HttpClient(timeout=http.AUTH_TIMEOUT, session=session)

    with caplog.at_level(logging.DEBUG, logger="core.http_client"):
        client.post(
            "https://api.giga.chat/v1/chat/completions?access_token=SECRET",
            headers={"Authorization": "Bearer SECRET"},
            json={"text": "Иванов Иван Иванович"},
        )

    records = [r for r in caplog.records if r.name == "core.http_client"]
    assert records
    assert any("статус=200" in record.getMessage() for record in records)
    text = "\n".join(record.getMessage() for record in records)
    assert "SECRET" not in text
    assert "Иванов" not in text
    assert "core.http_client" in caplog.text
