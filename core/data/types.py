#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Типизированные словари данных договора (PLAN-A, S5.2).

Зачем
-----
`ContractData` хранит блоки договора обычными словарями: перевозчик,
заказчик, водитель, условия, машины, точки маршрута. Опечатка в имени
ключа (`data["carrier"]["innn"]`) раньше не ловилась ничем: поле просто
оказывалось пустым уже в готовом договоре.

`TypedDict` описывает ФАКТИЧЕСКИЙ состав ключей, который собирают вкладки
формы, читают генератор и валидатор и сохраняет база. Блоки — неполные
(`total=False`): старые записи и распознавание приносят частичные данные,
и это нормально. Значения — те, что кладёт форма (`str`, `int`, `float`;
`None` у необязательных ссылок). Сырые данные распознавания могут не
совпасть по типу значения: `TypedDict` проверяет ИМЕНА ключей, значения
по-прежнему приводит код (`str(...)`, `float(...)`).

Где применяется
---------------
`ContractData.to_generator_dict()` возвращает `ContractDict` — словарь
генератора: плоские `tractor`/`trailer`, точки маршрута внутри `contract`.

Поля самого `ContractData` намеренно остаются `Dict[str, Any]`: их читают
`core/validation/validator.py`, `core/contracts/perevozka/generator.py` и
`fields.py` через параметры `Dict[str, Any]`, а `TypedDict` с `dict[str, Any]`
несовместим (словарь изменяемый, TypedDict — нет). Эти файлы шаг S5.2
трогать не вправе (AGENTS §4: validator — «Ask first», perevozka — «Never»).

Блок «price»
------------
Отдельного ключа `price` в данных нет: сумма, ставка НДС, предоплата и
срок оплаты лежат прямо в блоке `contract`. Их описывает `PriceDict`;
полный блок условий — `ContractTermsDict`, который его наследует.
"""

from __future__ import annotations

from typing import TypedDict

__all__ = [
    "ContractDict",
    "ContractTermsDict",
    "DriverDict",
    "PartyDict",
    "PointDict",
    "PriceDict",
    "VehicleDict",
]


class PointDict(TypedDict):
    """
    Точка маршрута (погрузка или выгрузка).

    `_as_point_list` в `contract_data.py` всегда кладёт все четыре ключа
    строками, поэтому здесь они обязательные.
    """

    name: str
    address: str
    date: str
    time_window: str


class PartyDict(TypedDict, total=False):
    """Организация или ИП — перевозчик либо заказчик."""

    # Реквизиты и наименования (вкладки «Перевозчик» / «Заказчик», БД).
    full_name: str
    short_name: str
    inn: str
    kpp: str
    ogrn: str
    legal_address: str
    actual_address: str
    bank_account: str
    bik: str
    correspondent_account: str
    bank_name: str
    director_name: str
    director_position: str
    phone: str
    email: str
    # Признаки стороны и основание полномочий подписанта.
    entity_type: str
    basis: str
    carrier_type: str
    vat_rate: str
    # Лицензия перевозчика.
    license_number: str
    license_date: str
    # Служебные поля записи справочника.
    id: int
    is_deleted: int
    created_at: str


class DriverDict(TypedDict, total=False):
    """Водитель: документ, удостоверяющий личность, ВУ и привязка к перевозчику."""

    full_name: str
    birth_date: str
    birth_place: str
    document_type: str
    document_country: str
    passport_series: str
    passport_number: str
    passport_issue_date: str
    document_expiry_date: str
    passport_issuer: str
    passport_code: str
    registration_address: str
    license_series: str
    license_number: str
    license_issue_date: str
    license_expiry_date: str
    license_categories: str
    phone: str
    inn: str
    default_carrier_id: int | None
    # Служебные поля записи справочника.
    id: int
    is_deleted: int
    created_at: str


class VehicleDict(TypedDict, total=False):
    """
    Машина: перевозимое авто, тягач или полуприцеп.

    `year` — число у перевозимых машин (0 — «не указан»), строка у тягача
    и полуприцепа (вкладка отдаёт год строкой). Ссылки на адреса — `id`
    записи справочника или `None`, если точка введена вручную.
    """

    vin: str
    brand_model: str
    plate_number: str
    year: int | str
    color: str
    vehicle_type: str
    mass: str
    loading_index: int
    unloading_index: int
    loading_address: str
    unloading_address: str
    loading_address_id: int | None
    unloading_address_id: int | None


class PriceDict(TypedDict, total=False):
    """
    Цена договора и условия оплаты — часть блока `contract`.

    Отдельного блока `price` нет: эти ключи лежат рядом с номером, датой
    и маршрутом, поэтому `ContractTermsDict` наследует `PriceDict`.
    """

    vat_rate: str
    vat_rate_num: float
    price_input: float
    price_with_vat: float
    price_without_vat: float
    vat_amount: float
    sum_total: float
    sum_wo_vat: float
    sum_vat: float
    prepayment_amount: float
    prepayment_percent: float
    prepayment_mode: str
    payment_days: int


class ContractTermsDict(PriceDict, total=False):
    """Блок `contract`: шапка договора, маршрут, плановые даты и цена."""

    number: str
    date: str
    route: str
    loadings: list[PointDict]
    unloadings: list[PointDict]
    # Исторические плоские поля маршрута (старые записи и распознавание).
    loading_address: str
    loading_date: str
    loading_time_window: str
    loading_name: str
    unloading_address_1: str
    unloading_address_2: str
    unloading_date: str
    unloading_time_window: str
    unloading_name_1: str
    unloading_name_2: str
    # Форма сторон и плановые даты.
    entity_type: str
    carrier_type: str
    special_conditions: str
    loading_plan_date: str
    loading_plan_time_from: str
    loading_plan_time_to: str
    loading_plan_time_full: str
    unloading_plan_date: str
    loading_plan_auto: bool
    unloading_plan_auto: bool
    route_auto: bool
    # Поля журнала/базы и снимка формы.
    contract_number: str
    contract_date: str
    start_date: str
    end_date: str
    currency: str
    contract_type: str
    city: str
    form_data: str
    ride_folder: str
    driver_id: int | None
    customer_id: int | None
    carrier_id: int | None


class ContractDict(TypedDict, total=False):
    """
    Словарь договора для генератора — то, что возвращает
    `ContractData.to_generator_dict()` и принимает `ContractData.coerce`.

    Блоки необязательные: `coerce` принимает и частичные данные.
    """

    driver: DriverDict
    carrier: PartyDict
    customer: PartyDict
    vehicles: list[VehicleDict]
    tractor: VehicleDict
    trailer: VehicleDict
    contract: ContractTermsDict
    loadings: list[PointDict]
    unloadings: list[PointDict]
    city: str
    driver_id: int | None
    customer_id: int | None
    carrier_id: int | None
