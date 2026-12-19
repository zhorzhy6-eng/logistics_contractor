#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Правило отделения наименования салона от адреса.

Проверяется core.utils.address_utils.split_salon_name — ОДНО правило на
импорт справочника салонов, авто-загрузку и любой другой импорт адресов:

  * точный хвост, совпадающий с колонкой «Наименование»;
  * хвост с организационно-правовой формой (ООО, АО, ПАО, …), когда
    колонка наименования пуста;
  * адрес и наименование, слипшиеся в один сегмент;
  * защита от ложных обрезаний: чистая строка не меняется, пустой адрес
    не возвращается, середина слова не режется.

Все данные синтетические или взяты из делового справочника салонов:
ФИО, телефонов и почты здесь нет.
"""

import pytest

from core.utils.address_utils import (
    city_for_document,
    extract_city,
    settlement_from_address,
    short_place_label,
    split_salon_name,
)


#: (адрес с наименованием в хвосте, колонка «Наименование», чистый адрес).
EXACT_TAIL_CASES = [
    (
        "Нижневартовск, Мира, владение 3/п, строение 11, "
        "АВТОМАГ (Нижневартовск) ООО",
        "АВТОМАГ (Нижневартовск) ООО",
        "Нижневартовск, Мира, владение 3/п, строение 11",
    ),
    (
        "Сургут, Югорский тракт, дом № 23, сооружение 1, ВМ-С-АЗИЯ ООО",
        "ВМ-С-АЗИЯ ООО",
        "Сургут, Югорский тракт, дом № 23, сооружение 1",
    ),
    (
        'Сургут, Профсоюзов, дом № 1/3, ООО "СК-МОТОРС ПРЕМИУМ"',
        'ООО "СК-МОТОРС ПРЕМИУМ"',
        "Сургут, Профсоюзов, дом № 1/3",
    ),
]


@pytest.mark.parametrize("address, name, clean", EXACT_TAIL_CASES)
def test_exact_tail_is_cut(address, name, clean):
    """Хвост, совпавший с колонкой наименования, уходит из адреса."""
    assert split_salon_name(address, name) == (clean, name)


def test_quotes_and_case_do_not_matter():
    """Кавычки и регистр не мешают узнать хвост адреса."""
    address = 'Сургут, Профсоюзов, дом № 1/3, ООО "СК-МОТОРС ПРЕМИУМ"'
    name = "ООО «СК-МОТОРС ПРЕМИУМ»"

    assert split_salon_name(address, name) == (
        "Сургут, Профсоюзов, дом № 1/3",
        name,
    )


#: (адрес, чистый адрес, найденное наименование).
EXTRACT_CASES = [
    (
        "Сургут, Профсоюзов, дом № 1/3, ООО «Ромашка»",
        "Сургут, Профсоюзов, дом № 1/3",
        "ООО «Ромашка»",
    ),
    (
        "г. Москва, ул. Ленина, д. 5, строение 11 "
        "АВТОМАГ (Нижневартовск) ООО",
        "г. Москва, ул. Ленина, д. 5, строение 11",
        "АВТОМАГ (Нижневартовск) ООО",
    ),
    (
        "г. Москва, ул. Ленина, д. 5, д. 5 ООО «Ромашка»",
        "г. Москва, ул. Ленина, д. 5, д. 5",
        "ООО «Ромашка»",
    ),
    (
        "г. Москва, ул. Ленина, д. 5 АВТОМАГ ООО",
        "г. Москва, ул. Ленина, д. 5",
        "АВТОМАГ ООО",
    ),
]


@pytest.mark.parametrize("address, clean, name", EXTRACT_CASES)
def test_name_is_extracted_when_column_is_empty(address, clean, name):
    """Наименование находится в адресе, даже если колонка пуста."""
    assert split_salon_name(address, "") == (clean, name)


def test_clean_address_is_not_changed():
    """Адрес без хвоста остаётся ровно таким, каким пришёл."""
    address = (
        "Кировская область, г.о. город Киров, г. Киров, "
        "ул. Московская, д. 106а"
    )
    assert split_salon_name(address, 'АО "Моторавто"') == (
        address,
        'АО "Моторавто"',
    )


def test_column_name_wins_over_tail():
    """Если наименование есть в колонке, найденное в адресе его не заменяет."""
    address = "Сургут, Профсоюзов, дом № 1/3, ООО «Ромашка»"
    assert split_salon_name(address, "Другой салон") == (
        "Сургут, Профсоюзов, дом № 1/3",
        "Другой салон",
    )


def test_name_in_middle_is_not_cut():
    """Наименование в середине адреса не трогаем — режем только хвост."""
    address = "г. Москва, ООО «Ромашка», ул. Ленина, д. 5"
    assert split_salon_name(address, "ООО «Ромашка»") == (
        address,
        "ООО «Ромашка»",
    )


def test_address_without_org_form_is_not_cut():
    """«стр. 2» в конце — это адрес, а не наименование."""
    address = "г. Москва, ул. Ленина, д. 5, стр. 2"
    assert split_salon_name(address, 'ООО "Ромашка"') == (
        address,
        'ООО "Ромашка"',
    )


def test_partial_word_is_not_cut():
    """Хвост, начинающийся с середины слова, не отрезается."""
    address = "г. Москва, ул. Ленина, д. 5, АВТОМАГОВО"
    assert split_salon_name(address, "ГОВО") == (address, "ГОВО")


def test_short_name_does_not_leave_org_form_in_address():
    """Короткое имя из колонки не оставляет «ООО «» в адресе."""
    address = "Сургут, Профсоюзов, дом № 1/3, ООО «Ромашка»"

    assert split_salon_name(address, "Ромашка") == (
        "Сургут, Профсоюзов, дом № 1/3",
        "Ромашка",
    )


def test_name_only_address_is_not_emptied():
    """Если кроме наименования в адресе ничего нет, адрес не обнуляем."""
    assert split_salon_name("ООО «Ромашка»", "ООО «Ромашка»") == (
        "ООО «Ромашка»",
        "ООО «Ромашка»",
    )


@pytest.mark.parametrize(
    "address, name",
    [
        ("", ""),
        ("   ", ""),
        ("", "ООО «Ромашка»"),
        ("г. Москва, ул. Ленина, д. 5", ""),
    ],
)
def test_empty_inputs(address, name):
    """Пустые строки не превращаются в мусор."""
    clean, salon = split_salon_name(address, name)
    assert clean == address.strip()
    assert salon == name.strip()


@pytest.mark.parametrize("address, name, clean", EXACT_TAIL_CASES)
def test_idempotent(address, name, clean):
    """Повторная обработка уже чистого адреса ничего не меняет."""
    assert split_salon_name(clean, name) == (clean, name)
    assert split_salon_name(address, name) == (clean, name)


# ─────────────────────────────────────────────────────────────
# S4.1-FIX-2: смешанный хвост после маркеров дома/помещения
# ─────────────────────────────────────────────────────────────

#: Маркеры из _HOUSE_NUMBER_MARKERS, которые раньше не признавались
#: началом адресного элемента: «…, влд. 4 ООО «Ромашка»» теряло «влд. 4»
#: из адреса и отдавало его в наименование.
MIXED_TAIL_MARKERS = [
    "влд. 4", "влд 4", "влад 4", "уч 4", "офис 3", "оф. 3", "пом. 2",
    "помещение 2", "кв. 5", "квартира 5", "комн. 2", "комната 2",
    "корп 2", "стр 2", "соор 1", "этаж 3", "литер А", "№ 7", "км 5",
]


@pytest.mark.parametrize("marker", MIXED_TAIL_MARKERS)
def test_mixed_tail_after_house_marker_is_split(marker):
    """Адресный элемент в начале последнего сегмента остаётся в адресе."""
    address = f"г. Москва, ул. Ленина, {marker} ООО «Ромашка»"
    assert split_salon_name(address, "") == (
        f"г. Москва, ул. Ленина, {marker}",
        "ООО «Ромашка»",
    )


def test_vld_mixed_tail_with_column_name_is_still_correct():
    """С заполненной колонкой результат тот же — асимметрии больше нет."""
    address = "г. Москва, ул. Ленина, влд. 4 ООО «Ромашка»"
    assert split_salon_name(address, "ООО «Ромашка»") == (
        "г. Москва, ул. Ленина, влд. 4",
        "ООО «Ромашка»",
    )
    assert split_salon_name(address, "") == (
        "г. Москва, ул. Ленина, влд. 4",
        "ООО «Ромашка»",
    )


def test_no_comma_single_segment_is_not_split():
    """Без запятой правило 2 не применяется — сегмент остаётся адресом."""
    assert split_salon_name("ТЛЦ ООО «Ромашка»", "") == (
        "ТЛЦ ООО «Ромашка»",
        "",
    )


# ─────────────────────────────────────────────────────────────
# S4.1-FIX: идемпотентность и точный хвост без запятой
# ─────────────────────────────────────────────────────────────

def test_repeated_org_tail_is_cut_to_stable_address():
    """Задвоенный org-хвост срезается за один вызов; повтор ничего не меняет."""
    address = "г. Москва, ООО «Ромашка», ООО «Ромашка»"
    first = split_salon_name(address, "")
    assert first == ("г. Москва", "ООО «Ромашка»")
    assert split_salon_name(*first) == first


def test_repeated_column_name_is_cut_to_stable_address():
    """Задвоенное имя из колонки срезается до стабилизации за один вызов."""
    address = "г. Москва, Ромашка, Ромашка"
    first = split_salon_name(address, "Ромашка")
    assert first == ("г. Москва", "Ромашка")
    assert split_salon_name(*first) == first


@pytest.mark.parametrize(
    "address, name, clean",
    [
        ("г. Москва ООО «Ромашка»", "ООО «Ромашка»", "г. Москва"),
        (
            "г. Москва, ул. Ленина, д. 5 Ромашка",
            "Ромашка",
            "г. Москва, ул. Ленина, д. 5",
        ),
    ],
)
def test_exact_column_tail_without_comma_is_cut(address, name, clean):
    """Правило 1: хвост без запятой, равный значению колонки, отрезается."""
    first = split_salon_name(address, name)
    assert first == (clean, name)
    assert split_salon_name(*first) == first


@pytest.mark.parametrize(
    "address, name",
    [
        ("г. Москва, ул. Ленина, д. 5, АВТОМАГОВО", "ГОВО"),
        ("г. Москва, ул. Ленина, д. 5 АВТОМАГОВО", "ГОВО"),
    ],
)
def test_partial_word_is_not_cut_by_suffix_fallback(address, name):
    """Суффиксный fallback не режет середину слова — в том числе без запятой."""
    assert split_salon_name(address, name) == (address, name)


def test_suffix_fallback_does_not_leave_dangling_org_form():
    """«ООО «Ромашка»» + имя «Ромашка»: режет _cut_org_tail, а не fallback."""
    assert split_salon_name("г. Москва, ООО «Ромашка»", "Ромашка") == (
        "г. Москва",
        "Ромашка",
    )


@pytest.mark.parametrize(
    "address, name",
    [
        ("г. Москва, ул. Ромашка", "Ромашка"),
        ("ХМАО, г. Сургут", "Сургут"),
        ("г. Москва, ул. Ленина, д. 5, офис Ромашка", "Ромашка"),
        ("г. Москва, ТЦ «Ромашка»", "Ромашка"),
        ("г. Москва, БЦ Ромашка", "Ромашка"),
        ("г. Москва, ЖК Ромашка", "Ромашка"),
        ("г. Москва, ТРЦ Ромашка", "Ромашка"),
        ("Московская область, г.о. Ромашка", "Ромашка"),
        ("г. Москва, м. Ромашка", "Ромашка"),
        ("г. Москва, ст. Ромашка", "Ромашка"),
        ("г. Москва, аэропорт Ромашка", "Ромашка"),
        ("г. Москва, гостиница Ромашка", "Ромашка"),
        ("г. Москва, ул. 8 Марта", "Марта"),
        ("г. Москва, ул. 1 Мая", "Мая"),
        ("г. Москва, ул. 1-я Тверская-Ямская", "Тверская-Ямская"),
        ("г. Москва, 8 Марта", "Марта"),
        ("г. Москва, 1 Мая", "Мая"),
        ("г. Москва, 1-я Тверская-Ямская", "Тверская-Ямская"),
    ],
)
def test_column_name_matching_address_word_is_not_cut(address, name):
    """Совпадение имени с адресным словом не должно срезать часть адреса."""
    assert split_salon_name(address, name) == (address, name)


def test_column_name_does_not_cut_street_after_org_tail_removed():
    """После снятия org-хвоста улица «Ромашка» остаётся в адресе."""
    assert split_salon_name("г. Москва, ул. Ромашка, ООО «Ромашка»", "Ромашка") == (
        "г. Москва, ул. Ромашка",
        "Ромашка",
    )


@pytest.mark.parametrize(
    "address, clean",
    [
        ("г. Москва, ул. 8 Марта, ООО «Ромашка»", "г. Москва, ул. 8 Марта"),
        ("г. Москва, 8 Марта, ООО «Ромашка»", "г. Москва, 8 Марта"),
    ],
)
def test_column_name_does_not_cut_street_number_after_org_tail_removed(address, clean):
    """Число в названии улицы («8 Марта») не считается номером дома и после org-хвоста."""
    assert split_salon_name(address, "Марта") == (clean, "Марта")


@pytest.mark.parametrize(
    "address, clean",
    [
        ("ТЛЦ ООО «Ромашка»", "ТЛЦ"),
        ("склад ООО «Ромашка»", "склад"),
    ],
)
def test_org_form_name_is_cut_after_place_word(address, clean):
    """Имя с орг-формой — не адресное слово: отрезаем и после «ТЛЦ»/«склад»."""
    assert split_salon_name(address, "ООО «Ромашка»") == (clean, "ООО «Ромашка»")


#: Адреса, на которых проверяется общий инвариант идемпотентности (правило 4).
IDEMPOTENCY_ADDRESSES = (
    [case[0] for case in EXACT_TAIL_CASES]
    + [case[0] for case in EXTRACT_CASES]
    + [
        "г. Москва, ООО «Ромашка», ООО «Ромашка»",
        "г. Москва, Ромашка, Ромашка",
        "г. Москва ООО «Ромашка»",
        "г. Москва, ул. Ленина, д. 5 Ромашка",
        "г. Москва, ООО «Ромашка»",
        "ООО «Ромашка»",
        "г. Москва, ул. Ленина, д. 5",
    ]
)


@pytest.mark.parametrize("name", ["", "Ромашка", "ООО «Ромашка»", "Другой салон"])
@pytest.mark.parametrize("address", IDEMPOTENCY_ADDRESSES)
def test_split_salon_name_is_idempotent_for_any_input(address, name):
    """Повторный вызов не меняет результат; имя из колонки не теряется."""
    first = split_salon_name(address, name)
    assert split_salon_name(*first) == first
    # Пустой адрес не возвращается, если он был непустым.
    assert first[0] or not address.strip()
    if name.strip():
        assert first[1] == name.strip()


# ─────────────────────────────────────────────────────────────
# Населённый пункт по маркеру и короткая подпись точки
# ─────────────────────────────────────────────────────────────

def test_settlement_from_address_by_marker():
    """Маркер важнее первого слова с заглавной: «Пермский» — край, не город."""
    assert settlement_from_address("г. Пермь, ул. Спешилова, 111") == "Пермь"
    assert settlement_from_address("г.Клин, 56.314438, 36.770639") == "Клин"
    assert settlement_from_address("д. Хмели, ш. Космонавтов, д. 304б") == "Хмели"
    assert settlement_from_address("аул Тахтамукай, ул. Краснодарская") == "Тахтамукай"
    assert settlement_from_address("с. Белый Раст, влад. 112") == "Белый Раст"


def test_settlement_from_address_without_marker():
    """Без маркера населённый пункт не выдумывается."""
    assert settlement_from_address("Московская область, г.о. Балашиха") == ""
    assert settlement_from_address("") == ""
    assert settlement_from_address(None) == ""


def test_short_place_label_from_salon_name():
    """Наименование салона без правовой формы и кавычек."""
    assert short_place_label("г. Тула, ул. Октябрьская, 320", 'ООО "АВТОПОЛЕ Н"') == \
        "АВТОПОЛЕ Н"
    assert short_place_label("адрес", "ООО «Ромашка»") == "Ромашка"
    assert short_place_label("адрес", "ИП Хейгетян") == "Хейгетян"


def test_short_place_label_from_settlement():
    """Без наименования — населённый пункт из адреса."""
    assert short_place_label(
        "Московская область, г Чехов, д Люторецкое, тер. Промзона, влд. 4"
    ) == "Чехов"
    assert short_place_label(
        'ТЛЦ "Белый Раст", Московская обл., Дмитровский район, '
        "с. Белый Раст, влад. 112"
    ) == "Белый Раст"
    assert short_place_label("Пермский край, д. Хмели, ш. Космонавтов, д. 304б") == \
        "Хмели"


def test_short_place_label_falls_back_to_address_head():
    """Ни наименования, ни населённого пункта — начало адреса с многоточием."""
    assert short_place_label("Кучино") == "Кучино"
    long_address = "Ленинградская область, м.р-н Всеволожский, г.п. Заневское"
    label = short_place_label(long_address, limit=20)
    assert label.endswith("…")
    assert len(label) <= 21


def test_short_place_label_empty():
    assert short_place_label("") == ""
    assert short_place_label("", "") == ""
    assert short_place_label(None, None) == ""


# ── Город для договора: дефисные названия ──────────────────────────────────

@pytest.mark.parametrize(
    "address, city",
    [
        ("РФ,197701, г. Санкт-Петербург, вн. тер. г. город Сестрорецк, "
         "Левашовское шоссе, дом 20", "Санкт-Петербург"),
        ("197730, Город Санкт-Петербург, п Белоостров, ш Новое, Дом 49",
         "Санкт-Петербург"),
        ("г. Ростов-на-Дону, ул. Текучёва, д. 1", "Ростов-На-Дону"),
        ("432032, Ульяновская область, г.о. город Ульяновск, "
         "ул. Октябрьская, Дом 51", "Ульяновск"),
    ],
)
def test_city_for_document_keeps_hyphenated_names(address, city):
    """
    «Санкт-Петербург» не режется до «Санкт-».

    В договоре шапка печатает «г. {{city}}»: с обрезанным названием выходило
    «г. Санкт-», и документ уходил заказчику с ошибкой.
    """
    assert city_for_document(address) == city


def test_extract_city_lowercase_with_hyphen():
    assert extract_city("г. Санкт-Петербург, Невский пр-т, д. 1") == \
        "санкт-петербург"
