#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Импорт таблицы Excel с перевозимыми машинами (задача «А+В»).

Что это
-------
Оператору присылают таблицу (`Новая таблица.xlsx` и подобные) с VIN, маркой,
местами погрузки/выгрузки и маршрутом, а он переносит её в программу руками.
Импорт делает это за один шаг: разбирает файл, находит места в справочнике
адресов, собирает маршрут и показывает результат для проверки — после чего
переносит данные в форму.

Важные свойства
---------------
  * **шапка главнее догадки**: если в листе есть узнаваемая строка подписей
    («Пункт погрузки», «Пункт разгрузки», «Дилер»…), роли берутся из неё;
    файлы без шапки по-прежнему разбираются по содержимому (`columns.py`),
    а не по номерам граф;
  * **раскладка запоминается** (`layout_store.py`): один раз поправили — дальше
    файлы этого заказчика разбираются по выученным ролям;
  * **в базу импорт не пишет**: перенос идёт в форму (вкладки «Договор» и
    «Перевозимые авто») через их обычные `fill_data`, как у распознавания;
  * **ничего не угадывается молча**: всё, что не нашлось или распознано
    неуверенно, попадает в `problems` и показывается оператору.

Границы
-------
Пакет не знает про Qt. Диалог и перенос в форму живут в `ui/`
(`table_import_dialog.py`, `table_import_apply.py`). Поэтому ядро импорта
проверяется без интерфейса и без рабочей базы.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

from services.table_import.columns import (  # noqa: F401  (реэкспорт для API)
    IMPORT_ROLES,
    ROLE_DATE,
    ROLE_LOADING,
    ROLE_LOADING_CITY,
    ROLE_LOADING_DATE,
    ROLE_LOADING_NAME,
    ROLE_MODEL,
    ROLE_SALON_INN,
    ROLE_TITLES,
    ROLE_TRIM,
    ROLE_UNLOADING,
    ROLE_UNLOADING_CITY,
    ROLE_UNLOADING_DATE,
    ROLE_UNLOADING_NAME,
    ROLE_VIN,
    ColumnProfile,
    describe_roles,
    detect_roles,
    detect_sheet_roles,
    find_header,
    layout_signature,
    profile_columns,
    roles_are_valid,
    saved_layout_conflicts_with_header,
    saved_layout_is_stale,
)
from services.table_import.directory import load_directory
from services.table_import.layout_store import (
    default_path as layouts_path,
    find_layout,
    remember_layout,
)
from services.table_import.plan import ImportPlan, PointRow, VehicleRow, build_plan
from services.table_import.points import (
    POINT_LOADING,
    POINT_UNLOADING,
    DirectoryRecord,
    ResolvedPoint,
    resolve_point,
)
from services.table_import.reader import (
    Sheet,
    TableImportError,
    read_xlsx,
)
from services.table_import.route import build_route, merge_routes
from services.table_import.salons import SalonSaveResult, save_plan_points


def detect_layout(sheet: Sheet, storage_path: Optional[Path] = None) -> dict:
    """
    Роли колонок для прочитанной таблицы: сохранённая раскладка или догадка.

    Возвращает словарь с ключами `roles`, `signature`, `known`, `title`,
    `header_row`:
      * `known=True` — роли взяты из сохранённой раскладки;
      * `known=False` — определены по содержимому (оператор может поправить
        и нажать «запомнить» в диалоге).

    `header_row` — строка шапки таблицы (0-based), -1 — шапки нет. Шапка
    («Пункт погрузки», «Пункт разгрузки»…) главнее догадки по содержимому.
    Старая сохранённая раскладка (до правил с шапкой), которая ей
    противоречит, считается устаревшей — как и в диалоге импорта.
    """
    profiles = profile_columns(sheet)
    signature = layout_signature(profiles)
    header_row, header_roles = find_header(sheet)
    saved = find_layout(signature, sheet.width, storage_path)
    if saved is not None:
        roles = dict(saved.get("roles") or {})
        stale = (saved_layout_is_stale(roles, profiles)
                 or saved_layout_conflicts_with_header(
                     roles, int(saved.get("version") or 0), header_roles))
        if roles_are_valid(roles, sheet.width) and not stale:
            return {
                "roles": roles,
                "signature": signature,
                "known": True,
                "title": str(saved.get("title") or ""),
                "header_row": header_row,
            }
    return {
        "roles": detect_sheet_roles(sheet, profiles),
        "signature": signature,
        "known": False,
        "title": "",
        "header_row": header_row,
    }


def prepare_import(path: Any, *,
                   directory: Optional[Sequence[DirectoryRecord]] = None,
                   existing_vins: Iterable[str] = (),
                   storage_path: Optional[Path] = None) -> ImportPlan:
    """
    Главный вход: файл → готовый план импорта.

    :param path: путь к xlsx;
    :param directory: записи справочника адресов; None — прочитать из базы
        (в тестах передаётся свой список);
    :param existing_vins: VIN, уже заполненные в форме (для замечания);
    :param storage_path: файл сохранённых раскладок (в тестах — свой).
    """
    sheet = read_xlsx(path)
    layout = detect_layout(sheet, storage_path)
    records: Sequence[DirectoryRecord]
    if directory is None:
        records = load_directory()
    else:
        records = directory
    return build_plan(
        sheet,
        layout["roles"],
        records,
        signature=layout["signature"],
        layout_known=bool(layout["known"]),
        layout_title=str(layout["title"] or ""),
        existing_vins=existing_vins,
        header_row=int(layout.get("header_row", -1)),
    )


__all__ = [
    "IMPORT_ROLES",
    "ImportPlan",
    "POINT_LOADING",
    "POINT_UNLOADING",
    "PointRow",
    "ROLE_DATE",
    "ROLE_LOADING",
    "ROLE_LOADING_CITY",
    "ROLE_LOADING_DATE",
    "ROLE_LOADING_NAME",
    "ROLE_MODEL",
    "ROLE_SALON_INN",
    "ROLE_TITLES",
    "ROLE_TRIM",
    "ROLE_UNLOADING",
    "ROLE_UNLOADING_CITY",
    "ROLE_UNLOADING_DATE",
    "ROLE_UNLOADING_NAME",
    "ROLE_VIN",
    "ResolvedPoint",
    "SalonSaveResult",
    "Sheet",
    "TableImportError",
    "VehicleRow",
    "build_plan",
    "build_route",
    "describe_roles",
    "detect_layout",
    "detect_roles",
    "detect_sheet_roles",
    "find_header",
    "layout_signature",
    "layouts_path",
    "merge_routes",
    "prepare_import",
    "profile_columns",
    "read_xlsx",
    "remember_layout",
    "resolve_point",
    "save_plan_points",
    "saved_layout_conflicts_with_header",
]
