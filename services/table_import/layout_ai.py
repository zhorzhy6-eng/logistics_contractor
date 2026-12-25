#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Подсказка раскладки таблицы через GigaChat — ТОЛЬКО для спорных файлов.

Зачем
-----
Правила (`columns.detect_roles`) закрывают обычные файлы заказчиков: адреса
слева/справа, код нашего склада — погрузка, код салона — не погрузка. Но
встречаются раскладки, где правил не хватает: три и больше адресных колонок,
две колонки юрлиц, места только кодами. Здесь модель может посмотреть на
первые строки и предложить роли колонок.

Границы (почему это подсказка, а не замена правил)
--------------------------------------------------
  * вызывается только при неоднозначной раскладке (`layout_ambiguity`);
  * ответ модели проверяется: известные роли, номера в пределах ширины, без
    повторов — иначе подсказка ОТБРАСЫВАЕТСЯ и остаются правила;
  * оператор видит карту колонок и может поправить её; «запомнить раскладку»
    сохраняет уже исправленный вариант, поэтому повторно модель не спросят;
  * обезличивание выполняет клиент GigaChat (`recognize_text`): адреса, VIN,
    ФИО, телефоны и госномера уходят как плейсхолдеры `<<TYPE_N>>`, значения
    возвращаются только в ответе. Здесь ПДн не логируются;
  * сбой сети, лимит, отсутствие ключа — молчаливое «подсказки нет»:
    импорт продолжается на правилах.

Модуль не зависит от Qt: его можно проверять на фальшивом клиенте.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence

from services.table_import.columns import (
    AI_ROLES,
    IMPORT_ROLES,
    ROLE_LOADING,
    ROLE_LOADING_NAME,
    ROLE_THRESHOLD,
    ROLE_TITLES,
    ROLE_UNLOADING,
    ROLE_UNLOADING_NAME,
    profile_columns,
)
from services.table_import.reader import Sheet

logger = logging.getLogger("services.table_import.layout_ai")

#: Сколько первых строк показываем модели: больше не нужно для ролей, а
#: меньше — можно не увидеть редкую колонку.
MAX_SAMPLE_ROWS = 4

#: Длина одной ячейки в подсказке: длинный адрес модели не нужен целиком.
MAX_CELL_CHARS = 80

#: Таймаут одного запроса, секунды. Импорт — интерактивное действие, ждать
#: три минуты, как у распознавания документа, здесь нельзя.
AI_TIMEOUT = 20

#: Со скольких адресных колонок раскладка считается спорной.
AMBIGUOUS_MIN_ADDRESSES = 3

#: Системный промпт подсказки. Требуем строгий JSON и запрещаем гадать.
PROMPT = (
    "Ты разбираешь таблицу заказчика с перевозимыми автомобилями.\n"
    "Таблица БЕЗ шапки, колонки разного назначения. Ниже — первые строки; "
    "ячейки разделены «|».\n"
    "Определи, какая колонка что значит. Верни ТОЛЬКО JSON вида\n"
    '{"roles": {"vin": 4, "model": 3, "loading": 6, "unloading": 8}}\n'
    "Номера колонок — с 1. Допустимые роли: "
    + ", ".join(AI_ROLES) + ".\n"
    "Правила:\n"
    "- адрес погрузки обычно ЛЕВЕЕ, адрес выгрузки ПРАВЕЕ;\n"
    "- код нашего склада (слова sklad, склад, ТЛЦ, терминал, warehouse) — "
    "это место ПОГРУЗКИ, даже если написан латиницей;\n"
    "- код салона вида JMR-A123 погрузкой не бывает: салон — сторона выгрузки;\n"
    "- прочие короткие коды (VR-139 и подобные) местом не считаются;\n"
    "- loading_name / unloading_name — колонка с юрлицом (ООО, АО, ИП) рядом "
    "с адресом погрузки / выгрузки;\n"
    "- date — дата заявки или рейса, unloading_date — вторая дата "
    "(дата выгрузки);\n"
    "- чего не понял — просто не указывай в JSON.\n"
    "Никаких пояснений вокруг JSON."
)


#: Каким признаком содержимого ОБЯЗАНА обладать колонка той или иной роли.
#: Ответ модели, нарушающий это, отбрасывается: GigaChat умеет назвать
#: наименование на адресной колонке, и без проверки такие роли вытесняли
#: верные места погрузки/выгрузки (рейс Турбина, 08.12.2026).
ROLE_EVIDENCE: Dict[str, str] = {
    "vin": "vin",
    "model": "model",
    "trim": "model",
    "loading": "place",
    "unloading": "place",
    "loading_name": "org",
    "unloading_name": "org",
    "date": "date",
    "unloading_date": "date",
    "salon_inn": "inn",
}


@dataclass(frozen=True)
class AiLayout:
    """Подсказка модели: роли (номера колонок 0-based) и пояснение."""

    roles: Dict[str, int]
    note: str = ""


def validate_roles(roles: Dict[str, int], profiles: Sequence[Any]) -> Dict[str, int]:
    """
    Оставляет только роли, которые не противоречат СОДЕРЖИМОМУ колонки.

    Модель может ошибиться (например, назвать адрес «наименованием салона»),
    поэтому каждая роль проверяется своим признаком. Такие роли просто
    отбрасываются — остальные из ответа остаются.
    """
    valid: Dict[str, int] = {}
    for role, index in roles.items():
        if not isinstance(index, int) or not 0 <= index < len(profiles):
            continue
        evidence = ROLE_EVIDENCE.get(role)
        if evidence:
            score = profiles[index].score(evidence)
            if score < ROLE_THRESHOLD:
                logger.info(
                    "GigaChat: роль %s на колонке %s отброшена "
                    "(содержимое не подходит)",
                    role, index + 1,
                )
                continue
        valid[role] = index
    return valid


def layout_ambiguity(profiles: Sequence[Any]) -> str:
    """
    Причина, по которой правилам может не хватить данных ('' — всё ясно).

    Проверяются только те случаи, где правила действительно слепы: много
    адресных колонок, несколько колонок юрлиц, места одними кодами.
    """
    filled = [column for column in profiles if getattr(column, "filled", 0)]
    addresses = [column for column in filled
                 if column.score("address") >= ROLE_THRESHOLD]
    orgs = [column for column in filled
            if column.score("org") >= ROLE_THRESHOLD]
    places = [column for column in filled
              if column.score("place") >= ROLE_THRESHOLD]
    codes = [column for column in places
             if column.score("address") < ROLE_THRESHOLD]

    if len(addresses) >= AMBIGUOUS_MIN_ADDRESSES:
        return f"адресных колонок {len(addresses)}"
    if len(orgs) >= 2:
        return f"колонок с юрлицом {len(orgs)}"
    if not addresses and len(codes) >= 2:
        return "места только кодами"
    if addresses and len(codes) >= 2:
        return f"кодов рядом с адресами {len(codes)}"
    return ""


def sample_matrix(sheet: Sheet, limit: int = MAX_SAMPLE_ROWS) -> List[List[str]]:
    """Первые непустые строки таблицы, обрезанные по длине ячейки."""
    rows: List[List[str]] = []
    for row in sheet.rows:
        if not any(str(cell).strip() for cell in row):
            continue
        rows.append([_clip(cell) for cell in row])
        if len(rows) >= limit:
            break
    return rows


def build_user_text(sheet: Sheet, limit: int = MAX_SAMPLE_ROWS) -> str:
    """Текст запроса: номера колонок и образец строк."""
    rows = sample_matrix(sheet, limit)
    header = f"Колонки: 1..{sheet.width}"
    lines = [header]
    for number, row in enumerate(rows, start=1):
        lines.append(f"{number}: " + " | ".join(row))
    return "\n".join(lines)


def _clip(value: Any) -> str:
    text = " ".join(str(value or "").split())
    if len(text) > MAX_CELL_CHARS:
        text = text[: MAX_CELL_CHARS - 1] + "…"
    return text


def parse_roles(payload: Any, width: int) -> Dict[str, int]:
    """
    Разбор ответа модели в роли {роль: номер колонки 0-based}.

    Ответ принимается только целиком проверенным: роли известные, номера
    с 1 по `width`, без повторов. Есть сомнение — пустой словарь (подсказку
    отбрасываем и остаёмся на правилах).
    """
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except (TypeError, ValueError):
            return {}
    if not isinstance(payload, dict):
        return {}
    raw = payload.get("roles", payload)
    if not isinstance(raw, dict):
        return {}

    roles: Dict[str, int] = {}
    used: set = set()
    for role, value in raw.items():
        name = str(role or "").strip()
        if name not in AI_ROLES:
            continue
        try:
            number = int(value)
        except (TypeError, ValueError):
            continue
        if not 1 <= number <= width:
            continue
        index = number - 1
        if index in used:
            # Две роли на одну колонку — ответ не проверен целиком:
            # подсказка отбрасывается, остаются правила.
            return {}
        used.add(index)
        roles[name] = index
    return roles


#: Насколько далеко от адреса может стоять колонка с наименованием салона.
#: В файлах заказчиков юрлицо стоит рядом с адресом (1–2 колонки). Без этого
#: ограничения модель назвала «получателем» колонку заказчика в конце таблицы
#: («ООО Технологистика»), и выгрузки получали чужое имя.
MAX_NAME_DISTANCE = 2


def merge_roles(heuristic: Dict[str, int],
                suggested: Dict[str, int]) -> Dict[str, int]:
    """
    Слияние: подсказка ИИ только ДОПОЛНЯЕТ правила.

    Правило, уже назначенное эвристикой, не перетирается — иначе ошибка
    модели (например, «наименование» на адресной колонке) вытеснила бы
    верную погрузку. Колонка, занятая другой ролью, второй роли не отдаётся.
    Наименование принимается, только если стоит РЯДОМ со своим адресом.
    """
    merged = dict(heuristic)
    used = set(merged.values())
    for role, index in suggested.items():
        if role in merged or index in used:
            continue
        if role in (ROLE_LOADING_NAME, ROLE_UNLOADING_NAME):
            place_role = (ROLE_LOADING if role == ROLE_LOADING_NAME
                          else ROLE_UNLOADING)
            place = merged.get(place_role)
            if place is not None and abs(index - place) > MAX_NAME_DISTANCE:
                logger.info(
                    "GigaChat: роль %s на колонке %s отброшена — далеко от "
                    "адреса (колонка %s)",
                    role, index + 1, place + 1,
                )
                continue
        merged[role] = index
        used.add(index)
    return merged


def suggest_roles(sheet: Sheet, client: Any = None,
                  limit: int = MAX_SAMPLE_ROWS) -> Optional[AiLayout]:
    """
    Спрашивает GigaChat о раскладке. None — подсказки нет.

    :param sheet: прочитанная таблица;
    :param client: клиент GigaChat (в тестах — двойник); None — настоящий
    """
    if client is None:
        client = _default_client()
        if client is None:
            return None

    text = build_user_text(sheet, limit)
    logger.info(
        "GigaChat: подсказка раскладки (колонок=%s, строк=%s)",
        sheet.width, min(sheet.height, limit),
    )
    try:
        payload = client.recognize_text(text, prompt=PROMPT)
    except Exception as exc:  # noqa: BLE001 — подсказка не должна ронять импорт
        logger.warning(
            "GigaChat: раскладка не подсказана (%s)", type(exc).__name__
        )
        return None

    roles = parse_roles(payload, sheet.width)
    if not roles:
        logger.info("GigaChat: подсказка отброшена — ответ не проверен")
        return None
    roles = validate_roles(roles, profile_columns(sheet))
    if not roles:
        logger.info(
            "GigaChat: подсказка отброшена — роли противоречат содержимому"
        )
        return None
    logger.info(
        "GigaChat: подсказано ролей %s из %s",
        len(roles), len(IMPORT_ROLES),
    )
    unknown = sorted(set(roles) - set(ROLE_TITLES))
    if unknown:
        logger.debug("GigaChat: роли без подписи: %s", unknown)
    return AiLayout(
        roles=roles,
        note="раскладка подсказана ИИ — проверьте колонки",
    )


def _default_client() -> Any:
    """Клиент GigaChat или None (нет ключа/библиотеки)."""
    try:
        from infrastructure.api.gigachat import GigaChatClient
    except Exception as exc:  # noqa: BLE001 — импорт не должен ломать импорт
        logger.warning("GigaChat: клиент не создан (%s)", type(exc).__name__)
        return None
    try:
        return GigaChatClient(timeout=AI_TIMEOUT)
    except Exception as exc:  # noqa: BLE001 — нет ключа и т.п.
        logger.info(
            "GigaChat: подсказка раскладки недоступна (%s)",
            type(exc).__name__,
        )
        return None


__all__ = [
    "AI_TIMEOUT",
    "AiLayout",
    "MAX_CELL_CHARS",
    "MAX_SAMPLE_ROWS",
    "PROMPT",
    "build_user_text",
    "layout_ambiguity",
    "merge_roles",
    "parse_roles",
    "sample_matrix",
    "suggest_roles",
]
