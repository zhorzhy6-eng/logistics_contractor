#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Маршрут договора одной строкой — по местам погрузки и выгрузки.

Зачем
-----
На вкладке «Договор» маршрут вводится текстом («Чехов — Липецк, Омск»), хотя
рядом лежат те же места в таблицах с адресами. Оператор заполняет адреса и
получает ошибку «Не заполнен маршрут перевозки» — один и тот же факт вводится
дважды, и второй раз про него легко забыть (проверено на рабочей базе
08.12.2026: маршрут пуст у 121 договора из 122).

Функция собирает строку из адресов точек тем же видом, каким маршрут пишут
вручную и импорт таблиц: «Белоостров - Ростов-на-Дону, Краснодар».

Правила
-------
* слева — города погрузок по порядку, справа — города выгрузок;
* город берётся по маркеру населённого пункта («г. Белоостров», «с. Зубово»),
  иначе — эвристикой `extract_city`; регистр — как в адресе;
* одинаковые города подряд не повторяются: две погрузки в Санкт-Петербурге
  дают один город, а не «Санкт-Петербург, Санкт-Петербург»;
* пустые адреса пропускаются; одна сторона без городов — маршрут из другой.
"""

import re
from typing import Any, Dict, Iterable, List

from core.utils.address_utils import extract_city, settlement_from_address

#: Разделитель сторон маршрута. Тот же, что в ручных маршрутах оператора
#: («Москва - Тверь») и в импорте таблиц.
ROUTE_SEPARATOR = " - "

#: Разделитель городов внутри стороны.
CITY_SEPARATOR = ", "


def point_city(address: Any) -> str:
    """
    Город точки для строки маршрута.

    Сначала маркер населённого пункта (`settlement_from_address`): он отдаёт
    название В ТОМ ЖЕ регистре, что в адресе, и не путает «ТЛЦ "Белый Раст"»
    с городом. Если маркера нет — эвристика `extract_city`, но только для
    текста, похожего на адрес: она угадывает «город» по первым словам с
    заглавной, и на фразе «просто строка без адреса» вернула бы
    «просто строка без ад» (проверено). Мусор в маршрут попадать не должен.
    """
    text = str(address or "").strip()
    if not text:
        return ""

    city = settlement_from_address(text)
    if city:
        return city

    if not _looks_like_address(text):
        # Короткий адрес без цифр и улицы: «Москва», «Белый Раст»,
        # «Санкт-Петербург». Городом считается короткая строка из 1–2 слов
        # с заглавной, если это не служебное слово («Склад», «ТЛЦ»).
        short = _short_city(text)
        return short

    city = extract_city(text)
    if not city:
        return ""
    return city[:1].upper() + city[1:]


#: Признаки адреса для запасной эвристики: цифры (индекс, дом) плюс запятая
#: или уличный маркер. Свободный текст без них городом не считается.
_ADDRESS_PART_RE = re.compile(
    r"(?:,|\bул\.|\bулица\b|\bпр-|\bпросп|\bшоссе\b|\bпер\.|\bпроезд\b|"
    r"\bд\.|\bстр\.|\bтер\.|\bвлд\.)",
    re.IGNORECASE,
)


def _looks_like_address(text: str) -> bool:
    """Есть ли в строке признаки почтового адреса (цифры + структура)."""
    return bool(re.search(r"\d", text)) and bool(_ADDRESS_PART_RE.search(text))


#: Служебные слова, которые городом не считаются («Склад», «ТЛЦ», «База»).
_NOT_CITY_WORDS = frozenset({
    "склад", "тлц", "терминал", "база", "площадка", "зона", "офис", "цех",
    "гараж", "порт", "аэропорт", "станция", "филиал",
})


def _short_city(text: str) -> str:
    """
    Город из короткой строки: «Москва», «Белый Раст», «Санкт-Петербург».

    Оператор иногда пишет в адрес только город. Отличать его от мусора
    помогают три условия: 1–2 слова, каждое с заглавной, и ни одно не
    служебное. «Склад», «ТЛЦ "Белый Раст"» городом не станут.
    """
    words = text.strip().split()
    if not 1 <= len(words) <= 2:
        return ""
    for word in words:
        if not word[:1].isupper():
            return ""
        if word.strip(",.").lower() in _NOT_CITY_WORDS:
            return ""
    return " ".join(word.strip(",.") for word in words)


def _cities(points: Iterable[Dict[str, Any]]) -> List[str]:
    """Города точек по порядку, без повторов подряд."""
    result: List[str] = []
    for point in points or ():
        if not isinstance(point, dict):
            continue
        city = point_city(point.get("address"))
        if city and (not result or result[-1] != city):
            result.append(city)
    return result


def route_from_points(
    loadings: Iterable[Dict[str, Any]],
    unloadings: Iterable[Dict[str, Any]],
) -> str:
    """
    Маршрут из точек: «Погрузка1, Погрузка2 - Выгрузка1, Выгрузка2».

    Точки — любые словари с ключом ``address`` (так их отдают вкладки и база).
    Пустой результат — точек с городами нет: подставлять «Москва» вместо
    реального маршрута нельзя, договор напечатался бы с чужим городом.
    """
    left = CITY_SEPARATOR.join(_cities(loadings))
    right = CITY_SEPARATOR.join(_cities(unloadings))

    if left and right:
        return f"{left}{ROUTE_SEPARATOR}{right}"
    return left or right


__all__ = [
    "CITY_SEPARATOR",
    "ROUTE_SEPARATOR",
    "point_city",
    "route_from_points",
]
