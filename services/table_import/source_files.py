#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Файлы, загруженные в импорт таблицы, — рядом с готовыми документами.

Зачем
-----
Оператор загружает Excel «перевозимые авто», из него заполняются машины и
маршрут, а потом создаются договор и ЭТрН. Сам загруженный файл — источник
данных рейса (VIN, даты, адреса), и его нужно сохранить вместе с
документами: через месяц бухгалтерия спрашивает, откуда взялись машины в
договоре.

Как
---
Импорт запоминает свой файл (`register_import`), а генераторы документов
после записи вызывают `copy_imports_for_document(path)`: файлы копируются в
подпапку «импорт» рядом с документом, оригинальные имена сохраняются.
Копирование идемпотентно: тот же файл второй раз не перезаписывается, а
файл с тем же именем и другим содержимым получает суффикс «_2».
"""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path
from typing import Any, List, Optional

logger = logging.getLogger("services.table_import.source_files")

#: Подпапка рядом с документом: «<папка рейса>/импорт/».
IMPORT_SUBFOLDER = "импорт"

#: Сколько последних загруженных файлов помним за сессию.
MAX_REMEMBERED = 20

_imported: List[Path] = []


def clear() -> None:
    """Забыть загруженные файлы (тесты и «новая форма»)."""
    _imported.clear()


def register_import(path: Any) -> Optional[Path]:
    """
    Запомнить файл, загруженный в импорт таблицы.

    Несуществующий файл и пустой путь игнорируются: регистрация не должна
    мешать уже выполненному переносу данных в форму.
    """
    try:
        candidate = Path(str(path or "")).expanduser()
    except (TypeError, ValueError):
        return None
    if not candidate.is_file():
        logger.warning("Импорт: файл не найден, не запоминаю")
        return None

    resolved = candidate.resolve()
    if resolved in _imported:
        _imported.remove(resolved)
    _imported.append(resolved)
    del _imported[:-MAX_REMEMBERED]
    logger.info("Импорт: файл запомнен для сохранения рядом с документами")
    return resolved


def imported_files() -> List[Path]:
    """Запомненные файлы в порядке загрузки (для тестов и отчёта)."""
    return list(_imported)


def copy_to_folder(folder: Any, *, subfolder: str = IMPORT_SUBFOLDER) -> List[Path]:
    """
    Копирует запомненные файлы в подпапку указанной папки.

    :return: пути скопированных файлов; ошибка одного файла не отменяет
        остальные (документ уже создан, и копия — не его часть).
    """
    if not _imported:
        return []

    target_dir = Path(str(folder or "")).expanduser()
    if subfolder:
        target_dir = target_dir / subfolder
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.warning(
            "Импорт: папка для файлов не создана (%s)", type(exc).__name__
        )
        return []

    copied: List[Path] = []
    for source in _imported:
        if not source.is_file():
            continue
        try:
            copied.append(_copy_one(source, target_dir))
        except OSError as exc:
            logger.warning(
                "Импорт: файл не скопирован (%s)", type(exc).__name__
            )
    return copied


def copy_imports_for_document(document_path: Any) -> List[Path]:
    """
    Сохраняет загруженные файлы рядом с готовым документом.

    :param document_path: путь договора/ЭТрН; копии ложатся в «импорт/»
        той же папки.
    """
    path = str(document_path or "").strip()
    if not path:
        return []
    return copy_to_folder(os.path.dirname(os.path.abspath(path)))


def _copy_one(source: Path, target_dir: Path) -> Path:
    """Копия одного файла: без перезаписи и без дублей."""
    target = target_dir / source.name
    counter = 2
    while target.exists():
        if target.stat().st_size == source.stat().st_size:
            # Тот же файл уже лежит рядом (повторная генерация документа).
            return target
        target = target_dir / f"{source.stem}_{counter}{source.suffix}"
        counter += 1
    shutil.copy2(str(source), str(target))
    return target


__all__ = [
    "IMPORT_SUBFOLDER",
    "clear",
    "copy_imports_for_document",
    "copy_to_folder",
    "imported_files",
    "register_import",
]
