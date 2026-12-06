#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты машин договора в базе: масса, адреса точек и миграция.

Раньше эти поля жили только в форме: `save_vehicles` писал прежние восемь
колонок, и при перезагрузке договора машина теряла массу и точки. Шаг
«ядро ЭТрН» добавил пять колонок и функцию чтения — здесь проверяется,
что данные доезжают от сохранения до чтения и что старая база получает
колонки миграцией.

Все данные синтетические.
"""

import sqlite3

from db.database import load_contract_vehicles, save_vehicles


def _columns(db_path, table: str):
    conn = sqlite3.connect(str(db_path))
    try:
        return [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]
    finally:
        conn.close()


def _contract_id(db_path) -> int:
    """Договор-заглушка: машины привязаны к нему по внешнему ключу."""
    conn = sqlite3.connect(str(db_path))
    try:
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO contracts (contract_number, contract_date) VALUES (?, ?)",
            ("ТЕСТ-1", "2026-12-06"),
        )
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


# ─────────────────────────────────────────────────────────────
# Сохранение и чтение
# ─────────────────────────────────────────────────────────────

def test_save_and_load_vehicle_etrn_fields(isolated_db):
    contract_id = _contract_id(isolated_db.DB_PATH)

    ids = save_vehicles(
        [
            {
                "vin": "EC3DLUFD2TC018297",
                "brand_model": "JETOUR DASHING",
                "plate_number": "А123ВС77",
                "year": 2025,
                "color": "Белый",
                "vehicle_type": "Легковой автомобиль",
                "mass": "2500",
                "loading_address": "г Москва, ул Тестовая, 1",
                "unloading_address": "г Уфа, ул Сельская, 65",
                "loading_address_id": 11,
                "unloading_address_id": 22,
            }
        ],
        contract_id=contract_id,
    )
    assert len(ids) == 1

    rows = load_contract_vehicles(contract_id)
    assert len(rows) == 1
    row = rows[0]
    assert row["vin"] == "EC3DLUFD2TC018297"
    assert row["mass"] == "2500"
    assert row["loading_address"] == "г Москва, ул Тестовая, 1"
    assert row["unloading_address"] == "г Уфа, ул Сельская, 65"
    assert row["loading_address_id"] == 11
    assert row["unloading_address_id"] == 22


def test_old_call_without_new_fields_still_works(isolated_db):
    """Прежние вызовы (без массы и точек) не ломаются."""
    contract_id = _contract_id(isolated_db.DB_PATH)

    save_vehicles([{"vin": "X1", "brand_model": "Модель",
                    "plate_number": "В456ЕК77"}], contract_id=contract_id)

    row = load_contract_vehicles(contract_id)[0]
    assert row["vin"] == "X1"
    assert row["mass"] == ""
    assert row["loading_address_id"] is None


def test_zero_point_id_is_stored_as_null(isolated_db):
    """«Нет точки» — это NULL, а не 0: иначе внешний ключ врёт."""
    contract_id = _contract_id(isolated_db.DB_PATH)

    save_vehicles([{"vin": "X2", "loading_address_id": 0,
                    "unloading_address_id": None}], contract_id=contract_id)

    row = load_contract_vehicles(contract_id)[0]
    assert row["loading_address_id"] is None
    assert row["unloading_address_id"] is None


def test_tractor_and_trailer_rows_are_separate(isolated_db):
    """Тягач и полуприцеп сохраняются отдельными строками с типом."""
    contract_id = _contract_id(isolated_db.DB_PATH)

    save_vehicles(
        [
            {"plate_number": "А123ВС77", "vehicle_type": "Тягач",
             "brand_model": "VOLVO FH460"},
            {"plate_number": "АВ123477", "vehicle_type": "Полуприцеп",
             "brand_model": "JUYUN"},
        ],
        contract_id=contract_id,
    )

    rows = load_contract_vehicles(contract_id)
    assert [row["vehicle_type"] for row in rows] == ["Тягач", "Полуприцеп"]


def test_load_contract_vehicles_returns_empty_for_unknown(isolated_db):
    assert load_contract_vehicles(999999) == []


# ─────────────────────────────────────────────────────────────
# Миграция
# ─────────────────────────────────────────────────────────────

def test_migration_adds_vehicle_columns_to_old_base(tmp_path, monkeypatch):
    """Старая база (vehicles без массы и точек) получает колонки."""
    import db.database as database

    path = tmp_path / "old.db"
    conn = sqlite3.connect(str(path))
    conn.execute("""
        CREATE TABLE vehicles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            carrier_id INTEGER,
            contract_id INTEGER,
            vin TEXT,
            brand_model TEXT,
            plate_number TEXT,
            year INTEGER,
            color TEXT,
            vehicle_type TEXT
        )
    """)
    conn.execute(
        "INSERT INTO vehicles (vin, brand_model) VALUES ('OLDVIN', 'Старая')"
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(database, "DB_PATH", str(path))
    monkeypatch.setattr(database, "restrict_to_current_user", lambda *a, **k: True)
    monkeypatch.setattr(database, "backup_database", lambda *a, **k: None)
    database.init_database()

    columns = _columns(path, "vehicles")
    for column in ("mass", "loading_address", "unloading_address",
                   "loading_address_id", "unloading_address_id"):
        assert column in columns, f"миграция не добавила {column}"

    conn = sqlite3.connect(str(path))
    try:
        row = conn.execute(
            "SELECT vin, brand_model, mass FROM vehicles"
        ).fetchone()
    finally:
        conn.close()
    assert row[0] == "OLDVIN"
    assert row[2] is None
