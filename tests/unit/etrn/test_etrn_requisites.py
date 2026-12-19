# -*- coding: utf-8 -*-
"""
Проверка реквизитов: контрольные суммы ИНН, ОГРН/ОГРНИП и формат КПП.

Методика — та, по которой ФНС проверяет идентификаторы. Ошибка в одной
цифре делает документ недействительным, а иногда — «валидным» для чужой
организации, поэтому проверка стоит до отправки накладной.
"""

import pytest

from core.etrn.requisites import (
    digits_only,
    inn_is_valid,
    inn_problems,
    kpp_is_valid,
    ogrn_is_valid,
    ogrn_problems,
)

#: Реальные ИНН известных организаций — контрольные суммы сходятся.
SBER = "7707083893"
GAZPROM = "7736050003"


def test_known_inns_are_valid():
    assert inn_is_valid(SBER)
    assert inn_is_valid(GAZPROM)
    assert inn_is_valid("7701234560")
    assert inn_is_valid("770123456005")  # 12 цифр, ИП


def test_inn_with_wrong_checksum_is_invalid():
    assert not inn_is_valid("7707083892")
    problems = inn_problems("7707083892")
    assert problems and "контрольная сумма" in problems[0]


def test_inn_wrong_length_is_reported():
    problems = inn_problems("770708389")
    assert problems and "10 цифр" in problems[0]


def test_inn_empty_is_reported():
    assert inn_problems("") == ["ИНН: не заполнен"]


def test_inn_with_letters_is_reported():
    problems = inn_problems("77О7083893")
    assert problems and "нецифровые" in problems[0]


def test_digits_only_strips_separators():
    assert digits_only("ИНН 770-708-38-93") == "7707083893"


def test_kpp_format():
    assert kpp_is_valid("770701001")
    assert not kpp_is_valid("770700001")   # код причины «00»
    assert not kpp_is_valid("77070100")    # 8 цифр


def test_ogrn_shape():
    assert ogrn_is_valid("1027700132195")
    assert not ogrn_is_valid("1027700132196")


def test_ogrnip_shape():
    assert ogrn_is_valid("304500116000016")     # 15 цифр, ИП
    assert not ogrn_is_valid("3045001160000166")  # 16 цифр


def test_ogrn_problems_message():
    problems = ogrn_problems("1027700132196")
    assert problems and "контрольная цифра" in problems[0]


# ── S4.1-FIX-2: надстрочные цифры (isdigit(), но не int()) ────────────


@pytest.mark.parametrize("value", [
    "²" * 9, "³" * 9, "77070100²", "7707⁰1001",
])
def test_kpp_superscript_digits_are_not_valid(value):
    """«²» проходит isdigit(), но это не цифра КПП — False, не True."""
    assert kpp_is_valid(value) is False


@pytest.mark.parametrize("value", [
    "²" * 10, "²" * 12, "770708389²", "77070838²9",
])
def test_inn_superscript_digits_do_not_raise(value):
    """Валидатор ИНН возвращает bool/список, а не ValueError из int()."""
    assert inn_is_valid(value) is False
    problems = inn_problems(value)
    assert isinstance(problems, list) and problems


@pytest.mark.parametrize("value", ["²" * 13, "²" * 15, "102770013219²"])
def test_ogrn_superscript_digits_do_not_raise(value):
    """Валидатор ОГРН/ОГРНИП возвращает bool/список, а не ValueError."""
    assert ogrn_is_valid(value) is False
    problems = ogrn_problems(value)
    assert isinstance(problems, list) and problems


def test_digits_only_drops_superscript_digits():
    """digits_only оставляет только десятичные цифры (int() их разбирает)."""
    assert digits_only("²") == ""
    assert digits_only("12²34") == "1234"
    assert digits_only("²³") == ""
    for ch in digits_only("0123456789²³١"):
        assert int(ch) >= 0
