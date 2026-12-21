#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Инструменты Максимилиана: заполнение из справочников и разбор текста.

Перенесено из services/agent/tools/registry.py (шаг «разбиение огромных
файлов», 04.12.2026); прежние имена ре-экспортируются из registry.py.
"""

import json
import logging
from typing import Any, Dict, List, Optional, Tuple

from services.agent.tools.registry import (
    AgentContext,
    _MISSING,
    _call,
    _error,
    _ok,
    _short,
    _tab_for_key,
    _window_tab_keys,
)
from services.agent.tools.registry_form import (
    _DRIVER_VEHICLE_COLUMNS,
    _current_window_or_error,
    _resolve_section,
    fill_fields,
)

logger = logging.getLogger("core.agent.tools")


def _fill_from_entity(context: AgentContext, entity_type: str = "",
                      entity_id: int = 0, **_) -> Dict[str, Any]:
    """
    Подтягивает данные записи справочника в форму.

    НЕ заполняет форму сама: возвращает НАБОР ПОЛЕЙ, который агент
    показывает оператору и после подтверждения раскладывает вызовами
    fill_field. Так подтверждение одно на всю операцию, а оператор видит
    список значений до записи (задание, часть G.2).

    :param entity_type: driver | carrier | customer | vehicle;
    :param entity_id: ID записи (его вернул поиск).
    """
    from db.crud.drivers import load_driver
    from db.crud.organizations import load_organization
    from db.crud.vehicles import load_driver_vehicle

    kind = str(entity_type or "").strip().casefold()
    try:
        record_id = int(entity_id)
    except (TypeError, ValueError):
        return _error("entity_id должен быть числом (ID записи из поиска)")

    #: Блоки тягача и полуприцепа — только у водителя (у остальных пусто).
    blocks: Dict[str, Dict[str, Any]] = {}

    if kind == "driver":
        record = load_driver(record_id)
        if not record:
            return _error(f"водитель с ID={record_id} не найден")
        fields = {
            key: record.get(key)
            for key in (
                "full_name", "birth_date", "birth_place", "document_type",
                "document_country", "passport_series", "passport_number",
                "passport_issue_date", "document_expiry_date",
                "passport_issuer", "passport_code", "registration_address", "license_series",
                "license_number", "license_issue_date", "license_expiry_date",
                "license_categories", "phone",
            )
            if str(record.get(key) or "").strip()
        }
        target = "driver_tab"
        title = _short(record.get("full_name"))
        # Тягач и полуприцеп водителя отдаются ОТДЕЛЬНЫМИ блоками: это две
        # части одной вкладки формы, и смешивать их с полями водителя нельзя.
        # Имена колонок driver_vehicles (tractor_plate) не совпадают с
        # именами полей формы (plate_number) — переводим явно, как это
        # делает MainWindow._load_driver_from_db.
        vehicle = load_driver_vehicle(record_id)
        if vehicle:
            for block, columns in _DRIVER_VEHICLE_COLUMNS.items():
                values = {
                    field_name: vehicle.get(column)
                    for field_name, column in columns.items()
                    if str(vehicle.get(column) or "").strip()
                }
                if values:
                    blocks[block] = values

    elif kind in ("carrier", "customer"):
        record = load_organization(record_id, is_carrier=(kind == "carrier"))
        if not record:
            return _error(f"запись с ID={record_id} не найдена")
        fields = {
            key: record.get(key)
            for key in (
                "full_name", "short_name", "inn", "kpp", "ogrn",
                "legal_address", "actual_address", "bank_account", "bik",
                "correspondent_account", "bank_name", "director_name",
                "director_position", "phone", "email", "entity_type", "basis",
            )
            if str(record.get(key) or "").strip()
        }
        target = "carrier_tab" if kind == "carrier" else "customer_tab"
        title = _short(record.get("full_name") or record.get("short_name"))

    elif kind == "vehicle":
        import sqlite3

        from db.connection import get_connection

        conn = get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT vin, brand_model, plate_number, year, color, vehicle_type "
                "FROM vehicles WHERE id = ?",
                (record_id,),
            )
            row = cursor.fetchone()
        except sqlite3.DatabaseError as e:
            return _error(f"транспорт не прочитан: {e}")
        finally:
            conn.close()
        if not row:
            return _error(f"транспорт с ID={record_id} не найден")
        keys = ("vin", "brand_model", "plate_number", "year", "color", "vehicle_type")
        fields = {
            key: value for key, value in zip(keys, row)
            if str(value if value is not None else "").strip()
        }
        target = "vehicles_tab"
        title = _short(f"{row[1] or ''} {row[2] or ''}".strip())

    else:
        return _error(
            "неизвестный тип записи: ожидается driver, carrier, customer "
            "или vehicle",
            given=entity_type,
        )

    if not fields and not blocks:
        return _error(f"у записи ID={record_id} нет заполненных полей")

    # Пустые значения в форму не отдаём: подтверждать нечего.
    data: Dict[str, Any] = {
        "entity_type": kind, "entity_id": record_id, "title": title,
        "target": target, "fields": fields,
    }
    for block, values in (blocks or {}).items():
        data[block] = values
    count = len(fields) + sum(len(values) for values in (blocks or {}).values())
    return _ok(
        data,
        message=(
            f"найдено полей: {count}. Показать оператору и после "
            f"подтверждения заполнить"
        ),
    )


def _fill_entity_fields(context: AgentContext, fields: Any = None,
                        tractor: Any = None, trailer: Any = None,
                        **_) -> Dict[str, Any]:
    """
    Заполняет форму набором полей (опасное действие, требует подтверждения).

    Вызывается после fill_from_entity: модель передаёт сюда ровно то, что
    вернул предыдущий инструмент, — поля записи и (для водителя) отдельные
    блоки тягача и полуприцепа.
    """
    window, error = _current_window_or_error(context)
    if error:
        return error
    if not isinstance(fields, dict) or not fields:
        return _error("не переданы поля для заполнения")

    prepared: Dict[str, Any] = dict(fields)
    # Блоки тягача и полуприцепа раскладываются с префиксом раздела: так их
    # понимает fill_fields (это два блока одной вкладки формы).
    if isinstance(tractor, dict) and tractor:
        prepared.update({f"tractor.{key}": value for key, value in tractor.items()})
    if isinstance(trailer, dict) and trailer:
        prepared.update({f"trailer.{key}": value for key, value in trailer.items()})

    report = fill_fields(window, prepared)
    if not report["filled"]:
        return _error("ни одно поле заполнить не удалось", details=report["failed"])
    return _ok(
        {"filled": report["filled"], "failed": report["failed"]},
        message=f"заполнено полей: {len(report['filled'])}",
    )


# ─────────────────────────────────────────────────────────────
# B.3-плюс. Разбор текста оператора и автозаполнение (задание, часть 1)
# ─────────────────────────────────────────────────────────────

#: Ключи машин, которые таблица ТС принимает в fill_data.
_VEHICLE_KEYS = ("vin", "brand_model", "plate_number", "year", "color",
                 "vehicle_type")

#: Поля организаций, которые переносятся в форму (те же, что у
#: fill_from_entity: инструменты раскладывают один и тот же набор).
_ORGANIZATION_FORM_FIELDS = (
    "full_name", "short_name", "inn", "kpp", "ogrn", "legal_address",
    "actual_address", "bank_account", "bik", "correspondent_account",
    "bank_name", "director_name", "director_position", "phone", "email",
    "entity_type", "basis",
)


def _entity_form_fields(record: Dict[str, Any]
                        ) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]]]:
    """
    Запись базы → поля формы (и блоки тягача/полуприцепа для водителя).

    Те же правила, что у ``_fill_from_entity``: у водителя тягач и
    полуприцеп — отдельные блоки, и имена колонок базы (``tractor_plate``)
    отличаются от имён полей формы (``plate_number``).
    """
    fields = {
        key: record.get(key)
        for key in _ORGANIZATION_FORM_FIELDS
        if str(record.get(key) if record.get(key) is not None else "").strip()
    }
    blocks: Dict[str, Dict[str, Any]] = {}
    for block, columns in _DRIVER_VEHICLE_COLUMNS.items():
        values = {
            name: record.get(column)
            for name, column in columns.items()
            if str(record.get(column) if record.get(column) is not None else "").strip()
        }
        if values:
            blocks[block] = values
    return fields, blocks


def _parsed_items(arguments: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Правки оператора из диалога превью (пусто — правок не было)."""
    raw = arguments.get("items")
    if raw is None:
        return []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (TypeError, ValueError):
            return []
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def _parsed_vehicles(arguments: Dict[str, Any]) -> Optional[List[Dict[str, Any]]]:
    """Машины из правок превью (None — правок нет, берём разбор текста)."""
    raw = arguments.get("vehicles")
    if raw is None:
        return None
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (TypeError, ValueError):
            return None
    if not isinstance(raw, list):
        return None
    return [dict(row) for row in raw if isinstance(row, dict)]


def _fill_parsed(context: AgentContext, text: str = "",
                 items: Any = None, vehicles: Any = None,
                 use_dadata: bool = True, **_) -> Dict[str, Any]:
    """
    Автозаполнение формы из текста оператора (задание, часть 1, A.5).

    Разбор делает ``services/agent/tools/fill_parser.py`` (ядро без Qt и базы), здесь —
    раскладка по существующим механизмам формы:

      * поля договора, перевозчика, заказчика, водителя и машины —
        ``fill_fields`` (он же используют fill_field / fill_entity_fields);
      * точки маршрута — таблицы погрузок и выгрузок вкладки «Договор»:
        это СПИСКИ, а не поля, и заполняются одним вызовом fill_data;
      * строки таблицы ТС — ``vehicles_tab.fill_data`` списком;
      * запись из справочника (её нашёл разбор) — ``fill_from_entity``,
        чтобы не дублировать правила «какие поля берём из записи».

    Функция НЕ спрашивает подтверждения: его получает агент ДО вызова
    (``requires_confirmation=True`` у инструмента), а оператор видит и
    правит значения в диалоге превью.

    :param items: правки оператора (``[{section, field, value}, …]``);
    :param vehicles: правки по машинам (``[{vin, brand_model}, …]``);
    :param use_dadata: спрашивать ли DaData про адреса.
    """
    from services.agent.tools.fill_parser import parse_text

    if not str(text or "").strip():
        return _error("не передан текст с данными")

    window, error = _current_window_or_error(context)
    if error:
        return error

    parsed = parse_text(text, use_dadata=bool(use_dadata))
    edits = _parsed_items({"items": items}) if items is not None else []
    if edits or vehicles is not None:
        # Правки превью: значения подменяются, стороны и адреса ищутся заново.
        parsed.apply_overrides(edits, vehicles=vehicles)

    if parsed.is_empty:
        return _error(
            "в тексте не нашлось данных для формы",
            unparsed=parsed.unresolved,
        )

    filled: Dict[str, Any] = {}
    failed: Dict[str, str] = {}
    details: List[str] = []

    # ── 1. Поля договора ──
    contract = dict(parsed.contract_fields())
    if contract:
        report = fill_fields(window, {name: value
                                      for name, value in contract.items()})
        filled.update(report["filled"])
        failed.update(report["failed"])

    # ── 2. Точки маршрута: это списки строк, а не поля ──
    contract_tab = _tab_for_key(window, "contract_tab")
    for section, title in (("loading", "погрузка"), ("unloading", "выгрузка")):
        rows = parsed.point_rows(section)
        if not rows:
            continue
        if contract_tab is None:
            failed[title] = "вкладка «Договор» не открыта"
            continue
        key = "loadings" if section == "loading" else "unloadings"
        result = _call(contract_tab, "fill_data", {key: rows})
        if result is _MISSING:
            failed[title] = "форма не приняла точки маршрута"
            continue
        filled[f"contract.{key}"] = len(rows)
        details.append(f"{title}: {len(rows)}")

    # ── 3. Машины: строки таблицы ТС ──
    if parsed.vehicles:
        vehicle_tab = _tab_for_key(window, "vehicles_tab")
        rows = [{key: value for key, value in vehicle.items()
                 if key in _VEHICLE_KEYS and str(value or "").strip()}
                for vehicle in parsed.vehicles]
        rows = [row for row in rows if row.get("vin")]
        if vehicle_tab is None:
            failed["машины"] = "таблица «Перевозимые ТС» не открыта"
        elif not rows:
            failed["машины"] = "в разборе нет ни одного VIN"
        else:
            result = _call(vehicle_tab, "fill_data", rows)
            if result is _MISSING:
                failed["машины"] = "таблица ТС не приняла данные"
            else:
                filled["vehicles_tab.vehicles"] = len(rows)
                details.append(f"машины: {len(rows)}")

    # ── 4. Стороны: запись из базы (её нашёл разбор) ──
    for section, entity_type in (("carrier", "carrier"),
                                 ("customer", "customer")):
        record = parsed.entities.get(section) or {}
        record_id = record.get("id")
        if not record_id:
            continue
        result = _fill_from_entity(context, entity_type=entity_type,
                                   entity_id=int(record_id))
        if not result.get("ok"):
            failed[section] = result.get("error", "запись не подтянулась")
            continue
        data = result.get("data") or {}
        fields, blocks = _entity_form_fields(data.get("fields") or {})
        #: Раздел указывается ЯВНО (`carrier_tab.full_name`). Без раздела
        #: fill_fields ищет поле по порядку вкладок, а `full_name` есть и у
        #: водителя, и у перевозчика — имя перевозчика уезжало в водителя.
        tab_key = _resolve_section(section, _window_tab_keys(window)) \
            or f"{section}_tab"
        prepared: Dict[str, Any] = {f"{tab_key}.{key}": value
                                    for key, value in fields.items()}
        for block, values in blocks.items():
            prepared.update({f"{block}.{key}": value
                             for key, value in values.items()})
        report = fill_fields(window, prepared)
        filled.update(report["filled"])
        failed.update(report["failed"])
        details.append(f"{section}: {len(report['filled'])}")

    total = len(filled)
    logger.info(
        "Разбор текста: заполнено полей %s, не удалось %s",
        total, len(failed),
    )
    if not total:
        return _error(
            "ни одно поле заполнить не удалось",
            details=failed,
            unparsed=parsed.unresolved,
        )

    counts = parsed.counts()
    return _ok(
        {
            "filled": filled,
            "failed": failed,
            "unparsed": parsed.unresolved,
            "warnings": parsed.warnings,
            "counts": counts,
            "tabs": parsed.tabs_of(),
        },
        message=(
            f"заполнено полей: {total}"
            + (f" (машин: {counts['vehicles']})" if counts["vehicles"] else "")
        ),
    )


def _parse_and_fill(context: AgentContext, text: str = "",
                    items: Any = None, vehicles: Any = None,
                    use_dadata: bool = True, **_) -> Dict[str, Any]:
    """
    Разбор текста с данными и заполнение формы (опасное действие, часть 1).

    Оператор пишет текст («Вины: … Загрузка: … Сумма: …»), Максимилиан
    разбирает его и заполняет форму. Показывает превью диалог подтверждения
    (``ui/agent_fill_preview.py``) — оператор видит «поле → значение → куда»
    и может поправить значения прямо в таблице.

    Отдельный инструмент-разбор (без записи в форму) не нужен: превью
    строит сам диалог по аргументу ``text``, а разбор — чистая функция
    ``services/agent/tools/fill_parser.py::parse_text``.

    :param items: правки оператора из превью (``[{section, field, value}]``).
        Добавляются диалогом к аргументам вызова, модель их не заполняет.
    :param vehicles: правки по машинам из превью (``[{vin, brand_model}]``).
    """
    return _fill_parsed(context, text=text, items=items, vehicles=vehicles,
                        use_dadata=use_dadata)

