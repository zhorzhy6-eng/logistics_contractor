#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Зеркало: время погрузки, дата и время выгрузки (core/mirror.py).

Зачем
-----
Дата погрузки была починена 05.11.2026, а время погрузки, дата выгрузки и
время выгрузки в цели по-прежнему оставались заводскими («08:00–20:00»,
«сегодня + 3», «09:00–18:00»). Шаг 04.12.2026 добавил правила движка:

  * ``loading_plan_time`` — плановое окно погрузки из полей договора,
    запасной путь — окно первой погрузки;
  * ``unloading_plan_date`` — плановая дата завершения выгрузки из полей
    договора (дефект 07.12.2026: движок смотрел только на даты точек, и в
    целях оставалось заводское «сегодня + 3»), запасной путь — дата
    первой выгрузки, у которой она есть;
  * ``unloading_plan_time`` — окно времени первой выгрузки;
  * ``split_time_window`` — «08:00-20:00», «с 8:00 до 20:00» и «09:00».

Клиентские карты (приватная часть) берут эти ключи; здесь проверяется само
правило — без Qt и без приватной папки.
"""

import pytest

from core.mirror import (
    loading_plan_time,
    split_time_window,
    unloading_plan_date,
    unloading_plan_time,
)


def source(**overrides):
    """Минимальный источник: то, что отдаёт collect_source()."""
    data = {
        "contract": {},
        "loadings": [],
        "unloadings": [],
    }
    data.update(overrides)
    return data


# ─────────────────────────────────────────────────────────────
# 1. Разбор окна времени
# ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("value,expected", [
    ("08:00-20:00", ("08:00", "20:00")),
    ("08:00 – 20:00", ("08:00", "20:00")),      # длинное тире
    ("08:00 — 20:00", ("08:00", "20:00")),      # ещё длиннее
    ("с 8:00 до 20:00", ("8:00", "20:00")),
    ("с 08:00 по 20:00", ("08:00", "20:00")),
    ("09:00", ("09:00", "")),                   # одно значение — начало
    ("", ("", "")),
    (None, ("", "")),
])
def test_split_time_window(value, expected):
    """Время понимается в том виде, как его пишет оператор."""
    assert split_time_window(value) == expected


def test_split_time_window_keeps_seconds_free_format():
    """Формат времени не переписывается: его проверяет целевая вкладка."""
    assert split_time_window("8:00-18:30") == ("8:00", "18:30")


# ─────────────────────────────────────────────────────────────
# 2. Окно погрузки
# ─────────────────────────────────────────────────────────────

def test_loading_time_from_contract_fields():
    """Основной путь: плановое окно из полей договора."""
    src = source(contract={
        "loading_plan_time_from": "09:00",
        "loading_plan_time_to": "17:00",
    })

    assert loading_plan_time(src) == ("09:00", "17:00")


def test_loading_time_falls_back_to_first_point():
    """Старые записи без планового времени — окно первой погрузки."""
    src = source(
        contract={},
        loadings=[{"address": "Склад", "time_window": "07:30-12:00"}],
    )

    assert loading_plan_time(src) == ("07:30", "12:00")


def test_loading_time_contract_wins_over_point():
    """Если заполнено и там и там — приоритет у договора (его печатает бланк)."""
    src = source(
        contract={"loading_plan_time_from": "10:00", "loading_plan_time_to": "19:00"},
        loadings=[{"address": "Склад", "time_window": "07:30-12:00"}],
    )

    assert loading_plan_time(src) == ("10:00", "19:00")


def test_loading_time_empty_when_nothing_filled():
    """Ничего не заполнено — пусто, заводские значения не выдумываем."""
    assert loading_plan_time(source()) == ("", "")


def test_loading_time_partial_contract():
    """Заполнено только «с» — конец пустой, а не подставленный."""
    src = source(contract={"loading_plan_time_from": "10:00"})

    assert loading_plan_time(src) == ("10:00", "")


# ─────────────────────────────────────────────────────────────
# 3. Выгрузка: дата и время
# ─────────────────────────────────────────────────────────────

def test_unloading_date_from_contract_plan_field():
    """
    Главный путь — «Плановая дата завершения выгрузки» из договора.

    Дефект 07.12.2026: в Формике и Логистиксе после зеркала стояло
    заводское «сегодня + 3» (дата точки выгрузки не совпадала с плановой
    датой договора). Дату в цели печатает бланк, поэтому брать её надо из
    того же поля, что и бланк Экспедиторства.
    """
    src = source(
        contract={"unloading_plan_date": "2026-12-11"},
        unloadings=[
            {"address": "Склад А", "date": "2026-12-10", "time_window": ""},
        ],
    )

    assert unloading_plan_date(src) == "2026-12-11"


def test_unloading_date_from_contract_plan_field_without_points():
    """Точки выгрузки не заполнены, а плановая дата договора есть — берём её."""
    src = source(contract={"unloading_plan_date": "2026-12-11"})

    assert unloading_plan_date(src) == "2026-12-11"


def test_unloading_date_falls_back_to_point_when_plan_empty():
    """Плановое поле пустое (старые записи) — дата первой выгрузки."""
    src = source(
        contract={"unloading_plan_date": ""},
        unloadings=[{"address": "Склад А", "date": "2026-12-10"}],
    )

    assert unloading_plan_date(src) == "2026-12-10"


def test_unloading_date_is_first_filled_point():
    """Дата выгрузки — первая выгрузка, у которой она заполнена."""
    src = source(unloadings=[
        {"address": "Склад А", "date": "", "time_window": "09:00-18:00"},
        {"address": "Склад Б", "date": "2026-12-06", "time_window": ""},
    ])

    assert unloading_plan_date(src) == "2026-12-06"


def test_unloading_date_empty_without_points():
    """Ни плановой даты, ни точек — пустая дата (заводскую не выдумываем)."""
    assert unloading_plan_date(source()) == ""


def test_unloading_date_does_not_use_contract_date():
    """Дата договора не подставляется: это ровно ошибка даты погрузки."""
    src = source(contract={"date": "2026-12-04"}, unloadings=[{"address": "А"}])

    assert unloading_plan_date(src) == ""


def test_unloading_time_from_first_point():
    """Время выгрузки — окно первой выгрузки."""
    src = source(unloadings=[{"address": "Склад", "time_window": "09:00-18:00"}])

    assert unloading_plan_time(src) == ("09:00", "18:00")


def test_unloading_time_empty():
    """Время не заполнено — пусто."""
    assert unloading_plan_time(source(unloadings=[{"address": "А"}])) == ("", "")


def test_mirror_rule_ignores_garbage_points():
    """Мусор в точках не роняет правило (в источниках бывает всякое)."""
    src = source(unloadings=["строка", None, {"date": "2026-12-05"}])

    assert unloading_plan_date(src) == "2026-12-05"
