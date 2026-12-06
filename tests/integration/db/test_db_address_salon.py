#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты сохранения реквизитов салона в справочнике адресов.

Салон — грузополучатель в ЭТрН: его ИНН ищется в DaData, телефон вводится
вручную. И то, и другое должно оставаться в карточке точки выгрузки,
иначе в следующий раз искать заново.

Проверяется: запись, дополнение без затирания, белый список колонок,
пустые значения, отсутствующий id.

Данные синтетические.
"""

from db.crud.addresses import get_address, save_address, set_address_salon

ADDRESS = "424000, Респ Марий Эл, г Йошкар-Ола, ул Тестовая, д 1"


def make_address() -> int:
    return save_address(
        "unloading", ADDRESS, salon_name="ООО «АВТО-5»",
    )


def test_save_salon_inn(isolated_db):
    addr_id = make_address()

    assert set_address_salon(addr_id, {"salon_inn": "1215104114"}) is True
    assert get_address(addr_id)["salon_inn"] == "1215104114"


def test_save_salon_phone_and_kpp(isolated_db):
    addr_id = make_address()

    set_address_salon(addr_id, {
        "salon_phone": "+78362000000",
        "salon_kpp": "121501001",
    })

    record = get_address(addr_id)
    assert record["salon_phone"] == "+78362000000"
    assert record["salon_kpp"] == "121501001"


def test_empty_values_do_not_erase(isolated_db):
    addr_id = make_address()
    set_address_salon(addr_id, {"salon_inn": "1215104114"})

    set_address_salon(addr_id, {"salon_inn": "", "salon_phone": "   "})

    assert get_address(addr_id)["salon_inn"] == "1215104114"


def test_unknown_columns_ignored(isolated_db):
    addr_id = make_address()

    assert set_address_salon(addr_id, {"address": "ЧУЖОЙ", "usage_count": 0}) is False
    assert get_address(addr_id)["address"] == ADDRESS


def test_missing_row_returns_false(isolated_db):
    assert set_address_salon(999999, {"salon_inn": "1215104114"}) is False


def test_nothing_to_save_returns_false(isolated_db):
    addr_id = make_address()

    assert set_address_salon(addr_id, {}) is False
    assert set_address_salon(addr_id, None) is False


def test_salon_name_can_be_corrected(isolated_db):
    """Название салона тоже правится: DaData мог вернуть полное наименование."""
    addr_id = make_address()

    set_address_salon(addr_id, {"salon_name": 'ООО "АВТО-5"'})

    assert get_address(addr_id)["salon_name"] == 'ООО "АВТО-5"'
