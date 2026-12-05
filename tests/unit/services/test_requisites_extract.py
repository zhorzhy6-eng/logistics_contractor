# -*- coding: utf-8 -*-
"""
Разбор реквизитов из текста: проверки форматов, подписи, отсев мусора.

Проверяется не «нашлось ли поле», а «нашлось ли ПРАВИЛЬНОЕ поле»:
контрольные цифры ИНН и ОГРН, ключ счёта по БИК, нормализация телефона и
то, что номер договора или сумма не превращаются в ИНН.
"""

import pytest

from services.requisites.extract import (
    ExtractedRequisites,
    account_key_is_valid,
    bic_is_valid,
    digits_only,
    extract_requisites,
    inn_is_valid,
    normalize_phone,
    ogrn_is_valid,
    short_name_from_full,
)

#: Реальные (проверяемые) номера: ИНН, ОГРН, ОГРНИП, БИК, счета.
INN_ORG = "7707654321"
INN_IP = "500100732259"
OGRN = "1027700132195"
OGRNIP = "304500116000157"
BIC = "044525225"
RS = "40702810000000000007"
KS = "30101810400000000225"

FULL_TEXT = (
    "ООО «Транс-Логистик»\n"
    f"ИНН/КПП: {INN_ORG} / 770701001\n"
    f"ОГРН {OGRN}\n"
    "Юридический адрес: 127015, г. Москва, ул. Большая Новодмитровская, "
    "д. 36, стр. 2\n"
    "Телефон: +7 (495) 987-65-43\n"
    "E-mail: info@trans-logistik.ru\n"
    f"Р/с {RS} в ПАО «Сбербанк»\n"
    f"БИК {BIC}\n"
    f"К/с {KS}\n"
    "Генеральный директор Иванов Иван Иванович\n"
)


# ── Проверки форматов ────────────────────────────────────────

def test_digits_only_strips_signs_and_labels():
    assert digits_only("Корр. счёт № 30101810400000000225") == KS
    assert digits_only(None) == ""


@pytest.mark.parametrize("inn", [INN_ORG, INN_IP])
def test_inn_checksum_accepts_real_numbers(inn):
    assert inn_is_valid(inn)


@pytest.mark.parametrize(
    "inn",
    ["7707654320", "500100732258", "1234567890", "12345", "", "770708389"],
)
def test_inn_checksum_rejects_broken_numbers(inn):
    assert not inn_is_valid(inn)


def test_ogrn_checksum():
    assert ogrn_is_valid(OGRN)
    assert ogrn_is_valid(OGRNIP)
    assert not ogrn_is_valid("1027700132194")
    assert not ogrn_is_valid("102770013219")


def test_bic_format():
    assert bic_is_valid(BIC)
    assert not bic_is_valid("444525225")   # не на 04
    assert not bic_is_valid("04452522")    # 8 цифр


def test_account_key_by_bic():
    assert account_key_is_valid(RS, BIC)
    assert account_key_is_valid(KS, BIC, correspondent=True)
    assert not account_key_is_valid(RS, BIC, correspondent=True)
    assert not account_key_is_valid(RS, "044525226")


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("+7 (495) 987-65-43", "+7 (495) 987-65-43"),
        ("8 495 987 65 43", "+7 (495) 987-65-43"),
        ("84959876543", "+7 (495) 987-65-43"),
        ("495 987-65-43", "+7 (495) 987-65-43"),
        ("123", ""),
    ],
)
def test_normalize_phone(raw, expected):
    assert normalize_phone(raw) == expected


@pytest.mark.parametrize(
    "full,short",
    [
        ("Общество с ограниченной ответственностью «Ромашка»", "ООО «Ромашка»"),
        ("Публичное акционерное общество «Банк»", "ПАО «Банк»"),
        ("Акционерное общество «Завод»", "АО «Завод»"),
        ("ООО «Ромашка»", "ООО «Ромашка»"),
        ("", ""),
    ],
)
def test_short_name_from_full(full, short):
    assert short_name_from_full(full) == short


# ── Полный реквизитный блок ──────────────────────────────────

def test_full_block_finds_everything():
    result = extract_requisites(FULL_TEXT)

    assert result.get("full_name") == "ООО «Транс-Логистик»"
    assert result.get("short_name") == "ООО «Транс-Логистик»"
    assert result.get("inn") == INN_ORG
    assert result.get("kpp") == "770701001"
    assert result.get("ogrn") == OGRN
    assert result.get("legal_address").startswith("127015, г. Москва")
    assert result.get("phone") == "+7 (495) 987-65-43"
    assert result.get("email") == "info@trans-logistik.ru"
    assert result.get("bik") == BIC
    assert result.get("bank_account") == RS
    assert result.get("correspondent_account") == KS
    assert result.get("bank_name") == "ПАО «Сбербанк»"
    assert result.get("director_name") == "Иванов Иван Иванович"
    assert result.get("director_position") == "Генеральный директор"
    # Счета проверены по БИК — замечаний про ключ быть не должно.
    assert not [note for note in result.notes if "ключ" in note]


def test_full_block_has_no_false_notes():
    result = extract_requisites(FULL_TEXT)
    assert result.notes == []


# ── ИП и длинная форма наименования ─────────────────────────

def test_individual_entrepreneur():
    text = (
        "Индивидуальный предприниматель Иванов Иван Иванович, "
        f"ИНН {INN_IP}, ОГРНИП {OGRNIP}, "
        "тел. 8 (812) 123-45-67, ip@example.ru"
    )
    result = extract_requisites(text)

    assert result.get("full_name").startswith("Индивидуальный предприниматель")
    assert result.get("short_name").startswith("ИП ")
    assert result.get("inn") == INN_IP
    assert result.get("ogrn") == OGRNIP
    assert result.get("kpp") == ""          # у ИП его не существует
    assert result.get("director_name") == "Иванов Иван Иванович"
    assert result.get("phone") == "+7 (812) 123-45-67"
    assert result.get("email") == "ip@example.ru"


def test_long_form_name_is_preferred_over_short_one():
    text = (
        "ООО «Ромашка»\n"
        "Общество с ограниченной ответственностью «Ромашка-Трейд»\n"
    )
    result = extract_requisites(text)
    assert result.get("full_name") == (
        "Общество с ограниченной ответственностью «Ромашка-Трейд»"
    )
    assert result.get("short_name") == "ООО «Ромашка-Трейд»"


def test_unquoted_name_on_its_own_line():
    """«ПАО Сбербанк» без кавычек — тоже наименование, а не мусор."""
    result = extract_requisites(f"ПАО Сбербанк\nИНН {INN_ORG}")
    assert result.get("full_name") == "ПАО Сбербанк"
    assert result.get("short_name") == "ПАО Сбербанк"


def test_organisation_name_in_the_middle_of_a_sentence_is_ignored():
    result = extract_requisites("Поставщик ООО Ромашка пояснил условия.")
    assert result.get("full_name") == ""


# ── Отсев мусора ─────────────────────────────────────────────

def test_contract_number_does_not_become_inn():
    text = "Договор № 1234567890 от 01.12.2026. Сумма 1234567890 руб."
    result = extract_requisites(text)
    assert result.get("inn") == ""
    assert any("ИНН" in note for note in result.notes)


def test_broken_ogrn_is_not_taken():
    result = extract_requisites(f"ОГРН 1027700132194\nИНН {INN_ORG}")
    assert result.get("ogrn") == ""
    assert result.get("inn") == INN_ORG


def test_unknown_phone_length_is_ignored():
    result = extract_requisites("Телефон: 12345")
    assert result.get("phone") == ""


def test_emails_are_lowercased():
    assert extract_requisites("почта Info@Example.RU").get("email") == (
        "info@example.ru"
    )


def test_genitive_director_is_not_invented():
    """
    «в лице Генерального директора Иванова Ивана Ивановича» — родительный
    падеж; в карточку ФИО в таком виде попасть не должно. Лучше пусто:
    DaData или оператор заполнят именительный.
    """
    result = extract_requisites(
        "в лице Генерального директора Иванова Ивана Ивановича"
    )
    assert result.get("director_name") == ""


# ── Текст из Excel и вёрстка подпись/значение ───────────────

def test_excel_like_labels_and_tabs():
    text = (
        "Полное наименование\tООО «Склад-Сервис»\n"
        f"ИНН\t{INN_ORG}\n"
        "КПП\t770701001\n"
        "Юридический адрес\t109316, г. Москва, Волгоградский пр-т, д. 42\n"
        "Телефон\t+7 (495) 111-22-33\n"
        "E-mail\twarehouse@example.ru\n"
    )
    result = extract_requisites(text)
    assert result.get("full_name") == "ООО «Склад-Сервис»"
    assert result.get("inn") == INN_ORG
    assert result.get("kpp") == "770701001"
    assert result.get("legal_address").startswith("109316")
    assert result.get("phone") == "+7 (495) 111-22-33"


def test_address_on_next_line_after_label():
    text = f"Юридический адрес:\nг. Казань, ул. Баумана, д. 1\nИНН {INN_ORG}"
    result = extract_requisites(text)
    assert result.get("legal_address") == "г. Казань, ул. Баумана, д. 1"


def test_composite_accounts_without_labels():
    """Счета без подписей различаются по префиксу: 301 — корреспондентский."""
    text = f"БИК {BIC}\n{RS}\n{KS}\n"
    result = extract_requisites(text)
    assert result.get("bank_account") == RS
    assert result.get("correspondent_account") == KS


def test_bad_account_key_is_flagged_but_kept():
    """Ошибка в цифре счёта — замечание, а не потеря номера."""
    text = f"БИК {BIC}\nР/с 40702810000000000008"
    result = extract_requisites(text)
    assert result.get("bank_account") == "40702810000000000008"
    assert any("контрольного ключа" in note for note in result.notes)


# ── Пустые и странные входы ─────────────────────────────────

@pytest.mark.parametrize("text", ["", "   \n\t\n", None])
def test_empty_text_gives_notes_and_no_fields(text):
    result = extract_requisites(text)
    assert isinstance(result, ExtractedRequisites)
    assert result.fields == {}
    assert result.notes


def test_russian_phone_with_nbsp_is_recognised():
    text = "Телефон:\u00a0+7\u00a0(495)\u00a0987-65-43"
    assert extract_requisites(text).get("phone") == "+7 (495) 987-65-43"


def test_bool_of_result():
    assert not extract_requisites("")
    assert extract_requisites(f"ИНН {INN_ORG}")
