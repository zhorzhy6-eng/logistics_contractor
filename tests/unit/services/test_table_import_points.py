#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты поиска точек маршрута (services/table_import/points.py).

Проверяется главное обещание импорта: код склада заказчика находит запись
справочника, адрес сравнивается с учётом разных номеров дома, а «чужой»
адрес не подменяется похожим.

Справочник — синтетический (список `DirectoryRecord`), база не нужна.
"""

from __future__ import annotations

from services.table_import.points import (
    HOW_ADDRESS,
    HOW_EMPTY,
    HOW_NOT_FOUND,
    HOW_SALON_CODE,
    HOW_STRICT,
    HOW_WAREHOUSE,
    POINT_LOADING,
    POINT_UNLOADING,
    DirectoryRecord,
    address_key,
    address_similarity,
    city_of,
    place_names,
    record_from_row,
    resolve_point,
    transliterate,
)

CHEKHOV_ADDRESS = ("Московская область, г Чехов, д Люторецкое, "
                   "тер. Промзона Люторецкое, влд. 4, стр. 1")
STAVROPOL_ADDRESS = "г. Ставрополь, ул. Октябрьская д.204"


def directory() -> list[DirectoryRecord]:
    """Справочник как в рабочей базе: склад, два салона, «пустая» запись."""
    return [
        DirectoryRecord(id=1, point_type=POINT_LOADING, address=CHEKHOV_ADDRESS,
                        city="чехов"),
        DirectoryRecord(id=2, point_type=POINT_LOADING, address="Кучино",
                        city="кучино"),
        DirectoryRecord(id=74, point_type=POINT_UNLOADING,
                        address=STAVROPOL_ADDRESS,
                        name='ООО "Автоюг Ставрополь"',
                        salon_code="JMR-A061", city="ставрополь",
                        salon_city="Ставрополь", usage=3),
        DirectoryRecord(id=45, point_type=POINT_UNLOADING,
                        address="г.Тула, ул.Октябрьская, д. 320",
                        name='ООО "Автоимпорт-Т"', salon_code="JMR-A043",
                        city="тула", salon_city="Тула"),
    ]


# ── Транслитерация кода склада ──────────────────────────────────────────────

def test_transliterate_place_names():
    assert transliterate("Chekhov") == "чехов"
    assert transliterate("Kuchino") == "кучино"
    assert transliterate("Belyi Rast") == "белый раст"
    assert transliterate("Vorsino") == "ворсино"
    assert transliterate("") == ""


def test_place_names_drops_service_words():
    assert place_names("Chekhov 1 Osnovnoy sklad (avto)") == ["чехов"]
    assert place_names("Kuchino Osnovnoy sklad (avto)") == ["кучино"]
    assert place_names("ТЛЦ Белый Раст") == ["белый", "раст"]
    assert place_names("sklad (avto)") == []


# ── Сравнение адресов ───────────────────────────────────────────────────────

def test_similarity_of_identical_address():
    assert address_similarity(CHEKHOV_ADDRESS, CHEKHOV_ADDRESS) == 1.0


def test_similarity_of_different_houses_is_zero():
    """Города и края общие, но дом другой — это другой адрес."""
    assert address_similarity(
        "Ставропольский край, г. Ставрополь, ул. Октябрьская, 204",
        "Ставропольский край, г. Ставрополь, пр-кт Кулакова, д. 32",
    ) == 0.0


def test_similarity_of_short_address_by_coverage():
    """Короткая запись справочника против полного адреса из файла."""
    score = address_similarity(
        "355047, Ставропольский край, г.о. город Ставрополь, "
        "г Ставрополь, ул Октябрьская, Дом 204",
        STAVROPOL_ADDRESS,
    )
    assert score >= 0.8, score


def test_similarity_of_short_place_name_is_not_any_address():
    """«Кучино» не должно совпадать с адресом, где это слово встретилось."""
    assert address_similarity(
        "Московская область, г. Балашиха, мкр. Кучино, ул. Ленина, д. 5",
        "Кучино",
    ) < 0.6


def test_similarity_of_unrelated_addresses():
    assert address_similarity(CHEKHOV_ADDRESS, STAVROPOL_ADDRESS) < 0.3


# ── Разрешение точки ────────────────────────────────────────────────────────

def test_warehouse_code_resolves_to_directory_record():
    point = resolve_point("Chekhov 1 Osnovnoy sklad (avto)", directory(),
                          POINT_LOADING)
    assert point.how == HOW_WAREHOUSE
    assert point.found
    assert point.address == CHEKHOV_ADDRESS
    assert point.city == "Чехов"
    assert point.record_id == 1


def test_second_warehouse_code_resolves():
    point = resolve_point("Kuchino Osnovnoy sklad (avto)", directory(),
                          POINT_LOADING)
    assert point.how == HOW_WAREHOUSE
    assert point.address == "Кучино"
    assert point.city == "Кучино"


def test_salon_code_resolves_by_code():
    point = resolve_point("JMR-A061", directory(), POINT_UNLOADING)
    assert point.how == HOW_SALON_CODE
    assert point.name == 'ООО "Автоюг Ставрополь"'
    assert point.address == STAVROPOL_ADDRESS
    assert point.score == 1.0


def test_unknown_salon_code_is_not_found():
    point = resolve_point("JMR-Z999", directory(), POINT_UNLOADING)
    assert point.how == HOW_NOT_FOUND
    assert point.address == "JMR-Z999"


def test_full_address_resolves_strictly_by_address():
    """
    Адрес сверяется СТРОГО: совпал с записью — это она и есть.

    Раньше здесь была «похожесть» (`адрес`), и в договор мог уехать чужой
    салон того же города. Теперь точное совпадение помечается отдельно.
    """
    point = resolve_point(CHEKHOV_ADDRESS, directory(), POINT_LOADING)
    assert point.how == HOW_STRICT
    assert point.record_id == 1
    assert point.confident
    assert not point.new


def test_nearby_address_of_another_salon_is_not_substituted():
    """
    Похожий адрес (тот же город, другая улица) — НЕ эта запись.

    Проверка на рейс Бондарева: «Ринг С» (Липецк) не должен подставляться
    вместо адреса из файла, если в справочнике лежит только он.
    """
    point = resolve_point(
        "Липецкая область, г.о. город Липецк, г. Липецк, ул. Другая, д. 1",
        directory(),
        POINT_UNLOADING,
    )
    assert point.how == HOW_NOT_FOUND
    assert point.new, "точку нужно завести в справочнике"
    assert point.address.startswith("Липецкая область, г.о. город Липецк")


def test_unknown_address_is_not_found_and_keeps_raw():
    raw = "Свердловская область, г. Екатеринбург, ул. Новая, д. 7"
    point = resolve_point(raw, directory(), POINT_UNLOADING)
    assert point.how == HOW_NOT_FOUND
    assert point.address == raw, "адрес не подменяется чужой записью"
    assert point.city == "Екатеринбург"


def test_unknown_address_is_not_glued_to_city_record():
    """
    «г. Москва, ул. Неизвестная, д. 7» не должна прилипнуть к московскому
    салону только потому, что в справочнике есть Москва.
    """
    data = directory() + [
        DirectoryRecord(id=99, point_type=POINT_UNLOADING,
                        address="г. Москва, ул. Ленина, д. 1",
                        name='ООО "Салон"', city="москва"),
    ]
    point = resolve_point("г. Москва, ул. Неизвестная, д. 7", data,
                          POINT_UNLOADING)
    assert point.how == HOW_NOT_FOUND


def test_empty_value():
    point = resolve_point("   ", directory(), POINT_LOADING)
    assert point.how == HOW_EMPTY
    assert point.address == ""
    assert not point.found


def test_prefers_same_point_type_on_equal_address():
    """Один адрес есть и в погрузках, и в выгрузках — берём свой тип."""
    data = [
        DirectoryRecord(id=10, point_type=POINT_LOADING, address="Кучино",
                        city="кучино"),
        DirectoryRecord(id=11, point_type=POINT_UNLOADING, address="Кучино",
                        city="кучино"),
    ]
    assert resolve_point("Кучино", data, POINT_LOADING).record_id == 10
    assert resolve_point("Кучино", data, POINT_UNLOADING).record_id == 11


# ── Город точки ─────────────────────────────────────────────────────────────

def test_city_from_salon_city():
    record = DirectoryRecord(id=1, point_type=POINT_UNLOADING,
                             address="Пермский край, д. Хмели, ш. Космонавтов, д. 304б",
                             city="космонавтов", salon_city="Пермь")
    assert city_of(record, record.address) == "Пермь"


def test_city_rejects_street_name():
    """«космонавтов» — улица, а не город: берётся населённый пункт."""
    record = DirectoryRecord(id=1, point_type=POINT_UNLOADING,
                             address="Пермский край, д. Хмели, ш. Космонавтов, д. 304б",
                             city="космонавтов")
    assert city_of(record, record.address) == "Хмели"


def test_city_rejects_broken_value():
    """В справочнике есть города-обрывки «санкт-»: берём населённый пункт."""
    record = DirectoryRecord(
        id=1, point_type=POINT_UNLOADING,
        address="РФ, г. Санкт-Петербург, вн. тер. г. город Сестрорецк, "
                "Левашовское шоссе, дом 20",
        city="санкт-",
    )
    assert city_of(record, record.address) == "Санкт-Петербург"


def test_city_strips_service_prefix():
    record = DirectoryRecord(id=1, point_type=POINT_UNLOADING,
                             address="г. Астрахань, ул. Украинская, д. 3",
                             salon_city="Г. Астрахань")
    assert city_of(record, record.address) == "Астрахань"


def test_city_title_case():
    record = DirectoryRecord(id=1, point_type=POINT_UNLOADING,
                             address="г. Нижний Новгород, ул. Московская, д. 20",
                             city="нижний новгород")
    assert city_of(record, record.address) == "Нижний Новгород"


def test_city_of_two_word_settlement():
    """«с. Белый Раст» — город из двух слов: «Белый» без «Раст» не годится."""
    record = DirectoryRecord(
        id=2, point_type=POINT_LOADING,
        address='ТЛЦ "Белый Раст", Московская обл., Дмитровский район, '
                "с. Белый Раст, влад. 112",
        city="тлц",
    )
    assert city_of(record, record.address) == "Белый Раст"


def test_city_of_settlement_does_not_glue_lowercase_word():
    record = DirectoryRecord(
        id=1, point_type=POINT_UNLOADING,
        address="Пермский край, д. Хмели, ш. Космонавтов, д. 304б",
        city="космонавтов",
    )
    assert city_of(record, record.address) == "Хмели"


def test_city_from_place_names_as_last_resort():
    assert city_of(None, "Kuchino Osnovnoy sklad (avto)", ["кучино"]) == "Кучино"
    assert city_of(None, "") == ""


# ── Снимок записи справочника ───────────────────────────────────────────────

def test_record_from_row():
    record = record_from_row({
        "id": 5, "point_type": "loading", "address": "Кучино",
        "salon_name": 'ООО "Склад"', "city": "кучино", "salon_city": "Кучино",
        "salon_code": "JMR-A001", "usage_count": 4,
    })
    assert record.id == 5
    assert record.name == 'ООО "Склад"'
    assert record.salon_code == "JMR-A001"
    assert record.usage == 4
    assert record.is_loading()


def test_record_from_row_with_empty_fields():
    record = record_from_row({"id": 7, "point_type": "unloading"})
    assert record.address == ""
    assert record.city == ""
    assert record.usage == 0


# ── Терминал в базе без имени (ETRN-61) ──────────────────────────────
BELIY_RAST_ADDRESS = ('ТЛЦ "Белый Раст", Московская обл., Дмитровский район, '
                      "с. Белый Раст, влад. 112")


def test_nameless_terminal_ignores_salon_name():
    """
    Погрузка — наш терминал без имени в базе: «АВТОГЕРМЕС» из файла не имя.

    Раньше наименование салона выгрузки попадало на погрузку, и в договоре
    появлялась «Погрузка 1 — АВТОГЕРМЕС-ЗАПАД» вместо Белого Раста.
    """
    directory = [DirectoryRecord(id=2, point_type=POINT_LOADING,
                                 address=BELIY_RAST_ADDRESS)]

    resolved = resolve_point(BELIY_RAST_ADDRESS, directory, POINT_LOADING,
                             name_hint="АВТОГЕРМЕС-ЗАПАД ООО")

    assert resolved.found
    assert resolved.how == HOW_STRICT
    assert resolved.name == ""
    assert resolved.address == BELIY_RAST_ADDRESS


# ── Город после «обл.,» без маркера «г.» (ETRN-64) ───────────────────

def test_city_after_region_without_g_marker():
    """«Ростовская обл., Ростов-на-Дону» — город, а не пропуск в маршруте."""
    assert city_of(
        None, "344064, Ростовская обл., Ростов-на-Дону, ул. Вавилова, 67 Д"
    ) == "Ростов-на-Дону"
    # Район после «обл.,» городом не считается.
    assert city_of(
        None, "Ростовская обл., Тацинский район, х. Верхнеобливский"
    ) == ""
