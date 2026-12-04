#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Инструменты Максимилиана (задание, часть B).

Инструмент — это описание (имя, текст для модели, JSON Schema аргументов)
плюс функция. Функция ВСЕГДА возвращает словарь одного вида:

    {"ok": True,  "data": ...}      — получилось
    {"ok": False, "error": "..."}   — не получилось (текст для модели)

Правила, которые здесь соблюдаются:

  * никакого SQL: работа с базой — только через db/crud/*;
  * чтение формы — только чтение (ContractData API не меняется);
  * опасные действия (заполнение формы) помечены requires_confirmation=True:
    агент спрашивает оператора перед вызовом (services/agent/core/agent.py);
  * удаления, создания договоров и работы с деньгами нет вовсе.

Инструменты не знают про Qt: «окно» — это объект с вкладками (get_data /
fill_data), каким его видит ui/agent_widget.py. Поэтому весь модуль
проверяется тестами без поднятия интерфейса.
"""

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from core.utils import text_truncate

logger = logging.getLogger("core.agent.tools")

#: Сколько записей максимум отдаёт один поиск.
MAX_SEARCH_RESULTS = 10

#: Длина одного значения в ответе инструмента: длинные адреса и описания
#: ни к чему не помогают модели, а токены тратят.
MAX_VALUE_CHARS = 300


# ─────────────────────────────────────────────────────────────
# Описание инструмента
# ─────────────────────────────────────────────────────────────

@dataclass
class Tool:
    """
    Один инструмент агента (задание, часть A.3).

    :param requires_confirmation: True — вызов выполняется только после
        подтверждения оператором (диалог показывает ui/agent_widget.py).
    :param summary: шаблон строки «что собираемся сделать» для диалога
        подтверждения, например «Заполнить поле {field}».
    """

    name: str
    description: str
    parameters: Dict[str, Any]
    function: Callable[..., Any]
    requires_confirmation: bool = False
    summary: str = ""
    #: Имена аргументов, которые НЕ попадают в диалог подтверждения
    #: (значения полей бывают большими — в диалоге достаточно имени поля).
    hide_value_args: Tuple[str, ...] = field(default_factory=tuple)
    #: Правка аргументов оператором ПОСЛЕ подтверждения (задание, часть 1,
    #: пункт B.2). Диалог превью даёт оператору исправить значения прямо в
    #: таблице, и исправленное должно дойти до инструмента: обратный вызов
    #: получает словарь аргументов и меняет его на месте. None — правок нет.
    on_edit: Optional[Callable[[Dict[str, Any]], None]] = None

    def schema(self) -> Dict[str, Any]:
        """Описание инструмента в формате GigaChat (OpenAI-совместимый)."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }

    def confirmation_text(self, arguments: Dict[str, Any]) -> str:
        """
        Текст вопроса для подтверждения (без раскрытия лишних значений).

        Значения аргументов из ``hide_value_args`` в вопрос не попадают:
        оператор увидит их в самой форме после заполнения.
        """
        parts = []
        for key, value in (arguments or {}).items():
            if key in self.hide_value_args:
                continue
            text = _short(value, 80)
            parts.append(f"{key} = «{text}»" if text else f"{key} = (пусто)")
        args_text = ", ".join(parts) if parts else "без аргументов"
        base = self.summary or f"Вызвать инструмент «{self.name}»"
        return f"{base}\n\nАргументы: {args_text}"


class ToolRegistry:
    """Реестр инструментов: поиск по имени и описания для модели."""

    def __init__(self, tools: Sequence[Tool] = ()):
        self._tools: Dict[str, Tool] = {}
        for tool in tools:
            self.register(tool)

    def register(self, tool: Tool) -> None:
        """Добавляет инструмент; повторное имя заменяет прежний."""
        if not tool.name:
            raise ValueError("Инструмент без имени зарегистрировать нельзя")
        if tool.name in self._tools:
            logger.warning("Инструмент %r переопределён", tool.name)
        self._tools[tool.name] = tool

    def get(self, name: str) -> Optional[Tool]:
        """Инструмент по имени (None — такого нет)."""
        return self._tools.get(str(name or "").strip())

    def names(self) -> Tuple[str, ...]:
        """Имена инструментов в порядке регистрации."""
        return tuple(self._tools)

    def __len__(self) -> int:
        return len(self._tools)

    def __iter__(self):
        return iter(self._tools.values())

    def schemas(self) -> List[Dict[str, Any]]:
        """Все описания для запроса к GigaChat."""
        return [tool.schema() for tool in self._tools.values()]

    def prompt_lines(self) -> List[Tuple[str, str]]:
        """Пары «имя, описание» — для системного промпта."""
        return [(tool.name, tool.description) for tool in self._tools.values()]

    def call(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Вызывает инструмент и приводит результат к общему виду.

        Исключение внутри инструмента не роняет агента: модель получает
        ``{"ok": False, "error": …}`` и может объяснить проблему оператору.
        """
        tool = self.get(name)
        if tool is None:
            logger.warning("Агент запросил неизвестный инструмент %r", name)
            return {
                "ok": False,
                "error": f"инструмента «{name}» не существует",
                "available": list(self.names()),
            }

        try:
            result = tool.function(**(arguments or {}))
        except TypeError as e:
            # Частая причина — модель придумала аргумент, которого нет.
            logger.warning("Инструмент %s: неверные аргументы (%s)", name, e)
            return {"ok": False, "error": f"неверные аргументы вызова: {e}"}
        except Exception as e:  # noqa: BLE001 — инструмент не должен ронять агента
            logger.exception("Инструмент %s упал", name)
            return {"ok": False, "error": f"ошибка инструмента: {type(e).__name__}: {e}"}

        if not isinstance(result, dict) or "ok" not in result:
            logger.error("Инструмент %s вернул результат неверного вида", name)
            return {
                "ok": False,
                "error": "инструмент вернул результат неверного вида",
            }
        return result


# ─────────────────────────────────────────────────────────────
# Вспомогательное
# ─────────────────────────────────────────────────────────────

def _short(value: Any, limit: int = MAX_VALUE_CHARS) -> str:
    """Строка значения с ограничением длины (значения бывают «полотном»)."""
    if value is None:
        return ""
    text = value if isinstance(value, str) else str(value)
    text = " ".join(text.split())
    return text_truncate.shorten(text, limit)


def _error(message: str, **extra: Any) -> Dict[str, Any]:
    """Ответ «не получилось» с дополнительными пояснениями."""
    result: Dict[str, Any] = {"ok": False, "error": message}
    result.update(extra)
    return result


def _ok(data: Any = None, **extra: Any) -> Dict[str, Any]:
    """Ответ «получилось»."""
    result: Dict[str, Any] = {"ok": True, "data": data}
    result.update(extra)
    return result


#: Признак «метода нет». Нужен, потому что заполнение формы возвращает
#: None даже при успехе: по одному None отличить вызов от его отсутствия
#: нельзя, а от этого зависит «поле заполнено / форма не приняла значение».
_MISSING = object()


def _call(target: Any, method: str, *args: Any) -> Any:
    """
    Зовёт метод объекта и возвращает результат (``_MISSING`` — метода нет).

    Отсутствие метода (другая версия вкладки, заглушка в тесте) не должно
    превращаться в исключение: вызывающий код сам решит, что делать.
    """
    func = getattr(target, method, None)
    if not callable(func):
        return _MISSING
    try:
        return func(*args)
    except Exception as e:  # noqa: BLE001 — форма не должна ронять инструмент
        logger.warning("Метод %s.%s не отработал: %s", type(target).__name__, method, e)
        return _MISSING


def _tab_data(tab: Any) -> Dict[str, Any]:
    """Данные вкладки словарём (пустой словарь — если вкладка их не отдаёт)."""
    data = _tab_raw(tab)
    return dict(data) if isinstance(data, dict) else {}


def _tab_raw(tab: Any) -> Any:
    """
    Что вернула вкладка: словарь, список (машины) или ``_MISSING``.

    Разделение нужно, чтобы отличить «вкладка пуста» от «вкладка не умеет
    отдавать данные»: в первом случае поля проверяются по её ключам, во
    втором — заполнение не блокируется (проверить нечем).
    """
    return _call(tab, "get_data")


def _window_tab_keys(window: Any) -> Tuple[str, ...]:
    """
    Ключи вкладок окна.

    Сначала спрашиваем у окна (``_tab_keys()`` или ``_TAB_KEYS``), и только
    потом берём раскладку MainWindow: главное окно разбито на отдельные
    вкладки (перевозчик, водитель, тягач/прицеп, ТС, договор, заказчик), и
    это единственный набор, который описывает его форму целиком.
    """
    keys = _call(window, "_tab_keys")
    if isinstance(keys, (list, tuple)) and keys:
        return tuple(str(key) for key in keys)

    keys = getattr(window, "_TAB_KEYS", None)
    if isinstance(keys, (list, tuple)) and keys:
        return tuple(str(key) for key in keys)

    # MainWindow: собственного _TAB_KEYS нет, вкладки лежат атрибутами.
    if all(
        hasattr(window, name)
        for name in ("customer_tab", "driver_tab", "contract_tab")
    ):
        return (
            "carrier_tab", "driver_tab", "trailer_tab",
            "vehicles_tab", "contract_tab", "customer_tab",
        )

    return ()


def _tab_for_key(window: Any, key: str) -> Any:
    """Вкладка окна по ключу раскладки (None — вкладки нет)."""
    by_key = getattr(window, "_tab_by_key", None)
    if callable(by_key):
        try:
            tab = by_key(key)
        except Exception as e:  # noqa: BLE001
            logger.warning("Окно не отдало вкладку %r: %s", key, e)
            tab = None
        if tab is not None:
            return tab

    tab = getattr(window, key, None)
    if tab is not None:
        return tab

    # Запасной путь: страницы QTabWidget по порядку раскладки.
    tabs = getattr(window, "tabs", None)
    keys = _window_tab_keys(window)
    if tabs is not None and key in keys:
        try:
            return tabs.widget(keys.index(key))
        except Exception:  # noqa: BLE001 — QTabWidget может быть не готов
            return None
    return None


def active_window() -> Optional[Any]:
    """
    Окно, форму которого видит оператор.

    Порядок поиска:

      1. окно, зарегистрированное контекстом агента (панель передаёт его
         при каждом запросе);
      2. активное окно приложения;
      3. единственное видимое окно верхнего уровня.

    Возвращается любой объект: агент работает и без Qt (в тестах окно —
    обычный объект с методами вкладок). Если Qt не поднят вовсе, функция
    возвращает None, и инструменты честно сообщают «форма не открыта».
    """
    if _CONTEXT_WINDOW is not None:
        return _CONTEXT_WINDOW

    try:
        from PyQt5.QtWidgets import QApplication
    except ImportError:  # Qt не установлен — работаем без формы
        return None

    app = QApplication.instance()
    if app is None:
        return None

    window = app.activeWindow()
    if window is not None:
        return window

    visible = [widget for widget in app.topLevelWidgets() if widget.isVisible()]
    return visible[0] if len(visible) == 1 else None


def set_context_window(window: Optional[Any]) -> Optional[Any]:
    """
    Запоминает окно для инструментов формы; возвращает прежнее значение.

    Нужно тестам (подставить окно без Qt) и панели агента: оператор может
    держать фокус в другом окне, а форма — вот она.
    """
    global _CONTEXT_WINDOW
    previous = _CONTEXT_WINDOW
    _CONTEXT_WINDOW = window
    return previous


def collect_form_data(window: Any) -> Dict[str, Dict[str, Any]]:
    """
    Текущие значения полей формы: раздел → {поле: значение}.

    Разделы собираются из вкладок окна. Раскладка берётся у самого окна
    (``_tab_keys``/``_TAB_KEYS`` и ``_tab_by_key``), поэтому функция
    работает и с «Экспедиторством» (MainWindow), и с окнами типов: у них
    разный состав вкладок, но одинаковый способ доступа к ним.

    Только чтение: ни один вызов не меняет форму (задание, часть B.2).
    """
    if window is None:
        return {}

    sections: Dict[str, Dict[str, Any]] = {}
    for key in _window_tab_keys(window):
        tab = _tab_for_key(window, key)
        if tab is None:
            continue
        data = _tab_data(tab)
        if not data:
            continue

        if key == "contract_tab":
            # Вкладка «Договор» держит маршрут и стоимость вложенными
            # блоками: поднимаем их наверх с префиксом, чтобы имя поля было
            # однозначным (`route.route`, `price.total`).
            flat: Dict[str, Any] = {}
            for name, value in data.items():
                if isinstance(value, dict):
                    for sub_name, sub_value in value.items():
                        flat[f"{name}.{sub_name}"] = sub_value
                else:
                    flat[name] = value
            sections[key] = flat
            continue

        sections[key] = dict(data)

    # Тягач и полуприцеп: у вкладки «Тягач/прицеп» два отдельных метода.
    trailer_tab = getattr(window, "trailer_tab", None)
    if trailer_tab is not None:
        tractor = _call(trailer_tab, "get_tractor_data")
        trailer = _call(trailer_tab, "get_trailer_data")
        if isinstance(tractor, dict) and tractor:
            sections["tractor"] = tractor
        if isinstance(trailer, dict) and trailer:
            sections["trailer"] = trailer

    return sections


def _filled_only(data: Dict[str, Any]) -> Dict[str, Any]:
    """Только заполненные поля: пустые в ответе модели — шум."""
    result: Dict[str, Any] = {}
    for key, value in (data or {}).items():
        if isinstance(value, (list, tuple, dict)):
            if value:
                result[key] = value
            continue
        if str(value if value is not None else "").strip():
            result[key] = _short(value)
    return result


def _json(data: Any) -> str:
    """Компактный JSON для ответа модели (без переносов и лишних пробелов)."""
    try:
        return json.dumps(data, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return json.dumps(str(data), ensure_ascii=False)


# ─────────────────────────────────────────────────────────────
# Контекст агента
# ─────────────────────────────────────────────────────────────

@dataclass
class AgentContext:
    """
    То, что агент знает об окружении (задание, часть I.2).

    :param window: окно, форму которого читаем и заполняем;
    :param contract_type: ключ типа договора открытого окна;
    :param confirm: функция-диалог подтверждения: принимает Tool и
        аргументы, возвращает True/False. None — опасные действия
        запрещены (агент отвечает «отменено»).
    :param on_activity: уведомление о шаге (имя инструмента) — панель
        показывает «думает…».
    :param open_diagnostics: просьба открыть диалог диагностики. Возвращает
        True, если диалог открыт (или запрос передан интерфейсу). None —
        интерфейса рядом нет: инструмент ответит, где посмотреть отчёт.
    """

    window: Optional[Any] = None
    contract_type: str = ""
    confirm: Optional[Callable[[Tool, Dict[str, Any]], bool]] = None
    on_activity: Optional[Callable[[str], None]] = None
    open_diagnostics: Optional[Callable[[], bool]] = None

    def current_window(self) -> Optional[Any]:
        """Окно для инструментов: из контекста или найденное в приложении."""
        return self.window if self.window is not None else active_window()

    def notify(self, message: str) -> None:
        """Сообщает панели о шаге агента (ошибка уведомления не важна)."""
        if self.on_activity is None:
            return
        try:
            self.on_activity(message)
        except Exception:  # noqa: BLE001 — интерфейс не должен ломать агента
            logger.debug("Уведомление панели агента не доставлено")


#: Окно, подставленное тестами или панелью (см. set_context_window).
_CONTEXT_WINDOW: Optional[Any] = None


# ─────────────────────────────────────────────────────────────
# B.1. Поиск в справочниках (только чтение, без подтверждения)
# ─────────────────────────────────────────────────────────────



def _json_schema(properties: Dict[str, Any], required: Sequence[str] = ()) -> Dict[str, Any]:
    """JSON Schema объекта с аргументами инструмента."""
    schema: Dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        schema["required"] = list(required)
    return schema


_QUERY_PROPERTY = {
    "type": "string",
    "description": "строка поиска (ФИО, номер, название, ИНН)",
}




def build_registry(context: Optional[AgentContext] = None) -> ToolRegistry:
    """Собирает реестр инструментов Максимилиана.

    Состав разложен по разделам в `registry_spec.py` (шаг «разбиение
    огромных файлов», 04.12.2026): этот модуль — точка входа и прежние
    имена инструментов.
    """
    from services.agent.tools.registry_spec import build_registry as _build

    return _build(context)


# ─────────────────────────────────────────────────────────────
# Прежние имена: ре-экспорт из модулей-доменов (совместимость).
# Тесты и агент импортируют их из registry.py; перенос по файлам не
# должен менять ни одного вызова. Имена используются снаружи, поэтому
# F401 для этого блока снят в .ruff.toml.
# ─────────────────────────────────────────────────────────────
from services.agent.tools.registry_search import (  # noqa: E402
    _search_driver,
    _driver_rows,
    _count_drivers,
    _search_carrier,
    _carrier_rows,
    _customer_rows,
    _search_customer,
    _query_words,
    _clean_term,
    _empty_term_error,
    looks_like_command_or_noise,
    _search_anything,
    _search_vehicle,
    _search_contract,
    _list_expiring_contracts,
    ALL_SEARCH_PER_KIND,
    _NON_NAME_QUERIES,
    _NAME_MIN_LENGTH,
    _NAME_MIN_LETTERS_RE,
)
from services.agent.tools.registry_form import (  # noqa: E402
    _current_window_or_error,
    _get_current_form,
    _resolve_section,
    _section_alias,
    _get_schema,
    _validate_current_form,
    _coerce_field,
    fill_fields,
    _fill_trailer_tab,
    _fill_field,
    _SECTION_ALIASES,
    _DOCUMENT_SECTION_TABS,
    _TRAILER_BLOCKS,
    _INT_FIELDS,
    _FORM_SECTION_PRIORITY,
    _DRIVER_VEHICLE_COLUMNS,
)
from services.agent.tools.registry_fill import (  # noqa: E402
    _fill_from_entity,
    _fill_entity_fields,
    _entity_form_fields,
    _parsed_items,
    _parsed_vehicles,
    _fill_parsed,
    _parse_and_fill,
    _VEHICLE_KEYS,
    _ORGANIZATION_FORM_FIELDS,
)
from services.agent.tools.registry_support import (  # noqa: E402
    _diagnose,
    _recognize_document,
    _apply_recognized_fields,
    _explain_field,
    _get_help,
    FIELD_HELP,
)


__all__ = [
    "ALL_SEARCH_PER_KIND",
    "FIELD_HELP",
    "MAX_SEARCH_RESULTS",
    "MAX_VALUE_CHARS",
    "AgentContext",
    "Tool",
    "ToolRegistry",
    "active_window",
    "build_registry",
    "collect_form_data",
    "fill_fields",
    "looks_like_command_or_noise",
    "set_context_window",
]

