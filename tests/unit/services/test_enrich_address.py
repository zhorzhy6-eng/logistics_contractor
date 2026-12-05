#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты обогащения справочника адресов данными DaData.

Проверяется services/enrich_address.py без сети и без Qt: клиент DaData
подменяется заглушкой, поэтому тесты быстрые и не зависят от ключей.

Что важно зафиксировать:

  * структурированный адрес раскладывается по колонкам справочника,
    а часовой пояс — в сдвиг «+03:00» (его ждёт ЭТрН);
  * заполненное вручную не затирается — правило «пустое заполняем»;
  * ошибка DaData — это замечание в отчёте, а не исключение;
  * в отчёт оператору не попадают значения (адреса, телефоны).
"""

import pytest

from infrastructure.api.dadata import timezone_offset
from services.enrich_address import (
    address_values,
    enrich_record,
    lookup_address,
    lookup_party,
    merge_values,
    party_values,
    summarize,
)

#: Разобранный адрес, каким его отдаёт чистка DaData.
CLEANED = {
    "value": "г Москва, ул Земляной Вал, д 9",
    "city": "Москва",
    "street": "ул Земляной Вал",
    "house": "9",
    "flat": "1/8",
    "region": "г Москва",
    "postal_code": "105064",
    "fias_id": "0c5b2444-70a0-4932-980c-b4dc0d3f02b5",
    "geo_lat": "55.75",
    "geo_lon": "37.65",
    "qc_geo": 0,
    "region_code": "77",
    "region_name": "Москва",
    "area": "",
    "settlement": "",
    "block": "",
    "city_type": "г",
    "timezone": "UTC+3",
    "timezone_offset": "+03:00",
}

#: Реквизиты организации, какими их отдаёт DaData.
PARTY = {
    "full_name": 'Общество с ограниченной ответственностью "КАР АЦ"',
    "short_name": 'ООО "КАР АЦ"',
    "inn": "7701234567",
    "kpp": "770101001",
    "ogrn": "1027700132195",
    "legal_address": "г Москва, ул Тверская, д 1",
    "director_name": "Иванов Иван Иванович",
    "director_position": "Генеральный директор",
    "entity_type": "LEGAL",
    "status": "ACTIVE",
    "phone": "+7 495 123-45-67",
    "email": "info@example.ru",
}


class FakeClient:
    """Заглушка клиента DaData: никаких сетевых вызовов."""

    def __init__(self, cleaned=None, party=None, parties=None,
                 suggested=None, address_error=None, party_error=None,
                 suggest_error=None):
        self.cleaned = cleaned
        self.party = party
        self.parties = parties or []
        self.suggested = suggested or []
        self.address_error = address_error
        self.party_error = party_error
        self.suggest_error = suggest_error
        self.calls = []

    def clean_address(self, address):
        self.calls.append(("clean_address", address))
        if self.address_error:
            raise self.address_error
        return self.cleaned

    def suggest_addresses(self, query, count=5):
        self.calls.append(("suggest_addresses", query))
        if self.suggest_error:
            raise self.suggest_error
        return self.suggested

    def find_party_by_inn(self, inn):
        self.calls.append(("find_party_by_inn", inn))
        if self.party_error:
            raise self.party_error
        return self.party

    def suggest_parties(self, query, count=5):
        self.calls.append(("suggest_parties", query))
        if self.party_error:
            raise self.party_error
        return self.parties


# ─────────────────────────────────────────────────────────────
# Часовой пояс
# ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw, expected", [
    ("UTC+3", "+03:00"),
    ("UTC+03", "+03:00"),
    ("UTC+05:30", "+05:30"),
    ("UTC-12", "-12:00"),
    ("UTC+14", "+14:00"),
])
def test_timezone_offset_formats(raw, expected):
    assert timezone_offset(raw) == expected


@pytest.mark.parametrize("raw", ["", None, "MSK", "UTC", "UTC+99", "  "])
def test_timezone_offset_unparsed(raw):
    """Непонятный пояс — пустая строка, а не «+00:00» наугад."""
    assert timezone_offset(raw) == ""


# ─────────────────────────────────────────────────────────────
# Раскладка ответа по колонкам
# ─────────────────────────────────────────────────────────────

def test_address_values_maps_structured_fields():
    values = address_values(CLEANED)

    assert values["postal_code"] == "105064"
    assert values["region"] == "г Москва"
    assert values["region_code"] == "77"
    assert values["street"] == "ул Земляной Вал"
    assert values["house"] == "9"
    assert values["fias_id"].startswith("0c5b2444")
    assert values["timezone"] == "+03:00"
    assert values["geo_lat"] == "55.75"


def test_address_values_prefers_calculated_offset():
    """Время: если есть готовый сдвиг, «UTC+3» в колонку не попадает."""
    values = address_values({"timezone": "UTC+3", "timezone_offset": "+03:00"})
    assert values["timezone"] == "+03:00"


def test_address_values_empty_dict():
    assert address_values({}) == {}
    assert address_values(None) == {}


def test_party_values_maps_requisites():
    values = party_values(PARTY)

    assert values["salon_kpp"] == "770101001"
    assert values["salon_ogrn"] == "1027700132195"
    assert values["salon_phone"] == "+7 495 123-45-67"
    assert values["salon_email"] == "info@example.ru"
    assert values["salon_status"] == "ACTIVE"
    # Наименование и ИНН сервис в общий набор не кладёт: это графы салона.
    assert "salon_name" not in values
    assert "salon_inn" not in values


# ─────────────────────────────────────────────────────────────
# Правило «пустое заполняем, непустое не трогаем»
# ─────────────────────────────────────────────────────────────

def test_merge_fills_empty_and_keeps_manual():
    record = {"postal_code": "", "region": "г Москва (введено вручную)"}
    found = {"postal_code": "105064", "region": "г Москва"}

    values, filled, skipped = merge_values(record, found)

    assert values == {"postal_code": "105064"}
    assert filled == ["postal_code"]
    # Регион уже заполнен и отличается — в values его нет, в skipped есть.
    assert skipped == ["region"]


def test_merge_same_value_is_not_reported():
    record = {"postal_code": "105064"}
    values, filled, skipped = merge_values(record, {"postal_code": "105064"})

    assert values == {}
    assert filled == []
    assert skipped == []


def test_merge_overwrite_replaces_manual():
    record = {"region": "Москва"}
    values, filled, skipped = merge_values(
        record, {"region": "г Москва"}, overwrite=True
    )

    assert values == {"region": "г Москва"}
    assert filled == ["region"]
    assert skipped == []


def test_merge_skips_empty_values():
    values, filled, skipped = merge_values({}, {"region": "", "area": None})
    assert values == {}
    assert filled == []
    assert skipped == []


# ─────────────────────────────────────────────────────────────
# Поиск адреса и организации
# ─────────────────────────────────────────────────────────────

def test_lookup_address_ok():
    client = FakeClient(cleaned=CLEANED)
    values, notes = lookup_address(client, "Москва Земляной Вал 9")

    assert values["postal_code"] == "105064"
    assert notes == []
    assert client.calls[0][0] == "clean_address"


def test_lookup_address_without_address_does_not_call_api():
    client = FakeClient(cleaned=CLEANED)
    values, notes = lookup_address(client, "   ")

    assert values == {} and notes == []
    assert client.calls == []


def test_lookup_address_error_falls_back_to_suggestions():
    """
    CLEAN выключена в тарифе (403) — адрес разбирается подсказками.

    Это штатный режим: очистка — отдельная платная функция, а подсказки
    входят в обычный тариф и отдают ту же структуру.
    """
    client = FakeClient(
        address_error=RuntimeError("DaData: функция очистки (CLEAN) выключена"),
        suggested=[CLEANED],
    )
    values, notes = lookup_address(client, "Москва Земляной Вал 9")

    assert values["postal_code"] == "105064"
    assert values["region_code"] == "77"
    assert any("Очистка" in note for note in notes)
    assert [call[0] for call in client.calls] == [
        "clean_address", "suggest_addresses",
    ]


def test_lookup_address_both_paths_failed():
    client = FakeClient(
        address_error=RuntimeError("DaData: CLEAN выключена"),
        suggest_error=RuntimeError("DaData: сеть недоступна"),
    )
    values, notes = lookup_address(client, "Москва")

    assert values == {}
    assert len(notes) == 2


def test_lookup_address_suggestions_empty():
    client = FakeClient(cleaned=None, suggested=[])
    values, notes = lookup_address(client, "абракадабра")

    assert values == {}
    assert "не найден" in notes[0]


def test_lookup_address_without_suggest_method_keeps_note():
    """Старый клиент без suggest_addresses не должен падать."""
    class OldClient:
        def clean_address(self, address):
            raise RuntimeError("DaData: CLEAN выключена")

    values, notes = lookup_address(OldClient(), "Москва")

    assert values == {}
    assert notes and "Очистка" in notes[0]


def test_lookup_address_not_found_note():
    client = FakeClient(cleaned=None)
    values, notes = lookup_address(client, "абракадабра")

    assert values == {}
    assert "не найден" in notes[0]

def test_lookup_party_by_inn():
    client = FakeClient(party=PARTY)
    values, notes = lookup_party(client, "7701234567", "")

    assert values["salon_inn"] == "7701234567"
    assert values["salon_kpp"] == "770101001"
    assert notes == []
    assert client.calls[0][0] == "find_party_by_inn"


def test_lookup_party_by_name_when_no_inn():
    client = FakeClient(parties=[PARTY])
    values, notes = lookup_party(client, "", 'ООО "КАР АЦ"')

    assert values["salon_kpp"] == "770101001"
    assert client.calls[0][0] == "suggest_parties"


def test_lookup_party_not_found():
    client = FakeClient(party=None, parties=[])
    values, notes = lookup_party(client, "7701234567", 'ООО "НЕТ"')

    assert values == {}
    assert notes and "не найдена" in notes[0]


def test_lookup_party_error_by_inn_skips_name_search():
    """Ошибка точного поиска по ИНН — замечание, а не поход по названию."""
    client = FakeClient(party_error=RuntimeError("DaData: лимит"))
    values, notes = lookup_party(client, "7701234567", 'ООО "КАР АЦ"')

    assert values == {}
    assert "не найдена по ИНН" in notes[0]
    assert [call[0] for call in client.calls] == ["find_party_by_inn"]


# ─────────────────────────────────────────────────────────────
# Полное обогащение записи
# ─────────────────────────────────────────────────────────────

def test_enrich_record_full():
    client = FakeClient(cleaned=CLEANED, party=PARTY)
    record = {
        "address": "Москва, Земляной Вал, 9",
        "salon_name": 'ООО "КАР АЦ"',
        "salon_inn": "7701234567",
        "region": "",
        "salon_kpp": "",
    }

    result = enrich_record(client, record)

    assert result["values"]["postal_code"] == "105064"
    assert result["values"]["region_code"] == "77"
    assert result["values"]["salon_kpp"] == "770101001"
    assert result["values"]["salon_phone"] == "+7 495 123-45-67"
    assert result["values"]["enriched_at"]
    assert result["notes"] == []
    assert "postal_code" in result["filled"]


def test_enrich_record_does_not_touch_address():
    """Адрес записи не меняется: это ключ уникальности и поиск FTS."""
    client = FakeClient(cleaned=CLEANED)
    record = {"address": "Москва, Земляной Вал, 9"}

    result = enrich_record(client, record)

    assert "address" not in result["values"]


def test_enrich_record_keeps_manual_kpp():
    client = FakeClient(cleaned=CLEANED, party=PARTY)
    record = {
        "address": "",
        "salon_inn": "7701234567",
        "salon_kpp": "770101999",
    }

    result = enrich_record(client, record)

    assert "salon_kpp" not in result["values"]
    assert "salon_kpp" in result["skipped"]


def test_enrich_record_errors_do_not_raise():
    client = FakeClient(
        address_error=RuntimeError("DaData: сеть"),
        party_error=RuntimeError("DaData: сеть"),
    )
    record = {"address": "Москва", "salon_inn": "7701234567"}

    result = enrich_record(client, record)

    assert result["values"] == {}
    text = "\n".join(result["notes"])
    # Три замечания: очистка не удалась, подсказки ничего не нашли,
    # организация не найдена. Исключения наружу не выходят.
    assert len(result["notes"]) == 3
    assert "Очистка" in text and "не найден" in text and "не найдена" in text


# ─────────────────────────────────────────────────────────────
# Отчёт оператору
# ─────────────────────────────────────────────────────────────

def test_summarize_uses_human_labels_without_values():
    lines = summarize({
        "values": {},
        "filled": ["postal_code", "salon_kpp", "enriched_at"],
        "skipped": ["region"],
        "notes": ["Адрес не найден в DaData — поля адреса не заполнены"],
    })
    text = "\n".join(lines)

    assert "Заполнено: индекс, КПП" in text
    assert "время обогащения" not in text  # служебное поле наружу не идёт
    assert "Уже было заполнено" in text and "регион" in text
    assert "Адрес не найден" in text
    # Значений в отчёте нет: только названия полей.
    assert "105064" not in text


def test_summarize_empty():
    assert summarize({"values": {}, "filled": [], "skipped": [], "notes": []}) == []
