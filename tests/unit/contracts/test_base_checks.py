# -*- coding: utf-8 -*-
"""Тесты общих проверок (ETRN-55, core/contracts/base_checks.py).

«Экспедиторство» и «Разовая аренда» используют одни и те же правила точек,
маршрута, машин и сумм НДС; тесты проверяют сами правила, а не типы.
"""

from __future__ import annotations

import pytest

from core.contracts.base_checks import (
    VIN_PATTERN,
    check_cargo_vehicles,
    check_point_addresses,
    check_point_limit,
    check_route_text,
    check_vat_sums,
    point_has_content,
)
from core.validation.validator import ValidationReport


def report() -> ValidationReport:
    return ValidationReport()


# ── точки ──────────────────────────────────────────────────────────────

def test_point_has_content_only_time_fields():
    assert point_has_content({"date": "2026-09-24"})
    assert point_has_content({"time_window": "09:00-18:00"})
    assert point_has_content({"time_from": "09:00"})
    assert not point_has_content({"address": "Москва"})


def test_point_without_address_is_warning_only_when_filled():
    """Пустая строка таблицы — не точка; дата без адреса — замечание."""
    ok = report()
    check_point_addresses(ok, [{"address": "Москва"}])
    assert not ok.errors and not ok.warnings

    empty_row = report()
    check_point_addresses(empty_row, [{"address": ""}])
    assert not empty_row.warnings

    dated = report()
    check_point_addresses(dated, [{"address": ""}, {"date": "2026-09-24"}])
    assert dated.warnings == ["Точка №2: адрес пуст"]


def test_point_limit_counts_only_overflow():
    under = report()
    check_point_limit(under, [{}] * 10, "погрузки", 10)
    assert not under.warnings

    over = report()
    check_point_limit(over, [{}] * 12, "погрузки", 10)
    assert over.warnings == [
        "Точек погрузки 12 — в бланк помещается 10, лишние в договор не попадут"
    ]


# ── маршрут ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("route", ["Москва — Калуга", "Москва - Калуга",
                                   "Москва – Калуга"])
def test_route_with_dash_is_silent(route):
    r = report()
    check_route_text(r, route, mismatch_message="плохой маршрут")
    assert not r.errors and not r.warnings


def test_route_without_dash_is_warning():
    r = report()
    check_route_text(r, "Москва Калуга", mismatch_message="плохой маршрут")
    assert r.warnings == ["плохой маршрут"]


def test_empty_route_reports_only_with_message():
    silent = report()
    check_route_text(silent, "", mismatch_message="плохой маршрут")
    assert not silent.errors and not silent.warnings

    loud = report()
    check_route_text(loud, "", missing_message="Не указан маршрут")
    assert loud.errors == ["Не указан маршрут"]


# ── машины груза ───────────────────────────────────────────────────────

def test_cargo_requires_at_least_one_vehicle():
    r = report()
    check_cargo_vehicles(r, [], empty_message="Добавьте машину")
    assert r.errors == ["Добавьте машину"]


def test_cargo_vin_checks():
    r = report()
    check_cargo_vehicles(
        r,
        [{"vin": "EC3TEUMB0T0002608"}, {"vin": ""}, {"vin": "КРИВОЙ"}],
        empty_message=None,
        max_cars=2,
    )

    assert "Машина №2: не заполнен VIN" in r.errors
    assert "Машина №3: VIN не похож на стандартный" in r.warnings
    assert any("Машин 3 — в бланк помещается 2" in w for w in r.warnings)


def test_cargo_vin_may_be_warning_for_other_type():
    r = report()
    check_cargo_vehicles(r, [{"vin": ""}], missing_vin_is_error=False)
    assert not r.errors and not r.warnings


def test_vin_pattern():
    assert VIN_PATTERN.match("EC3TEUMB0T0002608")
    assert not VIN_PATTERN.match("EC3TEUMB0T000260")   # 16 символов
    assert not VIN_PATTERN.match("EC3TEUMB0T000260O")  # буква O запрещена


# ── суммы НДС ──────────────────────────────────────────────────────────

def test_vat_free_with_vat_amount_is_warning():
    r = report()
    check_vat_sums(r, rate_num=0.0, vat_free=True, vat_amount=1000.0)
    assert r.warnings == ["Ставка «Без НДС», но в данных есть сумма НДС — проверьте"]


def test_rate_without_vat_amount_is_warning():
    r = report()
    check_vat_sums(r, rate_num=22.0, vat_free=False, vat_amount=0.0)
    assert r.warnings == ["Ставка НДС 22%, а сумма НДС нулевая — проверьте"]


def test_unknown_sums_are_silent():
    """Сумм НДС в данных нет — проверять нечего."""
    r = report()
    check_vat_sums(r, rate_num=22.0, vat_free=False, vat_amount=0.0,
                   known=False)
    assert not r.warnings


def test_correct_vat_sums_are_silent():
    for rate, free, amount in ((22.0, False, 39666.0), (0.0, True, 0.0),
                               (5.0, False, 12845.0)):
        r = report()
        check_vat_sums(r, rate_num=rate, vat_free=free, vat_amount=amount)
        assert not r.warnings, (rate, free, amount)
