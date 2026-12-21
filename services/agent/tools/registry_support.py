#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Инструменты Максимилиана: диагностика, документы, справка.

Перенесено из services/agent/tools/registry.py (шаг «разбиение огромных
файлов», 04.12.2026); прежние имена ре-экспортируются из registry.py.
FIELD_HELP (справка по полям) тоже живёт здесь.
"""

import logging
from typing import Any, Dict, List

from services.agent.tools.registry import (
    AgentContext,
    _error,
    _ok,
    _short,
    _window_tab_keys,
)
from services.agent.tools.registry_form import (
    _current_window_or_error,
    _resolve_section,
    fill_fields,
)

logger = logging.getLogger("core.agent.tools")


def _diagnose(context: AgentContext, checks: Any = None,
              live_network: bool = False, **_) -> Dict[str, Any]:
    """
    Самодиагностика программы (задание, часть 2).

    Инструмент ТОЛЬКО читает: проверяет базу, настройки, логи, доступность
    GigaChat и DaData, память Максимилиана, место на диске и версию. Он не
    «самопочиняется» и ничего не меняет.

    Что получает МОДЕЛЬ — короткий итог (``to_short_dict``): сколько
    проверок, сколько проблем и какие именно. Что получает ОПЕРАТОР —
    диалог диагностики: инструмент просит интерфейс открыть его, а тот
    показывает полный отчёт с подробностями и кнопкой отправки разработчику.

    Почему так. Раньше сюда уходил ВЕСЬ системный отчёт (~4 000 символов).
    По дороге к GigaChat он обрезался до 4 000 символов с многоточием,
    оборванный JSON GigaChat не принимает, и запрос падал целиком:
    «422 INVALID_PARAMS: invalid function result for function diagnose»
    (причина и защита — ``core/utils/json_text.py``, ``services/agent/core/memory.py``).

    :param checks: какие проверки выполнить (пусто — все);
    :param live_network: проверять ли сервисы сетевыми запросами.
    """
    # Самодиагностика живёт в ЯДРЕ (core/diagnostics.py), а не в пакете
    # агента: модуля `diagnostics.py` у агента не было и нет. Старый код
    # писал `from core.agent import diagnostics` — пакет агента такого
    # модуля не имел, и ветка «диагностика недоступна» срабатывала всегда.
    # Здесь импорт идёт по-настоящему, и инструмент работает.
    from core import diagnostics

    if checks is None or checks == "":
        keys = list(diagnostics.CHECK_ORDER)
    elif isinstance(checks, str):
        keys = [checks]
    else:
        keys = [str(key) for key in checks]

    unknown = [key for key in keys if key not in diagnostics.CHECK_ORDER]
    if unknown:
        return _error(
            f"неизвестная проверка: {', '.join(unknown)}",
            available=list(diagnostics.CHECK_ORDER),
        )

    report = diagnostics.run_diagnostics(
        live_network=bool(live_network), checks=keys,
    )
    short = report.to_short_dict()

    #: Отчёт оператору: диалог открывает интерфейс (из рабочего потока это
    #: делает сигнал — см. ui/agent_widget.py). Обратного вызова нет —
    #: значит, интерфейса рядом нет (тесты, пробы): тогда просто говорим,
    #: где отчёт посмотреть.
    opened = False
    opener = getattr(context, "open_diagnostics", None)
    if callable(opener):
        try:
            opened = bool(opener())
        except Exception as e:  # noqa: BLE001 — отчёт не должен ронять запрос
            logger.warning("Диалог диагностики не открылся (%s)",
                           type(e).__name__)

    problems = short["problems"]
    if problems:
        titles = ", ".join(str(item["title"]) for item in problems[:4])
        tail = f" и ещё {len(problems) - 4}" if len(problems) > 4 else ""
        verdict = f"проблемы: {titles}{tail}"
    else:
        verdict = "проблем нет"

    if opened:
        where = "Открыл диалог диагностики — подробный отчёт перед вами."
    else:
        where = ("Подробный отчёт — в диалоге диагностики "
                 "(«Справка → Диагностика»).")

    return _ok(
        short,
        opened_diagnostics=opened,
        message=f"{report.summary_line()}; {verdict}. {where}",
    )


# ─────────────────────────────────────────────────────────────
# B.4. Документы
# ─────────────────────────────────────────────────────────────

def _recognize_document(file_path: str = "", **_) -> Dict[str, Any]:
    """
    Распознаёт документ существующим сервисом импорта (только чтение).

    Путь берётся у оператора (файл на диске), текст читается локально, а
    в GigaChat уходят только замаскированные данные — это делает
    core/document_import_service.py, здесь ничего не меняется.

    Возвращаются НАЙДЕННЫЕ поля: раздел → {поле: значение}. Значения — те,
    что распознаны; заполнение формы делает отдельный инструмент с
    подтверждением.
    """
    import os
    from threading import Event

    path = str(file_path or "").strip().strip('"')
    if not path:
        return _error("не указан путь к файлу")
    if not os.path.isfile(path):
        return _error(f"файл не найден: {path}")

    from services.recognition.import_service import DocumentImportService
    from core.settings_service import get_settings_service

    try:
        settings = get_settings_service().as_dict()
    except Exception:  # noqa: BLE001 — настроек нет, импорт работает по умолчанию
        settings = {}

    service = DocumentImportService(settings=settings)
    results: List[Dict[str, Any]] = []
    errors: List[str] = []

    def on_result(name: str, rows: Any, error: str = "") -> None:
        """Собирает распознанные поля страницы (вызывает сервис импорта)."""
        if error:
            errors.append(f"{name}: {error}")
            return
        for row in rows or ():
            value = str(getattr(row, "value", "") or "").strip()
            if value:
                results.append({
                    "section": getattr(row, "section", ""),
                    "field": getattr(row, "key", ""),
                    "value": _short(value),
                })

    try:
        service.process([path], Event(), on_result)
    except Exception as e:  # noqa: BLE001 — распознавание не должно ронять агента
        logger.exception("Распознавание документа не удалось")
        return _error(f"распознать документ не удалось: {type(e).__name__}: {e}")

    fields: Dict[str, Dict[str, str]] = {}
    for item in results:
        fields.setdefault(item["section"], {})[item["field"]] = item["value"]

    if not fields:
        return _error(
            "в документе не найдено ни одного поля"
            + (f" ({'; '.join(errors)})" if errors else ""),
            file=os.path.basename(path),
        )
    return _ok(
        {"file": os.path.basename(path), "sections": fields,
         "fields_count": len(results)},
        errors=errors,
        message="поля найдены; переносить их в форму — отдельным подтверждением",
    )


def _apply_recognized_fields(context: AgentContext, fields: Any = None,
                             sections: Any = None, **_) -> Dict[str, Any]:
    """
    Применяет распознанные поля в форму (опасное действие).

    Принимает ЛИБО плоский набор ``{"driver_tab.full_name": "…"}``, ЛИБО
    структуру из ``recognize_document`` (``sections``: раздел → поля).
    """
    window, error = _current_window_or_error(context)
    if error:
        return error

    flat: Dict[str, Any] = {}
    keys = _window_tab_keys(window)

    if isinstance(sections, dict):
        for section, values in sections.items():
            if not isinstance(values, dict):
                continue
            # Раздел импорта («driver») приводим к вкладке формы
            # («driver_tab»): иначе перенос молча не находил бы место.
            key = _resolve_section(section, keys) or section
            for name, value in values.items():
                flat[f"{key}.{name}" if "." not in str(name) else str(name)] = value
    if isinstance(fields, dict):
        for name, value in fields.items():
            flat[str(name)] = value

    if not flat:
        return _error("не переданы поля для переноса в форму")

    report = fill_fields(window, flat)
    if not report["filled"]:
        return _error("ни одно распознанное поле не перенесено",
                      details=report["failed"])
    return _ok(
        {"filled": report["filled"], "failed": report["failed"]},
        message=f"перенесено полей: {len(report['filled'])}",
    )


# ─────────────────────────────────────────────────────────────
# B.5. Справочные инструменты
# ─────────────────────────────────────────────────────────────

#: Что означает поле и как его заполнять. Ключи — имена полей формы;
#: значения — короткое пояснение для оператора. Основа — подписи и правила
#: из core/validator.py и core/document_import_service.py, дополненные
#: практикой заполнения.
FIELD_HELP: Dict[str, str] = {
    "full_name": "Полное наименование или ФИО. Для организации — как в ЕГРЮЛ, для ИП — «Индивидуальный предприниматель Фамилия Имя Отчество».",
    "short_name": "Короткое название для документов (например, ООО «Ромашка»).",
    "inn": "ИНН: 10 цифр у организации, 12 у ИП. Только цифры, без слова «ИНН».",
    "kpp": "КПП: 9 цифр. У индивидуального предпринимателя КПП нет — поле пустое.",
    "ogrn": "ОГРН: 13 цифр у организации, ОГРНИП — 15 цифр у ИП.",
    "legal_address": "Юридический адрес по ЕГРЮЛ — тот, что стоит в выписке.",
    "actual_address": "Адрес, по которому сторона фактически находится. Может совпадать с юридическим.",
    "bank_account": "Расчётный счёт: ровно 20 цифр, без «р/с» и пробелов.",
    "bik": "БИК банка: 9 цифр.",
    "correspondent_account": "Корреспондентский счёт: 20 цифр, без «к/с».",
    "bank_name": "Название банка как напечатано, вместе с организационной формой (например, «ПАО Сбербанк»), без слова «Банк» в начале.",
    "director_name": "ФИО руководителя, который подписывает договор. Без слова «Директор» или «Руководитель».",
    "director_position": "Должность подписанта: «Генеральный директор», «Индивидуальный предприниматель».",
    "entity_type": "Вид лица: ООО, ИП с НДС, ИП без НДС. От него зависят формулировки в договоре.",
    "basis": "Основание полномочий подписанта: «Устава» или «свидетельства о государственной регистрации».",
    "phone": "Телефон в любом удобном виде, программа сама приведёт к формату.",
    "email": "Электронная почта для переписки по договору.",
    "birth_date": "Дата рождения водителя (ДД.ММ.ГГГГ).",
    "birth_place": "Место рождения — как в паспорте, вместе с «г.» и областью.",
    "document_type": "Вид документа, удостоверяющего личность: «паспорт», «ID-карта», «удостоверение личности». Для паспорта РФ можно не заполнять.",
    "document_country": "Страна документа — как в его названии: «Республики Казахстан», «Кыргызской Республики».",
    "passport_series": "Серия документа: у паспорта РФ 4 цифры (1822 → 18 22); у иностранных документов — как в документе (буквы и цифры), может быть пустой.",
    "passport_number": "Номер документа: у паспорта РФ 6 цифр; у паспортов и ID-карт СНГ — буквы и цифры вместе.",
    "passport_issue_date": "Дата выдачи документа (ДД.ММ.ГГГГ), если известна.",
    "document_expiry_date": "Срок действия документа (ДД.ММ.ГГГГ), если указан.",
    "passport_issuer": "Кем выдан документ — как в документе, вместе с органом выдачи.",
    "passport_code": "Код подразделения (только паспорт РФ): три цифры, дефис, три цифры (123-456).",
    "registration_address": "Адрес регистрации по паспорту (штамп «зарегистрирован по адресу»).",
    "license_series": "Серия водительского удостоверения: у ВУ РФ 4 цифры; у иностранных ВУ может быть буквенной или отсутствовать.",
    "license_number": "Номер водительского удостоверения: у ВУ РФ 6 цифр; у иностранных ВУ может быть единым буквенно-цифровым номером.",
    "license_issue_date": "Дата выдачи водительского удостоверения.",
    "license_expiry_date": "Срок действия ВУ. Просроченное ВУ — повод проверить данные.",
    "license_categories": "Категории ВУ: «B, C, E» — нужны для допуска к ТС.",
    "vin": "VIN: 17 символов (латинские буквы и цифры, без I, O, Q).",
    "brand_model": "Марка и модель: «JETOUR T2», «Foton Auman».",
    "plate_number": "Государственный регистрационный номер.",
    "year": "Год выпуска. Если не указан — 0: программа подставит текущий.",
    "color": "Цвет кузова по документам.",
    "vehicle_type": "Тип ТС: Тягач, Прицеп, Полуприцеп, Легковой автомобиль, Фургон, Автобус.",
    "number": "Номер договора — обычно вида 23092026-74 (дата и код).",
    "date": "Дата договора.",
    "start_date": "Дата начала перевозки (рейса).",
    "end_date": "Дата окончания договора: по ней видно, какие договоры истекают.",
    "route": "Направление перевозки: «Мурманск — Пятигорск».",
    "price_without_vat": "Стоимость без НДС, числом, без пробелов и знака рубля.",
    "price_with_vat": "Стоимость с НДС. Программа считает её из суммы без НДС и ставки.",
    "vat_rate": "Ставка НДС. По умолчанию 22 %; «без НДС» — отдельный вид лица.",
    "payment_days": "Срок оплаты в днях от даты выгрузки.",
    "special_conditions": "Особые условия: то, что не попало в другие поля.",
    "loading_address": "Адрес погрузки.",
    "unloading_address": "Адрес выгрузки.",
}


def _explain_field(field: str = "", contract_type: str = "", **_) -> Dict[str, Any]:
    """
    Объясняет, что за поле и как его заполнять.

    Ищет поле по имени (с разделом или без), затем по-русски — по подписи
    из импорта документов. Ничего не выдумывает: если поля нет в справке,
    честно говорит об этом и предлагает список известных.
    """
    name = str(field or "").strip()
    if not name:
        return _error("не указано имя поля")

    bare = name.rsplit(".", 1)[-1].strip()
    key = bare.casefold()

    text = FIELD_HELP.get(bare) or FIELD_HELP.get(key)

    if not text:
        # Поле могли назвать по-русски: «расчётный счёт», «ВУ».
        from services.recognition.import_service import LABELS

        for code, title in LABELS.items():
            if title.casefold() == key or title.casefold() in key or key in title.casefold():
                text = FIELD_HELP.get(code)
                if text:
                    name = code
                    break

    if not text:
        return _error(
            f"про поле «{field}» в справке ничего нет",
            known=sorted(FIELD_HELP)[:40],
        )

    return _ok(
        {"field": name, "explanation": text},
        contract_type=contract_type,
    )


def _get_help(topic: str = "", **_) -> Dict[str, Any]:
    """
    Общая справка по программе: типы договоров, порядок работы, ограничения.

    Тема необязательна: без неё возвращается краткий обзор всех тем, с
    темой — её текст.

    ВАЖНО про формулировки (проблема #5). Этот текст уходит в модель и
    часто попадает в ответ оператору почти дословно. Поэтому здесь НЕТ
    имён служебных команд и технического жаргона — только то, что оператор
    видит в интерфейсе: вкладки, кнопки, названия документов.
    """
    topics: Dict[str, str] = {
        "типы": (
            "Программа готовит пять типов документов: Экспедиторство "
            "(договор-заявка на перевозку), клиентский тип D ТС, клиентский тип B, "
            "клиентский тип A и клиентский тип C (заявка в Excel). Тип выбирается в списке "
            "в шапке окна."
        ),
        "формы": (
            "Данные вводятся по вкладкам: стороны договора, водитель, "
            "тягач и полуприцеп, перевозимые ТС, условия договора и маршрут. "
            "Кнопка «Создать договор» проверяет данные и формирует документ."
        ),
        "распознавание": (
            "Кнопка «Распознать данные» (и «Импорт документов») умеет читать "
            "PDF, DOCX, сканы и фото: текст извлекается, при включённом "
            "облаке — через GigaChat. Все персональные данные перед отправкой "
            "в облако заменяются плейсхолдерами."
        ),
        "база": (
            "Водители, перевозчики, заказчики, ТС и договоры хранятся "
            "в локальной базе. Удаление записей — мягкое: запись "
            "помечается удалённой и её можно вернуть."
        ),
        "максимилиан": (
            "Я — Максимилиан, помощник внутри программы. Объясняю поля "
            "форм, ищу данные в справочниках, подтягиваю записи в форму, "
            "проверяю договор на нехватку данных, сверяю организации с "
            "государственным реестром и умею распознавать документы. "
            "Договоры я не создаю и данные не удаляю: заполнение формы "
            "всегда требует вашего подтверждения."
        ),
        "настройки": (
            "Настройки открываются кнопкой «Настройки»: провайдер "
            "распознавания, тема оформления, а также раздел «Максимилиан» — "
            "включение помощника, образ и горячая клавиша."
        ),
    }

    key = str(topic or "").strip().casefold()
    if not key:
        return _ok({"topics": sorted(topics), "text": topics["максимилиан"]})
    if key in topics:
        return _ok({"topic": key, "text": topics[key]})

    for name, text in topics.items():
        if key in name or name in key:
            return _ok({"topic": name, "text": text})

    return _ok(
        {"topics": sorted(topics), "text": topics["максимилиан"]},
        message=f"отдельной справки по теме «{topic}» нет — вот общий обзор",
    )


# ─────────────────────────────────────────────────────────────
# Реестр инструментов
# ─────────────────────────────────────────────────────────────
