#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Сохранённые раскладки таблиц: «этот заказчик присылает так».

Зачем
-----
Раскладку колонок импорт определяет по содержимому, но угадывание — это
догадка: в файле бывает две «текстовые» колонки рядом с VIN (модель и
комплектация) или две даты. Как только оператор поправил колонки в диалоге
импорта и нажал «запомнить», следующие файлы ТОГО ЖЕ заказчика разбираются
по выученной раскладке — без догадки и без правки.

Ключ — подпись раскладки (`columns.layout_signature`) плюс число колонок.
Подпись состоит из типов колонок («DVTTPOPF…»), то есть не содержит данных:
её можно писать в журнал и в файл.

Где лежит
---------
`config/table_import_layouts.json` в папке данных оператора (в сборке —
`%APPDATA%\\LogisticsContractor\\config`). Это отдельный файл, а не
`settings.json`: рабочие настройки оператора импорт не переписывает.

Файл может быть испорчен или отсутствовать — это не ошибка: импорт просто
работает без сохранённых раскладок. Запись атомарная (временный файл +
замена), чтобы обрыв не оставил половину JSON.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

logger = logging.getLogger("services.table_import.layout_store")

#: Имя файла раскладок в папке `config`.
STORAGE_NAME = "table_import_layouts.json"
#: Версия формата: по ней можно будет миграцию сделать, а не догадываться.
STORAGE_VERSION = 1

#: Версия ПРАВИЛ разбора, которыми была получена сохранённая раскладка.
#: Раскладки без версии (или старее этой) проверяются на противоречие
#: содержимому и при противоречии пересчитываются: до ETRN-49 импорт умел
#: сохранить ошибочные роли (погрузкой становился код салона JMR-Axxx), и
#: «выученная» раскладка применяла ошибку к каждому следующему файлу.
#: Версия 3 — правила с шапкой таблицы (см. `columns.saved_layout_conflicts_with_header`):
#: раскладки версий 0–2, расходящиеся с подписями колонок, пересчитываются.
LAYOUT_VERSION = 3
#: Сколько раскладок храним. Заказчиков десятки, не тысячи; лимит защищает
#: файл от бесконечного роста при случайных нажатиях «запомнить».
MAX_LAYOUTS = 60


def default_path() -> Path:
    """
    Путь файла раскладок в папке данных оператора.

    Через `core.app_paths.writable_path`: в сборке это папка программы
    (`%APPDATA%\\LogisticsContractor`), в разработке — корень проекта.
    """
    from core import app_paths

    return Path(str(app_paths.writable_path(os.path.join("config", STORAGE_NAME))))


def _read_document(path: Path) -> Dict[str, Any]:
    """Читает файл раскладок; любая проблема — пустой документ."""
    if not path.is_file():
        return {"version": STORAGE_VERSION, "layouts": {}}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning(
            "Раскладки импорта: файл не прочитан (%s) — работаем без них",
            type(exc).__name__,
        )
        return {"version": STORAGE_VERSION, "layouts": {}}
    if not isinstance(raw, dict):
        return {"version": STORAGE_VERSION, "layouts": {}}
    layouts = raw.get("layouts")
    if not isinstance(layouts, dict):
        layouts = {}
    return {"version": STORAGE_VERSION, "layouts": layouts}


def load_layouts(path: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    """
    Все сохранённые раскладки: {подпись: {"roles": {...}, "width": N, ...}}.

    Возвращаются только записи правильной формы: остальное (мусор после
    ручной правки файла) отбрасывается по одной, а не целиком.
    """
    document = _read_document(Path(path) if path else default_path())
    layouts: Dict[str, Dict[str, Any]] = {}
    for signature, value in document["layouts"].items():
        if not isinstance(signature, str) or not isinstance(value, dict):
            continue
        roles = value.get("roles")
        width = value.get("width")
        if not isinstance(roles, dict) or not isinstance(width, int):
            continue
        clean_roles = {
            str(role): int(index) for role, index in roles.items()
            if isinstance(role, str) and isinstance(index, int)
        }
        layouts[signature] = {
            "roles": clean_roles,
            "width": width,
            "title": str(value.get("title") or ""),
            "saved_at": str(value.get("saved_at") or ""),
            "version": int(value.get("version") or 0),
        }
    return layouts


def find_layout(signature: str, width: int,
                path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """
    Сохранённая раскладка под эту подпись и ширину таблицы.

    Ширина проверяется отдельно от подписи: подпись — это типы колонок, и две
    таблицы с одинаковыми типами, но разным числом колонок (у заказчика
    добавили графу) не должны применяться друг к другу.
    """
    if not signature:
        return None
    found = load_layouts(path).get(signature)
    if not found or found.get("width") != int(width):
        return None
    return found


def remember_layout(signature: str, width: int, roles: Mapping[str, int],
                    title: str = "", path: Optional[Path] = None) -> bool:
    """
    Запоминает раскладку. Возвращает True, если файл записан.

    Пишет атомарно (временный файл рядом + замена): обрыв записи не оставит
    полфайла. Ошибка записи не поднимается наверх — импорт важнее.
    """
    if not signature:
        return False
    target = Path(path) if path else default_path()
    document = _read_document(target)
    layouts = document["layouts"]
    layouts[signature] = {
        "roles": {str(role): int(index) for role, index in roles.items()},
        "width": int(width),
        "title": str(title or ""),
        "saved_at": datetime.now().isoformat(timespec="seconds"),
        "version": LAYOUT_VERSION,
    }
    if len(layouts) > MAX_LAYOUTS:
        # Старые по дате сохранения — вон; текущая запись остаётся.
        ordered = sorted(
            layouts.items(),
            key=lambda item: str((item[1] or {}).get("saved_at") or ""),
            reverse=True,
        )
        layouts = dict(ordered[:MAX_LAYOUTS])
    document["layouts"] = layouts

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(target.suffix + ".tmp")
        temporary.write_text(
            json.dumps(document, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(temporary, target)
    except OSError as exc:
        logger.warning("Раскладка импорта не сохранена (%s)", type(exc).__name__)
        return False

    logger.info("Раскладка импорта сохранена: подпись=%s, колонок=%s",
                signature, width)
    return True


def forget_layout(signature: str, path: Optional[Path] = None) -> bool:
    """Удаляет сохранённую раскладку (если есть)."""
    target = Path(path) if path else default_path()
    document = _read_document(target)
    if signature not in document["layouts"]:
        return False
    document["layouts"].pop(signature, None)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(target.suffix + ".tmp")
        temporary.write_text(
            json.dumps(document, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(temporary, target)
    except OSError as exc:
        logger.warning("Раскладка импорта не удалена (%s)", type(exc).__name__)
        return False
    return True


__all__ = [
    "LAYOUT_VERSION",
    "MAX_LAYOUTS",
    "STORAGE_NAME",
    "STORAGE_VERSION",
    "default_path",
    "find_layout",
    "forget_layout",
    "load_layouts",
    "remember_layout",
]
