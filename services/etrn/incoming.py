#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Входящая ЭТрН (титул 1 контрагента): чтение файла, проверки и перенос в форму.

Где чьи обязанности
-------------------
* `core/etrn/parser.py` — разбор XML в плоский словарь ``parse_title``;
  `core/etrn/naming.py` — формат ``ИдФайл`` и отпечаток файла; журнал
  входящих — `db/crud/etrn_incoming.py`.
* `services/etrn/incoming.py` (этот модуль) — загрузка файла с замечаниями
  (формат имени, повторная загрузка), запись в журнал, разбор дат-времени
  JCS, склейка нескольких VIN в позиции груза и маппинг «титул → поля
  формы» (`IncomingForm`). Без Qt и без диалогов.
* `ui/etrn_dialog.py` — выбор файла, окно просмотра и применение значений к
  виджетам (в том числе правило «заказчик и заявка — только если пусто»).

Порядок и тексты сохранены прежними (дефекты 11–12.12.2026): разбор →
sha256 → замечания по ``ИдФайл`` и имени файла → поиск в журнале →
``IncomingForm`` → применение к форме → запись в журнал.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Tuple

from core.etrn.naming import file_name_matches, id_file_problems, sha256_of
from core.etrn.parser import IncomingTitleError, parse_title
from core.etrn.validation import xml_size_error
from db.crud.etrn_incoming import find_incoming, save_incoming

logger = logging.getLogger("services.etrn.incoming")


#: Дата-время JCS: «02.11.2026T12:00:00+03:00» (время и зона необязательны).
_DATETIME_RE = re.compile(
    r"(\d{2}\.\d{2}\.\d{4})"
    r"(?:[T ](\d{2}:\d{2})(?::\d{2})?([+-]\d{2}:\d{2})?)?"
)

#: VIN в наименовании груза: 17 символов, без I/O/Q (как в правилах VIN).
_VIN_RE = re.compile(r"[A-HJ-NPR-Z0-9]{17}")


class IncomingFileError(Exception):
    """Файл входящей накладной не прочитан или не разобран."""

    def __init__(self, message: str, *, kind: str = "read") -> None:
        super().__init__(message)
        self.message = message
        self.kind = kind  # "read" (файл) | "parse" (не титул Т1)


@dataclass(frozen=True)
class IncomingFile:
    """Загруженный файл входящей накладной и замечания к нему."""

    path: str
    payload: bytes
    title: Dict[str, Any]
    checksum: str
    notes: Tuple[str, ...] = ()


@dataclass(frozen=True)
class IncomingForm:
    """
    Что импорт переносит в форму (без учёта уже заполненных полей).

    Пустое значение = «в файле этого нет». Правила «не затирать своё»
    (заказчик и заявка) остаются в окне: они зависят от текущей формы.
    """

    number: str = ""
    date: str = ""
    order_number: str = ""
    order_date: str = ""
    customer_name: str = ""
    customer_inn: str = ""
    customer_phone: str = ""
    vehicle_type: str = ""
    vehicle_capacity: str = ""
    vehicle_volume: str = ""
    vehicle_owner_type: str = ""
    lease_number: str = ""
    lease_date: str = ""
    lease_inn: str = ""
    trailer_type: str = ""
    trailer_capacity: str = ""
    trailer_volume: str = ""
    trailer_owner_type: str = ""
    trailer_lease_number: str = ""
    trailer_lease_date: str = ""
    trailer_lease_inn: str = ""
    vehicles: Tuple[Dict[str, str], ...] = ()
    loading_address: str = ""
    loading_date: str = ""
    loading_time: str = ""
    loading_depart_time: str = ""
    loading_timezone: str = ""


def load_incoming_file(path: str) -> IncomingFile:
    """
    Читает и разбирает файл входящей накладной, собирает замечания.

    Замечания не блокируют импорт: оператор сам решает, загружать ли файл
    с чужим именем или повторно (исправленную накладную загружать нужно).

    :raises IncomingFileError: файл не прочитан (``kind="read"``) или это не
        титул грузоотправителя / слишком большой XML (``kind="parse"``).
    """
    try:
        with open(path, "rb") as handle:
            # Лимит проверяется по размеру файла до чтения: гигантский файл
            # не должен попасть в память целиком (S3.1).
            size_error = xml_size_error(os.fstat(handle.fileno()).st_size)
            if size_error:
                raise IncomingFileError(size_error, kind="parse")
            payload = handle.read()
    except OSError as exc:
        raise IncomingFileError(f"Файл не прочитан: {exc}", kind="read") from exc

    try:
        title = parse_title(payload)
    except IncomingTitleError as exc:
        raise IncomingFileError(str(exc), kind="parse") from exc

    # Замечания о файле: имя и формат идентификатора, повторная загрузка.
    checksum = sha256_of(payload)
    notes = list(id_file_problems(title.get("id_file", "")))
    if not file_name_matches(title.get("id_file", ""), os.path.basename(path)):
        notes.append(
            "Имя файла на диске не совпадает с @ИдФайл: при передаче "
            "такой файл отклонят (правило формата)."
        )
    previous = None
    try:
        previous = find_incoming(title.get("id_file", ""), checksum)
    except Exception as exc:  # noqa: BLE001 — журнал не должен ломать импорт
        logger.warning("Журнал входящих: %s", type(exc).__name__)
    if previous:
        notes.append(
            "Этот файл уже разбирали "
            f"{previous.get('processed_at', '')}: похоже на повторную загрузку."
        )
    return IncomingFile(
        path=path,
        payload=payload,
        title=title,
        checksum=checksum,
        notes=tuple(notes),
    )


def remember_incoming(title: Dict[str, Any], path: str, checksum: str) -> bool:
    """
    Записывает разобранный файл в журнал входящих.

    Ошибка журнала не мешает импорту: файл уже перенесён в форму.
    :return: True — запись добавлена; False — журнал не записался (в лог).
    """
    try:
        save_incoming(
            id_file=str(title.get("id_file") or ""),
            sha256=checksum,
            title=title,
            file_name=os.path.basename(path),
        )
    except Exception as exc:  # noqa: BLE001 — журнал не должен мешать
        logger.warning("Журнал входящих: %s", type(exc).__name__)
        return False
    return True


def split_incoming_datetime(value: Any) -> Dict[str, str]:
    """
    Разбирает дату-время файла: «02.11.2026T12:00:00+03:00».

    Возвращает дату, время и часовой пояс. В накладных JCS время идёт
    слитно с датой, и без разбора поле даты получало мусор
    («02.11.2026T12:00:00+03:00»), из-за чего файл не проходил схему
    (дефект 11.12.2026).
    """
    raw = str(value or "").strip()
    match = _DATETIME_RE.match(raw)
    if not match:
        return {"date": raw, "time": "", "timezone": ""}
    return {
        "date": match.group(1),
        "time": match.group(2) or "",
        "timezone": match.group(3) or "",
    }


def _positive_int(value: Any) -> int:
    """Целое положительное из строки («10 000» / «10000»), иначе 0."""
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    try:
        return int(digits)
    except (TypeError, ValueError):
        return 0


def incoming_vehicles(title: Dict[str, Any]) -> List[Dict[str, str]]:
    """
    Позиции груза → перевозимые машины.

    В ``НаимГруз`` VIN может идти в конце («JETOUR DASHING EC3...»),
    а может быть склеено НЕСКОЛЬКО машин в одной позиции — так делают
    накладные JCS: «LMGMU1G89T1331711 M8MC LMGMU1G88T1331764 M8MC ...».
    Одна позиция на четыре машины ломала импорт: в таблице появлялась
    одна строка без массы (дефект 11.12.2026).

    Массу позиции при нескольких VIN делим между машинами: сумма
    сохраняется, а оператор поправит точные значения.
    """
    vehicles: List[Dict[str, str]] = []
    for item in title.get("cargo") or []:
        name = str(item.get("name") or "").strip()
        upper = name.upper()
        matches = list(_VIN_RE.finditer(upper))
        if not matches:
            vehicles.append({
                "vin": "", "brand_model": name,
                "mass": str(item.get("mass") or ""),
                "length": str(item.get("length") or ""),
                "width": str(item.get("width") or ""),
                "height": str(item.get("height") or ""),
            })
            continue
        total_mass = _positive_int(item.get("mass"))
        pieces = len(matches)
        share = total_mass // pieces if total_mass else 0
        for index, match in enumerate(matches):
            vin = match.group(0)
            # Марка — текст после VIN до следующего VIN; если пусто —
            # текст перед первым VIN (наш обычный формат).
            end = matches[index + 1].start() if index + 1 < pieces else len(name)
            brand = name[match.end():end].strip(" -,;")
            if not brand:
                brand = name[:matches[0].start()].strip(" -,;")
            mass = str(share) if share else ""
            if share and index == 0 and total_mass % pieces:
                mass = str(share + total_mass % pieces)
            vehicles.append({
                "vin": vin,
                "brand_model": brand or name,
                "mass": mass,
                "length": str(item.get("length") or ""),
                "width": str(item.get("width") or ""),
                "height": str(item.get("height") or ""),
                "places": "1",
            })
    return vehicles


def incoming_form(title: Dict[str, Any]) -> IncomingForm:
    """
    Титул → набор значений для формы.

    Никаких решений «затирать или нет» здесь нет: окно применяет номер,
    дату, транспорт и груз всегда, а заказчика и заявку — только в пустые
    поля (чужой документ не должен затирать наши стороны).
    """
    def text(source: Dict[str, Any], key: str) -> str:
        """Строка из поля титула (пусто, если поля нет)."""
        return str(source.get(key) or "")

    def trailer_value(trailer: Dict[str, Any], key: str,
                      default: str = "") -> str:
        """Поле прицепа берём, только если в файле есть его госномер."""
        if not trailer.get("plate"):
            return ""
        return text(trailer, key) or default

    title = title or {}
    customer = title.get("customer") or {}
    vehicle = title.get("vehicle") or {}
    lease = vehicle.get("lease") or {}
    trailer = title.get("trailer") or {}
    trailer_lease = trailer.get("lease") or {}
    loading = title.get("loading") or {}
    arrive = split_incoming_datetime(loading.get("arrive"))
    depart = split_incoming_datetime(loading.get("datetime"))
    return IncomingForm(
        number=text(title, "number"),
        date=text(title, "date"),
        order_number=text(title, "order_number"),
        order_date=text(title, "order_date"),
        customer_name=text(customer, "name"),
        customer_inn=text(customer, "inn"),
        customer_phone=text(customer, "phone"),
        vehicle_type=text(vehicle, "type"),
        vehicle_capacity=text(vehicle, "capacity"),
        vehicle_volume=text(vehicle, "volume"),
        vehicle_owner_type=text(vehicle, "owner_type"),
        lease_number=text(lease, "number"),
        lease_date=text(lease, "date"),
        lease_inn=text(lease, "inn"),
        trailer_type=trailer_value(trailer, "type", "Прицеп"),
        trailer_capacity=trailer_value(trailer, "capacity"),
        trailer_volume=trailer_value(trailer, "volume"),
        trailer_owner_type=trailer_value(trailer, "owner_type"),
        trailer_lease_number=text(trailer_lease, "number"),
        trailer_lease_date=text(trailer_lease, "date"),
        trailer_lease_inn=text(trailer_lease, "inn"),
        vehicles=tuple(incoming_vehicles(title)),
        loading_address=text(loading, "address"),
        loading_date=arrive["date"] or depart["date"],
        loading_time=arrive["time"] or depart["time"],
        loading_depart_time=depart["time"],
        loading_timezone=arrive["timezone"] or depart["timezone"],
    )


__all__ = [
    "IncomingFile",
    "IncomingFileError",
    "IncomingForm",
    "incoming_form",
    "incoming_vehicles",
    "load_incoming_file",
    "remember_incoming",
    "split_incoming_datetime",
]
