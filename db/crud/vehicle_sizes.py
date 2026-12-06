#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Габариты перевозимых машин — память по VIN.

Зачем
-----
Формат ЭТрН ждёт у позиции груза длину, ширину, высоту (``Габар``) и
объём (``@Объем``). В образцах Контура они заполнены у половины позиций,
а габариты конкретной машины от рейса к рейсу не меняются. Поэтому они
запоминаются по VIN: ввели один раз — в следующей накладной подставились.

Почему по VIN, а не по номеру договора
--------------------------------------
Машина (груз) приезжает в разных заявках, а VIN у неё один. Строка
`vehicles` привязана к договору, поэтому для памяти заведена отдельная
таблица.

Пустые значения не пишутся: «не знаю» — это отсутствие строки, а не
нули в габаритах.
"""

import logging
import sqlite3
from typing import Any, Dict, Iterable, List

from db.connection import get_connection

logger = logging.getLogger("db.crud.vehicle_sizes")

#: Поля габаритов, которые хранятся и переносятся в титул.
SIZE_FIELDS = ("length", "width", "height", "volume", "mass")


def get_vehicle_sizes(vins: Iterable[str]) -> Dict[str, Dict[str, str]]:
    """
    Габариты по списку VIN: ``{VIN: {"length": …, "width": …}}``.

    Один запрос на весь рейс: окно ЭТрН подставляет размеры всем машинам
    сразу, а не ходит в базу на каждую строку.
    """
    clean = [str(vin).strip().upper() for vin in (vins or []) if str(vin).strip()]
    if not clean:
        return {}
    placeholders = ",".join("?" for _ in clean)
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            f"SELECT vin, length, width, height, volume, mass FROM vehicle_sizes "
            f"WHERE UPPER(vin) IN ({placeholders})",
            clean,
        )
        result: Dict[str, Dict[str, str]] = {}
        for row in cursor.fetchall():
            vin = str(row[0] or "").upper()
            sizes = {
                field: str(value or "").strip()
                for field, value in zip(SIZE_FIELDS, row[1:])
            }
            if any(sizes.values()):
                result[vin] = sizes
        return result
    finally:
        conn.close()


def save_vehicle_sizes(vehicles: List[Dict[str, Any]]) -> int:
    """
    Запоминает габариты машин; возвращает число обновлённых записей.

    Пишутся только строки, где есть VIN и хотя бы один размер. Повторное
    сохранение обновляет размеры (могли исправить ошибку).
    """
    conn = None
    saved = 0
    try:
        conn = get_connection()
        cursor = conn.cursor()
        for vehicle in vehicles or []:
            vin = str(vehicle.get("vin") or "").strip().upper()
            if not vin:
                continue
            sizes = {
                field: str(vehicle.get(field) or "").strip()
                for field in SIZE_FIELDS
            }
            if not any(sizes.values()):
                continue
            cursor.execute(
                "INSERT INTO vehicle_sizes (vin, length, width, height, volume, "
                "updated_at) VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP) "
                "ON CONFLICT(vin) DO UPDATE SET "
                "length = excluded.length, width = excluded.width, "
                "height = excluded.height, volume = excluded.volume, "
                "updated_at = CURRENT_TIMESTAMP",
                (vin, sizes["length"], sizes["width"], sizes["height"],
                 sizes["volume"]),
            )
            saved += 1
        conn.commit()
        if saved:
            # В лог — только количество: VIN и размеры к логике не относятся.
            logger.info("Габариты машин запомнены: %s", saved)
        return saved
    except sqlite3.DatabaseError as exc:
        logger.error("Габариты машин не сохранены: %s", type(exc).__name__)
        if conn:
            conn.rollback()
        return 0
    finally:
        if conn:
            conn.close()


__all__ = ["SIZE_FIELDS", "get_vehicle_sizes", "save_vehicle_sizes"]
