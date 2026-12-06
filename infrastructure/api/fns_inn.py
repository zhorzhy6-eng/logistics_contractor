#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Получение ИНН физического лица через сервис ФНС «Узнать ИНН».

Зачем
-----
В титуле ЭТрН у водителя есть необязательное поле ``СвВодит@ИННФЛ``.
У ИП и самозанятых это тот же ИНН, что у предпринимателя, и бухгалтерия
его знает не всегда. Сервис ФНС https://service.nalog.ru/inn.do умеет
искать ИНН по ФИО, дате рождения и паспорту.

Как это работает (проверено прототипом 06.12.2026)
--------------------------------------------------
Сервис — обычная HTML-форма без официального API, но её запросы можно
повторить:

1. ``POST /static/personal-data-proc.json`` — согласие на обработку
   персональных данных (сервис без него не отвечает), ставит cookie.
2. ``POST /inn-new-proc.json`` с ``c=find`` и данными документа —
   возвращает ``requestId`` и признак ``captchaRequired``.
3. ``POST /inn-new-proc.json`` с ``c=get`` и ``requestId`` — состояние:
   ``1`` — найден (поле ``inn``), ``0`` — не найден, ``-1`` — ещё ищут,
   ``-2`` — ошибка сервиса.

Границы
-------
Это неофициальный интерфейс: ФНС может включить капчу или поменять
формат. Модуль не притворяется, что гарантирует результат: капча
возвращается отдельным исключением, а ПДн не логируются (только
состояние). Решение об отправке данных принимает оператор.

Сеть — край системы: здесь только HTTP и разбор ответа, без БД и Qt.
"""

import json
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar
from typing import Any, Dict, Optional

logger = logging.getLogger("infrastructure.api.fns_inn")

BASE_URL = "https://service.nalog.ru"
CONSENT_URL = f"{BASE_URL}/static/personal-data-proc.json"
FIND_URL = f"{BASE_URL}/inn-new-proc.json"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

#: Состояния сервиса (поле state в ответе c=get).
STATE_NOT_FOUND = 0
STATE_FOUND = 1
STATE_PENDING = -1
STATE_ERROR = -2

#: Тип документа: 21 — паспорт гражданина РФ.
DOCTYPE_PASSPORT_RF = "21"

#: Сколько раз переспрашивать, пока сервис ищет (шаг 2 с, всего ~10 с).
POLL_ATTEMPTS = 5
POLL_INTERVAL = 2.0


class FnsInnError(RuntimeError):
    """Сервис ФНС недоступен или ответил не так, как ожидалось."""


class FnsCaptchaRequired(FnsInnError):
    """Сервис требует ввод капчи — автоматический поиск невозможен."""


def format_passport(series: str, number: str) -> str:
    """
    Паспорт в формате сервиса: «45 09 123456».

    Сервис ждёт серию и номер через пробелы; без них отвечает ошибкой
    формата «99 99 9999990».
    """
    digits = re.sub(r"\D", "", f"{series or ''}{number or ''}")
    if len(digits) < 10:
        return ""
    return f"{digits[:2]} {digits[2:4]} {digits[4:10]}"


def _format_date(value: str) -> str:
    """Дата в ДД.ММ.ГГГГ; ISO тоже принимается."""
    text = str(value or "").strip()
    match = re.match(r"^(\d{4})-(\d{2})-(\d{2})", text)
    if match:
        year, month, day = match.groups()
        return f"{day}.{month}.{year}"
    return text


class FnsInnClient:
    """Клиент сервиса «Узнать ИНН». Один экземпляр — одна сессия."""

    def __init__(self, timeout: float = 20.0, opener: Any = None):
        self.timeout = timeout
        self._cookies = CookieJar()
        self._opener = opener or urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self._cookies)
        )
        self._consented = False

    # ─────────────────────────────────────────────────────────
    # HTTP
    # ─────────────────────────────────────────────────────────

    def _request(self, url: str, data: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        headers = {
            "User-Agent": USER_AGENT,
            "Accept-Language": "ru-RU,ru;q=0.9",
            "X-Requested-With": "XMLHttpRequest",
            "Referer": f"{BASE_URL}/inn.do",
        }
        body = None
        if data is not None:
            body = urllib.parse.urlencode(data).encode("utf-8")
            headers["Content-Type"] = (
                "application/x-www-form-urlencoded; charset=UTF-8"
            )
        request = urllib.request.Request(url, data=body, headers=headers)
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                payload = response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            payload = exc.read().decode("utf-8", "replace")
            try:
                return json.loads(payload)
            except json.JSONDecodeError as decode_error:
                raise FnsInnError(f"HTTP {exc.code}") from decode_error
        except (urllib.error.URLError, TimeoutError) as exc:
            raise FnsInnError(type(exc).__name__) from exc
        try:
            return json.loads(payload)
        except json.JSONDecodeError as exc:
            raise FnsInnError("ответ не JSON") from exc

    def _consent(self) -> None:
        """
        Согласие на обработку ПДн.

        Без него сервис отдаёт страницу согласия вместо формы. Это шаг
        самого сервиса ФНС, а не передача данных третьему лицу: данные
        уходят только в ФНС. Решение отправить их принимает оператор.
        """
        if self._consented:
            return
        self._request(
            CONSENT_URL,
            {"from": "/inn.do", "svc": "inn", "personalData": "1"},
        )
        self._consented = True

    # ─────────────────────────────────────────────────────────
    # Поиск
    # ─────────────────────────────────────────────────────────

    def find_inn(
        self,
        full_name: str,
        birth_date: str,
        passport_series: str,
        passport_number: str,
        passport_issue_date: str = "",
        *,
        poll_attempts: int = POLL_ATTEMPTS,
        poll_interval: float = POLL_INTERVAL,
    ) -> Dict[str, Any]:
        """
        Ищет ИНН по ФИО, дате рождения и паспорту.

        :return: ``{"state": int, "inn": str}``: state 1 — найден,
                 0 — не найден, -1 — не дождались, -2 — ошибка сервиса.
        :raises FnsCaptchaRequired: сервис просит капчу.
        :raises FnsInnError: сеть недоступна или ответ не разобран.
        """
        document = format_passport(passport_series, passport_number)
        if not document:
            raise ValueError("нужны серия и номер паспорта")

        parts = str(full_name or "").split()
        surname = parts[0] if parts else ""
        name = parts[1] if len(parts) > 1 else ""
        patronymic = " ".join(parts[2:]) if len(parts) > 2 else ""

        self._consent()
        found = self._request(FIND_URL, {
            "c": "find",
            "fam": surname,
            "nam": name,
            "otch": patronymic,
            "bdate": _format_date(birth_date),
            "doctype": DOCTYPE_PASSPORT_RF,
            "docno": document,
            "docdt": _format_date(passport_issue_date),
            "captcha": "",
            "captchaToken": "",
        })
        request_id = str(found.get("requestId") or "")
        if not request_id:
            raise FnsInnError("сервис не выдал requestId")
        if found.get("captchaRequired"):
            raise FnsCaptchaRequired("сервис требует ввод капчи")
        logger.info("ФНС: запрос принят, идёт поиск")

        state = STATE_PENDING
        inn = ""
        for _attempt in range(max(1, int(poll_attempts))):
            time.sleep(poll_interval)
            answer = self._request(FIND_URL, {"c": "get", "requestId": request_id})
            state = int(answer.get("state", STATE_ERROR))
            inn = str(answer.get("inn") or "").strip()
            if state != STATE_PENDING:
                break
        logger.info("ФНС: состояние поиска %s", state)
        return {"state": state, "inn": inn}


def validate_inn(inn: str) -> bool:
    """Проверка ИНН физлица/ИП: 12 цифр и контрольная сумма."""
    from core.validation.checksums import inn_checksum_ok

    text = re.sub(r"\D", "", str(inn or ""))
    if len(text) != 12:
        return False
    return bool(inn_checksum_ok(text))


__all__ = [
    "FnsCaptchaRequired",
    "FnsInnClient",
    "FnsInnError",
    "STATE_ERROR",
    "STATE_FOUND",
    "STATE_NOT_FOUND",
    "STATE_PENDING",
    "format_passport",
    "validate_inn",
]
