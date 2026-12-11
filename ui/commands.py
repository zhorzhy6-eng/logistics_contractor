#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Команды окна (UI-LAYOUT): что вообще можно поставить на панель.

Зачем отдельный реестр
----------------------
Кнопка — это не картинка и не «место в коде»: это ДЕЙСТВИЕ окна с
устойчивым именем. Раскладка (ui/layout_profile.py) хранит именно имена
команд — поэтому подпись кнопки можно менять, а сохранённая оператором
раскладка останется рабочей.

Что здесь есть
--------------
* `CommandSpec` — описание команды: имя, подпись, подсказка, иконка, место
  по умолчанию, метод окна, вид кнопки (главная/обычная).
* Каталог `SPECS` — команды двух настраиваемых окон: «Экспедиторство»
  (`perevozka`) и «Разовая аренда» (`arenda_ts`).
* Помощники: `spec()`, `specs_for()`, `button_kind()`.

Правила, за которые отвечает этот модуль
----------------------------------------
1. **Заводская раскладка — код.** Команда с `created_by_default=True`
   создаётся окном всегда; с False — только если оператор добавил её через
   настройку интерфейса. Поэтому новый реестр не меняет вид окна сам по себе.
2. **Нет метода — нет команды.** Кнопка, которой в окне нечего вызвать,
   не создаётся (см. ``handler_available``), а не висит серой.
3. **Никаких lambda.** Кнопка несёт имя команды свойством, а слот окна
   читает его у отправителя сигнала (грабли Python ↔ Qt, AGENTS.md § 5.1).
"""

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from ui.layout_profile import SLOT_ACTIONS, SLOT_HEADER

#: Свойство кнопки с именем команды (аналог NAV_INDEX_PROPERTY в SideNav).
COMMAND_ID_PROPERTY = "layout_command_id"

#: Вид кнопки: главная (accent) или обычная (secondary).
KIND_ACCENT = "accent"
KIND_SECONDARY = "secondary"

#: Префикс команд-кнопок зеркала: `mirror:<ключ типа-источника>`.
MIRROR_PREFIX = "mirror:"

#: Команда «Интерфейс»: открывает диалог раскладки. Скрыть её нельзя —
#: иначе оператор не вернётся к настройке, которую сам спрятал.
LAYOUT_COMMAND_ID = "layout"

#: Окно «Экспедиторство» (значение ContractType.PEREVOZKA).
WINDOW_PEREVOZKA = "perevozka"
#: Окно «Разовая аренда» (значение ContractType.ARENDA_TS).
WINDOW_ARENDA = "arenda_ts"


@dataclass(frozen=True)
class CommandSpec:
    """Описание команды окна для раскладки и диалога настроек."""

    id: str
    #: Подпись кнопки, которую создаёт программа сама (для существующих
    #: кнопок подпись берётся у самой кнопки — она может меняться кодом).
    title: str
    #: Подсказка при наведении (для создаваемых кнопок).
    tooltip: str = ""
    #: Ключ иконки в resources/icons/actions/ (пусто — без иконки).
    icon: str = ""
    #: Место по умолчанию: шапка или панель действий.
    slot: str = SLOT_ACTIONS
    #: Метод окна, который вызывается нажатием.
    handler: str = ""
    #: Вид создаваемой кнопки.
    kind: str = KIND_SECONDARY
    #: True — кнопку создаёт само окно (заводской вид), False — только по
    #: настройке оператора.
    created_by_default: bool = True


def _spec(*args, **kwargs) -> CommandSpec:
    """Короткая обёртка: спецификации читаются как таблица."""
    return CommandSpec(*args, **kwargs)


# ─────────────────────────────────────────────────────────────
# Экспедиторство
# ─────────────────────────────────────────────────────────────
_STATS_COMMON: Tuple[CommandSpec, ...] = (
    _spec(
        "recognize", "Распознать данные",
        tooltip="Вставить текст целиком и распознать все данные",
        icon="recognize.svg", slot=SLOT_ACTIONS,
        handler="_on_recognize_clicked",
    ),
    _spec(
        "import_documents", "Загрузить документы",
        tooltip="Распознать реквизиты из файлов (PDF, DOCX, сканы)",
        slot=SLOT_ACTIONS, handler="_on_import_documents",
    ),
    _spec(
        "save_db", "Сохранить в базу",
        tooltip="Сохранить заполненные данные в справочник",
        icon="save.svg", slot=SLOT_ACTIONS, handler="_on_save_to_db",
    ),
    _spec(
        "open_db", "База данных",
        tooltip="Справочники: перевозчики, водители, заказчики",
        icon="database.svg", slot=SLOT_ACTIONS, handler="_on_open_db_manager",
    ),
    _spec(
        "journal", "Журнал договоров",
        tooltip="Сохранённые договоры: поиск, папка рейса, экспорт в Excel",
        slot=SLOT_ACTIONS, handler="_on_open_contracts_journal",
    ),
    _spec(
        "output_folder", "📂 Папка договоров",
        tooltip="Открыть папку с готовыми договорами и файлами ЭТрН",
        slot=SLOT_ACTIONS, handler="_on_open_output_folder",
    ),
    _spec(
        "etrn", "ЭТрН",
        tooltip="Данные транспортной накладной и файл XML для Контура",
        slot=SLOT_ACTIONS, handler="_on_open_etrn",
    ),
    _spec(
        "settings", "Настройки",
        tooltip="Подключение GigaChat, распознавание, агент",
        icon="settings.svg", slot=SLOT_ACTIONS, handler="_on_open_settings",
    ),
    _spec(
        "layout", "Интерфейс",
        tooltip="Какие разделы и кнопки показывать: раскладка окна",
        icon="settings.svg", slot=SLOT_ACTIONS, handler="_on_open_layout_settings",
    ),
    _spec(
        "create_contract", "Создать договор",
        tooltip="Проверить данные и сформировать договор DOCX",
        icon="contract.svg", slot=SLOT_HEADER,
        handler="_on_create_contract", kind=KIND_ACCENT,
    ),
)

#: Команды окна «Экспедиторство»: имя → описание.
_SPECS_PEREVOZKA: Dict[str, CommandSpec] = {spec.id: spec for spec in _STATS_COMMON}

# ─────────────────────────────────────────────────────────────
# Разовая аренда
# ─────────────────────────────────────────────────────────────
#: Кнопки зеркала («Отзеркалить из …») создаются окном по числу источников;
#: их подписи — из карты источников, поэтому здесь только шаблон.
MIRROR_COMMAND_ID = MIRROR_PREFIX + "%s"

#: Команды окна «Разовая аренда».
_SPECS_ARENDA: Dict[str, CommandSpec] = {
    "create_contract": _spec(
        "create_contract", "Создать договор",
        tooltip="Проверить данные и сформировать договор аренды DOCX",
        icon="contract.svg", slot=SLOT_HEADER,
        handler="_on_create_contract", kind=KIND_ACCENT,
        created_by_default=False,
    ),
    "layout": _spec(
        "layout", "Интерфейс",
        tooltip="Какие разделы и кнопки показывать: раскладка окна",
        icon="settings.svg", slot=SLOT_ACTIONS,
        handler="_on_open_layout_settings", created_by_default=False,
    ),
}

#: Каталог по окнам.
SPECS: Dict[str, Dict[str, CommandSpec]] = {
    WINDOW_PEREVOZKA: _SPECS_PEREVOZKA,
    WINDOW_ARENDA: _SPECS_ARENDA,
}


def spec(window_key: str, command_id: str) -> Optional[CommandSpec]:
    """Описание команды окна (None — команда этому окну не объявлена)."""
    return SPECS.get(str(window_key), {}).get(str(command_id))


def specs_for(window_key: str) -> List[CommandSpec]:
    """Все команды окна в порядке объявления (для диалога настроек)."""
    return list(SPECS.get(str(window_key), {}).values())


def is_known(window_key: str, command_id: str) -> bool:
    """Команда объявлена для этого окна."""
    return spec(window_key, command_id) is not None


def mirror_command_id(source_type: str) -> str:
    """Имя команды кнопки зеркала для источника."""
    return MIRROR_COMMAND_ID % str(source_type)


def mirror_source_of(command_id: str) -> str:
    """Источник из имени команды зеркала (пустая строка — не зеркало)."""
    text = str(command_id)
    if not text.startswith(MIRROR_PREFIX):
        return ""
    return text[len(MIRROR_PREFIX):]


def handler_available(window: object, command_id: str) -> bool:
    """
    У окна действительно есть метод для этой команды.

    Кнопка без действия не создаётся: серость без объяснения хуже, чем
    отсутствие кнопки. У существующих кнопок окна проверка идёт по
    ``layout_buttons``, поэтому здесь — только команды, которые окно
    создаёт само.
    """
    item = spec(getattr(window, "CONTRACT_TYPE", "") or WINDOW_PEREVOZKA, command_id)
    if item is None:
        return False
    handler = str(item.handler or "").strip()
    return bool(handler) and callable(getattr(window, handler, None))


__all__ = [
    "COMMAND_ID_PROPERTY", "CommandSpec", "KIND_ACCENT", "KIND_SECONDARY",
    "MIRROR_COMMAND_ID", "MIRROR_PREFIX", "SPECS", "WINDOW_ARENDA",
    "WINDOW_PEREVOZKA", "handler_available", "is_known", "mirror_command_id",
    "mirror_source_of", "spec", "specs_for",
]
