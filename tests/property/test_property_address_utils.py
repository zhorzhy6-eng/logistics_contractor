# -*- coding: utf-8 -*-
"""
Property-проверки разбора адресов (core/utils/address_utils.py).

S4.1 «Property-based»: идемпотентность split_salon_name, отделение имени
салона от адреса (включая смешанный хвост после маркеров дома/помещения),
защита адресных слов, извлечение города/населённого пункта и короткая
подпись. Все адреса и названия синтетические — ПДн нет.
"""
from __future__ import annotations

from hypothesis import given, strategies as st

from core.utils import address_utils as A
from core.utils.address_utils import (
    clean_address_from_index,
    city_for_document,
    extract_city,
    normalize_salon_text,
    settlement_from_address,
    short_place_label,
    split_salon_name,
)

CYR = "абвгдежзиклмнопрстуфхцчшщыьэюя"
WORD = st.text(alphabet=CYR, min_size=4, max_size=10).map(str.capitalize).filter(
    lambda w: w.upper() not in A.ORG_FORMS
)
ORG_NAME = st.tuples(
    st.sampled_from(A.ORG_FORMS), WORD
).map(lambda pair: f"{pair[0]} «{pair[1]}»")

#: Адреса с запятыми: последний сегмент — адресный (дом/владение/строение).
PREFIXES = st.sampled_from([
    "г. Москва, ул. Ленина, д. 5",
    "Сургут, Профсоюзов, дом № 1/3",
    "Московская область, г. Чехов, д. Люторецкое, тер. Промзона, влд. 4",
    "г. Москва, ул. 8 Марта, д. 12",
    "Санкт-Петербург, ш. Космонавтов, д. 304б",
])

#: Префиксы без запятой — правило 2 к ним не применяется.
PLACE_PREFIXES = st.sampled_from(["ТЛЦ", "склад", "Промзона"])

TAIL_TOKENS = st.sampled_from([
    "г. Москва", "ул. Ленина", "д. 5", "офис 3", "стр. 2", "ООО «Ромашка»",
    "АО «Лютик»", "ИП Иванов", "склад", "ш. Космонавтов", "д. Хмели",
    "Белый Раст", "ТЛЦ", "Промзона", "корп. 2", "№ 7", "Ромашка",
    "строение 11", "влд. 4", "8 Марта", "ТЦ «Лютик»", "д. 5 ООО «Ромашка»",
])

HOUSE_MARKERS = sorted(A._HOUSE_NUMBER_MARKERS)
MARKER_WORDS = st.sampled_from([
    "г", "с", "д", "п", "пос", "рп", "аул", "х", "ст", "село", "деревня",
    "город", "поселок", "хутор", "станица",
])


@given(tokens=st.lists(TAIL_TOKENS, min_size=1, max_size=7),
       name=st.one_of(st.just(""), WORD, ORG_NAME))
def test_idempotent_comma_tokens(tokens, name):
    """Повторный split_salon_name не меняет результат (запятые)."""
    address = ", ".join(tokens)
    first = split_salon_name(address, name)
    assert split_salon_name(*first) == first
    assert first[0] or not address.strip()
    if name.strip():
        assert first[1] == name.strip()


@given(tokens=st.lists(TAIL_TOKENS, min_size=1, max_size=7),
       name=st.one_of(st.just(""), WORD, ORG_NAME))
def test_idempotent_space_tokens(tokens, name):
    """Повторный split_salon_name не меняет результат (пробелы)."""
    address = " ".join(tokens)
    first = split_salon_name(address, name)
    assert split_salon_name(*first) == first


@given(tokens=st.lists(TAIL_TOKENS, min_size=1, max_size=6),
       name=st.sampled_from(["Другой салон", "ООО «Ромашка»", "Ромашка", "АО «Лютик»"]))
def test_column_name_is_preserved(tokens, name):
    """Непустая колонка «Наименование» всегда важнее найденного в адресе."""
    clean, sal = split_salon_name(", ".join(tokens), name)
    assert sal == name
    assert isinstance(clean, str)


@given(address=st.text(alphabet=" \t", max_size=8),
       name=st.sampled_from(["Ромашка", "ООО «Ромашка»", " Другой салон "]))
def test_empty_address_returns_empty(address, name):
    """Пустой/пробельный адрес → пустой адрес и имя колонки без пробелов."""
    assert split_salon_name(address, name) == ("", name.strip())


@given(prefix=PREFIXES, name=ORG_NAME)
def test_repeated_org_tail(prefix, name):
    """Задвоенный org-хвост снимается за один вызов (идемпотентность)."""
    address = f"{prefix}, {name}, {name}"
    assert split_salon_name(address, "") == (prefix, name)


@given(prefix=PREFIXES, name=WORD)
def test_repeated_column_name(prefix, name):
    """Задвоенное имя из колонки снимается до стабильного адреса."""
    address = f"{prefix}, {name}, {name}"
    assert split_salon_name(address, name) == (prefix, name)


@given(prefix=PREFIXES, name=ORG_NAME)
def test_org_tail_without_comma(prefix, name):
    """Адрес с запятой + имя с орг-формой через пробел → (адрес, имя)."""
    assert split_salon_name(f"{prefix} {name}", "") == (prefix, name)


@given(prefix=PLACE_PREFIXES, name=ORG_NAME)
def test_no_comma_single_segment_org_name_unchanged(prefix, name):
    """Без запятой и колонки правило 2 не применяется — сегмент не режем."""
    address = f"{prefix} {name}"
    assert split_salon_name(address, "") == (address, "")


@given(prefix=PREFIXES, name=WORD)
def test_simple_name_no_comma_after_house(prefix, name):
    """Простое имя без орг-формы режется после номера дома и без запятой."""
    assert split_salon_name(f"{prefix} {name}", name) == (prefix, name)


@given(prefix=PLACE_PREFIXES, name=WORD)
def test_simple_name_after_place_word_not_cut(prefix, name):
    """«ТЛЦ Ромашка» без номера дома имя простое не режет — консервативно."""
    address = f"{prefix} {name}"
    assert split_salon_name(address, name) == (address, name)


@given(zero=st.integers(min_value=1, max_value=999), name=WORD)
def test_simple_name_after_house_number_is_cut(zero, name):
    """«…, д. N Ромашка» с колонкой «Ромашка» — имя отрезается."""
    prefix = f"г. Москва, ул. Ленина, д. {zero}"
    assert split_salon_name(f"{prefix} {name}", name) == (prefix, name)


@given(prefix=PREFIXES, name=WORD)
def test_simple_name_after_house_with_comma(prefix, name):
    """С запятой точный хвост из колонки отрезается всегда."""
    address = f"{prefix}, {name}"
    assert split_salon_name(address, name) == (prefix, name)


@given(name=WORD)
def test_street_name_is_not_cut(name):
    """«ул. Ромашка» — адресное слово, а не салон: имя не режет адрес."""
    address = f"г. Москва, ул. {name}"
    assert split_salon_name(address, name) == (address, name)


@given(name=WORD)
def test_city_name_is_not_cut(name):
    """«г. Ромашка» — город, а не салон."""
    address = f"г. {name}"
    assert split_salon_name(address, name) == (address, name)


@given(name=WORD, prefix=st.sampled_from([
    "г. Москва, ТЦ", "г. Москва, БЦ", "г. Москва, ЖК", "г. Москва, ТРЦ",
    "г. Москва, м.", "г. Москва, ст.", "г. Москва, аэропорт",
    "г. Москва, гостиница", "Московская область, г.о.", "г. Москва, офис",
]))
def test_address_word_prefix_is_not_cut(name, prefix):
    """Совпадение с адресным словом («ТЦ», «БЦ», «м.», «г.о.»…) адрес не режет."""
    address = f"{prefix} {name}"
    assert split_salon_name(address, name) == (address, name)


@given(day=st.integers(min_value=1, max_value=31),
       month=st.sampled_from([
           "января", "февраля", "марта", "апреля", "мая", "июня",
           "июля", "августа", "сентября", "октября", "ноября", "декабря",
       ]))
def test_date_named_street_not_cut(day, month):
    """«ул. 8 Марта»: число в названии улицы — не дом, имя «Марта» не режем."""
    name = month.capitalize()
    address = f"г. Москва, ул. {day} {name}"
    assert split_salon_name(address, name) == (address, name)


@given(name=ORG_NAME)
def test_org_name_after_place_words_is_cut(name):
    """Имя с орг-формой после «ТЛЦ»/«склад» режется всегда."""
    assert split_salon_name(f"ТЛЦ {name}", name) == ("ТЛЦ", name)
    assert split_salon_name(f"склад {name}", name) == ("склад", name)


@given(prefix=PREFIXES, name=WORD)
def test_clean_address_unchanged(prefix, name):
    """Чистый адрес без хвоста не меняется."""
    assert split_salon_name(prefix, name) == (prefix, name)


@given(marker=st.sampled_from(HOUSE_MARKERS))
def test_mixed_tail_after_every_house_marker(marker):
    """Любой маркер дома/помещения остаётся в адресе, имя — с орг-формой."""
    address = f"г. Москва, ул. Ленина, {marker} 4 ООО «Ромашка»"
    assert split_salon_name(address, "") == (
        f"г. Москва, ул. Ленина, {marker} 4",
        "ООО «Ромашка»",
    )


@given(marker=st.sampled_from([m for m in HOUSE_MARKERS if m != "№"]))
def test_mixed_tail_after_dotted_house_marker(marker):
    """Маркер с точкой («влд. 4», «офис. 3» …) — тот же разбор."""
    address = f"г. Москва, ул. Ленина, {marker}. 4 ООО «Ромашка»"
    assert split_salon_name(address, "") == (
        f"г. Москва, ул. Ленина, {marker}. 4",
        "ООО «Ромашка»",
    )


@given(marker=st.sampled_from(HOUSE_MARKERS), num=st.integers(min_value=1, max_value=999),
       name=WORD)
def test_suffix_simple_name_after_every_house_marker(marker, num, name):
    """Простое имя из колонки после любого маркера дома/помещения режется."""
    prefix = f"г. Москва, ул. Ленина, {marker} {num}"
    assert split_salon_name(f"{prefix} {name}", name) == (prefix, name)


@given(name=WORD)
def test_mixed_tail(name):
    """«строение 11 АВТОМАГ ООО»: адрес и имя делятся без запятой."""
    address = f"г. Москва, ул. Ленина, д. 5, строение 11 {name.upper()} ООО"
    assert split_salon_name(address, "") == (
        "г. Москва, ул. Ленина, д. 5, строение 11",
        f"{name.upper()} ООО",
    )


@given(name=WORD)
def test_mixed_tail_column_wins(name):
    """С заполненной колонкой имя колонки важнее найденного хвоста."""
    address = f"г. Москва, ул. Ленина, д. 5, строение 11 {name.upper()} ООО"
    assert split_salon_name(address, "Другой салон") == (
        "г. Москва, ул. Ленина, д. 5, строение 11",
        "Другой салон",
    )


@given(prefix=PREFIXES, name=ORG_NAME)
def test_exact_org_tail_with_column(prefix, name):
    """Точный org-хвост с запятой и колонкой отрезается."""
    assert split_salon_name(f"{prefix}, {name}", name) == (prefix, name)


@given(prefix=PREFIXES, word=WORD)
def test_quotes_and_case_tail_matched_by_column(prefix, word):
    """Кавычки/регистр в хвосте не мешают точному совпадению с колонкой."""
    address = f'{prefix}, ООО "{word.upper()}"'
    name = f"ООО «{word}»"
    assert split_salon_name(address, name) == (prefix, name)


@given(name=WORD)
def test_partial_word_not_cut(name):
    """Середина слова не режется: «АВТО…» при имени-хвосте не трогаем."""
    address = f"г. Москва, ул. Ленина, д. 5, АВТО{name.upper()}"
    partial = name.upper()
    assert split_salon_name(address, partial) == (address, partial)


@given(city=st.tuples(WORD, WORD).map(lambda pair: f"{pair[0]}-{pair[1]}"))
def test_extract_city_hyphen(city):
    """Дефисный город («Санкт-Петербург») извлекается целиком."""
    address = f"г. {city}, ул. Ленина, д. 1"
    assert extract_city(address) == city.lower()
    assert city_for_document(address) == extract_city(address).title()


@given(city=st.tuples(WORD, WORD).map(lambda pair: f"{pair[0]} {pair[1]}"))
def test_extract_city_two_words(city):
    """Город из двух слов («Нижний Новгород») извлекается целиком."""
    address = f"г. {city}, ул. Ленина, д. 1"
    assert extract_city(address) == city.lower()


@given(index=st.integers(min_value=1000, max_value=999999),
       sep=st.sampled_from([", ", ". ", " "]),
       city=st.tuples(WORD, WORD).map(lambda pair: f"{pair[0]}-{pair[1]}"))
def test_extract_city_with_index(index, sep, city):
    """Индекс в начале не мешает городу, документу и населённому пункту."""
    address = f"{index}{sep}г. {city}, ул. Ленина, д. 1"
    assert extract_city(address) == city.lower()
    assert city_for_document(address) == city.title()
    assert settlement_from_address(address) == city


@given(text=st.text(alphabet=" \t", max_size=6),
       default=st.text(alphabet=CYR, min_size=1, max_size=10))
def test_city_default_for_empty(text, default):
    """Нет адреса — city_for_document возвращает свой default."""
    assert extract_city(text) == ""
    assert city_for_document(text, default) == default


@given(marker=MARKER_WORDS, name=WORD)
def test_settlement_by_marker(marker, name):
    """Маркер населённого пункта + слово → это слово."""
    address = f"область, {marker}. {name}, ул. Ленина, д. 1"
    assert settlement_from_address(address) == name


@given(marker=MARKER_WORDS, first=WORD, second=WORD)
def test_settlement_two_word_name(marker, first, second):
    """Название из двух слов извлекается целиком."""
    address = f"область, {marker}. {first} {second}, ул. Ленина, д. 1"
    assert settlement_from_address(address) == f"{first} {second}"


@given(text=st.text(alphabet=CYR + " ", min_size=10, max_size=40).filter(
    lambda t: t.strip()))
def test_settlement_no_marker_is_empty(text):
    """Без маркера населённый пункт не выдумывается."""
    assert settlement_from_address(text) == ""


@given(marker=MARKER_WORDS, name=WORD.filter(
    lambda w: w.casefold() not in A._PLACE_STOP_WORDS))
def test_short_place_label_uses_settlement(marker, name):
    """Без имени салона короткая подпись берёт населённый пункт."""
    address = f"область, {marker}. {name}, ул. Ленина, д. 1"
    assert short_place_label(address, "") == name


@given(form=st.sampled_from(A.ORG_FORMS), name=WORD,
       quotes=st.sampled_from(["«»", '""', "''"]))
def test_short_place_label_strips_legal_form(form, name, quotes):
    """Орг-форма и кавычки в имени снимаются."""
    label = f"{form} {quotes[0]}{name}{quotes[1]}"
    assert short_place_label("г. Москва, ул. Ленина, д. 1", label) == name


@given(text=st.text(alphabet=CYR + " ", min_size=30, max_size=80).filter(
    lambda t: t.strip()), limit=st.integers(min_value=8, max_value=25))
def test_short_place_label_truncation(text, limit):
    """Длинный адрес без маркеров обрезается до limit с многоточием."""
    normalized = " ".join(text.split())
    expected = normalized if len(normalized) <= limit else (
        normalized[:limit].rstrip(" ,;.") + "…"
    )
    assert short_place_label(text, "", limit=limit) == expected


@given(text=st.text(alphabet=CYR + " ,.;-", min_size=0, max_size=20))
def test_normalize_idempotent(text):
    """normalize_salon_text идемпотентна и не зависит от регистра."""
    once = normalize_salon_text(text)
    assert normalize_salon_text(once) == once
    assert normalize_salon_text(once.upper()) == once


@given(word=WORD, quotes=st.sampled_from(["«»", '""', "''", "„“", "``"]))
def test_normalize_quotes_and_case(word, quotes):
    """Кавычки, регистр и пробелы не мешают сравнению наименований."""
    noisy = f"  {quotes[0]}{word.upper()}{quotes[1]}  "
    assert normalize_salon_text(noisy) == normalize_salon_text(word)


@given(index=st.integers(min_value=1000, max_value=999999),
       sep=st.sampled_from([", ", ". ", " ", " - "]),
       body=st.tuples(WORD, WORD).map(lambda p: f"г. {p[0]}, ул. {p[1]}, д. 1"))
def test_clean_address_from_index(index, sep, body):
    """Ведущий индекс (4–6 цифр) снимается; чистый адрес не меняется."""
    assert clean_address_from_index(f"{index}{sep}{body}") == body
    assert clean_address_from_index(body) == body


@given(index=st.integers(min_value=1000, max_value=999999),
       punct=st.sampled_from([",", ",,", ",,,", " - ", ". "]),
       body=st.tuples(WORD, WORD).map(lambda p: f"г. {p[0]}, ул. {p[1]}, д. 1"))
def test_clean_address_from_index_leading_punctuation(index, punct, body):
    """Лишняя пунктуация после индекса тоже снимается."""
    assert clean_address_from_index(f" {index}{punct} {body}") == body


@given(text=st.text(min_size=0, max_size=40,
                    alphabet=CYR + " ,.;-№0123456789"))
def test_extract_city_lowercase(text):
    """extract_city всегда возвращает нижний регистр (или пустую строку)."""
    assert extract_city(text) == extract_city(text).lower()


@given(address=st.text(alphabet=CYR + " ", min_size=0, max_size=5))
def test_short_place_empty(address):
    """Пустой адрес и имя → пустая короткая подпись."""
    if not address.strip():
        assert short_place_label(address, "") == ""
