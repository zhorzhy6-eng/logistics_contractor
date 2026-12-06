#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Проверка файла обмена ЭТрН по XSD (до загрузки в кабинет оператора).

Зачем локальная проверка
------------------------
Кабинет оператора ИС ЭПД ругается на файл только после загрузки, и
сообщение приходит общим текстом. Ошибку дешевле поймать здесь: схема
знает длины полей, допустимые коды регионов, форматы дат и перечни
значений справочников.

Что схема НЕ проверяет
----------------------
Требования, записанные в XSD как Schematron (``sch:assert``): например,
совпадение имени файла и ``@ИдФайл``. lxml их не выполняет — это не
XSD-ограничения. Такое правило проверяется отдельно, в ``t1``: имя
файла всегда собирается из ``@ИдФайл``.

Схема лежит в проекте (``data/etrn/xsd``) — это публичный документ ФНС,
и локальная копия нужна, чтобы проверка работала без интернета и в
собранном exe.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path
from typing import List

from lxml import etree

from core.etrn.t1 import XSD_FILENAME

logger = logging.getLogger("core.etrn.validation")

#: Папка со схемами внутри проекта.
XSD_DIR = Path(__file__).resolve().parents[2] / "data" / "etrn" / "xsd"


def schema_path(filename: str = XSD_FILENAME) -> Path:
    """Путь к файлу схемы в проекте."""
    return XSD_DIR / filename


@lru_cache(maxsize=4)
def _schema(filename: str) -> "etree.XMLSchema":
    """Загружает и кэширует схему: разбор 265 КБ на каждый файл не нужен."""
    path = schema_path(filename)
    if not path.is_file():
        raise FileNotFoundError(
            f"Схема ЭТрН не найдена: {path}. "
            "Проверка файла по XSD невозможна."
        )
    document = etree.parse(str(path))
    return etree.XMLSchema(document)


def validate_bytes(payload: bytes, filename: str = XSD_FILENAME) -> List[str]:
    """
    Проверяет готовый XML по схеме.

    :return: список сообщений об ошибках (пустой — файл корректен)
    """
    try:
        document = etree.fromstring(payload)
    except etree.XMLSyntaxError as exc:
        return [f"XML не разобран: {exc}"]

    schema = _schema(filename)
    if schema.validate(document):
        return []
    errors: List[str] = []
    for entry in schema.error_log:
        errors.append(f"строка {entry.line}: {entry.message}")
    logger.info("Проверка по XSD: ошибок %s", len(errors))
    return errors


def validate_file(path: str, filename: str = XSD_FILENAME) -> List[str]:
    """То же для файла на диске."""
    return validate_bytes(Path(path).read_bytes(), filename=filename)


__all__ = ["XSD_DIR", "schema_path", "validate_bytes", "validate_file"]
