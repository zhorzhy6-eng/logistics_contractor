#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Сборка данных титула грузоотправителя (Т1) из заявки и справочников.

Между окном и ядром
-------------------
Ядро (``core/etrn``) принимает готовый словарь и не знает ни про
``ContractData``, ни про базу. Здесь — переходник: берёт заявку, машины и
записи справочника адресов и раскладывает их по блокам титула.

Роли
----
``role="expeditor"`` — мы экспедитор: грузоотправитель в титуле наша
организация (``@ГОЭксп="1"``), заказчик — клиент из заявки.
``role="shipper"`` — мы грузоотправитель: заказчик в титул не попадает.

Своя организация
----------------
Её реквизитов в форме нет: заявка описывает перевозчика и заказчика.
Поэтому ``own_org`` передаётся снаружи (окно хранит профиль организации).
Телефон, подписант и идентификатор участника берутся оттуда же.

Чего сервис не делает
---------------------
Не ходит в сеть, не пишет файлы и не генерирует XML: он только собирает
словарь. Ошибки данных ловит ``core.etrn.t1.validate`` — один список
проблем на все блоки, чтобы оператор правил форму за один проход.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from core.data.contract_data import ContractData
from core.etrn.participants import (
    known_participant_id,
    placeholder_participant_id,
)

logger = logging.getLogger("services.etrn")

#: Интервал времени в окне точки: «09:00-20:00», «с 8:00 до 20:00».
_TIME_RANGE_RE = re.compile(
    r"(\d{1,2}[:.]\d{1,2})\s*(?:-|–|—|до)\s*(\d{1,2}[:.]\d{1,2})"
)
_ONE_TIME_RE = re.compile(r"(\d{1,2}[:.]\d{1,2})")

#: Поля адреса, которые переносятся из записи справочника.
_ADDRESS_KEYS = (
    "postal_code", "region_code", "region", "area", "city", "settlement",
    "street", "house", "block", "flat", "fias_id", "timezone",
)


def _text(value: Any) -> str:
    """Строка без None и пробелов (0.0 == falsy — поэтому явно str)."""
    return "" if value is None else str(value).strip()


def split_time_window(value: Any) -> tuple[str, str]:
    """
    «09:00-20:00» / «с 8:00 до 20:00» → («09:00», «20:00»).

    Одно время («10:00») отдаётся и началом, и концом: в титул попадёт
    одинаковое время прибытия и убытия, а не выдуманный интервал.
    """
    raw = _text(value)
    if not raw:
        return "", ""
    match = _TIME_RANGE_RE.search(raw)
    if match:
        return match.group(1).replace(".", ":"), match.group(2).replace(".", ":")
    match = _ONE_TIME_RE.search(raw)
    if match:
        single = match.group(1).replace(".", ":")
        return single, single
    return "", ""


def party_from(
    source: Dict[str, Any],
    address_of: Optional[Callable[[str], Optional[Dict[str, Any]]]] = None,
) -> Dict[str, Any]:
    """
    Реквизиты организации из формы/справочника → блок участника титула.

    Наименование берётся полное: в титуле печатается как в ЕГРЮЛ.
    ``director_name``/``director_position`` нужны только подписанту.
    Адрес берётся из поля ``address`` (готовая структура) или из
    ``legal_address`` строкой — так его отдают карточки справочника.
    """
    source = source or {}
    address = source.get("address")
    if not isinstance(address, dict):
        address = {}
    if not address:
        raw = _text(source.get("legal_address")) or _text(source.get("actual_address"))
        address = address_from(raw, _lookup(address_of, raw))
    return {
        "name": _text(source.get("full_name")) or _text(source.get("name")),
        "inn": _text(source.get("inn")),
        "kpp": _text(source.get("kpp")),
        "ogrn": _text(source.get("ogrn")),
        "entity_type": _text(source.get("entity_type")),
        "phone": _text(source.get("phone")),
        "email": _text(source.get("email")),
        "director_name": _text(source.get("director_name")),
        "director_position": _text(source.get("director_position")),
        "address": address,
    }


def address_from(
    text: str,
    record: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Адрес точки: структура из справочника + строка как запасной вариант.

    ``record`` — запись ``address_book`` (после обогащения DaData в ней
    есть индекс, код региона, улица и дом). Если обогащения не было,
    остаётся строка — ядро соберёт ``АдрИнф``/``АдресИнф`` вместо
    ``АдрРФ``/``АдресРФ``.
    """
    record = record or {}
    address: Dict[str, Any] = {
        "text": _text(text) or _text(record.get("address")),
    }
    for key in _ADDRESS_KEYS:
        value = _text(record.get(key))
        if value:
            address[key] = value
    return address


def _lookup(
    address_of: Optional[Callable[[str], Optional[Dict[str, Any]]]],
    address: str,
) -> Dict[str, Any]:
    """Запись справочника по адресу (или пустой словарь)."""
    if not callable(address_of) or not address:
        return {}
    try:
        return address_of(address) or {}
    except Exception as exc:  # noqa: BLE001 — справочник не должен ронять сборку
        logger.warning("Справочник адресов: ошибка поиска (%s)",
                       type(exc).__name__)
        return {}


def _point_index(value: Any, points: List[Dict[str, Any]]) -> int:
    """
    Индекс выбранной точки (0-based) по значению из окна.

    В интерфейсе точки нумеруются с 1, ноль означает «первая». Выход за
    границы не ломает сборку: берётся первая точка.
    """
    if not points:
        return 0
    try:
        index = int(str(value).strip() or "0")
    except (TypeError, ValueError):
        return 0
    if 1 <= index <= len(points):
        return index - 1
    return 0


def _vehicles_for_point(
    vehicles: List[Dict[str, Any]],
    point: Dict[str, Any],
    index: int,
    total_points: int = 1,
    *,
    loading_index: int = 0,
    total_loadings: int = 1,
) -> List[Dict[str, Any]]:
    """
    Машины выбранной выгрузки.

    В накладную попадают ТОЛЬКО машины этой выгрузки. Машина без указания
    выгрузки при нескольких салонах не идёт никуда: иначе она оказывается
    во всех накладных сразу (дефект 07.12.2026: 12 машин в первой накладной
    и по 2–3 в остальных). Когда салон один, все машины идут в него.
    """
    if not point or not vehicles:
        return vehicles
    multiple_unloadings = total_points > 1
    multiple_loadings = total_loadings > 1
    if not multiple_unloadings and not multiple_loadings:
        return vehicles
    point_id = _text(point.get("address_id"))
    selected: List[Dict[str, Any]] = []
    for vehicle in vehicles:
        try:
            vehicle_index = int(vehicle.get("unloading_index") or 0)
        except (TypeError, ValueError):
            vehicle_index = 0
        vehicle_id = _text(vehicle.get("unloading_address_id"))
        try:
            vehicle_loading = int(vehicle.get("loading_index") or 0)
        except (TypeError, ValueError):
            vehicle_loading = 0
        if multiple_unloadings:
            if vehicle_index and vehicle_index != index + 1:
                continue
            if vehicle_id and point_id and vehicle_id != point_id:
                continue
            if not vehicle_index and not vehicle_id:
                # Выгрузка не указана — в накладной не участвует.
                continue
        if multiple_loadings:
            if vehicle_loading != loading_index + 1:
                continue
        selected.append(vehicle)
    return selected


def _cargo_items(vehicles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Перевозимые автомобили → позиции груза.

    ``НаимГруз`` — марка/модель и VIN одной строкой, как в образце
    Контура: «JETOUR DASHING EC3DLUFD2TC018297». Машина без VIN тоже
    попадает в груз — VIN для ЭТрН не обязателен, но полезен; пустое
    наименование отбрасывается, иначе ядро сообщит об ошибке данных.
    """
    items: List[Dict[str, Any]] = []
    for vehicle in vehicles:
        brand = _text(vehicle.get("brand_model"))
        vin = _text(vehicle.get("vin"))
        name = " ".join(part for part in (brand, vin) if part)
        if not name:
            continue
        items.append({
            "name": name,
            "places": 1,
            "mass": _text(vehicle.get("mass")),
            # Габариты и объём: формат пишет Габар при крупногабаритном
            # грузе и объём всегда, если он известен. В образцах Контура
            # они заполнены у половины позиций.
            "length": _text(vehicle.get("length")),
            "width": _text(vehicle.get("width")),
            "height": _text(vehicle.get("height")),
            "volume": _text(vehicle.get("volume")),
        })
    return items


def _sum_mass(items: List[Dict[str, Any]]) -> str:
    """Суммарная масса груза строкой (пусто, если масс нет)."""
    total = 0.0
    for item in items:
        try:
            total += float(_text(item.get("mass")).replace(",", ".") or 0)
        except ValueError:
            continue
    return f"{total:.2f}" if total else ""


def _vehicle_params(
    source: Dict[str, Any],
    extra: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Тягач/прицеп: данные формы + параметры из окна.

    ``owner_type`` и ``lease`` — то, чего в форме нет: тип владения
    (1–5) и основание аренды/лизинга (номер, дата, ИНН арендодателя).
    Без них титул по арендованной машине собрать нельзя: формат ждёт
    документ при владении 3, 4 и 5.
    """
    source = source or {}
    lease = extra.get("lease") or {}
    return {
        "plate": _text(source.get("plate_number")),
        "brand": _text(source.get("brand_model")),
        "type": _text(extra.get("type")),
        "capacity": _text(extra.get("capacity")),
        "volume": _text(extra.get("volume")),
        "owner_type": _text(extra.get("owner_type")),
        "lease": dict(lease) if isinstance(lease, dict) else {},
    }


def build_title_data(
    contract: ContractData,
    vehicles: List[Dict[str, Any]],
    *,
    own_org: Dict[str, Any],
    role: str = "expeditor",
    number: str = "",
    address_of: Optional[Callable[[str], Optional[Dict[str, Any]]]] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Собирает словарь для ``core.etrn.build_xml``.

    :param contract: данные заявки (ContractData)
    :param vehicles: перевозимые автомобили (vin, brand_model, mass)
    :param own_org: реквизиты нашей организации (профиль окна ЭТрН)
    :param role: ``expeditor`` (мы экспедитор) или ``shipper``
    :param number: номер ЭТрН; пусто — берётся номер заявки
    :param address_of: функция «адрес → запись справочника»
    :param extra: то, чего нет в заявке: грузоподъёмность/вместимость,
        тип ТС, точное время погрузки, реквизиты салона, подписант
    :return: словарь по схеме ``core.etrn.t1``
    """
    extra = extra or {}
    header = contract.contract or {}
    loadings = contract.loadings or []
    unloadings = contract.unloadings or []
    # Салоны из окна ЭТрН: там собран ПОЛНЫЙ список мест выгрузки (точки
    # заявки + выгрузки машин + добавленные вручную). Он заменяет список
    # заявки целиком, иначе нумерация накладных разъедется.
    manual_points = [dict(point) for point in (extra.get("unloading_points") or [])
                     if isinstance(point, dict)]
    if manual_points:
        unloadings = manual_points

    sender = party_from(own_org, address_of)
    # Идентификатор участника ЭДО: окно/профиль главнее, иначе — из
    # таблицы известных участников Контура по ИНН (иначе Контур отвечает
    # «Доступ запрещён» — дефект 11.12.2026).
    sender["id"] = (_text(own_org.get("participant_id"))
                    or known_participant_id(sender.get("inn"))
                    or placeholder_participant_id(sender.get("inn"),
                                                  sender.get("kpp")))
    sender["is_expeditor"] = role != "shipper"

    customer: Dict[str, Any] = {}
    if role != "shipper":
        # Заказчик из справочника (выбран в окне ЭТрН): запись главнее
        # карточки договора — иначе в СвЗак уходила наша организация
        # (дефект 11.12.2026).
        customer_record = extra.get("customer_record")
        if isinstance(customer_record, dict) and customer_record:
            customer = party_from(customer_record, address_of)
        else:
            customer = party_from(contract.customer or {}, address_of)
        # Телефон, ИНН и наименование могли ввести в окне: в карточке их
        # часто нет, а в Т1 они обязательны. Значение из окна главнее.
        if _text(extra.get("customer_phone")):
            customer["phone"] = _text(extra.get("customer_phone"))
        if _text(extra.get("customer_inn")):
            customer["inn"] = _text(extra.get("customer_inn"))
        if _text(extra.get("customer_name")):
            customer["name"] = _text(extra.get("customer_name"))
        # Заказчик перевозки — наша же организация (частый случай): телефон
        # уже есть в профиле, требовать его второй раз незачем.
        if (not _text(customer.get("phone"))
                and _text(customer.get("inn")) == _text(sender.get("inn"))):
            customer["phone"] = _text(sender.get("phone"))
        customer["basis"] = {
            "doc_name": "заявка",
            "number": _text(extra.get("order_number")) or _text(header.get("number")),
            "date": _text(extra.get("order_date")) or _text(header.get("date")),
            "extra": _text(extra.get("order_extra")),
            "sender_inn": sender["inn"],
            "customer_inn": customer["inn"],
        }

    carrier = party_from(contract.carrier or {}, address_of)
    if _text(extra.get("carrier_phone")):
        carrier["phone"] = _text(extra.get("carrier_phone"))
    carrier["id"] = (_text(extra.get("carrier_id"))
                     or known_participant_id(carrier.get("inn"))
                     or placeholder_participant_id(carrier.get("inn"),
                                                   carrier.get("kpp")))

    # Грузополучатель — салон из выбранной точки выгрузки. В Т1 он один:
    # на несколько салонов оформляются отдельные накладные (см. окно ЭТрН,
    # кнопка «По всем выгрузкам»).
    unloading_index = _point_index(extra.get("unloading_index"), unloadings)
    unloading_point = unloadings[unloading_index] if unloadings else {}
    unloading_address = _text(unloading_point.get("address"))
    unloading_record = _lookup(address_of, unloading_address)
    # Данные салона: сначала то, что вписал оператор в окне, затем салон
    # самой точки (в ручном салоне он там), затем запись справочника.
    consignee = {
        "name": (_text(extra.get("consignee_name"))
                 or _text(unloading_point.get("salon_name"))
                 or _text(unloading_record.get("salon_name"))),
        "inn": (_text(extra.get("consignee_inn"))
                or _text(unloading_point.get("salon_inn"))
                or _text(unloading_record.get("salon_inn"))),
        "kpp": (_text(extra.get("consignee_kpp"))
                or _text(unloading_point.get("salon_kpp"))
                or _text(unloading_record.get("salon_kpp"))),
        "phone": (_text(extra.get("consignee_phone"))
                  or _text(unloading_point.get("salon_phone"))
                  or _text(unloading_record.get("salon_phone"))),
        "address": address_from(unloading_address, unloading_record),
    }
    # Идентификатор участника ЭДО в ИдФайл: окно главнее, иначе — по ИНН.
    consignee["id"] = (_text(extra.get("consignee_id"))
                       or known_participant_id(consignee.get("inn"))
                       or placeholder_participant_id(consignee.get("inn"),
                                                     consignee.get("kpp")))

    driver_source = contract.driver or {}
    driver = {
        "fio": _text(driver_source.get("full_name")),
        "phone": _text(driver_source.get("phone")),
        "license_series": _text(driver_source.get("license_series")),
        "license_number": _text(driver_source.get("license_number")),
        "license_date": _text(driver_source.get("license_issue_date")),
    }

    vehicle = _vehicle_params(contract.tractor or {}, extra.get("vehicle") or {})
    trailer_source = contract.trailer or {}
    trailer = _vehicle_params(trailer_source, extra.get("trailer") or {})
    if not _text(trailer_source.get("plate_number")):
        trailer = {}

    loading_index = _point_index(extra.get("loading_index"), loadings)
    loading_point = loadings[loading_index] if loadings else {}

    items = _cargo_items(
        _vehicles_for_point(
            vehicles, unloading_point, unloading_index,
            total_points=len(unloadings),
            loading_index=loading_index, total_loadings=len(loadings),
        )
    )
    loading_address = _text(loading_point.get("address"))
    loading_record = _lookup(address_of, loading_address)
    window_from, window_to = split_time_window(
        _text(extra.get("loading_window")) or _text(loading_point.get("time_window"))
    )
    # Дата подачи: поле окна → дата точки → плановая дата из договора →
    # дата договора. В Т1 дата и время подачи обязательны, а в заявке их
    # часто указывают в «Плановых датах», а не в строке точки (жалоба
    # 07.12.2026: «заполнил всё, а ошибка про дату»).
    loading_date = (
        _text(extra.get("loading_date"))
        or _text(loading_point.get("date"))
        or _text(header.get("loading_plan_date"))
        or _text(header.get("date"))
    )
    loading = {
        "datetime": loading_date,
        "datetime_time": _text(extra.get("loading_time")) or window_from,
        "arrive": loading_date,
        "arrive_time": _text(extra.get("loading_time")) or window_from,
        "depart": loading_date,
        "depart_time": _text(extra.get("loading_depart_time")) or window_to,
        "timezone": _text(extra.get("loading_timezone"))
        or _text(loading_record.get("timezone")),
        "mass": _text(extra.get("loading_mass")) or _sum_mass(items),
        "places": len(items),
        "address": address_from(loading_address, loading_record),
        "terminal": extra.get("terminal") or {},
    }

    signer = {
        "fio": _text(extra.get("signer_fio")) or sender.get("director_name"),
        "position": _text(extra.get("signer_position"))
        or sender.get("director_position"),
    }

    return {
        "document": {
            # Номер накладной: при нескольких салонах у каждого свой.
            "number": (_text(extra.get("document_number")) or _text(number)
                       or _text(header.get("number"))),
            "date": _text(extra.get("document_date")) or _text(header.get("date")),
            "order_number": _text(extra.get("order_number")) or _text(header.get("number")),
            "order_date": _text(extra.get("order_date")) or _text(header.get("date")),
            "created_at": _text(extra.get("created_at"))
            or datetime.now().isoformat(timespec="seconds"),
        },
        "sender": sender,
        "customer": customer,
        "consignee": consignee,
        "carrier": carrier,
        "driver": driver,
        "vehicle": vehicle,
        "trailer": trailer,
        "cargo": {"items": items},
        "loading": loading,
        "signer": signer,
        "additional_recipients": extra.get("additional_recipients") or [],
    }


__all__ = [
    "address_from",
    "build_title_data",
    "party_from",
    "split_time_window",
]
