#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты обогащения справочника адресов на уровне базы.

Проверяется db/crud/addresses.py::set_address_details / get_address и
миграция новых колонок:

  * данные DaData (индекс, регион, КПП, телефон…) записываются;
  * адрес, город и счётчик использований НЕ меняются — обогащение не
    ломает ключ уникальности, поиск FTS и статистику;
  * чужие ключи (address, usage_count) игнорируются;
  * на старой базе (без новых колонок) миграция их добавляет, данные целы.

Все данные синтетические, реальных ПДн нет.
"""

import sqlite3

import pytest

from db.crud.addresses import (
    ENRICH_COLUMNS,
    get_address,
    save_address,
    set_address_details,
)


def _columns(db_path, table: str):
    conn = sqlite3.connect(str(db_path))
    try:
        return [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]
    finally:
        conn.close()


# ─────────────────────────────────────────────────────────────
# set_address_details
# ─────────────────────────────────────────────────────────────

def test_set_details_writes_allowed_columns(isolated_db):
    addr_id = save_address("unloading", "г Уфа, ул Сельская Богородская, 65")
    assert addr_id

    ok = set_address_details(addr_id, {
        "postal_code": "450027",
        "region": "Республика Башкортостан",
        "region_code": "02",
        "area": "",
        "settlement": "",
        "street": "ул Сельская Богородская",
        "house": "65",
        "fias_id": "b1a1c1d1-1111-2222-3333-444455556666",
        "timezone": "+05:00",
        "salon_kpp": "027601001",
        "salon_ogrn": "1020200000001",
        "salon_phone": "+7 347 000-00-00",
        "salon_status": "ACTIVE",
        "enriched_at": "2026-12-05T13:40:00",
    })
    assert ok is True

    row = get_address(addr_id)
    assert row["postal_code"] == "450027"
    assert row["region_code"] == "02"
    assert row["fias_id"].startswith("b1a1c1d1")
    assert row["timezone"] == "+05:00"
    assert row["salon_kpp"] == "027601001"
    assert row["salon_status"] == "ACTIVE"
    # Пустое значение не пишется (осталось NULL), а не превращается в "".
    assert row["area"] is None


def test_set_details_does_not_touch_address_city_usage(isolated_db):
    addr_id = save_address("unloading", "г Москва, ул Земляной Вал, 9")
    before = get_address(addr_id)

    set_address_details(addr_id, {
        "postal_code": "105064",
        # Пытаемся затереть ключевые поля — они вне белого списка.
        "address": "ДРУГОЙ АДРЕС",
        "city": "Другой город",
        "usage_count": 999,
        "salon_name": "не должно записаться",
    })

    after = get_address(addr_id)
    assert after["address"] == before["address"]
    assert after["city"] == before["city"]
    assert after["usage_count"] == before["usage_count"]
    assert after["salon_name"] == before["salon_name"]
    assert after["postal_code"] == "105064"


def test_set_details_empty_payload_returns_false(isolated_db):
    addr_id = save_address("loading", "г Москва, ул Тестовая, 1")
    assert set_address_details(addr_id, {}) is False
    assert set_address_details(addr_id, {"postal_code": "", "house": None}) is False
    assert set_address_details(addr_id, {"unknown_column": "x"}) is False


def test_set_details_missing_id_returns_false(isolated_db):
    assert set_address_details(999999, {"postal_code": "105064"}) is False


def test_enrich_columns_covers_expected_fields():
    """Состав колонок совпадает с тем, что пишет services/enrich_address."""
    expected = {
        "postal_code", "region", "region_code", "area", "settlement",
        "street", "house", "block", "flat", "fias_id", "timezone",
        "geo_lat", "geo_lon", "salon_kpp", "salon_ogrn", "salon_phone",
        "salon_email", "salon_status", "enriched_at",
    }
    assert set(ENRICH_COLUMNS) == expected


# ─────────────────────────────────────────────────────────────
# Миграция старой базы
# ─────────────────────────────────────────────────────────────

def test_migration_adds_enrich_columns_to_old_base(tmp_path, monkeypatch):
    """
    База прежней версии (без колонок обогащения) получает их миграцией,
    существующие записи не теряются.
    """
    import db.database as database

    path = tmp_path / "old.db"
    conn = sqlite3.connect(str(path))
    conn.execute("""
        CREATE TABLE address_book (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            point_type TEXT NOT NULL,
            address TEXT NOT NULL,
            city TEXT,
            date TEXT,
            time_window TEXT,
            usage_count INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(point_type, address)
        )
    """)
    conn.execute(
        "INSERT INTO address_book (point_type, address, city) "
        "VALUES ('unloading', 'г Уфа, ул Сельская, 65', 'Уфа')"
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(database, "DB_PATH", str(path))
    monkeypatch.setattr(database, "restrict_to_current_user", lambda *a, **k: True)
    monkeypatch.setattr(database, "backup_database", lambda *a, **k: None)
    database.init_database()

    columns = _columns(path, "address_book")
    for column in ("postal_code", "region_code", "fias_id", "timezone",
                   "salon_kpp", "salon_ogrn", "salon_phone", "salon_status",
                   "enriched_at"):
        assert column in columns, f"миграция не добавила {column}"

    conn = sqlite3.connect(str(path))
    try:
        row = conn.execute(
            "SELECT address, city, postal_code FROM address_book"
        ).fetchone()
    finally:
        conn.close()
    assert row[0] == "г Уфа, ул Сельская, 65"
    assert row[1] == "Уфа"
    assert row[2] is None
