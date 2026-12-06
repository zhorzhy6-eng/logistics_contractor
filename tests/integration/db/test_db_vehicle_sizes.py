#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты памяти габаритов машин по VIN.

Габариты конкретной машины не меняются от рейса к рейсу, поэтому
запоминаются один раз: длина, ширина, высота и объём. Ключ — VIN
(в верхнем регистре). Проверяется: сохранение, повторное обновление,
регистр VIN, пустые значения не пишутся, нет VIN — нет записи.

Данные синтетические.
"""

from db.crud.vehicle_sizes import get_vehicle_sizes, save_vehicle_sizes

JETOUR = {
    "vin": "EC3DLUFD2TC018297",
    "length": "4.5", "width": "1.9", "height": "1.6", "volume": "13.7",
}
LADA = {
    "vin": "XTAGFL110JY123456",
    "length": "4.4", "width": "1.8", "height": "1.5", "volume": "11.9",
}


def test_save_and_get(isolated_db):
    assert save_vehicle_sizes([JETOUR]) == 1

    sizes = get_vehicle_sizes(["EC3DLUFD2TC018297"])
    assert sizes["EC3DLUFD2TC018297"]["length"] == "4.5"
    assert sizes["EC3DLUFD2TC018297"]["volume"] == "13.7"


def test_vin_case_insensitive(isolated_db):
    save_vehicle_sizes([JETOUR])

    upper = get_vehicle_sizes(["ec3dlufd2tc018297"])
    assert upper["EC3DLUFD2TC018297"]["width"] == "1.9"


def test_repeat_save_updates(isolated_db):
    save_vehicle_sizes([JETOUR])
    save_vehicle_sizes([dict(JETOUR, length="4.6")])

    sizes = get_vehicle_sizes(["EC3DLUFD2TC018297"])
    assert sizes["EC3DLUFD2TC018297"]["length"] == "4.6"


def test_batch_get(isolated_db):
    save_vehicle_sizes([JETOUR, LADA])

    sizes = get_vehicle_sizes(["EC3DLUFD2TC018297", "XTAGFL110JY123456", "НЕТ"])
    assert set(sizes) == {"EC3DLUFD2TC018297", "XTAGFL110JY123456"}


def test_empty_dimensions_are_not_saved(isolated_db):
    assert save_vehicle_sizes([{"vin": "EC3DLUFD2TC018297"}]) == 0
    assert get_vehicle_sizes(["EC3DLUFD2TC018297"]) == {}


def test_without_vin_is_skipped(isolated_db):
    assert save_vehicle_sizes([{"vin": "", "length": "4.5"}]) == 0


def test_empty_request(isolated_db):
    assert get_vehicle_sizes([]) == {}
    assert get_vehicle_sizes(None) == {}
    assert save_vehicle_sizes([]) == 0


def test_partial_dimensions_are_kept(isolated_db):
    """Можно запомнить только длину — остальное дорисуют позже."""
    save_vehicle_sizes([{"vin": "X1", "length": "4.5"}])

    sizes = get_vehicle_sizes(["X1"])
    assert sizes["X1"]["length"] == "4.5"
    assert sizes["X1"]["width"] == ""
