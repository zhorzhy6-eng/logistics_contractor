#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Заведение новых точек импорта в справочник адресов (таблица → база).

Проверяется главное обещание шага: точки выгрузки берутся из файла,
сверяются со справочником СТРОГО, а отсутствующие заводятся один раз —
с наименованием из файла, ИНН и разобранным адресом (ЭТрН-совместимо).
Сеть подменена двойником клиента DaData; база временная (`isolated_db`).
"""

from __future__ import annotations

import pytest

from services.table_import.columns import (
    ROLE_DATE,
    ROLE_LOADING,
    ROLE_SALON_INN,
    ROLE_UNLOADING,
    ROLE_UNLOADING_DATE,
    ROLE_UNLOADING_NAME,
    ROLE_VIN,
)
from services.table_import.plan import build_plan
from services.table_import.points import (
    POINT_LOADING,
    POINT_UNLOADING,
    DirectoryRecord,
)
from services.table_import.reader import Sheet
from services.table_import.salons import save_plan_points

VIN_1 = "LMGJF3S8XT1001446"
#: Адреса СИНТЕТИЧЕСКИЕ: рабочая база при инициализации загружает настоящий
#: справочник салонов, и «настоящий» адрес в тесте совпал бы с ним.
LOADING_ADDRESS = "Тестовая область, г Тестоград, ул. Складская, д. 1"
UNLOADING_ADDRESS = "Тестовая область, г Тестоград, ул. Салонная, д. 7"
OTHER_ADDRESS = "Тестовая область, г Тестоград, ул. Другая, д. 9"
SALON_NAME = 'ООО "Мэйджор Авто Комплекс"'
SALON_INN = "7707654321"

#: Погрузка уже есть в справочнике — тогда новая только выгрузка.
LOADING_RECORD = DirectoryRecord(
    id=1, point_type=POINT_LOADING, address=LOADING_ADDRESS, city="Чехов",
)

#: Роли: погрузка, VIN, выгрузка, получатель, ИНН салона, дата выгрузки, дата.
ROLES = {
    ROLE_LOADING: 0, ROLE_VIN: 1, ROLE_UNLOADING: 2, ROLE_UNLOADING_NAME: 3,
    ROLE_SALON_INN: 4, ROLE_UNLOADING_DATE: 5, ROLE_DATE: 6,
}


class FakeClient:
    """Двойник DaData: чистка адреса и карточка организации, без сети."""

    def __init__(self, cleaned=None, party=None):
        self.cleaned = cleaned
        self.party = party
        self.calls = []

    def clean_address(self, address):
        self.calls.append(("clean_address", address))
        return self.cleaned

    def find_party_by_inn(self, inn):
        self.calls.append(("find_party_by_inn", inn))
        return self.party

    def suggest_parties(self, query, count=5):
        self.calls.append(("suggest_parties", query))
        return [self.party] if self.party else []


CLEANED = {
    "value": "Тестовая обл, г Тестоград, ул Салонная, д 7",
    "postal_code": "623704",
    "region": "Тестовая обл",
    "region_code": "66",
    "city": "Тестоград",
    "street": "ул Салонная",
    "house": "7",
    "timezone_offset": "+05:00",
}

PARTY = {
    "full_name": 'ООО "МЭЙДЖОР АВТО КОМПЛЕКС"',
    "short_name": 'ООО "МЭЙДЖОР АВТО КОМПЛЕКС"',
    "inn": SALON_INN,
    "kpp": "770701001",
    "ogrn": "1027700132195",
    "status": "ACTIVE",
    "phone": "+7 495 123-45-67",
    "email": "salon@example.ru",
}


def sheet_of(rows) -> Sheet:
    width = max(len(row) for row in rows)
    return Sheet(source="Новая таблица.xlsx",
                 rows=tuple(tuple(row) + ("",) * (width - len(row))
                            for row in rows))


def row_of(unloading: str, name: str, inn: str = "",
           unloading_date: str = "12.12.2026",
           loading: str = LOADING_ADDRESS) -> tuple:
    return (loading, VIN_1, unloading, name, inn, unloading_date, "30.11.2026")


def plan_of(rows, directory=None):
    if directory is None:
        directory = [LOADING_RECORD]
    return build_plan(sheet_of(rows), ROLES, list(directory))


def unloadings(isolated_db):
    """Наши тестовые записи выгрузки (в базе есть и загруженный справочник)."""
    from db.crud.addresses import get_addresses

    return [row for row in get_addresses(POINT_UNLOADING, limit=5000)
            if row.get("address") == UNLOADING_ADDRESS]


def test_new_unloading_point_is_created(isolated_db):
    plan = plan_of([row_of(UNLOADING_ADDRESS, SALON_NAME, SALON_INN)])

    result = save_plan_points(plan, client=FakeClient(CLEANED, PARTY),
                              enrich=True)

    assert result.created_count == 1
    rows = unloadings(isolated_db)
    assert len(rows) == 1
    record = rows[0]
    assert record["address"] == UNLOADING_ADDRESS
    assert record["salon_name"] == SALON_NAME
    assert record["salon_inn"] == SALON_INN
    assert record["salon_kpp"] == "770701001"
    assert record["postal_code"] == "623704", "адрес разобран для ЭТрН"
    # `city` в базе нормализуется к нижнему регистру (правило save_address),
    # `salon_city` хранит написание как есть — из него строится маршрут.
    assert record["city"] == "тестоград"
    assert record["salon_city"] == "Тестоград"


def test_repeated_import_does_not_duplicate(isolated_db):
    plan = plan_of([row_of(UNLOADING_ADDRESS, SALON_NAME, SALON_INN)])
    client = FakeClient(CLEANED, PARTY)

    save_plan_points(plan, client=client, enrich=True)
    second = save_plan_points(plan, client=client, enrich=True)

    assert second.created_count == 0
    assert len(unloadings(isolated_db)) == 1


def test_existing_record_gets_missing_name(isolated_db):
    from db.crud.addresses import save_address

    save_address(POINT_UNLOADING, UNLOADING_ADDRESS)
    plan = plan_of([row_of(UNLOADING_ADDRESS, SALON_NAME, SALON_INN)])

    result = save_plan_points(plan, client=FakeClient(CLEANED, PARTY),
                              enrich=True)

    assert result.created_count == 0
    assert result.updated_count == 1
    assert unloadings(isolated_db)[0]["salon_name"] == SALON_NAME


def test_inn_on_another_address_is_reported(isolated_db):
    """Тот же ИНН по другому адресу — не заводим молча вторую запись."""
    from db.crud.addresses import save_address

    save_address(POINT_UNLOADING, OTHER_ADDRESS, salon_name='ООО "Другой"',
                 salon_inn=SALON_INN)
    plan = plan_of([row_of(UNLOADING_ADDRESS, SALON_NAME, SALON_INN)])

    result = save_plan_points(plan, client=FakeClient(CLEANED, PARTY),
                              enrich=True)

    assert result.created_count == 0
    assert any("другому адресу" in note for note in result.notes)
    # Наша точка НЕ добавлена, чужая запись с тем же ИНН осталась одна.
    assert unloadings(isolated_db) == []
    from db.crud.addresses import get_addresses

    same_inn = [row for row in get_addresses(POINT_UNLOADING, limit=5000)
                if str(row.get("salon_inn") or "") == SALON_INN]
    assert len(same_inn) == 1


def test_without_client_point_is_still_created(isolated_db):
    plan = plan_of([row_of(UNLOADING_ADDRESS, SALON_NAME)])

    result = save_plan_points(plan, client=None, enrich=False)

    assert result.created_count == 1
    record = unloadings(isolated_db)[0]
    assert record["salon_name"] == SALON_NAME
    assert not record["salon_inn"], "ИНН не выдумывается"


def test_both_loading_and_unloading_are_created(isolated_db):
    plan = plan_of([row_of(UNLOADING_ADDRESS, SALON_NAME, SALON_INN)],
                   directory=[])

    result = save_plan_points(plan, client=FakeClient(CLEANED, PARTY),
                              enrich=False)

    assert result.created_count == 2, "новая точка погрузки тоже заводится"
    from db.crud.addresses import get_addresses

    loadings = get_addresses(POINT_LOADING, limit=100)
    assert any(row["address"] == LOADING_ADDRESS for row in loadings)


# ── Реквизиты салона из DaData ─────────────────────────────────────────────

class SalonClient(FakeClient):
    """Двойник DaData: карточка салона с юридическим адресом."""

    def __init__(self, legal_address: str, inn: str = "7701234567"):
        super().__init__(CLEANED, None)
        self.salon = {
            "full_name": SALON_NAME,
            "short_name": SALON_NAME,
            "inn": inn,
            "kpp": "770701001",
            "ogrn": "1027700132195",
            "status": "ACTIVE",
            "legal_address": legal_address,
            "phone": "+7 495 000-00-00",
        }

    def suggest_parties(self, query, count=5):
        self.calls.append(("suggest_parties", query))
        return [self.salon]


def test_dadata_fills_salon_inn_for_named_point(isolated_db):
    """
    Название салона из файла проверяется в DaData и даёт ИНН.

    Оператор просил задействовать DaData: у выгрузки есть наименование
    салона — по нему и городу находим организацию и пишем реквизиты в
    справочник (они нужны ЭТрН).
    """
    plan = plan_of([row_of(UNLOADING_ADDRESS, SALON_NAME)])

    save_plan_points(
        plan,
        client=SalonClient("Тестовая область, г Тестоград, ул Салонная, д 7"),
        enrich=True,
    )

    record = unloadings(isolated_db)[0]
    assert record["salon_inn"] == "7701234567"
    assert record["salon_kpp"] == "770701001"
    assert record["salon_name"] == SALON_NAME


def test_dadata_does_not_attach_salon_from_other_city(isolated_db):
    """Одноимённый салон из другого города не приписывается к точке."""
    plan = plan_of([row_of(UNLOADING_ADDRESS, SALON_NAME)])

    result = save_plan_points(
        plan,
        client=SalonClient("г Москва, ул Тверская, д 1"),
        enrich=True,
    )

    assert not unloadings(isolated_db)[0]["salon_inn"]
    assert any("не найден в DaData" in note for note in result.notes)


def test_dadata_fills_inn_for_existing_point(isolated_db):
    """Запись уже была в справочнике — ИНН салона всё равно дополняется."""
    from db.crud.addresses import save_address

    save_address(POINT_UNLOADING, UNLOADING_ADDRESS)
    plan = plan_of([row_of(UNLOADING_ADDRESS, SALON_NAME)])

    save_plan_points(
        plan,
        client=SalonClient("Тестовая область, г Тестоград, ул Салонная, д 7"),
        enrich=True,
    )

    record = unloadings(isolated_db)[0]
    assert record["salon_inn"] == "7701234567"
    assert record["salon_name"] == SALON_NAME
