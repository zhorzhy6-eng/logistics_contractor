#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Учёт токенов GigaChat в базе: таблица api_usage (db/crud/api_usage.py).

Зачем
-----
Расход токенов раньше не считался вовсе, хотя учётная запись ограничена
361,5 млн токенов до 23.09.2027. Шаг 04.12.2026: клиент GigaChat передаёт
блок `usage` подписчику, подписчик пишет строку в `api_usage` (регистрация —
`main.py::_register_usage_listener`), а отчёт диагностики показывает расход
за текущий месяц.

Что проверяется:

1. `init_database()` создаёт таблицу и индекс на чистой базе;
2. запись и чтение: три числа токенов, операция, модель, время;
3. сводка за период: итоги, разбивка по операциям и моделям;
4. пустая таблица — нули, а не None;
5. проверка диагностики показывает расход (и остаётся зелёной при пустой
   таблице).

Все данные синтетические.
"""

import sqlite3

import pytest

from core import diagnostics
from db.crud.api_usage import recent_usage, record_api_usage, usage_summary


def usage_record(**overrides):
    """Запись расхода, как её отдаёт core.api_usage.record_usage."""
    record = {
        "provider": "gigachat",
        "model": "GigaChat-3-Pro",
        "operation": "recognize_text",
        "prompt_tokens": 1200,
        "completion_tokens": 300,
        "total_tokens": 1500,
        "created_at": "2026-12-04 10:00:00",
    }
    record.update(overrides)
    return record


# ─────────────────────────────────────────────────────────────
# 1. Таблица
# ─────────────────────────────────────────────────────────────

def test_init_database_creates_usage_table(isolated_db):
    """Таблица учёта создаётся вместе с остальными."""
    connection = sqlite3.connect(str(isolated_db.DB_PATH))
    try:
        columns = [
            row[1] for row in connection.execute("PRAGMA table_info(api_usage)")
        ]
        indexes = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            )
        }
    finally:
        connection.close()

    assert columns == [
        "id", "provider", "model", "operation",
        "prompt_tokens", "completion_tokens", "total_tokens", "created_at",
    ]
    assert "idx_api_usage_created" in indexes


# ─────────────────────────────────────────────────────────────
# 2. Запись и сводка
# ─────────────────────────────────────────────────────────────

def test_record_and_summary(isolated_db):
    """Строка записывается, сводка складывает токены."""
    record_api_usage(usage_record())
    record_api_usage(usage_record(
        operation="recognize_image", prompt_tokens=5000,
        completion_tokens=200, total_tokens=5200,
    ))

    summary = usage_summary()

    assert summary["requests"] == 2
    assert summary["prompt_tokens"] == 6200
    assert summary["completion_tokens"] == 500
    assert summary["total_tokens"] == 6700
    assert {item["name"] for item in summary["by_operation"]} == {
        "recognize_text", "recognize_image",
    }


def test_summary_groups_models(isolated_db):
    """Разбивка по моделям: видно, что дороже."""
    record_api_usage(usage_record(model="GigaChat-3-Pro", total_tokens=100))
    record_api_usage(usage_record(model="GigaChat-3-Pro", total_tokens=200))
    record_api_usage(usage_record(model="GigaChat-2-Max", total_tokens=500))

    summary = usage_summary()

    models = {item["name"]: item for item in summary["by_model"]}
    assert models["GigaChat-3-Pro"]["total_tokens"] == 300
    assert models["GigaChat-3-Pro"]["requests"] == 2
    assert models["GigaChat-2-Max"]["total_tokens"] == 500
    # Сначала самая «дорогая» модель.
    assert summary["by_model"][0]["name"] == "GigaChat-2-Max"


def test_summary_window(isolated_db):
    """Период отсекает чужие месяцы."""
    record_api_usage(usage_record(created_at="2026-11-15 10:00:00"))
    record_api_usage(usage_record(created_at="2026-12-04 10:00:00"))

    december = usage_summary(since="2026-12-01")
    november = usage_summary(since="2026-11-01", until="2026-11-30")

    assert december["requests"] == 1
    assert november["requests"] == 1


def test_empty_summary_is_zeros(isolated_db):
    """Пустая таблица — нули, а не None: отчёт не падает."""
    summary = usage_summary()

    assert summary["requests"] == 0
    assert summary["total_tokens"] == 0
    assert summary["by_operation"] == []


def test_recent_usage_newest_first(isolated_db):
    """Последние записи — новые сверху."""
    record_api_usage(usage_record(operation="first"))
    record_api_usage(usage_record(operation="second"))

    rows = recent_usage(limit=10)

    assert [row["operation"] for row in rows] == ["second", "first"]
    assert rows[0]["total_tokens"] == 1500


def test_record_defaults_created_at(isolated_db):
    """Без времени строка получает текущее время базы."""
    record_api_usage({
        "provider": "gigachat", "model": "", "operation": "agent",
        "prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3,
        "created_at": "",
    })

    rows = recent_usage(limit=1)

    assert rows[0]["created_at"], "время не заполнено"


# ─────────────────────────────────────────────────────────────
# 3. Отчёт диагностики
# ─────────────────────────────────────────────────────────────

def test_diagnostics_reports_usage(isolated_db):
    """Проверка диагностики показывает расход за месяц."""
    from core.api_usage import month_start

    today = month_start()
    record_api_usage(usage_record(created_at=f"{today} 12:00:00",
                                  total_tokens=4321))

    result = diagnostics.check_api_usage()

    assert result.status == diagnostics.STATUS_OK
    assert result.key == "api_usage"
    assert "4 321" in result.summary
    assert any("recognize_text" in line for line in result.details)


def test_diagnostics_is_green_on_empty_table(isolated_db):
    """Пустой учёт — не ошибка: на свежей базе записей ещё нет."""
    result = diagnostics.check_api_usage()

    assert result.status == diagnostics.STATUS_OK
    assert "0" in result.summary


def test_diagnostics_check_is_registered():
    """Проверка входит в общий список (её видит окно диагностики)."""
    assert "api_usage" in diagnostics.CHECK_ORDER
    assert "api_usage" in diagnostics.check_factories()
