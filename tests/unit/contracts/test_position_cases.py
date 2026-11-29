#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Падежи должности подписанта (шаг «должность подписанта в шаблонах»).

Что было
--------
Склонение умело только родительный падеж: п. 1.1/1.2 печатал «в лице
Генерального директора …», а остальные падежи пришлось бы хардкодить в
каждом бланке отдельно. Плюс в подписи должность шла из справочника как
есть — с капсом и без нормализации.

Что стало
---------
Один helper на все шесть падежей (`core/contracts/ru_morphology.py`):
`decline_position(должность, падеж)`, `position_forms(должность)` и
шесть функций по падежам. Должность берётся из данных контрагента, поэтому
правка справочника меняет и «в лице …», и подпись.

Проверяется:
  * таблица правильных форм ТЗ для «Генеральный директор» и «Директор»;
  * «Индивидуальный предприниматель» — без слова «Генеральный»;
  * «Президент» — если такая должность встретится;
  * защита от двойного титула: «Генерального Генерального» не получается
    ни из каких данных, а дубль в данных схлопывается;
  * «Директор» остаётся «Директором» — «Генеральный» никому не дописывается.

Данные синтетические, ПДн нет.
"""

import pytest

from core.contracts.ru_morphology import (
    POSITION_CASES,
    decline_position,
    genitive_position,
    instrumental_position,
    nominative_position,
    position_forms,
    prepositional_position,
)

#: Таблица правильных форм (ТЗ): должность → падежи.
#: Порядок — как в POSITION_CASES.
FORMS = {
    "Генеральный директор": {
        "nominative": "Генеральный директор",
        "genitive": "Генерального директора",
        "dative": "Генеральному директору",
        "accusative": "Генерального директора",
        "instrumental": "Генеральным директором",
        "prepositional": "Генеральном директоре",
    },
    "Директор": {
        "nominative": "Директор",
        "genitive": "Директора",
        "dative": "Директору",
        "accusative": "Директора",
        "instrumental": "Директором",
        "prepositional": "Директоре",
    },
    "Индивидуальный предприниматель": {
        "nominative": "Индивидуальный предприниматель",
        "genitive": "Индивидуального предпринимателя",
        "dative": "Индивидуальному предпринимателю",
        "accusative": "Индивидуального предпринимателя",
        "instrumental": "Индивидуальным предпринимателем",
        "prepositional": "Индивидуальном предпринимателе",
    },
    "Президент": {
        "nominative": "Президент",
        "genitive": "Президента",
        "dative": "Президенту",
        "accusative": "Президента",
        "instrumental": "Президентом",
        "prepositional": "Президенте",
    },
}


@pytest.mark.parametrize("position", sorted(FORMS))
@pytest.mark.parametrize("case", POSITION_CASES)
def test_position_cases_match_the_table(position, case):
    """Каждый падеж — ровно как в таблице правильных форм."""
    assert decline_position(position, case) == FORMS[position][case]


@pytest.mark.parametrize("position", sorted(FORMS))
def test_position_forms_object_has_all_cases(position):
    """`position_forms` отдаёт все шесть падежей одним объектом."""
    forms = position_forms(position)

    assert forms.as_dict() == FORMS[position]
    for case in POSITION_CASES:
        assert forms.by_case(case) == FORMS[position][case]


def test_short_case_names():
    """Падеж можно назвать кратко и по-русски — значение то же."""
    assert decline_position("Директор", "gen") == "Директора"
    assert decline_position("Директор", "род") == "Директора"
    assert decline_position("Директор", "дат") == "Директору"
    assert decline_position("Директор", "тв") == "Директором"
    assert decline_position("Директор", "пр") == "Директоре"


def test_unknown_case_raises():
    """Опечатка в имени падежа — ValueError, а не «напечатаем что-нибудь»."""
    with pytest.raises(ValueError):
        decline_position("Директор", "родительный-падеж")


def test_named_case_functions():
    """Функции по падежам — те же значения, что и у `decline_position`."""
    assert nominative_position("Генеральный директор") == "Генеральный директор"
    assert genitive_position("Генеральный директор") == "Генерального директора"
    assert instrumental_position("Директор") == "Директором"
    assert prepositional_position("Директор") == "Директоре"


# ─────────────────────────────────────────────────────────────
# Анти-цели: «Генеральный» никому не дописывается
# ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("case", POSITION_CASES)
def test_director_is_not_promoted_to_general(case):
    """У должности «Директор» «Генерального» не появляется ни в одном падеже."""
    forms = position_forms("Директор")

    assert "Генеральн" not in forms.as_dict()[case]


@pytest.mark.parametrize("case", POSITION_CASES)
def test_ip_has_no_general_director(case):
    """
    У ИП «Генерального» нет ни в одном падеже.

    ИП действует сам, «в лице Генерального директора» у него не бывает:
    форма — «Индивидуального предпринимателя».
    """
    forms = position_forms("Индивидуальный предприниматель")

    assert "Генеральн" not in forms.as_dict()[case]
    assert "предпринимател" in forms.as_dict()[case].lower()


def test_abbreviations_are_not_declined():
    """«ИП» и «ООО» падежа не имеют — остаются как есть в любом падеже."""
    for case in POSITION_CASES:
        assert decline_position("ИП", case) == "ИП"
        assert decline_position("ООО", case) == "ООО"


# ─────────────────────────────────────────────────────────────
# Двойной титул
# ─────────────────────────────────────────────────────────────

def test_no_double_general_from_clean_data():
    """
    «Генеральный директор» → «Генерального директора».

    Ровно одно «Генеральн»: helper не приписывает титул к уже готовой
    должности. Это и есть защита от «Генерального Генерального директора».
    """
    for case in POSITION_CASES:
        text = decline_position("Генеральный директор", case)
        assert text.lower().count("генеральн") == 1, text


@pytest.mark.parametrize("value", [
    "Генеральный генеральный директор",
    "Генеральный Генеральный директор",
    "Генерального Генеральный директор",
    "Генеральный директор Генеральный директор",
])
def test_double_title_in_data_is_collapsed(value):
    """
    Дубль, пришедший из данных, схлопывается в один титул.

    Второй источник дубля — склейка двух полей справочника; падежи при этом
    не ломаются: родительный остаётся родительным, именительный —
    именительным.
    """
    forms = position_forms(value)

    assert forms.as_dict()["genitive"] == "Генерального директора"
    assert forms.as_dict()["nominative"] == "Генеральный директор"
    assert "Генерального Генерального" not in str(forms.as_dict())


@pytest.mark.parametrize("value", ["Генерального директора", "Директора"])
def test_already_declined_is_kept(value):
    """Должность уже в родительном падеже второй раз не склоняется."""
    assert genitive_position(value) == value


# ─────────────────────────────────────────────────────────────
# Регистр из справочника
# ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("value,expected", [
    ("ДИРЕКТОР", "Директора"),
    ("ГЕНЕРАЛЬНЫЙ ДИРЕКТОР", "Генерального директора"),
    # «По-заголовочному» набранная должность: вторая буква заглавная.
    ("Генеральный Директор", "Генерального директора"),
])
def test_caps_and_title_case_normalized(value, expected):
    """
    Капс и «Заголовочный» регистр приводятся к обычному ДО склонения.

    В договор уходит «Директора», а не «ДИРЕКТОРА» / «Генерального
    Директора»: у справочника и DaData это формат поля, а не написание.
    """
    assert genitive_position(value) == expected


def test_nominative_normalizes_registry_spelling():
    """
    Подпись печатает ту же нормализованную форму, что и п. 1.1.

    Раньше подпись брала значение справочника как есть, и в одном документе
    могли встретиться «Генерального директора» и «ДИРЕКТОР».
    """
    assert nominative_position("ГЕНЕРАЛЬНЫЙ ДИРЕКТОР") == "Генеральный директор"
    assert nominative_position("Генеральный Директор") == "Генеральный директор"


def test_empty_position_gives_empty_string():
    """Пустая должность — пустая строка во всех падежах, без «None»."""
    forms = position_forms("")
    assert forms.as_dict() == {case: "" for case in POSITION_CASES}

    for value in ("   ", None):
        assert nominative_position(value) == ""
        assert genitive_position(value) == ""
