#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Роли колонок таблицы: где VIN, где адреса, где марка — по СОДЕРЖИМОМУ.

Зачем так, а не по номерам колонок
----------------------------------
В большинстве файлов заказчиков шапки нет: данные начинаются с первой
строки. Раскладка при этом у каждого своя — в девяти присланных файлах их
четыре, а внутри одного файла встречается сдвиг строки на колонку. Поэтому
колонка опознаётся по значениям: VIN — семнадцать символов по стандарту,
адрес — адресные маркеры («обл», «г.», «ул.», «ш.», «влад.»), госномер —
формат «А123ВС77», ФИО — три слова с заглавной, дата — «04.12.2026».

Бывает и форма С шапкой — «ЗАЯВКА на перевозку автомобилей»: «Город
погрузки», «Пункт погрузки», «Город доставки», «Пункт разгрузки», «Дилер»…
Тогда подписи главнее содержимого (`find_header`, `detect_sheet_roles`):
по значениям адрес выгрузки не отличить от прописки водителя, стоящей
правее, а юрлицо «Дилера» — от наименования отправителя.

Что получается на практике (приёмочный прогон на 9 файлах):
    файл (3):  дата=VIN?нет: роли «дата=1, VIN=2, модель=3, комплектация=4,
               погрузка=5, выгрузка=7, дата=11»;
    файл (2):  «дата=1, модель=2, VIN=3, погрузка=4, выгрузка=6»;
    файл (6):  первая строка сдвинута — VIN всё равно находится (см. plan.py).

Раскладка запоминается
----------------------
`layout_signature()` даёт короткую подпись набора колонок (например
«DVTTPOPF…»). По ней `layout_store.py` находит сохранённую раскладку, и
следующий файл того же заказчика разбирается по выученным ролям, а не по
догадке. Подпись строится по САМОЙ КОЛОНКЕ (тип значения), а не по данным:
две выгрузки одного заказчика дают одну подпись.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from core.validation.checksums import inn_checksum_ok
from services.table_import.layout_store import LAYOUT_VERSION
from services.table_import.reader import Sheet

# ── Роли колонок ────────────────────────────────────────────────────────────
#: Роли, которые вкладка «Перевозимые авто» реально переносит.
ROLE_VIN = "vin"
ROLE_MODEL = "model"
ROLE_TRIM = "trim"
ROLE_LOADING = "loading"
ROLE_UNLOADING = "unloading"
ROLE_DATE = "date"

#: Служебные роли: в форму не переносятся, нужны, чтобы не спутать колонку
#: водителя с маркой машины и чтобы подпись раскладки была устойчивой.
ROLE_DRIVER = "driver"
ROLE_PLATE = "plate"

#: Грузополучатель/салон: отдельная колонка с юрлицом рядом с адресом
#: выгрузки. В прежних файлах её не было, и наименование точки бралось из
#: справочника адресов — из-за этого в договор попадало чужое юрлицо.
ROLE_UNLOADING_NAME = "unloading_name"

#: Наименование места ПОГРУЗКИ (салон, откуда забирают машины). Появляется,
#: когда погрузка — адрес салона, а не код нашего склада.
ROLE_LOADING_NAME = "loading_name"

#: Вторая дата. В файлах встречаются ДВЕ: дата заявки и дата выгрузки
#: по строке. Роль «Дата» — первая (левее), эта — вторая.
ROLE_UNLOADING_DATE = "unloading_date"

#: ИНН салона/грузополучателя, если заказчик присылает его в таблице:
#: по нему при импорте сверяется организация и заполняются КПП/ОГРН/адрес.
ROLE_SALON_INN = "salon_inn"

#: Город точки из отдельной колонки заказчика («Город погрузки» /
#: «Город доставки»). Нужен для маршрута: в самом адресе город не всегда
#: разбирается однозначно («Калуга, Калужская область, с. Росва…» даёт
#: «Росва» вместо «Калуга»).
ROLE_LOADING_CITY = "loading_city"
ROLE_UNLOADING_CITY = "unloading_city"

#: Планируемая дата погрузки отдельной колонкой (в бланках с шапкой).
#: В отличие от ROLE_DATE («Дата» — заявка/рейс) это именно подача.
ROLE_LOADING_DATE = "loading_date"

#: Порядок ролей в интерфейсе (и в подписи раскладки).
ROLES: Tuple[str, ...] = (
    ROLE_VIN, ROLE_MODEL, ROLE_TRIM, ROLE_LOADING, ROLE_UNLOADING, ROLE_DATE,
    ROLE_DRIVER, ROLE_PLATE, ROLE_LOADING_NAME, ROLE_UNLOADING_NAME,
    ROLE_UNLOADING_DATE, ROLE_SALON_INN, ROLE_LOADING_CITY,
    ROLE_UNLOADING_CITY, ROLE_LOADING_DATE,
)

#: Роли, которые попадают в план импорта (их можно выбрать в диалоге).
IMPORT_ROLES: Tuple[str, ...] = (
    ROLE_VIN, ROLE_MODEL, ROLE_TRIM, ROLE_LOADING, ROLE_UNLOADING, ROLE_DATE,
    ROLE_LOADING_NAME, ROLE_UNLOADING_NAME, ROLE_UNLOADING_DATE,
    ROLE_SALON_INN, ROLE_LOADING_CITY, ROLE_UNLOADING_CITY, ROLE_LOADING_DATE,
)

#: Роли, которые вправе предложить ИИ-подсказка. Город и дату погрузки
#: она не назначает: по значениям их не отличить от прочих текстовых
#: колонок, а ошибочный «город» испортил бы маршрут. Их роль известна
#: только из шапки.
AI_ROLES: Tuple[str, ...] = tuple(
    role for role in IMPORT_ROLES
    if role not in (ROLE_LOADING_CITY, ROLE_UNLOADING_CITY, ROLE_LOADING_DATE)
)

#: Человекочитаемые названия ролей (для диалога и замечаний).
ROLE_TITLES: Dict[str, str] = {
    ROLE_VIN: "VIN-код",
    ROLE_MODEL: "Марка/Модель",
    ROLE_TRIM: "Комплектация",
    ROLE_LOADING: "Место погрузки",
    ROLE_UNLOADING: "Место выгрузки",
    ROLE_DATE: "Дата",
    ROLE_DRIVER: "Водитель",
    ROLE_PLATE: "Госномер",
    ROLE_LOADING_NAME: "Отправитель (салон)",
    ROLE_UNLOADING_NAME: "Получатель (салон)",
    ROLE_UNLOADING_DATE: "Дата выгрузки",
    ROLE_SALON_INN: "ИНН салона",
    ROLE_LOADING_CITY: "Город погрузки",
    ROLE_UNLOADING_CITY: "Город доставки",
    ROLE_LOADING_DATE: "Дата погрузки",
}

# ── Признаки значений ───────────────────────────────────────────────────────
#: VIN: 17 символов, латиница и цифры; I, O, Q по стандарту ISO 3779 не
#: используются. Регистр не важен — в файлах встречается и строчный VIN.
VIN_RE = re.compile(r"^[A-HJ-NPR-Z0-9]{17}$", re.IGNORECASE)
#: Дата в файлах — строка «04.12.2026» (может прийти из Excel как datetime,
#: тогда её уже привёл к строке reader.normalize_cell).
DATE_RE = re.compile(r"^\d{1,2}[.\-/]\d{1,2}[.\-/]\d{2,4}$")
#: Госномер: «К164УР790», «Р019МХ75», «Н039СО 190» — буква, три цифры, две
#: буквы, регион. Латиница тоже принимается: файлы набирают и так.
PLATE_RE = re.compile(
    r"^[АВЕКМНОРСТУХABCEHKMOPTXY]\s?\d{3}\s?"
    r"[АВЕКМНОРСТУХABCEHKMOPTXY]{2}\s?\d{2,3}$",
    re.IGNORECASE,
)
#: Адресные маркеры: по ним строка узнаётся как адрес, даже если это просто
#: «ТЛЦ "Белый Раст", Московская обл., …».
ADDRESS_MARKERS = re.compile(
    r"(обл|край|респ|г\.\s|город|ул\.|улица|ш\.|шоссе|д\.\s*\d|дом|пр-|проспект|"
    r"пер\.|переулок|тракт|проезд|наб\.|площадь|влад|влд|зд\.|здание|"
    r"строение|стр\.|корп|м\.р-н|г\.о\.|мкр|тер\.|кадастровый|"
    # МКАД и километры: «108820, МКАД, 44-й километр, д.1» — адрес выгрузки
    # в файлах оператора; без этих маркеров колонка не считалась адресом,
    # и выгрузка не попадала в импорт (ETRN-61).
    r"мкад|\bкилометр|\bкм\b)",
    re.IGNORECASE,
)
#: Наименование юрлица — не адрес: «ООО "ТЕРРА АВТО"», «ИП Хейгетян».
ORG_RE = re.compile(r"\b(ООО|ОАО|ЗАО|ПАО|НАО|АО|ИП)\b", re.IGNORECASE)
#: Склад или терминал в коде заказчика: «Chekhov 1 Osnovnoy sklad (avto)»,
#: «ТЛЦ "Белый Раст"», «Склад Пикино».
WAREHOUSE_RE = re.compile(r"sklad|склад|тлц|терминал|terminal", re.IGNORECASE)
#: Код салона из справочника: JMR-A048.
SALON_CODE_RE = re.compile(r"^JMR-[A-Za-z]\d{3}$", re.IGNORECASE)
#: ФИО водителя: три слова с заглавной буквы.
FIO_RE = re.compile(r"^[А-ЯЁ][а-яё\-]+\s+[А-ЯЁ][а-яё\-]+\s+[А-ЯЁ][а-яё\-]+$")
#: Число (код заявки, количество): цифры, необязательная дробная часть.
NUMBER_RE = re.compile(r"^\d+(?:[.,]\d+)?$")
#: Слова в марке/модели: латиница, кириллица, цифры, дефис, пробел.
#: Скобки — часть модели у заказчика: «EX5 EM-R (P145)» без них не
#: распознавалась, и в машинах оставалась пустая «Марка/Модель» (ETRN-63).
_MODEL_RE = re.compile(r"^[A-Za-zА-Яа-яЁё0-9][A-Za-zА-Яа-яЁё0-9 \-./()]{0,39}$")

#: Порог уверенности: колонка считается «своей» для признака.
ROLE_THRESHOLD = 0.6
#: Доля значения в колонке, выше которой соседняя колонка не считается
#: маркой/комплектацией (адрес, дата, ФИО, госномер, VIN).
FOREIGN_THRESHOLD = 0.3

#: Буквы типов колонок для подписи раскладки (одна буква на колонку).
KIND_VIN = "V"
KIND_ADDRESS = "A"
KIND_PLACE = "P"
KIND_DATE = "D"
KIND_PLATE = "N"
KIND_FIO = "F"
KIND_ORG = "O"
KIND_MODEL = "M"
KIND_INN = "I"
KIND_TEXT = "T"
KIND_EMPTY = "E"


@dataclass(frozen=True)
class ColumnProfile:
    """Профиль одной колонки: чем она заполнена."""

    index: int
    filled: int
    unique: int
    sample: str
    scores: Mapping[str, float] = field(default_factory=dict)

    def score(self, name: str) -> float:
        """Доля значений колонки, похожих на признак `name`."""
        return float(self.scores.get(name, 0.0))

    @property
    def kind(self) -> str:
        """Короткий тип колонки для подписи раскладки."""
        if not self.filled:
            return KIND_EMPTY
        if self.score("vin") >= ROLE_THRESHOLD:
            return KIND_VIN
        if self.score("address") >= ROLE_THRESHOLD:
            return KIND_ADDRESS
        if self.score("place") >= ROLE_THRESHOLD:
            return KIND_PLACE
        if self.score("date") >= ROLE_THRESHOLD:
            return KIND_DATE
        if self.score("plate") >= ROLE_THRESHOLD:
            return KIND_PLATE
        if self.score("fio") >= ROLE_THRESHOLD:
            return KIND_FIO
        if self.score("org") >= ROLE_THRESHOLD:
            return KIND_ORG
        if self.score("inn") >= ROLE_THRESHOLD:
            return KIND_INN
        if self.score("model") >= ROLE_THRESHOLD:
            return KIND_MODEL
        return KIND_TEXT


# ── Признаки одного значения ────────────────────────────────────────────────

def is_vin(value: str) -> bool:
    """Значение похоже на VIN (17 символов, латиница и цифры)."""
    return bool(VIN_RE.match(str(value or "").strip()))


def is_date(value: str) -> bool:
    return bool(DATE_RE.match(str(value or "").strip()))


def is_plate(value: str) -> bool:
    return bool(PLATE_RE.match(str(value or "").strip()))


def is_org(value: str) -> bool:
    """Строка — наименование юрлица («ООО «Ромашка»», «ИП Хейгетян»)."""
    return bool(ORG_RE.search(str(value or "")))


def is_address(value: str) -> bool:
    """
    Строка — почтовый адрес.

    Длина проверяется вместе с маркерами: «г. Москва» — ещё не адрес точки,
    а «г. Москва, ул. Автозаводская, д. 23 к. 5» — адрес.
    """
    text = str(value or "").strip()
    return len(text) >= 20 and bool(ADDRESS_MARKERS.search(text))


def is_warehouse_code(value: str) -> bool:
    """Строка — код нашего склада/терминала, а не адрес."""
    return bool(WAREHOUSE_RE.search(str(value or "").strip()))


def is_salon_code(value: str) -> bool:
    """Строка — код салона из справочника (JMR-A048)."""
    return bool(SALON_CODE_RE.match(str(value or "").strip()))


def is_place(value: str) -> bool:
    """
    Строка — ЛЮБОЕ указание точки маршрута.

    Точка приходит в трёх видах, и все три равноправны: адрес, код нашего
    склада («Chekhov 1 Osnovnoy sklad (avto)») и код салона («JMR-A061»).
    Именно поэтому погрузку/выгрузку нельзя искать только по «адресу».
    """
    text = str(value or "").strip()
    return is_address(text) or is_warehouse_code(text) or is_salon_code(text)


def is_fio(value: str) -> bool:
    return bool(FIO_RE.match(str(value or "").strip()))


def is_number(value: str) -> bool:
    return bool(NUMBER_RE.match(str(value or "").strip()))


def is_inn(value: str) -> bool:
    """
    Значение похоже на ИНН организации (10) или ИП (12) — с контрольными.

    Проверяется не только длина: номер заявки из десяти цифр ИНН не станет,
    поэтому у колонки с ИНН не бывает ложных срабатываний на код клиента.
    """
    text = str(value or "").strip()
    if not text or any(char.isalpha() for char in text):
        return False
    digits = re.sub(r"\D", "", text)
    return len(digits) in (10, 12) and inn_checksum_ok(digits)


def is_model_like(value: str) -> bool:
    """
    Строка похожа на марку/модель/комплектацию автомобиля.

    Отсекаются служебные значения: адрес, дата, ФИО, госномер, юрлицо, VIN,
    одно число. Остаётся короткий текст из букв и цифр — «S9», «GS8IIFL»,
    «SX Premium», «JETOUR DASHING», «Volvo».
    """
    text = str(value or "").strip()
    if not text or len(text) > 40:
        return False
    if not any(char.isalpha() for char in text):
        return False
    if is_number(text) or is_date(text) or is_vin(text) or is_plate(text):
        return False
    if is_org(text) or is_address(text) or is_fio(text) or is_place(text):
        return False
    return bool(_MODEL_RE.match(text))


#: Пары «признак → проверка». Порядок = приоритет в подписи раскладки.
CHECKS: Dict[str, object] = {
    "vin": is_vin,
    "address": is_address,
    "place": is_place,
    "warehouse": is_warehouse_code,
    "salon": is_salon_code,
    "date": is_date,
    "plate": is_plate,
    "fio": is_fio,
    "org": is_org,
    "inn": is_inn,
    "model": is_model_like,
    "number": is_number,
}


def profile_column(index: int, values: Sequence[str]) -> ColumnProfile:
    """Считает профиль одной колонки (доли по каждому признаку)."""
    filled = [str(value).strip() for value in values if str(value).strip()]
    total = len(filled)
    if not total:
        return ColumnProfile(index=index, filled=0, unique=0, sample="")

    scores: Dict[str, float] = {}
    for name, check in CHECKS.items():
        matched = sum(1 for value in filled if check(value))  # type: ignore[operator]
        scores[name] = matched / total

    return ColumnProfile(
        index=index,
        filled=total,
        unique=len(set(filled)),
        sample=filled[0],
        scores=scores,
    )


def profile_columns(sheet: Sheet) -> List[ColumnProfile]:
    """Профили всех колонок таблицы (порядок — слева направо)."""
    return [profile_column(index, sheet.column(index))
            for index in range(sheet.width)]


def layout_signature(profiles: Iterable[ColumnProfile]) -> str:
    """
    Подпись раскладки: по букве типа на каждую колонку.

    Две выгрузки одного заказчика дают одну подпись — по ней находится
    сохранённая раскладка (см. `layout_store.py`). Подпись НЕ содержит
    данных: только типы колонок, поэтому её можно хранить и логировать.
    """
    return "".join(profile.kind for profile in profiles)


# ── Определение ролей ───────────────────────────────────────────────────────

def _vin_column(profiles: Sequence[ColumnProfile]) -> int:
    """
    Колонка VIN: та, где VIN БОЛЬШЕ ВСЕГО по счёту.

    Порог «доля от заполненных» здесь не годится: в файле со сдвинутой
    строкой («Новая таблица (6).xlsx») одна строка из семи лежит иначе, а в
    маленьком файле из двух строк доля падает до 0.5. Считаем АБСОЛЮТНОЕ
    число: 17-символьный VIN по стандарту в других графах не встречается, а
    перепутать его с адресом или датой нельзя.
    """
    best_index, best_count = -1, 0
    for column in profiles:
        count = round(column.score("vin") * column.filled)
        if count > best_count:
            best_index, best_count = column.index, count
    return best_index


def _best(columns: Sequence[ColumnProfile], taken: Sequence[int],
          name: str, threshold: float) -> int:
    """
    Колонка с самой высокой долей признака `name`.

    При равенстве выбирается ЛЕВАЯ: в файлах «одинаковых» колонок (две даты,
    два адреса) смысловая лежит раньше — дата погрузки перед датой выгрузки.
    """
    best_index = -1
    best_score = 0.0
    for column in columns:
        if column.index in taken or not column.filled:
            continue
        score = column.score(name)
        if score < threshold:
            continue
        if score > best_score:
            best_index = column.index
            best_score = score
    return best_index


def _columns_with(profiles: Sequence[ColumnProfile], taken: Sequence[int],
                  name: str) -> List[int]:
    """Колонки с признаком `name`, ещё не занятые другими ролями."""
    return [
        column.index for column in profiles
        if column.index not in taken and column.filled
        and column.score(name) >= ROLE_THRESHOLD
    ]


def _assign_places(profiles: Sequence[ColumnProfile], roles: Dict[str, int],
                   taken: List[int]) -> None:
    """
    Роли мест: адреса главнее кодов, но код склада — это погрузка.

    Правила (проверены на файлах оператора):

      * адресные колонки решают: левая — погрузка, правая — выгрузка
        («слева грузим, справа выгружаем»), буквы колонок в файлах разные;
      * код нашего склада («Chekhov 1 Osnovnoy sklad (avto)» — заказчик
        пишет его латиницей) это МЕСТО ПОГРУЗКИ, где бы колонка ни стояла;
      * код салона (JMR-A203) — это НЕ погрузка: салон стоит на стороне
        выгрузки (в справочнике такие коды у салонов выгрузки);
      * прочий код (VR-139) местом не считается вовсе.

    Из-за смешения этих кодов в рейсе Турбина погрузкой становился
    «JMR-A203», а настоящий адрес погрузки (колонка F) уезжал в выгрузку.
    """
    addresses = _columns_with(profiles, taken, "address")
    places = _columns_with(profiles, taken, "place")
    warehouses = _columns_with(profiles, taken, "warehouse")
    salons = [index for index in _columns_with(profiles, taken, "salon")
              if index not in warehouses]
    codes = [index for index in places if index not in addresses
             and index not in warehouses and index not in salons]

    if len(addresses) >= 2:
        loading, unloading = addresses[0], addresses[-1]
    elif len(addresses) == 1:
        address = addresses[0]
        # Колонка «смешанного места»: в одной строке адрес склада, в другой —
        # его код (так устроен файл (1): первая строка адресом, остальные
        # кодом «Chekhov 1 …»). Это тот же склад — значит погрузка.
        mixed_left = [
            index for index in codes if index < address
            and (profiles[index].score("address") > 0
                 or profiles[index].score("warehouse") > 0)
        ]
        if warehouses:
            # Наш склад — это всегда начало маршрута, даже если адрес левее.
            loading, unloading = warehouses[0], address
        elif mixed_left:
            loading, unloading = mixed_left[-1], address
        elif salons:
            # Код салона — сторона выгрузки: адрес из файла — погрузка.
            loading, unloading = address, salons[0]
        else:
            # Код непонятного вида (VR-139) местом не считается: решает адрес.
            loading, unloading = address, -1
    else:
        loading = warehouses[0] if warehouses else (
            codes[0] if codes else -1
        )
        unloading = salons[0] if salons else (
            codes[1] if len(codes) > 1 else -1
        )

    if loading < 0:
        return
    roles[ROLE_LOADING] = loading
    taken.append(loading)
    if unloading >= 0 and unloading != loading:
        roles[ROLE_UNLOADING] = unloading
        taken.append(unloading)


def _assign_point_names(profiles: Sequence[ColumnProfile], roles: Dict[str, int],
                        taken: List[int]) -> None:
    """
    Наименование салона — из колонки с юрлицом рядом с местом.

    Приоритет — ВЫГРУЗКА: в файлах заказчиков рядом с адресами стоит салон,
    КУДА везут машины (оператор: «ООО "МТМ-АВТО" и "ТД АРМАДА-АВТО" — это
    наименования салонов, куда везут»). Колонка юрлица может стоять между
    адресом погрузки и выгрузки — при равной близости это всё равно
    получатель, а не отправитель.
    """
    loading = roles.get(ROLE_LOADING, -1)
    unloading = roles.get(ROLE_UNLOADING, -1)

    def near(index: int, place: int) -> bool:
        return place >= 0 and abs(index - place) <= 2

    org_columns = _columns_with(profiles, taken, "org")
    for index in org_columns:
        if near(index, unloading):
            roles[ROLE_UNLOADING_NAME] = index
            taken.append(index)
            return
    for index in org_columns:
        if near(index, loading):
            roles[ROLE_LOADING_NAME] = index
            taken.append(index)
            return

    # Запасной путь: юрлицо есть, но лежит не рядом с точками маршрута.
    if org_columns:
        roles[ROLE_UNLOADING_NAME] = org_columns[0]
        taken.append(org_columns[0])


def detect_roles(profiles: Sequence[ColumnProfile]) -> Dict[str, int]:
    """
    Роли колонок по содержимому.

    Порядок назначения важен:
      1. VIN — самый надёжный признак (17 символов);
      2. водитель и госномер — чтобы их НЕ принять за марку;
      3. ИНН салона — по контрольным цифрам; колонка цифр иначе попала бы
         в «дату» или в мусор;
      4. даты: первая (левее) — «Дата» (заявка/рейс), вторая — «Дата
         выгрузки». Раньше роль была одна, и в неё попадала дата заявки;
      5. места — по АДРЕСАМ: левый адрес погрузка, правый выгрузка. Коды
         складов и салонов роли места не получают, если есть адреса
         (`_assign_places`);
      6. наименования салонов — по соседству с адресом (`_assign_point_names`);
      7. марка/модель: колонка РЯДОМ с VIN (слева или справа) и
         комплектация — следующая за ней.

    Возвращает {роль: номер колонки}; отсутствующей роли в словаре нет.
    """
    roles: Dict[str, int] = {}
    taken: List[int] = []

    def assign(role: str, index: int) -> None:
        if index >= 0:
            roles[role] = index
            taken.append(index)

    assign(ROLE_VIN, _vin_column(profiles))
    assign(ROLE_DRIVER, _best(profiles, taken, "fio", ROLE_THRESHOLD))
    assign(ROLE_PLATE, _best(profiles, taken, "plate", ROLE_THRESHOLD))
    assign(ROLE_SALON_INN, _best(profiles, taken, "inn", ROLE_THRESHOLD))

    # Две даты — две роли. Порядок слева направо: «Дата» (заявка/рейс),
    # затем «Дата выгрузки». При одной дате вторая роль просто не появляется.
    dates = _columns_with(profiles, taken, "date")
    if dates:
        assign(ROLE_DATE, dates[0])
    if len(dates) > 1:
        assign(ROLE_UNLOADING_DATE, dates[1])

    # Места и наименования салонов — после дат: иначе «дата» могла бы
    # занять колонку, которая выглядит и как место.
    _assign_places(profiles, roles, taken)
    _assign_point_names(profiles, roles, taken)

    vin_index = roles.get(ROLE_VIN, -1)
    if vin_index >= 0:
        for position in (vin_index + 1, vin_index - 1):
            if not 0 <= position < len(profiles) or position in taken:
                continue
            column = profiles[position]
            if not column.filled:
                continue
            if any(column.score(name) > FOREIGN_THRESHOLD
                   for name in ("address", "date", "fio", "plate", "vin",
                                "org", "place")):
                continue
            assign(ROLE_MODEL, position)
            second = position + 1
            if 0 <= second < len(profiles) and second not in taken:
                candidate = profiles[second]
                if candidate.filled and not any(
                    candidate.score(name) > FOREIGN_THRESHOLD
                    for name in ("address", "date", "fio", "plate", "vin",
                                 "org", "place")
                ):
                    assign(ROLE_TRIM, second)
            break

    return roles


# ── Шапка таблицы ───────────────────────────────────────────────────────────
#: Сколько первых строк листа просматриваем в поисках шапки.
HEADER_SCAN_ROWS = 15
#: Сколько подписей должно узнать в строке, чтобы считать её шапкой.
HEADER_MIN_LABELS = 3

#: Подписи колонок → роль. Сравнение ТОЧНОЕ после нормализации (регистр,
#: «ё», пробелы, точки/двоеточия). Поэтому «Марка автовоза», «Номер
#: автовоза», «Дата выдачи паспорта» не путаются с «Марка», «Модель» и
#: «Дата»: шапка называет и служебные колонки, которые импорт не переносит.
HEADER_LABELS: Dict[str, str] = {
    "vin": ROLE_VIN,
    "вин": ROLE_VIN,
    "вин-код": ROLE_VIN,
    "vin-код": ROLE_VIN,
    "марка": ROLE_MODEL,
    "марка автомобиля": ROLE_MODEL,
    "марка тс": ROLE_MODEL,
    "марка/модель": ROLE_MODEL,
    "модель": ROLE_TRIM,
    "модель автомобиля": ROLE_TRIM,
    "комплектация": ROLE_TRIM,
    "комплектация автомобиля": ROLE_TRIM,
    "пункт погрузки": ROLE_LOADING,
    "место погрузки": ROLE_LOADING,
    "адрес погрузки": ROLE_LOADING,
    "пункт загрузки": ROLE_LOADING,
    "место загрузки": ROLE_LOADING,
    "адрес загрузки": ROLE_LOADING,
    "пункт разгрузки": ROLE_UNLOADING,
    "место разгрузки": ROLE_UNLOADING,
    "адрес разгрузки": ROLE_UNLOADING,
    "пункт выгрузки": ROLE_UNLOADING,
    "место выгрузки": ROLE_UNLOADING,
    "адрес выгрузки": ROLE_UNLOADING,
    "пункт доставки": ROLE_UNLOADING,
    "место доставки": ROLE_UNLOADING,
    "адрес доставки": ROLE_UNLOADING,
    "город погрузки": ROLE_LOADING_CITY,
    "город загрузки": ROLE_LOADING_CITY,
    "город доставки": ROLE_UNLOADING_CITY,
    "город выгрузки": ROLE_UNLOADING_CITY,
    "город разгрузки": ROLE_UNLOADING_CITY,
    "отправитель": ROLE_LOADING_NAME,
    "грузоотправитель": ROLE_LOADING_NAME,
    "наименование отправителя": ROLE_LOADING_NAME,
    "получатель": ROLE_UNLOADING_NAME,
    "грузополучатель": ROLE_UNLOADING_NAME,
    "наименование получателя": ROLE_UNLOADING_NAME,
    "дилер": ROLE_UNLOADING_NAME,
    "дата": ROLE_DATE,
    "дата заявки": ROLE_DATE,
    "дата рейса": ROLE_DATE,
    "планируемая дата погрузки": ROLE_LOADING_DATE,
    "дата погрузки": ROLE_LOADING_DATE,
    "дата загрузки": ROLE_LOADING_DATE,
    "планируемая дата выгрузки": ROLE_UNLOADING_DATE,
    "дата выгрузки": ROLE_UNLOADING_DATE,
    "планируемая дата разгрузки": ROLE_UNLOADING_DATE,
    "дата разгрузки": ROLE_UNLOADING_DATE,
    "дата доставки": ROLE_UNLOADING_DATE,
    "инн салона": ROLE_SALON_INN,
    "инн получателя": ROLE_SALON_INN,
}


def header_key(value: str) -> str:
    """
    Ключ подписи колонки: регистр, «ё», пробелы и краевые знаки не важны.

    «Планируемая дата\\n погрузки», «планируемая дата погрузки:» и
    «Планируемая  дата  погрузки» — одна подпись. Внутренние знаки
    (дефис в «VIN-код», «/» в «Марка/Модель») сохраняются, поэтому
    «Марка автовоза» не становится «Маркой».
    """
    text = " ".join(
        str(value or "").replace("ё", "е").replace("Ё", "Е").lower().split()
    )
    return text.strip(" .:;,")


def _row_header_roles(row: Sequence[str]) -> Dict[str, int]:
    """Роли, названные подписями одной строки (первая колонка побеждает)."""
    roles: Dict[str, int] = {}
    for index, value in enumerate(row):
        role = HEADER_LABELS.get(header_key(value))
        if role and role not in roles:
            roles[role] = index
    return roles


def find_header(sheet: Sheet) -> Tuple[int, Dict[str, int]]:
    """
    Ищет строку шапки в первых строках листа.

    Возвращает (номер строки, {роль: колонка}); (-1, {}) — шапки нет.
    Шапкой считается строка, где узнано не меньше `HEADER_MIN_LABELS`
    подписей и есть хотя бы одна из ключевых: VIN, погрузка или выгрузка.
    Иначе это обычная таблица без шапки — её роли ищутся по содержимому.
    """
    best_index: int = -1
    best_roles: Dict[str, int] = {}
    for index, row in enumerate(sheet.rows[:HEADER_SCAN_ROWS]):
        roles = _row_header_roles(row)
        if len(roles) > len(best_roles):
            best_index, best_roles = index, roles
    if len(best_roles) < HEADER_MIN_LABELS:
        return -1, {}
    if not any(role in best_roles
               for role in (ROLE_VIN, ROLE_LOADING, ROLE_UNLOADING)):
        return -1, {}
    return best_index, best_roles


def detect_sheet_roles(sheet: Sheet,
                       profiles: Optional[Sequence[ColumnProfile]] = None
                       ) -> Dict[str, int]:
    """
    Роли колонок листа: шапка главнее догадки по содержимому.

    Если в листе есть узнаваемая шапка, роль каждой подписанной колонки
    берётся из подписи («Пункт погрузки» — погрузка, «Пункт разгрузки» —
    выгрузка, «Дилер» — получатель). Догадка по содержимому остаётся
    только для колонок БЕЗ подписи: в файлах без шапки она работает как
    раньше, а в файле с шапкой не может перебить явное название.

    Зачем: в форме «ЗАЯВКА на перевозку автомобилей» адрес выгрузки стоит
    левее прописки водителя, а рядом с погрузкой есть юрлицо «Дилера» —
    по содержимому выгрузкой становилась прописка, а получателем —
    «Пункт разгрузки». Шапка снимает эту неоднозначность.
    """
    columns = list(profiles) if profiles is not None else profile_columns(sheet)
    content = detect_roles(columns)
    header_row, header = find_header(sheet)
    if header_row < 0:
        return content

    claimed = set(header.values())
    result: Dict[str, int] = {}
    for role, index in content.items():
        if role in header or index in claimed:
            continue
        # Колонка с подписью, которую импорт не переносит (водитель,
        # паспорт, прицеп, ставка…), роль по догадке не получает: шапка
        # уже сказала, что это за колонка.
        if 0 <= index < sheet.width and header_key(sheet.text(header_row, index)):
            continue
        result[role] = index
    result.update(header)
    return result


def saved_layout_conflicts_with_header(saved_roles: Mapping[str, int],
                                       saved_version: int,
                                       header_roles: Mapping[str, int]) -> bool:
    """
    Старая сохранённая раскладка противоречит явной шапке файла.

    Раскладки, сохранённые ДО правил с шапкой (версия ниже `LAYOUT_VERSION`),
    могли закрепить ошибочные роли: у формы «ЗАЯВКА на перевозку
    автомобилей» выгрузкой была сохранена прописка водителя. Если такая
    раскладка расходится с подписями колонок — она устарела, роли
    пересчитываются по шапке. Раскладка новой версии — осознанная правка
    оператора, её уважаем даже при расхождении с шапкой.
    """
    if not header_roles:
        return False
    try:
        version = int(saved_version or 0)
    except (TypeError, ValueError):
        version = 0
    if version >= LAYOUT_VERSION:
        return False
    return any(saved_roles.get(role) != index
               for role, index in header_roles.items())


def saved_layout_is_stale(roles: Mapping[str, int],
                          profiles: Sequence[ColumnProfile]) -> bool:
    """
    Сохранённая раскладка противоречит содержимому файла.

    До ETRN-49 импорт мог сохранить ошибочные роли: погрузкой становился код
    салона (`JMR-Axxx`) или обычный код, а адрес погрузки уезжал в выгрузку.
    Подпись файла (типы колонок) при этом не менялась — поэтому «выученная»
    раскладка применяла ту же ошибку к каждому следующему файлу.

    Очевидные противоречия (только они — остальное уважаем как правку
    оператора):
      * погрузкой назначен код салона — салон не бывает началом маршрута;
      * выгрузкой назначен код нашего склада;
      * роль места назначена колонке без адреса, склада и салона, хотя в
        файле адреса есть (значит, это случайный код вроде VR-139).
    """
    def column(role: str) -> Optional[ColumnProfile]:
        index = roles.get(role, -1)
        if not isinstance(index, int) or not 0 <= index < len(profiles):
            return None
        return profiles[index]

    has_addresses = any(
        column.filled and column.score("address") >= ROLE_THRESHOLD
        for column in profiles
    )

    # Раскладка без мест при адресах в файле бесполезна: так выглядела
    # сохранённая раскладка, где подсказка ИИ назвала адреса
    # «наименованиями» и вытеснила погрузку/выгрузку.
    if has_addresses and ROLE_LOADING not in roles and ROLE_UNLOADING not in roles:
        return True

    # «Наименование» на адресной колонке — та же ошибка, но частичная.
    for name_role in (ROLE_LOADING_NAME, ROLE_UNLOADING_NAME):
        target = column(name_role)
        if (target is not None
                and target.score("address") >= ROLE_THRESHOLD
                and target.score("org") < ROLE_THRESHOLD):
            return True

    # Погрузкой назван салон-получатель: колонка юрлица стоит рядом с
    # выгрузкой, но записана в loading_name (ошибка ETRN-50; оператор:
    # «это наименования салонов, КУДА везут»). Пересчитываем.
    loading_name = column(ROLE_LOADING_NAME)
    unloading_column = column(ROLE_UNLOADING)
    if (loading_name is not None and unloading_column is not None
            and abs(roles.get(ROLE_LOADING_NAME, -1)
                    - roles.get(ROLE_UNLOADING, -1)) <= 2
            and loading_name.score("org") >= ROLE_THRESHOLD):
        return True

    def weak(column: Optional[ColumnProfile]) -> bool:
        if column is None:
            return False
        return not (
            column.score("address") >= ROLE_THRESHOLD
            or column.score("warehouse") >= ROLE_THRESHOLD
            or column.score("salon") >= ROLE_THRESHOLD
        )

    loading = column(ROLE_LOADING)
    if loading is not None:
        if (loading.score("salon") >= ROLE_THRESHOLD
                and loading.score("warehouse") < ROLE_THRESHOLD):
            return True
        if has_addresses and weak(loading):
            return True

    unloading = column(ROLE_UNLOADING)
    if unloading is not None:
        if (unloading.score("warehouse") >= ROLE_THRESHOLD
                and unloading.score("address") < ROLE_THRESHOLD):
            return True
        if has_addresses and weak(unloading):
            return True
    return False


def roles_are_valid(roles: Mapping[str, int], width: int) -> bool:
    """
    Роли пригодны для таблицы такой ширины.

    Сохранённая раскладка применяется только если её колонки существуют и не
    повторяются: иначе правка формата заказчиком молча перепутала бы VIN с
    адресом.
    """
    used: List[int] = []
    for role, index in roles.items():
        if role not in ROLES:
            return False
        if not isinstance(index, int) or not 0 <= index < width:
            return False
        if index in used:
            return False
        used.append(index)
    return True


def describe_roles(roles: Mapping[str, int]) -> str:
    """
    Подпись ролей для журнала и диалога: «VIN=2, модель=3, погрузка=5».

    Номер колонки человеческий (с единицы), как в Excel.
    """
    parts = [f"{ROLE_TITLES.get(role, role)}={index + 1}"
             for role, index in sorted(roles.items(), key=lambda item: item[1])]
    return ", ".join(parts)


__all__ = [
    "ADDRESS_MARKERS",
    "AI_ROLES",
    "CHECKS",
    "DATE_RE",
    "FOREIGN_THRESHOLD",
    "HEADER_LABELS",
    "HEADER_MIN_LABELS",
    "HEADER_SCAN_ROWS",
    "IMPORT_ROLES",
    "ColumnProfile",
    "ROLES",
    "ROLE_DATE",
    "ROLE_DRIVER",
    "ROLE_LOADING",
    "ROLE_LOADING_CITY",
    "ROLE_LOADING_DATE",
    "ROLE_LOADING_NAME",
    "ROLE_MODEL",
    "ROLE_PLATE",
    "ROLE_SALON_INN",
    "ROLE_THRESHOLD",
    "ROLE_TITLES",
    "ROLE_TRIM",
    "ROLE_UNLOADING",
    "ROLE_UNLOADING_CITY",
    "ROLE_UNLOADING_DATE",
    "ROLE_UNLOADING_NAME",
    "ROLE_VIN",
    "VIN_RE",
    "describe_roles",
    "detect_roles",
    "detect_sheet_roles",
    "find_header",
    "header_key",
    "is_address",
    "is_date",
    "is_fio",
    "is_inn",
    "is_model_like",
    "is_number",
    "is_org",
    "is_place",
    "is_plate",
    "is_salon_code",
    "is_vin",
    "is_warehouse_code",
    "layout_signature",
    "profile_column",
    "profile_columns",
    "roles_are_valid",
    "saved_layout_conflicts_with_header",
    "saved_layout_is_stale",
]
