#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты справочника терминалов (складов погрузки).

Склад заводится один раз и выбирается в окне ЭТрН: в образцах Контура
владелец места погрузки указан почти в каждом файле, и склады разные.
Проверяется: создание, повторное сохранение (обновляет реквизиты, а не
плодит дубли), поиск по наименованию и ИНН, пустое наименование не
пишется.

Все данные синтетические.
"""

from db.crud.terminals import (
    count_terminals,
    find_terminal,
    get_terminals,
    save_terminal,
)

TERMINAL = {
    "name": 'ООО "ТЛЦ Белый Раст"',
    "inn": "7703543814",
    "kpp": "500701001",
    "phone": "+79650000000",
    "address": "141870, Московская обл, с. Белый Раст, влд. 112",
}


def test_save_and_list_terminal(isolated_db):
    terminal_id = save_terminal(TERMINAL)

    assert terminal_id
    rows = get_terminals()
    assert len(rows) == 1
    assert rows[0]["name"] == 'ООО "ТЛЦ Белый Раст"'
    assert rows[0]["inn"] == "7703543814"
    assert rows[0]["usage_count"] == 1


def test_repeat_save_updates_and_counts(isolated_db):
    save_terminal(TERMINAL)
    save_terminal(dict(TERMINAL, phone="+79650000001"))

    rows = get_terminals()
    assert len(rows) == 1, "склад не должен дублироваться"
    assert rows[0]["phone"] == "+79650000001"
    assert rows[0]["usage_count"] == 2
    assert count_terminals() == 1


def test_same_name_different_inn_is_another_terminal(isolated_db):
    save_terminal({"name": "Склад №1", "inn": "7701234567"})
    save_terminal({"name": "Склад №1", "inn": "770999888777"})

    assert count_terminals() == 2


def test_empty_name_is_not_saved(isolated_db):
    assert save_terminal({"name": "   ", "inn": "7701234567"}) is None
    assert count_terminals() == 0


def test_find_by_name_and_inn(isolated_db):
    save_terminal(TERMINAL)

    by_name = find_terminal('ООО "ТЛЦ Белый Раст"')
    by_inn = find_terminal(inn="7703543814")

    assert by_name and by_name["inn"] == "7703543814"
    assert by_inn and by_inn["name"] == 'ООО "ТЛЦ Белый Раст"'


def test_find_missing_returns_none(isolated_db):
    assert find_terminal("нет такого") is None
    assert find_terminal() is None


def test_list_orders_by_usage(isolated_db):
    save_terminal({"name": "Редкий", "inn": "7701234567"})
    save_terminal({"name": "Частый", "inn": "770999888777"})
    save_terminal({"name": "Частый", "inn": "770999888777"})

    names = [row["name"] for row in get_terminals()]
    assert names[0] == "Частый"
