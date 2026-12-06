#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Справочник терминалов (складов) погрузки.

Зачем
-----
В титуле ЭТрН владелец места погрузки — отдельный блок (``ВладИнфр`` с
реквизитами), и в образцах Контура он заполнен в 21 случае из 22. Склады
разные, а вводить наименование, ИНН, КПП и телефон каждый раз — это
ошибки в реквизитах. Поэтому склад заводится один раз и выбирается в
окне накладной.

Как хранится
------------
Уникальность — пара «наименование + ИНН»: один и тот же склад мог быть
заведён дважды с разным написанием, а разные склады могут называться
одинаково («Склад №1» у двух юрлиц).
"""

import logging
import sqlite3
from typing import Any, Dict, List, Optional

from db.connection import get_connection

logger = logging.getLogger("db.crud.terminals")


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def get_terminals(limit: int = 300) -> List[Dict[str, Any]]:
    """Все терминалы по алфавиту (сначала часто используемые)."""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM terminals ORDER BY usage_count DESC, name COLLATE NOCASE "
            "LIMIT ?",
            (int(limit),),
        )
        rows = cursor.fetchall()
        cols = [desc[0] for desc in cursor.description]
        return [dict(zip(cols, row)) for row in rows]
    finally:
        conn.close()


def find_terminal(name: str = "", inn: str = "") -> Optional[Dict[str, Any]]:
    """Терминал по наименованию и/или ИНН (для подстановки в окне)."""
    name = _text(name)
    inn = _text(inn)
    if not name and not inn:
        return None
    conn = get_connection()
    try:
        cursor = conn.cursor()
        if name and inn:
            cursor.execute(
                "SELECT * FROM terminals WHERE name = ? AND inn = ?", (name, inn)
            )
        elif inn:
            cursor.execute("SELECT * FROM terminals WHERE inn = ?", (inn,))
        else:
            cursor.execute(
                "SELECT * FROM terminals WHERE name = ? COLLATE NOCASE", (name,)
            )
        row = cursor.fetchone()
        if not row:
            return None
        cols = [desc[0] for desc in cursor.description]
        return dict(zip(cols, row))
    finally:
        conn.close()


def save_terminal(data: Dict[str, Any]) -> Optional[int]:
    """
    Создаёт или обновляет терминал; возвращает id.

    Пустое наименование — не запись: без него склад не выбрать. Повторное
    сохранение того же склада увеличивает счётчик использования и обновляет
    реквизиты (телефон могли исправить).
    """
    name = _text(data.get("name"))
    if not name:
        return None
    inn = _text(data.get("inn"))
    kpp = _text(data.get("kpp"))
    phone = _text(data.get("phone"))
    address = _text(data.get("address"))

    conn = None
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id FROM terminals WHERE name = ? AND COALESCE(inn, '') = ?",
            (name, inn),
        )
        row = cursor.fetchone()
        if row:
            terminal_id = row[0]
            cursor.execute(
                "UPDATE terminals SET kpp = ?, phone = ?, address = ?, "
                "usage_count = usage_count + 1 WHERE id = ?",
                (kpp, phone, address, terminal_id),
            )
        else:
            cursor.execute(
                "INSERT INTO terminals (name, inn, kpp, phone, address, usage_count) "
                "VALUES (?, ?, ?, ?, ?, 1)",
                (name, inn, kpp, phone, address),
            )
            terminal_id = cursor.lastrowid
        conn.commit()
        logger.info("Терминал сохранён: ID=%s", terminal_id)
        return terminal_id
    except sqlite3.DatabaseError as exc:
        logger.error("Терминал не сохранён: %s", type(exc).__name__)
        if conn:
            conn.rollback()
        return None
    finally:
        if conn:
            conn.close()


def count_terminals() -> int:
    """Сколько терминалов в справочнике (для отчёта и тестов)."""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM terminals")
        return int(cursor.fetchone()[0])
    finally:
        conn.close()


__all__ = [
    "count_terminals",
    "find_terminal",
    "get_terminals",
    "save_terminal",
]
