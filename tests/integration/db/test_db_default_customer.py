# -*- coding: utf-8 -*-
"""Заказчик по умолчанию: сед в справочнике без дублей."""

from db.crud.default_parties import (
    DEFAULT_CUSTOMER,
    DEFAULT_CUSTOMER_INN,
    ensure_default_customer,
    find_default_customer,
)
from core.etrn.requisites import inn_is_valid, kpp_is_valid


def test_default_customer_requisites_are_valid():
    """Реквизиты JCS сверены с накладными и проходят проверки."""
    assert inn_is_valid(DEFAULT_CUSTOMER["inn"])
    assert kpp_is_valid(DEFAULT_CUSTOMER["kpp"])
    assert "Вильгельма Пика" in DEFAULT_CUSTOMER["legal_address"]


def test_seed_creates_customer_once(isolated_db):
    """Сид создаёт заказчика и не плодит дубли."""
    first = ensure_default_customer()
    second = ensure_default_customer()

    assert first and first == second
    found = find_default_customer()
    assert found is not None
    assert found["inn"] == DEFAULT_CUSTOMER_INN


def test_seed_does_not_touch_existing_customer(isolated_db):
    """Существующая запись не перезаписывается (данные оператора целее)."""
    from db.crud.organizations import update_organization

    created = ensure_default_customer()
    update_organization(created, {"full_name": "Имя как у оператора",
                                  "inn": DEFAULT_CUSTOMER_INN})

    again = ensure_default_customer()

    assert again == created
    found = find_default_customer()
    assert found["full_name"] == "Имя как у оператора"
