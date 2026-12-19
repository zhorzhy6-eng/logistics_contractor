# -*- coding: utf-8 -*-
"""Общий блок «стоимость и НДС» (ETRN-57, core/data/price_block.py).

Проверяются правила, которые раньше были продублированы у аренды и
перевозки: разбор ставки, «НДС в том числе», восстановление итога из
старой базы, срок оплаты.
"""

from __future__ import annotations

import pytest

from core.data.price_block import (
    MAX_VAT_RATE,
    build_price_block,
    format_rate,
    payment_days,
    prepayment_values,
    rate_number,
    resolve_rate,
    to_float,
)
from core.data.vat import (
    DEFAULT_VAT_RATE,
    VAT_FREE,
    VAT_RATES,
    normalize_vat_rate,
    vat_rate_number,
)


# ── числа и ставки ─────────────────────────────────────────────────────

@pytest.mark.parametrize(("value", "expected"), [
    (180300, 180300.0),
    ("221 099,18", 221099.18),
    ("221\u00a0099,18", 221099.18),
    ("22%", 22.0),
    ("1.234.567", 1234567.0),
    ("", None),
    ("   ", None),
    (None, None),
    ("мусор", None),
    (True, None),
    (False, None),
])
def test_to_float(value, expected):
    assert to_float(value) == expected


def test_to_float_default_only_for_unparsed():
    assert to_float("мусор", default=0.0) == 0.0
    assert to_float("0", default=7.0) == 0.0


#: Нефинитные значения: строки и уже готовые float — всё это не число.
NON_FINITE_VALUES = [
    "nan", "NaN", "inf", "-inf", "Infinity", "1e309",
    float("nan"), float("inf"), float("-inf"),
]


@pytest.mark.parametrize("value", NON_FINITE_VALUES)
def test_to_float_non_finite_is_default(value):
    """«nan»/«inf» — мусор: to_float отдаёт default, а не NaN/бесконечность."""
    assert to_float(value) is None
    assert to_float(value, default=0.0) == 0.0


@pytest.mark.parametrize(("value", "expected"), [
    ("22%", 22.0),
    (22, 22.0),
    (0, 0.0),
    (MAX_VAT_RATE + 1, None),
    (-1, None),
    ("", None),
    (None, None),
    ("мусор", None),
])
def test_rate_number(value, expected):
    assert rate_number(value) == expected


@pytest.mark.parametrize("value", NON_FINITE_VALUES)
def test_rate_number_non_finite_is_none(value):
    """Нефинитное значение — не ставка: None, а не nan/бесконечность."""
    assert rate_number(value) is None


@pytest.mark.parametrize(("number", "expected"), [
    (22.0, "22%"),
    (0.0, "0%"),
    (7.5, "7.5%"),
])
def test_format_rate(number, expected):
    assert format_rate(number) == expected


@pytest.mark.parametrize(("rate", "number", "expected"), [
    ("22%", None, ("22%", 22.0)),
    ("5%", 5, ("5%", 5.0)),
    ("Без НДС", 0, (VAT_FREE, 0.0)),
    (None, 7, ("7%", 7.0)),
    (None, None, (DEFAULT_VAT_RATE, 22.0)),
    ("20%", None, (DEFAULT_VAT_RATE, 22.0)),   # устаревшая ставка
    ("20%", 5, ("5%", 5.0)),                  # число точнее мусора в строке
])
def test_resolve_rate(rate, number, expected):
    assert resolve_rate(rate, number) == expected


@pytest.mark.parametrize(("rate", "number", "expected"), [
    ("5%", 22, ("5%", 5.0)),
    ("22%", 5, ("22%", 22.0)),
    ("10%", 22, ("10%", 10.0)),
    ("0%", 22, ("0%", 0.0)),
    ("Без НДС", 1, (VAT_FREE, 0.0)),
    ("5%", None, ("5%", 5.0)),
    ("Без НДС", None, (VAT_FREE, 0.0)),
])
def test_resolve_rate_valid_string_beats_conflicting_number(rate, number, expected):
    """Валидная строка vat_rate важнее числа vat_rate_num (S4.1, дефект D1)."""
    result = resolve_rate(rate, number)
    assert result == expected
    assert result[1] == vat_rate_number(result[0])


@pytest.mark.parametrize("default", VAT_RATES)
def test_resolve_rate_default_keeps_label(default):
    """Ставка по умолчанию — тоже подпись: «Без НДС» не превращается в «0%»."""
    assert resolve_rate(None, None, default=default) == (
        default, vat_rate_number(default)
    )


@pytest.mark.parametrize("default, expected", [
    ("без ндс", "Без НДС"),
    (" 0 ", "0%"),
    ("22", "22%"),
])
def test_resolve_rate_default_normalizes_label(default, expected):
    """Регистр и пробелы в default не теряют известную подпись ставки."""
    assert resolve_rate("20%", "nan", default=default) == (
        expected, vat_rate_number(expected)
    )


# ── срок оплаты ────────────────────────────────────────────────────────

@pytest.mark.parametrize(("value", "expected"), [
    (45, 45),
    ("45 дн.", 45),
    ("30", 30),
    (0, None),
    (-5, None),
    ("", None),
    ("мусор", None),
])
def test_payment_days(value, expected):
    assert payment_days(value) == expected


@pytest.mark.parametrize("value", NON_FINITE_VALUES)
def test_payment_days_non_finite_is_none(value):
    """«nan»/«inf» — мусор, а не срок: None без ValueError/OverflowError."""
    assert payment_days(value) is None


# ── блок contract ──────────────────────────────────────────────────────

def test_block_from_total_computes_vat_included():
    """«НДС в том числе»: итог главный, база и налог из него."""
    contract = build_price_block(total=219966.0, vat_rate="22%")

    assert contract["vat_rate"] == "22%"
    assert contract["vat_rate_num"] == 22.0
    assert contract["price_with_vat"] == 219966.0
    assert contract["price_without_vat"] == 180300.0
    assert contract["vat_amount"] == 39666.0
    # Исторические имена сумм документа
    assert contract["sum_total"] == 219966.0
    assert contract["sum_wo_vat"] == 180300.0
    assert contract["sum_vat"] == 39666.0


def test_block_restores_total_from_old_base():
    """Старая запись хранит только базу — итог восстанавливается по ставке."""
    contract = build_price_block(base=180300.0, vat_rate="22%")

    assert contract["price_with_vat"] == 219966.0
    assert contract["price_without_vat"] == 180300.0


def test_block_valid_rate_string_wins_over_conflicting_number():
    """Подпись и расчёт — по строке «5%», а не по числу 22 (S4.1, дефект D1)."""
    contract = build_price_block(total=100000, vat_rate="5%", vat_rate_num=22)

    assert contract["vat_rate"] == "5%"
    assert contract["vat_rate_num"] == 5.0
    assert contract["price_with_vat"] == 100000.0
    assert contract["price_without_vat"] == 95238.10
    assert contract["vat_amount"] == 4761.90
    assert contract["sum_wo_vat"] == 95238.10
    assert contract["sum_vat"] == 4761.90


def test_block_vat_free_string_wins_over_conflicting_number():
    """«Без НДС» важнее числа 1: ставка 0 %, налог 0 и база равна итогу."""
    contract = build_price_block(total=100000, vat_rate="Без НДС", vat_rate_num=1)

    assert contract["vat_rate"] == VAT_FREE
    assert contract["vat_rate_num"] == 0.0
    assert contract["price_without_vat"] == 100000.0
    assert contract["vat_amount"] == 0.0


def test_block_invalid_rate_string_still_falls_back_to_number():
    """Невалидная строка («20%») число не перекрывает — оно запасной источник."""
    contract = build_price_block(total=100000, vat_rate="20%", vat_rate_num=5)

    assert contract["vat_rate"] == "5%"
    assert contract["vat_rate_num"] == 5.0
    assert contract["price_without_vat"] == 95238.10
    assert contract["vat_amount"] == 4761.90


def test_block_ignores_non_finite_values():
    """Нефинитные ставка и срок — как отсутствие данных, без nan/исключений."""
    contract = build_price_block(
        total=100000.0, vat_rate="nan", vat_rate_num="inf", days="nan",
    )

    assert contract["vat_rate"] == DEFAULT_VAT_RATE
    assert contract["vat_rate_num"] == 22.0
    assert contract["price_without_vat"] == 81967.21
    assert contract["vat_amount"] == 18032.79
    assert "payment_days" not in contract


def test_block_non_finite_total_has_no_amounts():
    """Нефинитный итог — «нет данных»: суммы не выдумываются."""
    contract = build_price_block(total=float("nan"), vat_rate="22%")

    assert "price_with_vat" not in contract
    assert "vat_amount" not in contract
    assert contract["vat_rate"] == "22%"


def test_block_single_sum_has_no_vat_keys():
    """«ИП без НДС»: одна сумма, ставка нулевая, полей НДС нет."""
    contract = build_price_block(total=100000.0, vat_rate="22%",
                                 single_sum=True)

    assert contract["price_with_vat"] == 100000.0
    assert contract["price_without_vat"] == 100000.0
    assert contract["vat_amount"] == 0.0
    assert contract["vat_rate"] == "0%"
    assert contract["vat_rate_num"] == 0.0
    assert "sum_vat" not in contract and "sum_wo_vat" not in contract


def test_zero_total_is_value_only_when_asked():
    """Форма: ноль — значение (суммы 0.00); старая запись: ноля нет."""
    form = build_price_block(total=0.0, vat_rate="22%", zero_is_value=True)
    assert form["price_with_vat"] == 0.0
    assert form["vat_amount"] == 0.0

    legacy = build_price_block(total=0.0, vat_rate="22%")
    assert "price_with_vat" not in legacy
    assert legacy["vat_rate"] == "22%", "ставка остаётся, суммы не выдумываются"


def test_block_days_and_special_conditions():
    contract = build_price_block(
        total=1000.0, vat_rate="Без НДС", days="45 дн.",
        special_conditions="  Погрузка за счёт Арендодателя  ",
        single_sum=True,
    )

    assert contract["payment_days"] == 45
    assert contract["special_conditions"] == "Погрузка за счёт Арендодателя"

    empty = build_price_block(total=1000.0, days=0, special_conditions="   ")
    assert "payment_days" not in empty
    assert "special_conditions" not in empty


# ── предоплата ─────────────────────────────────────────────────────────

@pytest.mark.parametrize(("total", "amount", "percent", "expected"), [
    (100000.0, 30000.0, None, (30000.0, 30.0)),
    (100000.0, None, 30.0, (30000.0, 30.0)),
    (100000.0, 0.0, 0.0, (0.0, 0.0)),
    (0.0, 5000.0, None, (5000.0, 0.0)),
    (100000.0, "100 000", None, (100000.0, 100.0)),
    (100000.0, -5.0, None, (0.0, 0.0)),
])
def test_prepayment_values(total, amount, percent, expected):
    assert prepayment_values(total, amount, percent) == expected


def test_block_writes_prepayment_only_when_set():
    with_pay = build_price_block(total=100000.0, vat_rate="22%",
                                 prepayment_amount=30000.0)
    assert with_pay["prepayment_amount"] == 30000.0
    assert with_pay["prepayment_percent"] == 30.0

    without = build_price_block(total=100000.0, vat_rate="22%")
    assert "prepayment_amount" not in without
    assert "prepayment_percent" not in without


def test_block_prepayment_in_single_sum_variant():
    """«Без НДС»: предоплата тоже считается от единственной суммы."""
    contract = build_price_block(total=50000.0, vat_rate="Без НДС",
                                 single_sum=True, prepayment_percent=50.0)
    assert contract["prepayment_amount"] == 25000.0
    assert contract["prepayment_percent"] == 50.0
