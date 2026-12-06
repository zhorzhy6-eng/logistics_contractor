#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Технические параметры тягача и прицепа — память по госномеру.

Зачем
-----
Схема ЭТрН требует у тягача и прицепа грузоподъёмность (``@Грузопод``) и
вместимость (``@Вместим``). В заявке этих полей нет, а вводить их каждый
рейс — те самые ошибки, которые показывает «Проверка данных».
Номер машины от рейса к рейсу не меняется, поэтому параметры запоминаются:
ввели один раз — дальше подставляются.

Почему по номеру, а не по VIN
-----------------------------
Тягач и прицеп в заявке есть как строки с госномером; VIN у прицепа часто
пуст. Номер — то, что оператор видит на машине.

Почему отдельно от vehicle_sizes
--------------------------------
``vehicle_sizes`` — это параметры ПЕРЕВОЗИМОГО груза (машины в кузове).
Здесь — параметры самого тягача и прицепа. Разные сущности, разные ключи.
"""

import logging
import sqlite3
from typing import Any, Dict, Iterable, List

from db.connection import get_connection

logger = logging.getLogger("db.crud.vehicle_tech")

#: Виды ТС: тягач и прицеп — у них отдельные строки в титуле.
KIND_TRUCK = "truck"
KIND_TRAILER = "trailer"


def _normalize_plate(plate: Any) -> str:
    """Госномер без пробелов и в верхнем регистре (А123ВС77 = А 123 ВС 77)."""
    text = str(plate or "").strip().upper()
    return "".join(text.split())


def get_vehicle_tech(plates: Iterable[str]) -> Dict[str, Dict[str, str]]:
    """Параметры по списку госномеров: ``{номер: {"capacity", "volume", …}}``."""
    clean = [_normalize_plate(plate) for plate in (plates or [])]
    clean = [plate for plate in clean if plate]
    if not clean:
        return {}
    placeholders = ",".join("?" for _ in clean)
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            f"SELECT plate, kind, capacity, volume FROM vehicle_tech "
            f"WHERE plate IN ({placeholders})",
            clean,
        )
        result: Dict[str, Dict[str, str]] = {}
        for plate, kind, capacity, volume in cursor.fetchall():
            key = _normalize_plate(plate)
            values = {
                "kind": str(kind or ""),
                "capacity": str(capacity or "").strip(),
                "volume": str(volume or "").strip(),
            }
            if values["capacity"] or values["volume"]:
                result[key] = values
        return result
    finally:
        conn.close()


def save_vehicle_tech(items: List[Dict[str, Any]]) -> int:
    """
    Запоминает параметры тягача/прицепа; возвращает число записей.

    Пустые номера и записи без единого параметра не пишутся: «не знаю» —
    это отсутствие строки, а не нули.
    """
    conn = None
    saved = 0
    try:
        conn = get_connection()
        cursor = conn.cursor()
        for item in items or []:
            plate = _normalize_plate(item.get("plate"))
            if not plate:
                continue
            capacity = str(item.get("capacity") or "").strip()
            volume = str(item.get("volume") or "").strip()
            if not capacity and not volume:
                continue
            cursor.execute(
                "INSERT INTO vehicle_tech (plate, kind, capacity, volume, "
                "updated_at) VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP) "
                "ON CONFLICT(plate) DO UPDATE SET "
                "kind = excluded.kind, capacity = excluded.capacity, "
                "volume = excluded.volume, updated_at = CURRENT_TIMESTAMP",
                (plate, str(item.get("kind") or ""), capacity, volume),
            )
            saved += 1
        conn.commit()
        if saved:
            # В лог — только количество: номера машин к логике не относятся.
            logger.info("Параметры ТС запомнены: %s", saved)
        return saved
    except sqlite3.DatabaseError as exc:
        logger.error("Параметры ТС не сохранены: %s", type(exc).__name__)
        if conn:
            conn.rollback()
        return 0
    finally:
        if conn:
            conn.close()


__all__ = [
    "KIND_TRAILER",
    "KIND_TRUCK",
    "get_vehicle_tech",
    "save_vehicle_tech",
]
