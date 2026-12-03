#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты маршрута (services/table_import/route.py).

Формат повторяет то, что оператор уже печатает в договорах вручную
(в рабочей базе: «Чехов - Ижевск», «Чехов - Москва, Люберцы, Мытищи»).
"""

from __future__ import annotations

from services.table_import.route import (
    CITY_SEPARATOR,
    ROUTE_SEPARATOR,
    build_route,
    merge_routes,
    split_route,
    unique_cities,
)


def test_route_like_operator_types():
    assert build_route(["Чехов", "Клин"], ["Краснодар", "Тахтамукай"]) == \
        "Чехов, Клин - Краснодар, Тахтамукай"


def test_separators_are_fixed():
    assert CITY_SEPARATOR == ", "
    assert ROUTE_SEPARATOR == " - "


def test_route_single_city_each_side():
    assert build_route(["Чехов"], ["Ижевск"]) == "Чехов - Ижевск"


def test_route_one_side_empty():
    assert build_route([], ["Чехов"]) == "Чехов"
    assert build_route(["Чехов"], []) == "Чехов"


def test_route_without_cities():
    assert build_route([], []) == ""
    assert build_route(["", "  "], [""]) == ""


def test_duplicate_cities_collapse_case_insensitive():
    assert unique_cities(["Уфа", "уфа", "УФА", "Чехов"]) == ["Уфа", "Чехов"]
    assert unique_cities(["Королёв", "Королев"]) == ["Королёв"]


def test_route_keeps_first_spelling():
    assert build_route(["чехов", "Чехов"], ["Казань"]) == "чехов - Казань"


def test_split_route():
    assert split_route("Чехов, Клин - Уфа") == (["Чехов", "Клин"], ["Уфа"])
    assert split_route("Чехов - Москва, Люберцы, Мытищи") == \
        (["Чехов"], ["Москва", "Люберцы", "Мытищи"])
    assert split_route("") == ([], [])
    assert split_route("Чехов") == (["Чехов"], [])


def test_split_route_understands_dashes():
    """Оператор печатает и «—»: разбор не должен зависеть от вида тире."""
    assert split_route("Чехов — Ижевск") == (["Чехов"], ["Ижевск"])


def test_merge_routes_adds_cities_without_duplicates():
    assert merge_routes("Чехов - Ижевск", "Чехов - Казань") == \
        "Чехов - Ижевск, Казань"
    assert merge_routes("", "Чехов - Казань") == "Чехов - Казань"
    assert merge_routes("Чехов - Ижевск", "") == "Чехов - Ижевск"


def test_merge_routes_keeps_existing_order():
    assert merge_routes("Чехов - Ижевск", "Клин, Чехов - Казань") == \
        "Чехов, Клин - Ижевск, Казань"
