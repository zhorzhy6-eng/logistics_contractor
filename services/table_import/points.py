#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Точка маршрута: как значение из файла превращается в запись справочника.

Задача, которую решает модуль
-----------------------------
Один и тот же склад каждый заказчик пишет по-своему:

    «Chekhov 1 Osnovnoy sklad (avto)»   — код склада латиницей,
    «Московская область, г Чехов, д Люторецкое, …» — полный адрес,
    «JMR-A061»                          — код салона из справочника,
    «ТЛЦ "Белый Раст", Московская обл., …» — название + адрес.

В программе все они уже есть в справочнике адресов — как записи
«погрузка»/«выгрузка» (618 записей в рабочей базе). Поэтому значение из файла
не «переписывается в форму как есть», а ИЩЕТСЯ в справочнике:

  1. код салона `JMR-A061` — точное совпадение по полю `salon_code`;
  2. адрес — сравнение по словам (индекс и номер дома не решают: их пишут
     по-разному), порог уверенности;
  3. код склада («Chekhov 1 Osnovnoy sklad (avto)») — из кода выделяется
     НАЗВАНИЕ МЕСТА латиницей и переводится в кириллицу (`Chekhov` →
     «Чехов», `Kuchino` → «Кучино»), после чего ищется запись, у которой это
     место есть в городе или адресе.

Ничего не находится → точка остаётся как введена (адрес = то, что было в
файле), а в плане появляется замечание: в диалоге импорта это видно и
правится руками. Такую точку затем ДОБАВЛЯЕТ в справочник отдельный сервис
(`salons.py`) — сам разбор в базу не пишет.

Сверка адреса со справочником — СТРОГАЯ (нормализованное равенство, см.
`address_key`): «похожий» адрес не подменяется чужим, иначе в договор и в
ЭТрН уезжает другой салон. Приблизительное сходство (`address_similarity`)
осталось только для кодов склада и названий мест, где точного адреса нет.

Город для маршрута берётся в таком порядке: `salon_city` → `city` (если это
не улица и не район) → населённый пункт из адреса → название места из кода.
Города справочника заполнены не везде и не всегда верно (в рабочей базе 63
записи из 324 имеют в `city` «Санкт-», «Оренбургская», название улицы), поэтому
одно поле — не источник истины.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from core.utils.address_utils import NOT_CITY, settlement_from_address
from services.table_import.columns import is_address

logger = logging.getLogger("services.table_import.points")

# ── Как точка найдена (для диалога и замечаний) ─────────────────────────────
HOW_ADDRESS = "адрес"
HOW_STRICT = "адрес (точно)"
HOW_SALON_CODE = "код салона"
HOW_WAREHOUSE = "код склада"
HOW_NOT_FOUND = "не найдено"
HOW_EMPTY = "пусто"

#: Тип точки в справочнике.
POINT_LOADING = "loading"
POINT_UNLOADING = "unloading"

#: Порог совпадения адреса по словам: ниже — это уже другой адрес.
ADDRESS_THRESHOLD = 0.6
#: Порог уверенного совпадения (в диалоге подсвечивается как надёжное).
ADDRESS_CONFIDENT = 0.75
#: Доля слов КОРОТКОГО адреса, которая должна найтись в длинном.
#: Короткие адреса в справочнике («г. Ставрополь, ул. Октябрьская д.204»)
#: дают низкое объединение слов с полным адресом из файла, хотя это один и
#: тот же адрес. Правило включается от ДВУХ слов (город + улица): запись из
#: одного слова («Кучино») по покрытию не сравнивается — иначе она совпала бы
#: с любым адресом, где это слово встретилось.
COVERAGE_SHARE = 0.8
COVERAGE_MIN_WORDS = 2

#: Код салона из справочника (JMR-A048).
SALON_CODE_RE = re.compile(r"^JMR-[A-Za-z]\d{3}$", re.IGNORECASE)

#: Слова латинского кода склада, которые не являются местом: «sklad»,
#: «avto», «osnovnoy», «warehouse», «terminal».
PLACE_STOP_WORDS = frozenset({
    "sklad", "склад", "avto", "авто", "avtomobil", "автомобиль", "osnovnoy",
    "основной", "osnovnoi", "tlc", "тлц", "terminal", "терминал", "warehouse",
    "glavny", "главный", "pervy", "первый", "vtory", "второй", "novy", "новый",
    "база", "baza", "площадка", "ploshchadka", "зона", "zona",
})

#: Кириллические «заглушки», которые не являются городом.
CITY_STOP_WORDS = frozenset({
    "ооо", "оао", "зао", "пао", "ао", "ип", "склад", "тлц", "терминал",
    "автомаг", "автомобиль", "авто", "владение", "влад",
})

#: Прилагательные-районы: «Одинцовский», «Ставропольский» — не город.
DISTRICT_ENDINGS = ("ский", "ская", "ской", "ское", "ского", "скому")

#: Улицы: если слово города стоит сразу после такого маркера, это улица.
STREET_MARKERS = (
    "ул", "улица", "ш", "шоссе", "пр", "проспект", "пр-т", "пр-кт", "пер",
    "переулок", "наб", "набережная", "пл", "площадь", "проезд", "тракт",
    "тер", "мкр", "д", "дом", "стр", "строение", "корп", "влад", "влд",
    "зд", "кадастровый",
)

#: Латинские диграфы → кириллица. Порядок важен: длинные раньше коротких,
#: иначе «Chekhov» распалось бы на «ч» + «е» + «к» + ….
_TRANSLIT_DIGRAPHS: Tuple[Tuple[str, str], ...] = (
    ("shch", "щ"), ("sch", "щ"), ("tch", "ч"), ("kh", "х"), ("zh", "ж"),
    ("ch", "ч"), ("sh", "ш"), ("ts", "ц"), ("tc", "ц"), ("yo", "ё"),
    ("jo", "ё"), ("yu", "ю"), ("ju", "ю"), ("ya", "я"), ("ja", "я"),
    ("ye", "е"), ("je", "е"), ("yi", "ый"), ("iy", "ий"), ("ii", "ий"),
    ("ay", "ай"), ("ey", "ей"), ("oy", "ой"), ("uy", "уй"),
)
_TRANSLIT_LETTERS: Dict[str, str] = {
    "a": "а", "b": "б", "v": "в", "g": "г", "d": "д", "e": "е", "z": "з",
    "i": "и", "k": "к", "l": "л", "m": "м", "n": "н", "o": "о", "p": "п",
    "r": "р", "s": "с", "t": "т", "u": "у", "f": "ф", "h": "х", "c": "к",
    "w": "в", "x": "кс", "y": "ы", "q": "к", "j": "й",
}

_WORD_RE = re.compile(r"[0-9a-zа-я]+")


@dataclass(frozen=True)
class DirectoryRecord:
    """Снимок записи справочника адресов (только нужные поля)."""

    id: Any
    point_type: str
    address: str
    name: str = ""
    city: str = ""
    salon_city: str = ""
    salon_code: str = ""
    usage: int = 0
    inn: str = ""

    def is_loading(self) -> bool:
        return self.point_type == POINT_LOADING


@dataclass(frozen=True)
class ResolvedPoint:
    """Как значение из файла превратилось в точку маршрута."""

    raw: str
    address: str
    name: str = ""
    city: str = ""
    record_id: Any = None
    how: str = HOW_NOT_FOUND
    score: float = 0.0
    #: Точки нет в справочнике — её нужно создать при переносе в форму.
    new: bool = False

    @property
    def found(self) -> bool:
        """Точка найдена в справочнике."""
        return self.how in (HOW_ADDRESS, HOW_STRICT, HOW_SALON_CODE,
                            HOW_WAREHOUSE)

    @property
    def confident(self) -> bool:
        """Совпадение надёжное (можно не проверять глазами)."""
        return self.found and self.score >= ADDRESS_CONFIDENT

    @property
    def address_or_raw(self) -> str:
        """Адрес для формы: найденный в справочнике или исходный текст."""
        return self.address or self.raw


def record_from_row(row: Mapping[str, Any]) -> DirectoryRecord:
    """Строка базы → снимок записи справочника."""
    return DirectoryRecord(
        id=row.get("id"),
        point_type=str(row.get("point_type") or ""),
        address=str(row.get("address") or "").strip(),
        name=str(row.get("salon_name") or "").strip(),
        city=str(row.get("city") or "").strip(),
        salon_city=str(row.get("salon_city") or "").strip(),
        salon_code=str(row.get("salon_code") or "").strip(),
        usage=int(row.get("usage_count") or 0),
        inn=str(row.get("salon_inn") or "").strip(),
    )


# ── Строгое сравнение адресов ──────────────────────────────────────────────

#: Пунктуация, которая не делает адрес другим: «г. Липецк» = «г Липецк»,
#: «стр. 22а» = «стр 22а».
_ADDRESS_PUNCT = re.compile(r"[«»\"'`.,;:()\[\]]+")
#: Маркеры населённого пункта — по ним видно, что слово за ними ГОРОД, а не
#: прилагательное-район («г Березовский» — город, «Березовский район» — нет).
_SETTLEMENT_WORDS = r"(?:г|город|пгт|рп|пос|с|п|д|аул|ст-ца|станица)"


def address_key(value: str) -> str:
    """
    Ключ адреса для СТРОГОГО сравнения: регистр, «ё», пунктуация, пробелы.

    «Липецкая область, г.о. город Липецк, ул. 50 лет НЛМК, стр. 22а»
    и «Липецкая область, г.о. город Липецк, ул 50 лет НЛМК, стр 22а» —
    один адрес; «Липецк, ул. 50 лет НЛМК, стр. 22б» — уже другой.
    Никакого «похоже на»: сравнение только на равенство.
    """
    text = str(value or "").casefold().replace("ё", "е")
    text = _ADDRESS_PUNCT.sub(" ", text)
    return " ".join(text.split())


def _find_strict(address: str, directory: Sequence[DirectoryRecord],
                 point_type: str) -> Optional[DirectoryRecord]:
    """Запись справочника с ТЕМ ЖЕ адресом (нормализованное равенство)."""
    key = address_key(address)
    if not key:
        return None
    best: Optional[DirectoryRecord] = None
    best_key: Tuple[int, int, int] = (-1, -1, -1)
    for record in directory:
        if address_key(record.address) != key:
            continue
        key_tuple = (
            1 if record.point_type == point_type else 0,
            1 if record.name else 0,
            int(record.usage or 0),
        )
        if key_tuple > best_key:
            best, best_key = record, key_tuple
    return best


def _is_nameless_terminal(record: DirectoryRecord, point_type: str) -> bool:
    """
    Запись справочника — НАШ терминал/склад без наименования.

    Так в базе заведены Белый Раст, Клин, Чехов, Кучино: адрес есть, имени
    нет. Для них имя точки берётся только из базы (пустое), а не из
    колонки «получатель» файла: салон выгрузки к погрузке не относится
    (ETRN-61, жалоба оператора про АВТОГЕРМЕС на месте «Белый Раст»).
    """
    return (point_type == POINT_LOADING
            and record.point_type == POINT_LOADING
            and not str(record.name or "").strip())


# ── Транслитерация и разбор кода склада ────────────────────────────────────

def transliterate(text: str) -> str:
    """
    Латинское написание русского места → кириллица.

    Это НЕ общий транслит-стандарт, а узнавание названий в кодах заказчиков:
    «Chekhov» → «Чехов», «Kuchino» → «Кучино», «Belyi Rast» → «Белый Раст»,
    «Vorsino» → «Ворсино». Точность важна только для сравнения с названиями
    из справочника, поэтому редкие сочетания разбираются «как получится».
    """
    value = str(text or "").strip().casefold()
    if not value:
        return ""

    result: List[str] = []
    index = 0
    length = len(value)
    while index < length:
        replaced = False
        for latin, cyrillic in _TRANSLIT_DIGRAPHS:
            chunk = value[index:index + len(latin)]
            if chunk == latin:
                result.append(cyrillic)
                index += len(latin)
                replaced = True
                break
        if replaced:
            continue
        char = value[index]
        result.append(_TRANSLIT_LETTERS.get(char, char))
        index += 1

    return "".join(result)


def place_names(code: str) -> List[str]:
    """
    Названия мест из кода склада: «Chekhov 1 Osnovnoy sklad (avto)» → [«чехов»].

    Слова-служебные («sklad», «avto») и числа выбрасываются, латиница
    переводится в кириллицу, регистр и «ё» снимаются.
    """
    text = str(code or "")
    if not text:
        return []

    # Код может быть уже кириллицей («ТЛЦ "Белый Раст"»): транслит не портит.
    tokens: List[str] = []
    for raw_token in _WORD_RE.findall(text.casefold()):
        if raw_token.isdigit():
            continue
        cyrillic = transliterate(raw_token) if _is_latin(raw_token) else raw_token
        cyrillic = cyrillic.replace("ё", "е")
        if len(cyrillic) < 3 or cyrillic in PLACE_STOP_WORDS:
            continue
        if cyrillic.isdigit():
            continue
        tokens.append(cyrillic)
    return tokens


def _is_latin(text: str) -> bool:
    """Слово набрано латиницей (хотя бы одна латинская буква)."""
    return bool(re.search(r"[a-z]", text))


# ── Сравнение адресов ──────────────────────────────────────────────────────

def address_words(value: str) -> set:
    """
    Значимые слова адреса для сравнения.

    Числа (индекс, дом) выбрасываются: «д. 18/2» и «зд.18/2» — один адрес, а
    «355047» в начале строки вообще не часть адреса. Слова короче трёх букв
    тоже: «д», «ул», «г».
    """
    words = set()
    for word in _WORD_RE.findall(str(value or "").casefold().replace("ё", "е")):
        if len(word) < 3 or word.isdigit():
            continue
        words.add(word)
    return words


#: Номер дома: «д. 23», «дом 204», «влд. 4», «стр. 1», «корп 5».
HOUSE_RE = re.compile(
    r"(?:^|[\s,;])(?:д|дом|влд|влад|зд|здание|стр|строение|корп|корпус)\.?\s*"
    r"(\d+(?:[а-яa-z])?(?:[/\-]\d+[а-яa-z]?)?)",
    re.IGNORECASE,
)
#: Номер дома без пометки: «…, ул. Октябрьская, 204» — число в конце адреса.
BARE_HOUSE_RE = re.compile(r"[,;]\s*(\d+(?:[а-яa-z])?(?:[/\-]\d+[а-яa-z]?)?)\s*$")


def _house_number(value: str) -> str:
    """
    Номер дома из адреса ('' — номера нет).

    Сначала ищется помеченный номер («д. 23»), затем — число в самом конце
    адреса после запятой («ул. Октябрьская, 204»). Индекс в начале строки
    номером дома не считается: он идёт до улицы, а не после.
    """
    text = str(value or "")
    match = HOUSE_RE.search(text)
    if match:
        return match.group(1).casefold()
    match = BARE_HOUSE_RE.search(text)
    if match:
        return match.group(1).casefold()
    return ""


def _houses_conflict(left: str, right: str) -> bool:
    """
    У адресов РАЗНЫЕ номера дома.

    Это главный признак «другой адрес»: в одном городе десятки салонов, и
    совпадающие слова «Московская область», «г. Ставрополь» дают высокое
    сходство, хотя улицы разные. Поэтому разные дома — сразу отказ.
    Сравнивается ПЕРВЫЙ номер: «д. 23 к. 5» и «д.23, корп 5» — один адрес.
    """
    first, second = _house_number(left), _house_number(right)
    if not first or not second:
        return False
    return first != second


def address_similarity(left: str, right: str) -> float:
    """
    Сходство двух адресов: 0..1.

    Считается по значимым словам, но с двумя поправками:

      * **разные номера дома** — сразу 0 (см. `_houses_conflict`): без этого
        «г. Ставрополь, ул. Октябрьская, 204» совпадал с «пр-кт Кулакова, 32»
        на 0.57 — города и края у них общие;
      * **короткий адрес из справочника** («г. Ставрополь, ул. Октябрьская
        д.204») против полного из файла («355047, Ставропольский край, …»)
        получает оценку по доле покрытия: все слова короткого адреса
        находятся в длинном. Включается от трёх слов, чтобы запись вида
        «Кучино» не совпала с любым адресом, где есть это слово.
    """
    first, second = address_words(left), address_words(right)
    if not first or not second:
        return 0.0
    if _houses_conflict(left, right):
        return 0.0

    common = first & second
    if not common:
        return 0.0

    jaccard = len(common) / len(first | second)
    shortest = min(len(first), len(second))
    if shortest >= COVERAGE_MIN_WORDS:
        coverage = len(common) / shortest
        if coverage >= COVERAGE_SHARE:
            return max(jaccard, 0.9 * coverage)
    return jaccard


def _sort_key(record: DirectoryRecord, score: float,
              point_type: str) -> Tuple[float, int, int, int]:
    """
    Порядок выбора записи при равном совпадении.

    1. Совпадение по адресу/месту важнее всего.
    2. Тот же тип точки (погрузка ищется среди погрузок).
    3. Запись с наименованием салона: имя нужно для бланка.
    4. Чаще используемая запись.
    """
    return (
        round(score, 3),
        1 if record.point_type == point_type else 0,
        1 if record.name else 0,
        record.usage,
    )


def _find_by_salon_code(code: str,
                        directory: Sequence[DirectoryRecord]) -> Optional[DirectoryRecord]:
    """Запись справочника по коду салона (JMR-A061)."""
    for record in directory:
        if record.salon_code and record.salon_code.casefold() == code.casefold():
            return record
    return None


def _find_by_address(address: str, directory: Sequence[DirectoryRecord],
                     point_type: str) -> Tuple[Optional[DirectoryRecord], float]:
    """Лучшая запись справочника по адресу (сравнение по словам)."""
    best: Optional[DirectoryRecord] = None
    best_key: Tuple[float, int, int, int] = (0.0, 0, 0, 0)
    for record in directory:
        score = address_similarity(address, record.address)
        if score < ADDRESS_THRESHOLD:
            continue
        key = _sort_key(record, score, point_type)
        if key > best_key:
            best, best_key = record, key
    return best, best_key[0]


def _find_by_place(names: Sequence[str], directory: Sequence[DirectoryRecord],
                   point_type: str) -> Tuple[Optional[DirectoryRecord], float]:
    """
    Запись справочника по названию места из кода склада.

    «чехов» ищется как отдельное слово в городе, городе салона или адресе.
    Точное совпадение с городом — 0.95, совпадение с адресом — 0.85,
    вхождение внутри слова — 0.7: этого хватает, чтобы отличить «Чехов» от
    «Чеховская», но не принять один склад за другой.
    """
    best: Optional[DirectoryRecord] = None
    best_key: Tuple[float, int, int, int] = (0.0, 0, 0, 0)
    for name in names:
        for record in directory:
            score = 0.0
            city = record.city.casefold().replace("ё", "е")
            salon_city = record.salon_city.casefold().replace("ё", "е")
            address = record.address.casefold().replace("ё", "е")
            words = address_words(record.address)
            if city == name or salon_city == name:
                score = 0.95
            elif name in words:
                score = 0.85
            elif name in address or name in city or name in salon_city:
                score = 0.7
            if score <= 0:
                continue
            key = _sort_key(record, score, point_type)
            if key > best_key:
                best, best_key = record, key
    return best, best_key[0]


# ── Город точки ────────────────────────────────────────────────────────────

def _is_street_word(address: str, word: str) -> bool:
    """
    Слово `word` стоит в адресе сразу после улицы/дома, а не как город.

    «ш. Космонавтов» — улица, «г. Чехов» — город. Именно из-за этого в
    справочнике встречаются города «космонавтов» и «санкт-».
    """
    value = str(address or "").casefold().replace("ё", "е")
    needle = str(word or "").casefold().replace("ё", "е")
    if not needle:
        return False
    for match in re.finditer(re.escape(needle), value):
        before = value[max(0, match.start() - 12):match.start()]
        if re.search(
            r"(?:^|[\s,;(])(?:" + "|".join(STREET_MARKERS) + r")\.?\s*$",
            before,
        ):
            return True
    return False


def _named_as_settlement(address: str, word: str) -> bool:
    """
    Слово стоит в адресе после маркера населённого пункта («г Березовский»).

    Нужно, чтобы отличить ГОРОД «Березовский» от района «Березовский»:
    прилагательное на «-ский» выглядит как район, и раньше такой город
    молча выпадал из маршрута (рейс Бондарева: «Чехов - Липецк, Омск,
    Новосибирск» без Березовского).
    """
    text = str(address or "").casefold().replace("ё", "е")
    target = str(word or "").casefold().replace("ё", "е").strip()
    if not text or not target:
        return False
    pattern = re.compile(
        rf"(?:^|[,\s]){_SETTLEMENT_WORDS}\.?\s+{re.escape(target)}(?=[,\s]|$)"
    )
    return bool(pattern.search(text))


def _sane_city(value: str, address: str = "") -> str:
    """
    Годится ли значение как город для маршрута.

    Отбрасываются пустое, обрывки («Санкт-», «Ростов-на-»), районы
    («Одинцовский»), служебные слова («склад», «ТЛЦ»), цифры и улицы.
    Исключение — прилагательное, которое в адресе стоит как населённый
    пункт: «г Березовский» — город, а не район.
    """
    city = str(value or "").strip()
    if len(city) < 3:
        return ""
    low = city.casefold().replace("ё", "е")
    if low in NOT_CITY or low in CITY_STOP_WORDS:
        return ""
    if city.endswith("-") or any(char.isdigit() for char in city):
        return ""
    if low.endswith(DISTRICT_ENDINGS) and not _named_as_settlement(address, low):
        return ""
    if address and _is_street_word(address, low):
        return ""
    return city


def _settlement_from_address(address: str) -> str:
    """
    Населённый пункт из адреса: «д. Хмели, ш. Космонавтов» → «Хмели».

    Разбор маркера («г.», «с.», «д.», «аул») — общий с договорами, он живёт в
    core.address_utils.settlement_from_address. Здесь добавляется проверка,
    годится ли найденное слово в город («ТЛЦ», «Склад» — не годятся).
    """
    candidate = settlement_from_address(address)
    return candidate if candidate and _sane_city(candidate) else ""


#: Частицы в дефисных названиях городов: «Ростов-на-Дону» пишется со
#: строчной, а не «Ростов-На-Дону».
_CITY_PARTICLES = frozenset({
    "на", "в", "во", "и", "у", "за", "под", "по", "к", "о", "об", "от", "до",
})

#: Маркер региона в адресе: после него без «г.» часто стоит город
#: («344064, Ростовская обл., Ростов-на-Дону, ул. Вавилова, 67 Д»).
_REGION_RE = re.compile(r"(?:обл\.?|область|край|респ\.?|республика)",
                        re.IGNORECASE)

#: Служебные слова, которые не город, а район/улица.
_NOT_CITY_PARTS = ("район", "р-н", "округ", "ул.", "улица", "шоссе", "ш.",
                   "проспект", "пр-т", "переулок", "пер.", "проезд", "дом",
                   "д.")


def _region_city(address: str) -> str:
    """
    Город из адреса без маркера «г.»: «Ростовская обл., Ростов-на-Дону, …».

    `settlement_from_address` ищет только «г.», «с.», «д.» и т. п. — адрес
    Ростова-на-Дону записан без них, и город выпадал из маршрута (ETRN-64).
    Берётся следующий сегмент после «обл./край/респ.», если это действительно
    город, а не район и не улица.
    """
    parts = [part.strip() for part in str(address or "").split(",")]
    for index, part in enumerate(parts[:-1]):
        if not _REGION_RE.search(part):
            continue
        candidate = parts[index + 1].strip()
        low = candidate.casefold()
        if not candidate or any(word in low for word in _NOT_CITY_PARTS):
            continue
        if any(char.isdigit() for char in candidate):
            continue
        candidate = re.sub(r"^(?:г\.?\s*|город\s+)", "", candidate,
                           flags=re.IGNORECASE).strip()
        if _sane_city(candidate, address):
            return candidate
    return ""


def city_of(record: Optional[DirectoryRecord], raw: str = "",
            names: Sequence[str] = ()) -> str:
    """
    Город точки для строки маршрута.

    Порядок: `salon_city` (там город салона из файла дилера — самый чистый
    источник) → `city` справочника → населённый пункт из адреса → название
    места из кода склада. Пустая строка — города нет, маршрут соберётся без
    него (в диалоге это видно).
    """
    if record is not None:
        address = record.address
        for value in (record.salon_city, record.city):
            city = _sane_city(value, address)
            if city:
                return _title_city(city)

        settlement = _settlement_from_address(address) or _region_city(address)
        if settlement:
            return _title_city(settlement)

    if raw:
        settlement = _settlement_from_address(raw) or _region_city(raw)
        if settlement:
            return _title_city(settlement)

    for name in names:
        if _sane_city(name):
            return _title_city(name)

    return ""


def _title_city(value: str) -> str:
    """
    Город с заглавных: «нижний новгород» → «Нижний Новгород».

    Снимается служебный префикс: в `salon_city` встречается «Г. Астрахань» и
    «город Пермь» — в маршруте это должно быть «Астрахань» и «Пермь».
    Дефисные названия: «ростов-на-дону» → «Ростов-на-Дону» (частицы «на»,
    «в», «и» остаются со строчной — ETRN-64).
    """
    text = " ".join(str(value or "").split())
    text = re.sub(r"^(?:г\.?\s*|город\s+)", "", text, flags=re.IGNORECASE).strip()
    if not text:
        return ""
    parts = []
    for word in text.split(" "):
        pieces = [piece for piece in word.split("-") if piece]
        parts.append("-".join(
            piece if index and piece.casefold() in _CITY_PARTICLES
            else piece[:1].upper() + piece[1:]
            for index, piece in enumerate(pieces)
        ))
    return " ".join(parts)


# ── Разрешение точки ───────────────────────────────────────────────────────

def resolve_point(raw: str, directory: Sequence[DirectoryRecord],
                  point_type: str = POINT_LOADING,
                  name_hint: str = "",
                  city_hint: str = "") -> ResolvedPoint:
    """
    Значение из файла → точка маршрута.

    :param raw: что стоит в ячейке файла (адрес, код склада или код салона);
    :param directory: записи справочника адресов (см. `directory.load_directory`);
    :param point_type: какой список справочника предпочитать при равном
        совпадении — `loading` для погрузки, `unloading` для выгрузки;
    :param name_hint: наименование получателя из файла (колонка «Получатель»).
        Если оно есть — печатается оно, а не имя из справочника.
    :param city_hint: город из отдельной колонки файла («Город погрузки» /
        «Город доставки»). Если он задан и годен, он важнее города,
        выведенного из адреса или записи справочника: заказчик прямо
        называет город маршрута.

    Адрес сверяется СТРОГО (`_find_strict`): похожий адрес не подменяется.
    Адреса нет в справочнике → точка возвращается как «новая» (`new=True`),
    чтобы при переносе в форму её можно было завести.
    """
    text = " ".join(str(raw or "").split())
    name = " ".join(str(name_hint or "").split())
    if not text:
        return ResolvedPoint(raw="", address="", how=HOW_EMPTY)

    # Город из отдельной колонки файла: он прямо назван заказчиком, поэтому
    # важнее выведенного из адреса («Росва» вместо «Калуга» — неверно).
    hint_city = ""
    if str(city_hint or "").strip():
        candidate = _sane_city(str(city_hint).strip())
        if candidate:
            hint_city = _title_city(candidate)

    if SALON_CODE_RE.match(text):
        record = _find_by_salon_code(text, directory)
        if record is not None:
            return ResolvedPoint(
                raw=text,
                address=record.address,
                name=name or record.name,
                city=hint_city or city_of(record, text),
                record_id=record.id,
                how=HOW_SALON_CODE,
                score=1.0,
            )
        return ResolvedPoint(raw=text, address=text, name=name,
                             how=HOW_NOT_FOUND, new=True)

    # Адрес: только строгое совпадение. «Похожий» адрес — это другой салон,
    # и подменять его нельзя: в договор и ЭТрН уехало бы чужое юрлицо.
    if is_address(text):
        record = _find_strict(text, directory, point_type)
        if record is not None:
            return ResolvedPoint(
                raw=text,
                address=record.address,
                # Имя получателя из файла важнее базы (Мэйджор, а не
                # «ТЕРРА АВТО»), НО у нашего терминала без имени в базе
                # подсказка из файла — это салон выгрузки (АВТОГЕРМЕС),
                # к погрузке он не относится (ETRN-61).
                name=("" if _is_nameless_terminal(record, point_type)
                      else name or record.name),
                city=hint_city or city_of(record, text),
                record_id=record.id,
                how=HOW_STRICT,
                score=1.0,
            )
        return ResolvedPoint(
            raw=text,
            address=text,
            name=name,
            city=hint_city or city_of(None, text),
            how=HOW_NOT_FOUND,
            new=True,
        )

    # Не адрес и не код салона: код склада или название места. Здесь адреса
    # в файле нет вовсе, поэтому работает поиск по словам (см. _find_by_place).
    record, score = _find_by_address(text, directory, point_type)
    if record is not None:
        return ResolvedPoint(
            raw=text,
            address=record.address,
            name=name or record.name,
            city=hint_city or city_of(record, text),
            record_id=record.id,
            how=HOW_ADDRESS,
            score=score,
        )

    # Адрес, которого нет в справочнике, НЕ разбирается по названиям мест:
    # иначе из «355047, Ставропольский край, …» выцепилось бы слово
    # «ставрополь» и точка уехала бы к первому салону этого города.
    names = place_names(text)
    if names:
        record, score = _find_by_place(names, directory, point_type)
        if record is not None:
            return ResolvedPoint(
                raw=text,
                address=record.address,
                name=name or record.name,
                city=hint_city or city_of(record, text, names),
                record_id=record.id,
                how=HOW_WAREHOUSE,
                score=score,
            )

    return ResolvedPoint(
        raw=text,
        address=text,
        name=name,
        city=hint_city or city_of(None, text, names),
        how=HOW_NOT_FOUND,
        new=True,
    )


def resolve_points(values: Iterable[str], directory: Sequence[DirectoryRecord],
                   point_type: str = POINT_LOADING) -> List[ResolvedPoint]:
    """Разрешает последовательность значений (повторные ищутся один раз)."""
    return [resolve_point(value, directory, point_type) for value in values]


__all__ = [
    "ADDRESS_CONFIDENT",
    "ADDRESS_THRESHOLD",
    "CITY_STOP_WORDS",
    "DirectoryRecord",
    "HOW_ADDRESS",
    "HOW_EMPTY",
    "HOW_NOT_FOUND",
    "HOW_SALON_CODE",
    "HOW_STRICT",
    "HOW_WAREHOUSE",
    "PLACE_STOP_WORDS",
    "POINT_LOADING",
    "POINT_UNLOADING",
    "ResolvedPoint",
    "address_key",
    "address_similarity",
    "address_words",
    "city_of",
    "place_names",
    "record_from_row",
    "resolve_point",
    "resolve_points",
    "transliterate",
]
