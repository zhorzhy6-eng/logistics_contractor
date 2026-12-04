#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Журнал договоров: чтение сохранённых договоров и тип договора в базе.

Зачем
-----
До шага 04.12.2026 сохранённые договоры были видны только в таблице
`contracts` и в папках `output/`: в интерфейсе их не было. Теперь журнал
читает `list_contracts()`, а в таблице появилась колонка `contract_type`.

Что проверяется:

1. `save_contract()` пишет тип договора; старый вызов без типа пишет пустую
   строку (как раньше, только без NULL);
2. `list_contracts()` отдаёт шапку, предоплату и имена сторон, новые сверху;
3. поиск идёт по номеру, дате, маршруту, водителю, заказчику, перевозчику;
4. фильтр по типу и предел числа записей работают;
5. МИГРАЦИЯ: старая база без колонки `contract_type` доводится до текущей
   схемы, а уже сохранённые договоры остаются читаемыми.

Все данные синтетические, реальных ПДн нет.
"""

import sqlite3

import pytest

import db.database as database
from db.database import list_contracts, save_contract, save_contract_with_details

#: Минимальная шапка договора для тестов.
CONTRACT = {
    "number": "2026-001",
    "date": "2026-12-04",
    "route": "Чехов - Ростов-на-Дону",
    "price_with_vat": 150000,
    "prepayment_amount": 45000,
    "prepayment_percent": 30,
    "contract_type": "perevozka",
}

#: Стороны для теста поиска (создаются в справочниках).
DRIVER = {"full_name": "Иванов Иван Иванович", "phone": "+7 (999) 000-00-00"}
CUSTOMER = {"full_name": "ООО «Заказчик-Тест»", "inn": "7701234592"}
CARRIER = {"full_name": "ООО «Перевозчик-Тест»", "inn": "7701234560"}


@pytest.fixture
def parties(isolated_db):
    """Водитель, заказчик и перевозчик в справочниках изолированной базы."""
    from db.database import save_driver, save_organization

    driver_id = save_driver(DRIVER)
    customer_id = save_organization(CUSTOMER, is_carrier=False)
    carrier_id = save_organization(CARRIER, is_carrier=True)
    return {"driver_id": driver_id, "customer_id": customer_id, "carrier_id": carrier_id}


def make_contract(**overrides):
    payload = dict(CONTRACT)
    payload.update(overrides)
    return payload


# ─────────────────────────────────────────────────────────────
# 1. Запись типа договора
# ─────────────────────────────────────────────────────────────

def test_save_contract_writes_type(isolated_db):
    """Тип договора сохраняется и читается обратно."""
    contract_id = save_contract(make_contract(contract_type="arenda_ts"))

    rows = list_contracts()
    saved = next(row for row in rows if row["id"] == contract_id)
    assert saved["contract_type"] == "arenda_ts"


def test_save_contract_without_type_writes_empty_string(isolated_db):
    """Старый вызов без ключа contract_type работает как раньше."""
    payload = make_contract()
    payload.pop("contract_type")
    contract_id = save_contract(payload)

    rows = list_contracts()
    saved = next(row for row in rows if row["id"] == contract_id)
    assert saved["contract_type"] == ""


def test_save_contract_with_details_keeps_type(isolated_db, parties):
    """Транзакционное сохранение (форма) не теряет тип договора."""
    payload = make_contract(contract_type="perevozka", **parties)

    contract_id = save_contract_with_details(payload, [], [], [])

    saved = next(row for row in list_contracts() if row["id"] == contract_id)
    assert saved["contract_type"] == "perevozka"


# ─────────────────────────────────────────────────────────────
# 2. Журнал: поля и порядок
# ─────────────────────────────────────────────────────────────

def test_journal_returns_sides_and_money(isolated_db, parties):
    """Журнал отдаёт шапку, предоплату и имена сторон."""
    contract_id = save_contract(make_contract(**parties))

    saved = next(row for row in list_contracts() if row["id"] == contract_id)

    assert saved["contract_number"] == "2026-001"
    assert saved["route"] == "Чехов - Ростов-на-Дону"
    assert saved["price_with_vat"] == 150000
    assert saved["prepayment_amount"] == 45000
    assert saved["prepayment_percent"] == 30
    assert saved["driver_name"] == "Иванов Иван Иванович"
    assert saved["customer_name"] == "ООО «Заказчик-Тест»"
    assert saved["carrier_name"] == "ООО «Перевозчик-Тест»"
    assert saved["created_at"], "нет даты сохранения"


def test_journal_newest_first(isolated_db):
    """Свежие договоры сверху: оператор ищет последний рейс."""
    first = save_contract(make_contract(number="2026-001"))
    second = save_contract(make_contract(number="2026-002"))

    ids = [row["id"] for row in list_contracts()]
    assert ids.index(second) < ids.index(first)


def test_journal_limit(isolated_db):
    """Предел числа записей соблюдается."""
    for index in range(3):
        save_contract(make_contract(number=f"2026-{index + 1:03d}"))

    assert len(list_contracts(limit=2)) == 2


# ─────────────────────────────────────────────────────────────
# 3. Поиск и фильтр
# ─────────────────────────────────────────────────────────────

def test_search_by_number_and_route(isolated_db):
    """Поиск по номеру и маршруту."""
    save_contract(make_contract(number="TR-777", route="Москва - Тула"))
    save_contract(make_contract(number="TR-888", route="Чехов - Сочи"))

    by_number = list_contracts(search_term="777")
    by_route = list_contracts(search_term="Сочи")

    assert [row["contract_number"] for row in by_number] == ["TR-777"]
    assert [row["contract_number"] for row in by_route] == ["TR-888"]


def test_search_by_sides(isolated_db, parties):
    """Поиск находит договор по водителю, заказчику и перевозчику."""
    save_contract(make_contract(number="TR-900", **parties))

    assert len(list_contracts(search_term="Иванов")) == 1
    assert len(list_contracts(search_term="Заказчик-Тест")) == 1
    assert len(list_contracts(search_term="Перевозчик-Тест")) == 1


def test_filter_by_type(isolated_db):
    """Фильтр по типу договора."""
    save_contract(make_contract(number="A-1", contract_type="perevozka"))
    save_contract(make_contract(number="A-2", contract_type="arenda_ts"))

    perevozka = list_contracts(contract_type="perevozka")
    arenda = list_contracts(contract_type="arenda_ts")
    everything = list_contracts(contract_type="")

    assert [row["contract_number"] for row in perevozka] == ["A-1"]
    assert [row["contract_number"] for row in arenda] == ["A-2"]
    assert len(everything) == 2


def test_search_and_filter_combine(isolated_db):
    """Поиск и фильтр действуют вместе."""
    save_contract(make_contract(number="A-1", contract_type="perevozka"))
    save_contract(make_contract(number="A-2", contract_type="arenda_ts"))

    assert list_contracts(search_term="A-", contract_type="arenda_ts")[0][
        "contract_number"
    ] == "A-2"
    assert list_contracts(search_term="A-1", contract_type="arenda_ts") == []


# ─────────────────────────────────────────────────────────────
# 4. Миграция старой базы
# ─────────────────────────────────────────────────────────────

#: Старая схема contracts — без колонки contract_type (до 04.12.2026).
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
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
"""


def test_migration_adds_contract_type_and_keeps_old_rows(tmp_path, monkeypatch):
    """
    Старая база без contract_type доводится до схемы, старые договоры целы.

    Это главный риск миграции: у оператора 116 уже сохранённых договоров.
    """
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

    assert "contract_type" in columns

    rows = list_contracts()
    assert [row["contract_number"] for row in rows] == ["OLD-1"]
    assert rows[0]["contract_type"] == "", "у старых договоров тип не выдуман"
