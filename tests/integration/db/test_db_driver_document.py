#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
БД: универсальный документ водителя (паспорт, ID-карта, удостоверение).

Новые колонки drivers (document_type, document_country,
document_expiry_date) сохраняются и читаются; поиск водителя по документу
больше не отбрасывает буквы — «ID0000001» и «AB0000001» разные документы.
Данные синтетические.
"""

from db.database import find_driver_id, load_driver, save_driver, update_driver


DRIVER = {
    "full_name": "Иванов Иван Иванович",
    "birth_date": "1990-02-01",
    "document_type": "ID-карта",
    "document_country": "Кыргызской Республики",
    "passport_series": "",
    "passport_number": "ID0000001",
    "passport_issue_date": "",
    "document_expiry_date": "2031-12-31",
    "passport_issuer": "",
}


def test_save_and_load_identity_document_fields(isolated_db):
    driver_id = save_driver(dict(DRIVER))

    record = load_driver(driver_id)
    assert record["document_type"] == "ID-карта"
    assert record["document_country"] == "Кыргызской Республики"
    assert record["passport_number"] == "ID0000001"
    assert record["document_expiry_date"] == "2031-12-31"


def test_update_identity_document_fields(isolated_db):
    driver_id = save_driver(dict(DRIVER))
    updated = dict(DRIVER, document_type="паспорт",
                   document_country="Кыргызской Республики",
                   passport_number="AB1234567",
                   document_expiry_date="2032-05-30")

    assert update_driver(driver_id, updated) is True
    record = load_driver(driver_id)
    assert record["document_type"] == "паспорт"
    assert record["passport_number"] == "AB1234567"
    assert record["document_expiry_date"] == "2032-05-30"


def test_find_driver_id_keeps_letters_in_document_number(isolated_db):
    first = save_driver(dict(DRIVER))

    assert find_driver_id("Иванов Иван Иванович", "ID0000001") == first
    # Те же цифры, но другие буквы — это другой документ (и человек).
    assert find_driver_id("Иванов Иван Иванович", "AB0000001") is None

    second = save_driver(dict(DRIVER, passport_number="AB0000001"))
    assert second != first
    assert find_driver_id("Иванов Иван Иванович", "AB0000001") == second
