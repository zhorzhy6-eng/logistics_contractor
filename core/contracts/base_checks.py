# -*- coding: utf-8 -*-
"""
Общие проверки данных договора, не зависящие от типа.

Здесь только то, что одинаково у перевозки, разовой аренды ТС и клиентских
типов: адреса и «хвосты» точек маршрута, похожесть текста маршрута на
«откуда — куда», машины таблицы груза (VIN) и согласованность сумм НДС.
Модуль не знает ни Qt, ни шаблонов, ни БД: на вход — обычные словари, на
выход — сообщения в `ValidationReport`.

Зачем отдельный модуль
----------------------
До этого правила жили в приватном валидаторе аренды, а «Экспедиторство»
их не видело: точки и маршрут там проверял только старый
`core/validation/validator.py` (наличие списков и непустой маршрут), а
суммы НДС не проверялись вовсе. Дублировать правила по типам нельзя —
они расходятся (так уже было с валидацией точек). Общий модуль — одно
место правки для всех типов; тип решает только, считать находку ошибкой
или замечанием.
"""

import re
from typing import Any, Mapping, Optional, Sequence

from core.validation.validator import ValidationReport

__all__ = [
    "ROUTE_DASHES",
    "VIN_PATTERN",
    "check_cargo_vehicles",
    "check_point_addresses",
    "check_point_limit",
    "check_route_text",
    "check_vat_sums",
    "point_has_content",
    "text",
]

#: Разделители, которыми операторы пишут маршрут «откуда — куда».
ROUTE_DASHES = ("—", "–", "-")

#: VIN: 17 символов ISO 3779, без букв I, O, Q (как в общем валидаторе).
VIN_PATTERN = re.compile(r"^[A-HJ-NPR-Z0-9]{17}$")


def text(value: Any) -> str:
    """Значение строкой без пробелов по краям (None → пустая строка)."""
    return "" if value is None else str(value).strip()


def point_has_content(point: Mapping[str, Any]) -> bool:
    """
    Есть ли у точки хоть что-то, кроме адреса.

    Точка с датой или временем и без адреса — недозаполненная строка: в
    документе печатается адрес, и место останется пустым. Полностью пустые
    строки таблиц точками не считаются.
    """
    return any(
        text(point.get(key))
        for key in ("date", "time_from", "time_to", "time_window")
    )


def check_point_addresses(report: ValidationReport,
                          points: Sequence[Mapping[str, Any]],
                          label: str = "Точка") -> None:
    """
    Адрес в каждой точке: пустой адрес при заполненной дате — замечание.

    Наличие хотя бы одной точки проверяет сам тип (у перевозки и аренды
    разные формулировки), здесь только «в строке нет адреса».
    """
    for number, point in enumerate(points, 1):
        if text(point.get("address")):
            continue
        if point_has_content(point):
            report.warnings.append(f"{label} №{number}: адрес пуст")


def check_point_limit(report: ValidationReport,
                      points: Sequence[Mapping[str, Any]],
                      title: str,
                      max_points: int) -> None:
    """Больше точек, чем помещается в бланк, — замечание с числом лишних."""
    if len(points) > max_points:
        report.warnings.append(
            f"Точек {title} {len(points)} — в бланк помещается "
            f"{max_points}, лишние в договор не попадут"
        )


def check_route_text(report: ValidationReport,
                     route: Any,
                     *,
                     missing_message: Optional[str] = None,
                     mismatch_message: Optional[str] = None,
                     dashes: Sequence[str] = ROUTE_DASHES) -> None:
    """
    Текст маршрута: заполнен и похож на «откуда — куда».

    :param missing_message: сообщение об ошибке, если маршрута нет; None —
        тип проверяет пустоту сам (у перевозки своя формулировка).
    :param mismatch_message: замечание, если в маршруте нет разделителя;
        None — не проверять.
    """
    value = text(route)
    if not value:
        if missing_message:
            report.errors.append(missing_message)
        return
    if mismatch_message and not any(dash in value for dash in dashes):
        report.warnings.append(mismatch_message)


def check_cargo_vehicles(
    report: ValidationReport,
    vehicles: Sequence[Mapping[str, Any]],
    *,
    empty_message: Optional[str] = None,
    item_title: str = "Машина",
    missing_vin_is_error: bool = True,
    max_cars: Optional[int] = None,
) -> None:
    """
    Машины груза: хотя бы одна, у каждой VIN стандартной длины.

    Тягач и прицеп в `vehicles` попадать не должны — их отсекает тип
    (у аренды это `NON_CARGO_VEHICLE_TYPES`, у перевозки их нет в списке).
    """
    if not vehicles:
        if empty_message:
            report.errors.append(empty_message)
        return

    if max_cars is not None and len(vehicles) > max_cars:
        report.warnings.append(
            f"Машин {len(vehicles)} — в бланк помещается {max_cars}, "
            f"лишние в договор не попадут"
        )

    for number, vehicle in enumerate(vehicles, 1):
        vin = text(vehicle.get("vin")).upper()
        if not vin:
            if missing_vin_is_error:
                report.errors.append(f"{item_title} №{number}: не заполнен VIN")
            continue
        if not VIN_PATTERN.match(vin):
            report.warnings.append(
                f"{item_title} №{number}: VIN не похож на стандартный"
            )


def check_vat_sums(report: ValidationReport,
                   *,
                   rate_num: float,
                   vat_free: bool,
                   vat_amount: float,
                   known: bool = True,
                   hint: str = "проверьте") -> None:
    """
    Суммы НДС ↔ ставка: «Без НДС» с налогом и ставка без налога.

    :param known: False — суммы НДС в данных нет вовсе (например, старая
        запись без итога с НДС): тогда «нулевой НДС» не приговор, проверять
        нечего.
    :param hint: « — проверьте» по умолчанию; у типа может быть свой текст.
    """
    if not known:
        return

    suffix = f" — {hint}" if hint else ""

    if vat_amount > 0 and vat_free:
        report.warnings.append(
            f"Ставка «Без НДС», но в данных есть сумма НДС{suffix}"
        )
    elif vat_amount <= 0 and rate_num > 0:
        report.warnings.append(
            f"Ставка НДС {rate_num:g}%, а сумма НДС нулевая{suffix}"
        )
