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

#: Предельный размер XML (20 МБ); проверяется до разбора.
MAX_XML_SIZE_BYTES = 20 * 1024 * 1024

#: Понятные тексты отказа для DTD/сущностей (общие для stdlib- и lxml-веток).
XML_DTD_ERROR = (
    "XML с DTD (описанием структуры) запрещён: файл не принимается — "
    "защита от XML-бомб и внешних сущностей (XXE)."
)
XML_ENTITIES_ERROR = (
    "XML с объявлениями сущностей запрещён: файл не принимается — "
    "защита от XML-бомб и внешних сущностей (XXE)."
)
XML_EXTERNAL_ERROR = (
    "XML со ссылкой на внешний ресурс запрещён: файл не принимается — "
    "защита от XXE."
)
XML_UNSAFE_ERROR = (
    "XML небезопасен: файл не принимается (защита от XML-бомб и XXE)."
)


def _limit_text(limit: int) -> str:
    """Лимит для сообщения: байты и мегабайты, если лимит целый в МБ."""
    if limit >= 1024 * 1024 and limit % (1024 * 1024) == 0:
        return f"{limit} байт ({limit // (1024 * 1024)} МБ)"
    return f"{limit} байт"


def xml_size_error(size: int) -> str:
    """Текст отказа для XML размером size байт; пустая строка — размер допустим."""
    if size <= MAX_XML_SIZE_BYTES:
        return ""
    return (
        f"XML-файл слишком большой: {size} байт; "
        f"допустимый лимит — {_limit_text(MAX_XML_SIZE_BYTES)}. "
        "Файл не разобран."
    )


def _secure_xml_parser() -> etree.XMLParser:
    """Безопасный парсер lxml: сущности не разворачиваются, DTD и сеть отключены."""
    return etree.XMLParser(
        resolve_entities=False, no_network=True, load_dtd=False,
    )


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
    size_error = xml_size_error(len(payload))
    if size_error:
        return [size_error]

    try:
        document = etree.fromstring(payload, parser=_secure_xml_parser())
    except etree.XMLSyntaxError as exc:
        detail = str(exc)
        lowered = detail.lower()
        # libxml2 обрывает «XML-бомбу» раньше, чем отдаёт дерево: это не
        # ошибка синтаксиса, а сработавшая защита от разворачивания сущностей.
        if ("entity amplification" in lowered
                or "entity reference loop" in lowered):
            return [XML_ENTITIES_ERROR]
        return [f"XML не разобран: {detail}"]

    # DTD (в том числе внешний) и объявления сущностей запрещены целиком:
    # безопасный парсер их не разворачивает и не читает, но и пропускать
    # такой файл дальше в XSD-проверку нельзя.
    docinfo = document.getroottree().docinfo
    if (docinfo.doctype or docinfo.internalDTD is not None
            or docinfo.externalDTD is not None):
        return [XML_DTD_ERROR]

    schema = _schema(filename)
    if schema.validate(document):
        return []
    errors: List[str] = []
    for entry in schema.error_log:
        errors.append(f"строка {entry.line}: {entry.message}")
    logger.info("Проверка по XSD: ошибок %s", len(errors))
    return errors


def validate_file(path: str, filename: str = "") -> List[str]:
    """То же для файла на диске (размер проверяется до чтения)."""
    file_path = Path(path)
    size_error = xml_size_error(file_path.stat().st_size)
    if size_error:
        return [size_error]
    return validate_bytes(file_path.read_bytes(), filename=filename)


__all__ = [
    "MAX_XML_SIZE_BYTES",
    "XSD_DIR",
    "schema_path",
    "validate_bytes",
    "validate_file",
    "xml_size_error",
]
