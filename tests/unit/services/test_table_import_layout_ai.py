#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Подсказка раскладки через GigaChat (services/table_import/layout_ai.py).

Проверяется главное обещание: модель спрашивают только при спорной
раскладке, её ответ строго проверяется, а при любом сбое импорт остаётся на
правилах. Сеть подменена двойником клиента; персональных данных в тестах нет.
"""

from __future__ import annotations

import pytest

from services.table_import.columns import (
    ROLE_LOADING,
    ROLE_LOADING_NAME,
    ROLE_UNLOADING,
    ROLE_UNLOADING_NAME,
    ROLE_VIN,
    profile_column,
)
from services.table_import.layout_ai import (
    MAX_SAMPLE_ROWS,
    build_user_text,
    layout_ambiguity,
    merge_roles,
    parse_roles,
    sample_matrix,
    suggest_roles,
)
from services.table_import.reader import Sheet

VIN_1 = "LMGJF3S8XT1001446"
VIN_2 = "LMGJU3G85T1067580"
ADDRESS_A = "Московская область, г. Тестовск, ул. Заводская, д. 1"
ADDRESS_B = "Республика Татарстан, г. Казань, ул. Пробная, д. 20"
ADDRESS_C = "Свердловская область, м.о. Березовский, г Березовский, ул. Кольцевая, 4"
ORG = 'ООО "Ромашка"'


def sheet_of(rows) -> Sheet:
    width = max(len(row) for row in rows)
    return Sheet(source="test.xlsx",
                 rows=tuple(tuple(row) + ("",) * (width - len(row))
                            for row in rows))


def profiles_of(sheet: Sheet):
    return [profile_column(index, sheet.column(index))
            for index in range(sheet.width)]


class FakeClient:
    """Двойник GigaChat: возвращает заданный ответ или бросает ошибку."""

    def __init__(self, payload=None, error=None):
        self.payload = payload
        self.error = error
        self.calls = []

    def recognize_text(self, text, prompt=None):
        self.calls.append((text, prompt))
        if self.error:
            raise self.error
        return self.payload


# ── Когда спрашиваем модель ────────────────────────────────────────────────

def test_clear_layout_needs_no_ai():
    """Обычный файл: два адреса и один адрес склада — правила справятся."""
    sheet = sheet_of([
        [VIN_1, ADDRESS_A, 'ООО "Альфа"', ADDRESS_B],
        [VIN_2, ADDRESS_A, 'ООО "Бета"', ADDRESS_B],
    ])
    assert layout_ambiguity(profiles_of(sheet)) == ""


def test_three_address_columns_are_ambiguous():
    sheet = sheet_of([
        [VIN_1, ADDRESS_A, ORG, ADDRESS_B, ADDRESS_C],
        [VIN_2, ADDRESS_A, ORG, ADDRESS_B, ADDRESS_C],
    ])
    assert layout_ambiguity(profiles_of(sheet))


def test_two_org_columns_are_ambiguous():
    sheet = sheet_of([
        [VIN_1, ADDRESS_A, ORG, 'ООО "Вторая"', ADDRESS_B],
        [VIN_2, ADDRESS_A, ORG, 'ООО "Вторая"', ADDRESS_B],
    ])
    assert layout_ambiguity(profiles_of(sheet))


def test_codes_without_addresses_are_ambiguous():
    sheet = sheet_of([
        [VIN_1, "Chekhov 1 Osnovnoy sklad (avto)", "JMR-A203"],
        [VIN_2, "Chekhov 1 Osnovnoy sklad (avto)", "JMR-A204"],
    ])
    assert layout_ambiguity(profiles_of(sheet))


# ── Образец для модели ─────────────────────────────────────────────────────

def test_sample_matrix_limits_rows_and_cells():
    long_address = "х" * 300
    sheet = sheet_of([[VIN_1, long_address], [VIN_2, ADDRESS_B],
                      [VIN_1, ADDRESS_C], [VIN_2, ADDRESS_A],
                      [VIN_1, ADDRESS_C]])
    rows = sample_matrix(sheet)
    assert len(rows) == MAX_SAMPLE_ROWS
    assert len(rows[0][1]) <= 80


def test_build_user_text_has_numbers_and_roles():
    sheet = sheet_of([[VIN_1, ADDRESS_A, ADDRESS_B]])
    text = build_user_text(sheet)
    assert "1..3" in text
    assert "1: " in text
    assert VIN_1 in text


def test_prompt_explains_codes():
    from services.table_import.layout_ai import PROMPT

    assert "JMR" in PROMPT
    assert "sklad" in PROMPT
    assert "ПОГРУЗКИ" in PROMPT


# ── Проверка ответа ────────────────────────────────────────────────────────

def test_parse_roles_converts_to_zero_based():
    roles = parse_roles({"roles": {"vin": 2, "loading": 3}}, width=5)
    assert roles == {"vin": 1, "loading": 2}


def test_parse_roles_accepts_json_string():
    roles = parse_roles('{"roles": {"vin": 1}}', width=3)
    assert roles == {"vin": 0}


@pytest.mark.parametrize(
    "payload",
    [
        None,
        "не json",
        {},
        {"roles": "нет"},
        {"roles": {"vin": 0}},          # номер с нуля не допускаем
        {"roles": {"vin": 9}},          # за пределами ширины
        {"roles": {"vin": "x"}},        # не число
        {"roles": {"неизвестная": 2}},  # неизвестная роль
        {"roles": {"vin": 1, "model": 1}},  # одна колонка на две роли
    ],
)
def test_parse_roles_rejects_bad_answers(payload):
    assert parse_roles(payload, width=3) == {}


def test_merge_roles_only_complements_rules():
    """
    Подсказка ИИ НЕ перетирает правило.

    В рейсе Турбина модель назвала адресные колонки «наименованиями», и
    прежнее слияние вытеснило погрузку/выгрузку — в таблице машин появился
    JMR-A203. Теперь правило сильнее.
    """
    heuristic = {ROLE_VIN: 0, ROLE_LOADING: 1, ROLE_UNLOADING: 3}
    suggested = {ROLE_LOADING_NAME: 1, ROLE_UNLOADING_NAME: 3,
                 ROLE_LOADING: 2}
    merged = merge_roles(heuristic, suggested)

    assert merged[ROLE_LOADING] == 1, "погрузка правила не перетёрта"
    assert merged[ROLE_UNLOADING] == 3
    assert ROLE_LOADING_NAME not in merged, "адресная колонка не стала именем"
    assert ROLE_UNLOADING_NAME not in merged


def test_merge_roles_adds_missing_role():
    heuristic = {ROLE_VIN: 0, ROLE_LOADING: 2}
    merged = merge_roles(heuristic, {ROLE_LOADING_NAME: 3})
    assert merged[ROLE_LOADING_NAME] == 3


def test_merge_roles_drops_name_far_from_place():
    """
    Наименование в конце таблицы — не имя салона.

    Модель назвала получателем колонку «ООО Технологистика» (заказчик), и
    выгрузки получали чужое имя. Наименование принимается только рядом с
    адресом (≤ 2 колонки).
    """
    heuristic = {ROLE_VIN: 3, ROLE_LOADING: 5, ROLE_UNLOADING: 7}
    merged = merge_roles(heuristic, {ROLE_UNLOADING_NAME: 12})
    assert ROLE_UNLOADING_NAME not in merged

    near = merge_roles(heuristic, {ROLE_UNLOADING_NAME: 8})
    assert near[ROLE_UNLOADING_NAME] == 8


def test_merge_roles_does_not_give_column_to_two_roles():
    heuristic = {ROLE_VIN: 0}
    merged = merge_roles(heuristic, {ROLE_LOADING: 2, ROLE_UNLOADING: 2})
    assert merged[ROLE_LOADING] == 2
    assert ROLE_UNLOADING not in merged


# ── Проверка ролей по содержимому ──────────────────────────────────────────

def test_validate_roles_drops_name_on_address_column():
    """Наименование салона на адресной колонке — противоречие, отбрасываем."""
    sheet = sheet_of([[VIN_1, ADDRESS_A, 'ООО "Альфа"', ADDRESS_B]])
    profiles = profiles_of(sheet)
    from services.table_import.layout_ai import validate_roles

    roles = validate_roles(
        {ROLE_LOADING_NAME: 1, ROLE_UNLOADING_NAME: 3},
        profiles,
    )
    assert roles == {}


def test_validate_roles_keeps_org_on_org_column():
    sheet = sheet_of([[VIN_1, ADDRESS_A, 'ООО "Альфа"', ADDRESS_B]])
    profiles = profiles_of(sheet)
    from services.table_import.layout_ai import validate_roles

    roles = validate_roles(
        {ROLE_LOADING: 1, ROLE_LOADING_NAME: 2, ROLE_UNLOADING: 3},
        profiles,
    )
    assert roles[ROLE_LOADING] == 1
    assert roles[ROLE_LOADING_NAME] == 2
    assert roles[ROLE_UNLOADING] == 3


def test_validate_roles_drops_place_on_plain_text_column():
    sheet = sheet_of([[VIN_1, "VOTOUR V6", ADDRESS_A]])
    profiles = profiles_of(sheet)
    from services.table_import.layout_ai import validate_roles

    assert validate_roles({ROLE_LOADING: 1}, profiles) == {}


# ── Вызов модели ───────────────────────────────────────────────────────────

def test_suggest_roles_returns_layout_from_answer():
    sheet = sheet_of([[VIN_1, ADDRESS_A, ADDRESS_B]])
    client = FakeClient({"roles": {"vin": 1, "loading": 2, "unloading": 3}})

    hint = suggest_roles(sheet, client=client)

    assert hint is not None
    assert hint.roles == {"vin": 0, "loading": 1, "unloading": 2}
    assert "ИИ" in hint.note
    assert client.calls, "запрос к модели ушёл"
    _text, prompt = client.calls[0]
    assert prompt and "JSON" in prompt


def test_suggest_roles_returns_none_on_bad_answer():
    sheet = sheet_of([[VIN_1, ADDRESS_A, ADDRESS_B]])
    client = FakeClient({"roles": {"vin": 99}})
    assert suggest_roles(sheet, client=client) is None


def test_suggest_roles_returns_none_on_error():
    sheet = sheet_of([[VIN_1, ADDRESS_A, ADDRESS_B]])
    client = FakeClient(error=RuntimeError("нет сети"))
    assert suggest_roles(sheet, client=client) is None


def test_suggest_roles_without_client_does_not_ask(monkeypatch):
    from services.table_import import layout_ai

    monkeypatch.setattr(layout_ai, "_default_client", lambda: None)
    sheet = sheet_of([[VIN_1, ADDRESS_A, ADDRESS_B]])
    assert suggest_roles(sheet) is None


def test_ai_does_not_assign_city_and_loading_date_roles():
    """
    Город и дату погрузки ИИ не назначает: по значениям их не отличить
    от прочих текстовых колонок, а ошибочный «город» испортил бы маршрут.
    """
    from services.table_import.columns import (
        AI_ROLES,
        ROLE_LOADING_CITY,
        ROLE_LOADING_DATE,
        ROLE_UNLOADING_CITY,
    )
    from services.table_import.layout_ai import parse_roles

    for role in (ROLE_LOADING_CITY, ROLE_UNLOADING_CITY, ROLE_LOADING_DATE):
        assert role not in AI_ROLES
        assert parse_roles({"roles": {role: 2}}, width=5) == {}
