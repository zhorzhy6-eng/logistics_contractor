#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Обогащение записи справочника адресов данными DaData.

Зачем отдельный модуль
----------------------
Справочник мест погрузки/выгрузки нужен двум потребителям:

* договору — три графы (наименование, город, адрес), как раньше;
* ЭТрН — структурированный адрес, код региона, индекс, часовой пояс и
  реквизиты организации (КПП, ОГРН, телефон).

Второй набор в форму не выводится: оператор заполняет его один раз
кнопкой «Заполнить из DaData», дальше данные лежат в базе. Здесь —
правила, что именно брать из ответа DaData и что делать с уже
заполненными полями.

Правила
-------
1. **Пустое заполняем, непустое не трогаем.** Оператор мог поправить
   город или наименование руками; обогащение не должно это затирать.
   Перезапись — только явным флагом ``overwrite=True``.
2. **Адрес и город не меняются никогда.** `address` — ключ уникальности
   записи (`UNIQUE(point_type, address)`) и то, по чему ищет FTS5.
   Стандартизованный вариант адреса от DaData используется только для
   разбора на части и в саму запись не пишется.
3. **Сеть не роняем.** Ошибка DaData — это замечание в отчёте, а не
   исключение: остальные поля всё равно заполняются.

Модуль не знает про Qt и про базу: клиент и запись передаются снаружи,
поэтому правила проверяются тестами без сети.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List, Tuple

logger = logging.getLogger("services.enrich_address")

#: Ответ чистки адреса → колонки справочника.
_ADDRESS_FIELD_MAP: Tuple[Tuple[str, str], ...] = (
    ("postal_code", "postal_code"),
    ("region", "region"),
    ("region_code", "region_code"),
    ("area", "area"),
    ("settlement", "settlement"),
    ("street", "street"),
    ("house", "house"),
    ("block", "block"),
    ("flat", "flat"),
    ("fias_id", "fias_id"),
    ("geo_lat", "geo_lat"),
    ("geo_lon", "geo_lon"),
)

#: Реквизиты организации (DaData) → колонки справочника.
_PARTY_FIELD_MAP: Tuple[Tuple[str, str], ...] = (
    ("kpp", "salon_kpp"),
    ("ogrn", "salon_ogrn"),
    ("phone", "salon_phone"),
    ("email", "salon_email"),
    ("status", "salon_status"),
)

#: Человекочитаемые подписи для отчёта оператору.
_LABELS: Dict[str, str] = {
    "postal_code": "индекс",
    "region": "регион",
    "region_code": "код региона",
    "area": "район",
    "settlement": "населённый пункт",
    "street": "улица",
    "house": "дом",
    "block": "корпус",
    "flat": "квартира/офис",
    "fias_id": "код ГАР",
    "timezone": "часовой пояс",
    "geo_lat": "широта",
    "geo_lon": "долгота",
    "salon_inn": "ИНН",
    "salon_kpp": "КПП",
    "salon_ogrn": "ОГРН",
    "salon_phone": "телефон",
    "salon_email": "e-mail",
    "salon_status": "статус организации",
    "salon_name": "наименование",
}


def _text(value: Any) -> str:
    """Строка без None: 0.0 == falsy, поэтому только явное str(...)."""
    return "" if value is None else str(value).strip()


def address_values(cleaned: Dict[str, Any]) -> Dict[str, str]:
    """
    Разобранный адрес DaData → значения колонок справочника.

    Пояс хранится уже в виде сдвига («+03:00»): именно его ждёт ЭТрН,
    а «UTC+3» оператору и генератору неудобно.
    """
    values: Dict[str, str] = {}
    if not isinstance(cleaned, dict):
        return values
    for source, column in _ADDRESS_FIELD_MAP:
        text = _text(cleaned.get(source))
        if text:
            values[column] = text
    offset = _text(cleaned.get("timezone_offset")) or _text(cleaned.get("timezone"))
    if offset:
        values["timezone"] = offset
    return values


def party_values(party: Dict[str, Any]) -> Dict[str, str]:
    """Реквизиты организации (DaData) → значения колонок справочника."""
    values: Dict[str, str] = {}
    if not isinstance(party, dict):
        return values
    for source, column in _PARTY_FIELD_MAP:
        text = _text(party.get(source))
        if text:
            values[column] = text
    return values


def merge_values(
    record: Dict[str, Any],
    new_values: Dict[str, str],
    overwrite: bool = False,
) -> Tuple[Dict[str, str], List[str], List[str]]:
    """
    Совмещает найденное с тем, что уже записано в справочнике.

    :param record: текущая запись (ключи — колонки address_book)
    :param new_values: что нашли в DaData
    :param overwrite: True — заменять непустые значения
    :return: (значения к записи, заполненные поля, пропущенные поля)
    """
    values: Dict[str, str] = {}
    filled: List[str] = []
    skipped: List[str] = []

    for column, value in new_values.items():
        text = _text(value)
        if not text:
            continue
        current = _text(record.get(column))
        if current and not overwrite:
            if current != text:
                skipped.append(column)
            continue
        values[column] = text
        filled.append(column)

    return values, filled, skipped


def lookup_address(client: Any, address: str) -> Tuple[Dict[str, str], List[str]]:
    """
    Разбирает адрес через DaData: сначала очистка, затем подсказки.

    Почему два пути. Очистка (``clean_address``) — отдельная платная
    функция тарифа: на ключе без неё сервер отвечает 403 «Feature CLEAN
    disabled». Подсказки (``suggest_addresses``) входят в обычный тариф и
    отдают ту же структуру, поэтому адрес всё равно разбирается. Второй
    путь — не «запасной костыль», а штатный режим для такого тарифа.

    :return: (значения колонок, замечания)
    """
    address = _text(address)
    if not address:
        return {}, []

    notes: List[str] = []
    try:
        cleaned = client.clean_address(address)
    except (RuntimeError, ValueError) as exc:
        # Текст ошибки DaData не содержит адреса — в журнал и отчёт можно.
        logger.info("DaData: очистка адреса не удалась (длина=%s)", len(address))
        cleaned = None
        notes.append(f"Очистка адреса недоступна: {exc}")
    if cleaned:
        return address_values(cleaned), []

    # Подсказки: штатный путь, когда CLEAN выключена или ничего не нашла.
    suggest = getattr(client, "suggest_addresses", None)
    if suggest is None:
        return {}, notes or ["Адрес не найден в DaData — поля не заполнены"]
    try:
        found = suggest(address, count=1)
    except (RuntimeError, ValueError) as exc:
        logger.info("DaData: подсказки по адресу не удались (длина=%s)",
                    len(address))
        notes.append(f"Подсказки по адресу недоступны: {exc}")
        return {}, notes
    if not found:
        notes.append("Адрес не найден в DaData — поля адреса не заполнены")
        return {}, notes
    return address_values(found[0]), notes


def lookup_party(
    client: Any, inn: str, name: str
) -> Tuple[Dict[str, str], List[str]]:
    """
    Ищет организацию: сначала по ИНН (точный ключ), затем по названию.

    :return: (значения колонок, замечания)
    """
    inn = _text(inn)
    name = _text(name)
    party: Dict[str, Any] = {}

    if inn:
        try:
            party = client.find_party_by_inn(inn) or {}
        except (RuntimeError, ValueError) as exc:
            logger.info("DaData: ИНН не проверен (длина=%s)", len(inn))
            return {}, [f"Организация не найдена по ИНН: {exc}"]

    if not party and name:
        try:
            found = client.suggest_parties(name, count=1)
        except (RuntimeError, ValueError) as exc:
            logger.info("DaData: название не проверено (длина=%s)", len(name))
            return {}, [f"Организация не найдена по названию: {exc}"]
        if found:
            party = found[0] or {}

    if not party:
        return {}, ["Организация не найдена в DaData"]

    values = party_values(party)
    # ИНН — ключ организации: заполняем, только если он ещё не записан.
    party_inn = _text(party.get("inn"))
    if party_inn:
        values.setdefault("salon_inn", party_inn)
    return values, []


def enrich_record(
    client: Any,
    record: Dict[str, Any],
    overwrite: bool = False,
) -> Dict[str, Any]:
    """
    Полное обогащение одной записи справочника.

    :param client: клиент DaData (или совместимый объект: важны методы
        clean_address / find_party_by_inn / suggest_parties)
    :param record: запись address_book
    :param overwrite: разрешить замену непустых значений
    :return: {
        "values": {колонка: значение} — что можно записать,
        "filled": [колонки] — что заполнено,
        "skipped": [колонки] — что уже было заполнено и осталось прежним,
        "notes": [строки] — замечания для оператора,
    }
    """
    notes: List[str] = []
    found: Dict[str, str] = {}

    address_part, address_notes = lookup_address(client, record.get("address", ""))
    found.update(address_part)
    notes.extend(address_notes)

    party_part, party_notes = lookup_party(
        client, record.get("salon_inn", ""), record.get("salon_name", "")
    )
    found.update(party_part)
    notes.extend(party_notes)

    values, filled, skipped = merge_values(record, found, overwrite=overwrite)
    if values:
        values["enriched_at"] = datetime.now().isoformat(timespec="seconds")

    logger.info(
        "Обогащение записи: найдено=%s, заполнено=%s, пропущено=%s",
        len(found), len(filled), len(skipped),
    )
    return {
        "values": values,
        "filled": filled,
        "skipped": skipped,
        "notes": notes,
    }


def summarize(result: Dict[str, Any]) -> List[str]:
    """
    Строки для оператора: что заполнено, что пропущено, что не найдено.

    Названия полей — человеческие («индекс», «КПП»), значения в отчёт НЕ
    попадают: в них адреса и телефоны (правило «логи без ПДн» касается и
    всплывающих отчётов, которые уходят в журнал по кнопке «Копировать»).
    """
    lines: List[str] = []
    filled = result.get("filled") or []
    skipped = result.get("skipped") or []
    if filled:
        lines.append(
            "Заполнено: " + ", ".join(_LABELS.get(f, f) for f in filled if f != "enriched_at")
        )
    if skipped:
        lines.append(
            "Уже было заполнено (оставлено прежним): "
            + ", ".join(_LABELS.get(f, f) for f in skipped)
        )
    lines.extend(result.get("notes") or [])
    return lines


__all__ = [
    "address_values",
    "enrich_record",
    "lookup_address",
    "lookup_party",
    "merge_values",
    "party_values",
    "summarize",
]
