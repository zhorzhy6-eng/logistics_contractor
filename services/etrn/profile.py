#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Профиль СВОЕЙ организации для титула ЭТрН.

Зачем
-----
В заявке «Экспедиторства» есть перевозчик и заказчик, но нет НАШЕЙ
организации. В титуле грузоотправителя нужна именно она (``СвГО``).
Вводить реквизиты руками второй раз незачем: наши юрлица лежат в
справочнике организации (``customers`` / ``carriers``) — их и берём.

Как хранится
------------
``<папка данных>/config/etrn_profile.json``::

    {"profiles": {"<ИНН>": {…реквизиты…}}, "selected_inn": "<ИНН>"}

Ключ — ИНН: у нас несколько юрлиц (ООО и ИП), и у каждого свои реквизиты
и свой подписант. Профиль — СНИМОК справочника плюс то, чего в справочнике
нет (например, структурированный адрес с индексом и кодом региона или
идентификатор участника ЭДО).

Обратная совместимость
----------------------
Файл первой версии был плоским (один профиль). Такой файл читается как
профиль без ИНН — в окне он подхватится, если выбрать ту же организацию.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from core import data_paths
from core.etrn.format import clean_ip_name

logger = logging.getLogger("services.etrn.profile")

#: Имя файла профиля в папке настроек.
PROFILE_FILENAME = "etrn_profile.json"

#: Поля профиля: только они читаются и пишутся.
FIELDS = (
    "full_name", "short_name", "inn", "kpp", "ogrn", "entity_type",
    "legal_address", "phone", "email",
    "director_name", "director_position",
    "participant_id", "role", "organization_inn",
)

#: Поля адреса, которые переносятся в профиль.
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
    # Текст адреса — тоже поле адреса: без него организация из справочника
    # (там адрес одной строкой) осталась бы без адреса вовсе.
    text = _clean(source.get("text"))
    if text:
        address["text"] = text
    return address


def clean_profile(data: Dict[str, Any]) -> Dict[str, Any]:
    """Белый список ключей и строк: файл могли править руками."""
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


def profile_from_organization(row: Dict[str, Any]) -> Dict[str, Any]:
    """
    Запись справочника организации → профиль для титула.

    Берём всё, что есть в карточке: наименование, ИНН/КПП/ОГРН, телефоны,
    руководителя. Адрес — строкой (``legal_address``): в справочнике он
    не структурирован, но и ``АдрИнф`` схема принимает. Структуру
    (индекс, код региона) можно добавить в профиле — она переживёт
    обновление из справочника.

    У индивидуального предпринимателя поля руководителя в карточке часто
    пустые: подписывает он сам, а ФИО лежит в наименовании («Индивидуальный
    предприниматель Хейгетян Елена Валентиновна»). Подставляем его — иначе
    в титуле ИП остался бы подписант от предыдущей организации.
    """
    row = row or {}
    full_name = _clean(row.get("full_name"))
    entity = _clean(row.get("entity_type")).upper()
    is_ip = entity.startswith("ИП") or "предприниматель" in full_name.lower()

    director = _clean(row.get("director_name"))
    position = _clean(row.get("director_position"))
    if is_ip:
        # У ИП подписывает он сам: должности «генеральный директор» у него
        # не бывает, даже если она ошибочно записана в карточку.
        if not director:
            director = clean_ip_name(full_name)
        position = "Индивидуальный предприниматель"

    profile = clean_profile({
        "full_name": full_name,
        "short_name": row.get("short_name"),
        "inn": row.get("inn"),
        "kpp": row.get("kpp"),
        "ogrn": row.get("ogrn"),
        "entity_type": row.get("entity_type"),
        "phone": row.get("phone"),
        "email": row.get("email"),
        "director_name": director,
        "director_position": position,
        "organization_inn": row.get("inn"),
    })
    legal = _clean(row.get("legal_address")) or _clean(row.get("actual_address"))
    if legal:
        profile["address"] = {"text": legal}
    return profile


def merge_profiles(base: Dict[str, Any], saved: Dict[str, Any]) -> Dict[str, Any]:
    """
    Справочник + сохранённый профиль: сохранённое дополняет, не затирая.

    Реквизиты — из справочника (он источник истины), а сохранённый профиль
    добавляет то, чего в карточке нет: структурированный адрес, телефон,
    идентификатор ЭДО. Если в справочнике поле пустое — берётся из профиля.
    """
    merged = dict(base or {})
    for key, value in (saved or {}).items():
        if key == "address":
            address = dict(merged.get("address") or {})
            for addr_key, addr_value in (value or {}).items():
                if addr_value and not address.get(addr_key):
                    address[addr_key] = addr_value
            if address:
                merged["address"] = address
            continue
        if value and not merged.get(key):
            merged[key] = value
    return merged


def _read_file(path: Optional[str] = None) -> Dict[str, Any]:
    """Сырое содержимое файла профиля (пусто при любой проблеме)."""
    target = Path(path) if path else profile_path()
    if not target.is_file():
        return {}
    try:
        with open(target, "r", encoding="utf-8", errors="strict") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        logger.warning("Профиль ЭТрН не прочитан (%s: %s)",
                       type(exc).__name__, exc)
        return {}
    return data if isinstance(data, dict) else {}


def all_profiles(path: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    """Все сохранённые профили по ИНН (плоский файл первой версии — один)."""
    raw = _read_file(path)
    profiles = raw.get("profiles")
    if isinstance(profiles, dict):
        result: Dict[str, Dict[str, Any]] = {}
        for inn, profile in profiles.items():
            cleaned = clean_profile(profile)
            if cleaned:
                cleaned.setdefault("organization_inn", _clean(inn))
                result[_clean(inn) or _clean(cleaned.get("inn"))] = cleaned
        return result
    legacy = clean_profile(raw)
    if legacy:
        inn = _clean(legacy.get("organization_inn")) or _clean(legacy.get("inn"))
        legacy["organization_inn"] = inn
        return {inn: legacy} if inn else {}
    return {}


def load_profile(path: Optional[str] = None, inn: str = "") -> Dict[str, Any]:
    """
    Профиль организации: по ИНН, иначе — выбранный в прошлый раз.

    Нет файла, битый JSON, чужая структура — пустой профиль: это не
    авария, а первый запуск (окно предложит выбрать организацию).
    """
    raw = _read_file(path)
    profiles = all_profiles(path)
    wanted = _clean(inn) or _clean(raw.get("selected_inn"))
    if wanted and wanted in profiles:
        return dict(profiles[wanted])
    if profiles:
        return dict(next(iter(profiles.values())))
    return {}


def save_profile(
    data: Dict[str, Any],
    path: Optional[str] = None,
) -> bool:
    """
    Сохраняет профиль организации (по её ИНН) атомарной записью.

    Другие профили в файле не теряются: у нас два юрлица, и оба должны
    помниться. Полузаписанный файл хуже отсутствующего — поэтому
    временный файл и ``os.replace``.
    """
    target = Path(path) if path else profile_path()
    profile = clean_profile(data)
    inn = _clean(profile.get("organization_inn")) or _clean(profile.get("inn"))
    if not inn:
        logger.warning("Профиль ЭТрН без ИНН не сохранён")
        return False
    profile["organization_inn"] = inn

    profiles = all_profiles(path)
    profiles[inn] = profile

    payload = {"profiles": profiles, "selected_inn": inn}
    tmp = target.with_suffix(".tmp")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp, "w", encoding="utf-8", errors="strict") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
        os.replace(tmp, target)
        logger.info("Профиль ЭТрН сохранён: организация %s", inn[:4] + "…")
        return True
    except OSError as exc:
        logger.error("Профиль ЭТрН не сохранён: %s", type(exc).__name__)
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def organizations() -> List[Dict[str, Any]]:
    """
    Наши организации из справочника: заказчики и перевозчики без дублей.

    Дубль определяется по ИНН: одна и та же организация может быть
    заведена и заказчиком, и перевозчиком.
    """
    try:
        from db.database import get_all_organizations
    except Exception as exc:  # noqa: BLE001 — без базы окно работает вручную
        logger.warning("Справочник организаций недоступен: %s",
                       type(exc).__name__)
        return []

    rows: List[Dict[str, Any]] = []
    seen = set()
    for is_carrier in (False, True):
        try:
            found = get_all_organizations(is_carrier=is_carrier)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Справочник организаций: %s", type(exc).__name__)
            continue
        for row in found:
            inn = _clean(row.get("inn"))
            key = inn or _clean(row.get("full_name")).lower()
            if not key or key in seen:
                continue
            seen.add(key)
            rows.append(row)
    rows.sort(key=lambda row: _clean(row.get("full_name")).lower())
    return rows


__all__ = [
    "ADDRESS_FIELDS",
    "FIELDS",
    "PROFILE_FILENAME",
    "all_profiles",
    "clean_profile",
    "load_profile",
    "merge_profiles",
    "organizations",
    "profile_from_organization",
    "profile_path",
    "save_profile",
]

#: Имя файла с идентификаторами участников ЭДО (ИНН → id).
PARTICIPANTS_FILENAME = "etrn_participants.json"


def participants_path() -> Path:
    """Путь к файлу идентификаторов участников ЭДО."""
    return Path(data_paths.config_path()).parent / PARTICIPANTS_FILENAME


def load_participant_ids() -> Dict[str, str]:
    """Идентификаторы участников ЭДО, введённые оператором (ИНН → id)."""
    path = participants_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8") or "{}")
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(key): _clean(value) for key, value in data.items()
            if _clean(value)}


def save_participant_id(inn: Any, value: Any) -> None:
    """Запоминает идентификатор участника ЭДО по ИНН (пусто — удаляет)."""
    inn_text = "".join(ch for ch in str(inn or "") if ch.isdigit())
    if not inn_text:
        return
    identifiers = load_participant_ids()
    value_text = _clean(value)
    if value_text:
        identifiers[inn_text] = value_text
    else:
        identifiers.pop(inn_text, None)
    path = participants_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(identifiers, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except OSError as error:  # noqa: BLE001 — не важнее генерации
        logger.warning("Идентификаторы ЭДО: не сохранены (%s)", error)

