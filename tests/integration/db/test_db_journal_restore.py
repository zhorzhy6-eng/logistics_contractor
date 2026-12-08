#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Журнал договоров: настоящая папка рейса, upsert по номеру+дате и чистка.

Зачем
-----
08.12.2026 оператор прислал скриншоты: кнопка «Открыть папку рейса» ругалась
«Папка рейса не найдена» почти на каждой строке, а часть созданных договоров
в журнале вообще отсутствовала. Причины (проверены на рабочей базе):

  * журнал пересчитывал имя папки из полей базы, а `contracts.route` был
    пустым у 121 договора из 122 — маршрут заполняет импорт таблицы уже
    ПОСЛЕ нажатия «Сохранить в базу»;
  * «Создать договор» в базу не писал ничего: из 25 документов в `output/`
    в базе было 12;
  * каждое нажатие «Сохранить в базу» добавляло НОВУЮ строку: в журнале
    висели дубли по 2–4 штуки на один договор.

Что проверяется здесь:

1. `ride_folder` и `form_data` пишутся и читаются обратно;
2. `find_contract_id()` ищет договор по номеру и дате (ключ журнала);
3. `update_contract_with_details()` обновляет шапку, маршрут и машины, не
   трогая того, что ему не передали;
4. `load_contract_bundle()` отдаёт всё для восстановления формы;
5. удаление: одна запись, дубликаты (с переносом папки) и весь журнал —
   справочники и строки договоров;
6. `journal_ready()` — можно ли писать: без файла базы — нет;
7. `find_driver_id()` не плодит дубли водителей;
8. МИГРАЦИЯ: старая база без новых колонок доводится до схемы.

Все данные синтетические, реальных ПДн нет.
"""

import sqlite3

import pytest

import db.database as database
from db.database import (
    clear_contracts,
    delete_contract,
    delete_duplicate_contracts,
    find_contract_id,
    find_driver_id,
    journal_ready,
    list_contracts,
    load_contract_bundle,
    parse_form_data,
    save_contract,
    save_contract_with_details,
    save_driver,
    save_organization,
    update_contract_with_details,
)

#: Минимальная шапка договора для тестов.
CONTRACT = {
    "number": "08122026-10",
    "date": "2026-12-08",
    "route": "Белоостров - Ростов-на-Дону, Краснодар",
    "price_with_vat": 150000,
    "contract_type": "perevozka",
}

#: Синтетический снимок формы (то, что кладёт «Сохранить в базу»).
FORM_DATA = (
    '{"contract": {"number": "08122026-10", "route": "Белоостров - Ростов"},'
    ' "driver": {"full_name": "Иванов Иван Иванович"}, "vehicles": []}'
)

LOADING = {"name": "Склад", "address": "г. Москва, ул. Тестовая, 1",
           "date": "2026-12-08", "time_window": "08:00-20:00"}
UNLOADING = {"name": "Салон", "address": "г. Тула, пр-т Ленина, 2",
             "date": "2026-12-09", "time_window": "09:00-18:00"}

CAR = {"vin": "EC3TEUMB0T0002608", "brand_model": "JETOUR T2",
       "plate_number": "А123ВС77", "year": 2024, "color": "Белый",
       "vehicle_type": "Легковой автомобиль", "mass": "1.9"}
TRACTOR = {"brand_model": "Foton Auman", "plate_number": "O844XY196",
           "color": "Белый", "year": 2023, "vehicle_type": "Тягач"}
TRAILER = {"brand_model": "YANGMINDA", "plate_number": "71ABF18",
           "color": "Серый", "year": 2020, "vehicle_type": "Полуприцеп"}


def make_contract(**overrides):
    payload = dict(CONTRACT)
    payload.update(overrides)
    return payload


def _vehicles_of(contract_id: int):
    """Машины договора — напрямую из базы (проверка каскада и перезаписи)."""
    conn = database.get_connection()
    try:
        rows = conn.execute(
            "SELECT vin, vehicle_type FROM vehicles WHERE contract_id = ? "
            "ORDER BY id",
            (contract_id,),
        ).fetchall()
        return [tuple(row) for row in rows]
    finally:
        conn.close()


# ─────────────────────────────────────────────────────────────
# 1. Папка рейса и снимок формы
# ─────────────────────────────────────────────────────────────

def test_save_contract_writes_ride_folder_and_form_data(isolated_db, tmp_path):
    """Папка рейса и снимок формы сохраняются вместе с договором."""
    folder = tmp_path / "Иванов_И.И._Москва-Тула_08.12.2026"
    folder.mkdir()

    contract_id = save_contract(
        make_contract(ride_folder=str(folder), form_data=FORM_DATA)
    )

    saved = next(row for row in list_contracts() if row["id"] == contract_id)
    assert saved["ride_folder"] == str(folder)


def test_journal_returns_ride_folder(isolated_db):
    """Журнал отдаёт папку рейса: по ней открывается проводник."""
    save_contract(make_contract(ride_folder="C:/output/Рейс"))

    assert list_contracts()[0]["ride_folder"] == "C:/output/Рейс"


def test_save_contract_without_new_keys_works(isolated_db):
    """Старые вызовы без ride_folder/form_data не падают и пишут пусто."""
    contract_id = save_contract(make_contract())

    saved = next(row for row in list_contracts() if row["id"] == contract_id)
    assert not saved["ride_folder"]


def test_parse_form_data_handles_garbage():
    """Пустой и битый снимок — None, а не исключение."""
    assert parse_form_data("") is None
    assert parse_form_data(None) is None
    assert parse_form_data("не json") is None
    assert parse_form_data("[1, 2]") is None
    assert parse_form_data('{"contract": {}}') == {"contract": {}}


# ─────────────────────────────────────────────────────────────
# 2. Поиск договора: ключ журнала — номер + дата
# ─────────────────────────────────────────────────────────────

def test_find_contract_id_by_number_and_date(isolated_db):
    """Договор находится по паре «номер + дата»."""
    contract_id = save_contract(make_contract())

    assert find_contract_id("08122026-10", "2026-12-08") == contract_id
    assert find_contract_id("08122026-10", "2026-12-09") is None
    assert find_contract_id("08122026-11", "2026-12-08") is None


def test_find_contract_id_ignores_empty_number(isolated_db):
    """Договор без номера не «находится» по пустой строке."""
    save_contract(make_contract(number=""))

    assert find_contract_id("", "2026-12-08") is None


def test_find_contract_id_returns_latest_of_duplicates(isolated_db):
    """У старых дублей берётся последняя запись (её и обновляем)."""
    first = save_contract(make_contract())
    second = save_contract(make_contract())

    assert second > first
    assert find_contract_id("08122026-10", "2026-12-08") == second


# ─────────────────────────────────────────────────────────────
# 3. Обновление существующего договора (upsert)
# ─────────────────────────────────────────────────────────────

def test_update_contract_with_details_replaces_points_and_vehicles(isolated_db):
    """Повторное сохранение переписывает маршрут и машин, а не добавляет."""
    contract_id = save_contract_with_details(
        make_contract(), [LOADING], [UNLOADING], [CAR, TRACTOR]
    )

    update_contract_with_details(
        contract_id,
        make_contract(route="Новый маршрут"),
        [LOADING, {**LOADING, "address": "г. Тверь, ул. Вторая, 3"}],
        [],
        [CAR],
    )

    bundle = load_contract_bundle(contract_id)
    assert bundle["contract"]["route"] == "Новый маршрут"
    assert len(bundle["loadings"]) == 2, "маршрут не переписан"
    assert bundle["unloadings"] == [], "старые выгрузки остались"
    assert len(bundle["vehicles"]) == 1, "машины добавились, а не заменились"
    assert [row[1] for row in _vehicles_of(contract_id)] == ["Легковой автомобиль"]


def test_update_contract_keeps_columns_it_was_not_given(isolated_db):
    """`ride_folder` не затирается сохранением, которое про неё не знает."""
    contract_id = save_contract(make_contract(ride_folder="C:/output/Рейс"))

    update_contract_with_details(contract_id, make_contract(), [], [], [])

    saved = next(row for row in list_contracts() if row["id"] == contract_id)
    assert saved["ride_folder"] == "C:/output/Рейс"


def test_update_contract_does_not_touch_created_at(isolated_db):
    """Дата сохранения — история, а не редактируемое поле."""
    contract_id = save_contract(make_contract())
    before = next(row for row in list_contracts() if row["id"] == contract_id)

    update_contract_with_details(
        contract_id, make_contract(route="Другой маршрут"), [], [], []
    )

    after = next(row for row in list_contracts() if row["id"] == contract_id)
    assert after["created_at"] == before["created_at"]


# ─────────────────────────────────────────────────────────────
# 4. Загрузка договора для формы
# ─────────────────────────────────────────────────────────────

def test_load_contract_bundle_returns_everything(isolated_db):
    """Восстановление формы: шапка, точки, машины и снимок формы."""
    contract_id = save_contract_with_details(
        make_contract(ride_folder="C:/output/Рейс", form_data=FORM_DATA),
        [LOADING], [UNLOADING], [CAR],
    )

    bundle = load_contract_bundle(contract_id)

    assert bundle["contract"]["contract_number"] == "08122026-10"
    assert bundle["contract"]["ride_folder"] == "C:/output/Рейс"
    assert bundle["loadings"] == [LOADING]
    assert bundle["unloadings"] == [UNLOADING]
    assert [row["vin"] for row in bundle["vehicles"]] == [CAR["vin"]]
    assert bundle["form_data"]["driver"]["full_name"] == "Иванов Иван Иванович"


def test_load_contract_bundle_unknown_id_is_none(isolated_db):
    """Неизвестный ID — None (журнал показывает понятное сообщение)."""
    assert load_contract_bundle(999999) is None


def test_load_contract_bundle_without_form_data(isolated_db):
    """Старый договор без снимка: form_data = None, остальное на месте."""
    contract_id = save_contract_with_details(
        make_contract(), [LOADING], [], [CAR]
    )

    bundle = load_contract_bundle(contract_id)

    assert bundle["form_data"] is None
    assert len(bundle["loadings"]) == 1


# ─────────────────────────────────────────────────────────────
# 5. Чистка журнала
# ─────────────────────────────────────────────────────────────

def test_delete_contract_removes_points_and_vehicles(isolated_db):
    """Удаление договора уносит его маршрут и машины (каскад в СУБД)."""
    contract_id = save_contract_with_details(
        make_contract(), [LOADING], [UNLOADING], [CAR, TRACTOR]
    )

    assert delete_contract(contract_id) is True

    assert list_contracts() == []
    assert _vehicles_of(contract_id) == []
    conn = database.get_connection()
    try:
        points = conn.execute(
            "SELECT COUNT(*) FROM contract_points WHERE contract_id = ?",
            (contract_id,),
        ).fetchone()[0]
    finally:
        conn.close()
    assert points == 0


def test_delete_contract_unknown_id_returns_false(isolated_db):
    """Нечего удалять — False, без исключения."""
    assert delete_contract(999999) is False


def test_delete_duplicate_contracts_keeps_fullest(isolated_db):
    """
    Из дублей остаётся самая полная запись, папка рейса к ней переносится.

    Именно это видел оператор: номер `08122026-80` в журнале дважды — запись
    без водителя и машин и запись с ними.
    """
    empty_id = save_contract(make_contract())
    fuller_id = save_contract_with_details(
        make_contract(ride_folder="C:/output/Рейс"), [LOADING], [], [CAR]
    )
    other_id = save_contract(make_contract(number="08122026-11"))

    removed = delete_duplicate_contracts()

    assert removed == 1
    ids = {row["id"] for row in list_contracts()}
    assert ids == {fuller_id, other_id}, "оставлена не самая полная запись"
    saved = next(row for row in list_contracts() if row["id"] == fuller_id)
    assert saved["ride_folder"] == "C:/output/Рейс"
    assert empty_id not in ids


def test_delete_duplicate_contracts_transfers_folder(isolated_db):
    """Папка рейса переходит к оставленной записи, если у неё своей нет."""
    keeper_id = save_contract_with_details(
        make_contract(), [LOADING], [], [CAR]
    )
    folder_id = save_contract(make_contract(ride_folder="C:/output/Рейс"))
    assert folder_id != keeper_id

    assert delete_duplicate_contracts() == 1

    saved = next(row for row in list_contracts() if row["id"] == keeper_id)
    assert saved["ride_folder"] == "C:/output/Рейс"


def test_delete_duplicate_contracts_without_duplicates(isolated_db):
    """Дублей нет — ничего не удалено."""
    save_contract(make_contract(number="08122026-10"))
    save_contract(make_contract(number="08122026-11"))

    assert delete_duplicate_contracts() == 0
    assert len(list_contracts()) == 2


def test_clear_contracts_keeps_reference_books(isolated_db):
    """Очистка журнала не трогает водителей и организации."""
    driver_id = save_driver({"full_name": "Иванов Иван Иванович"})
    carrier_id = save_organization(
        {"full_name": "ООО «Перевозчик-Тест»", "inn": "7701234560"},
        is_carrier=True,
    )
    save_contract_with_details(
        make_contract(driver_id=driver_id, carrier_id=carrier_id),
        [LOADING], [], [CAR],
    )
    save_contract(make_contract(number="08122026-11"))

    removed = clear_contracts()

    assert removed == 2
    assert list_contracts() == []
    assert database.load_driver(driver_id) is not None
    assert database.load_organization_by_id(
        carrier_id, is_carrier=True
    ) is not None


# ─────────────────────────────────────────────────────────────
# 6. Готова ли база принимать договоры
# ─────────────────────────────────────────────────────────────

def test_journal_ready_true_after_init(isolated_db):
    """После инициализации базы журнал готов."""
    assert journal_ready() is True


def test_journal_ready_false_without_file(tmp_path, monkeypatch):
    """Файла базы нет — писать нельзя (и пустой файл не создаётся)."""
    missing = tmp_path / "нет_базы.db"
    monkeypatch.setattr(database, "DB_PATH", str(missing))

    assert journal_ready() is False
    assert not missing.exists(), "проверка не должна создавать пустую базу"


# ─────────────────────────────────────────────────────────────
# 7. Водитель: поиск записи перед вставкой
# ─────────────────────────────────────────────────────────────

def test_find_driver_id_by_name_and_passport(isolated_db):
    """Водитель находится по ФИО и номеру паспорта."""
    driver_id = save_driver({
        "full_name": "Солтаев Сайхан Сайпуддинович",
        "passport_number": "341836",
    })

    assert find_driver_id("солтаев сайхан  сайпуддинович", "341836") == driver_id
    assert find_driver_id("Солтаев Сайхан Сайпуддинович") == driver_id
    assert find_driver_id("Солтаев Сайхан Сайпуддинович", "000000") is None


def test_find_driver_id_ignores_empty_name(isolated_db):
    """Пустое ФИО — не ищем: подставлять чужую запись нельзя."""
    save_driver({"full_name": "Иванов Иван Иванович"})

    assert find_driver_id("") is None
    assert find_driver_id("   ") is None


def test_find_driver_id_prefers_active_record(isolated_db):
    """Мягко удалённая запись не важнее живой."""
    deleted_id = save_driver({"full_name": "Петров Пётр Петрович"})
    database.delete_driver(deleted_id)
    fresh_id = save_driver({"full_name": "Петров Пётр Петрович"})

    assert find_driver_id("Петров Пётр Петрович") == fresh_id


# ─────────────────────────────────────────────────────────────
# 8. Миграция старой базы
# ─────────────────────────────────────────────────────────────

#: Старая схема contracts — без ride_folder и form_data (до 08.12.2026).
OLD_CONTRACTS_SQL = """
    CREATE TABLE contracts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        contract_number TEXT,
        contract_date TEXT,
        start_date TEXT,
        end_date TEXT,
        route TEXT,
        price_without_vat REAL,
        vat_rate TEXT,
        price_with_vat REAL,
        currency TEXT,
        special_conditions TEXT,
        driver_id INTEGER,
        customer_id INTEGER,
        carrier_id INTEGER,
        prepayment_amount REAL DEFAULT 0,
        prepayment_percent REAL DEFAULT 0,
        contract_type TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
"""


def test_migration_adds_journal_columns_and_keeps_rows(tmp_path, monkeypatch):
    """Старая база получает ride_folder и form_data, договоры остаются целы."""
    db_file = tmp_path / "old_contracts.db"
    connection = sqlite3.connect(str(db_file))
    try:
        connection.execute(OLD_CONTRACTS_SQL)
        connection.execute(
            "INSERT INTO contracts (contract_number, contract_date, route) "
            "VALUES ('OLD-1', '2026-01-15', 'Старый рейс')"
        )
        connection.commit()
    finally:
        connection.close()

    monkeypatch.setattr(database, "DB_PATH", str(db_file))
    monkeypatch.setattr(database, "restrict_to_current_user", lambda *a, **k: True)
    monkeypatch.setattr(database, "backup_database", lambda *a, **k: None)
    database.init_database()

    connection = sqlite3.connect(str(db_file))
    try:
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(contracts)")
        }
    finally:
        connection.close()

    assert {"ride_folder", "form_data"} <= columns

    rows = list_contracts()
    assert [row["contract_number"] for row in rows] == ["OLD-1"]
    assert not rows[0]["ride_folder"], "у старых договоров папка не выдумана"
