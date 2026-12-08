# -*- coding: utf-8 -*-
"""
Выбор заказчика из справочника: чистые помощники списка (09.12.2026).

Вкладки «Заказчик» больше нет: заказчиков в работе два (ООО
«ТЕХНОЛОГИСТИКА», ИП Хейгетян), и пятнадцать полей реквизитов на каждый
договор — лишняя работа. Заказчик выбирается селектором на вкладке
«Договор», а список строится этими функциями.

Проверяется:
  * ключ организации: ИНН, а без него — нормализованное наименование;
  * дубли схлопываются, остаётся самая полная запись;
  * порядок — по наименованию, чтобы селектор не прыгал;
  * поиск записи по id → ИНН → наименованию.
"""

import pytest

from ui.customer_selection import (
    customer_key,
    customer_title,
    digits,
    find_customer,
    normalize_name,
    unique_customers,
)


#: Две организации так, как они лежат в рабочем справочнике: с дублями
#: (кавычки разные, регистр разный) и без вида лица у старой записи.
TECHNO_OLD = {
    "id": 6,
    "full_name": 'Общество с ограниченной ответственностью "ТЕХНОЛОГИСТИКА"',
    "short_name": 'ООО "ТЕХНОЛОГИСТИКА"',
    "inn": "9709112631",
    "kpp": "",
    "entity_type": "",
}
TECHNO_FULL = {
    "id": 8,
    "full_name": "Общество с ограниченной ответственностью «ТЕХНОЛОГИСТИКА»",
    "short_name": "ООО «ТЕХНОЛОГИСТИКА»",
    "inn": "9709112631",
    "kpp": "770801001",
    "ogrn": "1205000062882",
    "legal_address": "101000, Город Москва, пер Уланский, д. 22",
    "director_name": "Ахмедов Тимур Артурович",
    "entity_type": "ООО (с НДС)",
}
IP_HEYGETYAN = {
    "id": 1,
    "full_name": "Индивидуальный предприниматель Хейгетян Елена Валентиновна",
    "short_name": "ИП Хейгетян Е. В.",
    "inn": "616610295207",
    "entity_type": "ИП",
}
MARKER = {"id": 4, "full_name": "МАРКЕРЗАКАЗЧИК ООО Заказчик", "inn": ""}


def test_normalize_name_drops_quotes_case_and_yo():
    """«ООО "ТЕХНОЛОГИСТИКА"» и «ООО «Технологистика»» — одно и то же."""
    assert normalize_name('ООО "ТЕХНОЛОГИСТИКА"') == "ооо технологистика"
    assert normalize_name("ООО «Технологистика»") == "ооо технологистика"
    assert normalize_name("ООО «Алёнушка»") == normalize_name("ООО «Аленушка»")


def test_digits_keeps_only_numbers():
    """ИНН с пробелами и дефисами сравнивается по цифрам."""
    assert digits("770 911-2631") == "7709112631"
    assert digits(None) == ""


def test_customer_key_prefers_inn():
    """ИНН важнее наименования: у одной организации написания разные."""
    assert customer_key(TECHNO_FULL) == "inn:9709112631"
    assert customer_key(TECHNO_OLD) == "inn:9709112631"


def test_customer_key_falls_back_to_name():
    """Без ИНН ключом становится наименование."""
    record = {"full_name": "ИП Хейгетян Е. В."}
    assert customer_key(record) == "name:ип хейгетян е в"


def test_customer_key_is_empty_for_empty_record():
    """Пустая карточка ключа не имеет — её нельзя ни с чем склеить."""
    assert customer_key({}) == ""


def test_unique_customers_keeps_most_complete_record():
    """
    Из дублей остаётся самая полная запись.

    В рабочем справочнике 7 копий ТЕХНОЛОГИСТИКИ: в селектор должна попасть
    одна — с КПП, ОГРН и адресом, а не «голая» ранняя запись.
    """
    unique = unique_customers([TECHNO_OLD, TECHNO_FULL, IP_HEYGETYAN])

    assert len(unique) == 2
    techno = [record for record in unique if record["inn"] == "9709112631"]
    assert len(techno) == 1
    assert techno[0]["id"] == 8, "осталась неполная запись"
    assert techno[0]["kpp"] == "770801001"


def test_unique_customers_sorted_by_name():
    """Порядок — по наименованию: список в селекторе не прыгает."""
    unique = unique_customers([TECHNO_FULL, IP_HEYGETYAN])

    assert [customer_title(record) for record in unique] == [
        "ИП Хейгетян Е. В.", "ООО «ТЕХНОЛОГИСТИКА»",
    ]


def test_unique_customers_keeps_empty_records():
    """
    Пустую карточку список не выбрасывает.

    Это сигнал оператору, что в справочнике мусор: если молча скрыть, он
    останется в базе навсегда.
    """
    unique = unique_customers([MARKER, {}])

    assert len(unique) == 2


def test_unique_customers_ignores_non_dict_items():
    """Мусор вместо словарей не роняет построение списка."""
    assert unique_customers(["не запись", None]) == []


def test_find_customer_by_id():
    """«Открыть в форме» ищет запись по ссылке договора — по id."""
    records = unique_customers([TECHNO_OLD, TECHNO_FULL, IP_HEYGETYAN])

    found = find_customer(records, {"id": 1})

    assert found is not None and found["inn"] == "616610295207"


def test_find_customer_by_inn_before_name():
    """
    Распознавание ищет по ИНН, даже если наименование в документе другое.

    В договоре заказчик может быть назван иначе («ООО Технологистика» без
    кавычек) — ИНН надёжнее.
    """
    records = unique_customers([TECHNO_FULL, IP_HEYGETYAN])

    found = find_customer(records, {"full_name": "ООО ТЕХНОЛОГИСТИКА",
                                    "inn": "9709112631"})

    assert found is not None and found["id"] == 8


def test_find_customer_by_name_only():
    """
    Без ИНН остаётся наименование — в том числе сокращённое.

    В справочнике лежит полное имя ИП, а в документе его пишут коротко
    («ИП Хейгетян Е.В.»); поиск сверяет оба написания.
    """
    records = [dict(IP_HEYGETYAN)]

    found = find_customer(records, {"full_name": "ИП Хейгетян Е.В."})

    assert found is not None and found["id"] == 1


def test_find_customer_returns_none_for_unknown():
    """Заказчика нет в справочнике — None (окно оставит его «из документа»)."""
    records = unique_customers([TECHNO_FULL])

    assert find_customer(records, {"full_name": "ООО «ЛЕКСА»",
                                   "inn": "4217210811"}) is None
    assert find_customer(records, None) is None


def test_customer_title_prefers_short_name():
    """В селекторе — короткое имя, если оно есть."""
    assert customer_title(TECHNO_FULL) == "ООО «ТЕХНОЛОГИСТИКА»"
    assert customer_title({"full_name": "ООО «Ромашка»"}) == "ООО «Ромашка»"
    assert customer_title(None) == ""
