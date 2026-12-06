#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты ИНН водителя в базе.

ИНН нужен для ``СвВодит@ИННФЛ`` в ЭТрН и заполняется в карточке водителя
(в том числе кнопкой «Узнать ИНН в ФНС»). Ключевое свойство: сохранение
из другого места (аренда, распознавание) не должно стирать уже
найденный номер — ключа ``inn`` там нет.

Данные синтетические.
"""

from db.database import load_driver, save_driver, update_driver

DRIVER = {
    "full_name": "Тестов Тест Тестович",
    "birth_date": "1990-01-01",
    "passport_series": "45 09",
    "passport_number": "123456",
    "passport_issue_date": "2010-01-01",
    "phone": "+79001234567",
    "inn": "500100732259",
}


def test_save_and_load_inn(isolated_db):
    driver_id = save_driver(dict(DRIVER))

    record = load_driver(driver_id)
    assert record["inn"] == "500100732259"


def test_inn_can_be_empty(isolated_db):
    data = dict(DRIVER)
    data.pop("inn")

    driver_id = save_driver(data)

    assert load_driver(driver_id)["inn"] in (None, "")


def test_update_sets_inn(isolated_db):
    driver_id = save_driver({k: v for k, v in DRIVER.items() if k != "inn"})

    assert update_driver(driver_id, {"inn": "500100732259"}) is True
    assert load_driver(driver_id)["inn"] == "500100732259"


def test_update_without_key_keeps_inn(isolated_db):
    """
    Вкладка аренды собирает запись без ключа ``inn`` — сохранение из неё
    не должно стирать найденный ИНН.
    """
    driver_id = save_driver(dict(DRIVER))

    data = {k: v for k, v in DRIVER.items() if k != "inn"}
    data["full_name"] = "Тестов Тест Тестович (изменено)"
    update_driver(driver_id, data)

    record = load_driver(driver_id)
    assert record["full_name"] == "Тестов Тест Тестович (изменено)"
    assert record["inn"] == "500100732259"


def test_update_can_clear_inn(isolated_db):
    """Явно переданная пустая строка очищает ИНН."""
    driver_id = save_driver(dict(DRIVER))

    update_driver(driver_id, {"inn": ""})

    assert load_driver(driver_id)["inn"] == ""
