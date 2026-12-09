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

from core.etrn.t1 import XSD_FALLBACK_FILENAMES, XSD_FILENAME

logger = logging.getLogger("core.etrn.validation")

#: Папка со схемами внутри проекта.
XSD_DIR = Path(__file__).resolve().parents[2] / "data" / "etrn" / "xsd"


def schema_path(filename: str = "") -> Path:
    """
    Путь к файлу схемы в проекте.

    Без имени берётся актуальная схема; если её файла нет в сборке —
    первый существующий из резервных (лог предупреждает: проверка идёт
    по устаревшей версии).
    """
    if filename:
        return XSD_DIR / filename
    current = XSD_DIR / XSD_FILENAME
    if current.is_file():
        return current
    for fallback in XSD_FALLBACK_FILENAMES:
        candidate = XSD_DIR / fallback
        if candidate.is_file():
            logger.warning(
                "Актуальная схема ЭТрН %s не найдена — проверка по резервной %s",
                XSD_FILENAME, fallback,
            )
            return candidate
    return current


@lru_cache(maxsize=4)
def _schema(filename: str = "") -> "etree.XMLSchema":
    """Загружает и кэширует схему: разбор 265 КБ на каждый файл не нужен."""
    path = schema_path(filename)
    if not path.is_file():
        raise FileNotFoundError(
            f"Схема ЭТрН не найдена: {path}. "
            "Проверка файла по XSD невозможна."
        )
    document = etree.parse(str(path))
    return etree.XMLSchema(document)


def validate_bytes(payload: bytes, filename: str = "") -> List[str]:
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


def validate_file(path: str, filename: str = "") -> List[str]:
    """То же для файла на диске."""
    return validate_bytes(Path(path).read_bytes(), filename=filename)


__all__ = ["XSD_DIR", "schema_path", "validate_bytes", "validate_file"]
