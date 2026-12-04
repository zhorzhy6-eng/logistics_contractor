#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Проверка справочника адресов: дубли, наименование в адресе, города.

Зачем
-----
Справочник оператора (618 записей) собирался импортами файлов дилеров, и
после них оставались дефекты: в графе адреса — наименование юрлица, города
«санкт-» и «Оренбургская», дубли адресов. Из-за них договор печатается с
мусором, а точка не находится при импорте таблицы заказчика.

`db.crud.addresses.audit_addresses()` — ТОЛЬКО ЧТЕНИЕ: показывает проблемы,
ничего не правит. Здесь проверяется, что каждая категория ловится, чистый
справочник даёт нули, а счётчики не зависят от предела примеров.

Все данные синтетические.
"""

import sqlite3

import pytest

from db.crud.addresses import audit_addresses


@pytest.fixture(autouse=True)
def no_real_salons_file(monkeypatch):
    """Изолированная база не заливает рабочий файл справочника салонов.

    Без этого `init_database()` загружает настоящий файл «Места выгрузок»
    (618 записей), и счётчики аудита считают чужие записи.
    """
    import db.database as database

    monkeypatch.setattr(
        database, "salons_xlsx_path",
        lambda: "tests/_tmp/no-such-salons-file.xlsx",
    )


@pytest.fixture
def connection(isolated_db):
    """Соединение с изолированной базой (закрывается после теста)."""
    conn = sqlite3.connect(str(isolated_db.DB_PATH))
    yield conn
    conn.close()


def insert_address(conn, point_type, address, city="", salon_name=""):
    """Кладёт запись прямо в таблицу: нужны и «плохие» города, и пустые."""
    conn.execute(
        "INSERT INTO address_book (point_type, address, city, salon_name) "
        "VALUES (?, ?, ?, ?)",
        (point_type, address, city, salon_name),
    )
    conn.commit()


def category_ids(audit, key):
    """id записей категории (для проверок)."""
    items = audit.get(key) or []
    ids = []
    for item in items:
        if "ids" in item:
            ids.extend(item["ids"])
        else:
            ids.append(item["id"])
    return ids


# ─────────────────────────────────────────────────────────────
# 1. Чистый справочник
# ─────────────────────────────────────────────────────────────

def test_clean_book_has_no_problems(connection):
    """Нормальные записи — все счётчики нулевые, проблем нет."""
    insert_address(connection, "loading", "г. Чехов, ул. Промышленная, д. 1",
                   city="Чехов")
    insert_address(connection, "unloading", "г. Москва, ул. Складская, д. 8",
                   city="Москва")

    audit = audit_addresses()

    assert audit["total"] == 2
    for key in ("duplicates", "name_in_address", "empty_address",
                "empty_city", "suspicious_city"):
        assert audit[key] == [], key
        assert audit[f"{key}_count"] == 0


# ─────────────────────────────────────────────────────────────
# 2. Дубли
# ─────────────────────────────────────────────────────────────

def test_duplicates_ignore_case_spaces_punctuation_and_index(connection):
    """Индекс, регистр, двойные пробелы и точка не делают адрес другим."""
    insert_address(connection, "unloading", "183052, г. Мурманск, пр. Кольский, д. 53",
                   city="Мурманск")
    insert_address(connection, "unloading", "г.  МУРМАНСК, пр Кольский, д 53",
                   city="Мурманск")

    audit = audit_addresses()

    assert audit["duplicates_count"] == 1
    assert len(audit["duplicates"][0]["ids"]) == 2
    assert audit["duplicates"][0]["point_type"] == "unloading"


def test_same_address_in_two_point_types_is_not_duplicate(connection):
    """Один адрес как погрузка и как выгрузка — нормально (разные списки)."""
    insert_address(connection, "loading", "г. Чехов, ул. Промышленная, д. 1")
    insert_address(connection, "unloading", "г. Чехов, ул. Промышленная, д. 1")

    audit = audit_addresses()

    assert audit["duplicates_count"] == 0


# ─────────────────────────────────────────────────────────────
# 3. Наименование в адресе
# ─────────────────────────────────────────────────────────────

def test_legal_name_in_address_is_reported(connection):
    """«ООО …» в графе адреса — остаток импорта файлов дилеров."""
    insert_address(connection, "unloading", "ООО «АВТОЮГ СТАВРОПОЛЬ»",
                   city="Ставрополь")
    insert_address(connection, "unloading",
                   "Сургут, Югорский тракт, 23, ВМ-С-АЗИЯ ООО", city="Сургут")

    audit = audit_addresses()

    assert audit["name_in_address_count"] == 2
    addresses = [item["address"] for item in audit["name_in_address"]]
    assert any("СТАВРОПОЛЬ" in item for item in addresses)


def test_clean_address_is_not_a_name_problem(connection):
    """Хвостовое «д. 53» — не наименование."""
    insert_address(connection, "loading", "г. Чехов, ул. Промышленная, д. 53")

    assert audit_addresses()["name_in_address_count"] == 0


# ─────────────────────────────────────────────────────────────
# 4. Города и пустые адреса
# ─────────────────────────────────────────────────────────────

def test_city_problems(connection):
    """Нет города / обрезанный город / регион вместо города."""
    insert_address(connection, "unloading", "г. Чехов, ул. Промышленная, д. 1")
    insert_address(connection, "unloading", "г. Чехов, ул. Промышленная, д. 2",
                   city="санкт-")
    insert_address(connection, "unloading", "г. Оренбург, ул. Тестовая, д. 3",
                   city="Оренбургская")

    audit = audit_addresses()

    assert audit["empty_city_count"] == 1
    assert audit["suspicious_city_count"] == 2
    reasons = {item["reason"] for item in audit["suspicious_city"]}
    assert reasons == {"город обрезан", "вместо города регион"}


def test_empty_address_is_reported(connection):
    """Адрес из одних пробелов — запись без адреса."""
    insert_address(connection, "loading", "   ", city="Москва")
    insert_address(connection, "loading", "г. Чехов, д. 1", city="Чехов")

    audit = audit_addresses()

    assert audit["empty_address_count"] == 1
    # Такая запись не должна попадать в дубли: ключа нет.
    assert audit["duplicates_count"] == 0


# ─────────────────────────────────────────────────────────────
# 5. Предел примеров
# ─────────────────────────────────────────────────────────────

def test_limit_truncates_examples_but_not_counters(connection):
    """Счётчики считают всё, примеры — до предела."""
    # Сырые адреса разные (разный индекс), ключ дубля один: индекс не входит
    # в сравнение, поэтому это пять записей одного адреса.
    for index in range(5):
        insert_address(
            connection, "loading",
            f"{index:06d}, г. Чехов, ул. Промышленная, д. 1",
            city="Чехов",
        )

    audit = audit_addresses(limit=1)

    assert audit["duplicates_count"] == 1
    assert len(audit["duplicates"]) == 1
    assert audit["duplicates"][0]["count"] == 5
    assert audit["total"] == 5
