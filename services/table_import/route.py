#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Маршрут договора из городов точек: «Чехов, Клин - Краснодар, Тахтамукай».

Формат взят не с потолка: в рабочей базе оператор печатает маршрут так же —
`Чехов - Ижевск`, `Чехов - Москва, Люберцы, Мытищи`, `Чехов - Воронеж, п Солнечный`.
То есть города погрузки через запятую, дефис, города выгрузки через запятую.

Правила
-------
  * пустые города пропускаются, порядок — по порядку точек в файле;
  * повтор городов схлопывается БЕЗ учёта регистра и «ё» («Уфа» и «уфа» —
    один город; остаётся первое написание);
  * город печатается с заглавной («нижний новгород» → «Нижний Новгород»);
  * одна сторона пустая — печатается только вторая (без висящего дефиса).
"""

from __future__ import annotations

import re
from typing import Iterable, List, Sequence

#: Разделитель сторон маршрута — ровно так печатает оператор.
ROUTE_SEPARATOR = " - "
#: Разделитель городов внутри стороны.
CITY_SEPARATOR = ", "

_SPLIT_RE = re.compile(r"\s+-\s+|\s+—\s+|\s+–\s+")


def unique_cities(cities: Iterable[str]) -> List[str]:
    """
    Города без повторов, в порядке появления.

    Сравнение — по нормализованному виду (регистр, «ё», лишние пробелы), а
    печатается первое встреченное написание: «Чехов» из справочника остаётся
    «Чехов», а не превращается в нижний регистр.
    """
    seen = set()
    result: List[str] = []
    for city in cities:
        text = " ".join(str(city or "").split())
        if not text:
            continue
        key = text.casefold().replace("ё", "е")
        if key in seen:
            continue
        seen.add(key)
        result.append(text)
    return result


def build_route(loading_cities: Sequence[str],
                unloading_cities: Sequence[str]) -> str:
    """
    Строка маршрута из городов погрузки и выгрузки.

    :return: «Чехов, Клин - Краснодар, Тахтамукай»; пустая строка — городов нет.
    """
    loading = unique_cities(loading_cities)
    unloading = unique_cities(unloading_cities)

    sides: List[str] = []
    if loading:
        sides.append(CITY_SEPARATOR.join(loading))
    if unloading:
        sides.append(CITY_SEPARATOR.join(unloading))
    return ROUTE_SEPARATOR.join(sides)


def split_route(route: str) -> tuple:
    """
    Разбирает готовую строку маршрута на стороны.

    Нужно при добавлении импорта к уже заполненной форме: маршрут в поле
    «Маршрут» — одно текстовое поле, а города для слияния нужны списками.
    """
    parts = [part for part in _SPLIT_RE.split(str(route or "").strip()) if part]
    if not parts:
        return ([], [])
    if len(parts) == 1:
        return (_split_cities(parts[0]), [])
    return (_split_cities(parts[0]), _split_cities(" - ".join(parts[1:])))


def _split_cities(value: str) -> List[str]:
    """Города одной стороны маршрута по запятой."""
    return [" ".join(part.split()) for part in str(value or "").split(",")
            if part.strip()]


def merge_routes(existing: str, added: str) -> str:
    """
    Маршрут с добавленными городами (режим «добавить в форму»).

    Существующий маршрут не переписывается: города нового файла дописываются
    к своей стороне, повторы схлопываются. Пустая сторона существующего
    маршрута заполняется из нового.
    """
    old_loading, old_unloading = split_route(existing)
    new_loading, new_unloading = split_route(added)
    return build_route(old_loading + new_loading, old_unloading + new_unloading)


__all__ = [
    "CITY_SEPARATOR",
    "ROUTE_SEPARATOR",
    "build_route",
    "merge_routes",
    "split_route",
    "unique_cities",
]
