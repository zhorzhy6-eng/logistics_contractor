#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты памяти параметров тягача и прицепа по госномеру.

Схема ЭТрН требует у обеих единиц грузоподъёмность и вместимость, а в
заявке их нет. Проверяется: сохранение, повторное обновление, нормализация
номера (пробелы и регистр), пустые не пишутся, параметры тягача и прицепа
не путаются.

Данные синтетические.
"""

from db.crud.vehicle_tech import (
    KIND_TRAILER,
    KIND_TRUCK,
    get_vehicle_tech,
    save_vehicle_tech,
)

TRUCK = {"plate": "А123ВС77", "kind": KIND_TRUCK,
         "capacity": "18", "volume": "99"}
TRAILER = {"plate": "ВЕ456789", "kind": KIND_TRAILER,
           "capacity": "20", "volume": "110"}


def test_save_and_get(isolated_db):
    assert save_vehicle_tech([TRUCK, TRAILER]) == 2

    known = get_vehicle_tech(["А123ВС77", "ВЕ456789"])
    assert known["А123ВС77"]["capacity"] == "18"
    assert known["А123ВС77"]["volume"] == "99"
    assert known["А123ВС77"]["kind"] == KIND_TRUCK
    assert known["ВЕ456789"]["kind"] == KIND_TRAILER


def test_plate_normalized(isolated_db):
    save_vehicle_tech([{"plate": "а 123 вс 77", "capacity": "18", "volume": "99"}])

    known = get_vehicle_tech(["А123ВС77"])
    assert known["А123ВС77"]["capacity"] == "18"


def test_repeat_save_updates(isolated_db):
    save_vehicle_tech([TRUCK])
    save_vehicle_tech([dict(TRUCK, capacity="20")])

    known = get_vehicle_tech(["А123ВС77"])
    assert known["А123ВС77"]["capacity"] == "20"


def test_empty_values_not_saved(isolated_db):
    assert save_vehicle_tech([{"plate": "А123ВС77"}]) == 0
    assert get_vehicle_tech(["А123ВС77"]) == {}


def test_without_plate_skipped(isolated_db):
    assert save_vehicle_tech([{"plate": "", "capacity": "18"}]) == 0


def test_empty_request(isolated_db):
    assert get_vehicle_tech([]) == {}
    assert get_vehicle_tech(None) == {}
    assert save_vehicle_tech([]) == 0


def test_unknown_plate_is_absent(isolated_db):
    save_vehicle_tech([TRUCK])

    known = get_vehicle_tech(["НЕТ99"])
    assert known == {}
