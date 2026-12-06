#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Транспорт — таблицы vehicles и driver_vehicles.

Две разные записи об одном и том же:

  * `vehicles` — машины ДОГОВОРА (одна запись на автомобиль, у перевозчика
    их может быть несколько, у договора тоже): save_vehicles() пишет список
    строк, каждая ссылается на договор и (необязательно) на перевозчика;
  * `driver_vehicles` — тягач и прицеп ВОДИТЕЛЯ: одна запись на водителя
    (driver_id UNIQUE), save_driver_vehicle() обновляет её или создаёт.

FTS-индекса у этих таблиц нет: поиск по ТС не заводился.
"""

import logging
import sqlite3
from typing import Any, Dict, List, Optional

from db.connection import get_connection

logger = logging.getLogger("db.crud.vehicles")


# ─────────────────────────────────────────────────────────────
# Тягач и прицеп водителя (driver_vehicles)
# ─────────────────────────────────────────────────────────────

def save_driver_vehicle(driver_id: int, vehicle_data: Dict[str, Any]) -> bool:
    conn = None
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM driver_vehicles WHERE driver_id = ?", (driver_id,))
        row = cursor.fetchone()

        if row:
            cursor.execute("""
                UPDATE driver_vehicles SET
                    tractor_brand = ?, tractor_plate = ?, tractor_color = ?, tractor_year = ?,
                    trailer_brand = ?, trailer_plate = ?, trailer_color = ?, trailer_year = ?
                WHERE driver_id = ?
            """, (
                vehicle_data.get("tractor_brand", ""),
                vehicle_data.get("tractor_plate", ""),
                vehicle_data.get("tractor_color", ""),
                vehicle_data.get("tractor_year", ""),
                vehicle_data.get("trailer_brand", ""),
                vehicle_data.get("trailer_plate", ""),
                vehicle_data.get("trailer_color", ""),
                vehicle_data.get("trailer_year", ""),
                driver_id,
            ))
        else:
            cursor.execute("""
                INSERT INTO driver_vehicles (
                    driver_id,
                    tractor_brand, tractor_plate, tractor_color, tractor_year,
                    trailer_brand, trailer_plate, trailer_color, trailer_year
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                driver_id,
                vehicle_data.get("tractor_brand", ""),
                vehicle_data.get("tractor_plate", ""),
                vehicle_data.get("tractor_color", ""),
                vehicle_data.get("tractor_year", ""),
                vehicle_data.get("trailer_brand", ""),
                vehicle_data.get("trailer_plate", ""),
                vehicle_data.get("trailer_color", ""),
                vehicle_data.get("trailer_year", ""),
            ))
        conn.commit()
        logger.info(f"Тягач/прицеп сохранены для водителя ID={driver_id}")
        return True
    except Exception as e:
        logger.error(f"Ошибка сохранения ТС: {e}")
        if conn:
            conn.rollback()
        return False
    finally:
        if conn:
            conn.close()


def load_driver_vehicle(driver_id: int) -> Optional[Dict[str, Any]]:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM driver_vehicles WHERE driver_id = ?", (driver_id,))
    row = cursor.fetchone()
    cols = [desc[0] for desc in cursor.description] if cursor.description else []
    conn.close()
    return dict(zip(cols, row)) if row else None


# ─────────────────────────────────────────────────────────────
# ТС договора (vehicles)
# ─────────────────────────────────────────────────────────────

def save_vehicles(
    vehicles: List[Dict[str, Any]],
    carrier_id: Optional[int] = None,
    contract_id: Optional[int] = None,
    conn: Optional[sqlite3.Connection] = None,
) -> List[int]:
    own_connection = conn is None
    if conn is None:
        conn = get_connection()
    cursor = conn.cursor()
    ids = []
    for vehicle in vehicles:
        cursor.execute("""
            INSERT INTO vehicles (
                carrier_id, contract_id, vin, brand_model, plate_number,
                year, color, vehicle_type,
                mass, loading_address, unloading_address,
                loading_address_id, unloading_address_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            carrier_id,
            contract_id,
            vehicle.get("vin", ""),
            vehicle.get("brand_model", ""),
            vehicle.get("plate_number", ""),
            vehicle.get("year", 0),
            vehicle.get("color", ""),
            vehicle.get("vehicle_type", "Тягач"),
            # Данные машины для ЭТрН (06.12.2026): раньше оставались только
            # в форме и терялись при перезагрузке договора.
            vehicle.get("mass", ""),
            vehicle.get("loading_address", ""),
            vehicle.get("unloading_address", ""),
            vehicle.get("loading_address_id") or None,
            vehicle.get("unloading_address_id") or None,
        ))
        ids.append(cursor.lastrowid)
    if own_connection:
        conn.commit()
        conn.close()
    logger.info(f"Сохранено ТС: {len(ids)}")
    return ids


def load_contract_vehicles(contract_id: int) -> List[Dict[str, Any]]:
    """
    Машины договора (включая тягач и полуприцеп) в порядке сохранения.

    Нужны окну «Данные для ЭТрН»: груз титула собирается из этих строк
    (VIN, марка, масса), а адреса точек показывают, откуда и куда едет
    каждая машина.
    """
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM vehicles WHERE contract_id = ? ORDER BY id",
            (int(contract_id),),
        )
        rows = cursor.fetchall()
        cols = [desc[0] for desc in cursor.description]
        return [dict(zip(cols, row)) for row in rows]
    finally:
        conn.close()


def list_vehicle_models(limit: int = 500) -> List[str]:
    """
    Уникальные модели перевозимых машин (по частоте, затем по алфавиту).

    Нужны справочнику моделей: чтобы заполнить массу и габариты, сначала
    надо увидеть, какие модели вообще встречаются. Комплектацию не
    отбрасываем — нормализация живёт в сервисе моделей.
    """
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT TRIM(brand_model) AS model, COUNT(*) AS times FROM vehicles "
            "WHERE COALESCE(TRIM(brand_model), '') <> '' "
            "GROUP BY TRIM(brand_model) "
            "ORDER BY times DESC, model COLLATE NOCASE LIMIT ?",
            (int(limit),),
        )
        return [str(row[0]).strip() for row in cursor.fetchall() if str(row[0]).strip()]
    finally:
        conn.close()


__all__ = [
    "list_vehicle_models",
    "load_contract_vehicles",
    "load_driver_vehicle",
    "save_driver_vehicle",
    "save_vehicles",
]
