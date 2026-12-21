#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты таблиц групп полей договора перевозки (PLAN-A, шаги S2.2–S2.3).

Проверяется `core/contracts/perevozka/fields.py` и его использование
генератором:
  * 7 групп — кортежи пар (ключ, функция), все функции вызываются;
  * каждая группа и ветки её функций (ООО/ИП, НДС, маршрут, машины, цена);
  * `PerevozkaGenerator._build_replacements_map` собирает карту по таблицам
    и совпадает с эталонными картами, снятыми со СТАРОГО метода до S2.3
    (SHA-256 47 наборов — `_PRE_S23_SHA256`, `_artifacts/s23_old_maps.json`);
  * логи, побочные эффекты (нормализация дат) и типы значений сохранены;
  * вычисления чистые: вход не мутируется, Qt/БД/генератор не импортируются.

Данные синтетические, ПДн нет. Golden-файлы только читаются.
"""

from __future__ import annotations

import ast
import copy
import hashlib
import inspect
import json
import logging
from dataclasses import FrozenInstanceError
from datetime import datetime
from pathlib import Path

import pytest

from core.contract_data import ContractData
from core.contract_generator import ContractGenerator
from core.contracts.perevozka import fields
from tools.make_golden import SCENARIOS, base_payload, gap_payload

#: Фиксированный «сейчас» для проверок запасного года (не зависит от календаря).
FIXED_NOW = datetime(2026, 12, 17, 12, 0, 0)

#: SHA-256 канонического JSON карт замен СТАРОГО метода, снятых ДО S2.3
#: (`_artifacts/s23_old_maps.json`): 4 golden + 43 краевых набора. После
#: переписывания метода это настоящий эталон эквивалентности, а не
#: сравнение `fields` с самим собой.
_PRE_S23_SHA256 = {
    "golden_ooo": "919be1598f9fac5caa76859b2cd2721a18daad2e5f030204dbdb86940e30666b",
    "golden_ip_with_vat": "0edb7efcaa18218d26185b481511316dec377eefa96cca4f11c5cfa899d4f51e",
    "golden_ip_without_vat": "6e1fef5cd07b9eb5acf623d19781736dac97538de18082b65e8d9afe78026efa",
    "golden_gap": "b4089dafc9daa90f623ed6eaa4517fab8fef5f8ec1e3229244d9c696b1884e0e",
    "empty_dict": "09521baa279b5da7d4cc5cc5463b1b46052f2750dfddf470095f19fea67a5ddc",
    "contract_only": "09521baa279b5da7d4cc5cc5463b1b46052f2750dfddf470095f19fea67a5ddc",
    "base_ooo": "919be1598f9fac5caa76859b2cd2721a18daad2e5f030204dbdb86940e30666b",
    "fixed_now_irrelevant": "919be1598f9fac5caa76859b2cd2721a18daad2e5f030204dbdb86940e30666b",
    "non_iso_dates": "6969818fd706383941b390e145b7498be7fc45b889596e35156c330b11be27dd",
    "missing_date": "f13340aae6168a18590e8950a035e4c473b5c162daeac079687d6cdd39a4099a",
    "garbage_date": "51229966ac8cbc3350a2e6ecdf9db1d5ef22c79952cef850210d0fabeeefbc87",
    "customer_ip_female": "35a4c45e23ba6369aac7d2c9bfe0ff8741ea2c9c14b1f6173f433162f2f32264",
    "customer_ip_male": "2ee90fc3705e4ab61339512c98ae4ecb282f0e09f9dd99fc41b42b732215eb3f",
    "customer_ip_with_kpp": "bffc27113623db44ad5f553c26ac59430368048e389224a52263934bc5dd6d67",
    "empty_customer_city": "8baa72be69776478dca115657eee2c75b98d836e140f9af831c894febdfbdf32",
    "empty_customer_loading_city": "12bf6d482651b88d01df68333e523f35a8d720315c338e2ee6a2fb4be3dabfa9",
    "carrier_ip_female": "63acc6651dd60d8a645c00214ee5b1f4103ea3615040dbef2972457f1a84f8cb",
    "carrier_ip_male": "2e49b5c670896b4c717bc80281c6a1d72bc6495991eaab300b4407cf35296a80",
    "carrier_ip_fact_mismatch": "3e85d8ac6acae4b4b94e5c791b59ff324ccacd492b204013eaf7bbd0281c3d7b",
    "carrier_type_from_party": "919be1598f9fac5caa76859b2cd2721a18daad2e5f030204dbdb86940e30666b",
    "carrier_type_from_contract_entity": "a39f7e7152783417cada6d9d284dadaf3ce12770fdc16d9d0d6a0929f6525136",
    "ooo_vat_free": "b818b65e21551d9a67bd33bb9be17172e4caee81f8415290db5ef906573f0f08",
    "ooo_rate_0%": "ed9fca888a9bb3c1767d6bd9110b71d315e80b4d2c9f73a5d072c0ac5f94dc7b",
    "ooo_rate_5%": "894a1e028e4aadcbb36b67d704555ad3a666069ec9029d7d62f68deb8cf4455d",
    "ooo_rate_7%": "4161ea0fe8ab17e9e6042e859700c7a90c02b55f74411284a2e7b3f50ca9bb30",
    "only_base_22": "919be1598f9fac5caa76859b2cd2721a18daad2e5f030204dbdb86940e30666b",
    "invalid_total": "919be1598f9fac5caa76859b2cd2721a18daad2e5f030204dbdb86940e30666b",
    "empty_total": "919be1598f9fac5caa76859b2cd2721a18daad2e5f030204dbdb86940e30666b",
    "custom_vat_rate_num": "2b023d70faf4fbdd27029f503d5b81e5af0a001ba446767ff890781bdf5914ae",
    "invalid_vat_rate_num": "919be1598f9fac5caa76859b2cd2721a18daad2e5f030204dbdb86940e30666b",
    "prepayment_66000": "19c717b904f3266a499a8b9964091d25d20302900395801bb50d3c51b497d9f4",
    "prepayment_too_big": "919be1598f9fac5caa76859b2cd2721a18daad2e5f030204dbdb86940e30666b",
    "payment_days_45": "d8ac5aaf9f82545a56a6ba17ed967a3e3091a65cda5a1a96a7651b82a8c8e39e",
    "payment_days_none": "3982f3dd36482dcf24b9367d929ea982c6cb44d5d519bb43424189a4cb25f57a",
    "legacy_route": "c9b4ea8fbbb35275ea4c03df918069862a659702576cf0db2e52c02213ec1e21",
    "no_points": "881594162d9cf7742002e21f2f1d3f7dfe470974150960dc798f6db178bd801c",
    "thirteen_cars": "8e31d45563a5866657ea6a18388ff0d3e65ca7caffa693a6c7ae6bbf3a6898d1",
    "mixed_vehicle_types": "b4089dafc9daa90f623ed6eaa4517fab8fef5f8ec1e3229244d9c696b1884e0e",
    "no_vehicles_gap": "6dbb1731ea4e97c79150f8e669c99a12a92cfebde300466666264c501e5e8da8",
    "whitespace": "0bc717f06a648108eccf0ebb4671369e3e29b6deff7dacef31fa1d25df76787b",
    "zero_filled": "aed85231e78e3315829e3a246219bd442287a280d8bdf6160b53259804207693",
    "digits_zero_dot": "8993da3e21403520c8ceab09f661549d2a608bfd24d453b4aff1bfc0d70f39ac",
    "names_prefix": "cb5cc7164e3c6721bc7f404b3a2d6fe97d88dafb8caf56a3e7322f336c98b27f",
    "female_directors": "9bef19374d9e231c7de1dc83ae1599bd3f6805228acb9e952f763a8328e106c0",
    "sparse": "09521baa279b5da7d4cc5cc5463b1b46052f2750dfddf470095f19fea67a5ddc",
    "nested_trailer_format": "919be1598f9fac5caa76859b2cd2721a18daad2e5f030204dbdb86940e30666b",
    "free_mismatched_totals": "e293ee793e94d338cd527b9bc9b586146a8e3cba3fbada3828b5e08d65c8b1d4",
}

#: Корень проекта — по маркеру pytest.ini (не по числу parents).
PROJECT_ROOT = next(
    path for path in Path(__file__).resolve().parents
    if (path / "pytest.ini").is_file()
)

IP_CUSTOMER_FEMALE = {
    "full_name": "Индивидуальный предприниматель Смирнова Елена Владимировна",
    "short_name": "ИП Смирнова Е.В.",
    "inn": "770123456789", "kpp": "", "ogrn": "315770000000012",
    "legal_address": "г. Волгоград", "actual_address": "",
    "bank_account": "40702810123456789012", "bik": "044525225",
    "correspondent_account": "30101810400000000225", "bank_name": "ПАО Сбербанк",
    "director_name": "", "director_position": "Генеральный директор",
    "phone": "", "email": "ip@example.ru",
}

IP_CUSTOMER_MALE = dict(
    IP_CUSTOMER_FEMALE,
    full_name="Индивидуальный предприниматель Смирнов Сергей Сергеевич",
)

IP_CARRIER_FEMALE = {
    "full_name": "Индивидуальный предприниматель Смирнова Елена Владимировна",
    "short_name": "ИП Смирнова Е.В.",
    "entity_type": "ИП",
    "inn": "770123456789", "kpp": "", "ogrn": "315770000000012",
    "legal_address": "г. Волгоград", "actual_address": "",
    "bank_account": "40702810123456789012", "bik": "044525225",
    "correspondent_account": "30101810400000000225", "bank_name": "ПАО Сбербанк",
    "director_name": "", "director_position": "Генеральный директор",
    "phone": "+7 (999) 000-00-00", "email": "ip@example.ru",
}

IP_CARRIER_MALE = dict(
    IP_CARRIER_FEMALE,
    full_name="Индивидуальный предприниматель Смирнов Сергей Сергеевич",
)

#: Ветеринарно-нейтральный набор: все поля заполнены, ветка ООО (с НДС), 22%.
def _payload() -> dict:
    # base_payload() переиспользует модульные DRIVER/TRACTOR/TRAILER — копия,
    # чтобы правки одного теста не протекали в следующие.
    return copy.deepcopy(base_payload("ООО (с НДС)", "22%", 22))


def _gap() -> dict:
    return copy.deepcopy(gap_payload())


@pytest.fixture(scope="module")
def generator(templates_dir) -> ContractGenerator:
    return ContractGenerator(templates_dir=str(templates_dir))


def _ctx(payload):
    return fields.build_context(payload, now=FIXED_NOW)


def _group(table, payload):
    return fields.evaluate_table(table, _ctx(payload))


# ─────────────────────────────────────────────────────────────
# 1. Структура: 7 групп, пары (ключ, функция), все функции вызываются
# ─────────────────────────────────────────────────────────────


def test_field_groups_are_seven_and_named():
    """Семь групп в порядке плана: договор → … → цена."""
    assert fields.GROUP_TITLES == (
        "договор", "перевозчик", "заказчик", "водитель",
        "машины", "маршрут", "цена",
    )
    assert len(fields.FIELD_GROUPS) == 7


def test_every_group_is_tuple_of_key_function_pairs():
    """Каждая группа — непустой кортеж пар (str, callable)."""
    for title, table in zip(fields.GROUP_TITLES, fields.FIELD_GROUPS):
        assert isinstance(table, tuple), title
        assert table, title
        for entry in table:
            assert isinstance(entry, tuple) and len(entry) == 2, title
            key, function = entry
            assert isinstance(key, str) and key, title
            assert callable(function), title


def test_group_sizes_are_fixed():
    """Размер групп зафиксирован: 5 + 38 + 36 + 21 + 14 + 17 + 26."""
    assert [len(table) for table in fields.FIELD_GROUPS] == [
        5, 38, 36, 21, 14, 17, 26,
    ]


def test_static_keys_are_unique_across_groups():
    """Статические ключи не дублируются (у машин есть словарь `cars`)."""
    keys = [
        key for table in fields.FIELD_GROUPS for key, _ in table
        if key != "cars"
    ]
    assert len(keys) == len(set(keys)) == 156


def test_every_table_entry_is_callable_on_reference_context():
    """Каждая функция хотя бы раз вызывается на полном контексте."""
    ctx = _ctx(_payload())
    for table in fields.FIELD_GROUPS:
        for key, function in table:
            value = function(ctx)
            if key == "cars":
                assert isinstance(value, dict)
                assert value and all(k.startswith("car_") for k in value)
            else:
                assert not isinstance(value, dict), key


def test_constants_match_generator():
    """Константы таблиц совпадают с константами класса генератора."""
    assert fields.NON_CARGO_VEHICLE_TYPES == (
        ContractGenerator.NON_CARGO_VEHICLE_TYPES
    )
    assert fields.TEMPLATE_VEHICLE_ROWS == ContractGenerator.TEMPLATE_VEHICLE_ROWS
    assert fields.LOADING_TABLE_PLACEHOLDER == (
        ContractGenerator.LOADING_TABLE_PLACEHOLDER
    )
    assert fields.UNLOADING_TABLE_PLACEHOLDER == (
        ContractGenerator.UNLOADING_TABLE_PLACEHOLDER
    )
    assert fields.MULTILINE_PLACEHOLDERS == (
        ContractGenerator.MULTILINE_PLACEHOLDERS
    )


# ─────────────────────────────────────────────────────────────
# 2. Группа «Договор»
# ─────────────────────────────────────────────────────────────


def test_contract_fields_baseline():
    assert _group(fields.CONTRACT_FIELDS, _payload()) == {
        "contract_number": "23092026-74",
        "contract_date": "23",
        "contract_month": "сентября",
        "contract_year": "2026",
        "city": "Москва",
    }


@pytest.mark.parametrize("raw_date, day, month, year", [
    ("2026-09-23", "23", "сентября", "2026"),
    ("2026-01-05", "05", "января", "2026"),
    ("2026-12-31", "31", "декабря", "2026"),
    ("24.09.2026", "24", "сентября", "2026"),
    ("2026.09.24", "24", "сентября", "2026"),
])
def test_contract_dates_normalized_and_split(raw_date, day, month, year):
    """Дата в любом формате core.dates → день, месяц и год договора."""
    payload = _payload()
    payload["contract"]["date"] = raw_date
    values = _group(fields.CONTRACT_FIELDS, payload)
    assert (values["contract_date"], values["contract_month"],
            values["contract_year"]) == (day, month, year)


@pytest.mark.parametrize("raw_date", ["", "мусор", "2026-13-40"])
def test_contract_year_falls_back_to_now(raw_date):
    """Нет/неразбираемая дата — текущий год (в тесте — переданный now)."""
    payload = _payload()
    payload["contract"]["date"] = raw_date
    ctx = fields.build_context(payload, now=datetime(2031, 1, 2))
    assert ctx.current_year == "2031"
    assert fields.evaluate_table(fields.CONTRACT_FIELDS, ctx)["contract_year"] == "2031"


def test_contract_year_does_not_depend_on_now_when_date_exists():
    payload = _payload()
    early = fields.build_context(payload, now=datetime(2031, 1, 2))
    late = fields.build_context(payload, now=datetime(2035, 1, 2))
    assert early.current_year == late.current_year == "2026"


@pytest.mark.parametrize("customer, expected_city", [
    ({"full_name": "ООО «Заказчик»"}, "Москва"),
    ({"full_name": "Индивидуальный предприниматель Смирнова Е.В."},
     "Ростов-на-Дону"),
    ({"entity_type": "ИП", "full_name": "ООО «Заказчик»"}, "Ростов-на-Дону"),
    # is_ip_party (город) при entity_type=ООО смотрит на тип, а не на имя.
    ({"entity_type": "ООО",
      "full_name": "Индивидуальный предприниматель Иванов И.И."}, "Москва"),
])
def test_city_depends_on_customer_legal_form(customer, expected_city):
    """Город составления фиксирован формой заказчика (ООО/ИП)."""
    payload = _payload()
    payload["customer"] = customer
    assert _group(fields.CONTRACT_FIELDS, payload)["city"] == expected_city


@pytest.mark.parametrize("setup, expected_city", [
    ({"city": "Калуга"}, "Калуга"),
    ({"loading": "г. Воронеж, ул. Остужева 52Б"}, "Воронеж"),
    ({"carrier_address": "г. Казань, ул. Тестовая"}, "Казань"),
    ({}, "Москва"),
])
def test_city_without_customer_uses_legacy_chain(setup, expected_city):
    """Пустой заказчик — прежняя цепочка resolved_city()."""
    payload = _payload()
    payload["customer"] = {}
    if "city" in setup:
        payload["city"] = setup["city"]
    if "loading" in setup:
        payload["loadings"][0]["address"] = setup["loading"]
    if "carrier_address" in setup:
        payload["loadings"] = []
        payload["carrier"]["legal_address"] = setup["carrier_address"]
    if not setup:
        payload["loadings"] = []
        payload["carrier"]["legal_address"] = ""
    assert _group(fields.CONTRACT_FIELDS, payload)["city"] == expected_city


def test_contract_number_missing_is_empty():
    assert _group(fields.CONTRACT_FIELDS, {"contract": {}})["contract_number"] == ""


# ─────────────────────────────────────────────────────────────
# 3. Группа «Перевозчик»
# ─────────────────────────────────────────────────────────────


def test_carrier_ooo_baseline():
    values = _group(fields.CARRIER_FIELDS, _payload())
    assert values["is_carrier_ip"] is False
    assert values["carrier_legal_form"] == "Общество с ограниченной ответственностью"
    assert values["carrier_pronoun"] == "именуемое"
    assert values["carrier_acting"] == "действующего"
    assert values["carrier_acting_genitive"] == "действующего"
    assert values["carrier_basis"] == "Устава"
    assert values["carrier_full_name"] == "ООО «Ромашка»"
    assert values["carrier_name"] == "ООО «Ромашка»"
    assert values["carrier_legal_form_prefix"] == ""
    assert values["carrier_name_in_parens"] == ""
    assert values["carrier_director"] == "Петров Пётр Петрович"
    assert values["carrier_director_position"] == "Генерального директора"
    assert values["carrier_director_position_short"] == "Генеральный директор"
    assert values["carrier_director_position_genitive"] == "Генерального директора"
    assert values["carrier_director_genitive"] == "Петрова Пётра Петровича"
    assert values["carrier_ogrn_label"] == "ОГРН"
    assert values["carrier_ogrn"] == "1027700132195"
    assert values["carrier_inn"] == "7701234567"
    assert values["carrier_kpp"] == "770101001"
    assert values["carrier_kpp_line"] == "КПП 770101001"
    assert values["carrier_address"] == "г. Москва, ул. Тестовая, д. 1"
    assert values["carrier_bank"] == "ПАО Сбербанк"


def test_carrier_ooo_optional_flags_baseline():
    values = _group(fields.CARRIER_FIELDS, _payload())
    for key in ("has_carrier_kpp", "has_carrier_actual_address",
                "has_carrier_email", "has_carrier_phone",
                "has_carrier_account", "has_carrier_bik",
                "has_carrier_corr_account", "has_carrier_bank"):
        assert values[key] is True, key
    assert values["has_carrier_license_number"] is False
    assert values["has_carrier_license_date"] is False


def test_carrier_ip_female_branch():
    payload = _payload()
    payload["carrier"] = dict(IP_CARRIER_FEMALE)
    payload["contract"]["carrier_type"] = "ИП с НДС"
    values = _group(fields.CARRIER_FIELDS, payload)

    assert values["is_carrier_ip"] is True
    assert values["carrier_legal_form"] == "Индивидуальный предприниматель"
    assert values["carrier_legal_form_prefix"] == ""
    assert values["carrier_full_name"] == "Смирнова Елена Владимировна"
    assert values["carrier_name"] == "ИП Смирнова Е.В."
    assert values["carrier_name_in_parens"] == " (Смирнова Е.В.)"
    assert values["carrier_pronoun"] == "именуемая"
    assert values["carrier_acting"] == "действующая"
    assert values["carrier_acting_genitive"] == "действующей"
    assert values["carrier_basis"] == "свидетельства о государственной регистрации"
    assert values["carrier_director"] == "Смирнова Елена Владимировна"
    assert values["carrier_director_position"] == "Индивидуального предпринимателя"
    assert values["carrier_director_position_short"] == "Индивидуальный предприниматель"
    assert values["carrier_director_position_genitive"] == (
        "Индивидуального предпринимателя"
    )
    assert values["carrier_director_genitive"] == "Смирнова Елена Владимировна"
    assert values["carrier_ogrn_label"] == "ОГРНИП"
    assert values["carrier_kpp"] == ""
    assert values["carrier_kpp_line"] == ""
    assert values["has_carrier_kpp"] is False


def test_carrier_ip_male_branch():
    payload = _payload()
    payload["carrier"] = dict(IP_CARRIER_MALE)
    payload["contract"]["carrier_type"] = "ИП с НДС"
    values = _group(fields.CARRIER_FIELDS, payload)

    assert values["carrier_pronoun"] == "именуемый"
    assert values["carrier_acting"] == "действующий"
    assert values["carrier_acting_genitive"] == "действующего"
    assert values["carrier_full_name"] == "Смирнов Сергей Сергеевич"
    assert values["carrier_director"] == "Смирнов Сергей Сергеевич"


@pytest.mark.parametrize("ui_type, full_name, expected_type", [
    ("ООО (с НДС)", "Индивидуальный предприниматель Пестряев А.Н.",
     "ИП с НДС"),
    ("ООО (без НДС)", "Индивидуальный предприниматель Пестряев А.Н.",
     "ИП без НДС"),
    ("ООО (с НДС)", "ИП Пестряев А.Н.", "ИП с НДС"),
])
def test_carrier_ip_fact_overrides_stale_ooo_switch(
        ui_type, full_name, expected_type):
    """ИП в данных при устаревшем переключателе «ООО» печатается как ИП."""
    payload = _payload()
    payload["contract"]["carrier_type"] = ui_type
    payload["carrier"].update(
        full_name=full_name, entity_type="ИП", director_name="",
    )
    ctx = _ctx(payload)
    values = fields.evaluate_table(fields.CARRIER_FIELDS, ctx)

    assert ctx.carrier_facts.type_ui == expected_type
    assert values["is_carrier_ip"] is True
    assert values["carrier_ogrn_label"] == "ОГРНИП"
    assert values["carrier_legal_form"] == "Индивидуальный предприниматель"


@pytest.mark.parametrize("contract_extra, carrier_extra, expected_type", [
    ({}, {"entity_type": "ООО"}, "ООО (с НДС)"),
    ({"vat_rate": "Без НДС"}, {"entity_type": "ООО"}, "ООО (без НДС)"),
    ({"vat_rate": "22%"}, {"entity_type": "ИП"}, "ИП с НДС"),
    ({"entity_type": "ИП", "vat_rate": "Без НДС"}, {}, "ИП без НДС"),
    ({}, {}, "ООО (с НДС)"),
])
def test_carrier_type_deduced_from_entity_type_and_vat(
        contract_extra, carrier_extra, expected_type):
    """Нет carrier_type — вид выводится из entity_type и ставки НДС."""
    payload = _payload()
    del payload["contract"]["carrier_type"]
    payload["contract"].update(contract_extra)
    payload["carrier"].update(carrier_extra)
    if payload["carrier"].get("entity_type") != "ИП":
        payload["carrier"]["full_name"] = "ООО «Ромашка»"
    ctx = _ctx(payload)
    assert ctx.carrier_facts.type_ui == expected_type


def test_carrier_requisites_are_digits_only():
    payload = _payload()
    payload["carrier"].update(
        inn="ИНН 7701 234 567",
        kpp="77-01-01-001",
        ogrn="ОГРН 1027700132195",
        bank_account="р/с 40702810000000000001",
        bik="БИК 044525225",
        correspondent_account="30101 810 4000 0000 0225",
    )
    values = _group(fields.CARRIER_FIELDS, payload)
    assert values["carrier_inn"] == "7701234567"
    assert values["carrier_kpp"] == "770101001"
    assert values["carrier_ogrn"] == "1027700132195"
    assert values["carrier_account"] == "40702810000000000001"
    assert values["carrier_bik"] == "044525225"
    assert values["carrier_corr_account"] == "30101810400000000225"
    assert values["has_carrier_account"] is True


@pytest.mark.parametrize("raw, expected", [
    ("Индивидуальный предприниматель Смирнов Сергей Сергеевич",
     "Смирнов Сергей Сергеевич"),
    ("ИП Смирнов С.С.", "Смирнов С.С."),
    ("ООО «Ромашка»", "«Ромашка»"),
    ("Смирнов Сергей Сергеевич", "Смирнов Сергей Сергеевич"),
    ("", ""),
])
def test_clean_ip_name_variants(raw, expected):
    assert fields._clean_ip_name(raw) == expected


def test_carrier_optional_fields_empty_flags_are_false():
    payload = _payload()
    payload["carrier"].update(
        kpp="", actual_address="", email="", phone="",
        license_number="", license_date="",
        bank_account="", bik="", correspondent_account="", bank_name="",
    )
    values = _group(fields.CARRIER_FIELDS, payload)
    for key in ("has_carrier_kpp", "has_carrier_actual_address",
                "has_carrier_email", "has_carrier_phone",
                "has_carrier_license_number", "has_carrier_license_date",
                "has_carrier_account", "has_carrier_bik",
                "has_carrier_corr_account", "has_carrier_bank"):
        assert values[key] is False, key


def test_carrier_zeros_are_not_filled():
    """«0»/«0.0» — пусто для флагов; KPP-строка при этом исторически «КПП 0»."""
    payload = _payload()
    payload["carrier"].update(
        kpp="0", actual_address="0", license_number="0.0",
    )
    values = _group(fields.CARRIER_FIELDS, payload)
    assert values["has_carrier_kpp"] is False
    assert values["has_carrier_actual_address"] is False
    assert values["has_carrier_license_number"] is False
    # Старый генератор печатал «КПП 0»: проверка truthiness строки, не _filled.
    assert values["carrier_kpp"] == "0"
    assert values["carrier_kpp_line"] == "КПП 0"


@pytest.mark.parametrize("full_name, legal_form, expected", [
    ("ООО «Ромашка»", "Общество с ограниченной ответственностью", ""),
    ("Общество с ограниченной ответственностью «Ромашка»",
     "Общество с ограниченной ответственностью", ""),
    ("Ромашка", "Общество с ограниченной ответственностью",
     "Общество с ограниченной ответственностью "),
    ("Смирнов", "Индивидуальный предприниматель", ""),
    ("", "Общество с ограниченной ответственностью",
     "Общество с ограниченной ответственностью "),
    ("ООО «Ромашка»", "", ""),
])
def test_legal_form_prefix_variants(full_name, legal_form, expected):
    assert fields._legal_form_prefix(legal_form, full_name) == expected


def test_carrier_legal_form_prefix_softened_full_name():
    """Наименование без приставки получает «Общество с ограниченной… »."""
    payload = _payload()
    payload["carrier"]["full_name"] = "Ромашка"
    payload["carrier"]["short_name"] = "ООО «Ромашка»"
    values = _group(fields.CARRIER_FIELDS, payload)
    assert values["carrier_full_name"] == "Ромашка"
    assert values["carrier_legal_form_prefix"] == (
        "Общество с ограниченной ответственностью "
    )
    assert values["carrier_name_in_parens"] == " (ООО «Ромашка»)"


def test_carrier_name_in_parens_hidden_when_equal():
    values = _group(fields.CARRIER_FIELDS, _payload())
    assert values["carrier_name_in_parens"] == ""


def test_carrier_director_defaults():
    """Пустые должность и основание — «Директор» и «Устава»."""
    payload = _payload()
    payload["carrier"].update(director_position="", basis="",
                              director_name="Иванов Иван Иванович")
    values = _group(fields.CARRIER_FIELDS, payload)
    assert values["carrier_director"] == "Иванов Иван Иванович"
    assert values["carrier_director_position"] == "Директора"
    assert values["carrier_director_position_short"] == "Директор"
    assert values["carrier_director_position_genitive"] == "Директора"
    assert values["carrier_basis"] == "Устава"


def test_carrier_custom_basis_preserved():
    payload = _payload()
    payload["carrier"]["basis"] = "доверенности № 5 от 01.01.2026"
    values = _group(fields.CARRIER_FIELDS, payload)
    assert values["carrier_basis"] == "доверенности № 5 от 01.01.2026"


def test_carrier_acting_genitive_follows_signer_gender():
    """У ООО «действующего» — по полу подписанта, а не организации."""
    payload = _payload()
    payload["carrier"]["director_name"] = "Петрова Анна Ивановна"
    values = _group(fields.CARRIER_FIELDS, payload)
    assert values["carrier_acting"] == "действующего"
    assert values["carrier_acting_genitive"] == "действующей"
    assert values["carrier_director_genitive"] == "Петровой Анны Ивановны"


def test_carrier_empty_defaults():
    """Пустой перевозчик не падает: форма ООО, должность по умолчанию."""
    payload = _payload()
    payload["carrier"] = {}
    del payload["contract"]["carrier_type"]
    values = _group(fields.CARRIER_FIELDS, payload)
    assert values["is_carrier_ip"] is False
    assert values["carrier_full_name"] == ""
    assert values["carrier_legal_form"] == "Общество с ограниченной ответственностью"
    assert values["carrier_legal_form_prefix"] == (
        "Общество с ограниченной ответственностью "
    )
    assert values["carrier_director"] == ""
    assert values["carrier_director_position"] == "Директора"
    assert values["carrier_director_position_short"] == "Директор"
    assert values["carrier_kpp"] == ""


# ─────────────────────────────────────────────────────────────
# 4. Группа «Заказчик»
# ─────────────────────────────────────────────────────────────


def test_customer_ooo_baseline():
    values = _group(fields.CUSTOMER_FIELDS, _payload())
    assert values["is_client_ip"] is False
    assert values["client_legal_form_prefix"] == ""
    assert values["client_full_name"] == "ООО «Заказчик»"
    assert values["client_name"] == "ООО «Заказчик»"
    assert values["client_name_in_parens"] == ""
    assert values["client_ogrn_label"] == "ОГРН"
    assert values["client_legal_form"] == "Общество с ограниченной ответственностью"
    assert values["client_pronoun"] == "именуемое"
    assert values["client_acting"] == "действующее"
    assert values["client_acting_genitive"] == "действующего"
    assert values["client_director_position_short"] == "Генеральный директор"
    assert values["client_director"] == "Петров Пётр Петрович"
    assert values["client_director_short"] == "П.П. Петров"
    assert values["client_basis"] == "Устава"
    assert values["client_director_position_genitive"] == "Генерального директора"
    assert values["client_director_genitive"] == "Петрова Пётра Петровича"
    assert values["client_inn"] == "7701234567"
    assert values["client_kpp"] == "770101001"
    assert values["client_kpp_line"] == "КПП 770101001"
    assert values["client_ogrn"] == "1027700132195"
    assert values["client_address"] == "г. Москва, ул. Тестовая, д. 1"
    assert values["client_director_position"] == "Генеральный директор"
    assert values["client_phone"] == "+7 (495) 123-45-67"
    assert values["client_email"] == "info@example.ru"


def test_customer_ooo_optional_flags_baseline():
    values = _group(fields.CUSTOMER_FIELDS, _payload())
    for key in ("has_client_kpp", "has_client_actual_address",
                "has_client_phone", "has_client_email",
                "has_client_account", "has_client_bik",
                "has_client_corr_account", "has_client_bank"):
        assert values[key] is True, key


def test_customer_ooo_female_director():
    payload = _payload()
    payload["customer"]["director_name"] = "Смирнова Ольга Петровна"
    values = _group(fields.CUSTOMER_FIELDS, payload)
    assert values["client_acting_genitive"] == "действующей"
    assert values["client_director_short"] == "О.П. Смирнова"
    assert values["client_director_genitive"] == "Смирновой Ольги Петровны"


@pytest.mark.parametrize("customer, expected_pronoun, expected_acting, expected_genitive", [
    (IP_CUSTOMER_FEMALE, "именуемая", "действующая", "действующей"),
    (IP_CUSTOMER_MALE, "именуемый", "действующий", "действующего"),
])
def test_customer_ip_branch(customer, expected_pronoun, expected_acting,
                            expected_genitive):
    payload = _payload()
    payload["customer"] = dict(customer)
    values = _group(fields.CUSTOMER_FIELDS, payload)

    assert values["is_client_ip"] is True
    assert values["client_legal_form_prefix"] == ""
    assert values["client_ogrn_label"] == "ОГРНИП"
    assert values["client_legal_form"] == "Индивидуальный предприниматель"
    assert values["client_pronoun"] == expected_pronoun
    assert values["client_acting"] == expected_acting
    assert values["client_acting_genitive"] == expected_genitive
    assert values["client_director_position_short"] == (
        "Индивидуальный предприниматель"
    )
    assert values["client_basis"] == "свидетельства о государственной регистрации"
    assert values["client_director_position_genitive"] == (
        "Индивидуального предпринимателя"
    )
    assert values["client_director"] == customer["full_name"].replace(
        "Индивидуальный предприниматель ", ""
    )
    assert values["client_director_short"] == values["client_director"]
    assert values["client_director_genitive"] == values["client_director"]
    assert values["client_kpp"] == ""
    assert values["client_kpp_line"] == ""
    assert values["has_client_kpp"] is False


def test_customer_ip_female_details():
    payload = _payload()
    payload["customer"] = dict(IP_CUSTOMER_FEMALE)
    values = _group(fields.CUSTOMER_FIELDS, payload)

    assert values["client_full_name"] == "Смирнова Елена Владимировна"
    assert values["client_name"] == "ИП Смирнова Е.В."
    assert values["client_name_in_parens"] == " (Смирнова Е.В.)"
    assert values["client_director"] == "Смирнова Елена Владимировна"
    assert values["client_inn"] == "770123456789"
    assert values["client_ogrn"] == "315770000000012"
    assert values["client_address"] == "г. Волгоград"
    assert values["client_email"] == "ip@example.ru"
    assert values["has_client_phone"] is False
    assert values["has_client_actual_address"] is False
    assert values["has_client_email"] is True
    assert values["has_client_account"] is True
    assert values["has_client_bank"] is True


@pytest.mark.parametrize("marker", [
    {"full_name": "Индивидуальный предприниматель Иванов Иван Иванович"},
    {"entity_type": "ИП", "full_name": "ООО «Заказчик»"},
    {"full_name": "ИП Иванов И.И."},
])
def test_customer_ip_detected_by_name_or_entity(marker):
    payload = _payload()
    payload["customer"] = dict(_payload()["customer"], **marker)
    payload["customer"]["director_position"] = ""
    values = _group(fields.CUSTOMER_FIELDS, payload)
    assert values["is_client_ip"] is True
    assert values["client_ogrn_label"] == "ОГРНИП"


def test_customer_entity_ooo_with_ip_name_still_ip_branch():
    """
    Признак ИП у заказчика смотрит и на приставку в имени: entity_type=ООО
    не отменяет ветку ИП (в отличие от is_ip_party, который решает город).
    """
    payload = _payload()
    payload["customer"]["entity_type"] = "ООО"
    payload["customer"]["full_name"] = (
        "Индивидуальный предприниматель Смирнова Елена Владимировна"
    )
    ctx = _ctx(payload)
    values = fields.evaluate_table(fields.CUSTOMER_FIELDS, ctx)
    assert values["is_client_ip"] is True
    assert values["client_full_name"] == "Смирнова Елена Владимировна"
    assert fields.evaluate_table(fields.CONTRACT_FIELDS, ctx)["city"] == "Москва"


def test_customer_empty_defaults():
    payload = _payload()
    payload["customer"] = {}
    values = _group(fields.CUSTOMER_FIELDS, payload)
    assert values["is_client_ip"] is False
    assert values["client_legal_form_prefix"] == (
        "Общество с ограниченной ответственностью "
    )
    assert values["client_full_name"] == ""
    assert values["client_name"] == ""
    assert values["client_ogrn_label"] == "ОГРН"
    assert values["client_legal_form"] == "Общество с ограниченной ответственностью"
    assert values["client_pronoun"] == "именуемое"
    assert values["client_acting"] == "действующее"
    assert values["client_director_position_short"] == "Генеральный директор"
    assert values["client_director"] == ""
    assert values["client_director_short"] == ""
    assert values["client_basis"] == "Устава"
    assert values["client_director_position_genitive"] == "Генерального директора"
    assert values["client_director_genitive"] == ""
    assert values["client_director_position"] == ""
    for key in ("has_client_kpp", "has_client_actual_address",
                "has_client_phone", "has_client_email",
                "has_client_account", "has_client_bik",
                "has_client_corr_account", "has_client_bank"):
        assert values[key] is False, key


def test_customer_requisites_digits_and_kpp_zero():
    payload = _payload()
    payload["customer"].update(
        inn="ИНН 7707 654 321",
        kpp="0",
        ogrn="ОГРН 1027700132195",
        bank_account="р/с 40702810000000000001",
        bik="БИК 044525225",
        correspondent_account="30101 810 4000 0000 0225",
    )
    values = _group(fields.CUSTOMER_FIELDS, payload)
    assert values["client_inn"] == "7707654321"
    assert values["client_kpp"] == "0"
    # У заказчика KPP-строка проверяет _filled, поэтому «0» — пустая строка.
    assert values["client_kpp_line"] == ""
    assert values["has_client_kpp"] is False
    assert values["client_ogrn"] == "1027700132195"
    assert values["client_account"] == "40702810000000000001"
    assert values["client_bik"] == "044525225"
    assert values["client_corr_account"] == "30101810400000000225"


def test_customer_custom_director_position_raw_key():
    """client_director_position — историческое сырое значение, падежи — из helper'а."""
    payload = _payload()
    payload["customer"]["director_position"] = "Директор"
    values = _group(fields.CUSTOMER_FIELDS, payload)
    assert values["client_director_position"] == "Директор"
    assert values["client_director_position_short"] == "Директор"
    assert values["client_director_position_genitive"] == "Директора"


@pytest.mark.parametrize("full_name, expected", [
    ("Петров Пётр Петрович", "П.П. Петров"),
    ("Петров Пётр", "П. Петров"),
    ("Петров", "Петров"),
    ("", ""),
])
def test_short_fio_variants(full_name, expected):
    assert fields._short_fio(full_name) == expected


# ─────────────────────────────────────────────────────────────
# 5. Группа «Водитель»
# ─────────────────────────────────────────────────────────────


def test_driver_fields_baseline():
    values = _group(fields.DRIVER_FIELDS, _payload())
    assert values == {
        "driver_name": "Иванов Иван Иванович",
        "driver_birth_date": "01.01.1980",
        "driver_birth_place": "г. Москва",
        "driver_passport": "18 22 926830",
        "driver_passport_date": "30.01.2023",
        "driver_passport_issuer": "Отделом УФМС России по г. Москве",
        "driver_passport_issue": "30.01.2023, Отделом УФМС России по г. Москве",
        "driver_document_expiry": "",
        "driver_address": "г. Москва, ул. Тестовая, д. 1",
        "driver_license": "99 36 123456",
        "driver_license_date": "01.01.2020",
        "driver_license_expiry": "01.01.2030",
        "driver_license_categories": "B, C, E",
        "driver_phone": "+7 (999) 123-45-67",
        "has_driver_birth_place": True,
        "has_driver_passport_code": True,
        "has_driver_passport_issue": True,
        "has_driver_document_expiry": False,
        "has_driver_license_categories": True,
        "has_driver_license_expiry": True,
        "has_driver_phone": True,
    }


def test_driver_empty_defaults_and_flags():
    payload = _payload()
    payload["driver"] = {}
    values = _group(fields.DRIVER_FIELDS, payload)
    assert values["driver_name"] == ""
    assert values["driver_birth_date"] == ""
    assert values["driver_passport"] == ""
    assert values["driver_license"] == ""
    for key in ("has_driver_birth_place", "has_driver_passport_code",
                "has_driver_license_categories", "has_driver_license_expiry",
                "has_driver_phone"):
        assert values[key] is False, key


@pytest.mark.parametrize("series, number, expected", [
    ("18 22", "926830", "18 22 926830"),
    ("", "926830", "926830"),
    ("18 22", "", "18 22"),
    ("", "", ""),
])
def test_driver_passport_and_license_glue(series, number, expected):
    payload = _payload()
    payload["driver"]["passport_series"] = series
    payload["driver"]["passport_number"] = number
    payload["driver"]["license_series"] = series
    payload["driver"]["license_number"] = number
    values = _group(fields.DRIVER_FIELDS, payload)
    assert values["driver_passport"] == expected
    assert values["driver_license"] == expected


def test_driver_dates_are_formatted():
    payload = _payload()
    payload["driver"].update(
        birth_date="1990-12-31",
        passport_issue_date="2020-02-03",
        license_issue_date="2011-04-05",
        license_expiry_date="2031-06-07",
    )
    values = _group(fields.DRIVER_FIELDS, payload)
    assert values["driver_birth_date"] == "31.12.1990"
    assert values["driver_passport_date"] == "03.02.2020"
    assert values["driver_license_date"] == "05.04.2011"
    assert values["driver_license_expiry"] == "07.06.2031"


def test_foreign_kazakhstan_id_card_is_printed_with_type_country_and_expiry():
    """Удостоверение личности РК печатается как документ, а не «паспорт РФ»."""
    payload = _payload()
    payload["driver"].update(
        document_type="удостоверение личности",
        document_country="Республики Казахстан",
        passport_series="",
        passport_number="000000000",
        passport_issue_date="2025-01-15",
        passport_issuer="МВД Республики Казахстан",
        passport_code="",
        document_expiry_date="2035-01-15",
    )
    values = _group(fields.DRIVER_FIELDS, payload)

    assert values["driver_passport"] == (
        "удостоверение личности Республики Казахстан № 000000000"
    )
    assert values["driver_passport_issue"] == (
        "15.01.2025, МВД Республики Казахстан"
    )
    assert values["driver_document_expiry"] == "15.01.2035"
    assert values["has_driver_passport_issue"] is True
    assert values["has_driver_document_expiry"] is True


def test_foreign_id_card_without_issue_date_does_not_print_dash_tail():
    """ID-карта без видимой даты/органа выдачи: строки «Выдан» нет."""
    payload = _payload()
    payload["driver"].update(
        document_type="ID-карта",
        document_country="Кыргызской Республики",
        passport_series="",
        passport_number="ID0000001",
        passport_issue_date="",
        passport_issuer="",
        passport_code="",
        document_expiry_date="2031-12-31",
    )
    values = _group(fields.DRIVER_FIELDS, payload)

    assert values["driver_passport"] == (
        "ID-карта Кыргызской Республики № ID0000001"
    )
    assert values["driver_passport_date"] == ""
    assert values["driver_passport_issuer"] == ""
    assert values["driver_passport_issue"] == ""
    assert values["has_driver_passport_issue"] is False
    assert values["driver_document_expiry"] == "31.12.2031"
    assert values["has_driver_document_expiry"] is True


def test_foreign_document_with_series_prints_series_and_number():
    payload = _payload()
    payload["driver"].update(
        document_type="паспорт",
        document_country="Республики Беларусь",
        passport_series="AB",
        passport_number="1234567",
        passport_issue_date="",
        passport_issuer="",
        passport_code="",
        document_expiry_date="",
    )
    values = _group(fields.DRIVER_FIELDS, payload)

    assert values["driver_passport"] == (
        "паспорт Республики Беларусь серия AB № 1234567"
    )
    assert values["driver_document_expiry"] == ""
    assert values["has_driver_document_expiry"] is False


def test_russian_passport_with_explicit_type_and_country_is_printed_as_before():
    """Если модель заполнила «паспорт РФ», печать остаётся прежней: серия+номер."""
    payload = _payload()
    payload["driver"].update(
        document_type="паспорт",
        document_country="Российская Федерация",
        passport_series="18 22",
        passport_number="926830",
        document_expiry_date="",
    )
    values = _group(fields.DRIVER_FIELDS, payload)

    assert values["driver_passport"] == "18 22 926830"


def test_driver_optional_zeros_are_empty_for_flags():
    payload = _payload()
    payload["driver"].update(
        birth_place="0", passport_code="0.0",
        license_categories="0", license_expiry_date="0", phone="0",
    )
    values = _group(fields.DRIVER_FIELDS, payload)
    for key in ("has_driver_birth_place", "has_driver_passport_code",
                "has_driver_license_categories", "has_driver_license_expiry",
                "has_driver_phone"):
        assert values[key] is False, key
    # Значения при этом печатаются как есть — флаг только про строку бланка.
    assert values["driver_birth_place"] == "0"
    assert values["driver_license_categories"] == "0"


# ─────────────────────────────────────────────────────────────
# 6. Группа «Машины»: тягач/прицеп, таблица 3.1, car_N_*
# ─────────────────────────────────────────────────────────────


def test_vehicle_fields_baseline():
    ctx = _ctx(_payload())
    values = fields.evaluate_table(fields.VEHICLE_FIELDS, ctx)
    assert values["tractor_brand"] == "Foton Auman"
    assert values["tractor_plate"] == "O844XY196"
    assert values["tractor_color"] == "Белый"
    assert values["tractor_year"] == "2023"
    assert values["trailer_brand"] == "YANGMINDA"
    assert values["trailer_plate"] == "71ABF18"
    assert values["trailer_color"] == "Серый"
    assert values["trailer_year"] == "2020"
    assert values["has_tractor_color"] is True
    assert values["has_tractor_year"] is True
    assert values["has_trailer_color"] is True
    assert values["has_trailer_year"] is True
    assert values["cargo_count"] == "1"
    assert values["car_1_brand"] == "JETOUR T2"
    assert values["car_1_vin"] == "EC3TEUMB0T0002608"
    assert values["car_1_loading"] == "—"
    assert values["car_1_unloading"] == "—"


def test_car_family_fills_twelve_rows():
    ctx = _ctx(_payload())
    cars = fields._car_replacements(ctx)
    assert len(cars) == 48
    for i in range(2, 13):
        assert cars[f"car_{i}_brand"] == ""
        assert cars[f"car_{i}_vin"] == ""
        assert cars[f"car_{i}_loading"] == ""
        assert cars[f"car_{i}_unloading"] == ""
    assert "car_13_brand" not in cars


def test_car_family_without_vehicles_still_has_twelve_empty_rows():
    payload = _payload()
    payload["vehicles"] = []
    ctx = _ctx(payload)
    values = fields.evaluate_table(fields.VEHICLE_FIELDS, ctx)
    assert values["cargo_count"] == "0"
    assert values["car_1_brand"] == ""
    assert values["car_12_vin"] == ""
    assert sum(1 for key in values if key.startswith("car_")) == 48


def test_car_family_extends_beyond_template():
    payload = _gap()
    payload["vehicles"] = [
        {"brand_model": f"МОДЕЛЬ {i}", "vin": f"EC3TEUMB0T000{i:04d}",
         "vehicle_type": "Легковой автомобиль",
         "loading_index": 1, "unloading_index": 1}
        for i in range(1, 14)
    ]
    ctx = _ctx(payload)
    values = fields.evaluate_table(fields.VEHICLE_FIELDS, ctx)
    assert values["cargo_count"] == "13"
    assert values["car_13_brand"] == "МОДЕЛЬ 13"
    assert values["car_13_vin"] == "EC3TEUMB0T0000013"
    assert "car_14_brand" not in values
    assert sum(1 for key in values if key.startswith("car_")) == 52


def test_car_family_skips_tractor_trailer_types():
    payload = _gap()
    payload["vehicles"] = [
        {"brand_model": "ТЯГАЧ", "vin": "XTA00000000000001",
         "vehicle_type": "Тягач"},
        {"brand_model": "ПРИЦЕП", "vin": "XTA00000000000002",
         "vehicle_type": "Прицеп"},
        {"brand_model": "ПОЛУПРИЦЕП", "vin": "XTA00000000000003",
         "vehicle_type": "Полуприцеп"},
        {"brand_model": "МОДЕЛЬ 1", "vin": "EC3TEUMB0T0000001",
         "vehicle_type": "Легковой автомобиль", "loading_index": 1,
         "unloading_index": 1},
    ]
    ctx = _ctx(payload)
    values = fields.evaluate_table(fields.VEHICLE_FIELDS, ctx)
    assert values["cargo_count"] == "1"
    assert values["car_1_brand"] == "МОДЕЛЬ 1"
    assert values["car_2_brand"] == ""


def test_car_point_labels_gap_route():
    """gap: 3 погрузки (2-я пустая) и 4 выгрузки (3-я пустая) — метки по индексам."""
    ctx = _ctx(_gap())
    cars = fields._car_replacements(ctx)
    assert cars["car_1_loading"] == "Погрузка 1"
    assert cars["car_2_loading"] == "Погрузка 3"
    assert cars["car_3_loading"] == "Погрузка 3"
    assert cars["car_1_unloading"] == "Выгрузка 1"
    assert cars["car_2_unloading"] == "Выгрузка 2"
    assert cars["car_3_unloading"] == "Выгрузка 4"


def test_car_point_single_point_has_no_number():
    payload = _payload()
    payload["vehicles"][0]["loading_index"] = 1
    payload["vehicles"][0]["unloading_index"] = 1
    cars = fields._car_replacements(_ctx(payload))
    assert cars["car_1_loading"] == "Погрузка"
    assert cars["car_1_unloading"] == "Выгрузка"


@pytest.mark.parametrize("index, points, expected", [
    (0, [{"address": "A"}], "—"),
    (None, [{"address": "A"}], "—"),
    ("bad", [{"address": "A"}], "—"),
    (1, [], "—"),
    (2, [{"address": "A"}], "—"),
    ("2", [{"address": "A"}, {"address": "B"}], "Погрузка 2"),
    (1.9, [{"address": "A"}, {"address": "B"}], "Погрузка 1"),
])
def test_point_label_edge_cases(index, points, expected):
    assert fields._point_label(index, points, "Погрузка") == expected


def test_car_labels_use_raw_points_not_legacy():
    """Машины подписываются по ИСХОДНЫМ точкам: legacy loading_address их не даёт."""
    payload = _payload()
    payload.pop("loadings")
    payload.pop("unloadings")
    payload["contract"]["loading_address"] = "г. Москва, ул. Складская 1"
    payload["contract"]["unloading_address_1"] = "г. Тула, ул. Приёмная 2"
    payload["vehicles"][0]["loading_index"] = 1
    payload["vehicles"][0]["unloading_index"] = 1
    ctx = _ctx(payload)
    cars = fields._car_replacements(ctx)
    assert cars["car_1_loading"] == "—"
    assert cars["car_1_unloading"] == "—"
    blocks = fields.evaluate_table(fields.ROUTE_FIELDS, ctx)
    assert blocks["loading_block"].startswith("Погрузка: г. Москва")


def test_vehicle_year_and_color_zeros_are_not_filled():
    payload = _payload()
    payload["tractor"]["year"] = 0
    payload["trailer"]["color"] = "0"
    values = _group(fields.VEHICLE_FIELDS, payload)
    assert values["tractor_year"] == "0"
    assert values["has_tractor_year"] is False
    assert values["has_trailer_color"] is False


# ─────────────────────────────────────────────────────────────
# 7. Группа «Маршрут»
# ─────────────────────────────────────────────────────────────


def test_route_fields_baseline():
    values = _group(fields.ROUTE_FIELDS, _payload())
    assert values["loading_block"] == (
        "Погрузка: ООО «Салон Погрузки» 183052, г.Мурманск, пр.Кольский, д.53 "
        "— 24.09.2026 — 09:00-18:00\n"
        "  Машины (1 шт.): 1. EC3TEUMB0T0002608"
    )
    assert values["unloading_block"] == (
        "Выгрузка: ООО «Салон Выгрузки» г. Пятигорск, Бештаугорское шоссе 17 "
        "— 27.09.2026\n"
        "  Машины (1 шт.): 1. EC3TEUMB0T0002608"
    )
    assert values["LOADING_TABLE_HERE"] == "LOADING_TABLE_HERE"
    assert values["UNLOADING_TABLE_HERE"] == "UNLOADING_TABLE_HERE"
    assert values["loading_address"] == "183052, г.Мурманск, пр.Кольский, д.53"
    assert values["loading_date"] == "24.09"
    assert values["loading_time_window"] == "09:00-18:00"
    assert values["unloading_address_1"] == "г. Пятигорск, Бештаугорское шоссе 17"
    assert values["unloading_address_2"] == ""
    assert values["unloading_date"] == "27.09"
    assert values["unloading_time_window"] == ""
    assert values["route"] == "Мурманск - Пятигорск"
    assert values["loading_plan_date"] == ""
    assert values["unloading_plan_date"] == ""
    assert values["loading_plan_time_from"] == ""
    assert values["loading_plan_time_to"] == ""
    assert values["loading_plan_time_full"] == ""


def test_route_markers_are_not_jinja():
    values = _group(fields.ROUTE_FIELDS, _payload())
    for key in ("LOADING_TABLE_HERE", "UNLOADING_TABLE_HERE"):
        assert "{{" not in values[key] and "}}" not in values[key]


def test_route_blocks_gap_numbering_and_vins():
    """gap: нумерация блоков без пропусков, VIN — по исходному индексу точки."""
    values = _group(fields.ROUTE_FIELDS, _gap())
    assert values["loading_block"] == (
        "Погрузка 1: Салон 1 Точка 1 — 30.09.2026 — 08:00\n"
        "  Машины (1 шт.): 1. EC3TEUMB0T0000001\n"
        "Погрузка 2: — 30.09.2026\n"
        "  Машины: —\n"
        "Погрузка 3: Точка 3 — 30.09.2026\n"
        "  Машины (2 шт.): 2. EC3TEUMB0T0000002, 3. EC3TEUMB0T0000003"
    )
    assert values["unloading_block"] == (
        "Выгрузка 1: Салон 2 Выгрузка 1 — 02.10.2026\n"
        "  Машины (1 шт.): 1. EC3TEUMB0T0000001\n"
        "Выгрузка 2: Выгрузка 2 — 03.10.2026\n"
        "  Машины (1 шт.): 2. EC3TEUMB0T0000002\n"
        "Выгрузка 3: — 04.10.2026\n"
        "  Машины: —\n"
        "Выгрузка 4: Выгрузка 4 — 05.10.2026\n"
        "  Машины (1 шт.): 3. EC3TEUMB0T0000003"
    )
    assert values["loading_address"] == "Точка 1"
    assert values["loading_date"] == "30.09"
    assert values["unloading_address_1"] == "Выгрузка 1"
    assert values["unloading_address_2"] == "Выгрузка 2"
    assert values["unloading_date"] == "05.10"


def test_route_plan_dates_and_time_window():
    payload = _payload()
    payload["contract"].update(
        loading_plan_date="2026-09-30",
        unloading_plan_date="05.10.2026",
        loading_plan_time_from="08:00",
        loading_plan_time_to="20:00",
    )
    values = _group(fields.ROUTE_FIELDS, payload)
    assert values["loading_plan_date"] == "30.09.2026"
    assert values["unloading_plan_date"] == "05.10.2026"
    assert values["loading_plan_time_from"] == "08:00"
    assert values["loading_plan_time_to"] == "20:00"
    assert values["loading_plan_time_full"] == "с 08:00 по 20:00"


def test_route_plan_time_full_requires_both_ends():
    payload = _payload()
    payload["contract"]["loading_plan_time_from"] = "08:00"
    values = _group(fields.ROUTE_FIELDS, payload)
    assert values["loading_plan_time_full"] == ""


def test_legacy_route_fields_build_points():
    """contract.loading_address / unloading_address_1..2 — прежний путь."""
    payload = _payload()
    payload.pop("loadings")
    payload.pop("unloadings")
    payload["contract"].update(
        loading_address="г. Москва, ул. Складская 1",
        loading_date="2026-09-24",
        loading_time_window="10:00-18:00",
        unloading_address_1="г. Тула, ул. Приёмная 2",
        unloading_address_2="г. Орёл, ул. Вторая 3",
        unloading_date="2026-09-27",
        unloading_time_window="12:00",
    )
    payload["vehicles"][0]["loading_index"] = 1
    payload["vehicles"][0]["unloading_index"] = 1
    values = _group(fields.ROUTE_FIELDS, payload)

    assert values["loading_block"] == (
        "Погрузка: г. Москва, ул. Складская 1 — 24.09.2026 — 10:00-18:00\n"
        "  Машины (1 шт.): 1. EC3TEUMB0T0002608"
    )
    assert values["unloading_block"] == (
        "Выгрузка 1: г. Тула, ул. Приёмная 2 — 27.09.2026 — 12:00\n"
        "  Машины (1 шт.): 1. EC3TEUMB0T0002608\n"
        "Выгрузка 2: г. Орёл, ул. Вторая 3 — 27.09.2026 — 12:00\n"
        "  Машины: —"
    )
    assert values["loading_address"] == "г. Москва, ул. Складская 1"
    assert values["loading_date"] == "24.09"
    assert values["loading_time_window"] == "10:00-18:00"
    assert values["unloading_address_1"] == "г. Тула, ул. Приёмная 2"
    assert values["unloading_address_2"] == "г. Орёл, ул. Вторая 3"
    assert values["unloading_date"] == "27.09"
    assert values["unloading_time_window"] == "12:00"


def test_route_without_points_is_empty_but_markers_stay():
    payload = _payload()
    payload.pop("loadings")
    payload.pop("unloadings")
    values = _group(fields.ROUTE_FIELDS, payload)
    assert values["loading_block"] == ""
    assert values["unloading_block"] == ""
    assert values["loading_address"] == ""
    assert values["loading_date"] == ""
    assert values["loading_time_window"] == ""
    assert values["unloading_address_1"] == ""
    assert values["unloading_address_2"] == ""
    assert values["unloading_date"] == ""
    assert values["unloading_time_window"] == ""
    assert values["LOADING_TABLE_HERE"] == "LOADING_TABLE_HERE"
    assert values["UNLOADING_TABLE_HERE"] == "UNLOADING_TABLE_HERE"


def test_route_block_flattens_point_name_and_address():
    """Наименование и адрес точки в заголовке — одной строкой."""
    payload = _payload()
    payload["loadings"][0].update(
        name="ООО «Салон\nПогрузки»",
        address="183052,  г.Мурманск,\nпр.Кольский, д.53",
    )
    block = _group(fields.ROUTE_FIELDS, payload)["loading_block"]
    assert block.splitlines()[0] == (
        "Погрузка: ООО «Салон Погрузки» 183052, г.Мурманск, пр.Кольский, д.53 "
        "— 24.09.2026 — 09:00-18:00"
    )


def test_route_vehicles_without_point_go_to_every_point():
    """Машина с index=0 (или вне диапазона) выводится у каждой точки."""
    payload = _gap()
    payload["vehicles"].append({
        "brand_model": "БЕЗ ПРИВЯЗКИ", "vin": "EC3TEUMB0T0000009",
        "vehicle_type": "Легковой автомобиль",
        "loading_index": 0, "unloading_index": 99,
    })
    block = _group(fields.ROUTE_FIELDS, payload)["loading_block"]
    assert block.count("EC3TEUMB0T0000009") == 3
    unloading = _group(fields.ROUTE_FIELDS, payload)["unloading_block"]
    assert unloading.count("EC3TEUMB0T0000009") == 4


def test_route_block_invalid_point_index_goes_to_every_point():
    """Нечисловой index в блоке точек трактуется как 0 — машина у всех точек."""
    payload = _gap()
    payload["vehicles"].append({
        "brand_model": "КРИВОЙ ИНДЕКС", "vin": "EC3TEUMB0T0000010",
        "vehicle_type": "Легковой автомобиль",
        "loading_index": "мусор", "unloading_index": "",
    })
    block = _group(fields.ROUTE_FIELDS, payload)["loading_block"]
    assert block.count("EC3TEUMB0T0000010") == 3


def test_route_block_ignores_vehicles_without_vin():
    payload = _payload()
    payload["vehicles"].append({
        "brand_model": "БЕЗ VIN", "vin": "", "vehicle_type": "Легковой автомобиль",
        "loading_index": 1, "unloading_index": 1,
    })
    block = _group(fields.ROUTE_FIELDS, payload)["loading_block"]
    assert "БЕЗ VIN" not in block
    assert block.count("EC3TEUMB0T0002608") == 1


# ─────────────────────────────────────────────────────────────
# 8. Группа «Цена»
# ─────────────────────────────────────────────────────────────


def test_price_fields_baseline_22_percent():
    values = _group(fields.PRICE_FIELDS, _payload())
    assert values["sum_wo_nds"] == "180300.00"
    assert values["sum_total"] == "219966.00"
    assert values["sum_nds"] == "39666.00"
    assert values["sum_wo_nds_words"] == (
        "Сто восемьдесят тысяч триста рублей 00 копеек"
    )
    assert values["sum_total_words"] == (
        "Двести девятнадцать тысяч девятьсот шестьдесят шесть рублей 00 копеек"
    )
    assert values["sum_nds_words"] == (
        "Тридцать девять тысяч шестьсот шестьдесят шесть рублей 00 копеек"
    )
    assert values["nds_text"] == (
        "НДС по ставке, действующей на дату оказания услуг "
        "(в настоящее время 22%) — 39666.00 руб."
    )
    assert values["nds_status_text"] == (
        "Перевозчик подтверждает, что применяет общую систему "
        "налогообложения и является плательщиком НДС."
    )
    assert values["vat_rate"] == "22%"
    assert values["is_vat_free"] is False
    assert values["has_prepayment"] is False
    assert values["prepayment_percent"] == "0"
    assert values["balance_percent"] == "0"
    assert values["prepayment_amount"] == ""
    assert values["payment_days"] == "10"
    assert values["payment_days_words"] == "десяти"
    assert values["penalty_rate"] == "5000"


def test_price_synonym_keys_match():
    values = _group(fields.PRICE_FIELDS, _payload())
    assert values["sum_wo_vat"] == values["sum_wo_nds"]
    assert values["sum_wo_vat_words"] == values["sum_wo_nds_words"]
    assert values["sum_vat"] == values["sum_nds"]
    assert values["sum_vat_words"] == values["sum_nds_words"]
    assert values["price_without_vat_words"] == values["sum_wo_nds_words"]
    assert values["price_with_vat_words"] == values["sum_total_words"]


@pytest.mark.parametrize("total", ["", None])
def test_price_without_total_restored_from_base(total):
    """Итога нет — он восстанавливается из базы умножением на (1 + ставка)."""
    payload = _payload()
    payload["contract"]["price_with_vat"] = total
    values = _group(fields.PRICE_FIELDS, payload)
    assert values["sum_total"] == "219966.00"
    assert values["sum_wo_nds"] == "180300.00"
    assert values["sum_nds"] == "39666.00"


def test_price_invalid_total_falls_back_to_base():
    payload = _payload()
    payload["contract"]["price_with_vat"] = "не число"
    ctx = _ctx(payload)
    values = fields.evaluate_table(fields.PRICE_FIELDS, ctx)
    assert ctx.price_facts.total_amount == 219966.0
    assert values["sum_total"] == "219966.00"
    assert values["sum_nds"] == "39666.00"


def test_price_rounds_total_to_kopecks():
    payload = _payload()
    payload["contract"].update(price_with_vat=219966.129, price_without_vat=0)
    values = _group(fields.PRICE_FIELDS, payload)
    assert values["sum_total"] == "219966.13"


def test_price_free_vat_branch():
    payload = _payload()
    payload["contract"].update(
        carrier_type="ООО (без НДС)", vat_rate="Без НДС", vat_rate_num=0,
        price_without_vat=180300.0, price_with_vat=219966.0,
    )
    values = _group(fields.PRICE_FIELDS, payload)
    assert values["is_vat_free"] is True
    assert values["vat_rate"] == "Без НДС"
    assert values["sum_wo_nds"] == "180300.00"
    # Для «Без НДС» итог равен базе, даже если в данных итог расходится.
    assert values["sum_total"] == "180300.00"
    assert values["sum_nds"] == ""
    assert values["sum_nds_words"] == ""
    assert values["sum_vat"] == ""
    assert values["nds_text"] == "НДС не облагается"
    assert values["nds_status_text"] == (
        "Перевозчик подтверждает, что применяет упрощённую "
        "систему налогообложения и не является плательщиком НДС."
    )


def test_price_ip_without_vat_is_free_even_with_zero_rate():
    """Вид «ИП без НДС» включает ветку «не облагается», ставка 0% не печатается."""
    values = _group(fields.PRICE_FIELDS, SCENARIOS["ip_without_vat"][1])
    assert values["is_vat_free"] is True
    assert values["vat_rate"] == "0%"
    assert values["sum_total"] == "180300.00"
    assert values["nds_text"] == "НДС не облагается"


def test_price_zero_rate_is_not_vat_free():
    payload = copy.deepcopy(base_payload("ООО (с НДС)", "0%", 0))
    values = _group(fields.PRICE_FIELDS, payload)
    assert values["is_vat_free"] is False
    assert values["vat_rate"] == "0%"
    assert values["sum_total"] == "219966.00"
    assert values["sum_wo_nds"] == "219966.00"
    assert values["sum_nds"] == "0.00"
    assert values["nds_text"] == (
        "НДС по ставке, действующей на дату оказания услуг "
        "(в настоящее время 0%) — 0.00 руб."
    )


def test_price_zero_rate_from_base_without_total():
    payload = copy.deepcopy(base_payload("ООО (с НДС)", "0%", 0))
    del payload["contract"]["price_with_vat"]
    payload["contract"]["price_without_vat"] = 12345.67
    values = _group(fields.PRICE_FIELDS, payload)
    assert values["sum_total"] == "12345.67"
    assert values["sum_wo_nds"] == "12345.67"
    assert values["sum_nds"] == "0.00"


@pytest.mark.parametrize("rate, num, base, total, nds, status_part", [
    ("5%", 5, "209491.43", "219966.00", "10474.57",
     "уплачивает НДС по специальной ставке 5% без применения налоговых вычетов"),
    ("7%", 7, "205575.70", "219966.00", "14390.30",
     "уплачивает НДС по специальной ставке 7% без применения налоговых вычетов"),
])
def test_price_special_usn_rates(rate, num, base, total, nds, status_part):
    payload = copy.deepcopy(base_payload("ООО (с НДС)", rate, num))
    values = _group(fields.PRICE_FIELDS, payload)
    assert values["is_vat_free"] is False
    assert values["vat_rate"] == rate
    assert values["sum_wo_nds"] == base
    assert values["sum_total"] == total
    assert values["sum_nds"] == nds
    assert values["nds_text"] == (
        "НДС по ставке, действующей на дату оказания услуг "
        f"(в настоящее время {num}%) — {nds} руб."
    )
    assert status_part in values["nds_status_text"]


def test_price_vat_rate_num_override():
    """vat_rate_num задаёт ставку в оговорке, но не в расчёте НДС (как раньше)."""
    payload = _payload()
    payload["contract"]["vat_rate_num"] = 10
    ctx = _ctx(payload)
    values = fields.evaluate_table(fields.PRICE_FIELDS, ctx)
    assert ctx.vat_facts.rate_num == 10.0
    assert values["vat_rate"] == "22%"
    assert values["sum_nds"] == "39666.00"
    assert "(в настоящее время 10%)" in values["nds_text"]


def test_price_invalid_vat_rate_num_falls_back_to_raw_rate():
    payload = _payload()
    payload["contract"]["vat_rate_num"] = "не число"
    ctx = _ctx(payload)
    values = fields.evaluate_table(fields.PRICE_FIELDS, ctx)
    assert ctx.vat_facts.rate_num == 22.0
    assert values["sum_total"] == "219966.00"
    assert "(в настоящее время 22%)" in values["nds_text"]


def test_price_free_with_unparseable_base_keeps_total():
    """«Без НДС» с нечисловой базой: ошибка базы глотается, итог остаётся."""
    payload = _payload()
    payload["contract"].update(
        carrier_type="ООО (без НДС)", vat_rate="Без НДС", vat_rate_num=0,
        price_without_vat="не число", price_with_vat=180300.0,
    )
    values = _group(fields.PRICE_FIELDS, payload)
    assert values["is_vat_free"] is True
    assert values["sum_total"] == "180300.00"
    assert values["sum_wo_nds"] == "180300.00"
    assert values["sum_nds"] == ""


def test_price_prepayment_split():
    payload = _payload()
    payload["contract"]["prepayment_amount"] = 66000
    values = _group(fields.PRICE_FIELDS, payload)
    assert values["has_prepayment"] is True
    assert values["prepayment_amount"] == "66000.00"
    assert values["prepayment_amount_words"] == (
        "шестьдесят шесть тысяч рублей 00 копеек"
    )
    assert values["prepayment_percent"] == "30"
    assert values["balance_amount"] == "153966.00"
    assert values["balance_amount_words"] == (
        "сто пятьдесят три тысячи девятьсот шестьдесят шесть рублей 00 копеек"
    )
    assert values["balance_percent"] == "70"


def test_price_prepayment_too_big_is_not_printed():
    payload = _payload()
    payload["contract"]["prepayment_amount"] = 999999
    values = _group(fields.PRICE_FIELDS, payload)
    assert values["has_prepayment"] is False
    assert values["prepayment_amount"] == ""
    assert values["prepayment_percent"] == "0"
    assert values["balance_percent"] == "0"


@pytest.mark.parametrize("days, text, words", [
    (10, "10", "десяти"),
    (25, "25", "двадцати пяти"),
    (45, "45", "сорока пяти"),
    (1, "1", "одного"),
    (0, "0", "ноль"),
    ("25", "25", "двадцати пяти"),
    (None, "None", ""),
])
def test_price_payment_days_words(days, text, words):
    payload = _payload()
    payload["contract"]["payment_days"] = days
    values = _group(fields.PRICE_FIELDS, payload)
    assert values["payment_days"] == text
    assert values["payment_days_words"] == words


# ─────────────────────────────────────────────────────────────
# 9. Эквивалентность старому методу и чистота
# ─────────────────────────────────────────────────────────────


def _equivalence_variants() -> dict:
    """47 наборов, на которых карта сверяется с эталоном старого метода."""
    variants: dict = {}

    def add(name, payload):
        variants[name] = payload

    # golden-сценарии (4 публичных: ООО, ИП с НДС, ИП без НДС, gap).
    for name, item in SCENARIOS.items():
        add(f"golden_{name}", copy.deepcopy(item[1]))

    add("empty_dict", {})
    add("contract_only", {"contract": {}})
    add("base_ooo", _payload())
    add("fixed_now_irrelevant", _payload())

    payload = _payload()
    payload["contract"]["date"] = "24.09.2026"
    payload["contract"]["loading_plan_date"] = "30.09.2026"
    payload["contract"]["unloading_plan_date"] = "05.10.2026"
    add("non_iso_dates", payload)

    payload = _payload()
    del payload["contract"]["date"]
    add("missing_date", payload)

    payload = _payload()
    payload["contract"]["date"] = "мусор"
    add("garbage_date", payload)

    payload = _payload()
    payload["customer"] = dict(IP_CUSTOMER_FEMALE)
    add("customer_ip_female", payload)

    payload = _payload()
    payload["customer"] = dict(IP_CUSTOMER_MALE)
    add("customer_ip_male", payload)

    payload = _payload()
    payload["customer"] = dict(IP_CUSTOMER_FEMALE, kpp="770701001")
    add("customer_ip_with_kpp", payload)

    payload = _payload()
    payload["customer"] = {}
    payload["city"] = "Калуга"
    add("empty_customer_city", payload)

    payload = _payload()
    payload["customer"] = {}
    payload["loadings"][0]["address"] = "г. Воронеж, ул. Остужева 52Б"
    add("empty_customer_loading_city", payload)

    payload = _payload()
    payload["carrier"] = dict(IP_CARRIER_FEMALE)
    payload["contract"]["carrier_type"] = "ИП с НДС"
    add("carrier_ip_female", payload)

    payload = _payload()
    payload["carrier"] = dict(IP_CARRIER_MALE)
    payload["contract"]["carrier_type"] = "ИП с НДС"
    add("carrier_ip_male", payload)

    payload = _payload()
    payload["contract"]["carrier_type"] = "ООО (с НДС)"
    payload["carrier"]["entity_type"] = "ИП"
    payload["carrier"]["full_name"] = "Индивидуальный предприниматель Пестряев А.Н."
    payload["carrier"]["director_name"] = ""
    add("carrier_ip_fact_mismatch", payload)

    payload = _payload()
    del payload["contract"]["carrier_type"]
    payload["carrier"]["entity_type"] = "ООО"
    add("carrier_type_from_party", payload)

    payload = _payload()
    del payload["contract"]["carrier_type"]
    payload["contract"]["entity_type"] = "ИП"
    payload["contract"]["vat_rate"] = "Без НДС"
    payload["carrier"]["entity_type"] = ""
    add("carrier_type_from_contract_entity", payload)

    payload = _payload()
    payload["contract"].update(
        carrier_type="ООО (без НДС)", vat_rate="Без НДС", vat_rate_num=0,
    )
    add("ooo_vat_free", payload)

    for rate, num in (("0%", 0), ("5%", 5), ("7%", 7)):
        add(f"ooo_rate_{rate}",
            copy.deepcopy(base_payload("ООО (с НДС)", rate, num)))

    payload = _payload()
    del payload["contract"]["price_with_vat"]
    add("only_base_22", payload)

    payload = _payload()
    payload["contract"]["price_with_vat"] = "не число"
    add("invalid_total", payload)

    payload = _payload()
    payload["contract"]["price_with_vat"] = ""
    add("empty_total", payload)

    payload = _payload()
    payload["contract"]["vat_rate_num"] = 10
    add("custom_vat_rate_num", payload)

    payload = _payload()
    payload["contract"]["vat_rate_num"] = "не число"
    add("invalid_vat_rate_num", payload)

    payload = _payload()
    payload["contract"]["prepayment_amount"] = 66000
    add("prepayment_66000", payload)

    payload = _payload()
    payload["contract"]["prepayment_amount"] = 999999
    add("prepayment_too_big", payload)

    payload = _payload()
    payload["contract"]["payment_days"] = 45
    add("payment_days_45", payload)

    payload = _payload()
    payload["contract"]["payment_days"] = None
    add("payment_days_none", payload)

    payload = _payload()
    payload.pop("loadings")
    payload.pop("unloadings")
    payload["contract"].update(
        loading_address="г. Москва, ул. Складская 1",
        loading_date="2026-09-24",
        loading_time_window="10:00-18:00",
        unloading_address_1="г. Тула, ул. Приёмная 2",
        unloading_address_2="г. Орёл, ул. Вторая 3",
        unloading_date="2026-09-27",
        unloading_time_window="12:00",
    )
    payload["vehicles"][0]["loading_index"] = 1
    payload["vehicles"][0]["unloading_index"] = 1
    add("legacy_route", payload)

    payload = _payload()
    payload.pop("loadings")
    payload.pop("unloadings")
    add("no_points", payload)

    payload = _gap()
    payload["vehicles"] = [
        {"brand_model": f"МОДЕЛЬ {i}", "vin": f"EC3TEUMB0T000{i:04d}",
         "vehicle_type": "Легковой автомобиль",
         "loading_index": 1, "unloading_index": 1}
        for i in range(1, 14)
    ]
    add("thirteen_cars", payload)

    payload = _gap()
    payload["vehicles"] = payload["vehicles"] + [
        {"brand_model": "ТЯГАЧ", "vin": "XTA00000000000001",
         "vehicle_type": "Тягач"},
        {"brand_model": "ПРИЦЕП", "vin": "XTA00000000000002",
         "vehicle_type": "Прицеп"},
        {"brand_model": "ПОЛУПРИЦЕП", "vin": "XTA00000000000003",
         "vehicle_type": "Полуприцеп"},
    ]
    add("mixed_vehicle_types", payload)

    payload = _gap()
    payload["vehicles"] = []
    add("no_vehicles_gap", payload)

    payload = _payload()
    payload["carrier"]["full_name"] = "ООО  «Ромашка»\nи партнёры"
    payload["customer"]["full_name"] = "ООО\t«Заказчик»   Плюс"
    payload["driver"]["full_name"] = "Иванов  Иван\nИванович"
    payload["loadings"][0]["address"] = "183052,  г.Мурманск,\nпр.Кольский, д.53"
    add("whitespace", payload)

    payload = _payload()
    payload["carrier"].update(kpp="0", actual_address="0", license_number="0.0")
    payload["tractor"]["year"] = 0
    payload["trailer"]["color"] = "0"
    payload["driver"]["phone"] = "0"
    payload["customer"]["actual_address"] = "0.0"
    add("zero_filled", payload)

    payload = _payload()
    payload["carrier"].update(
        kpp="0.0", bank_account="0.0", correspondent_account="0.0",
    )
    payload["customer"].update(kpp="0.0", bank_account="0.00")
    add("digits_zero_dot", payload)

    payload = _payload()
    payload["carrier"]["full_name"] = "Ромашка"
    payload["carrier"]["short_name"] = "ООО «Ромашка»"
    add("names_prefix", payload)

    payload = _payload()
    payload["carrier"]["director_name"] = "Петрова Анна Ивановна"
    payload["customer"]["director_name"] = "Смирнова Ольга Петровна"
    add("female_directors", payload)

    payload = {"contract": {"number": "", "date": "",
                            "carrier_type": "ООО (с НДС)", "vat_rate": "22%"}}
    add("sparse", payload)

    payload = _payload()
    payload["trailer"] = {"tractor": payload["tractor"],
                          "trailer": payload["trailer"]}
    add("nested_trailer_format", payload)

    payload = _payload()
    payload["contract"]["price_without_vat"] = 100.0
    payload["contract"]["price_with_vat"] = 999.0
    payload["contract"].update(
        carrier_type="ООО (без НДС)", vat_rate="Без НДС", vat_rate_num=0,
    )
    add("free_mismatched_totals", payload)

    return variants


def _map_sha256(mapping):
    """SHA-256 канонического JSON карты (ключи отсортированы)."""
    text = json.dumps(mapping, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@pytest.mark.parametrize(
    "name,payload",
    list(_equivalence_variants().items()),
    ids=list(_equivalence_variants().keys()),
)
def test_generator_matches_pre_s23_snapshot(name, payload, generator):
    """Карта генератора == эталонной карте старого метода (снята до S2.3)."""
    actual = generator._build_replacements_map(copy.deepcopy(payload))
    assert _map_sha256(actual) == _PRE_S23_SHA256[name], (
        f"{name}: карта замен разошлась с эталоном, снятым до S2.3"
    )


def test_snapshot_covers_all_47_variants():
    """В эталоне ровно 47 наборов, и все они есть в параметризации."""
    assert len(_PRE_S23_SHA256) == 47
    assert set(_PRE_S23_SHA256) == set(_equivalence_variants())


def test_generator_matches_snapshot_for_contract_data_instance(generator):
    """Вход ContractData даёт ту же карту, что и dict."""
    payload = _payload()
    actual = generator._build_replacements_map(ContractData.coerce(payload))
    expected = fields.collect_replacements(
        fields.build_context(ContractData.coerce(payload))
    )
    assert actual == expected
    assert _map_sha256(actual) == _PRE_S23_SHA256["base_ooo"]


def test_generator_normalizes_dates_in_place_for_contract_data(generator):
    """
    Старый метод нормализовал даты `contract` переданного ContractData на
    месте — S2.3 это сохраняет (`build_context` сам работает с копией).
    """
    payload = _payload()
    payload["contract"]["date"] = "24.09.2026"
    payload["contract"]["loading_plan_date"] = "30.09.2026"
    data = ContractData.coerce(payload)
    result = generator._build_replacements_map(data)
    assert data.contract["date"] == "2026-09-24"
    assert data.contract["loading_plan_date"] == "2026-09-30"
    assert result["contract_date"] == "24"
    assert result["loading_plan_date"] == "30.09.2026"


def test_generator_does_not_mutate_plain_dict(generator):
    """Для dict коэрция делает копию — вход не меняется (как и раньше)."""
    payload = _payload()
    payload["contract"]["date"] = "24.09.2026"
    payload["contract"]["loading_plan_date"] = "30.09.2026"
    snapshot = copy.deepcopy(payload)
    generator._build_replacements_map(payload)
    assert payload == snapshot


def test_build_replacements_map_returns_204_keys(generator):
    """Новый метод отдаёт полную карту: 204 ключа (+4 поля документа) и типы."""
    replacements = generator._build_replacements_map(_payload())
    assert len(replacements) == 204
    assert sum(isinstance(v, bool) for v in replacements.values()) == 33
    assert replacements["sum_total"] == "219966.00"
    assert replacements["carrier_name"] == "ООО «Ромашка»"
    assert replacements["loading_block"].startswith("Погрузка: ООО «Салон Погрузки»")


def test_build_replacements_map_collects_from_fields_tables():
    """S2.3: тело метода — сборщик по таблицам fields, старого inline-кода нет."""
    from core.contracts.perevozka.generator import PerevozkaGenerator

    source = inspect.getsource(PerevozkaGenerator._build_replacements_map)
    assert "ContractData.coerce(data)" in source
    assert "fields.build_context(" in source
    assert "fields.collect_replacements(" in source
    assert 'replacements["' not in source
    assert "if is_ooo:" not in source
    assert "if is_client_ip:" not in source


def test_obsolete_map_helpers_removed():
    """Старые хелперы карты, на которые не осталось ни одной ссылки, удалены."""
    from core.contracts.perevozka.generator import PerevozkaGenerator

    for name in (
        "_build_points_block_with_vehicles",
        "_contract_city",
        "_clean_ip_name",
        "_legal_form_prefix",
        "_resolve_carrier_type",
        "_paren_suffix",
        "_filled",
        "_normalized_point_name",
    ):
        assert not hasattr(PerevozkaGenerator, name), name


def _generator_log(generator, payload, caplog):
    """Карта + записи логгера генератора: (levelno, message) по порядку."""
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger="core.contract_generator"):
        result = generator._build_replacements_map(copy.deepcopy(payload))
    records = [
        (record.levelno, record.getMessage())
        for record in caplog.records
        if record.name == "core.contract_generator"
    ]
    return result, records


def test_logs_keep_texts_levels_and_order(generator, caplog):
    """Шесть прежних записей — те же тексты, уровни и порядок (S2.3)."""
    _, records = _generator_log(generator, _payload(), caplog)
    assert records == [
        (logging.INFO,
         "ContractGenerator: тип=ООО (с НДС), НДС=22.0%, ООО=True, "
         "ИП_с_НДС=False, ИП_без_НДС=False"),
        (logging.DEBUG,
         "loading_block сформирован: погрузок 1, символов 134"),
        (logging.DEBUG,
         "unloading_block сформирован: выгрузок 1, символов 119"),
        (logging.INFO, "Предоплата не предусмотрена"),
        (logging.INFO,
         "Итоговые суммы: без НДС=180300.00, НДС=39666.00 (22%), "
         "итого=219966.00"),
        (logging.DEBUG, "Сформировано 204 плейсхолдеров"),
    ]


def test_invalid_total_logs_warning_in_old_place(generator, caplog):
    """WARNING о нечисловом итоге — между блоками маршрута и разбивкой."""
    payload = _payload()
    payload["contract"]["price_with_vat"] = "не число"
    result, records = _generator_log(generator, payload, caplog)
    assert result["sum_total"] == "219966.00"
    assert records[3] == (
        logging.WARNING,
        "Итоговая сумма в данных не число — взята база без НДС",
    )
    assert records[4] == (logging.INFO, "Предоплата не предусмотрена")
    assert len(records) == 7


def test_prepayment_too_big_warning_logged_once_by_generator(generator, caplog):
    """WARNING о предоплате больше стоимости пишет генератор, а не fields."""
    payload = _payload()
    payload["contract"]["prepayment_amount"] = 999999
    result, records = _generator_log(generator, payload, caplog)
    warning = "Предоплата больше стоимости — разбивка оплаты не печатается"
    assert result["has_prepayment"] is False
    assert [level for level, msg in records if msg == warning] == [
        logging.WARNING
    ]
    assert records[3] == (logging.WARNING, warning)
    assert records[4] == (logging.INFO, "Предоплата не предусмотрена")


def test_prepayment_split_log_uses_percents_only(generator, caplog):
    """Лог разбивки оплаты — только проценты, без сумм договора."""
    payload = _payload()
    payload["contract"]["prepayment_amount"] = 66000
    _, records = _generator_log(generator, payload, caplog)
    messages = [message for _, message in records]
    assert "Предоплата: 30%, остаток: 70%" in messages
    assert not any("66000" in m or "153966" in m for m in messages)


def test_build_context_does_not_mutate_plain_dict():
    payload = _payload()
    payload["contract"]["date"] = "24.09.2026"
    snapshot = copy.deepcopy(payload)
    fields.collect_replacements(fields.build_context(payload))
    assert payload == snapshot


def test_build_context_does_not_mutate_contract_data():
    """Старый метод правит дату ContractData на месте; контекст — копию."""
    payload = _payload()
    payload["contract"]["date"] = "24.09.2026"
    data = ContractData.coerce(payload)
    snapshot = copy.deepcopy(data.contract)
    fields.collect_replacements(fields.build_context(data))
    assert data.contract == snapshot


def test_context_is_frozen():
    ctx = _ctx(_payload())
    with pytest.raises(FrozenInstanceError):
        ctx.current_year = "2000"  # type: ignore[misc]


def test_collect_replacements_is_repeatable():
    ctx = _ctx(_payload())
    first = fields.collect_replacements(ctx)
    second = fields.collect_replacements(ctx)
    assert first == second


def test_context_and_collect_do_not_log(caplog):
    """
    Чистые вычисления не пишут в лог генератора — в том числе при
    предоплате больше стоимости (этот WARNING печатает только генератор).
    """
    too_big = _payload()
    too_big["contract"]["prepayment_amount"] = 999999
    with caplog.at_level(logging.DEBUG, logger="core.contract_generator"):
        for payload in (_payload(), too_big):
            fields.collect_replacements(fields.build_context(payload))
    assert not [r for r in caplog.records
                if r.name == "core.contract_generator"]


def test_flatten_single_lines_values_but_keeps_multiline_blocks():
    """Двойные пробелы/переносы в значениях схлопываются, кроме *_block."""
    payload = _payload()
    payload["carrier"]["full_name"] = "ООО  «Ромашка»\nи партнёры"
    ctx = _ctx(payload)
    raw = fields.evaluate_table(fields.CARRIER_FIELDS, ctx)
    flat = fields.collect_replacements(ctx, flatten=False)
    assert "\n" in raw["carrier_full_name"]
    # flatten=False не трогает; flatten=True (по умолчанию) — одна строка.
    assert "\n" in flat["carrier_full_name"]
    collected = fields.collect_replacements(ctx)
    assert collected["carrier_full_name"] == "ООО «Ромашка» и партнёры"
    # Блоки маршрута многострочные — их не схлопывает.
    assert "\n" in collected["loading_block"]
    assert "\n" in collected["unloading_block"]


def test_fields_module_imports_only_core_pure_modules():
    """fields.py не импортирует Qt, БД, сервисы/UI и сам генератор."""
    path = PROJECT_ROOT / "core" / "contracts" / "perevozka" / "fields.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    assert modules, "не найдено импортов — проверка сломана"
    for module in modules:
        assert not module.startswith(("PyQt5", "db", "ui", "services", "sqlite3")), module
        assert "perevozka.generator" not in module, module
    assert "core.contracts.party_names" in modules
    assert "core.contracts.ru_morphology" in modules
