#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты поиска салона в DaData (services/etrn/salon_lookup.py).

Зачем поиск: грузополучателю в титуле нужен ИНН, а в справочнике адресов
он заполнен у части точек. DaData отдаёт ЕГРЮЛ, но по названию; выбор
организации — главное, что здесь проверяется, потому что чужой ИНН хуже
пустого поля.

Сеть подменяется: настоящих запросов в DaData нет.
"""

from services.etrn.salon_lookup import (
    find_salon,
    normalize_company_name,
    pick_salon,
    salon_candidates,
)

AVTO_5 = {
    "full_name": "ООО «АВТО-5»",
    "inn": "1215104114",
    "kpp": "121501001",
    "ogrn": "1215100000001",
    "legal_address": "424000, Респ Марий Эл, г Йошкар-Ола",
    "status": "ACTIVE",
    "phone": "",
    "email": "",
}
AVTO_5_OTHER_CITY = {
    "full_name": "ООО «АВТО-5»",
    "inn": "7701234567",
    "legal_address": "105064, г Москва",
    "status": "ACTIVE",
}
AVTO_TRADE = {
    "full_name": "ООО «АвтоТрейд»",
    "inn": "1215185868",
    "legal_address": "424000, Респ Марий Эл, г Йошкар-Ола",
    "status": "ACTIVE",
}
CLOSED = {
    "full_name": "ООО «АВТО-5»",
    "inn": "1215000000",
    "legal_address": "424000, Респ Марий Эл, г Йошкар-Ола",
    "status": "LIQUIDATED",
}


class FakeClient:
    def __init__(self, answers=None, error=None):
        self.answers = answers or []
        self.error = error
        self.calls = []

    def suggest_parties(self, query, count=5):
        self.calls.append((query, count))
        if self.error is not None:
            raise self.error
        return self.answers


# ─────────────────────────────────────────────────────────────
# Нормализация названий
# ─────────────────────────────────────────────────────────────

def test_normalize_strips_legal_form_and_quotes():
    assert normalize_company_name('ООО "Авто-5"') == "авто5"
    assert normalize_company_name("ИП Иванов Иван") == "ивановиван"


def test_normalize_handles_empty():
    assert normalize_company_name(None) == ""
    assert normalize_company_name("   ") == ""


def test_normalize_replaces_latin_homoglyphs():
    """«Aвтоцентр» с латинской A и «Автоцентр» — одно название."""
    assert normalize_company_name("Aвтоцентр") == normalize_company_name("Автоцентр")


def test_pick_matches_short_name_of_long_legal_name():
    """
    В ЕГРЮЛ полное наименование длинное, а оператор помнит краткое.

    «АО "Авилон АГ"» против «АКЦИОНЕРНОЕ ОБЩЕСТВО "АВИЛОН АВТОМОБИЛЬНАЯ
    ГРУППА"» — сравниваем оба варианта, иначе половина салонов не находится.
    """
    candidate = {
        "full_name": 'АКЦИОНЕРНОЕ ОБЩЕСТВО "АВИЛОН АВТОМОБИЛЬНАЯ ГРУППА"',
        "short_name": 'АО "АВИЛОН АГ"',
        "inn": "7705133757",
        "legal_address": "109316, г Москва",
        "status": "ACTIVE",
    }

    found = pick_salon([candidate], 'АО "Авилон АГ"', "Москва")

    assert found is not None
    assert found["inn"] == "7705133757"


# ─────────────────────────────────────────────────────────────
# Выбор организации
# ─────────────────────────────────────────────────────────────

def test_pick_exact_match():
    found = pick_salon([AVTO_5, AVTO_TRADE], "АВТО-5", "Йошкар-Ола")

    assert found is not None
    assert found["inn"] == "1215104114"


def test_pick_ignores_other_city():
    """Салон с тем же названием в другом городе — не наш."""
    found = pick_salon([AVTO_5_OTHER_CITY, AVTO_TRADE], "АВТО-5", "Йошкар-Ола")

    assert found is None


def test_pick_without_city_accepts_any():
    found = pick_salon([AVTO_5_OTHER_CITY], "АВТО-5")

    assert found is not None
    assert found["inn"] == "7701234567"


def test_pick_skips_liquidated():
    found = pick_salon([CLOSED], "АВТО-5")

    assert found is None


def test_pick_requires_name_match():
    found = pick_salon([AVTO_TRADE], "АВТО-5")

    assert found is None


def test_pick_requires_valid_inn_length():
    broken = dict(AVTO_5, inn="12345")
    assert pick_salon([broken], "АВТО-5") is None


def test_pick_empty_candidates():
    assert pick_salon([], "АВТО-5") is None
    assert pick_salon(None, "АВТО-5") is None


def test_pick_returns_normalized_card():
    found = pick_salon([AVTO_5], "АВТО-5")

    assert found == {
        "name": "ООО «АВТО-5»",
        "inn": "1215104114",
        "kpp": "121501001",
        "ogrn": "1215100000001",
        "phone": "",
        "email": "",
        "status": "ACTIVE",
    }


# ─────────────────────────────────────────────────────────────
# find_salon: запрос и ошибки
# ─────────────────────────────────────────────────────────────

def test_find_salon_calls_client():
    client = FakeClient([AVTO_5])

    found = find_salon("АВТО-5", "Йошкар-Ола", client=client)

    assert found["inn"] == "1215104114"
    # Два запроса: «АВТО-5 Йошкар-Ола» и «АВТО-5». DaData не фильтрует
    # подсказки организаций по городу — отбираем сами (07.12.2026).
    assert client.calls == [("АВТО-5 Йошкар-Ола", 5), ("АВТО-5", 5)]


def test_find_salon_without_name_makes_no_request():
    client = FakeClient([AVTO_5])

    assert find_salon("", client=client) is None
    assert client.calls == []


def test_find_salon_network_error_returns_none():
    client = FakeClient(error=RuntimeError("нет сети"))

    assert find_salon("АВТО-5", client=client) is None


def test_find_salon_not_found_returns_none():
    client = FakeClient([])

    assert find_salon("Неизвестный салон", client=client) is None


# ─────────────────────────────────────────────────────────────
# Кандидаты для выбора оператором
# ─────────────────────────────────────────────────────────────

class FakePartiesClient:
    """DaData-подсказка в том виде, в каком она реально приходит."""

    def __init__(self, candidates):
        self.candidates = candidates
        self.calls = []

    def suggest_parties(self, text, count=5):
        self.calls.append((text, count))
        return self.candidates


def test_candidates_parse_flat_format():
    """
    DaData отдаёт ПЛОСКИЕ поля, а не вложенный data.

    На этом формате список кандидатов был пуст, и окно писало «не нашёл»
    даже когда организации есть (баг 07.12.2026).
    """
    client = FakePartiesClient([dict(AVTO_5)])

    found = salon_candidates("ООО АВТО-5", "Йошкар-Ола", client=client)

    assert len(found) == 1
    assert found[0]["inn"] == "1215104114"
    assert found[0]["city"] == "Йошкар-Ола"
    assert found[0]["city_matches"] is True


def test_candidates_mark_other_city():
    client = FakePartiesClient([dict(AVTO_5_OTHER_CITY)])

    found = salon_candidates("ООО АВТО-5", "Йошкар-Ола", client=client)

    assert found[0]["city_matches"] is False


def test_candidates_sorted_by_city_match():
    client = FakePartiesClient([dict(AVTO_5_OTHER_CITY), dict(AVTO_5)])

    found = salon_candidates("ООО АВТО-5", "Йошкар-Ола", client=client)

    assert found[0]["inn"] == "1215104114"


def test_candidates_empty_name():
    assert salon_candidates("", "Уфа", client=FakePartiesClient([])) == []


# ─────────────────────────────────────────────────────────────
# Поиск по адресу: улица точки выгрузки
# ─────────────────────────────────────────────────────────────

def test_find_salon_uses_street_in_query():
    """Улица идёт первой в запросе — так находится салон по адресу."""
    client = FakeClient([dict(AVTO_5)])

    find_salon("ООО АВТО-5", "Йошкар-Ола", "ул Молодежная", client=client)

    assert client.calls[0] == ("ООО АВТО-5 Йошкар-Ола ул Молодежная", 5)


def test_find_salon_street_gives_exact_match():
    """
    По адресу находится тот же салон, что и в накладной.

    Проверено на настоящем DaData: «Капитан Ижевск Молодежная» →
    ООО «КАПИТАН», ИНН 1840104102, адрес «ул Молодежная, зд 115».
    """
    capitan = {
        "full_name": 'ООО "КАПИТАН"', "inn": "1840104102", "kpp": "184101001",
        "legal_address": "г Ижевск, ул Молодежная, зд 115", "status": "ACTIVE",
    }
    other = {
        "full_name": 'ООО "КАПИТАН"', "inn": "1840103525", "kpp": "184101001",
        "legal_address": "г Ижевск, ул Дзержинского, д 47", "status": "ACTIVE",
    }
    client = FakeClient([other, capitan])

    found = find_salon("ООО Капитан", "Ижевск", "ул Молодежная", client=client)

    assert found["inn"] == "1840104102"


def test_candidates_mark_street_match():
    capitan = {
        "full_name": 'ООО "КАПИТАН"', "inn": "1840104102",
        "legal_address": "г Ижевск, ул Молодежная, зд 115",
    }
    other = {
        "full_name": 'ООО "КАПИТАН"', "inn": "1840103525",
        "legal_address": "г Ижевск, ул Дзержинского, д 47",
    }
    client = FakeClient([other, capitan])

    found = salon_candidates("ООО Капитан", "Ижевск", "ул Молодежная", client=client)

    assert found[0]["street_matches"] is True
    assert found[1]["street_matches"] is False
