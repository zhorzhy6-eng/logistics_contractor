#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Презентер окна «Данные для ЭТрН» (PLAN-A, S1.5).

Здесь живёт логика без Qt: сборка данных титула из формы, проверки,
планы генерации и подсказок, связка «таблица груза ↔ маршрут», выбор
заказчика и профиля. Окно (`ui/etrn_dialog.py`) остаётся виджетами,
слотами и диалогами: презентер не импортирует PyQt5 и сам ничего не
показывает — тексты и планы возвращает, а окно решает, что показать.

Виджеты читаются через переданное окно (duck typing): у презентера нет
собственного состояния, все данные — в окне. Сервисы, которые тесты
подменяют на уровне `ui.etrn_dialog` (`get_spec`, `save_profile`,
`get_terminals`, …), передаются сюда через `Services` в момент вызова —
поэтому подмена по-прежнему действует.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.etrn import validate
from core.etrn.format import (
    DEFAULT_LEASE_DOC,
    WATCHER_PARTIES,
    watchers_for_cargo,
)
from core.etrn.participants import participant_problems
from services.etrn import build_title_data
from services.etrn.model_specs import KIND_CARGO, KIND_TRAILER, KIND_TRUCK
from ui.customer_selection import preferred_customer_index, unique_customers
from ui.etrn.constants import (
    ADD_ORGANIZATION,
    CARGO_FIELD_COLUMNS,
    DEFAULT_TRAILER_CAPACITY,
    DEFAULT_TRAILER_VOLUME,
    DEFAULT_TRUCK_CAPACITY,
    DEFAULT_TRUCK_VOLUME,
    ROLE_VALUES,
    _SPEC_FIELDS,
)
from ui.etrn.formatting import _clean_point_address

logger = logging.getLogger("ui.etrn.presenter")


# ─────────────────────────────────────────────────────────────
# Сервисы и результаты
# ─────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Services:
    """Функции, которые окно передаёт презентеру в момент вызова.

    Так подмены тестов на уровне `ui.etrn_dialog` (и `db.crud.*`) видны
    презентеру: он не держит собственных импортов этих функций.
    """

    all_profiles: Callable[[], Dict[str, Dict[str, Any]]]
    load_profile: Callable[[], Dict[str, Any]]
    save_profile: Callable[[Dict[str, Any]], Any]
    organizations: Callable[[], List[Dict[str, Any]]]
    get_terminals: Callable[[], List[Dict[str, Any]]]
    save_terminal: Callable[[Dict[str, Any]], Any]
    get_vehicle_sizes: Callable[[List[str]], Dict[str, Any]]
    save_vehicle_sizes: Callable[[List[Dict[str, Any]]], Any]
    get_vehicle_tech: Callable[[List[str]], Dict[str, Any]]
    save_vehicle_tech: Callable[[List[Dict[str, Any]]], Any]
    get_spec: Callable[[str, str], Dict[str, Any]]
    save_spec: Callable[..., Any]
    get_address: Callable[[int], Optional[Dict[str, Any]]]
    get_addresses: Callable[..., List[Dict[str, Any]]]
    set_address_salon: Callable[[int, Dict[str, Any]], Any]
    get_all_organizations: Callable[..., List[Dict[str, Any]]]
    default_customer_inn: Callable[[], str]
    load_organization: Callable[..., Optional[Dict[str, Any]]]
    update_organization: Callable[..., Any]


@dataclass
class ComboSpec:
    """Что поставить в выпадающий список ячейки таблицы груза."""

    items: List[Tuple[str, int]]
    selected_index: int
    tooltip: str


@dataclass
class GenerationItem:
    """Один файл плана «по всем»: override для `_generate_one`."""

    override: Dict[str, Any]


@dataclass
class SuggestPlan:
    """План подсказки характеристик: строки для вопроса и что применять."""

    plans: List[Dict[str, Any]] = field(default_factory=list)
    lines: List[str] = field(default_factory=list)
    unavailable: bool = False


# ─────────────────────────────────────────────────────────────
# Сборка данных
# ─────────────────────────────────────────────────────────────

def cargo_vehicles(dialog: Any) -> List[Dict[str, Any]]:
    """Машины с полями из таблицы: масса, габариты и объём правятся тут."""
    vehicles: List[Dict[str, Any]] = []
    for row, vehicle in enumerate(dialog.vehicles):
        copy = dict(vehicle)
        for field_name in ("mass", "length", "width", "height", "volume"):
            column = CARGO_FIELD_COLUMNS[field_name]
            item = dialog.cargo_table.item(row, column)
            if item is not None:
                copy[field_name] = item.text().strip()
        combo = dialog.cargo_table.cellWidget(
            row, CARGO_FIELD_COLUMNS["unloading"],
        )
        if combo is not None and hasattr(combo, "currentData"):
            try:
                copy["unloading_index"] = int(combo.currentData() or 0)
            except (TypeError, ValueError):
                copy["unloading_index"] = 0
        loading_combo = dialog.cargo_table.cellWidget(
            row, CARGO_FIELD_COLUMNS["loading"],
        )
        if loading_combo is not None and hasattr(loading_combo, "currentData"):
            try:
                copy["loading_index"] = int(loading_combo.currentData() or 0)
            except (TypeError, ValueError):
                copy["loading_index"] = 0
        vehicles.append(copy)
    return vehicles


def row_values(row: Dict[str, Any]) -> Dict[str, str]:
    """Значения полей одного блока грузополучателя."""
    return {
        "name": row["name"].text().strip(),
        "inn": row["inn"].text().strip(),
        "kpp": row["kpp"].text().strip(),
        "phone": row["phone"].text().strip(),
        "edo_id": row["edo_id"].text().strip(),
    }


def unloading_points_payload(dialog: Any) -> List[Dict[str, Any]]:
    """
    Места выгрузки для сервиса: точка + реквизиты из её блока.

    Порядок совпадает с блоками окна — по нему нумеруются накладные.
    """
    payload: List[Dict[str, Any]] = []
    for row in getattr(dialog, "unloading_rows", []) or []:
        point = dict(row.get("point") or {})
        values = row_values(row)
        point.update({
            "name": values["name"],
            "salon_name": values["name"],
            "salon_inn": values["inn"],
            "salon_kpp": values["kpp"],
            "salon_phone": values["phone"],
        })
        payload.append(point)
    return payload


def lease_payload(dialog: Any, prefix: str) -> Dict[str, str]:
    """Документ-основание в виде, который понимает сервис."""
    if prefix == "trailer":
        number = dialog.trailer_lease_number.text().strip()
        date = dialog.trailer_lease_date.text().strip()
        inn = dialog.trailer_lease_inn.text().strip()
        doc_name = DEFAULT_LEASE_DOC
    else:
        number = dialog.lease_number.text().strip()
        date = dialog.lease_date.text().strip()
        inn = dialog.lease_inn.text().strip()
        doc_name = dialog.lease_doc_name.text().strip()
    if not (number or date or inn):
        return {}
    return {"doc_name": doc_name, "number": number, "date": date, "inn": inn}


def collect_extra(dialog: Any) -> Dict[str, Any]:
    """Дополнительные данные, которых нет в заявке."""
    extra: Dict[str, Any] = {
        "order_number": dialog.order_number.text().strip(),
        "order_date": dialog.order_date.text().strip(),
        "order_extra": dialog.order_extra.text().strip(),
        "signer_fio": dialog.signer_fio.text().strip(),
        "signer_position": dialog.signer_position.text().strip(),
        # Заказчик перевозки: в Т1 у него обязательны наименование, ИНН
        # и телефон. В заявке их может не быть — тогда берём из окна.
        "customer_name": dialog.customer_name.text().strip(),
        "customer_inn": dialog.customer_inn.text().strip(),
        # Телефоны сторон: в Т1 они обязательны, а в карточках их
        # часто нет — введённое в окне главнее карточки.
        "customer_phone": dialog.customer_phone.text().strip(),
        # Запись справочника (КПП, адрес, руководитель): сервис берёт
        # её реквизиты целиком, поля окна — только правку.
        "customer_record": dialog._customer_record,
        # Точки маршрута: в Т1 по одному месту погрузки и выгрузки.
        "loading_index": int(dialog.loading_combo.currentData() or 0),
        "unloading_index": 1,
        # Места выгрузки — все блоки окна: точки заявки, выгрузки машин
        # и добавленные вручную. Сервис делает по файлу на каждый.
        "unloading_points": unloading_points_payload(dialog),
        "carrier_phone": dialog.carrier_phone.text().strip(),
        # Идентификаторы участников ЭДО для ИдФайл.
        "carrier_id": dialog.carrier_edo_id.text().strip(),
        "consignee_id": dialog.consignee_edo_id.text().strip(),
        "consignee_name": dialog.consignee_name.text().strip(),
        "consignee_inn": dialog.consignee_inn.text().strip(),
        "consignee_kpp": dialog.consignee_kpp.text().strip(),
        "consignee_phone": dialog.consignee_phone.text().strip(),
        "vehicle": {
            "type": dialog.vehicle_type.text().strip(),
            "capacity": dialog.vehicle_capacity.text().strip(),
            "volume": dialog.vehicle_volume.text().strip(),
            "owner_type": str(dialog.owner_type.currentData() or "1"),
            "lease": lease_payload(dialog, "vehicle"),
        },
        "trailer": {
            "type": dialog.trailer_type.text().strip(),
            "capacity": dialog.trailer_capacity.text().strip(),
            "volume": dialog.trailer_volume.text().strip(),
            "owner_type": str(dialog.trailer_owner_type.currentData() or "1"),
            "lease": lease_payload(dialog, "trailer"),
        },
        "loading_date": dialog.loading_date.text().strip(),
        "loading_time": dialog.loading_time.text().strip(),
        "loading_depart_time": dialog.loading_depart_time.text().strip(),
        "loading_timezone": dialog.loading_timezone.text().strip(),
    }
    terminal = {
        "name": dialog.terminal_name.text().strip(),
        "inn": dialog.terminal_inn.text().strip(),
        "kpp": dialog.terminal_kpp.text().strip(),
        "phone": dialog.terminal_phone.text().strip(),
    }
    if terminal["name"]:
        extra["terminal"] = terminal
    return extra


def collect_data(dialog: Any, extra_override: Optional[Dict[str, Any]] = None
                 ) -> Dict[str, Any]:
    """
    Собирает словарь титула из формы и профиля.

    :param extra_override: поля, которые временно главнее формы —
        генерация по всем салонам подставляет реквизиты своего блока
    """
    role = ROLE_VALUES.get(dialog.role_combo.currentText(), "expeditor")
    # Телефон, введённый в окне, — часть профиля: он попадает в
    # СвГО/Контакт/Тлф сразу, а на диск сохраняется при генерации файла.
    phone = dialog.org_phone.text().strip()
    if phone:
        dialog.profile = dict(dialog.profile, phone=phone)
    extra = collect_extra(dialog)
    if extra_override:
        extra.update(extra_override)
    return build_title_data(
        dialog.contract,
        cargo_vehicles(dialog),
        own_org=dialog.profile,
        role=role,
        number=(extra.get("document_number") or "").strip()
        or dialog.number_edit.text().strip(),
        address_of=dialog.address_of,
        extra=extra,
    )


def fill_from_data(dialog: Any) -> None:
    """Дополняет поля значениями из заявки (после построения)."""
    loading = (dialog.contract.loadings or [{}])[0]
    window = str(loading.get("time_window", "")).strip()
    if window and not dialog.loading_time.text().strip():
        start = window.split("-")[0].strip()
        if start:
            dialog.loading_time.setText(start)

    # Терминал: если у точки погрузки есть наименование (склад, ТЛЦ),
    # подставляем его — ИНН/КПП оператор дополнит сам. В образцах
    # Контура владелец места погрузки указан в 21 случае из 22.
    if not dialog.terminal_name.text().strip():
        point_name = str(loading.get("name", "")).strip()
        if point_name:
            dialog.terminal_name.setText(point_name)

    trailer = dialog.contract.trailer or {}
    if not str(trailer.get("plate_number", "")).strip():
        dialog.trailer_type.setEnabled(False)
        dialog.trailer_capacity.setEnabled(False)
        dialog.trailer_volume.setEnabled(False)


# ─────────────────────────────────────────────────────────────
# Справочник адресов и точки маршрута
# ─────────────────────────────────────────────────────────────

def record_by_id(services: Services, record_id: Any) -> Dict[str, Any]:
    """Запись справочника адресов по id (или пустая)."""
    try:
        return services.get_address(int(record_id)) or {}
    except Exception as exc:  # noqa: BLE001 — справочник может быть занят
        logger.warning("Адрес по id: %s", type(exc).__name__)
        return {}


def record(dialog: Any, address: str) -> Dict[str, Any]:
    """Запись справочника по адресу точки (или пустая)."""
    if not address or not callable(dialog.address_of):
        return {}
    try:
        return dialog.address_of(address) or {}
    except Exception as exc:  # noqa: BLE001 — окно не должно падать
        logger.warning("Справочник адресов: %s", type(exc).__name__)
        return {}


def search_point_record(services: Services, point: Dict[str, Any],
                        point_type: str) -> Dict[str, Any]:
    """
    Ищет запись справочника по первым частям адреса.

    Справочник умеет поиск подстрокой, поэтому «Московская обл, г Чехов»
    найдёт запись, даже если дом или владение в заявке написаны иначе.
    """
    address = str(point.get("address") or "").strip()
    if not address:
        return {}
    parts = [part.strip() for part in address.split(",") if part.strip()]
    queries = []
    if len(parts) >= 2:
        queries.append(" ".join(parts[:2]))
    if parts:
        queries.append(parts[0])
    for query in queries:
        if len(query) < 6:
            continue
        try:
            rows = services.get_addresses(point_type, search=query, limit=20)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Поиск адреса: %s", type(exc).__name__)
            return {}
        for row in rows:
            if (str(row.get("salon_inn") or "").strip()
                    or str(row.get("salon_name") or "").strip()):
                return row
    return {}


def point_record(dialog: Any, services: Services, point: Dict[str, Any],
                 point_type: str = "unloading") -> Dict[str, Any]:
    """
    Запись справочника для точки маршрута.

    Порядок: ссылка ``address_id`` → точный текст адреса → поиск по
    частям адреса. Адрес в заявке часто записан иначе, чем в
    справочнике («влд. 112» против «владение 112»), и салон с ИНН и
    телефоном терялся (баг 07.12.2026).
    """
    point = point or {}
    record_id = point.get("address_id") or point.get("id")
    if record_id:
        try:
            found = services.get_address(int(record_id))
            if found:
                return found
        except Exception as exc:  # noqa: BLE001
            logger.warning("Запись адреса по id: %s", type(exc).__name__)
    exact = record(dialog, str(point.get("address", "")))
    if exact:
        return exact
    return search_point_record(services, point, point_type)


def point_by_combo(combo: Any, points: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Точка заявки, выбранная в списке (по умолчанию — первая)."""
    if not points:
        return {}
    data = combo.currentData()
    try:
        number = int(data)
    except (TypeError, ValueError):
        number = 1
    if 1 <= number <= len(points):
        return points[number - 1]
    return points[0]


def all_unloadings(dialog: Any, services: Services) -> List[Dict[str, Any]]:
    """
    Все места выгрузки: точки заявки + добавленные вручную + те, что
    указаны у машин во вкладке «Перевозимые авто».

    У машины может стоять «Выгрузка 2», даже когда в таблице точек
    договора одна выгрузка (или она не сохранилась). Такие выгрузки
    добавляются сюда, чтобы окно не собирало одну накладную вместо двух
    (жалоба 07.12.2026: ТЕРРА АВТО и Алькор).
    """
    points = [dict(point) for point in (dialog.contract.unloadings or [])]
    points.extend(dialog.manual_unloadings)
    seen_ids = {
        str(point.get("address_id")) for point in points
        if point.get("address_id") not in (None, "", 0)
    }
    for vehicle in dialog.vehicles or []:
        if not isinstance(vehicle, dict):
            continue
        index = vehicle.get("unloading_index") or 0
        record_id = vehicle.get("unloading_address_id")
        try:
            index = int(index)
        except (TypeError, ValueError):
            index = 0
        # Выгрузка уже есть в списке (по номеру или по ссылке).
        if 1 <= index <= len(points):
            continue
        if record_id not in (None, "", 0):
            key = str(record_id)
            if key in seen_ids:
                continue
            seen_ids.add(key)
            rec = record_by_id(services, record_id)
            address = str(rec.get("address") or "").strip()
            points.append({
                "address": address,
                "address_id": record_id,
                "name": str(rec.get("salon_name") or "").strip(),
                "salon_name": str(rec.get("salon_name") or "").strip(),
                "salon_inn": str(rec.get("salon_inn") or "").strip(),
                "salon_kpp": str(rec.get("salon_kpp") or "").strip(),
                "salon_phone": str(rec.get("salon_phone") or "").strip(),
            })
    return points


def loading_point(dialog: Any) -> Dict[str, Any]:
    """Точка погрузки, выбранная в списке (по умолчанию — первая)."""
    return point_by_combo(
        getattr(dialog, "loading_combo", None), dialog.contract.loadings,
    )


def unloading_point(dialog: Any, services: Services) -> Dict[str, Any]:
    """Точка первого места выгрузки (для города и адреса)."""
    rows = getattr(dialog, "unloading_rows", None) or []
    if rows:
        return dict(rows[0].get("point") or {})
    points = all_unloadings(dialog, services)
    return points[0] if points else {}


def unloading_record(dialog: Any, services: Services) -> Dict[str, Any]:
    """Запись справочника выбранной точки выгрузки (салон и город)."""
    return dialog._point_record(
        unloading_point(dialog, services), "unloading",
    )


def point_geo(dialog: Any, services: Services, row: Dict[str, Any]) -> tuple:
    """
    Город и улица места выгрузки для поиска салона.

    Сначала справочник адресов (бесплатно и надёжно), затем разбор
    адреса подсказками DaData — адрес в заявке часто записан словами.
    Именно улица даёт точное совпадение: «Капитан Ижевск Молодежная»
    → ООО «КАПИТАН» по той же улице (проверено 07.12.2026).
    """
    point = row.get("point") or {}
    rec = dialog._point_record(point, "unloading")
    city = str(rec.get("city") or "").strip()
    street = str(rec.get("street") or "").strip()
    if city and street:
        return city, street
    address = str(point.get("address") or rec.get("address") or "").strip()
    if not address:
        return city, street
    try:
        from infrastructure.api import dadata

        parsed = dadata.DadataClient().suggest_addresses(address, count=1)
    except Exception as exc:  # noqa: BLE001 — поиск не должен падать
        logger.warning("DaData: адрес не разобран (%s)", type(exc).__name__)
        return city, street
    if parsed:
        first = parsed[0]
        city = city or str(first.get("city") or "").strip()
        street = street or str(first.get("street") or "").strip()
    return city, street


def loading_point_update(dialog: Any, services: Services) -> Dict[str, str]:
    """Что подставить в поля при смене места погрузки."""
    loading = loading_point(dialog)
    rec = dialog._point_record(loading, "loading")
    return {
        "address": _clean_point_address(loading.get("address")),
        "date": str(loading.get("date") or ""),
        "timezone": str(rec.get("timezone") or ""),
    }


def unloading_point_update(dialog: Any, services: Services) -> Dict[str, str]:
    """Что подставить в поля при смене места выгрузки."""
    unloading = unloading_point(dialog, services)
    rec = dialog._point_record(unloading, "unloading")
    return {
        "name": str(rec.get("salon_name", "") or unloading.get("name", "")),
        "inn": str(rec.get("salon_inn", "")),
        "kpp": str(rec.get("salon_kpp", "")),
        "phone": str(rec.get("salon_phone", "")),
    }


# ─────────────────────────────────────────────────────────────
# Проверки и план генерации
# ─────────────────────────────────────────────────────────────

def check_problems(dialog: Any) -> List[str]:
    """Проблемы данных для окна «Проверить» (пусто — всё заполнено)."""
    return validate(collect_data(dialog))


def participant_issues(dialog: Any) -> List[str]:
    """Проблемы идентификаторов участников ЭДО в ``ИдФайл``."""
    try:
        data = collect_data(dialog)
    except Exception as exc:  # noqa: BLE001 — проверка не важнее сборки
        logger.warning("Участники ЭДО: данные не собраны (%s)",
                       type(exc).__name__)
        return []
    return participant_problems(
        (data.get("sender") or {}).get("id"),
        (data.get("carrier") or {}).get("id"),
        (data.get("consignee") or {}).get("id"),
    )


def cargo_distribution_message(dialog: Any) -> Optional[str]:
    """
    Текст о машинах без погрузки/выгрузки; None — груз распределён.

    Иначе машина попадает во все накладные сразу — их сумма больше
    числа машин (дефект 07.12.2026: 12 машин в первой накладной).
    """
    multiple_unloadings = len(dialog.unloading_rows) > 1
    multiple_loadings = len(dialog.contract.loadings or []) > 1
    no_unloading = []
    no_loading = []
    for number, vehicle in enumerate(cargo_vehicles(dialog), start=1):
        vin = str(vehicle.get("vin") or "").strip() or f"строка {number}"
        if multiple_unloadings and not vehicle.get("unloading_index"):
            no_unloading.append(vin)
        if multiple_loadings and not vehicle.get("loading_index"):
            no_loading.append(vin)
    if not no_unloading and not no_loading:
        return None
    parts = ["В таблице «Груз» есть колонки «Погрузка» и «Выгрузка» — "
             "выберите их для каждой машины."]
    if no_unloading:
        preview = ", ".join(no_unloading[:5])
        more = f" и ещё {len(no_unloading) - 5}" if len(no_unloading) > 5 else ""
        parts.append(
            f"Не указано место выгрузки у {len(no_unloading)} машин: "
            f"{preview}{more}."
        )
    if no_loading:
        preview = ", ".join(no_loading[:5])
        more = f" и ещё {len(no_loading) - 5}" if len(no_loading) > 5 else ""
        parts.append(
            f"Не указано место погрузки у {len(no_loading)} машин: "
            f"{preview}{more}."
        )
    parts.append("Иначе машина попадёт во все накладные сразу.")
    return "\n\n".join(parts)


def next_document_number(number: str, offset: int) -> str:
    """
    Номер накладной для N-го салона.

    Если номер оканчивается на «-42» (обычная практика нумерации
    заявок), номер растёт: 07122026-42, 07122026-43, … Иначе к номеру
    добавляется «/2», «/3» — чтобы файлы не путались.
    """
    text = str(number or "").strip()
    if not text:
        return ""
    if offset <= 0:
        return text
    match = re.search(r"^(.*?)(\d+)$", text)
    if match:
        prefix, digits = match.group(1), match.group(2)
        return f"{prefix}{int(digits) + offset:0{len(digits)}d}"
    return f"{text}/{offset + 1}"


def cargo_pairs(dialog: Any) -> List[tuple]:
    """
    Уникальные пары (погрузка, выгрузка) по машинам.

    Одна накладная Т1 = одно место погрузки + один грузополучатель.
    Если складов 2–5 и салонов несколько, файлов столько, сколько пар.
    """
    pairs: List[tuple] = []
    for vehicle in cargo_vehicles(dialog):
        key = (
            int(vehicle.get("loading_index") or 0),
            int(vehicle.get("unloading_index") or 0),
        )
        if key not in pairs:
            pairs.append(key)
    pairs.sort()
    return pairs


def generation_plan(dialog: Any) -> List[GenerationItem]:
    """
    План «по всем салонам»: пары, номера и override-словари.

    Порядок пар — по возрастанию (погрузка, выгрузка); номер накладной
    растёт от номера в поле «Номер ЭТрН». Реквизиты салона берутся из
    его блока (а если блока нет — из полей первого грузополучателя).
    """
    rows = getattr(dialog, "unloading_rows", []) or []
    base_number = dialog.number_edit.text().strip()
    items: List[GenerationItem] = []
    for number, (loading_number, unloading_number) in enumerate(
            cargo_pairs(dialog), 1):
        row = rows[unloading_number - 1] if 0 < unloading_number <= len(rows) else None
        values = row_values(row) if row else {
            "name": dialog.consignee_name.text().strip(),
            "inn": dialog.consignee_inn.text().strip(),
            "kpp": dialog.consignee_kpp.text().strip(),
            "phone": dialog.consignee_phone.text().strip(),
        }
        override = {
            "loading_index": loading_number,
            "unloading_index": unloading_number,
            # У каждой накладной свой номер.
            "document_number": next_document_number(base_number, number - 1),
            "consignee_name": values["name"],
            "consignee_inn": values["inn"],
            "consignee_kpp": values["kpp"],
            "consignee_phone": values["phone"],
            # У каждого салона свой оператор ЭДО и свой идентификатор.
            "consignee_id": str(values.get("edo_id") or ""),
        }
        items.append(GenerationItem(override=override))
    return items


def problems_hint(problems: List[str]) -> str:
    """
    Подсказка, где исправить: оператор не обязан помнить структуру окна.

    Сообщение «заказчик перевозки: не заполнен телефон» само по себе не
    говорит, что поле — в блоке «Стороны» (жалоба 07.12.2026).
    """
    text = " ".join(problems)
    hints = []
    if any(word in text for word in (
        "заказчик", "перевозчик", "грузополучатель", "телефон", "ИНН"
    )):
        hints.append("реквизиты сторон — блок «Стороны»")
    if any(word in text for word in ("масса", "габарит", "груз")):
        hints.append("груз — таблица «Груз» (масса, длина, ширина, высота)")
    if "погрузка" in text:
        hints.append("погрузка — блок «Погрузка»")
    if any(word in text for word in ("транспорт", "прицеп", "номер")):
        hints.append("транспорт — блок «Водитель и транспорт»")
    if any(word in text for word in ("документ", "заявка")):
        hints.append("номер и дата — блок «Документ»")
    if not hints:
        return ""
    return "Где исправить:\n" + "\n".join(f"• {hint}" for hint in hints)


def file_summary(dialog: Any) -> str:
    """Что попало в файл: грузополучатель, машин, масса."""
    count = 0
    total_mass = 0.0
    for number in range(dialog.cargo_table.rowCount()):
        item = dialog.cargo_table.item(number, CARGO_FIELD_COLUMNS["mass"])
        if item is None or not item.text().strip():
            continue
        count += 1
        try:
            total_mass += float(item.text().replace(",", ".").strip())
        except ValueError:
            pass
    salon = dialog.consignee_name.text().strip() or "—"
    line = f"Грузополучатель: {salon}\nМашин: {count}"
    if total_mass:
        line += f", масса: {total_mass:.0f} кг"
    return line


# ─────────────────────────────────────────────────────────────
# Таблица груза: значения, подсказки, комбо «Погрузка»/«Выгрузка»
# ─────────────────────────────────────────────────────────────

def model_spec(services: Services, kind: str, model: Any) -> Dict[str, Any]:
    """Запись справочника моделей или пустой словарь (окно не падает)."""
    text = str(model or "").strip()
    if not text:
        return {}
    try:
        return services.get_spec(kind, text) or {}
    except Exception as exc:  # noqa: BLE001
        logger.warning("Справочник моделей: %s", type(exc).__name__)
        return {}


def tech_spec(services: Services, kind: str, model: Any) -> Dict[str, str]:
    """Параметры ТС из справочника моделей в терминах окна."""
    spec = model_spec(services, kind, model)
    if not spec:
        return {}
    return {
        "capacity": str(spec.get("capacity_t") or ""),
        "volume": str(spec.get("volume_m3") or ""),
    }


def cargo_table_rows(dialog: Any, services: Services) -> List[Dict[str, str]]:
    """
    Значения строк таблицы груза по ``dialog.vehicles``.

    Габариты и масса машины не меняются от рейса к рейсу — их помнят по
    VIN; справочник моделей — уровень выше памяти по VIN.
    """
    try:
        known_sizes = services.get_vehicle_sizes(
            [str(vehicle.get("vin") or "") for vehicle in dialog.vehicles]
        )
    except Exception as exc:  # noqa: BLE001 — окно не должно падать
        logger.warning("Габариты машин: %s", type(exc).__name__)
        known_sizes = {}

    rows: List[Dict[str, str]] = []
    for vehicle in dialog.vehicles:
        vin_key = str(vehicle.get("vin") or "").strip().upper()
        known = known_sizes.get(vin_key) or {}
        # Справочник моделей — уровень выше памяти по VIN: новая машина
        # той же модели получает массу и габариты без истории рейсов.
        spec = model_spec(services, KIND_CARGO, vehicle.get("brand_model"))
        values = {
            "vin": str(vehicle.get("vin", "")),
            "brand_model": str(vehicle.get("brand_model", "")),
            # Массу брутто помним по VIN: в заявке её нет, а в титуле
            # она обязательна у каждой позиции груза.
            "mass": str(
                vehicle.get("mass") or known.get("mass")
                or spec.get("mass_kg") or ""
            ),
        }
        for field_name in ("length", "width", "height", "volume"):
            values[field_name] = str(
                vehicle.get(field_name) or known.get(field_name)
                or spec.get(_SPEC_FIELDS[field_name]) or ""
            )
        rows.append(values)
    return rows


def watchers_text(vehicles: List[Dict[str, Any]]) -> str:
    """Подпись о наблюдателях Jetour/Votour (или пустая строка)."""
    watchers = watchers_for_cargo(vehicles)
    if not watchers:
        return ""
    names = ", ".join(party[0] for party in WATCHER_PARTIES)
    return f"Наблюдатели (Jetour/Votour): {len(watchers)} — {names}"


def refresh_cargo_from_specs(dialog: Any, services: Services) -> None:
    """Подставляет в таблицу груза значения из справочника моделей."""
    for row, vehicle in enumerate(dialog.vehicles):
        spec = model_spec(services, KIND_CARGO, vehicle.get("brand_model"))
        if not spec:
            continue
        pairs = (
            (CARGO_FIELD_COLUMNS["mass"], spec.get("mass_kg")),
            (CARGO_FIELD_COLUMNS["length"], spec.get("length_m")),
            (CARGO_FIELD_COLUMNS["width"], spec.get("width_m")),
            (CARGO_FIELD_COLUMNS["height"], spec.get("height_m")),
            (CARGO_FIELD_COLUMNS["volume"], spec.get("volume_m3")),
        )
        for column, value in pairs:
            item = dialog.cargo_table.item(row, column)
            if item is not None and not item.text().strip() and value:
                item.setText(str(value))


def suggest_specs_plan(dialog: Any, services: Services) -> SuggestPlan:
    """
    План «🤖 Подсказать»: что можно заполнить и как это показать.

    Сначала справочник (проверенные данные), затем GigaChat — черновик.
    Кэш по модели: одна и та же модель в разных строках должна получить
    ОДНИ цифры (баг 06.12.2026). Ничего не применяется здесь — только
    собираются план и строки для вопроса оператору.
    """
    from services.etrn import model_specs_llm

    fields = ("mass", "length", "width", "height", "volume")
    plans: List[Dict[str, Any]] = []
    by_model: Dict[str, Dict[str, Any]] = {}
    for row, vehicle in enumerate(dialog.vehicles):
        model = str(vehicle.get("brand_model") or "").strip()
        if not model:
            continue
        empty = []
        for field_name in fields:
            item = dialog.cargo_table.item(
                row, CARGO_FIELD_COLUMNS[field_name],
            )
            if item is None or not item.text().strip():
                empty.append(field_name)
        if not empty:
            continue
        spec = by_model.get(model)
        if spec is None:
            spec = model_spec(services, KIND_CARGO, model)
            if spec:
                by_model[model] = spec
        if spec:
            plans.append({"row": row, "model": model, "values": spec,
                          "source": "справочник", "confidence": 1.0})
            continue
        try:
            result = model_specs_llm.ask_model_specs(KIND_CARGO, model)
        except model_specs_llm.SpecsUnavailable as exc:
            logger.warning("GigaChat недоступен: %s", type(exc).__name__)
            return SuggestPlan(unavailable=True)
        if result:
            by_model[model] = result["values"]
            plans.append({"row": row, "model": model,
                          "values": result["values"], "source": "GigaChat",
                          "confidence": result.get("confidence", 0.0)})

    lines = []
    for plan in plans:
        values = plan["values"]
        mass = values.get("mass_kg") or "—"
        size = " × ".join(
            str(values.get(key) or "—")
            for key in ("length_m", "width_m", "height_m")
        )
        note = ""
        if (plan["source"] == "GigaChat"
                and plan["confidence"] < model_specs_llm.CONFIDENCE_MIN):
            note = f" (уверенность {plan['confidence']:.2f} — проверьте)"
        lines.append(
            f"{plan['model']}: {mass} кг, {size} м{note} "
            f"[{plan['source']}]"
        )
    return SuggestPlan(plans=plans, lines=lines)


def loading_combo_spec(dialog: Any, vehicle: Dict[str, Any]) -> ComboSpec:
    """Пункты и выбор списка «Погрузка» для одной машины."""
    items: List[Tuple[str, int]] = [("— не указано", 0)]
    points = list(dialog.contract.loadings or [])
    for number, point in enumerate(points, start=1):
        address = str(point.get("address") or "").strip()
        short = address if len(address) <= 40 else address[:37] + "…"
        items.append((f"{number}. {short}" if short else f"{number}.", number))
    if len(points) == 1:
        items.append(("1. единственное место", 1))
    try:
        current = int(vehicle.get("loading_index") or 0)
    except (TypeError, ValueError):
        current = 0
    index = next(
        (position for position, (_label, value) in enumerate(items)
         if value == current), -1,
    )
    if index < 0 and len(points) == 1 and current == 0:
        index = 1                      # единственное место — по умолчанию
    if index < 0:
        index = 0
    tooltip = "\n".join(
        _clean_point_address(point.get("address")) for point in points
    ) or "Места погрузки не заданы"
    return ComboSpec(items=items, selected_index=index, tooltip=tooltip)


def unloading_combo_spec(dialog: Any, services: Services,
                         vehicle: Dict[str, Any]) -> ComboSpec:
    """Пункты и выбор списка «Выгрузка» для одной машины."""
    items: List[Tuple[str, int]] = [("— не указано", 0)]
    points = all_unloadings(dialog, services)
    for number, point in enumerate(points, start=1):
        address = str(point.get("address") or "").strip()
        name = str(point.get("salon_name") or point.get("name") or "").strip()
        label = f"{number}. {name}" if name else f"{number}."
        if address:
            short = address if len(address) <= 45 else address[:42] + "…"
            label += f" — {short}"
        items.append((label, number))
    try:
        current = int(vehicle.get("unloading_index") or 0)
    except (TypeError, ValueError):
        current = 0
    index = next(
        (position for position, (_label, value) in enumerate(items)
         if value == current), -1,
    )
    selected = index if index >= 0 else 0
    tooltip = "\n".join(
        _clean_point_address(point.get("address")) for point in points
    ) or "Места выгрузки не заданы"
    return ComboSpec(items=items, selected_index=selected, tooltip=tooltip)


def cargo_combo_changed(dialog: Any, field_name: str, sender: Any) -> None:
    """Выбор в комбо таблицы груза: запоминаем значение в машине."""
    column = CARGO_FIELD_COLUMNS[field_name]
    for row in range(dialog.cargo_table.rowCount()):
        combo = dialog.cargo_table.cellWidget(row, column)
        if combo is None or combo is not sender:
            continue
        try:
            value = int(combo.currentData() or 0)
        except (TypeError, ValueError):
            value = 0
        if 0 <= row < len(dialog.vehicles):
            dialog.vehicles[row][f"{field_name}_index"] = value
        return


def refresh_cargo_loading_combos(dialog: Any) -> None:
    """Перестраивает списки «Погрузка» в таблице груза."""
    if not hasattr(dialog, "cargo_table"):
        return
    column = CARGO_FIELD_COLUMNS["loading"]
    for row in range(dialog.cargo_table.rowCount()):
        combo = dialog.cargo_table.cellWidget(row, column)
        if combo is None or not hasattr(combo, "currentData"):
            continue
        current = combo.currentData()
        vehicle = dialog.vehicles[row] if row < len(dialog.vehicles) else {}
        desired = current or int(vehicle.get("loading_index") or 0)
        dialog._set_cargo_loading_combo(row, dict(vehicle, loading_index=desired))


def refresh_cargo_unloading_combos(dialog: Any) -> None:
    """
    Обновляет списки «Выгрузка» в таблице груза после добавления салона.

    Без этого новая выгрузка не появляется в списке машин, и назначить
    её невозможно (машина остаётся «не указано»).
    """
    if not hasattr(dialog, "cargo_table"):
        return
    column = CARGO_FIELD_COLUMNS["unloading"]
    for row in range(dialog.cargo_table.rowCount()):
        combo = dialog.cargo_table.cellWidget(row, column)
        if combo is None or not hasattr(combo, "currentData"):
            continue
        current = combo.currentData()
        vehicle = dialog.vehicles[row] if row < len(dialog.vehicles) else {}
        # Если выбранного в списке нет (значение 0 = «не указано»),
        # берём то, что уже записано в машине: новый салон только
        # добавился, а намерение оператора терять нельзя.
        desired = current or int(vehicle.get("unloading_index") or 0)
        dialog._set_cargo_unloading_combo(
            row, dict(vehicle, unloading_index=desired),
        )


def fill_points_combo(combo: Any, points: List[Dict[str, Any]],
                      prefix: str) -> None:
    """Заполняет список точек: «Выгрузка 1 — адрес», data = номер с 1."""
    combo.clear()
    for number, point in enumerate(points or [], 1):
        address = str((point or {}).get("address") or "").strip()
        short = address if len(address) <= 60 else address[:57] + "…"
        label = f"{prefix} {number} — {short}" if short else f"{prefix} {number}"
        combo.addItem(label, number)
    if combo.count() == 0:
        combo.addItem("—", 0)


# ─────────────────────────────────────────────────────────────
# Память параметров ТС и модель → справочник
# ─────────────────────────────────────────────────────────────

def normalize_plate(value: Any) -> str:
    """Госномер без пробелов и в верхнем регистре."""
    return "".join(str(value or "").split()).upper()


def truck_plate(dialog: Any) -> str:
    return normalize_plate((dialog.contract.tractor or {}).get("plate_number"))


def trailer_plate(dialog: Any) -> str:
    return normalize_plate((dialog.contract.trailer or {}).get("plate_number"))


def apply_known_tech(dialog: Any, services: Services) -> None:
    """
    Подставляет запомненные грузоподъёмность и вместимость ТС.

    В заявке их нет, а схема ЭТрН требует у тягача И прицепа. Номер
    машины повторяется — значит достаточно ввести один раз. Заполненные
    вручную значения не перетираются.
    """
    truck_plate_value = truck_plate(dialog)
    trailer_plate_value = trailer_plate(dialog)
    try:
        known = services.get_vehicle_tech([truck_plate_value, trailer_plate_value])
    except Exception as exc:  # noqa: BLE001 — окно не должно падать
        logger.warning("Параметры ТС: %s", type(exc).__name__)
        return
    truck = known.get(truck_plate_value) or {}
    trailer = known.get(trailer_plate_value) or {}
    # Если по госномеру ещё не помним — берём параметры модели ТС:
    # «VOLVO FH» и «JUYUN» встречаются из рейса в рейс с другими номерами.
    if not (truck.get("capacity") or truck.get("volume")):
        truck = tech_spec(
            services, KIND_TRUCK,
            (dialog.contract.tractor or {}).get("brand_model"),
        ) or truck
    if not (trailer.get("capacity") or trailer.get("volume")):
        trailer = tech_spec(
            services, KIND_TRAILER,
            (dialog.contract.trailer or {}).get("brand_model"),
        ) or trailer
    for widget, value in (
        (dialog.vehicle_capacity, truck.get("capacity")),
        (dialog.vehicle_volume, truck.get("volume")),
        (dialog.trailer_capacity, trailer.get("capacity")),
        (dialog.trailer_volume, trailer.get("volume")),
    ):
        if value and not widget.text().strip():
            widget.setText(str(value))

    # Типовые параметры автовоза: если ничего не нашли — не оставляем
    # обязательные поля пустыми. Прицеп заполняем только когда он есть
    # в заявке (иначе его строки в титул не попадут).
    for widget, value in (
        (dialog.vehicle_capacity, DEFAULT_TRUCK_CAPACITY),
        (dialog.vehicle_volume, DEFAULT_TRUCK_VOLUME),
    ):
        if not widget.text().strip():
            widget.setText(value)
    if trailer_plate_value:
        for widget, value in (
            (dialog.trailer_capacity, DEFAULT_TRAILER_CAPACITY),
            (dialog.trailer_volume, DEFAULT_TRAILER_VOLUME),
        ):
            if not widget.text().strip():
                widget.setText(value)


def save_known_tech(dialog: Any, services: Services) -> None:
    """Запоминает параметры ТС по госномерам для следующих рейсов."""
    items = []
    for plate, kind, capacity, volume in (
        (truck_plate(dialog), KIND_TRUCK,
         dialog.vehicle_capacity.text(), dialog.vehicle_volume.text()),
        (trailer_plate(dialog), KIND_TRAILER,
         dialog.trailer_capacity.text(), dialog.trailer_volume.text()),
    ):
        if plate:
            items.append({
                "plate": plate, "kind": kind,
                "capacity": capacity.strip(), "volume": volume.strip(),
            })
    try:
        services.save_vehicle_tech(items)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Параметры ТС не запомнены: %s", type(exc).__name__)


def save_truck_models(dialog: Any, services: Services) -> int:
    """Кнопка «💾» в блоке транспорта: модель ТС → грузоподъёмность/вместимость."""
    saved = 0
    for kind, source, capacity, volume in (
        (KIND_TRUCK, dialog.contract.tractor or {},
         dialog.vehicle_capacity.text(), dialog.vehicle_volume.text()),
        (KIND_TRAILER, dialog.contract.trailer or {},
         dialog.trailer_capacity.text(), dialog.trailer_volume.text()),
    ):
        model = str(source.get("brand_model") or "").strip()
        values: Dict[str, Any] = {}
        if capacity.strip():
            values["capacity_t"] = capacity.strip()
        if volume.strip():
            values["volume_m3"] = volume.strip()
        if model and values and services.save_spec(kind, model, values):
            saved += 1
    return saved


def save_cargo_models(dialog: Any, services: Services) -> int:
    """
    Кнопка «💾» под таблицей груза: запоминает модель → масса/габариты.

    Сохраняются только строки, где введено хотя бы одно значение: пустые
    модели в справочник не попадают.
    """
    saved = 0
    for row, vehicle in enumerate(dialog.vehicles):
        model = str(vehicle.get("brand_model") or "").strip()
        if not model:
            continue
        values: Dict[str, Any] = {}
        for field_name, spec_field in _SPEC_FIELDS.items():
            item = dialog.cargo_table.item(row, CARGO_FIELD_COLUMNS[field_name])
            if item and item.text().strip():
                values[spec_field] = item.text().strip()
        item = dialog.cargo_table.item(row, CARGO_FIELD_COLUMNS["mass"])
        if item and item.text().strip():
            values["mass_kg"] = item.text().strip()
        if values and services.save_spec(KIND_CARGO, model, values):
            saved += 1
    return saved


# ─────────────────────────────────────────────────────────────
# Профиль организации, заказчик, терминалы, салоны
# ─────────────────────────────────────────────────────────────

def organization_summary(profile: Dict[str, Any]) -> str:
    if not profile:
        return "не заполнена — нажмите «Заполнить реквизиты…»"
    name = str(profile.get("full_name", "")).strip()
    inn = str(profile.get("inn", "")).strip()
    return f"{name} (ИНН {inn})" if name else "не заполнена"


def fill_organization_combo(dialog: Any) -> None:
    """Заполняет список нашими организациями (сохранённые профили)."""
    dialog.org_combo.blockSignals(True)
    dialog.org_combo.clear()
    dialog.org_combo.addItem("— выберите организацию —", "")
    for inn, profile in sorted(
        dialog.saved_profiles.items(),
        key=lambda item: str(item[1].get("full_name", "")).lower(),
    ):
        name = str(profile.get("full_name")
                   or profile.get("short_name") or inn).strip()
        dialog.org_combo.addItem(f"{name} (ИНН {inn})", inn)
    dialog.org_combo.addItem("➕ Добавить организацию…", ADD_ORGANIZATION)
    dialog.org_combo.blockSignals(False)


def select_saved_organization(dialog: Any) -> None:
    """Выбирает в списке ту организацию, что сохранена в профиле."""
    inn = str(
        dialog.profile.get("organization_inn") or dialog.profile.get("inn") or ""
    ).strip()
    if not inn:
        return
    for index in range(dialog.org_combo.count()):
        if str(dialog.org_combo.itemData(index) or "") == inn:
            dialog.org_combo.setCurrentIndex(index)
            return


def update_organization_hint(dialog: Any) -> None:
    """Подсказка, пока не добавлено ни одной своей организации."""
    if dialog.saved_profiles:
        return
    dialog.org_label.setText(
        "Организации ещё не добавлены. Нажмите «Реквизиты и добавление "
        "организации…» и найдите организацию в справочнике по ИНН или "
        "названию — она запомнится и появится в списке."
    )


def select_organization(dialog: Any) -> None:
    """
    Выбор нашей организации из сохранённых профилей.

    Список содержит только наши юрлица (ООО и ИП): в справочнике
    организации лежат все контрагенты, и показывать их целиком
    бессмысленно. Нужная организация добавляется один раз — через
    пункт «Добавить организацию…» (поиск по ИНН или названию).
    """
    data = dialog.org_combo.currentData()
    if data == ADD_ORGANIZATION:
        dialog._on_edit_profile()
        return
    inn = str(data or "").strip()
    if not inn:
        return
    dialog.profile = dict(dialog.saved_profiles.get(inn) or {})
    dialog.org_label.setText(organization_summary(dialog.profile))
    # Подписант привязан к организации: у ООО подписывает директор, у ИП —
    # сам предприниматель. Поле обновляется ВСЕГДА, иначе при переключении
    # остаётся подписант предыдущего юрлица (баг 06.12.2026: выбрали ИП,
    # а в подписи остался директор ООО).
    dialog.signer_fio.setText(str(dialog.profile.get("director_name", "")))
    dialog.signer_position.setText(
        str(dialog.profile.get("director_position", ""))
    )
    dialog.org_phone.setText(str(dialog.profile.get("phone", "")))


def apply_edited_profile(dialog: Any, new_profile: Dict[str, Any],
                         services: Services) -> None:
    """Применить профиль, возвращённый диалогом реквизитов."""
    dialog.profile = dict(new_profile)
    services.save_profile(dialog.profile)
    inn = str(dialog.profile.get("organization_inn") or "").strip()
    if inn:
        dialog.saved_profiles[inn] = dict(dialog.profile)
    dialog._fill_organization_combo()
    dialog._select_saved_organization()
    dialog.org_label.setText(organization_summary(dialog.profile))
    # Подписант из профиля: его вводят здесь же, и он относится к
    # выбранной организации, а не к предыдущей.
    dialog.signer_fio.setText(str(dialog.profile.get("director_name", "")))
    dialog.signer_position.setText(
        str(dialog.profile.get("director_position", ""))
    )
    dialog.org_phone.setText(str(dialog.profile.get("phone", "")))


def save_profile_phone(dialog: Any, services: Services) -> Optional[str]:
    """Сохранить телефон организации в профиль; вернуть текст ошибки или None."""
    phone = dialog.org_phone.text().strip()
    if not phone:
        return "Впишите номер телефона организации."
    inn = str(dialog.profile.get("organization_inn") or "").strip()
    if not inn:
        return ("Сначала выберите организацию в списке "
                "«Наша организация».")
    dialog.profile = dict(dialog.profile, phone=phone)
    if not services.save_profile(dialog.profile):
        return "Не удалось сохранить профиль организации."
    dialog.saved_profiles[inn] = dict(dialog.profile)
    logger.info("Телефон организации сохранён в профиль")
    return None


def customer_record_at(dialog: Any, index: int) -> Optional[Dict[str, Any]]:
    """Запись справочника по индексу списка (0 — ручной ввод)."""
    if index <= 0 or index > len(dialog._customer_records):
        return None
    return dialog._customer_records[index - 1]


def apply_customer_record(dialog: Any, index: int) -> None:
    """Заполняет поля заказчика выбранной записью справочника."""
    rec = customer_record_at(dialog, index)
    dialog._customer_record = rec
    if not rec:
        return
    name = (rec.get("full_name") or rec.get("short_name") or "").strip()
    if name:
        dialog.customer_name.setText(name)
    if rec.get("inn"):
        dialog.customer_inn.setText(str(rec["inn"]))
    if rec.get("phone"):
        dialog.customer_phone.setText(str(rec["phone"]))


def fill_customer_combo(dialog: Any, services: Services,
                        customer: Dict[str, Any]) -> None:
    """
    Заполняет список заказчиков из справочника.

    По умолчанию выбирается заказчик из договора (по ИНН), а если его
    нет — заказчик по умолчанию (JCS). Пункт «ввести вручную» нужен для
    разового заказчика, которого нет в справочнике.
    """
    try:
        records = unique_customers(
            services.get_all_organizations(is_carrier=False)
        )
    except Exception as exc:  # noqa: BLE001 — окно не должно падать
        logger.warning("Заказчики: справочник не прочитан (%s)",
                       type(exc).__name__)
        records = []
    dialog._customer_records = records

    blocked = dialog.customer_combo.blockSignals(True)
    try:
        dialog.customer_combo.clear()
        dialog.customer_combo.addItem("— ввести вручную —", None)
        for rec in records:
            title = (rec.get("short_name")
                     or rec.get("full_name") or "без названия")
            dialog.customer_combo.addItem(
                f"{title} (ИНН {rec.get('inn', '')})", rec.get("id"),
            )

        # Заказчик у нас всегда JCS: он выбирается даже если в договоре
        # записана наша организация (дефект 11.12.2026 — «Контур всё
        # равно подгружает нас в заказчика»).
        default_index = preferred_customer_index(
            records, None, default_inn=services.default_customer_inn(),
            prefer_default=True,
        )
        index = default_index + 1 if default_index >= 0 else 0
        if index == 0:
            # JCS в справочнике нет — тогда заказчик из договора.
            desired_inn = "".join(
                ch for ch in str(customer.get("inn") or "") if ch.isdigit()
            )
            if desired_inn:
                for position, rec in enumerate(records):
                    inn = "".join(
                        ch for ch in str(rec.get("inn") or "")
                        if ch.isdigit()
                    )
                    if inn == desired_inn:
                        index = position + 1
                        break
        dialog.customer_combo.setCurrentIndex(index)
    finally:
        dialog.customer_combo.blockSignals(blocked)
    dialog.customer_combo.currentIndexChanged.connect(
        dialog._on_customer_record_changed
    )


def load_terminals(dialog: Any, services: Services) -> None:
    """Заполняет список складов из справочника (по частоте и алфавиту)."""
    try:
        rows = services.get_terminals()
    except Exception as exc:  # noqa: BLE001 — окно не должно падать
        logger.warning("Справочник терминалов: %s", type(exc).__name__)
        rows = []
    dialog.terminal_combo.blockSignals(True)
    dialog.terminal_combo.clear()
    dialog.terminal_combo.addItem("— ввести вручную —", "")
    for row in rows:
        name = str(row.get("name") or "").strip()
        inn = str(row.get("inn") or "").strip()
        label = f"{name} (ИНН {inn})" if inn else name
        dialog.terminal_combo.addItem(label, row)
    dialog.terminal_combo.blockSignals(False)


def select_terminal(dialog: Any) -> None:
    """Выбор склада подставляет его реквизиты в поля."""
    row = dialog.terminal_combo.currentData()
    if not isinstance(row, dict):
        return
    dialog.terminal_name.setText(str(row.get("name") or ""))
    dialog.terminal_inn.setText(str(row.get("inn") or ""))
    dialog.terminal_kpp.setText(str(row.get("kpp") or ""))
    dialog.terminal_phone.setText(str(row.get("phone") or ""))


def save_terminal(dialog: Any, services: Services) -> Tuple[str, str]:
    """Сохраняет склад в справочник; вернуть (уровень, текст) для окна."""
    name = dialog.terminal_name.text().strip()
    if not name:
        return "warning", "Укажите наименование склада."
    terminal_id = services.save_terminal({
        "name": name,
        "inn": dialog.terminal_inn.text().strip(),
        "kpp": dialog.terminal_kpp.text().strip(),
        "phone": dialog.terminal_phone.text().strip(),
    })
    if not terminal_id:
        return "warning", "Не удалось сохранить склад в справочник."
    dialog._load_terminals()
    return "information", "Склад сохранён в справочник."


def row_by_button(dialog: Any, button: Any) -> Dict[str, Any]:
    """Блок грузополучателя, которому принадлежит нажатая кнопка."""
    for row in getattr(dialog, "unloading_rows", []) or []:
        if button in (
            row.get("find_inn"), row.get("find_phone"), row.get("save"),
        ):
            return row
    return (dialog.unloading_rows or [{}])[0]


def save_salon(dialog: Any, services: Services) -> Tuple[str, str]:
    """Сохраняет реквизиты салона в карточку точки выгрузки."""
    row = row_by_button(dialog, dialog.sender())
    point = row.get("point") or {}
    rec = dialog._point_record(point, "unloading")
    addr_id = rec.get("id") or point.get("address_id")
    if not addr_id:
        return ("warning",
                "Точка выгрузки не найдена в справочнике — сохранить некуда.")
    found = getattr(dialog, "_found_salon", {}) or {}
    values = row_values(row)
    values = {
        "salon_name": values["name"],
        "salon_inn": values["inn"],
        "salon_kpp": values["kpp"],
        "salon_phone": values["phone"],
    }
    for key in ("ogrn", "email"):
        if found.get(key) and not rec.get(f"salon_{key}"):
            values[f"salon_{key}"] = found[key]
    if services.set_address_salon(int(addr_id), values):
        return "information", "Реквизиты салона сохранены в справочник."
    return "warning", "Не удалось сохранить: нет данных для записи."


# ─────────────────────────────────────────────────────────────
# Прочее: входящая накладная, профиль, ИНН заказчика
# ─────────────────────────────────────────────────────────────

def apply_incoming(dialog: Any, title: Dict[str, Any]) -> None:
    """
    Переносит данные накладной контрагента в форму.

    Заменяются номер, дата, транспорт и груз; заказчик и заявка
    заполняются, только если в форме пусто, — чужой документ не должен
    затирать уже введённые реквизиты наших сторон. Маппинг «титул →
    значения» — в ``services.etrn.incoming.incoming_form``.
    """
    from services.etrn.incoming import incoming_form

    form = incoming_form(title or {})
    if form.number:
        dialog.number_edit.setText(form.number)
    if form.date:
        dialog.date_edit.setText(form.date)
    if form.order_number and not dialog.order_number.text().strip():
        dialog.order_number.setText(form.order_number)
    if form.order_date and not dialog.order_date.text().strip():
        dialog.order_date.setText(form.order_date)

    if form.customer_name and not dialog.customer_name.text().strip():
        dialog.customer_name.setText(form.customer_name)
        if form.customer_inn and not dialog.customer_inn.text().strip():
            dialog.customer_inn.setText(form.customer_inn)
        if form.customer_phone and not dialog.customer_phone.text().strip():
            dialog.customer_phone.setText(form.customer_phone)

    if form.vehicle_type:
        dialog.vehicle_type.setText(form.vehicle_type)
    if form.vehicle_capacity:
        dialog.vehicle_capacity.setText(form.vehicle_capacity)
    if form.vehicle_volume:
        dialog.vehicle_volume.setText(form.vehicle_volume)
    if form.vehicle_owner_type:
        index = dialog.owner_type.findData(form.vehicle_owner_type)
        if index >= 0:
            dialog.owner_type.setCurrentIndex(index)
    if form.lease_number:
        dialog.lease_number.setText(form.lease_number)
    if form.lease_date:
        dialog.lease_date.setText(form.lease_date)
    if form.lease_inn:
        dialog.lease_inn.setText(form.lease_inn)

    if form.trailer_type:
        dialog.trailer_type.setText(form.trailer_type)
    if form.trailer_capacity:
        dialog.trailer_capacity.setText(form.trailer_capacity)
    if form.trailer_volume:
        dialog.trailer_volume.setText(form.trailer_volume)
    if form.trailer_owner_type:
        index = dialog.trailer_owner_type.findData(form.trailer_owner_type)
        if index >= 0:
            dialog.trailer_owner_type.setCurrentIndex(index)
    if form.trailer_lease_number:
        dialog.trailer_lease_number.setText(form.trailer_lease_number)
    if form.trailer_lease_date:
        dialog.trailer_lease_date.setText(form.trailer_lease_date)
    if form.trailer_lease_inn:
        dialog.trailer_lease_inn.setText(form.trailer_lease_inn)

    if form.vehicles:
        dialog.vehicles = [dict(vehicle) for vehicle in form.vehicles]
        dialog.cargo_table.setRowCount(len(dialog.vehicles))
        dialog._fill_cargo_table()

    if form.loading_address:
        dialog.loading_address_label.setText(
            _clean_point_address(form.loading_address)
        )
    if form.loading_date:
        dialog.loading_date.setText(form.loading_date)
    if form.loading_time:
        dialog.loading_time.setText(form.loading_time)
    if form.loading_depart_time:
        dialog.loading_depart_time.setText(form.loading_depart_time)
    if form.loading_timezone and not dialog.loading_timezone.text().strip():
        dialog.loading_timezone.setText(form.loading_timezone)


def ensure_builtin_specs() -> None:
    """Приводит справочник моделей к проверенным данным (окно не падает)."""
    from services.etrn.model_specs import load_builtin_specs

    try:
        load_builtin_specs()
    except Exception as exc:  # noqa: BLE001 — окно не должно падать
        logger.warning("Встроенный справочник моделей: %s", type(exc).__name__)


def suggest_default_salon_inn(dialog: Any, services: Services) -> None:
    """
    Тихо подставляет ИНН первого салона, если он не заполнен.

    Ошибка или неоднозначное совпадение — просто ничего не делаем:
    при открытии окна оператору не нужен диалог о том, чего нет.
    """
    from services.etrn import salon_lookup

    rows = getattr(dialog, "unloading_rows", []) or []
    if not rows:
        return
    row = rows[0]
    if row["inn"].text().strip():
        return
    name = row["name"].text().strip()
    if not name:
        return
    city, street = point_geo(dialog, services, row)
    try:
        found = salon_lookup.find_salon(name, city, street)
    except Exception as exc:  # noqa: BLE001 — окно не должно падать
        logger.warning("DaData при открытии: %s", type(exc).__name__)
        return
    if not found or row["inn"].text().strip():
        return
    row["inn"].setText(found["inn"])
    if found.get("kpp") and not row["kpp"].text().strip():
        row["kpp"].setText(found["kpp"])
    dialog._found_salon = found
    logger.info("ИНН салона подобран автоматически")


def find_customer_inn(dialog: Any) -> Tuple[str, str]:
    """Поиск ИНН заказчика по названию; вернуть (уровень, текст)."""
    from services.etrn import salon_lookup

    name = dialog.customer_name.text().strip()
    if not name:
        return "warning", "Сначала впишите наименование заказчика."
    found = salon_lookup.find_salon(name)
    if not found:
        return ("information",
                "DaData не нашёл однозначного совпадения. Введите ИНН вручную.")
    dialog.customer_inn.setText(found["inn"])
    if found.get("name") and not dialog.customer_name.text().strip():
        dialog.customer_name.setText(found["name"])
    dialog.found_customer = found
    return "information", f"Найден ИНН {found['inn']}."


def save_party_phone(dialog: Any, services: Services,
                     key: str) -> Tuple[str, str]:
    """Сохранить телефон стороны в карточку; вернуть (уровень, текст)."""
    label = "перевозчика" if key == "carrier" else "заказчика"
    phone_widget = (
        dialog.carrier_phone if key == "carrier" else dialog.customer_phone
    )
    phone = phone_widget.text().strip()
    if not phone:
        return "warning", f"Впишите номер телефона {label}."
    is_carrier = key == "carrier"
    party = (dialog.contract.carrier if is_carrier
             else dialog.contract.customer) or {}
    org_id = party.get("id")
    if not org_id:
        return ("warning",
                f"Карточка {label} не найдена в справочнике — сохранить некуда.")
    org = services.load_organization(int(org_id), is_carrier=is_carrier)
    if not org:
        return ("warning",
                f"Карточка {label} не найдена в справочнике — сохранить некуда.")
    org["phone"] = phone
    if not is_carrier:
        name = dialog.customer_name.text().strip()
        if name:
            org["full_name"] = name
        inn = dialog.customer_inn.text().strip()
        if inn:
            org["inn"] = inn
    if services.update_organization(int(org_id), org, is_carrier=is_carrier):
        return "information", f"Реквизиты {label} сохранены в справочник."
    return "warning", f"Не удалось сохранить реквизиты {label}."


__all__ = [
    "ComboSpec",
    "GenerationItem",
    "Services",
    "SuggestPlan",
    "all_unloadings",
    "apply_customer_record",
    "apply_edited_profile",
    "apply_incoming",
    "apply_known_tech",
    "cargo_combo_changed",
    "cargo_distribution_message",
    "cargo_pairs",
    "cargo_table_rows",
    "cargo_vehicles",
    "check_problems",
    "collect_data",
    "collect_extra",
    "customer_record_at",
    "ensure_builtin_specs",
    "file_summary",
    "fill_customer_combo",
    "fill_from_data",
    "fill_organization_combo",
    "fill_points_combo",
    "find_customer_inn",
    "generation_plan",
    "lease_payload",
    "load_terminals",
    "loading_combo_spec",
    "loading_point",
    "loading_point_update",
    "next_document_number",
    "normalize_plate",
    "organization_summary",
    "participant_issues",
    "point_by_combo",
    "point_geo",
    "point_record",
    "problems_hint",
    "record",
    "record_by_id",
    "refresh_cargo_from_specs",
    "refresh_cargo_loading_combos",
    "refresh_cargo_unloading_combos",
    "row_by_button",
    "row_values",
    "save_cargo_models",
    "save_known_tech",
    "save_party_phone",
    "save_profile_phone",
    "save_salon",
    "save_terminal",
    "save_truck_models",
    "search_point_record",
    "select_organization",
    "select_saved_organization",
    "select_terminal",
    "suggest_default_salon_inn",
    "suggest_specs_plan",
    "tech_spec",
    "trailer_plate",
    "truck_plate",
    "unloading_combo_spec",
    "unloading_point",
    "unloading_point_update",
    "unloading_points_payload",
    "unloading_record",
    "update_organization_hint",
    "watchers_text",
]
