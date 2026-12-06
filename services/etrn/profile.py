#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Профиль своей организации для титула ЭТрН.

Зачем отдельный файл
--------------------
В заявке «Экспедиторства» есть перевозчик и заказчик, но нет НАШЕЙ
организации: программа готовит документ между ними. В титуле
грузоотправителя нужна именно наша организация (``СвГО``) — её
наименование, ИНН, КПП, адрес с индексом и кодом региона, телефон и
подписант. Эти реквизиты не меняются от рейса к рейсу, поэтому вводятся
один раз и хранятся рядом с настройками.

Где хранится
------------
``<папка данных>/config/etrn_profile.json`` — там же, где
``settings.json`` (см. ``core/data_paths.py``). Файл локальный: в git не
попадает и у другого пользователя свой. Ключи ИНН/КПП — реквизиты
организации, а не персональные данные; ФИО директора нужно для подписи.

Что делает модуль
-----------------
Читает и пишет профиль, чистит ключи (белый список), молча возвращает
пустой профиль, если файла нет или он битый: отсутствие профиля — не
авария, а первый запуск.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional

from core import data_paths

logger = logging.getLogger("services.etrn.profile")

#: Имя файла профиля в папке настроек.
PROFILE_FILENAME = "etrn_profile.json"

#: Поля профиля: только они читаются и пишутся.
FIELDS = (
    "full_name", "short_name", "inn", "kpp", "ogrn", "entity_type",
    "legal_address", "phone", "email",
    "director_name", "director_position",
    "participant_id", "role",
)

#: Поля адреса, которые переносятся в профиль (структура для ЭТрН).
ADDRESS_FIELDS = (
    "postal_code", "region_code", "region", "area", "city", "settlement",
    "street", "house", "block", "flat", "fias_id", "timezone",
)


def profile_path() -> Path:
    """Путь к файлу профиля в папке данных приложения."""
    return Path(data_paths.config_path()).parent / PROFILE_FILENAME


def _clean(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _clean_address(source: Any) -> Dict[str, str]:
    """Структура адреса: только известные поля, пустые выброшены."""
    if not isinstance(source, dict):
        return {}
    address: Dict[str, str] = {}
    for key in ADDRESS_FIELDS:
        value = _clean(source.get(key))
        if value:
            address[key] = value
    return address


def clean_profile(data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Приводит профиль к известному виду: белый список ключей и строки.

    Неизвестные ключи отбрасываются — файл мог остаться от прошлой версии
    или быть отредактированным руками.
    """
    data = data or {}
    profile: Dict[str, Any] = {}
    for key in FIELDS:
        value = _clean(data.get(key))
        if value:
            profile[key] = value
    address = _clean_address(data.get("address"))
    if address:
        profile["address"] = address
    return profile


def load_profile(path: Optional[str] = None) -> Dict[str, Any]:
    """
    Читает профиль. Нет файла, битый JSON, чужая структура — пустой профиль.

    Пустой профиль — нормальное состояние первого запуска: окно ЭТрН
    предложит заполнить реквизиты.
    """
    target = Path(path) if path else profile_path()
    if not target.is_file():
        return {}
    try:
        with open(target, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        logger.warning("Профиль ЭТрН не прочитан (%s: %s)",
                       type(exc).__name__, exc)
        return {}
    if not isinstance(data, dict):
        return {}
    return clean_profile(data)


def save_profile(data: Dict[str, Any], path: Optional[str] = None) -> bool:
    """
    Пишет профиль атомарно: временный файл + ``os.replace``.

    Полузаписанный файл хуже отсутствующего: окно прочитало бы его как
    пустой профиль и заставило вводить реквизиты заново.
    """
    target = Path(path) if path else profile_path()
    profile = clean_profile(data)
    tmp = target.with_suffix(".tmp")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(profile, handle, ensure_ascii=False, indent=2)
        os.replace(tmp, target)
        logger.info("Профиль ЭТрН сохранён: полей %s", len(profile))
        return True
    except OSError as exc:
        logger.error("Профиль ЭТрН не сохранён: %s", type(exc).__name__)
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return False


__all__ = [
    "ADDRESS_FIELDS",
    "FIELDS",
    "PROFILE_FILENAME",
    "clean_profile",
    "load_profile",
    "profile_path",
    "save_profile",
]
