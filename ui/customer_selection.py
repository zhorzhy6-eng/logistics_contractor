#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Выбор заказчика из справочника: список без дублей и поиск нужной записи.

Зачем
-----
С 09.12.2026 вкладки «Заказчик» в главном окне нет: заказчиков в работе два
(ООО «ТЕХНОЛОГИСТИКА» и ИП Хейгетян), и пятнадцать полей реквизитов на
каждый договор — лишняя работа. Заказчик выбирается селектором на вкладке
«Договор», а реквизиты правятся отдельным диалогом.

Справочник при этом не «два пункта»: там копились дубли (семь записей
ТЕХНОЛОГИСТИКИ, две Хейгетян, маркеры тестов). Поэтому список для селектора
строится этой функцией: одинаковые организации схлопываются, остаётся самая
полная запись. Модуль знает только словари справочника — ни Qt, ни БД, —
поэтому проверяется юнит-тестами.

Ключ «одна и та же организация»:
  * ИНН (только цифры) — если он заполнен;
  * иначе нормализованное наименование: регистр, «ё», кавычки, лишние пробелы.
"""

import re
from typing import Any, Dict, Iterable, List, Optional

#: Кавычки и типографика, которые в справочнике встречаются вперемешку.
_QUOTE_RE = re.compile(r"[«»\"'„“”`]")
#: Всё, что не буква и не цифра (для нормализации наименования).
_NON_WORD_RE = re.compile(r"[^\w]+", re.UNICODE)

#: Поля, полнота которых важнее при выборе «лучшей» записи из дублей:
#: именно они уходят в договор и в ЭТрН.
COMPLETENESS_FIELDS = (
    "entity_type", "kpp", "ogrn", "legal_address", "bank_account", "bik",
    "correspondent_account", "bank_name", "director_name",
    "director_position", "phone", "email",
)


def digits(value: Any) -> str:
    """Только цифры: «770 911 2631» → «7709112631»."""
    return "".join(char for char in str(value or "") if char.isdigit())


def normalize_name(value: Any) -> str:
    """
    Наименование для сравнения: «ООО «Технологистика»» → «ооо технологистика».

    Кавычки и пунктуация убираются, регистр и «ё» не важны, пробелы
    схлопываются. Так «ООО "ТЕХНОЛОГИСТИКА"» и «ООО «Технологистика»»
    оказываются одной организацией.
    """
    text = _QUOTE_RE.sub(" ", str(value or ""))
    text = text.replace("ё", "е").replace("Ё", "Е").casefold()
    words = [word for word in _NON_WORD_RE.sub(" ", text).split() if word]
    return " ".join(words)


def name_variants(record: Dict[str, Any]) -> set:
    """
    Наименования организации в нормализованном виде (полное и сокращённое).

    Обе формы нужны для поиска: в справочнике лежит полное наименование, а в
    документе или в прежнем договоре — сокращённое («ИП Хейгетян Е. В.» против
    «Индивидуальный предприниматель Хейгетян Елена Валентиновна»).
    """
    return {
        name for name in (
            normalize_name(record.get("full_name")),
            normalize_name(record.get("short_name")),
        ) if name
    }


def customer_key(record: Dict[str, Any]) -> str:
    """
    Ключ организации: ИНН, а если его нет — наименование.

    Пустая запись ключа не имеет (""): её нельзя ни с чем склеить.
    """
    inn = digits(record.get("inn"))
    if inn:
        return f"inn:{inn}"
    variants = name_variants(record)
    if not variants:
        return ""
    # Наименьшее из написаний: ключ должен быть одинаковым у одной записи при
    # повторных вызовах (set неупорядочен).
    return f"name:{min(variants)}"


def _score(record: Dict[str, Any]) -> tuple:
    """
    Насколько запись полная — для выбора из дублей.

    Сначала число заполненных полей реквизитов, затем наличие вида лица
    (ООО/ИП: от него зависит бланк), затем меньший id: ранняя запись — та,
    на которую чаще ссылаются старые договоры.
    """
    filled = sum(
        1 for field in COMPLETENESS_FIELDS
        if str(record.get(field) or "").strip()
    )
    entity = 1 if str(record.get("entity_type") or "").strip() else 0
    try:
        ident = -int(record.get("id") or 0)
    except (TypeError, ValueError):
        ident = 0
    return (filled, entity, ident)


def unique_customers(records: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Справочник заказчиков без дублей, по алфавиту.

    Из дублей остаётся самая полная запись (`_score`); порядок — по
    наименованию, чтобы список в селекторе не прыгал между договорами.
    Записи без ключа (пустые) не выбрасываются: пустая карточка — сигнал
    оператору, что справочник надо почистить.
    """
    best: Dict[str, Dict[str, Any]] = {}
    empties: List[Dict[str, Any]] = []
    for record in records or ():
        if not isinstance(record, dict):
            continue
        key = customer_key(record)
        if not key:
            empties.append(record)
            continue
        current = best.get(key)
        if current is None or _score(record) > _score(current):
            best[key] = record

    result = list(best.values()) + empties
    result.sort(key=lambda record: normalize_name(
        record.get("short_name") or record.get("full_name")
    ))
    return result


def find_customer(
    records: Iterable[Dict[str, Any]],
    wanted: Optional[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """
    Запись справочника, соответствующая пришедшим данным (или None).

    Порядок: id → ИНН → наименование. Так «Открыть в форме» находит запись
    по ссылке договора, распознавание — по ИНН из документа, а загрузка из
    справочника — по id.
    """
    if not wanted:
        return None
    records = [record for record in (records or ()) if isinstance(record, dict)]

    wanted_id = wanted.get("id")
    if wanted_id not in (None, ""):
        for record in records:
            if str(record.get("id")) == str(wanted_id):
                return record

    key = customer_key(wanted)
    if key:
        for record in records:
            if customer_key(record) == key:
                return record

    # Наименования: полное и сокращённое должны пересечься, иначе «ИП
    # Хейгетян Е. В.» из документа не нашёл бы запись с полным именем.
    wanted_names = name_variants(wanted)
    if wanted_names:
        for record in records:
            if wanted_names & name_variants(record):
                return record
    return None


def customer_title(record: Optional[Dict[str, Any]]) -> str:
    """Подпись заказчика для селектора: сокращённое, иначе полное наименование."""
    if not record:
        return ""
    name = str(record.get("short_name") or "").strip()
    return name or str(record.get("full_name") or "").strip()


__all__ = [
    "COMPLETENESS_FIELDS",
    "customer_key",
    "customer_title",
    "digits",
    "find_customer",
    "name_variants",
    "preferred_customer_index",
    "normalize_name",
    "unique_customers",
]


def preferred_customer_index(records: List[Dict[str, Any]],
                             current_id: Any = None,
                             default_inn: str = "",
                             prefer_default: bool = False) -> int:
    """
    Индекс заказчика для выбора в селекторе.

    Порядок: заказчик по умолчанию (JCS), если `prefer_default` → текущий
    выбор → заказчик по умолчанию → первая запись. Заказчик у нас всегда
    JCS («они у нас всегда китайцы»), поэтому по умолчанию он главнее
    сохранённого выбора; оператор может выбрать другого вручную.
    """
    items = list(records or [])
    if not items:
        return -1
    target = digits(default_inn)
    default_index = -1
    if target:
        for index, record in enumerate(items):
            if digits(record.get("inn")) == target:
                default_index = index
                break
    if prefer_default and default_index >= 0:
        return default_index
    if current_id not in (None, ""):
        for index, record in enumerate(items):
            if str(record.get("id")) == str(current_id):
                return index
    if default_index >= 0:
        return default_index
    return 0
