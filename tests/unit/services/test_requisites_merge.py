# -*- coding: utf-8 -*-
"""
Слияние источников реквизитов: кто главнее по какому полю.

Правила (см. services/requisites/merge.py): ЕГРЮЛ — наименование, КПП,
ОГРН, адрес, руководитель; файл — контакты и расчётный счёт; банк по
БИК — название банка и корр. счёт. Здесь проверяется каждое правило и
то, что противоречие ИНН не проходит молча.
"""

import pytest

from services.requisites.merge import (
    SOURCE_BANK,
    SOURCE_EGRUL,
    SOURCE_FILE,
    MergedRequisites,
    merge_requisites,
)

FILE_FIELDS = {
    "full_name": "ООО «Транс-Логистик»",
    "inn": "7707654321",
    "kpp": "770701001",
    "legal_address": "127015, г. Москва, ул. Большая Новодмитровская, д. 36",
    "phone": "+7 (495) 987-65-43",
    "email": "info@trans-logistik.ru",
    "bik": "044525225",
    "bank_account": "40702810000000000007",
}

EGRUL = {
    "full_name": "ООО «ТРАНС-ЛОГИСТИК»",
    "short_name": "ООО «ТРАНС-ЛОГИСТИК»",
    "inn": "7707654321",
    "kpp": "770701001",
    "ogrn": "1027700132195",
    "legal_address": "127015, г Москва, ул Большая Новодмитровская, д 36 стр 2",
    "director_name": "Иванов Иван Иванович",
    "director_position": "Генеральный директор",
    "status": "ACTIVE",
    "phone": "",
    "email": "",
}

BANK = {
    "bic": "044525225",
    "bank_name": "ПАО СБЕРБАНК",
    "correspondent_account": "30101810400000000225",
    "state": "ACTIVE",
}


def test_egrul_wins_for_registry_fields():
    merged = merge_requisites(FILE_FIELDS, EGRUL, BANK)

    assert merged.fields["full_name"] == "ООО «ТРАНС-ЛОГИСТИК»"
    assert merged.fields["ogrn"] == "1027700132195"
    assert merged.fields["director_name"] == "Иванов Иван Иванович"
    assert merged.sources["full_name"] == SOURCE_EGRUL
    assert merged.sources["ogrn"] == SOURCE_EGRUL


def test_file_wins_for_contacts_and_account():
    merged = merge_requisites(FILE_FIELDS, EGRUL, BANK)

    assert merged.fields["phone"] == "+7 (495) 987-65-43"
    assert merged.fields["email"] == "info@trans-logistik.ru"
    assert merged.fields["bank_account"] == "40702810000000000007"
    assert merged.sources["phone"] == SOURCE_FILE


def test_bank_wins_for_bank_name_and_correspondent():
    merged = merge_requisites(FILE_FIELDS, EGRUL, BANK)

    assert merged.fields["bank_name"] == "ПАО СБЕРБАНК"
    assert merged.fields["correspondent_account"] == "30101810400000000225"
    assert merged.sources["bank_name"] == SOURCE_BANK
    assert merged.sources["correspondent_account"] == SOURCE_BANK


def test_without_dadata_only_file_fields_remain():
    merged = merge_requisites(FILE_FIELDS)

    assert merged.fields["full_name"] == "ООО «Транс-Логистик»"
    assert merged.sources["full_name"] == SOURCE_FILE
    assert "ogrn" not in merged.fields
    assert merged.fields["bik"] == "044525225"


def test_inn_mismatch_is_flagged_and_file_inn_kept():
    egrul = dict(EGRUL, inn="7707083893")
    merged = merge_requisites(FILE_FIELDS, egrul)

    assert merged.fields["inn"] == "7707654321"
    assert any("ИНН в файле не совпадает" in note for note in merged.notes)


def test_egrul_inn_used_when_file_has_none():
    file_fields = {k: v for k, v in FILE_FIELDS.items() if k != "inn"}
    merged = merge_requisites(file_fields, EGRUL)

    assert merged.fields["inn"] == "7707654321"
    assert merged.sources["inn"] == SOURCE_EGRUL


def test_liquidated_organisation_warns():
    egrul = dict(EGRUL, status="LIQUIDATED")
    merged = merge_requisites(FILE_FIELDS, egrul)

    assert any("Ликвидирована" in note for note in merged.notes)


def test_liquidated_bank_warns():
    bank = dict(BANK, state="LIQUIDATED")
    merged = merge_requisites(FILE_FIELDS, EGRUL, bank)

    assert any("Ликвидирован" in note for note in merged.notes)


def test_egrul_contacts_used_when_file_has_none():
    file_fields = {
        key: value for key, value in FILE_FIELDS.items()
        if key not in ("phone", "email")
    }
    egrul = dict(EGRUL, phone="+7 (495) 111-22-33", email="egrul@example.ru")
    merged = merge_requisites(file_fields, egrul)

    assert merged.fields["phone"] == "+7 (495) 111-22-33"
    assert merged.sources["phone"] == SOURCE_EGRUL


def test_digits_are_cleaned_for_numeric_fields():
    file_fields = {
        "bik": "БИК 044525225",
        "bank_account": "Р/с 40702810000000000007",
        "inn": "ИНН 7707654321",
    }
    merged = merge_requisites(file_fields)

    assert merged.fields["bik"] == "044525225"
    assert merged.fields["bank_account"] == "40702810000000000007"
    assert merged.fields["inn"] == "7707654321"


def test_empty_sources_give_empty_result():
    merged = merge_requisites({}, None, None)

    assert isinstance(merged, MergedRequisites)
    assert merged.fields == {}
    assert merged.notes == []


def test_source_title_for_dialog():
    merged = merge_requisites(FILE_FIELDS, EGRUL, BANK)

    assert merged.source_title("phone") == "из файла"
    assert merged.source_title("ogrn") == "из ЕГРЮЛ"
    assert merged.source_title("bank_name") == "из банка"
    assert merged.source_title("нет_такого_поля") == ""


def test_bik_falls_back_to_bank_when_file_has_none():
    file_fields = {"inn": "7707654321"}
    bank = dict(BANK)
    merged = merge_requisites(file_fields, EGRUL, bank)

    assert merged.fields["bik"] == "044525225"
    assert merged.sources["bik"] == SOURCE_BANK


def test_actual_address_from_file_is_kept():
    file_fields = dict(FILE_FIELDS, actual_address="109316, г. Москва, пр-т")
    merged = merge_requisites(file_fields, EGRUL)

    assert merged.fields["actual_address"] == "109316, г. Москва, пр-т"
    assert merged.sources["actual_address"] == SOURCE_FILE
