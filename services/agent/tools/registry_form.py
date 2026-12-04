#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Инструменты Максимилиана: чтение формы и заполнение полей.

Перенесено из services/agent/tools/registry.py (шаг «разбиение огромных
файлов», 04.12.2026); прежние имена ре-экспортируются из registry.py.
"""

import logging
from typing import Any, Dict, List, Optional, Sequence, Tuple

from services.agent.tools.registry import (
    AgentContext,
    _MISSING,
    _call,
    _error,
    _filled_only,
    _ok,
    _short,
    _tab_data,
    _tab_for_key,
    _window_tab_keys,
    collect_form_data,
)

logger = logging.getLogger("core.agent.tools")


def _current_window_or_error(context: AgentContext) -> Tuple[Optional[Any], Optional[Dict[str, Any]]]:
    """Окно из контекста или понятная ошибка «форма не открыта»."""
    window = context.current_window()
    if window is None:
        return None, _error(
            "открытая форма не найдена: откройте окно нужного типа договора"
        )
    return window, None


def _get_current_form(context: AgentContext, section: str = "", **_) -> Dict[str, Any]:
    """Текущие значения полей открытой формы (только чтение)."""
    window, error = _current_window_or_error(context)
    if error:
        return error

    sections = collect_form_data(window)
    if not sections:
        return _error("форма открыта, но поля из неё прочитать не удалось")

    if section:
        key = str(section).strip()
        if key in sections:
            return _ok(_filled_only(sections[key]), section=key,
                       contract_type=context.contract_type)
        # Модель могла назвать раздел по-русски («водитель»).
        alias = _section_alias(key, sections)
        if alias:
            return _ok(_filled_only(sections[alias]), section=alias,
                       contract_type=context.contract_type)
        return _error(
            f"раздела «{section}» в открытой форме нет",
            available=sorted(sections),
        )

    return _ok(
        {name: _filled_only(data) for name, data in sections.items()},
        contract_type=context.contract_type,
    )


#: Русские названия разделов формы — модель называет их как в интерфейсе.
_SECTION_ALIASES: Dict[str, str] = {
    "водитель": "driver_tab", "driver": "driver_tab",
    "перевозчик": "carrier_tab", "carrier": "carrier_tab",
    "заказчик": "customer_tab", "клиент": "customer_tab",
    "customer": "customer_tab",
    "договор": "contract_tab", "contract": "contract_tab",
    "маршрут": "contract_tab", "стоимость": "contract_tab",
    "тягач": "tractor", "полуприцеп": "trailer", "прицеп": "trailer",
    "машины": "vehicles_tab", "тс": "vehicles_tab",
    "перевозимые тс": "vehicles_tab", "автомобили": "vehicles_tab",
    "vehicles": "vehicles_tab",
}

#: Разделы распознавания документов → вкладки формы (одно и то же место
#: называется по-разному: в импорте — «driver», в форме — «driver_tab»).
#: Тягач и полуприцеп ведут на вкладку «Тягач/прицеп» (`trailer_tab`), а
#: имя БЛОКА (`tractor` / `trailer`) сохраняет _resolve_section: у вкладки
#: два блока, и fill_fields различает их по имени.
_DOCUMENT_SECTION_TABS: Dict[str, str] = {
    "driver": "driver_tab",
    "carrier": "carrier_tab",
    "customer": "customer_tab",
    "contract": "contract_tab",
    "tractor": "trailer_tab",
    "trailer": "trailer_tab",
}

#: Блоки вкладки «Тягач/прицеп»: у неё нет отдельных ключей вкладок.
_TRAILER_BLOCKS = ("tractor", "trailer")


def _resolve_section(section: str, keys: Sequence[str]) -> Optional[str]:
    """
    Ключ вкладки (или имя блока) по имени раздела.

    Порядок: точное совпадение, русское название («водитель»), раздел
    импорта документов («driver» → driver_tab), блоки тягача и полуприцепа
    (у них своей вкладки нет — они живут внутри «Тягач/прицеп»), затем
    вариант с суффиксом вкладки («vehicle» → vehicles_tab).
    """
    name = str(section or "").strip()
    if name in keys:
        return name

    alias = _SECTION_ALIASES.get(name.casefold())
    if alias in keys:
        return alias

    mapped = _DOCUMENT_SECTION_TABS.get(name)
    if mapped in keys:
        # Блок тягача/полуприцепа отдаётся СВОИМ именем: вкладка у них
        # общая, и различает их вызывающий код (fill_fields).
        return name if name in _TRAILER_BLOCKS else mapped

    for candidate in (f"{name}_tab", f"{name}s_tab", f"{name}es_tab"):
        if candidate in keys:
            return candidate
    return None


def _section_alias(name: str, sections: Dict[str, Any]) -> Optional[str]:
    """Раздел по русскому названию или короткому ключу (None — не нашли)."""
    return _resolve_section(name, tuple(sections))


def _get_schema(contract_type: str = "", window: Any = None, **_) -> Dict[str, Any]:
    """
    Схема разделов формы: какие поля есть у типа договора.

    Источник — открытая форма (разделы вкладок и их поля) и реестр типов
    (человеческое название типа). Отдельного описания схемы полей в проекте
    нет: перечень полей вкладки — это и есть схема, а core/contract_data.py
    не меняется (только чтение).
    """
    from core.contracts.registry import ContractTypeRegistry

    # Реестр наполняется в main.py при старте. Если агента спросили раньше
    # (панель в тесте, отдельный вызов) — догружаем встроенные типы. Вызов
    # безопасен и когда реестр уже наполнен: импортированные модули
    # пропускаются (см. ContractTypeRegistry.load_builtin).
    ContractTypeRegistry.load_builtin()

    key = str(contract_type or "").strip()
    spec = ContractTypeRegistry.find(key) if key else None

    fields: Dict[str, List[str]] = {}
    if window is not None:
        for name, data in collect_form_data(window).items():
            fields[name] = sorted(data)

    if not fields and not spec:
        return _error(
            "не удалось определить схему: укажите тип договора "
            "(например, perevozka) или откройте окно типа"
        )

    return _ok(
        {
            "contract_type": spec.contract_type if spec else key,
            "title": spec.title if spec else "",
            "sections": fields,
            "known_types": list(ContractTypeRegistry.known_types()),
        }
    )


def _validate_current_form(context: AgentContext, **_) -> Dict[str, Any]:
    """
    Проверка открытой формы: ошибки и замечания (только чтение).

    Данные собираются в ContractData — тот же контракт, которым пользуется
    генерация договора, и проверяются общим Validator. ContractData и
    Validator не изменяются: это чтение.
    """
    window, error = _current_window_or_error(context)
    if error:
        return error

    from core.validation.validator import Validator

    data = collect_form_data(window)
    if not data:
        return _error("форма открыта, но данные из неё собрать не удалось")

    try:
        from core.data.contract_data import ContractData

        contract_data = ContractData(
            driver=dict(data.get("driver_tab", {})),
            carrier=dict(data.get("carrier_tab", {})),
            customer=dict(data.get("customer_tab", {})),
            vehicles=list(data.get("vehicles_tab", []) or []),
            tractor=dict(data.get("tractor", {})),
            trailer=dict(data.get("trailer", {})),
            contract=dict(data.get("contract_tab", {})),
        )
        report = Validator.check(contract_data)
    except Exception as e:  # noqa: BLE001 — проверка не должна ронять агента
        logger.exception("Проверка формы не удалась")
        return _error(f"проверить форму не удалось: {type(e).__name__}: {e}")

    return _ok(
        {
            "errors": list(report.errors),
            "warnings": list(report.warnings),
            "is_clean": report.is_clean,
        },
        contract_type=context.contract_type,
    )


# ─────────────────────────────────────────────────────────────
# B.3. Заполнение формы (требует подтверждения)
# ─────────────────────────────────────────────────────────────

#: Поля, которые в форме числовые: строка «2024» из базы должна стать числом.
_INT_FIELDS = frozenset({"year", "payment_days", "prepayment_amount",
                         "prepayment_percent", "vat_rate_num"})

#: Порядок разделов, когда имя поля указано БЕЗ раздела и встречается в
#: нескольких вкладках сразу. Живой случай: `full_name` есть и у водителя,
#: и у перевозчика, и у заказчика — ФИО без раздела должно попасть
#: в водителя, а не в первую вкладку окна.
_FORM_SECTION_PRIORITY: Tuple[str, ...] = (
    "driver_tab", "tractor", "trailer", "vehicles_tab",
    "carrier_tab", "customer_tab", "contract_tab",
)

#: Колонки таблицы driver_vehicles → имена полей формы тягача и полуприцепа.
#: Разные имена заложены исторически: в базе «tractor_plate», в форме
#: «plate_number» (см. MainWindow._load_driver_from_db).
_DRIVER_VEHICLE_COLUMNS: Dict[str, Dict[str, str]] = {
    "tractor": {
        "brand_model": "tractor_brand", "plate_number": "tractor_plate",
        "color": "tractor_color", "year": "tractor_year",
    },
    "trailer": {
        "brand_model": "trailer_brand", "plate_number": "trailer_plate",
        "color": "trailer_color", "year": "trailer_year",
    },
}


def _coerce_field(field_name: str, value: Any) -> Any:
    """Приводит значение к типу поля формы (числа — числами)."""
    name = str(field_name).rsplit(".", 1)[-1]
    if name in _INT_FIELDS:
        text = str(value if value is not None else "").strip()
        if text.isdigit():
            return int(text)
    return value


def fill_fields(window: Any, fields: Dict[str, Any]) -> Dict[str, Any]:
    """
    Раскладывает значения по вкладкам формы: «раздел.поле» → значение.

    Возвращает отчёт: что удалось заполнить, что нет и почему. Функция
    НЕ спрашивает подтверждения — его получает агент ДО вызова (задание,
    часть G.2). Здесь только раскладка, поэтому функцию удобно проверять
    тестом на «окне-заглушке».

    Имя поля принимается в трёх видах: ``driver_tab.full_name``,
    ``full_name`` (ищем во всех разделах) и ``route.route``
    (поле вложенного блока вкладки «Договор»). Раздел можно назвать
    по-русски («водитель») или как в импорте документов («driver»).

    Поле проверяется по списку полей вкладки: если вкладка отдаёт данные и
    такого поля в них нет, значение не пишется, а в отчёт попадает причина.
    Без этой проверки форма молча принимала бы любую опечатку модели.
    """
    if window is None:
        return {"filled": {}, "failed": {"форма": "окно не открыто"}}
    if not isinstance(fields, dict) or not fields:
        return {"filled": {}, "failed": {"поля": "ничего не передано"}}

    keys = _window_tab_keys(window)
    tabs = {key: _tab_for_key(window, key) for key in keys}
    #: Какие поля есть у каждой вкладки (пустой набор — вкладка не отдаёт
    #: данные: проверять нечем, заполнение не блокируем).
    known = {key: _tab_data(tab) for key, tab in tabs.items() if tab is not None}

    filled: Dict[str, Any] = {}
    failed: Dict[str, str] = {}

    for raw_name, value in fields.items():
        name = str(raw_name or "").strip()
        if not name:
            continue

        section, _, field_name = name.partition(".")
        if not field_name:
            # Раздел не указан: ищем поле в разделах формы по порядку.
            # Имя поля бывает НЕ уникальным (`full_name` есть и у водителя,
            # и у перевозчика), поэтому порядок раздела задан явно — иначе
            # ФИО водителя уезжало бы в перевозчика.
            candidates = [
                (key, name) for key in _FORM_SECTION_PRIORITY
                if known.get(key) and name in known[key]
            ]
            if not candidates:
                failed[name] = "поля с таким именем в открытой форме нет"
                continue
            section, field_name = candidates[0]
        else:
            section = _resolve_section(section, keys) or section

        # У блока (тягач, полуприцеп) своего ключа вкладки нет: сам он
        # остаётся именем блока, а вкладку берём из таблицы разделов.
        tab_key = _DOCUMENT_SECTION_TABS.get(section, section)
        tab = tabs.get(tab_key)
        if tab is None:
            failed[name] = f"раздела «{section}» в форме нет"
            continue

        tab_fields = known.get(tab_key) or {}
        if tab_fields and field_name not in tab_fields:
            failed[name] = f"поля «{field_name}» в разделе «{section}» нет"
            continue

        # Тягач и полуприцеп у вкладки «Тягач/прицеп» — вложенные блоки,
        # и fill_data принимает их СРАЗУ оба, поэтому передаём пустой блок.
        if section in ("tractor", "trailer"):
            ok = _fill_trailer_tab(tab, section, field_name,
                                   _coerce_field(field_name, value))
        else:
            # Поля идут по одному, а не одним словарём. Причина: некоторые
            # вкладки (например, «Водитель») внутри fill_data пересобирают
            # часть полей из своего словаря и обнуляют то, чего в нём нет.
            # Пакетный вызов терял бы уже записанное значение, а пофайловый —
            # трогает ровно одно поле формы.
            ok = _call(tab, "fill_data",
                       {field_name: _coerce_field(field_name, value)}) is not _MISSING

        if ok:
            filled[name] = _short(value, 120)
        else:
            failed[name] = "форма не приняла значение (поле не найдено?)"

    return {"filled": filled, "failed": failed}


def _fill_trailer_tab(tab: Any, block: str, field_name: str, value: Any) -> bool:
    """Заполняет поле тягача или полуприцепа (у вкладки два блока сразу)."""
    tractor: Dict[str, Any] = {}
    trailer: Dict[str, Any] = {}
    if block == "tractor":
        tractor[field_name] = value
    else:
        trailer[field_name] = value
    return _call(tab, "fill_data", tractor, trailer) is not _MISSING


def _fill_field(context: AgentContext, field: str = "", value: Any = "") -> Dict[str, Any]:
    """
    Заполняет ОДНО поле в открытой форме (опасное действие).

    Вызывается агентом только после подтверждения оператором: диалог
    показывает панель (ui/agent_widget.py).
    """
    window, error = _current_window_or_error(context)
    if error:
        return error

    name = str(field or "").strip()
    if not name:
        return _error("не указано имя поля")

    report = fill_fields(window, {name: value})
    if report["filled"]:
        return _ok(
            {"field": name, "value": _short(value, 120)},
            message="поле заполнено",
        )
    return _error(
        f"поле «{name}» заполнить не удалось",
        details=report["failed"],
    )


