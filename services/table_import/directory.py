#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Справочник адресов для импорта: одно чтение на импорт.

Модуль — единственное место, где импорт таблиц обращается к базе. Логика
поиска (`points.py`) получает готовый список записей и про базу не знает:
поэтому её можно проверять на синтетическом справочнике, без SQLite.

База может быть недоступна (занята, «только чтение», пустая) — импорт тогда
работает, но точки не находятся: в диалоге это видно как «нет в справочнике»,
а данные из файла всё равно переносятся как есть. Импорт В БАЗУ НЕ ПИШЕТ.
"""

from __future__ import annotations

import logging
from typing import List, Sequence

from services.table_import.points import (
    POINT_LOADING,
    POINT_UNLOADING,
    DirectoryRecord,
    record_from_row,
)

logger = logging.getLogger("services.table_import.directory")

#: Сколько записей справочника читаем. В рабочей базе 618 записей (294
#: погрузки и 324 выгрузки); лимит с запасом, чтобы точка не «потерялась»
#: при росте справочника.
DIRECTORY_LIMIT = 5000


def load_directory(
    point_types: Sequence[str] = (POINT_LOADING, POINT_UNLOADING),
) -> List[DirectoryRecord]:
    """
    Записи справочника адресов нужных типов.

    Порядок — погрузки, затем выгрузки: при равном совпадении адреса
    побеждает запись своего типа (`points._sort_key`), поэтому порядок важен
    только для одинаковых типов.

    Ошибки чтения базы не поднимаются наверх: без справочника импорт
    показывает точки как «не найдено», но данные не теряет.
    """
    try:
        from db.database import get_addresses
    except Exception as exc:  # noqa: BLE001 — фасад базы может быть недоступен
        logger.error("Справочник адресов недоступен (%s)", type(exc).__name__)
        return []

    records: List[DirectoryRecord] = []
    for point_type in point_types:
        try:
            rows = get_addresses(point_type, limit=DIRECTORY_LIMIT)
        except Exception as exc:  # noqa: BLE001 — импорт не должен падать
            logger.error(
                "Справочник адресов: чтение %r не удалось (%s)",
                point_type, type(exc).__name__,
            )
            continue
        for row in rows or ():
            if isinstance(row, dict):
                records.append(record_from_row(row))

    logger.info("Справочник адресов для импорта: записей=%s", len(records))
    return records


__all__ = ["DIRECTORY_LIMIT", "load_directory"]
