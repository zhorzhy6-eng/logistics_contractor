#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты профиля своей организации (services/etrn/profile.py).

Профиль — единственное место, где хранятся реквизиты НАШЕЙ организации
для титула ЭТрН. Проверяется: белый список ключей (файл могли править
руками), атомарная запись, терпимое чтение битого файла и отсутствие
файла при первом запуске.
"""

import json

from services.etrn.profile import (
    ADDRESS_FIELDS,
    FIELDS,
    clean_profile,
    load_profile,
    save_profile,
)

PROFILE = {
    "full_name": 'ООО "Тест-Логистик"',
    "inn": "7701234567",
    "kpp": "770101001",
    "phone": "+79001234567",
    "director_name": "Ахмедов Тимур Артурович",
    "director_position": "Генеральный директор",
    "address": {
        "postal_code": "105064",
        "region_code": "77",
        "city": "Москва",
        "street": "ул Земляной Вал",
        "house": "9",
    },
}


def test_missing_file_gives_empty_profile(tmp_path):
    assert load_profile(str(tmp_path / "нет.json")) == {}


def test_save_and_load_roundtrip(tmp_path):
    path = tmp_path / "profile.json"

    assert save_profile(PROFILE, str(path)) is True
    loaded = load_profile(str(path))

    assert loaded["inn"] == "7701234567"
    assert loaded["address"]["region_code"] == "77"
    assert loaded["director_position"] == "Генеральный директор"


def test_unknown_keys_are_dropped(tmp_path):
    path = tmp_path / "profile.json"
    data = dict(PROFILE, secret="нет", фейк="поле")

    save_profile(data, str(path))
    with open(path, encoding="utf-8") as handle:
        stored = json.load(handle)

    assert "secret" not in stored and "фейк" not in stored
    assert set(stored) <= set(FIELDS) | {"address"}


def test_empty_values_are_not_stored(tmp_path):
    path = tmp_path / "profile.json"
    save_profile({"full_name": "ООО", "inn": "  ", "kpp": ""}, str(path))

    stored = load_profile(str(path))
    assert "inn" not in stored and "kpp" not in stored


def test_broken_json_gives_empty_profile(tmp_path):
    path = tmp_path / "profile.json"
    path.write_text("{битый json", encoding="utf-8")

    assert load_profile(str(path)) == {}


def test_non_dict_json_gives_empty_profile(tmp_path):
    path = tmp_path / "profile.json"
    path.write_text("[1, 2, 3]", encoding="utf-8")

    assert load_profile(str(path)) == {}


def test_address_limited_to_known_fields(tmp_path):
    path = tmp_path / "profile.json"
    save_profile(
        {"full_name": "ООО", "address": {"city": "Москва", "чужое": "поле"}},
        str(path),
    )
    loaded = load_profile(str(path))

    assert loaded["address"] == {"city": "Москва"}
    assert set(loaded["address"]) <= set(ADDRESS_FIELDS)


def test_clean_profile_accepts_none():
    assert clean_profile(None) == {}
    assert clean_profile({}) == {}


def test_save_creates_parent_directory(tmp_path):
    path = tmp_path / "config" / "etrn_profile.json"

    assert save_profile(PROFILE, str(path)) is True
    assert path.is_file()
