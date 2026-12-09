#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Журнал входящих ЭТрН: защита от повторной загрузки одного файла.

Зачем
-----
Накладную могут прислать дважды: из переписки, из папки, повторно после
исправления. Разобрать ту же накладную дважды — значит завести две записи
и, возможно, дважды отправить документ контрагенту. Журнал хранит
`@ИдФайл` и SHA-256 содержимого: точный дубль виден сразу, а файл с тем же
именем, но другим содержимым — это исправленная накладная, и его пускать
нужно.

Что пишется
-----------
`@ИдФайл`, SHA-256, номер и дата накладной, три стороны (ИНН и название),
имя файла на диске, дата разбора. Персональных данных здесь нет: ФИО
водителя и адреса в журнал не попадают.
"""

import logging
from typing import Any, Dict, Optional

from db.connection import get_connection

logger = logging.getLogger("db.crud.etrn_incoming")


def find_incoming(id_file: str, sha256: str) -> Optional[Dict[str, Any]]:
    """
    Ищет уже разобранную накладную по `@ИдФайл` и хешу содержимого.

    Возвращает строку журнала или None. Точное совпадение обоих полей —
    повторная загрузка того же файла; совпадение только по имени — другая
    версия документа.
    """
    identifier = str(id_file or "").strip()
    checksum = str(sha256 or "").strip().lower()
    if not identifier and not checksum:
        return None
    conn = get_connection()
    try:
        cursor = conn.cursor()
        if identifier and checksum:
            cursor.execute(
                "SELECT * FROM etrn_incoming WHERE id_file = ? AND sha256 = ? "
                "ORDER BY id DESC LIMIT 1",
                (identifier, checksum),
            )
        elif checksum:
            cursor.execute(
                "SELECT * FROM etrn_incoming WHERE sha256 = ? "
                "ORDER BY id DESC LIMIT 1",
                (checksum,),
            )
        else:
            cursor.execute(
                "SELECT * FROM etrn_incoming WHERE id_file = ? "
                "ORDER BY id DESC LIMIT 1",
                (identifier,),
            )
        row = cursor.fetchone()
        if not row:
            return None
        columns = [description[0] for description in cursor.description]
        return dict(zip(columns, row))
    finally:
        conn.close()


def save_incoming(*, id_file: str, sha256: str, title: Dict[str, Any],
                  file_name: str = "") -> int:
    """Записывает разобранную накладную в журнал. Возвращает id записи."""
    title = title or {}
    sender = title.get("sender") or {}
    consignee = title.get("consignee") or {}
    carrier = title.get("carrier") or {}
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO etrn_incoming (
                id_file, sha256, number, doc_date,
                sender_inn, sender_name, consignee_inn, consignee_name,
                carrier_inn, carrier_name, file_name
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(id_file or "").strip(),
                str(sha256 or "").strip().lower(),
                str(title.get("number") or ""),
                str(title.get("date") or ""),
                str(sender.get("inn") or ""),
                str(sender.get("name") or ""),
                str(consignee.get("inn") or ""),
                str(consignee.get("name") or ""),
                str(carrier.get("inn") or ""),
                str(carrier.get("name") or ""),
                str(file_name or ""),
            ),
        )
        conn.commit()
        row_id = int(cursor.lastrowid or 0)
    finally:
        conn.close()
    logger.info(
        "Журнал входящих: сохранена накладная (длина ИдФайл: %s)",
        len(str(id_file or "")),
    )
    return row_id


def count_incoming() -> int:
    """Сколько накладных в журнале (для диагностики)."""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM etrn_incoming")
        return int(cursor.fetchone()[0])
    finally:
        conn.close()


__all__ = ["count_incoming", "find_incoming", "save_incoming"]
