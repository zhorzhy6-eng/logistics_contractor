# -*- coding: utf-8 -*-
"""Выбор заказчика в селекторе: текущий → заказчик по умолчанию → первый."""

from ui.customer_selection import preferred_customer_index

JCS_INN = "9717156897"

RECORDS = [
    {"id": 1, "full_name": "ООО \"ТЕХНОЛОГИСТИКА\"", "inn": "9709112631"},
    {"id": 2, "full_name": "ООО \"ДЖЕЙСИСИТИЭС ИНТЕРНЕЙШНЛ ЛОГИСТИКС РУС\"",
     "inn": JCS_INN},
    {"id": 3, "full_name": "ИП Хейгетян", "inn": "616610295207"},
]


def test_prefers_current_choice():
    """Если заказчик уже выбран (например, ИП) — он и остаётся."""
    assert preferred_customer_index(RECORDS, current_id=3,
                                    default_inn=JCS_INN) == 2


def test_prefers_default_customer_when_nothing_chosen():
    """Без выбора ставим JCS, а не первую запись справочника."""
    assert preferred_customer_index(RECORDS, current_id=None,
                                    default_inn=JCS_INN) == 1


def test_default_inn_not_found_falls_back_to_first():
    """Заказчика по умолчанию нет в списке — первая запись."""
    assert preferred_customer_index(RECORDS, current_id=None,
                                    default_inn="0000000000") == 0


def test_empty_list_returns_minus_one():
    assert preferred_customer_index([], None, JCS_INN) == -1


def test_inn_compared_without_separators():
    """ИНН с пробелами/дефисами сравнивается по цифрам."""
    records = [{"id": 7, "inn": "9717 156 897"}, {"id": 8, "inn": "7707083893"}]
    assert preferred_customer_index(records, None, JCS_INN) == 0


def test_prefer_default_overrides_saved_choice():
    """«Заказчик всегда JCS»: по умолчанию JCS главнее сохранённого выбора."""
    assert preferred_customer_index(RECORDS, current_id=1,
                                    default_inn=JCS_INN,
                                    prefer_default=True) == 1
