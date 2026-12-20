#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты справочника контрагентов — таблица counterparties (PLAN-A S4.2).

Модуль `db/crud/counterparties.py` — публичный CRUD для справочника
контрагентов клиентских типов (тип договора + роль стороны). До S4.2
в unit/integration он не проверялся вовсе (покрытие 11 %): здесь — запись,
чтение, фильтры, поиск, обновление, мягкое удаление/восстановление,
ограничение UNIQUE по ИНН и ошибки БД.

Все данные синтетические.
"""

from __future__ import annotations

import sqlite3

import pytest

from db.crud import counterparties as counterparties_module

BASE = {
    "contract_type": "arenda_ts",
    "role": "lessor",
    "full_name": 'ООО "Альфа-Лизинг"',
    "short_name": "Альфа-Лизинг",
    "inn": "7712345678",
    "kpp": "771201001",
    "ogrn": "1027700000001",
    "legal_address": "г. Москва, ул. Тестовая, д. 1",
    "actual_address": "г. Москва, ул. Тестовая, д. 1",
    "bank_account": "40702810000000000001",
    "bik": "044525225",
    "correspondent_account": "30101810400000000225",
    "bank_name": "ПАО «Тест-Банк»",
    "director_name": "Тестов Тест Тестович",
    "director_position": "Генеральный директор",
    "phone": "+79000000001",
    "email": "alfa@example.test",
}


def _record(**overrides):
    data = dict(BASE)
    data.update(overrides)
    return data


# ─────────────────────────────────────────────────────────────
# Запись и чтение
# ─────────────────────────────────────────────────────────────

def test_save_and_load_all_fields(isolated_db):
    cp_id = isolated_db.save_counterparty(BASE)

    assert isinstance(cp_id, int) and cp_id > 0
    record = isolated_db.load_counterparty(cp_id)
    assert record is not None
    for field in isolated_db.COUNTERPARTY_FIELDS:
        assert record[field] == BASE[field], field
    assert record["is_deleted"] == 0


def test_load_missing_returns_none(isolated_db):
    assert isolated_db.load_counterparty(99999) is None


def test_validation_requires_type_role_and_name(isolated_db):
    for field in ("contract_type", "role", "full_name"):
        bad = _record()
        bad[field] = "   "
        with pytest.raises(ValueError, match="не заполнено обязательное поле"):
            isolated_db.save_counterparty(bad)

    bad = _record()
    bad["role"] = None
    with pytest.raises(ValueError, match="роль"):
        isolated_db.save_counterparty(bad)

    assert isolated_db.get_all_counterparties() == []


def test_empty_inn_is_null_and_does_not_conflict(isolated_db):
    first = isolated_db.save_counterparty(_record(role="lessee", inn=""))
    second = isolated_db.save_counterparty(
        _record(role="lessee", full_name='ООО "Бета"', inn=None)
    )
    third = isolated_db.save_counterparty(
        _record(role="lessee", full_name='ООО "Гамма"', inn="   ")
    )

    assert all(isolated_db.load_counterparty(cp_id)["inn"] is None
               for cp_id in (first, second, third))
    assert len(isolated_db.get_all_counterparties(role="lessee")) == 3


def test_duplicate_type_role_inn_raises_integrity_error(isolated_db):
    isolated_db.save_counterparty(BASE)

    with pytest.raises(sqlite3.IntegrityError):
        isolated_db.save_counterparty(_record(full_name='ООО "Дубль"'))

    # После отказа соединение закрыто с откатом — следующая запись проходит.
    other = isolated_db.save_counterparty(_record(role="lessee"))
    assert isolated_db.load_counterparty(other)["role"] == "lessee"


# ─────────────────────────────────────────────────────────────
# Обновление
# ─────────────────────────────────────────────────────────────

def test_update_existing_and_missing(isolated_db):
    cp_id = isolated_db.save_counterparty(BASE)

    changed = _record(full_name='ООО "Альфа-Лизинг Плюс"', phone="",
                      email="new@example.test")
    assert isolated_db.update_counterparty(cp_id, changed) is True

    record = isolated_db.load_counterparty(cp_id)
    assert record["full_name"] == 'ООО "Альфа-Лизинг Плюс"'
    assert record["phone"] == ""
    assert record["email"] == "new@example.test"

    assert isolated_db.update_counterparty(99999, changed) is False

    with pytest.raises(ValueError, match="не заполнено обязательное поле"):
        isolated_db.update_counterparty(cp_id, _record(full_name=""))


def test_update_delete_restore_return_false_on_db_error(monkeypatch, isolated_db):
    cp_id = isolated_db.save_counterparty(BASE)

    def broken_connection():
        raise sqlite3.OperationalError("база недоступна")

    monkeypatch.setattr(counterparties_module, "get_connection", broken_connection)

    assert isolated_db.update_counterparty(cp_id, BASE) is False
    assert isolated_db.delete_counterparty(cp_id) is False
    assert isolated_db.restore_counterparty(cp_id) is False


def test_update_delete_restore_rollback_on_write_error(monkeypatch, isolated_db):
    """Сбой записи: соединение получено, но execute падает — нужен rollback."""
    cp_id = isolated_db.save_counterparty(BASE)

    class BrokenCursor:
        def execute(self, *args, **kwargs):
            raise sqlite3.OperationalError("сбой записи")

    class BrokenConnection:
        def __init__(self):
            self.rolled_back = 0
            self.closed = 0

        def cursor(self):
            return BrokenCursor()

        def rollback(self):
            self.rolled_back += 1

        def close(self):
            self.closed += 1

    conn = BrokenConnection()
    monkeypatch.setattr(counterparties_module, "get_connection", lambda: conn)

    assert isolated_db.update_counterparty(cp_id, BASE) is False
    assert isolated_db.delete_counterparty(cp_id) is False
    assert isolated_db.restore_counterparty(cp_id) is False
    assert conn.rolled_back == 3
    assert conn.closed == 3


# ─────────────────────────────────────────────────────────────
# Список, фильтры и порядок
# ─────────────────────────────────────────────────────────────

def test_get_all_filters_ordering_and_soft_deleted(isolated_db):
    isolated_db.save_counterparty(_record(full_name='ООО "Яблоко"', inn="7711111111"))
    isolated_db.save_counterparty(_record(full_name='ООО "Альфа"', inn="7722222222"))
    isolated_db.save_counterparty(
        _record(full_name='ООО "Бета"', role="lessee", inn="7733333333")
    )
    gamma = isolated_db.save_counterparty(
        _record(full_name='ООО "Гамма"', contract_type="perevozka", role="carrier",
                inn="7744444444")
    )
    assert isolated_db.delete_counterparty(gamma) is True

    names = [row["full_name"] for row in isolated_db.get_all_counterparties()]
    assert names == ['ООО "Альфа"', 'ООО "Бета"', 'ООО "Яблоко"']

    only_arenda = isolated_db.get_all_counterparties(contract_type="arenda_ts")
    assert {row["full_name"] for row in only_arenda} == {
        'ООО "Альфа"', 'ООО "Бета"', 'ООО "Яблоко"',
    }

    only_lessor = isolated_db.get_all_counterparties(role="lessor")
    assert {row["full_name"] for row in only_lessor} == {'ООО "Альфа"', 'ООО "Яблоко"'}

    with_deleted = isolated_db.get_all_counterparties(include_deleted=True)
    assert len(with_deleted) == 4
    assert any(row["full_name"] == 'ООО "Гамма"' and row["is_deleted"] == 1
               for row in with_deleted)


# ─────────────────────────────────────────────────────────────
# Поиск
# ─────────────────────────────────────────────────────────────

def test_search_counterparties_by_name_short_name_inn_director(isolated_db):
    isolated_db.save_counterparty(_record(
        full_name='ООО "Норд-Транс"', short_name="Норд-Транс",
        inn="7755555555", director_name="Северов Аркадий Петрович",
    ))
    isolated_db.save_counterparty(_record(
        role="lessee", full_name='ООО "Юг-Логистик"', short_name="Юг-Логистик",
        inn="7766666666", director_name="Южнов Борис Иванович",
    ))
    isolated_db.save_counterparty(_record(
        contract_type="perevozka", role="carrier", full_name='ООО "Норд-Перевозчик"',
        short_name="Норд-Перевозчик", inn="7777777777",
        director_name="Северов Аркадий Петрович",
    ))

    # SQLite LIKE не складывает регистр кириллицы — ищем в том же регистре.
    assert [row["full_name"] for row in
            isolated_db.search_counterparties("", "", "Норд")] == [
        'ООО "Норд-Перевозчик"', 'ООО "Норд-Транс"',
    ]
    assert [row["full_name"] for row in
            isolated_db.search_counterparties("", "", "Юг-Лог")] == ['ООО "Юг-Логистик"']
    assert [row["full_name"] for row in
            isolated_db.search_counterparties("", "", "7755555555")] == ['ООО "Норд-Транс"']
    assert [row["full_name"] for row in
            isolated_db.search_counterparties("", "", "Южнов")] == ['ООО "Юг-Логистик"']

    # Фильтры по типу и роли сужают выдачу.
    assert [row["full_name"] for row in
            isolated_db.search_counterparties("perevozka", "", "Норд")] == [
        'ООО "Норд-Перевозчик"',
    ]
    assert [row["full_name"] for row in
            isolated_db.search_counterparties("arenda_ts", "lessee", "Норд")] == []

    all_found = isolated_db.search_counterparties("", "", "")
    assert len(all_found) == 3
    assert len(isolated_db.search_counterparties("", "", "", limit=1)) == 1


def test_search_counterparties_excludes_deleted(isolated_db):
    cp_id = isolated_db.save_counterparty(BASE)
    assert isolated_db.delete_counterparty(cp_id) is True

    assert isolated_db.search_counterparties("", "", "Альфа") == []


# ─────────────────────────────────────────────────────────────
# Мягкое удаление и восстановление
# ─────────────────────────────────────────────────────────────

def test_delete_and_restore(isolated_db):
    cp_id = isolated_db.save_counterparty(BASE)

    assert isolated_db.delete_counterparty(cp_id) is True
    assert isolated_db.get_all_counterparties() == []
    assert isolated_db.load_counterparty(cp_id)["is_deleted"] == 1
    assert len(isolated_db.get_all_counterparties(include_deleted=True)) == 1

    assert isolated_db.restore_counterparty(cp_id) is True
    assert [row["id"] for row in isolated_db.get_all_counterparties()] == [cp_id]

    assert isolated_db.delete_counterparty(99999) is False
    assert isolated_db.restore_counterparty(99999) is False


def test_counterparty_fields_match_table_columns(isolated_db):
    conn = isolated_db.get_connection()
    try:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(counterparties)")}
    finally:
        conn.close()

    assert set(isolated_db.COUNTERPARTY_FIELDS) <= columns
