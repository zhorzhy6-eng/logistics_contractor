#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Константы и нормализаторы формата электронной транспортной накладной.

Формат — версия 5.01, часть 973 (приказ ФНС России от 09.12.2021
№ ЕД-7-26/1065@, приложение № 1). Здесь собрано то, что не должно
«расползаться» по генератору:

* неизменные значения файла обмена (КНД, признак документа, код страны);
* значения по умолчанию для необязательных реквизитов, которые Контур
  заполняет одинаково во всех накладных (вид тары «00», способ упаковки
  «без упаковки», метод определения массы «03», маркировка «Отсутствует»);
* нормализация «человеческого» ввода в вид, который ждёт схема:
  дата ``ДД.ММ.ГГГГ``, дата-время ``ДД.ММ.ГГГГTЧЧ:ММ:СС+ЧЧ:ММ``,
  ФИО по частям, только цифры в ИНН/КПП.

Почему отдельный модуль, а не константы в генераторе: значения формата
меняются приказом ФНС, а нормализация проверяется тестами без XML.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time
from typing import Any, Dict, Iterable, Optional, Tuple

#: Номер версии формата (атрибут @ВерсФорм корневого элемента).
VERSION_FORM = "5.01"

#: КНД транспортной накладной.
KND = "1110339"

#: Признак документа «по факту хозяйственной жизни».
PRIZN_FAKT = "Транспортная накладная, информация грузоотправителя"

#: Типовая формулировка содержания операции в титуле грузоотправителя.
#: Берётся из образца Контура: значение справочное, но менять его
#: произвольно нельзя — это текст документа, а не техническое поле.
SOD_OPER = (
    "Лицом, осуществляющим погрузку груза, при указанных обстоятельствах "
    "передан водителю груз с указанными характеристиками"
)

#: Код страны по ОКСМ (Россия) для @КодСтр.
COUNTRY_CODE = "643"

#: Вид тары по ОКВГУМ: «00» — тара отсутствует.
DEFAULT_TARE = "00"

#: Способ упаковки: груз без упаковки (легковые автомобили).
DEFAULT_PACKAGING = "без упаковки"

#: Состояние груза: новые автомобили.
DEFAULT_CARGO_STATE = "новый"

#: Метод определения массы «03» — взвешивание (значение из образца).
DEFAULT_MASS_METHOD = "03"

#: Тип владения транспортным средством: «1» — собственность.
DEFAULT_OWNER_TYPE = "1"

#: Тип транспортного средства по умолчанию (переопределяется окном).
DEFAULT_VEHICLE_TYPE = "Грузовой автомобиль"

#: Тип прицепа по умолчанию.
DEFAULT_TRAILER_TYPE = "Полуприцеп"

#: Тип владения транспортным средством (табл. 5.37 приказа ФНС).
#: При 3, 4 и 5 формат ждёт документ-основание (``ОснАрЛиз``).
OWNERSHIP_TYPES: Tuple[Tuple[str, str], ...] = (
    ("1", "1 — собственность"),
    ("2", "2 — совместная собственность супругов"),
    ("3", "3 — аренда"),
    ("4", "4 — лизинг"),
    ("5", "5 — безвозмездное пользование"),
)

#: Коды владения, при которых нужен документ-основание.
OWNERSHIP_WITH_DOCUMENT = ("3", "4", "5")

#: Наблюдатели по накладным с автомобилями Jetour и Votour.
#: «Наблюдатель» в формате — элемент `Файл/ИдПолИной`: копия файла
#: направляется этим участникам ЭДО. Идентификатор — не просто ИНН, а
#: регистрационный номер организации у оператора ЭДО (`2BM-ИНН-КПП-…`),
#: поэтому они зафиксированы значениями из реальных комплектов Контура.
#: Кортеж: (наименование, ИНН, КПП, идентификатор участника ЭДО).
WATCHER_PARTIES: Tuple[Tuple[str, str, str, str], ...] = (
    ('ООО "ДЖЕЙСИСИТИЭС ИНТЕРНЕЙШНЛ ЛОГИСТИКС РУС"', "9717156897",
     "771701001", "2BM-9717156897-771701001-202402290916582200694"),
    ('ООО "ВОТУР МОТОР РУС"', "9705235030",
     "770501001", "2BM-9705235030-770501001-202505240917288413575"),
    ('ООО "ВОТУР РУС"', "9705256551",
     "770501001", "2BM-9705256551-770501001-202605280941168033947"),
)

#: Марки, по которым в накладную добавляются наблюдатели.
WATCHER_MARKS: Tuple[str, ...] = ("JETOUR", "VOTOUR", "SOUEAST")


def watchers_for_cargo(items: Iterable[Dict[str, Any]]) -> Tuple[str, ...]:
    """
    Идентификаторы наблюдателей для груза.

    Если в грузе есть хотя бы один автомобиль Jetour или Votour, в файл
    добавляются копии для трёх участников ЭДО; иначе наблюдателей нет.
    """
    for item in items or ():
        item = item or {}
        # В собранных данных позиция груза — `name`, в окне ЭТрН машина —
        # `brand_model`. Проверяем оба, иначе метка в окне пустая.
        name = str(item.get("name") or item.get("brand_model") or "").casefold()
        if any(mark.casefold() in name for mark in WATCHER_MARKS):
            return tuple(party[3] for party in WATCHER_PARTIES)
    return ()


#: Наименование документа-основания по умолчанию (из образцов Контура).
DEFAULT_LEASE_DOC = "Договор аренды транспортного средства"

#: Статус подписанта «1» — лицо, действующее от имени организации.
SIGNER_STATUS_ORG = "1"

#: Признак «грузоотправитель является экспедитором».
GO_EXPEDITOR = "1"
GO_SHIPPER = "0"

#: Признаки совпадения лиц в блоке погрузки.
MATCH_YES = "1"
MATCH_NO = "2"

#: Маркировка, если её нет.
MARK_ABSENT = "Отсутствует"

#: Префикс имени файла обмена титула грузоотправителя.
FILE_PREFIX = "ON_TRNACLGROT"

#: Код оператора ЭДО по умолчанию (СКБ Контур — «2BE»).
#: Оператор по умолчанию для заглушки идентификатора. Файлы уходят из
#: Контура, поэтому заглушка контурная; окно ЭТрН всё равно предупреждает,
#: что участника нужно указать точно.
OPERATOR_CODE_DEFAULT = "2BM"

#: Часовой пояс по умолчанию, если у адреса его нет.
DEFAULT_TIMEZONE = "+03:00"

_DATE_RE = re.compile(r"^\s*(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{2,4})\s*$")
_ISO_DATE_RE = re.compile(r"^\s*(\d{4})-(\d{2})-(\d{2})\s*$")

_TIME_RE = re.compile(r"^\s*(\d{1,2})[:.](\d{1,2})(?::(\d{1,2}))?\s*$")
_OFFSET_RE = re.compile(r"^\s*([+-])(\d{1,2}):?(\d{2})?\s*$")


class EtrnDataError(ValueError):
    """
    Данные не годятся для титула: перечислены все найденные проблемы.

    Исключение одно на все проверки: оператору показывается список сразу,
    а не первая ошибка по очереди (иначе форму правят по одной строке).
    """

    def __init__(self, problems: list[str]):
        self.problems = list(problems)
        super().__init__("Титул не сформирован:\n" + "\n".join(self.problems))


def text(value: Any) -> str:
    """Строка без None и лишних пробелов (0.0 == falsy — поэтому явно str)."""
    return "" if value is None else str(value).strip()


def digits(value: Any) -> str:
    """Только цифры: ИНН, КПП, ОГРН, индексы, номера документов-цифр."""
    return re.sub(r"\D", "", text(value))


def format_plate(value: Any) -> str:
    """
    Государственный номер без пробелов и дефисов.

    Схема ограничивает ``ПерНом`` девятью символами, а оператор пишет
    «Н 658 РВ 790» — с пробелами выходит 12, и файл не проходит проверку.
    :return: «Н658РВ790». Пустое значение остаётся пустым.
    """
    return re.sub(r"[\s\-–—]+", "", text(value)).upper()


def format_date(value: Any) -> str:
    """
    Приводит дату к ``ДД.ММ.ГГГГ`` (формат xs:date в этом формате).

    Понимает ``30.11.2026``, ``30/11/2026``, ``2026-11-30``, объекты
    ``date`` и ``datetime``. Нераспознанное возвращает как есть — решение
    «это ошибка» принимает сборщик титула, а не нормализатор.
    """
    if isinstance(value, datetime):
        return value.strftime("%d.%m.%Y")
    if isinstance(value, date):
        return value.strftime("%d.%m.%Y")

    raw = text(value)
    if not raw:
        return ""

    match = _DATE_RE.match(raw)
    if match:
        day, month, year = match.groups()
        if len(year) == 2:
            year = "20" + year
        return f"{int(day):02d}.{int(month):02d}.{year}"

    match = _ISO_DATE_RE.match(raw)
    if match:
        year, month, day = match.groups()
        return f"{int(day):02d}.{int(month):02d}.{year}"

    return raw


def format_time(value: Any) -> str:
    """Приводит время к ``ЧЧ:ММ:СС`` (формат xs:time)."""
    if isinstance(value, datetime) or isinstance(value, time):
        return value.strftime("%H:%M:%S")

    raw = text(value)
    if not raw:
        return ""
    match = _TIME_RE.match(raw)
    if not match:
        return raw
    hours, minutes, seconds = match.groups()
    return f"{int(hours):02d}:{int(minutes):02d}:{int(seconds or 0):02d}"


def format_offset(value: Any) -> str:
    """
    Часовой пояс к виду ``+03:00``.

    Принимает ``+03:00``, ``+0300``, ``+3``, ``UTC+3`` (так его отдаёт
    DaData). Пустое или нераспознанное — пояс по умолчанию: без смещения
    схема дату-время не примет, а угадывать регион хуже, чем МСК.
    """
    raw = text(value)
    match = _OFFSET_RE.match(raw)
    if not match:
        match = re.match(r"^\s*UTC\s*([+-])(\d{1,2})(?::(\d{2}))?\s*$", raw)
    if not match:
        return DEFAULT_TIMEZONE
    sign, hours, minutes = match.group(1), int(match.group(2)), match.group(3)
    if hours > 14:
        return DEFAULT_TIMEZONE
    return f"{sign}{hours:02d}:{minutes or '00'}"


def format_datetime(value: Any, offset: Any = "", time_part: Any = "") -> str:
    """
    Дата-время к виду ``ДД.ММ.ГГГГTЧЧ:ММ:СС+ЧЧ:ММ``.

    :param value: дата; допускается «29.11.2026 10:00» или ISO с ``T``
    :param offset: часовой пояс; пусто — DEFAULT_TIMEZONE
    :param time_part: время отдельным полем, если дата без времени
    """
    raw = text(value)
    clock = ""
    day_value: Any = value

    if isinstance(value, str) and raw:
        # «29.11.2026 10:00», «29.11.2026T10:00:00»: время отрезаем, чтобы
        # format_date не пытался разобрать строку с хвостом.
        for separator in ("T", " "):
            if separator in raw:
                head, _, tail = raw.partition(separator)
                if _TIME_RE.match(tail):
                    day_value = head
                    clock = format_time(tail)
                break

    day = format_date(day_value)
    if not day:
        return ""
    if not clock and isinstance(value, datetime):
        clock = value.strftime("%H:%M:%S")
    if not clock:
        clock = format_time(time_part) or "00:00:00"
    return f"{day}T{clock}{format_offset(offset)}"


def format_money(value: Any) -> str:
    """
    Сумма к числу без разделителей и с точкой: ``1 250,50`` → ``1250.50``.

    В формате суммы — N(18.2); пробелы-разделители и запятая дали бы
    ошибку схемы, поэтому чистим заранее.
    """
    raw = text(value).replace(" ", "").replace("\u00a0", "").replace(",", ".")
    if not raw:
        return ""
    try:
        return f"{float(raw):.2f}"
    except ValueError:
        return ""


#: Префикс организационно-правовой формы ИП в наименовании.
_IP_PREFIX_RE = re.compile(
    r"^\s*(индивидуальный\s+предприниматель|ип)\b\.?\s*", re.IGNORECASE
)


def clean_ip_name(value: Any) -> str:
    """
    «ИП Петров Пётр Петрович» → «Петров Пётр Петрович».

    У индивидуального предпринимателя в титуле пишется ФИО, а не
    наименование: «ИП» — это ОПФ, а не часть фамилии. Без снятия префикса
    ``split_fio`` принимает «ИП» за фамилию.
    """
    return _IP_PREFIX_RE.sub("", text(value)).strip()


def split_fio(value: Any) -> Tuple[str, str, str]:
    """
    «Фамилия Имя Отчество» → три части.

    Формат хранит их отдельными атрибутами. Отчество может отсутствовать:
    иностранный водитель без отчества — обычное дело, схема допускает.
    """
    parts = [part for part in text(value).split() if part]
    if not parts:
        return "", "", ""
    if len(parts) == 1:
        return parts[0], "", ""
    if len(parts) == 2:
        return parts[0], parts[1], ""
    return parts[0], parts[1], " ".join(parts[2:])


def person_attr(value: Any) -> Dict[str, str]:
    """ФИО строкой → словарь атрибутов ``Фамилия/Имя/Отчество``."""
    last, first, middle = split_fio(value)
    return {"Фамилия": last, "Имя": first, "Отчество": middle}


def parse_geo_point(value: Any) -> Optional[Dict[str, str]]:
    """Координаты «55.75, 37.61» → {"Широта": ..., "Долгота": ...}."""
    raw = text(value)
    match = re.match(r"^\s*(-?\d+(?:[.,]\d+)?)\s*[,;]\s*(-?\d+(?:[.,]\d+)?)\s*$", raw)
    if not match:
        return None
    return {
        "Широта": match.group(1).replace(",", "."),
        "Долгота": match.group(2).replace(",", "."),
    }


__all__ = [
    "COUNTRY_CODE",
    "DEFAULT_LEASE_DOC",
    "WATCHER_MARKS",
    "WATCHER_PARTIES",
    "OWNERSHIP_TYPES",
    "OWNERSHIP_WITH_DOCUMENT",
    "watchers_for_cargo",
    "DEFAULT_CARGO_STATE",
    "DEFAULT_MASS_METHOD",
    "DEFAULT_OWNER_TYPE",
    "DEFAULT_PACKAGING",
    "DEFAULT_TARE",
    "DEFAULT_TIMEZONE",
    "DEFAULT_TRAILER_TYPE",
    "DEFAULT_VEHICLE_TYPE",
    "EtrnDataError",
    "FILE_PREFIX",
    "GO_EXPEDITOR",
    "GO_SHIPPER",
    "KND",
    "MARK_ABSENT",
    "MATCH_NO",
    "MATCH_YES",
    "OPERATOR_CODE_DEFAULT",
    "PRIZN_FAKT",
    "SIGNER_STATUS_ORG",
    "SOD_OPER",
    "VERSION_FORM",
    "clean_ip_name",
    "digits",
    "format_date",
    "format_datetime",
    "format_money",
    "format_offset",
    "format_time",
    "parse_geo_point",
    "person_attr",
    "split_fio",
    "text",
]
