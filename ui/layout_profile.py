#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Раскладка интерфейса (UI-LAYOUT): модель профиля как данные.

Модуль НЕ импортирует Qt и ничего не рисует: он описывает, какие разделы и
кнопки окна оператор хочет видеть (и в каком порядке), и умеет читать-писать
это представление в файл настроек.

Где живёт настройка
-------------------
Ключ ``ui_layout`` в settings.json (см. core/settings_service.py). Модель
намеренно хранит ТОЛЬКО отличия от заводской раскладки: пустой словарь
``{"version": 1, "windows": {}}`` означает «всё как в коде», поэтому:

* старый settings.json без ключа читается как заводская раскладка;
* испорченный/чужой профиль не ломает программу — нормализация выкидывает
  непонятные записи и пишет предупреждение в лог;
* удаление записи возвращает раздел в исходное состояние.

Формат
------
::

    {
      "version": 1,
      "windows": {
        "perevozka": {
          "tabs":    {"hidden": ["vehicles"], "order": ["contract", "driver"]},
          "buttons": {"hidden": ["btn_journal"],
                      "order": ["btn_create_contract", "btn_etrn"],
                      "slot": {"btn_create_contract": "actions"}}
        },
        "arenda_ts": {...}
      }
    }

Идентификатор раздела — КЛЮЧ, который знает окно; идентификатор кнопки —
имя команды (ui/commands.py). Никакой связи с текстами подписей: подписи
меняются, ключи — нет.

Порядок: ``order`` — предпочтительный список. Он не обязан быть полным и
может содержать давно удалённые ключи: `ordered_ids` ставит известные
элементы по профилю, остальные оставляет в прежнем относительном порядке
после них. Так профиль, сохранённый на старой версии, не теряет новые
разделы — они просто встают в конец.
"""

import json
import logging
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

logger = logging.getLogger("ui.layout_profile")

#: Версия формата профиля. Меняется, только если старый JSON нельзя понять.
LAYOUT_VERSION = 1

#: Ключ настройки в settings.json.
LAYOUT_SETTINGS_KEY = "ui_layout"

#: Окна, раскладку которых можно настраивать.
WINDOW_KEYS: Tuple[str, ...] = ("perevozka", "arenda_ts")

#: Ключ окна → подпись в диалоге настроек.
WINDOW_TITLES: Dict[str, str] = {
    "perevozka": "Экспедиторство",
    "arenda_ts": "Разовая аренда",
}

#: Виды элементов раскладки.
KIND_TABS = "tabs"
KIND_BUTTONS = "buttons"

#: Известные места кнопки: шапка окна и панель действий.
SLOT_HEADER = "header"
SLOT_ACTIONS = "actions"
SLOTS: Tuple[str, ...] = (SLOT_HEADER, SLOT_ACTIONS)

#: Пределы, чтобы битый профиль не раздувал файл настроек.
MAX_ID_LEN = 80
MAX_ITEMS = 64


# ─────────────────────────────────────────────────────────────
# Внутренние помощники
# ─────────────────────────────────────────────────────────────
def _clean_id(value: Any) -> str:
    """Строковый идентификатор без пробелов по краям; иначе пустая строка."""
    if not isinstance(value, str):
        return ""
    return value.strip()


def _clean_ids(values: Any) -> List[str]:
    """
    Список идентификаторов: только строки, без дублей, в исходном порядке.

    Нестроковые элементы и пустые строки отбрасываются молча: это нормальный
    случай для профиля, сохранённого другой версией окна.
    """
    if not isinstance(values, (list, tuple)):
        return []
    result: List[str] = []
    for raw in values:
        item = _clean_id(raw)
        if not item or len(item) > MAX_ID_LEN:
            continue
        if item in result:
            continue
        result.append(item)
        if len(result) >= MAX_ITEMS:
            break
    return result


def empty_window() -> Dict[str, Any]:
    """Пустой раздел окна: ничего не скрыто, порядок заводской."""
    return {
        KIND_TABS: {"hidden": [], "order": []},
        KIND_BUTTONS: {"hidden": [], "order": [], "slot": {}},
    }


def default_layout() -> Dict[str, Any]:
    """Заводская раскладка: ни одного отличия от кода."""
    return {"version": LAYOUT_VERSION, "windows": {}}


# ─────────────────────────────────────────────────────────────
# Нормализация и чтение
# ─────────────────────────────────────────────────────────────
def _normalize_kind(node: Any, *, with_slot: bool) -> Dict[str, Any]:
    """Нормализует секцию ``tabs`` или ``buttons`` одного окна."""
    section: Dict[str, Any] = {"hidden": [], "order": []}
    if with_slot:
        section["slot"] = {}
    if not isinstance(node, dict):
        return section

    section["hidden"] = _clean_ids(node.get("hidden"))
    section["order"] = _clean_ids(node.get("order"))

    if with_slot:
        raw_slots = node.get("slot")
        slots: Dict[str, str] = {}
        if isinstance(raw_slots, dict):
            for key, value in raw_slots.items():
                command = _clean_id(key)
                slot = _clean_id(value)
                if not command or len(command) > MAX_ID_LEN:
                    continue
                if slot not in SLOTS:
                    logger.warning(
                        "ui_layout: кнопка %r — неизвестное место %r, пропуск",
                        command, slot,
                    )
                    continue
                slots[command] = slot
        section["slot"] = slots
    return section


def normalize_layout(raw: Any) -> Dict[str, Any]:
    """
    Приводит произвольное значение к канонической раскладке.

    Ничего не бросает: битые входные данные (не словарь, чужие окна,
    неизвестные ключи) отбрасываются с предупреждением в лог.
    """
    layout = default_layout()
    if raw is None:
        return layout
    if not isinstance(raw, dict):
        logger.warning(
            "ui_layout: ожидался объект JSON, получено %s — заводская раскладка",
            type(raw).__name__,
        )
        return layout

    version = raw.get("version", LAYOUT_VERSION)
    try:
        version_number = int(version)
    except (TypeError, ValueError):
        version_number = LAYOUT_VERSION
    if version_number != LAYOUT_VERSION:
        logger.warning(
            "ui_layout: версия профиля %r неизвестна — читаю как %s",
            version, LAYOUT_VERSION,
        )
    layout["version"] = LAYOUT_VERSION

    windows = raw.get("windows")
    if not isinstance(windows, dict):
        return layout

    for key in WINDOW_KEYS:
        node = windows.get(key)
        if not isinstance(node, dict):
            continue
        window = empty_window()
        window[KIND_TABS] = _normalize_kind(node.get(KIND_TABS), with_slot=False)
        window[KIND_BUTTONS] = _normalize_kind(node.get(KIND_BUTTONS), with_slot=True)
        if _is_empty_window(window):
            continue
        layout["windows"][key] = window

    unknown = [key for key in windows if key not in WINDOW_KEYS]
    if unknown:
        logger.warning("ui_layout: неизвестные окна в профиле: %s — пропуск", unknown)
    return layout


def _is_empty_window(window: Dict[str, Any]) -> bool:
    """В разделе окна нет ни одного отличия от заводской раскладки."""
    for kind in (KIND_TABS, KIND_BUTTONS):
        section = window.get(kind) or {}
        if section.get("hidden") or section.get("order"):
            return False
        if section.get("slot"):
            return False
    return True


def window_section(layout: Any, window_key: str) -> Dict[str, Any]:
    """Секция окна из профиля (пустая, если отличий нет)."""
    normalized = normalize_layout(layout)
    node = normalized["windows"].get(str(window_key))
    if not isinstance(node, dict):
        return empty_window()
    return node


def hidden_ids(layout: Any, window_key: str, kind: str) -> List[str]:
    """Скрытые элементы окна указанного вида."""
    section = window_section(layout, window_key).get(kind) or {}
    return list(section.get("hidden") or [])


def order_ids(layout: Any, window_key: str, kind: str) -> List[str]:
    """Предпочтительный порядок элементов окна указанного вида."""
    section = window_section(layout, window_key).get(kind) or {}
    return list(section.get("order") or [])


def slot_map(layout: Any, window_key: str) -> Dict[str, str]:
    """Карта «команда → место» для кнопок окна."""
    section = window_section(layout, window_key).get(KIND_BUTTONS) or {}
    return dict(section.get("slot") or {})


def is_hidden(layout: Any, window_key: str, kind: str, item_id: str) -> bool:
    """Скрыт ли элемент в профиле."""
    return str(item_id) in hidden_ids(layout, window_key, kind)


def slot_of(layout: Any, window_key: str, command_id: str, default: str) -> str:
    """Место кнопки по профилю (по умолчанию — ``default``)."""
    return slot_map(layout, window_key).get(str(command_id), default)


# ─────────────────────────────────────────────────────────────
# Порядок
# ─────────────────────────────────────────────────────────────
def ordered_ids(available: Sequence[str], preferred: Iterable[str]) -> List[str]:
    """
    Итоговый порядок: сначала ``preferred`` (только существующие элементы),
    затем остальные ``available`` в прежнем относительном порядке.

    Функция ничего не теряет и не дублирует: профиль со старыми ключами
    безопасен, а новый раздел, появившийся в окне после обновления, встаёт
    в конец, а не исчезает.
    """
    present = [str(item) for item in available]
    known = set(present)
    result: List[str] = []
    for item in preferred:
        item = str(item)
        if item in known and item not in result:
            result.append(item)
    for item in present:
        if item not in result:
            result.append(item)
    return result


def visible_ids(available: Sequence[str], hidden: Iterable[str],
                preferred: Iterable[str] = ()) -> List[str]:
    """Порядок с учётом скрытых: скрытые элементы в результат не попадают."""
    hidden_set = {str(item) for item in hidden}
    return [item for item in ordered_ids(available, preferred) if item not in hidden_set]


# ─────────────────────────────────────────────────────────────
# Изменение профиля (копия вместо правки на месте)
# ─────────────────────────────────────────────────────────────
def with_layout(layout: Any, window_key: str, kind: str, *,
                hidden: Optional[Sequence[str]] = None,
                order: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """
    Новая раскладка с заменёнными ``hidden`` и/или ``order`` одного вида.

    ``None`` означает «не менять». Пустой список — «ничего не скрыто» /
    «заводской порядок»: запись остаётся, чтобы явный выбор оператора не
    путался с отсутствием настройки.
    """
    current = normalize_layout(layout)
    window = current["windows"].get(str(window_key))
    if not isinstance(window, dict):
        window = empty_window()
    else:
        window = _copy_window(window)
    section = window.get(kind)
    if not isinstance(section, dict):
        section = {"hidden": [], "order": []}
    if hidden is not None:
        section["hidden"] = _clean_ids(list(hidden))
    if order is not None:
        section["order"] = _clean_ids(list(order))
    window[kind] = section

    if _is_empty_window(window):
        current["windows"].pop(str(window_key), None)
    else:
        current["windows"][str(window_key)] = window
    return current


def with_slot(layout: Any, window_key: str, command_id: str,
              slot: str) -> Dict[str, Any]:
    """Новая раскладка с местом кнопки (шапка или панель действий)."""
    current = normalize_layout(layout)
    slots = dict(slot_map(current, window_key))
    if slot in SLOTS:
        slots[str(command_id)] = slot
    else:
        slots.pop(str(command_id), None)
    return with_slots(current, window_key, slots)


def with_slots(layout: Any, window_key: str,
               slots: Dict[str, str]) -> Dict[str, Any]:
    """
    Новая раскладка с ПОЛНОЙ заменой карты мест указанного окна.

    Нужно диалогу: он собирает состояние окна заново, а не дописывает
    отдельные места к старым.
    """
    current = normalize_layout(layout)
    window = current["windows"].get(str(window_key))
    if not isinstance(window, dict):
        window = empty_window()
    else:
        window = _copy_window(window)

    section = window.setdefault(KIND_BUTTONS, {"hidden": [], "order": [], "slot": {}})
    clean: Dict[str, str] = {}
    for raw_command, raw_slot in dict(slots or {}).items():
        command = _clean_id(raw_command)
        slot = _clean_id(raw_slot)
        if command and slot in SLOTS and len(command) <= MAX_ID_LEN:
            clean[command] = slot
    section["slot"] = clean
    window[KIND_BUTTONS] = section

    if _is_empty_window(window):
        current["windows"].pop(str(window_key), None)
    else:
        current["windows"][str(window_key)] = window
    return current


def _copy_window(window: Dict[str, Any]) -> Dict[str, Any]:
    """Глубокая копия секции окна (модель неизменяемая снаружи)."""
    return {
        KIND_TABS: {
            "hidden": list((window.get(KIND_TABS) or {}).get("hidden") or []),
            "order": list((window.get(KIND_TABS) or {}).get("order") or []),
        },
        KIND_BUTTONS: {
            "hidden": list((window.get(KIND_BUTTONS) or {}).get("hidden") or []),
            "order": list((window.get(KIND_BUTTONS) or {}).get("order") or []),
            "slot": dict((window.get(KIND_BUTTONS) or {}).get("slot") or {}),
        },
    }


def reset_window(layout: Any, window_key: str) -> Dict[str, Any]:
    """Новая раскладка без настроек указанного окна (заводской вид)."""
    current = normalize_layout(layout)
    current["windows"].pop(str(window_key), None)
    return current


def is_default(layout: Any) -> bool:
    """Раскладка не отличается от заводской."""
    return not normalize_layout(layout)["windows"]


# ─────────────────────────────────────────────────────────────
# JSON
# ─────────────────────────────────────────────────────────────
def layout_to_json(layout: Any) -> str:
    """Профиль в текст JSON (для экспорта и файла настроек)."""
    return json.dumps(normalize_layout(layout), ensure_ascii=False, indent=2)


def layout_from_json(text: Any) -> Tuple[Dict[str, Any], str]:
    """
    Разбирает JSON профиля.

    :return: (раскладка, текст ошибки). Ошибка пустая, если разбор удался;
        при ошибке раскладка заводская — программа не падает и не рисует
        полунастроенный интерфейс.
    """
    raw_text = str(text or "").strip()
    if not raw_text:
        return default_layout(), "Пустой файл профиля"
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as e:
        logger.warning("ui_layout: файл профиля не разобран: %s", e)
        return default_layout(), f"Не удалось разобрать JSON: {e.msg} (строка {e.lineno})"
    if not isinstance(data, dict):
        return default_layout(), "Профиль должен быть объектом JSON"
    return normalize_layout(data), ""


__all__ = [
    "LAYOUT_SETTINGS_KEY", "LAYOUT_VERSION", "KIND_BUTTONS", "KIND_TABS",
    "SLOTS", "SLOT_ACTIONS", "SLOT_HEADER", "WINDOW_KEYS", "WINDOW_TITLES",
    "default_layout", "empty_window", "hidden_ids", "is_default", "is_hidden",
    "layout_from_json", "layout_to_json", "normalize_layout", "order_ids",
    "ordered_ids", "reset_window", "slot_map", "slot_of", "visible_ids",
    "window_section", "with_layout", "with_slot", "with_slots",
]
