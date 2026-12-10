#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты профиля своей организации (services/etrn/profile.py).

Профиль — СНИМОК карточки организации из справочника плюс то, чего в
карточке нет. Проверяется:

  * у двух юрлиц (ООО и ИП) два независимых профиля, ключ — ИНН;
  * запись из справочника превращается в профиль (реквизиты + адрес
    строкой, который схема принимает как АдрИнф);
  * сохранённое дополняет карточку, но не затирает её реквизиты;
  * битый/старый файл не роняет чтение.
"""

import json

from services.etrn.profile import (
    ADDRESS_FIELDS,
    FIELDS,
    all_profiles,
    clean_profile,
    load_profile,
    merge_profiles,
    organizations,
    profile_from_organization,
    save_profile,
)

OOO = {
    "full_name": 'ООО "Технологистика"',
    "short_name": 'ООО "Технологистика"',
    "inn": "9709112631",
    "kpp": "770801001",
    "ogrn": "1027700000001",
    "entity_type": "ООО (с НДС)",
    "phone": "+79019300309",
    "director_name": "Ахмедов Тимур Артурович",
    "director_position": "Генеральный директор",
    "legal_address": "105064, г Москва, ул Земляной Вал, д 9",
}

IP = {
    "full_name": "ИП Хейгетян Артур Ашотович",
    "inn": "770123456005",
    "kpp": "",
    "ogrn": "310770000000012",
    "entity_type": "ИП без НДС",
    "phone": "+79001112233",
    "director_name": "Хейгетян Артур Ашотович",
    "director_position": "Индивидуальный предприниматель",
    "legal_address": "г Москва, ул Тестовая, д 1",
}


# ─────────────────────────────────────────────────────────────
# Карточка → профиль
# ─────────────────────────────────────────────────────────────

def test_profile_from_organization_takes_requisites():
    profile = profile_from_organization(OOO)

    assert profile["full_name"] == 'ООО "Технологистика"'
    assert profile["inn"] == "9709112631"
    assert profile["kpp"] == "770801001"
    assert profile["phone"] == "+79019300309"
    assert profile["director_position"] == "Генеральный директор"
    # Адрес из карточки — строкой; схема принимает его как АдрИнф.
    assert profile["address"]["text"].startswith("105064")


def test_profile_from_organization_sets_inn_key():
    assert profile_from_organization(OOO)["organization_inn"] == "9709112631"


def test_ip_gets_fio_from_name_when_director_empty():
    """У ИП поля руководителя пустые: подписывает он сам."""
    row = dict(IP)
    row["director_name"] = ""
    row["director_position"] = ""

    profile = profile_from_organization(row)

    assert profile["director_name"] == "Хейгетян Артур Ашотович"
    assert profile["director_position"] == "Индивидуальный предприниматель"


def test_ip_position_is_never_director():
    """«Генеральный директор» у ИП в карточке — ошибка, титул её не повторяет."""
    row = dict(IP, director_position="Генеральный директор")

    profile = profile_from_organization(row)

    assert profile["director_position"] == "Индивидуальный предприниматель"
    assert profile["director_name"] == "Хейгетян Артур Ашотович"


def test_ooo_keeps_card_signatory():
    profile = profile_from_organization(OOO)

    assert profile["director_name"] == "Ахмедов Тимур Артурович"
    assert profile["director_position"] == "Генеральный директор"


def test_profile_from_organization_accepts_empty():
    profile = profile_from_organization({})
    assert profile == {}


# ─────────────────────────────────────────────────────────────
# Сохранение двух организаций
# ─────────────────────────────────────────────────────────────

def test_save_requires_inn(tmp_path):
    path = tmp_path / "profile.json"
    assert save_profile({"full_name": "Без ИНН"}, str(path)) is False
    assert not path.exists()


def test_two_organizations_are_kept_apart(tmp_path):
    path = str(tmp_path / "profile.json")

    assert save_profile(profile_from_organization(OOO), path) is True
    assert save_profile(profile_from_organization(IP), path) is True

    stored = all_profiles(path)
    assert set(stored) == {"9709112631", "770123456005"}
    assert stored["770123456005"]["full_name"] == "ИП Хейгетян Артур Ашотович"

    # Последняя сохранённая выбирается по умолчанию.
    assert load_profile(path)["inn"] == "770123456005"
    assert load_profile(path, inn="9709112631")["inn"] == "9709112631"


def test_unknown_inn_falls_back_to_selected(tmp_path):
    path = str(tmp_path / "profile.json")
    save_profile(profile_from_organization(OOO), path)

    assert load_profile(path, inn="0000000000")["inn"] == "9709112631"


def test_missing_file_gives_empty_profile(tmp_path):
    assert load_profile(str(tmp_path / "нет.json")) == {}
    assert all_profiles(str(tmp_path / "нет.json")) == {}


def test_broken_json_gives_empty_profile(tmp_path):
    path = tmp_path / "profile.json"
    path.write_text("{битый", encoding="utf-8")

    assert load_profile(str(path)) == {}


def test_legacy_flat_file_is_read(tmp_path):
    """Файл первой версии (один профиль без обёртки) тоже читается."""
    path = tmp_path / "profile.json"
    path.write_text(json.dumps({
        "full_name": 'ООО "Старое"', "inn": "7701234560",
    }, ensure_ascii=False), encoding="utf-8")

    profile = load_profile(str(path))
    assert profile["full_name"] == 'ООО "Старое"'
    assert profile["organization_inn"] == "7701234560"


def test_unknown_keys_are_dropped(tmp_path):
    path = str(tmp_path / "profile.json")
    save_profile({"inn": "7701234560", "secret": "нет"}, path)

    stored = all_profiles(path)["7701234560"]
    assert "secret" not in stored
    assert set(stored) <= set(FIELDS) | {"address"}


def test_empty_values_are_not_stored(tmp_path):
    path = str(tmp_path / "profile.json")
    save_profile({"inn": "7701234560", "kpp": "  "}, path)

    assert "kpp" not in all_profiles(path)["7701234560"]


def test_address_limited_to_known_fields():
    cleaned = clean_profile({
        "inn": "7701234560",
        "address": {"city": "Москва", "чужое": "поле"},
    })
    assert cleaned["address"] == {"city": "Москва"}
    assert set(cleaned["address"]) <= set(ADDRESS_FIELDS)


# ─────────────────────────────────────────────────────────────
# Объединение карточки и сохранённого профиля
# ─────────────────────────────────────────────────────────────

def test_merge_keeps_card_requisites_and_adds_saved():
    base = profile_from_organization(OOO)
    saved = {
        "inn": "9709112631",
        "phone": "другой телефон",
        "participant_id": "2BM-9709112631-770801001-202601010000000000001",
        "address": {"postal_code": "105064", "region_code": "77"},
    }

    merged = merge_profiles(base, saved)

    assert merged["full_name"] == 'ООО "Технологистика"'   # из карточки
    assert merged["phone"] == "+79019300309"                # карточка главнее
    assert merged["participant_id"].startswith("2BM-")      # из профиля
    assert merged["address"]["region_code"] == "77"         # дополнено
    assert merged["address"]["text"]                        # строка осталась


def test_merge_fills_empty_card_fields():
    base = profile_from_organization({"inn": "7701234560", "full_name": "ООО"})
    merged = merge_profiles(base, {"phone": "+79001234567", "kpp": "770101001"})

    assert merged["phone"] == "+79001234567"
    assert merged["kpp"] == "770101001"


def test_merge_accepts_empty_saved():
    base = profile_from_organization(OOO)
    assert merge_profiles(base, {}) == base
    assert merge_profiles({}, {}) == {}


# ─────────────────────────────────────────────────────────────
# Список организаций из справочника
# ─────────────────────────────────────────────────────────────

def test_organizations_without_base_returns_empty(monkeypatch):
    import db.database as database

    def boom(*args, **kwargs):
        raise RuntimeError("базы нет")

    monkeypatch.setattr(database, "get_all_organizations", boom)
    assert organizations() == []


def test_organizations_deduplicates_by_inn(monkeypatch):
    import db.database as database

    def fake(is_carrier=False):
        # Одна и та же организация заведена и заказчиком, и перевозчиком.
        return [OOO] if not is_carrier else [OOO, IP]

    monkeypatch.setattr(database, "get_all_organizations", fake)

    rows = organizations()
    assert [row["inn"] for row in rows] == ["770123456005", "9709112631"]
