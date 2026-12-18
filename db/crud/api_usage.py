#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Таблица `api_usage`: расход токенов GigaChat по запросам.

Зачем
-----
Учётная запись оператора рассчитана на 361,5 млн токенов до 23.09.2027, а
программа не считала расход вовсе (см. `core/api_usage.py`). Здесь — край
учёта: одна строка на успешный запрос к GigaChat (операция, модель, три
числа токенов, время). Персональных данных в таблице нет.

Кто пишет
---------
`main.py` регистрирует `record_api_usage` подписчиком в `core.api_usage`;
клиент GigaChat зовёт `record_usage()` после каждого ответа, а подписчик
кладёт строку сюда. Если подписчик упал, запрос всё равно не ломается.

Почему отдельная таблица, а не счётчик в `app_meta`
---------------------------------------------------
Из строк видно не только «сколько всего», но и «что дороже»: распознавание
текста, Vision или Максимилиан, и какая модель. Это же нужно для будущего
прогноза исчерпания лимита.
"""

import logging
import sqlite3
from typing import Any, Dict, List, Mapping, Optional

from db.connection import get_connection

logger = logging.getLogger("db.crud.api_usage")

#: Поля записи, которые пишутся в таблицу (порядок важен для INSERT).
USAGE_FIELDS = (
    "provider", "model", "operation",
    "prompt_tokens", "completion_tokens", "total_tokens", "created_at",
)

#: Создание таблицы учёта. Живёт рядом с кодом, который её заполняет (как у
#: таблиц агента: agent_history/agent_memory). Новых колонок у существующих
#: таблиц нет, поэтому в _needs_migration запись не нужна: CREATE TABLE IF
#: NOT EXISTS безопасен и на чистой, и на рабочей базе.
CREATE_TABLE_SQL = """
    CREATE TABLE IF NOT EXISTS api_usage (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        provider TEXT,
        model TEXT,
        operation TEXT,
        prompt_tokens INTEGER DEFAULT 0,
        completion_tokens INTEGER DEFAULT 0,
        total_tokens INTEGER DEFAULT 0,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
"""

#: Статические SELECT'ы для разбивки по модели и операции. Раньше имя
#: колонки подставлялось f-строкой; теперь SQL-текст один из двух литералов.
_GROUPED_QUERIES = {
    "model": (
        "SELECT COALESCE(NULLIF(TRIM(model), ''), '—') AS name, "
        "       COUNT(*) AS requests, "
        "       COALESCE(SUM(total_tokens), 0) AS tokens "
        "FROM api_usage {where} GROUP BY name ORDER BY tokens DESC"
    ),
    "operation": (
        "SELECT COALESCE(NULLIF(TRIM(operation), ''), '—') AS name, "
        "       COUNT(*) AS requests, "
        "       COALESCE(SUM(total_tokens), 0) AS tokens "
        "FROM api_usage {where} GROUP BY name ORDER BY tokens DESC"
    ),
}


def record_api_usage(
    record: Mapping[str, Any],
    conn: Optional[sqlite3.Connection] = None,
) -> int:
    """
    Пишет одну строку расхода токенов.

    :param record: запись из `core.api_usage.record_usage`: provider, model,
        operation, prompt_tokens, completion_tokens, total_tokens, created_at.
    :param conn: открытое соединение (None — своё, с коммитом).
    :return: id строки.
    """
    own_connection = conn is None
    if conn is None:
        conn = get_connection()

    payload = {field: record.get(field) for field in USAGE_FIELDS}
    for field in ("prompt_tokens", "completion_tokens", "total_tokens"):
        payload[field] = int(payload.get(field) or 0)
    for field in ("provider", "model", "operation", "created_at"):
        payload[field] = str(payload.get(field) or "")

    try:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO api_usage (
                provider, model, operation,
                prompt_tokens, completion_tokens, total_tokens, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, COALESCE(NULLIF(?, ''), CURRENT_TIMESTAMP))
        """, (
            payload["provider"], payload["model"], payload["operation"],
            payload["prompt_tokens"], payload["completion_tokens"],
            payload["total_tokens"], payload["created_at"],
        ))
        usage_id = cursor.lastrowid
        if own_connection:
            conn.commit()
    finally:
        if own_connection:
            conn.close()

    logger.debug(
        "Учёт токенов: строка записана | операция=%s | всего=%s",
        payload["operation"] or "—", payload["total_tokens"],
    )
    return int(usage_id)


def _window_where(since: str, until: str) -> tuple:
    """Условие периода для SQL: (строка WHERE, параметры)."""
    conditions = []
    params: List[Any] = []
    if since:
        conditions.append("date(created_at) >= date(?)")
        params.append(since)
    if until:
        conditions.append("date(created_at) <= date(?)")
        params.append(until)
    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
    return where, params


def usage_summary(
    since: str = "",
    until: str = "",
    conn: Optional[sqlite3.Connection] = None,
) -> Dict[str, Any]:
    """
    Сводка расхода токенов за период.

    :param since: первая дата периода (ISO); пусто — с начала учёта.
    :param until: последняя дата периода (ISO); пусто — по сегодня.
    :param conn: открытое соединение (None — своё).
    :return: ``{"requests", "prompt_tokens", "completion_tokens",
        "total_tokens", "by_model": [...], "by_operation": [...],
        "since", "until"}``. Пустая таблица — нули, а не None.
    """
    own_connection = conn is None
    if conn is None:
        conn = get_connection()
    try:
        cursor = conn.cursor()
        where, params = _window_where(str(since or ""), str(until or ""))

        cursor.execute(
            "SELECT COUNT(*), "
            "       COALESCE(SUM(prompt_tokens), 0), "
            "       COALESCE(SUM(completion_tokens), 0), "
            "       COALESCE(SUM(total_tokens), 0) "
            f"FROM api_usage {where}",
            params,
        )
        requests, prompt, completion, total = cursor.fetchone()

        def grouped(column: str) -> List[Dict[str, Any]]:
            template = _GROUPED_QUERIES.get(column)
            if template is None:
                raise ValueError(f"Неизвестная колонка разбивки: {column!r}")
            cursor.execute(
                template.format(where=where),
                params,
            )
            return [
                {"name": row[0], "requests": row[1], "total_tokens": row[2]}
                for row in cursor.fetchall()
            ]

        return {
            "requests": int(requests or 0),
            "prompt_tokens": int(prompt or 0),
            "completion_tokens": int(completion or 0),
            "total_tokens": int(total or 0),
            "by_model": grouped("model"),
            "by_operation": grouped("operation"),
            "since": str(since or ""),
            "until": str(until or ""),
        }
    finally:
        if own_connection:
            conn.close()


def recent_usage(
    limit: int = 20,
    conn: Optional[sqlite3.Connection] = None,
) -> List[Dict[str, Any]]:
    """Последние записи расхода (новые сверху) — для отчёта диагностики."""
    own_connection = conn is None
    if conn is None:
        conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, provider, model, operation, prompt_tokens, "
            "       completion_tokens, total_tokens, created_at "
            "FROM api_usage ORDER BY id DESC LIMIT ?",
            (max(1, int(limit)),),
        )
        columns = [desc[0] for desc in cursor.description]
        return [dict(zip(columns, row)) for row in cursor.fetchall()]
    finally:
        if own_connection:
            conn.close()


__all__ = [
    "CREATE_TABLE_SQL",
    "USAGE_FIELDS",
    "recent_usage",
    "record_api_usage",
    "usage_summary",
]
