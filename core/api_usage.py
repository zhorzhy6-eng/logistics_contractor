#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Учёт расходования токенов GigaChat (без персональных данных).

Зачем
-----
Учётная запись оператора рассчитана на 361,5 млн токенов до 23.09.2027, но
программа не считала расход вовсе: в журнале — только «ответ получен».
Оценить, сколько съедают распознавание, Максимилиан и Vision, было нечем,
и о приближении к лимиту узнать было негде.

Как устроено
------------
`infrastructure/api/gigachat.py` после каждого успешного ответа зовёт
`record_usage(payload, …)` — здесь разбирается блок `usage` из ответа
(prompt/completion/total) и передаётся ПОДПИСЧИКАМ. Само хранение — край:
`db/crud/api_usage.py` пишет строку в таблицу `api_usage`, а `main.py`
регистрирует подписчика при запуске (`set_listener`). Ядро про базу не
знает, инфраструктура — про SQL.

Почему через подписчика, а не прямым импортом базы
--------------------------------------------------
`core/__init__.py` импортирует `infrastructure.api.gigachat`, а тот —
`core.*`; прямой `from db…` в клиенте добавил бы в этот клубок ещё одну
ветку. Подписчик разрывает связь: клиент знает только этот модуль, который
зависит от стандартной библиотеки.

Сбой учёта НЕ ломает запрос
---------------------------
Если подписчик упал (нет базы, заперта таблица), ошибка уходит в журнал
предупреждением, а ответ пользователю возвращается как обычно: учёт — не
повод терять распознанный документ.

Логи без персональных данных
----------------------------
В журнал идут только числа и названия операций: ни промпта, ни ответа,
ни имён полей.
"""

import logging
from datetime import datetime
from typing import Any, Callable, Dict, List, Mapping, Optional

logger = logging.getLogger("core.api_usage")

#: Провайдер по умолчанию (пока считаем только GigaChat).
PROVIDER_GIGACHAT = "gigachat"

#: Ключи блока `usage` в ответе GigaChat (формат как у OpenAI-совместимых API).
PROMPT_KEY = "prompt_tokens"
COMPLETION_KEY = "completion_tokens"
TOTAL_KEY = "total_tokens"

#: Подписчики: получают готовую запись расхода (dict) и пишут её на краю.
_listeners: List[Callable[[Dict[str, Any]], None]] = []


def set_listener(listener: Optional[Callable[[Dict[str, Any]], None]]) -> None:
    """
    Регистрирует одного подписчика (повторный вызов заменяет предыдущего).

    В приложении это `main.py` → `db.crud.api_usage.record_api_usage`.
    """
    _listeners.clear()
    if listener is not None:
        _listeners.append(listener)
    logger.debug("Учёт токенов: подписчиков %s", len(_listeners))


def add_listener(listener: Callable[[Dict[str, Any]], None]) -> None:
    """Добавляет подписчика, не убирая прежних (нужно тестам и инструментам)."""
    if listener is not None:
        _listeners.append(listener)


def clear_listeners() -> None:
    """Снимает всех подписчиков (тесты, завершение работы)."""
    _listeners.clear()


def parse_usage(payload: Any) -> Optional[Dict[str, int]]:
    """
    Блок `usage` из ответа API → три числа токенов.

    Понимает и `total_tokens`, и случай, когда он не пришёл (тогда сумма
    считается из prompt + completion). Мусор и отсутствие блока — None:
    «нет данных» честнее, чем 0 токенов в отчёте.

    :param payload: разобранный JSON ответа (`dict`).
    :return: ``{"prompt_tokens", "completion_tokens", "total_tokens"}``
        или None.
    """
    if not isinstance(payload, Mapping):
        return None
    usage = payload.get("usage")
    if not isinstance(usage, Mapping):
        return None

    prompt = _as_int(usage.get(PROMPT_KEY))
    completion = _as_int(usage.get(COMPLETION_KEY))
    total = _as_int(usage.get(TOTAL_KEY))

    if prompt is None and completion is None and total is None:
        return None

    prompt = prompt or 0
    completion = completion or 0
    if total is None or total < prompt + completion:
        total = prompt + completion
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": total,
    }


def _as_int(value: Any) -> Optional[int]:
    """Число из значения API: int/float/строка цифр; иначе None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def record_usage(
    payload: Any,
    *,
    provider: str = PROVIDER_GIGACHAT,
    model: str = "",
    operation: str = "",
    now: Optional[datetime] = None,
) -> Optional[Dict[str, Any]]:
    """
    Фиксирует расход из ответа API и передаёт запись подписчикам.

    :param payload: разобранный JSON ответа (`dict` с блоком `usage`).
    :param provider: провайдер («gigachat»).
    :param model: модель, которой ушёл запрос (для сводки по моделям).
    :param operation: операция («recognize_text», «recognize_image», «agent»).
    :param now: момент записи (None — сейчас; параметр для тестов).
    :return: запись расхода или None, если в ответе нет `usage`.
    """
    usage = parse_usage(payload)
    if usage is None:
        return None

    record: Dict[str, Any] = {
        "provider": str(provider or PROVIDER_GIGACHAT),
        "model": str(model or ""),
        "operation": str(operation or ""),
        "created_at": (now or datetime.now()).strftime("%Y-%m-%d %H:%M:%S"),
        **usage,
    }
    logger.info(
        "GigaChat: расход | операция=%s | prompt=%s | completion=%s | всего=%s",
        record["operation"] or "—",
        record["prompt_tokens"],
        record["completion_tokens"],
        record["total_tokens"],
    )

    for listener in tuple(_listeners):
        try:
            listener(record)
        except Exception as error:  # noqa: BLE001 — учёт не должен ломать запрос
            logger.warning(
                "Учёт токенов: подписчик не записал расход (%s)",
                type(error).__name__,
            )
    return record


def month_start(now: Optional[datetime] = None) -> str:
    """
    Первое число текущего месяца (ISO) — окно «расход за месяц».

    Считается от переданного момента: тест не должен зависеть от даты
    прогона.
    """
    moment = now or datetime.now()
    return moment.replace(day=1).strftime("%Y-%m-%d")


__all__ = [
    "PROVIDER_GIGACHAT",
    "add_listener",
    "clear_listeners",
    "month_start",
    "parse_usage",
    "record_usage",
    "set_listener",
]
