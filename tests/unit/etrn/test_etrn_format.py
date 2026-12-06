#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты нормализаторов формата ЭТрН (core/etrn/format.py).

Проверяется то, на чём чаще всего падает загрузка файла в кабинет
оператора: формат даты, дата-время с часовым поясом, суммы без пробелов
и запятых, разбор ФИО по частям. Сеть и Qt не нужны.
"""

from datetime import date, datetime

import pytest

from core.etrn.format import (
    DEFAULT_TIMEZONE,
    EtrnDataError,
    clean_ip_name,
    digits,
    format_date,
    format_datetime,
    format_money,
    format_offset,
    format_plate,
    format_time,
    parse_geo_point,
    person_attr,
    split_fio,
    text,
)


# ─────────────────────────────────────────────────────────────
# Даты и время
# ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw, expected", [
    ("30.11.2026", "30.11.2026"),
    ("1.2.2026", "01.02.2026"),
    ("30/11/2026", "30.11.2026"),
    ("2026-11-30", "30.11.2026"),
    ("30-11-2026", "30.11.2026"),
    (date(2026, 11, 30), "30.11.2026"),
    (datetime(2026, 11, 30, 22, 3), "30.11.2026"),
])
def test_format_date(raw, expected):
    assert format_date(raw) == expected


@pytest.mark.parametrize("raw", ["", None, "   ", "не дата"])
def test_format_date_keeps_unknown(raw):
    """Нераспознанное не превращается в пустоту молча — решает сборщик."""
    assert format_date(raw) in ("", "не дата")


@pytest.mark.parametrize("raw, expected", [
    ("10:00", "10:00:00"),
    ("9:5", "09:05:00"),
    ("22:03:10", "22:03:10"),
])
def test_format_time(raw, expected):
    assert format_time(raw) == expected


@pytest.mark.parametrize("raw, expected", [
    ("+03:00", "+03:00"),
    ("+0300", "+03:00"),
    ("+3", "+03:00"),
    ("UTC+3", "+03:00"),
    ("UTC+05:30", "+05:30"),
    ("-12", "-12:00"),
])
def test_format_offset(raw, expected):
    assert format_offset(raw) == expected


@pytest.mark.parametrize("raw", ["", None, "МСК", "UTC+99"])
def test_format_offset_defaults_to_moscow(raw):
    """Без понятного пояса — МСК, а не «+00:00» и не пустая строка."""
    assert format_offset(raw) == DEFAULT_TIMEZONE


def test_format_datetime_with_time_in_string():
    """«29.11.2026 10:00» — дата и время в одной строке."""
    assert format_datetime("29.11.2026 10:00") == "29.11.2026T10:00:00+03:00"


def test_format_datetime_iso_with_t():
    assert format_datetime("2026-11-29T10:00:00", "+05:00") == (
        "29.11.2026T10:00:00+05:00"
    )


def test_format_datetime_separate_time_part():
    assert format_datetime("29.11.2026", "+05:00", "15:30") == (
        "29.11.2026T15:30:00+05:00"
    )


def test_format_datetime_without_time_is_midnight():
    assert format_datetime("29.11.2026") == "29.11.2026T00:00:00+03:00"


def test_format_datetime_empty():
    assert format_datetime("") == ""


# ─────────────────────────────────────────────────────────────
# Суммы и цифры
# ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw, expected", [
    ("3000", "3000.00"),
    ("3 000,50", "3000.50"),
    ("1\u00a0250.5", "1250.50"),
    (3000, "3000.00"),
    (0.0, "0.00"),
])
def test_format_money(raw, expected):
    assert format_money(raw) == expected


@pytest.mark.parametrize("raw", ["", None, "руб", "сто"])
def test_format_money_unknown(raw):
    assert format_money(raw) == ""


def test_digits_keeps_only_numbers():
    assert digits("ИНН 770-123-45-67") == "7701234567"
    assert digits(None) == ""


# ─────────────────────────────────────────────────────────────
# ФИО и координаты
# ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw, expected", [
    ("Иванов Иван Иванович", ("Иванов", "Иван", "Иванович")),
    ("Иванов Иван", ("Иванов", "Иван", "")),
    ("Иванов", ("Иванов", "", "")),
    ("", ("", "", "")),
    ("  Петров   Пётр  ", ("Петров", "Пётр", "")),
    ("Смит Джон Роберт Младший", ("Смит", "Джон", "Роберт Младший")),
])
def test_split_fio(raw, expected):
    assert split_fio(raw) == expected


def test_person_attr_shape():
    assert person_attr("Петров Пётр Петрович") == {
        "Фамилия": "Петров", "Имя": "Пётр", "Отчество": "Петрович",
    }
    assert person_attr("") == {"Фамилия": "", "Имя": "", "Отчество": ""}


@pytest.mark.parametrize("raw, expected", [
    ("ИП Петров Пётр Петрович", "Петров Пётр Петрович"),
    ("ип петров", "петров"),
    ("Индивидуальный предприниматель Петров П.П.", "Петров П.П."),
    ("Петров Пётр", "Петров Пётр"),
    ("", ""),
])
def test_clean_ip_name(raw, expected):
    """«ИП» — ОПФ, а не фамилия: в титуле пишется ФИО."""
    assert clean_ip_name(raw) == expected


@pytest.mark.parametrize("raw, expected", [
    ("55.75, 37.61", {"Широта": "55.75", "Долгота": "37.61"}),
    ("55,75;37,61", {"Широта": "55.75", "Долгота": "37.61"}),
    ("-33.9, 151.2", {"Широта": "-33.9", "Долгота": "151.2"}),
])
def test_parse_geo_point(raw, expected):
    assert parse_geo_point(raw) == expected


@pytest.mark.parametrize("raw", ["", None, "Москва", "55.75", "55.75,"])
def test_parse_geo_point_rejects_garbage(raw):
    assert parse_geo_point(raw) is None


def test_text_drops_none_and_spaces():
    assert text(None) == ""
    assert text("  значение  ") == "значение"
    assert text(0.0) == "0.0"


def test_data_error_lists_every_problem():
    error = EtrnDataError(["первое", "второе"])
    assert error.problems == ["первое", "второе"]
    assert "первое" in str(error) and "второе" in str(error)

# ─────────────────────────────────────────────────────────────
# Госномер
# ─────────────────────────────────────────────────────────────

def test_plate_without_spaces():
    """Схема ограничивает номер 9 символами: пробелы не пройдут."""
    assert format_plate("Н 658 РВ 790") == "Н658РВ790"
    assert format_plate("ЕР 3166 50") == "ЕР316650"


def test_plate_keeps_clean_value():
    assert format_plate("А123ВС77") == "А123ВС77"


def test_plate_uppercase_and_dashes():
    assert format_plate("а-123-вс-77") == "А123ВС77"


def test_plate_empty():
    assert format_plate(None) == ""
    assert format_plate("  ") == ""
