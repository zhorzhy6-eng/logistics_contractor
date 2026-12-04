#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Спецификация реестра инструментов Максимилиана (build_registry).

Вынесено из services/agent/tools/registry.py (шаг «разбиение огромных
файлов», 04.12.2026): registry.py остался точкой входа, а состав реестра
разложен по разделам — по одной функции на раздел.

Порядок разделов и имена инструментов — часть контракта: по ним строятся
промпт агента, панель настроек и тесты.
"""

import logging
from typing import Any, Optional

from services.agent.tools.registry import (
    AgentContext,
    Tool,
    ToolRegistry,
    _QUERY_PROPERTY,
    _json_schema,
)
from services.agent.tools.registry_search import (
    _list_expiring_contracts,
    _search_anything,
    _search_carrier,
    _search_contract,
    _search_customer,
    _search_driver,
    _search_vehicle,
)
from services.agent.tools.registry_form import (
    _fill_field,
    _get_current_form,
    _get_schema,
    _validate_current_form,
)
from services.agent.tools.registry_fill import (
    _fill_entity_fields,
    _fill_from_entity,
    _parse_and_fill,
)
from services.agent.tools.registry_support import (
    _apply_recognized_fields,
    _diagnose,
    _explain_field,
    _get_help,
    _recognize_document,
)

logger = logging.getLogger("core.agent.tools")



def _register_search_tools(registry: ToolRegistry, ctx: AgentContext) -> None:
    """Раздел реестра инструментов (порядок — часть контракта)."""
    # ── B.1. Поиск ──
    registry.register(Tool(
        name="search_anything",
        description=(
            "Найти что угодно по одному слову или фразе: ищет СРАЗУ во всех "
            "справочниках (перевозчики, заказчики, водители, транспорт, "
            "договоры) и возвращает то, что нашлось, с указанием вида записи. "
            "ЭТО ГЛАВНЫЙ ИНСТРУМЕНТ ПОИСКА: если непонятно, кто это — "
            "человек или организация, — начинай с него. "
            "Понимает опечатки, падежи, дефисы и отсутствие «ООО»/«ИП»: "
            "«Фасстранс» находит «ООО «ФассТранс»»."
        ),
        parameters=_json_schema(
            {"query": _QUERY_PROPERTY}, required=["query"]
        ),
        function=_search_anything,
        summary="Поиск по всем справочникам сразу",
    ))
    registry.register(Tool(
        name="search_driver",
        description=(
            "Найти водителя в справочнике по ФИО, телефону или паспорту. "
            "Возвращает краткие данные водителя; найденную запись потом "
            "можно подтянуть в форму."
        ),
        parameters=_json_schema(
            {"query": _QUERY_PROPERTY}, required=["query"]
        ),
        function=_search_driver,
        summary="Поиск водителя в справочнике",
    ))
    registry.register(Tool(
        name="search_carrier",
        description=(
            "Найти перевозчика по названию, ИНН или ОГРН. "
            "Возвращает краткие реквизиты организации."
        ),
        parameters=_json_schema(
            {"query": _QUERY_PROPERTY}, required=["query"]
        ),
        function=_search_carrier,
        summary="Поиск перевозчика в справочнике",
    ))
    registry.register(Tool(
        name="search_customer",
        description=(
            "Найти заказчика по названию, ИНН или ФИО руководителя."
        ),
        parameters=_json_schema(
            {"query": _QUERY_PROPERTY}, required=["query"]
        ),
        function=_search_customer,
        summary="Поиск заказчика в справочнике",
    ))
    registry.register(Tool(
        name="search_vehicle",
        description=(
            "Найти транспорт по VIN, госномеру или марке. Ищет и в машинах "
            "договоров, и в тягачах/прицепах водителей."
        ),
        parameters=_json_schema(
            {"query": _QUERY_PROPERTY}, required=["query"]
        ),
        function=_search_vehicle,
        summary="Поиск транспорта",
    ))
    registry.register(Tool(
        name="search_contract",
        description=(
            "Найти договор по номеру, дате, маршруту, водителю или стороне. "
            "Запрос обязателен: без него договоры не показываются."
        ),
        parameters=_json_schema({"query": {
            "type": "string",
            "description": "номер, дата, маршрут или название стороны; можно пусто",
        }}),
        function=_search_contract,
        summary="Поиск договора",
    ))
    registry.register(Tool(
        name="list_expiring_contracts",
        description=(
            "Показать договоры, срок которых истекает в ближайшие N дней. "
            "Уже истёкшие договоры не возвращаются."
        ),
        parameters=_json_schema({"days": {
            "type": "integer",
            "description": "горизонт в днях, например 30",
            "minimum": 0,
        }}, required=["days"]),
        function=_list_expiring_contracts,
        summary="Договоры с истекающим сроком",
    ))



def _register_form_read_tools(registry: ToolRegistry, ctx: AgentContext) -> None:
    """Раздел реестра инструментов (порядок — часть контракта)."""
    # ── B.2. Чтение формы ──
    def get_current_form(section: str = "", **_):
        return _get_current_form(ctx, section=section)

    def get_schema(contract_type: str = "", **_):
        return _get_schema(contract_type=contract_type, window=ctx.current_window())

    def validate_current_form(**_):
        return _validate_current_form(ctx)

    registry.register(Tool(
        name="get_current_form",
        description=(
            "Показать текущие значения полей открытой формы. Можно указать "
            "раздел: водитель, перевозчик, заказчик, договор, машины."
        ),
        parameters=_json_schema({"section": {
            "type": "string",
            "description": "раздел формы; пусто — все разделы",
        }}),
        function=get_current_form,
        summary="Чтение открытой формы",
    ))
    registry.register(Tool(
        name="get_schema",
        description=(
            "Показать схему полей: какие разделы и поля есть у типа договора "
            "и в открытой форме."
        ),
        parameters=_json_schema({"contract_type": {
            "type": "string",
            "description": "ключ типа договора (например perevozka); "
                           "доступные ключи перечисляет get_schema",
        }}),
        function=get_schema,
        summary="Схема полей типа договора",
    ))
    registry.register(Tool(
        name="validate_current_form",
        description=(
            "Проверить открытую форму: ошибки, из-за которых договор не "
            "создастся, и замечания."
        ),
        parameters=_json_schema({}),
        function=validate_current_form,
        summary="Проверка открытой формы",
    ))



def _register_form_fill_tools(registry: ToolRegistry, ctx: AgentContext) -> None:
    """Раздел реестра инструментов (порядок — часть контракта)."""
    # ── B.3. Заполнение формы (подтверждение обязательно) ──
    def fill_field(field: str = "", value: Any = ""):
        return _fill_field(ctx, field=field, value=value)

    def fill_from_entity(entity_type: str = "", entity_id: int = 0):
        return _fill_from_entity(ctx, entity_type=entity_type, entity_id=entity_id)

    def fill_entity_fields(fields: Any = None, tractor: Any = None,
                           trailer: Any = None):
        return _fill_entity_fields(ctx, fields=fields, tractor=tractor,
                                   trailer=trailer)

    def parse_and_fill(text: str = "", use_dadata: bool = True,
                       items: Any = None, vehicles: Any = None):
        return _parse_and_fill(ctx, text=text, items=items, vehicles=vehicles,
                               use_dadata=use_dadata)

    registry.register(Tool(
        name="fill_field",
        description=(
            "Заполнить ОДНО поле открытой формы. Имя поля — как в форме "
            "(можно с разделом: driver_tab.full_name). Требует подтверждения "
            "оператора."
        ),
        parameters=_json_schema({
            "field": {"type": "string", "description": "имя поля формы"},
            "value": {"type": "string", "description": "значение поля"},
        }, required=["field", "value"]),
        function=fill_field,
        requires_confirmation=True,
        summary="Заполнить поле формы",
        hide_value_args=("value",),
    ))
    registry.register(Tool(
        name="fill_from_entity",
        description=(
            "Подтянуть запись из базы (водитель, перевозчик, заказчик, ТС) и "
            "получить набор данных для формы. Форму НЕ меняет: сначала "
            "показывает набор оператору. Затем набор записывается в форму "
            "отдельным шагом."
        ),
        parameters=_json_schema({
            "entity_type": {
                "type": "string",
                "enum": ["driver", "carrier", "customer", "vehicle"],
                "description": "что подтягиваем",
            },
            "entity_id": {
                "type": "integer",
                "description": "номер записи из результата поиска",
            },
        }, required=["entity_type", "entity_id"]),
        function=fill_from_entity,
        summary="Подтянуть запись из базы в форму",
    ))
    registry.register(Tool(
        name="fill_entity_fields",
        description=(
            "Заполнить форму данными, которые вернул fill_from_entity. "
            "Блоки tractor и trailer (тягач и полуприцеп водителя) "
            "передаются отдельными аргументами. Требует подтверждения "
            "оператора."
        ),
        parameters=_json_schema({
            "fields": {
                "type": "object",
                "description": "объект «поле: значение» (можно с разделом)",
            },
            "tractor": {
                "type": "object",
                "description": "поля тягача из fill_from_entity (если есть)",
            },
            "trailer": {
                "type": "object",
                "description": "поля полуприцепа из fill_from_entity (если есть)",
            },
        }, required=["fields"]),
        function=fill_entity_fields,
        requires_confirmation=True,
        summary="Заполнить поля формы данными из базы",
        hide_value_args=("fields", "tractor", "trailer"),
    ))
    registry.register(Tool(
        name="parse_and_fill",
        description=(
            "Разобрать ТЕКСТ оператора с данными рейса и заполнить форму. "
            "Это ГЛАВНЫЙ инструмент, когда оператор присылает данные "
            "списком: вины, адреса погрузки и выгрузки, перевозчик, "
            "заказчик, сумма, НДС, дата, номер, маршрут, срок оплаты. "
            "Понимает и текст с подписями («Вины:», «Загрузка:», «Сумма:»), "
            "и текст без них (VIN, адреса, даты и суммы узнаются по виду), "
            "и вставку из Excel. Перевозчика и заказчика ищет в базе сам. "
            "Перед записью оператор видит превью «поле → значение → куда» и "
            "может поправить значения. НЕ спрашивай, что делать с текстом: "
            "разбери и покажи превью."
        ),
        parameters=_json_schema({
            "text": {
                "type": "string",
                "description": "текст оператора целиком, как он его прислал",
            },
            "use_dadata": {
                "type": "boolean",
                "description": "приводить адреса к стандартному виду (DaData)",
            },
        }, required=["text"]),
        function=parse_and_fill,
        requires_confirmation=True,
        summary="Разобрать текст и заполнить форму",
        hide_value_args=("text",),
    ))



def _register_document_tools(registry: ToolRegistry, ctx: AgentContext) -> None:
    """Раздел реестра инструментов (порядок — часть контракта)."""
    # ── B.4. Документы ──
    def recognize_document(file_path: str = ""):
        return _recognize_document(file_path=file_path)

    def apply_recognized_fields(fields: Any = None, sections: Any = None):
        return _apply_recognized_fields(ctx, fields=fields, sections=sections)

    registry.register(Tool(
        name="recognize_document",
        description=(
            "Распознать документ по пути к файлу (PDF, DOCX, скан, фото) и "
            "показать найденные поля. Форму не меняет."
        ),
        parameters=_json_schema({"file_path": {
            "type": "string",
            "description": "полный путь к файлу на диске",
        }}, required=["file_path"]),
        function=recognize_document,
        summary="Распознать документ",
    ))
    registry.register(Tool(
        name="apply_recognized_fields",
        description=(
            "Перенести распознанные поля в открытую форму. Требует "
            "подтверждения оператора."
        ),
        parameters=_json_schema({
            "fields": {
                "type": "object",
                "description": "объект «поле: значение» (можно с разделом)",
            },
            "sections": {
                "type": "object",
                "description": "раздел → {поле: значение} (ответ recognize_document)",
            },
        }),
        function=apply_recognized_fields,
        requires_confirmation=True,
        summary="Перенести распознанные поля в форму",
        hide_value_args=("fields", "sections"),
    ))



def _register_reference_tools(registry: ToolRegistry, ctx: AgentContext) -> None:
    """Раздел реестра инструментов (порядок — часть контракта)."""
    # ── B.5. Справочные ──
    def explain_field(field: str = "", contract_type: str = ""):
        return _explain_field(field=field, contract_type=contract_type)

    def get_help(topic: str = ""):
        return _get_help(topic=topic)

    def diagnose(checks: Any = None, live_network: bool = False):
        return _diagnose(context=ctx, checks=checks,
                         live_network=live_network)

    registry.register(Tool(
        name="explain_field",
        description=(
            "Объяснить, что значит поле формы и как его заполнять. "
            "Работает и без открытой формы."
        ),
        parameters=_json_schema({"field": {
            "type": "string",
            "description": "имя поля (inn, passport_series, route…) или его "
                           "русское название",
        }}, required=["field"]),
        function=explain_field,
        summary="Объяснение поля",
    ))
    registry.register(Tool(
        name="get_help",
        description=(
            "Общая справка по программе: типы договоров, распознавание, "
            "база, настройки, сам Максимилиан."
        ),
        parameters=_json_schema({"topic": {
            "type": "string",
            "description": "тема справки; пусто — общий обзор",
        }}),
        function=get_help,
        summary="Справка по программе",
    ))
    registry.register(Tool(
        name="diagnose",
        description=(
            "Проверить состояние программы: база, настройки, логи, "
            "доступность GigaChat и DaData, память, место на диске, версия. "
            "ТОЛЬКО ЧТЕНИЕ: ничего не меняет и не «чинит». Вызывай, когда "
            "оператор говорит «сломалось», «не работает», «ошибка», "
            "«тормозит», «не отправляется». Вернётся КОРОТКИЙ итог (сколько "
            "проверок и какие проблемы) — полный отчёт оператор видит в "
            "диалоге диагностики, который открывается сам. Подробности "
            "отчёта у тебя НЕ спрашивай и не выдумывай: скажи, что нашёл, "
            "коротко, и предложи отправить отчёт разработчику."
        ),
        parameters=_json_schema({
            "checks": {
                "type": "array",
                "items": {"type": "string"},
                "description": "какие проверки выполнить; пусто — все",
            },
            "live_network": {
                "type": "boolean",
                "description": "проверять ли GigaChat и DaData запросом в сеть",
            },
        }),
        function=diagnose,
        summary="Самодиагностика программы",
    ))



def _register_context_tools(registry: ToolRegistry, ctx: AgentContext) -> None:
    """Раздел реестра инструментов (порядок — часть контракта)."""
    # ── 1. Контекст: что открыто и что делал оператор (Часть 1) ──
    # Все пять — только чтение. Реализация в services/agent/tools/context.py:
    # они смотрят в интерфейс, а не в базу, и это другая ответственность.
    #
    # Функции объявлены обычными def, а не lambda: в проекте lambda
    # запрещены в связях сигналов (цикл ссылок Python ↔ Qt), и хотя здесь
    # связи нет, единое правило читать проще, чем исключение из него.
    from services.agent.tools.context import (  # локальный импорт: без цикла модулей
        get_current_window as context_window,
        get_form_state as context_form_state,
        get_open_tabs as context_open_tabs,
        get_recent_actions as context_recent_actions,
        get_selected_row as context_selected_row,
    )

    def get_open_tabs(**_):
        """Список открытых окон и вкладок."""
        return context_open_tabs(ctx)

    def get_current_window(**_):
        """Текущее окно и активная вкладка."""
        return context_window(ctx)

    def get_form_state(section: str = "", only_empty: bool = False, **_):
        """Поля открытой формы: значения и пустые поля."""
        return context_form_state(ctx, section=section, only_empty=only_empty)

    def get_selected_row(**_):
        """Выбранная строка таблицы открытой формы."""
        return context_selected_row(ctx)

    def get_recent_actions(minutes: int = 5, **_):
        """Последние действия оператора (нажатия кнопок)."""
        return context_recent_actions(ctx, minutes=minutes)

    registry.register(Tool(
        name="get_open_tabs",
        description=(
            "Показать, какие окна и вкладки открыты сейчас и какая вкладка "
            "активна. Нужно, когда оператор говорит «тут», «в этой вкладке»."
        ),
        parameters=_json_schema({}),
        function=get_open_tabs,
        summary="Список открытых вкладок",
    ))
    registry.register(Tool(
        name="get_current_window",
        description=(
            "Какое окно открыто: тип договора, активная вкладка и ЗНАЧЕНИЕ "
            "ключевого поля этой вкладки (current_subject) — название "
            "перевозчика, ФИО водителя и так далее. На вопрос «какой "
            "перевозчик открыт» отвечай значением current_subject, а не "
            "названием вкладки; пусто — значит поле не заполнено."
        ),
        parameters=_json_schema({}),
        function=get_current_window,
        summary="Текущее окно",
    ))
    registry.register(Tool(
        name="get_form_state",
        description=(
            "Состояние полей открытой формы: значения И пустые поля. "
            "Отличие от get_current_form — видно, чего НЕ заполнено. "
            "only_empty = true возвращает ТОЛЬКО пустые поля с их числом: "
            "это и есть ответ на «заполни 10 полей» — посчитай пустые и "
            "предложи конкретные, а не спрашивай «какие поля?». "
            "Раздел: перевозчик, водитель, заказчик, договор, машины."
        ),
        parameters=_json_schema({
            "section": {
                "type": "string",
                "description": "раздел формы; пусто — все разделы",
            },
            "only_empty": {
                "type": "boolean",
                "description": "True — вернуть только незаполненные поля",
            },
        }),
        function=get_form_state,
        summary="Поля и пустые поля открытой формы",
    ))
    registry.register(Tool(
        name="get_selected_row",
        description=(
            "Что выбрано в таблице открытой формы (перевозимые ТС, адреса). "
            "Только чтение: выделение не меняется."
        ),
        parameters=_json_schema({}),
        function=get_selected_row,
        summary="Выбранная строка таблицы",
    ))
    registry.register(Tool(
        name="get_recent_actions",
        description=(
            "Что оператор делал последние минуты: нажатия кнопок с указанием "
            "окна. Значения из полей формы в журнал не попадают."
        ),
        parameters=_json_schema({"minutes": {
            "type": "integer",
            "description": "за сколько минут смотреть, по умолчанию 5",
            "minimum": 1,
            "maximum": 60,
        }}),
        function=get_recent_actions,
        summary="Последние действия оператора",
    ))



def _register_dadata_tools(registry: ToolRegistry, ctx: AgentContext) -> None:
    """Раздел реестра инструментов (порядок — часть контракта)."""
    # ── 2. DaData: реквизиты, поиск по названию, адрес, сверка (Часть 2) ──
    # Наружу уходят только публичные данные (ЕГРЮЛ): ИНН, ОГРН, название,
    # адрес. Проверка ИНН внутри инструментов не даёт отправить в DaData
    # ничего другого — ФИО и паспорта водителей сюда попасть не могут.
    # Ответы кэшируются на час: см. services/agent/tools/dadata.py.
    from services.agent.tools.dadata import (  # локальный импорт: без цикла модулей
        check_address_dadata as dadata_address,
        check_inn_dadata as dadata_inn,
        compare_with_dadata as dadata_compare,
        search_company_dadata as dadata_search,
    )

    def check_inn_dadata(inn: str = "", **_):
        """Реквизиты организации по ИНН (ЕГРЮЛ)."""
        return dadata_inn(inn=inn)

    def search_company_dadata(query: str = "", limit: int = 5, **_):
        """Поиск организации по названию в ЕГРЮЛ."""
        return dadata_search(query=query, limit=limit)

    def check_address_dadata(address: str = "", **_):
        """Стандартный вид адреса по данным DaData."""
        return dadata_address(address=address)

    def compare_with_dadata(entity_type: str = "carrier", entity_id: int = 0,
                            query: str = "", **_):
        """Сверка записи базы с ЕГРЮЛ (по ID или по названию)."""
        return dadata_compare(entity_type=entity_type, entity_id=entity_id,
                              query=query)

    registry.register(Tool(
        name="check_inn_dadata",
        description=(
            "Проверить организацию по ИНН в ЕГРЮЛ (через DaData): "
            "наименование, ОГРН, КПП, юридический адрес, руководитель, "
            "статус (действует или ликвидирована). Только публичные данные."
        ),
        parameters=_json_schema({"inn": {
            "type": "string",
            "description": "ИНН организации: 10 цифр (12 у ИП)",
        }}, required=["inn"]),
        function=check_inn_dadata,
        summary="Проверка ИНН в DaData",
    ))
    registry.register(Tool(
        name="search_company_dadata",
        description=(
            "Найти организацию по НАЗВАНИЮ среди всех действующих юрлиц "
            "России (ЕГРЮЛ, через DaData). Нужно, когда перевозчика ещё нет "
            "в справочнике, а реквизиты нужны."
        ),
        parameters=_json_schema({
            "query": {
                "type": "string",
                "description": "название организации, можно неполное",
            },
            "limit": {
                "type": "integer",
                "description": "сколько вариантов вернуть (1..10)",
                "minimum": 1,
                "maximum": 10,
            },
        }, required=["query"]),
        function=search_company_dadata,
        summary="Поиск организации в ЕГРЮЛ по названию",
    ))
    registry.register(Tool(
        name="check_address_dadata",
        description=(
            "Привести адрес к стандартному виду (ФИАС) через DaData: "
            "«г москва ул тестовая д 1» → «г Москва». Показывает, что "
            "распознано точно, а что приблизительно."
        ),
        parameters=_json_schema({"address": {
            "type": "string",
            "description": "адрес как его ввёл оператор",
        }}, required=["address"]),
        function=check_address_dadata,
        summary="Стандартизация адреса в DaData",
    ))
    registry.register(Tool(
        name="compare_with_dadata",
        description=(
            "Сверить запись базы (перевозчика или заказчика) с данными "
            "ЕГРЮЛ: какие поля расходятся и что там на самом деле. "
            "Запись указывается ЛИБО entity_id (номер из результата поиска), "
            "ЛИБО query (название) — второе удобнее, когда ID неизвестен. "
            "ID у оператора НЕ спрашивай: «сверь Ромашку с ЕГРЮЛ» — это "
            "вызов с query='Ромашка', запись инструмент найдёт сам. "
            "Только чтение — ничего не исправляет."
        ),
        parameters=_json_schema({
            "entity_type": {
                "type": "string",
                "enum": ["carrier", "customer"],
                "description": "кого сверяем",
            },
            "entity_id": {
                "type": "integer",
                "description": "номер записи из результата поиска (если известен)",
            },
            "query": {
                "type": "string",
                "description": "название организации для поиска в базе "
                               "(если ID неизвестен)",
            },
        }, required=["entity_type"]),
        function=compare_with_dadata,
        summary="Сверка записи базы с ЕГРЮЛ",
    ))



def _register_analytics_tools(registry: ToolRegistry, ctx: AgentContext) -> None:
    """Раздел реестра инструментов (порядок — часть контракта)."""
    # ── 3. Аналитика: сводки, сравнения, топы, качество данных (Часть 3) ──
    # Пять инструментов этой части считают ЧИСЛА, а не ищут записи: SQL
    # живёт в db/crud/analytics.py (правило проекта), разбор русских
    # названий полей и операций — в services/agent/tools/analytics.py.
    # Описания инструментов берутся из analytics_tools.tool_specs(): один
    # источник и для реестра, и для тестов.
    from services.agent.tools import analytics as analytics_tools  # локальный импорт: без цикла модулей

    def aggregate_contracts(counterparty: str = "", period: str = "",
                            field: str = "amount", operation: str = "sum",
                            entity_type: str = "contracts", **_):
        """Сводка по числу: сумма, среднее, максимум, минимум, количество."""
        return analytics_tools.aggregate_contracts(
            counterparty=counterparty, period=period, field=field,
            operation=operation, entity_type=entity_type,
        )

    def compare_periods(period1: str = "", period2: str = "",
                        group_by: str = "", field: str = "amount",
                        operation: str = "sum", counterparty: str = "",
                        entity_type: str = "contracts", **_):
        """Сравнение двух периодов между собой."""
        return analytics_tools.compare_periods(
            period1, period2, group_by=group_by, entity_type=entity_type,
            field=field, operation=operation, counterparty=counterparty,
        )

    def top_contractors(period: str = "", field: str = "amount",
                        operation: str = "sum", limit: int = 5,
                        group_by: str = "", entity_type: str = "contracts",
                        counterparty: str = "", **_):
        """Топ-N по сумме (по умолчанию — перевозчики за период)."""
        return analytics_tools.top_contractors(
            period, field=field, operation=operation, limit=limit,
            group_by=group_by, entity_type=entity_type,
            counterparty=counterparty,
        )

    def count_records(entity_type: str = "drivers", filters: Any = None,
                      period: str = "", counterparty: str = "", **_):
        """Сколько записей подходит под условия."""
        return analytics_tools.count_records(
            entity_type, filters, period=period, counterparty=counterparty,
        )

    def check_data_quality(entity_type: str = "drivers",
                           required_fields: Any = None, **_):
        """Что не заполнено и где дубликаты."""
        return analytics_tools.check_data_quality(
            entity_type, required_fields=required_fields,
        )

    _ANALYTICS_FUNCTIONS = {
        "aggregate_contracts": aggregate_contracts,
        "compare_periods": compare_periods,
        "top_contractors": top_contractors,
        "count_records": count_records,
        "check_data_quality": check_data_quality,
    }

    for spec in analytics_tools.tool_specs():
        registry.register(Tool(
            name=spec["name"],
            description=spec["description"],
            parameters=spec["parameters"],
            function=_ANALYTICS_FUNCTIONS[spec["name"]],
            summary=spec["summary"],
        ))



def _register_proactivity_tools(registry: ToolRegistry, ctx: AgentContext) -> None:
    """Раздел реестра инструментов (порядок — часть контракта)."""
    # ── 4. Проактивность: что дальше (Часть 4) ──
    # Тоже только чтение: подсказка — предложение, а не действие. Логика
    # «что обязательно и что дальше» живёт в services/agent/tools/proactivity.py,
    # сроки берутся из db/crud/*.
    from services.agent.tools import proactivity_tools  # локальный импорт: без цикла

    def suggest_next_field(**_):
        return proactivity_tools.suggest_next_field(ctx)

    def check_required(section: str = "", **_):
        return proactivity_tools.check_required(ctx, section=section)

    def warn_expiring(days: int = 30, entity_type: str = "all", **_):
        return proactivity_tools.warn_expiring(days=days, entity_type=entity_type)

    def suggest_from_history(**_):
        return proactivity_tools.suggest_from_history(ctx)

    registry.register(Tool(
        name="suggest_next_field",
        description=(
            "Что логично заполнить в открытой форме дальше. Смотри сюда, "
            "когда оператор спрашивает «что дальше?», «чего не хватает?», "
            "«чем продолжить?» — или когда сам видишь, что форма заполнена "
            "наполовину."
        ),
        parameters=_json_schema({}),
        function=suggest_next_field,
        summary="Подсказать следующее поле",
    ))
    registry.register(Tool(
        name="check_required",
        description=(
            "Какие ОБЯЗАТЕЛЬНЫЕ поля открытой формы пусты. Отличие от "
            "проверки формы: здесь только обязательные поля, списком, с "
            "указанием раздела. Можно ограничить одним разделом."
        ),
        parameters=_json_schema({"section": {
            "type": "string",
            "description": "раздел формы; пусто — все разделы",
        }}),
        function=check_required,
        summary="Проверить обязательные поля",
    ))
    registry.register(Tool(
        name="warn_expiring",
        description=(
            "Что истекает в ближайшие дни: водительские удостоверения и "
            "договоры. Например, «что скоро закончится», «у кого ВУ "
            "заканчивается», «какие договоры заканчиваются в этом месяце»."
        ),
        parameters=_json_schema({
            "days": {
                "type": "integer",
                "description": "горизонт в днях (по умолчанию 30)",
                "minimum": 0,
                "maximum": 365,
            },
            "entity_type": {
                "type": "string",
                "enum": ["all", "drivers", "contracts"],
                "description": "что проверять",
            },
        }),
        function=warn_expiring,
        summary="Предупредить об истекающих сроках",
    ))
    registry.register(Tool(
        name="suggest_from_history",
        description=(
            "Что оператор обычно делает в этом месте формы: подсказка по "
            "последним действиям и привычкам. Нужна на вопрос «что обычно "
            "тут делают дальше?» и для подсказок без вопроса."
        ),
        parameters=_json_schema({}),
        function=suggest_from_history,
        summary="Подсказать по истории действий",
    ))



def _register_legal_tools(registry: ToolRegistry, ctx: AgentContext) -> None:
    """Раздел реестра инструментов (порядок — часть контракта)."""
    # ── 5. Правовая база: нормы со ссылкой на источник (Часть 3) ──
    # Логика живёт в services/agent/tools/legal.py: там RAG, портал
    # опубликования и правило «источник обязателен». Здесь — только
    # регистрация, как у инструментов DaData.
    from services.agent.tools import legal as legal_tools  # локальный импорт: без цикла модулей

    def search_legal(query: str = "", top_k: int = 0, **_):
        """Поиск нормы в правовой базе (RAG) с указанием источника."""
        return legal_tools.search_legal(query=query, top_k=top_k)

    def download_legal(query: str = "", force: bool = False, **_):
        """Скачать акт с pravo.gov.ru, добавить в базу и проиндексировать."""
        return legal_tools.download_legal(query=query, force=force)

    registry.register(Tool(
        name="search_legal",
        description=(
            "Найти норму права в правовой базе программы: ГК РФ, УАТ, "
            "Правила перевозок грузов, приказы Минтранса и другие "
            "скачанные акты. Возвращает фрагменты норм С УКАЗАНИЕМ "
            "ИСТОЧНИКА (акт, статья, ссылка на pravo.gov.ru). Вызывай на "
            "любой юридический вопрос: ответственность за просрочку, "
            "что такое договор перевозки, какие документы нужны, штрафы, "
            "сроки. Цитируй норму ТОЧНО и указывай источник. Нормы НЕ "
            "выдумывай: если в ответе пусто — скажи оператору «в базе "
            "нет»."
        ),
        parameters=_json_schema({
            "query": {
                "type": "string",
                "description": "юридический вопрос словами оператора",
            },
            "top_k": {
                "type": "integer",
                "description": "сколько фрагментов вернуть (по умолчанию 5)",
                "minimum": 1,
                "maximum": 10,
            },
        }, required=["query"]),
        function=search_legal,
        summary="Поиск нормы в правовой базе",
    ))
    registry.register(Tool(
        name="download_legal",
        description=(
            "Скачать правовой акт с pravo.gov.ru и добавить его в правовую "
            "базу: поиск на портале, скачивание, разбиение на фрагменты и "
            "индексация. Вызывай, когда оператор просит «скачай закон», "
            "«добавь в базу ФЗ-259», «нужен устав автомобильного "
            "транспорта». Если акт уже в базе, инструмент НЕ перекачивает "
            "его, а спрашивает «Обновить?» — тогда спроси оператора и "
            "вызови ещё раз с force=true."
        ),
        parameters=_json_schema({
            "query": {
                "type": "string",
                "description": "название или номер акта («ФЗ-259», «Правила "
                               "перевозок грузов», «Устав автомобильного "
                               "транспорта»)",
            },
            "force": {
                "type": "boolean",
                "description": "перекачать, даже если документ уже в базе",
            },
        }, required=["query"]),
        function=download_legal,
        summary="Скачать правовой акт в базу",
    ))

    # ── 5.1. Юридическая проверка формы (уровень 1 юридической помощи) ──
    # Логика живёт в services/agent/tools/legal_check.py: чтение формы и
    # каталог правил (core/legal_rules.py). Форма НЕ меняется — только
    # чтение, поэтому подтверждение оператора не требуется.
    from services.agent.tools import legal_check as legal_check_tools

    def check_contract_legal(contract_type: str = "", **_):
        """Проверка открытой формы по каталогу юридических правил."""
        return legal_check_tools.check_contract_legal(
            contract_type=contract_type,
            window=ctx.current_window(),
        )

    registry.register(Tool(
        name="check_contract_legal",
        description=(
            "Проверить открытую форму на соответствие юридическим нормам: "
            "ставка НДС, срок оплаты, маршрут, водительское удостоверение. "
            "Возвращает список нарушений С УКАЗАНИЕМ ИСТОЧНИКА (акт, "
            "статья) и цитатой нормы. Форму НЕ меняет — только читает. "
            "Вызывай на вопрос «проверь форму», «всё ли верно в договоре», "
            "«нет ли нарушений». Замечания пересказывай оператору с "
            "источником; ничего не правь без его просьбы."
        ),
        parameters=_json_schema({
            "contract_type": {
                "type": "string",
                "description": "ключ типа договора (perevozka, arenda_ts, "
                               "formika, logistiks_rus, hav); пусто — у "
                               "открытого окна",
            },
        }),
        function=check_contract_legal,
        summary="Юридическая проверка формы",
    ))

    # ── 5.2. Объяснение последствий и юридический советник ──
    # Оба инструмента — RAG + один запрос к модели; тексты промптов лежат
    # в services/agent/core/prompts/legal_*.txt. Источник обязателен: без
    # него ответ не считается юридическим (см. legal.py).
    def explain_consequences(scenario: str = "", contract_type: str = "", **_):
        """Объясняет последствия ситуации по нормам правовой базы."""
        return legal_tools.explain_consequences(
            scenario=scenario, contract_type=contract_type or ctx.contract_type,
        )

    def legal_advice(question: str = "", contract_type: str = "", **_):
        """Отвечает на юридический вопрос по нормам правовой базы."""
        return legal_tools.legal_advice(
            question=question, contract_type=contract_type or ctx.contract_type,
        )

    registry.register(Tool(
        name="explain_consequences",
        description=(
            "Объяснить ПОСЛЕДСТВИЯ ситуации по нормам права: какая норма "
            "относится к делу, чем это грозит и что делать. Ищет нормы в "
            "правовой базе и отвечает с цитатой и источником. Вызывай на "
            "«что будет, если…», «чем грозит…», «какие последствия…». "
            "Если нормы в базе нет — так и скажет: «в базе нет». Ответ не "
            "выдумывай и не дополняй своими словами."
        ),
        parameters=_json_schema({
            "scenario": {
                "type": "string",
                "description": "ситуация словами оператора: «срок оплаты "
                               "45 дней, заказчик задерживает платёж»",
            },
            "contract_type": {
                "type": "string",
                "description": "ключ типа договора; пусто — у открытого окна",
            },
        }, required=["scenario"]),
        function=explain_consequences,
        summary="Объяснить последствия ситуации",
    ))
    registry.register(Tool(
        name="legal_advice",
        description=(
            "Юридический совет по вопросу оператора: норма с дословной "
            "цитатой, источник, применимость к договору. Отвечает ТОЛЬКО "
            "по нормам правовой базы; если нормы нет — «в базе нет». На "
            "сложные вопросы (суд, спор, деньги) в конце — «Проверьте с "
            "юристом.». Вызывай на «можно ли…», «вправе ли…», «как "
            "правильно по закону…»."
        ),
        parameters=_json_schema({
            "question": {
                "type": "string",
                "description": "юридический вопрос словами оператора",
            },
            "contract_type": {
                "type": "string",
                "description": "ключ типа договора; пусто — у открытого окна",
            },
        }, required=["question"]),
        function=legal_advice,
        summary="Юридический совет по норме",
    ))

    # ── 5.3. Сравнение с типовым договором ──
    # Типовые значения — практика проекта (data/knowledge/legal/templates),
    # а не норма права; в ответе это сказано прямо (см. legal_compare.py).
    from services.agent.tools import legal_compare as legal_compare_tools

    def compare_with_typical(contract_type: str = "", **_):
        """Сравнение открытой формы с типовым договором проекта."""
        return legal_compare_tools.compare_with_typical(
            contract_type=contract_type or ctx.contract_type,
            window=ctx.current_window(),
        )

    registry.register(Tool(
        name="compare_with_typical",
        description=(
            "Сравнить открытую форму с ТИПОВЫМ договором проекта: срок "
            "оплаты, ставка НДС, обязательные поля. Показывает расхождения "
            "и прямо говорит, что типовой договор — практика, а не норма "
            "права. Форму НЕ меняет. Вызывай на «сравни с типовым», «как "
            "обычно у нас», «что отличается от бланка»."
        ),
        parameters=_json_schema({
            "contract_type": {
                "type": "string",
                "description": "ключ типа договора; пусто — у открытого окна",
            },
        }),
        function=compare_with_typical,
        summary="Сравнение с типовым договором",
    ))

    # ── 7. Шаблоны: анализ и предложение правки (ТОЛЬКО ЧТЕНИЕ) ──
    # Применение правки сюда НЕ выведено намеренно: агент не имеет права
    # менять шаблон. Правка идёт через диалог подтверждения с diff
    # (ui/template_diff_dialog.py), где каждое изменение видит оператор.
    from services.agent.tools import template_analyzer as template_analyzer_tools
    from services.agent.tools import template_editor as template_editor_tools

    def analyze_template(template_path: str = "", **_):
        """Анализ шаблона: плейсхолдеры, блоки, предупреждения."""
        path = template_analyzer_tools.resolve_template_path(template_path)
        return template_analyzer_tools.analyze_template(path)

    def propose_template_fix(template_path: str = "", issue: str = "",
                             old: str = "", new: str = "", **_):
        """Предложение правки шаблона (файл НЕ меняется)."""
        path = template_analyzer_tools.resolve_template_path(template_path)
        return template_editor_tools.propose_template_fix(
            path, issue, old=old or None, new=new or None,
        )

    registry.register(Tool(
        name="analyze_template",
        description=(
            "Проанализировать шаблон договора (.docx/.xlsx): сколько в нём "
            "плейсхолдеров и какие, парные ли условные блоки, сколько "
            "таблиц и стилей, есть ли устаревший текст (например «НДС "
            "20%»). Шаблон НЕ меняется. Вызывай на «проверь шаблон», "
            "«что с шаблоном», «какие поля в шаблоне»."
        ),
        parameters=_json_schema({
            "template_path": {
                "type": "string",
                "description": "путь к шаблону или его имя "
                               "(например shablon_ooo.docx)",
            },
        }, required=["template_path"]),
        function=analyze_template,
        summary="Анализ шаблона",
    ))
    registry.register(Tool(
        name="propose_template_fix",
        description=(
            "Предложить правку шаблона (например «НДС 20%» → «НДС 22%») "
            "и показать, что изменится. Шаблон НЕ меняется: правку "
            "применяет оператор через диалог подтверждения. Абзацы с "
            "плейсхолдерами помечены safe=false — их не трогаем."
        ),
        parameters=_json_schema({
            "template_path": {"type": "string",
                              "description": "путь к шаблону или его имя"},
            "issue": {"type": "string", "description": "что не так"},
            "old": {"type": "string", "description": "заменяемый текст"},
            "new": {"type": "string", "description": "новый текст"},
        }, required=["template_path", "issue"]),
        function=propose_template_fix,
        summary="Предложить правку шаблона",
    ))



def _register_tutorial_tools(registry: ToolRegistry, ctx: AgentContext) -> None:
    """Раздел реестра инструментов (порядок — часть контракта)."""
    # ── 6. Обучение: инструкции по заполнению (база знаний) ──
    # Логика живёт в services/agent/tools/tutorial.py: чтение файлов и поиск по ним.
    # Здесь — только регистрация, как у правовой базы и DaData.
    from services.agent.tools import tutorial  # локальный импорт: без цикла модулей

    def tutorial_topic(topic: str = "", **_):
        """Инструкция по заполнению из базы знаний «Обучение»."""
        return tutorial.tutorial(topic=topic)

    registry.register(Tool(
        name="tutorial",
        description=(
            "Найти инструкцию по заполнению в базе знаний «Обучение» и "
            "процитировать её. Вызывай на вопросы «как заполнить …», «что "
            "нужно для договора/заявки/аренды», «какие поля обязательны у "
            "<тип>», «пошагово …», «как создать …». Инструкции есть по пяти "
            "типам документов (Экспедиторство, клиентский тип D, клиентский тип B, "
            "клиентский тип A, клиентский тип C) и по общим темам (начало работы, справочники, "
            "распознавание, частые ошибки, сам помощник). Цитируй инструкцию "
            "ТОЧНО и не выдумывай поля, которых в ней нет. Если инструкции по "
            "теме нет — так и скажи оператору и перечисли доступные темы."
        ),
        parameters=_json_schema({
            "topic": {
                "type": "string",
                "description": "тема словами оператора: тип документа или "
                               "вопрос («аренда», «как заполнить перевозку», "
                               "«обязательные поля», «частые ошибки»)",
            },
        }),
        function=tutorial_topic,
        summary="Найти инструкцию по заполнению",
    ))



def build_registry(context: Optional[AgentContext] = None) -> ToolRegistry:
    """Собирает реестр инструментов Максимилиана (все разделы по порядку)."""
    ctx = context if context is not None else AgentContext()
    registry = ToolRegistry()
    for register in (
        _register_search_tools,
        _register_form_read_tools,
        _register_form_fill_tools,
        _register_document_tools,
        _register_reference_tools,
        _register_context_tools,
        _register_dadata_tools,
        _register_analytics_tools,
        _register_proactivity_tools,
        _register_legal_tools,
        _register_tutorial_tools,
    ):
        register(registry, ctx)
    return registry


__all__ = ["build_registry"]
