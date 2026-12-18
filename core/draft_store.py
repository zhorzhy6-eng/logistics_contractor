#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Черновик формы: автосохранение заполненных данных между запусками.

Зачем
-----
Заполнение рейса в «Экспедиторстве» занимает 5–10 минут (водитель, паспорт,
ВУ, заказчик, перевозчик, машины, маршрут). Если программа закрылась не
штатно (известное падение Qt при выходе — 0xC0000005) или оператор нажал
«Выход» с заполненной формой, ввод терялся целиком: форма после запуска
пустая, а `contracts.db` хранит только то, что оператор успел сохранить
кнопкой «Сохранить в базу».

Здесь — маленькое хранилище черновика: JSON в папке данных
(``<данные>/autosave/<имя>.json``), запись атомарная (временный файл +
``os.replace``), чтение терпимо к битому файлу.

ПДн
---
Черновик содержит персональные данные (паспорт, ФИО, адреса), поэтому:

  * файл лежит в папке данных пользователя (`%APPDATA%\\LogisticsContractor`),
    а не в журналах и не в папке программы;
  * в журналы не попадает ни содержимое, ни путь: только факты «сохранён»,
    «восстановлен», «удалён»;
  * черновик удаляется, как только данные сохранены в базу или по ним создан
    договор, — «висящих» копий ПДн не остаётся.
"""

import json
import logging
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

from core import data_paths

logger = logging.getLogger("core.draft_store")

#: Подпапка папки данных для черновиков.
AUTOSAVE_DIRNAME = "autosave"

#: Версия формата черновика: чужая версия не разбирается (None).
DRAFT_VERSION = 1

#: Имя черновика по умолчанию — окно «Экспедиторство».
DEFAULT_DRAFT_NAME = "expedition"

#: Разделы формы, по которым видно, что оператор что-то заполнил.
MEANINGFUL_SECTIONS = (
    "driver", "customer", "carrier", "vehicles", "tractor", "trailer",
    "contract", "loadings", "unloadings",
)


def autosave_dir() -> Path:
    """Папка черновиков (создаётся при обращении)."""
    folder = Path(data_paths.data_root()) / AUTOSAVE_DIRNAME
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def draft_path(name: str = DEFAULT_DRAFT_NAME) -> Path:
    """Путь файла черновика по имени."""
    safe_name = "".join(ch for ch in str(name or "") if ch.isalnum() or ch in "-_")
    return autosave_dir() / f"{safe_name or DEFAULT_DRAFT_NAME}.json"


def _section_has_data(value: Any) -> bool:
    """Есть ли в разделе хоть одно непустое значение."""
    if isinstance(value, Mapping):
        return any(_section_has_data(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_section_has_data(item) for item in value)
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value != 0
    return bool(value)


def has_meaningful_data(payload: Optional[Mapping[str, Any]]) -> bool:
    """
    Есть ли в черновике данные оператора.

    Пустую форму не сохраняем: иначе после каждого запуска программы
    появлялся бы вопрос «восстановить несохранённую форму?» без данных.
    Служебные ключи (``date`` у даты и т.п.) пустыми не считаются, если у
    них есть значение «сегодня» — форма их и так заполняет по умолчанию.
    """
    if not isinstance(payload, Mapping):
        return False
    return any(
        _section_has_data(payload.get(section))
        for section in MEANINGFUL_SECTIONS
    )


def save_draft(
    payload: Mapping[str, Any],
    name: str = DEFAULT_DRAFT_NAME,
    now: Optional[datetime] = None,
) -> str:
    """
    Сохраняет черновик атомарно.

    Запись во временный файл + `os.replace`: оборванная запись не оставляет
    полубитый JSON (иначе следующий запуск не смог бы прочитать черновик).

    :param payload: разделы формы (driver/customer/…/contract).
    :param name: имя черновика (по умолчанию — окно «Экспедиторство»).
    :param now: момент сохранения (None — текущее время; параметр для тестов).
    :return: путь файла черновика.
    """
    target = draft_path(name)
    document = {
        "version": DRAFT_VERSION,
        "saved_at": (now or datetime.now()).strftime("%Y-%m-%d %H:%M:%S"),
        "data": dict(payload),
    }

    handle, temporary = tempfile.mkstemp(
        prefix=".draft_", suffix=".tmp", dir=str(target.parent)
    )
    try:
        with os.fdopen(handle, "w", encoding="utf-8", errors="strict") as stream:
            json.dump(document, stream, ensure_ascii=False, indent=1)
        os.replace(temporary, target)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise

    logger.debug("Черновик формы сохранён")
    return str(target)


def load_draft(name: str = DEFAULT_DRAFT_NAME) -> Optional[Dict[str, Any]]:
    """
    Читает черновик.

    :return: словарь ``{"version", "saved_at", "data"}`` или None, если
        черновика нет, он битый или записан другой версией формата. Битый
        файл не удаляется здесь: решение — за вызывающим (окно спросит
        оператора).
    """
    path = draft_path(name)
    if not path.is_file():
        return None

    try:
        with open(path, encoding="utf-8", errors="strict") as stream:
            document = json.load(stream)
    except (OSError, ValueError) as error:
        logger.warning(f"Черновик формы не прочитан: {type(error).__name__}")
        return None

    if not isinstance(document, dict) or document.get("version") != DRAFT_VERSION:
        logger.warning("Черновик формы другой версии — пропущен")
        return None
    if not isinstance(document.get("data"), dict):
        logger.warning("Черновик формы без данных — пропущен")
        return None
    return document


def clear_draft(name: str = DEFAULT_DRAFT_NAME) -> bool:
    """Удаляет черновик. True — файл был и удалён."""
    path = draft_path(name)
    try:
        path.unlink()
    except FileNotFoundError:
        return False
    except OSError as error:
        logger.warning(f"Черновик формы не удалён: {type(error).__name__}")
        return False
    logger.debug("Черновик формы удалён")
    return True


def describe_saved_at(document: Mapping[str, Any]) -> str:
    """
    «2026-12-04 15:52:01» → «04.12.2026 15:52» для вопроса оператору.

    Неразбираемое значение возвращается как есть: подсказка не должна
    ломать диалог восстановления.
    """
    raw = str((document or {}).get("saved_at") or "").strip()
    if not raw:
        return ""
    try:
        moment = datetime.strptime(raw, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return raw
    return moment.strftime("%d.%m.%Y %H:%M")


__all__ = [
    "AUTOSAVE_DIRNAME",
    "DEFAULT_DRAFT_NAME",
    "DRAFT_VERSION",
    "MEANINGFUL_SECTIONS",
    "autosave_dir",
    "clear_draft",
    "describe_saved_at",
    "draft_path",
    "has_meaningful_data",
    "load_draft",
    "save_draft",
]
