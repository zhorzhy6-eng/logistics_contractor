# -*- coding: utf-8 -*-
"""
Названия сторон договора: регистр вида лица, краткое имя, город.

Требования оператора 12.12.2026 (скриншоты договора Экспедиторства):
вид лица, пришедший капсом, печатается обычным регистром; в реквизитах
стоит ООО/ИП; город составления фиксирован формой нашей стороны.
"""

import pytest

from core.contracts.party_names import (
    CITY_IP,
    CITY_OOO,
    company_city,
    company_short_name,
    is_ip_party,
    normalize_legal_form,
    party_short_name,
)


# ─────────────────────────────────────────────────────────────
# Регистр вида лица
# ─────────────────────────────────────────────────────────────

def test_caps_ooo_prints_normal_case():
    assert normalize_legal_form(
        'ОБЩЕСТВО С ОГРАНИЧЕННОЙ ОТВЕТСТВЕННОСТЬЮ "АВТОТРАНС"'
    ) == 'Общество с ограниченной ответственностью "АВТОТРАНС"'


def test_caps_ip_prints_normal_case():
    assert normalize_legal_form(
        "ИНДИВИДУАЛЬНЫЙ ПРЕДПРИНИМАТЕЛЬ ИВАНОВ И.И."
    ) == "Индивидуальный предприниматель ИВАНОВ И.И."


def test_normal_case_is_not_changed():
    assert normalize_legal_form(
        "Общество с ограниченной ответственностью «Ромашка»"
    ) == "Общество с ограниченной ответственностью «Ромашка»"


def test_brand_in_caps_is_not_touched():
    """Название в кавычках — фирменное написание, его не трогаем."""
    assert normalize_legal_form(
        "Общество с ограниченной ответственностью «АВТОТРАНС»"
    ) == "Общество с ограниченной ответственностью «АВТОТРАНС»"


def test_name_without_legal_form_is_not_changed():
    """Маркерная запись без вида лица не превращается ни во что."""
    assert normalize_legal_form("МАРКЕРПЕРЕВОЗЧИК ООО Ромашка") == (
        "МАРКЕРПЕРЕВОЗЧИК ООО Ромашка"
    )


@pytest.mark.parametrize("value", [None, "", "   "])
def test_empty_name_gives_empty_string(value):
    assert normalize_legal_form(value) == ""


# ─────────────────────────────────────────────────────────────
# Краткое наименование
# ─────────────────────────────────────────────────────────────

def test_short_name_from_long_ooo():
    assert company_short_name(
        "Общество с ограниченной ответственностью «Ромашка»"
    ) == "ООО «Ромашка»"


def test_short_name_from_long_ip():
    assert company_short_name(
        "Индивидуальный предприниматель Хейгетян Елена Валентиновна"
    ) == "ИП Хейгетян Елена Валентиновна"


def test_short_name_prefers_dictionary_value():
    """Своё написание из справочника главнее вывода из полного имени."""
    assert company_short_name(
        "Общество с ограниченной ответственностью «Ромашка»", "ООО «РМШ»"
    ) == "ООО «РМШ»"


def test_short_name_falls_back_to_full_name():
    """Ничего не распозналось — лучше длинное имя, чем пустое место."""
    assert company_short_name("МАРКЕРПЕРЕВОЗЧИК") == "МАРКЕРПЕРЕВОЗЧИК"


def test_party_short_name_uses_dictionary_fields():
    assert party_short_name({
        "full_name": 'ОБЩЕСТВО С ОГРАНИЧЕННОЙ ОТВЕТСТВЕННОСТЬЮ "АВТОТРАНС"',
        "short_name": 'ООО "АТС"',
    }) == 'ООО "АТС"'


def test_party_short_name_without_short_field():
    assert party_short_name({
        "full_name": "Общество с ограниченной ответственностью «Ромашка»",
        "short_name": "",
    }) == "ООО «Ромашка»"


def test_party_short_name_for_empty_block():
    assert party_short_name({}) == ""
    assert party_short_name(None) == ""


# ─────────────────────────────────────────────────────────────
# Форма стороны и город
# ─────────────────────────────────────────────────────────────

def test_ip_by_entity_type():
    assert is_ip_party({"entity_type": "ИП", "full_name": "Петров Пётр"}) is True
    assert is_ip_party({"entity_type": "ООО", "full_name": "ООО «Ромашка»"}) is False


def test_ip_by_name_prefix():
    assert is_ip_party({
        "full_name": "Индивидуальный предприниматель Добросоцкий А.Н."
    }) is True
    assert is_ip_party({"full_name": "ИП Пестряев А.А."}) is True


def test_ooo_by_name_is_not_ip():
    assert is_ip_party({"full_name": "ООО «Ромашка»"}) is False


def test_empty_party_is_not_ip():
    assert is_ip_party({}) is False
    assert is_ip_party(None) is False


def test_city_by_form():
    assert company_city(False) == CITY_OOO == "Москва"
    assert company_city(True) == CITY_IP == "Ростов-на-Дону"
    # Форма неизвестна (старые записи) — историческое поведение, Москва.
    assert company_city(None) == "Москва"
