# -*- coding: utf-8 -*-
"""
Единый HTTP-транспорт внешних клиентов (PLAN-A S3.4).

Session и HTTPAdapter(max_retries=Retry(...)) создаются в одном месте;
таймауты задаются как пара (соединение, чтение); транспорт пишет только
служебные сведения через один логгер. Заголовки, ключи, тела запросов и
ответов в лог не попадают.

GigaChat сохраняет собственный цикл повторов (прерываемая пауза, обновление
токена, смена Vision-модели), поэтому его транспорт создаётся с политикой
`total=0`, чтобы не удвоить попытки. Для DaData включены повторы POST при
429/500/502/503/504 и ошибке соединения; чтение и таймаут чтения не
повторяются — POST уже мог дойти до сервера, а понятная ошибка таймаута
должна дойти до оператора без подмены на «нет соединения».
"""

from __future__ import annotations

import logging
import time
from typing import Any, Iterable, Optional, Tuple, Union
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

#: Таймаут установки соединения по умолчанию, секунд.
DEFAULT_CONNECT_TIMEOUT = 15.0
#: Таймаут получения токена GigaChat, секунд.
AUTH_TIMEOUT = 30
#: Таймаут запросов DaData по умолчанию, секунд.
DADATA_TIMEOUT = 10
#: Таймаут запросов GigaChat по умолчанию, секунд.
GIGACHAT_TIMEOUT = 300
#: Максимальный таймаут чтения одного Vision-запроса, секунд.
VISION_MAX_READ_TIMEOUT = 90

#: Статусы, которые транспорт может повторить для POST.
RETRYABLE_STATUSES = (429, 500, 502, 503, 504)
RETRY_TOTAL = 3
RETRY_BACKOFF_FACTOR = 0.5

Timeout = Union[float, int, Tuple[float, float]]
Verify = Union[bool, str]

#: Один логгер транспорта; имя в дереве core, чтобы попадать в app/errors.log.
logger = logging.getLogger("core.http_client")


def request_timeout(
    read_timeout: float,
    connect_timeout: float = DEFAULT_CONNECT_TIMEOUT,
) -> Tuple[float, float]:
    """Единая форма таймаута requests: (соединение, чтение)."""
    read = float(read_timeout)
    connect = min(float(connect_timeout), read)
    return connect, read


def _coerce_timeout(timeout: Timeout) -> Tuple[float, float]:
    if isinstance(timeout, tuple):
        return float(timeout[0]), float(timeout[1])
    return request_timeout(timeout)


def make_retry(
    *,
    total: int = RETRY_TOTAL,
    backoff_factor: float = RETRY_BACKOFF_FACTOR,
    statuses: Iterable[int] = RETRYABLE_STATUSES,
) -> Retry:
    """Политика повторов для POST-клиентов GigaChat/DaData."""
    if total <= 0:
        # Нулевой total сам по себе не отключает status_forcelist: urllib3
        # всё равно попытается повторить статус и вернёт MaxRetryError.
        # Для клиента со своим циклом повторов отключаем всё явно.
        return Retry(
            total=0,
            connect=0,
            read=0,
            redirect=0,
            status=0,
            other=0,
            allowed_methods=frozenset(),
            status_forcelist=(),
            backoff_factor=0,
            raise_on_status=False,
            respect_retry_after_header=False,
        )
    return Retry(
        total=total,
        connect=total,
        read=0,
        status=total,
        other=0,
        allowed_methods=frozenset({"POST"}),
        status_forcelist=tuple(statuses),
        backoff_factor=backoff_factor,
        raise_on_status=False,
        respect_retry_after_header=False,
    )


def create_session(
    *,
    verify: Verify = True,
    retry: Optional[Retry] = None,
) -> requests.Session:
    """Создать Session с одним HTTPAdapter(max_retries=Retry(...)) на схему."""
    session = requests.Session()
    policy = retry if retry is not None else make_retry()
    for scheme in ("https://", "http://"):
        session.mount(scheme, HTTPAdapter(max_retries=policy))
    session.verify = verify
    return session


def _endpoint(url: str) -> str:
    """Безопасная для лога часть URL: хост и путь, без query/fragment."""
    parts = urlsplit(url)
    return f"{parts.hostname or ''}{parts.path or '/'}"


class HttpClient:
    """Тонкая обёртка над Session: таймауты, verify и служебный лог."""

    def __init__(
        self,
        *,
        timeout: Timeout,
        verify: Verify = True,
        retry: Optional[Retry] = None,
        session: Optional[requests.Session] = None,
    ) -> None:
        self.default_timeout = _coerce_timeout(timeout)
        self.verify = verify
        self._owns_session = session is None
        self._session = (
            session
            if session is not None
            else create_session(verify=verify, retry=retry)
        )

    @property
    def session(self) -> requests.Session:
        """Сессия транспорта (для проверок и осознанной настройки)."""
        return self._session

    def close(self) -> None:
        """Закрыть соединения, созданные этим HttpClient."""
        if self._owns_session:
            self._session.close()

    def post(self, url: str, **kwargs: Any) -> requests.Response:
        """Отправить POST через Session с едиными таймаутами и verify."""
        timeout = kwargs.get("timeout")
        kwargs["timeout"] = (
            self.default_timeout if timeout is None else _coerce_timeout(timeout)
        )
        kwargs.setdefault("verify", self.verify)
        started = time.perf_counter()
        try:
            response = self._session.post(url, **kwargs)
        except requests.exceptions.RequestException as exc:
            logger.debug(
                "HTTP POST %s: ошибка %s", _endpoint(url), type(exc).__name__
            )
            raise
        logger.debug(
            "HTTP POST %s: статус=%s | время=%.0f мс",
            _endpoint(url),
            response.status_code,
            (time.perf_counter() - started) * 1000,
        )
        return response


__all__ = [
    "AUTH_TIMEOUT",
    "DADATA_TIMEOUT",
    "DEFAULT_CONNECT_TIMEOUT",
    "GIGACHAT_TIMEOUT",
    "HttpClient",
    "RETRYABLE_STATUSES",
    "RETRY_BACKOFF_FACTOR",
    "RETRY_TOTAL",
    "VISION_MAX_READ_TIMEOUT",
    "create_session",
    "logger",
    "make_retry",
    "request_timeout",
]
