#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты зеркала перевозимых автомобилей: поля строки, ключ строки, конфликты.

ШАГ «Зеркало перевозимых автомобилей». Проверяется публичное ядро
(core/mirror.py):

  * `_vehicle_rows` умеет и прежний вызов «перечень одинаковых ключей», и
    отображение {ключ источника: ключ цели}; ссылки на записи справочника
    переносятся как есть (числом), пустые строки отбрасываются, лишние
    сверх предела — тоже;
  * `FieldProfile` с `row_key` опознаёт строки по VIN (а без VIN — по
    отпечатку полей) и даёт построчные различия: изменение и удаление;
  * `collect_conflicts` показывает конфликт ПО СТРОКЕ (было / стало именно
    этой машины), а чистое добавление конфликтом не считает;
  * `address_link` переносит ссылку на запись справочника, сопоставляя её
    по id или по нормализованному адресу, и никогда не создаёт дублей.

Qt здесь не нужен: цель — заглушка с `_tab_by_key` и `get_data`.
Данные синтетические, ПДн нет.
"""

import pytest

import core.mirror as mirror_module
from core.mirror import (
    FieldProfile,
    MirrorPlan,
    _vehicle_rows,
    address_link,
    collect_conflicts,
)

#: Поля строки машины, по которым ядро сравнивает строки цели.
VEHICLE_KEYS = ("brand_model", "vin", "loading_point", "unloading_point", "mass")

#: Машины так, как их отдаёт вкладка «Перевозимые автомобили» Экспедиторства.
VEHICLES = [
    {
        "vin": "EC3TEUMB0T0002608",
        "brand_model": "JETOUR T2",
        "mass": "1500",
        "loading_address": "183052, г. Мурманск, пр. Кольский, д. 53",
        "loading_address_id": 11,
        "unloading_address": "г. Пятигорск, Бештаугорское шоссе 17",
        "unloading_address_id": 22,
        "loading_index": 1,
        "unloading_index": 1,
        "plate_number": "А123ВС77",
    },
    {
        "vin": "EC3TEUMB0T0002609",
        "brand_model": "JETOUR T3",
        "mass": "1600",
        "loading_address": "г. Мурманск, ул. Портовая, д. 7",
        "loading_address_id": 12,
        "unloading_address": "г. Ставрополь, ул. Доваторцев, д. 40",
        "unloading_address_id": 23,
    },
]

#: Отображение полей источника на колонки целевой вкладки.
FIELD_MAP = {
    "brand_model": "brand_model",
    "vin": "vin",
    "loading_address": "loading_point",
    "unloading_address": "unloading_point",
    "mass": "mass",
}

#: Ссылки на записи справочника адресов: переносятся без приведения к строке.
LINKS = (
    ("loading_address_id", "loading_point_id"),
    ("unloading_address_id", "unloading_point_id"),
)

#: Строки в виде целевой вкладки (то, что несёт план зеркала).
ROWS = _vehicle_rows(VEHICLES, FIELD_MAP, identifiers=LINKS)


# ─────────────────────────────────────────────────────────────
# _vehicle_rows: какие поля и в каком виде
# ─────────────────────────────────────────────────────────────

def test_vehicle_rows_old_call_keeps_only_listed_keys():
    """Прежний вызов (перечень ключей) работает как раньше — только они."""
    rows = _vehicle_rows(VEHICLES, ("brand_model", "vin"))

    assert rows == [
        {"brand_model": "JETOUR T2", "vin": "EC3TEUMB0T0002608"},
        {"brand_model": "JETOUR T3", "vin": "EC3TEUMB0T0002609"},
    ]
    assert "mass" not in rows[0]


def test_vehicle_rows_maps_source_keys_to_target_keys():
    """Отображение {ключ источника: ключ цели}: имена на сторонах разные."""
    rows = _vehicle_rows(VEHICLES, FIELD_MAP)

    assert rows[0]["loading_point"] == "183052, г. Мурманск, пр. Кольский, д. 53"
    assert rows[0]["unloading_point"] == "г. Пятигорск, Бештаугорское шоссе 17"
    assert rows[0]["mass"] == "1500"
    assert "loading_address" not in rows[0]
    assert rows[0]["brand_model"] == "JETOUR T2"


def test_vehicle_rows_carry_address_links_as_is():
    """Ссылка на запись справочника — число, а не строка: id не портится."""
    rows = _vehicle_rows(VEHICLES, FIELD_MAP, identifiers=LINKS)

    assert rows[0]["loading_point_id"] == 11
    assert isinstance(rows[0]["loading_point_id"], int)
    assert rows[0]["unloading_point_id"] == 22


def test_vehicle_rows_drop_empty_rows_and_broken_items():
    """Пустая строка и не-словарь машинами не считаются."""
    rows = _vehicle_rows(
        [VEHICLES[0], {}, {"brand_model": "", "vin": "", "mass": ""}, "мусор", None],
        FIELD_MAP,
    )

    assert len(rows) == 1
    assert rows[0]["vin"] == "EC3TEUMB0T0002608"


def test_vehicle_rows_limit_drops_extra_cars():
    """Сверх предела строки не переносятся: в бланк цели больше не влезает."""
    rows = _vehicle_rows(VEHICLES, FIELD_MAP, limit=1)

    assert [row["vin"] for row in rows] == ["EC3TEUMB0T0002608"]

    assert len(_vehicle_rows(VEHICLES, FIELD_MAP, limit=12)) == 2


def test_vehicle_rows_without_limit_returns_everything():
    """Без предела ограничения нет (прежнее поведение)."""
    vehicles = [
        {"brand_model": f"CAR {number}", "vin": f"VIN{number:014d}"}
        for number in range(30)
    ]

    assert len(_vehicle_rows(vehicles, ("brand_model", "vin"))) == 30


# ─────────────────────────────────────────────────────────────
# FieldProfile: ключ строки и построчные различия
# ─────────────────────────────────────────────────────────────

@pytest.fixture
def vehicle_profile() -> FieldProfile:
    """Профиль сравнения списка машин: весь набор полей, ключ строки — VIN."""
    return FieldProfile(VEHICLE_KEYS, row_key="vin")


def test_profile_without_row_key_keeps_row_key_empty():
    """Старый профиль (только keys) работает как раньше — по умолчанию пусто."""
    profile = FieldProfile(("brand_model", "vin"))

    assert profile.row_key == ""
    assert profile.keys == ("brand_model", "vin")


def test_row_identity_is_vin(vehicle_profile):
    """Строка с VIN опознаётся по нему."""
    assert vehicle_profile.row_identity({"vin": "EC3TEUMB0T0002608"}) != \
        vehicle_profile.row_identity({"vin": "EC3TEUMB0T0002609"})
    assert vehicle_profile.row_identity({"vin": "EC3TEUMB0T0002608"}) == \
        vehicle_profile.row_identity(
            {"vin": "EC3TEUMB0T0002608", "brand_model": "JETOUR T2"}
        )


def test_row_identity_without_vin_uses_all_fields(vehicle_profile):
    """Без VIN строки различаются отпечатком полей, а не все подряд «одной»."""
    first = {"brand_model": "Lada Vesta", "mass": "1400"}
    other = {"brand_model": "Lada Vesta", "mass": "1500"}

    assert vehicle_profile.row_identity(first) != vehicle_profile.row_identity(other)


def test_row_changes_reports_changed_and_removed_rows(vehicle_profile):
    """Изменённая строка — пара «было / стало», удалённая — пара со вторым {}."""
    old = [dict(row) for row in ROWS]
    changed = [dict(row) for row in ROWS]
    changed[0]["mass"] = "1550"
    changed.pop()

    changes = vehicle_profile.row_changes(old, changed)

    assert len(changes) == 2
    old_row, new_row = changes[0]
    assert old_row["mass"] == "1500"
    assert new_row["mass"] == "1550"
    assert changes[1][0]["vin"] == "EC3TEUMB0T0002609"
    assert changes[1][1] == {}


def test_row_changes_ignores_pure_additions(vehicle_profile):
    """Добавленная строка конфликтом не считается: она ничего не затирает."""
    old = [dict(row) for row in ROWS]
    added = [dict(row) for row in ROWS] + [{
        "brand_model": "NEW", "vin": "NEWVIN00000000001", "mass": "1700",
    }]

    assert vehicle_profile.row_changes(old, added) == []


def test_row_changes_equal_rows_have_no_differences(vehicle_profile):
    """Одинаковые списки различий не дают."""
    old = [dict(row) for row in ROWS]

    assert vehicle_profile.row_changes(old, [dict(row) for row in old]) == []


def test_row_changes_matches_rows_without_vin_by_signature(vehicle_profile):
    """Строка без VIN сопоставляется по набору полей, а не с первой попавшейся."""
    old = [{"brand_model": "Lada Vesta", "vin": "", "mass": "1400"}]
    same = [{"brand_model": "Lada Vesta", "vin": "", "mass": "1400"}]
    other = [{"brand_model": "Lada Vesta", "vin": "", "mass": "1500"}]

    assert vehicle_profile.row_changes(old, same) == []
    # Правка строки без VIN опознаётся как удаление: опознать её иначе нельзя.
    changes = vehicle_profile.row_changes(old, other)
    assert changes == [(old[0], {})]


# ─────────────────────────────────────────────────────────────
# collect_conflicts: построчные конфликты списка машин
# ─────────────────────────────────────────────────────────────

class _Tab:
    """Вкладка цели: отдаёт свои данные."""

    def __init__(self, data):
        self.data = dict(data)

    def get_data(self):
        return dict(self.data)


class _Target:
    """Окно цели: вкладка по ключу (как в BaseContractWindow._tab_by_key)."""

    def __init__(self, **tabs):
        self._tabs = tabs

    def _tab_by_key(self, key):
        return self._tabs.get(key)


@pytest.fixture
def vehicle_target_profile(monkeypatch, vehicle_profile):
    """Подменяет карты целей: тип «demo» сравнивает машины построчно."""
    profiles = {"demo": {"cargo_tab": {"vehicles": vehicle_profile}}}
    monkeypatch.setattr(mirror_module, "target_profiles", lambda: profiles)
    return profiles


def _plan(rows):
    return MirrorPlan(tabs={"cargo_tab": {"vehicles": [dict(row) for row in rows]}})


def test_conflict_is_reported_per_vehicle(vehicle_target_profile):
    """Одна изменённая машина — один конфликт с её парой «было / стало»."""
    changed = [dict(row) for row in ROWS]
    changed[0]["mass"] = "1550"
    target = _Target(cargo_tab=_Tab({"vehicles": [dict(row) for row in ROWS]}))

    conflicts = collect_conflicts(target, _plan(changed), target_type="demo")

    assert len(conflicts) == 1
    tab_key, field, old_row, new_row = conflicts[0]
    assert (tab_key, field) == ("cargo_tab", "vehicles")
    assert old_row["vin"] == "EC3TEUMB0T0002608"
    assert old_row["mass"] == "1500"
    assert new_row["mass"] == "1550"


def test_conflict_when_point_differs_in_target(vehicle_target_profile):
    """Расхождение ТОЧКИ в цели — тот же построчный конфликт."""
    target_rows = [dict(row) for row in ROWS]
    target_rows[1]["loading_point"] = "другой адрес"
    target = _Target(cargo_tab=_Tab({"vehicles": target_rows}))

    conflicts = collect_conflicts(target, _plan(ROWS), target_type="demo")

    assert len(conflicts) == 1
    assert conflicts[0][2]["loading_point"] == "другой адрес"
    assert conflicts[0][3]["loading_point"] == ROWS[1]["loading_point"]


def test_removed_vehicle_is_a_conflict(vehicle_target_profile):
    """Машина есть в цели, но удалена в источнике — конфликт, а не тишина."""
    target = _Target(cargo_tab=_Tab({"vehicles": [dict(row) for row in ROWS]}))

    conflicts = collect_conflicts(
        target, _plan(ROWS[:1]), target_type="demo"
    )

    assert len(conflicts) == 1
    assert conflicts[0][2]["vin"] == "EC3TEUMB0T0002609"
    assert conflicts[0][3] == {}


def test_added_vehicle_is_not_a_conflict(vehicle_target_profile):
    """Новая машина в источнике — не перезапись: вопроса оператору нет."""
    added = [dict(row) for row in ROWS] + [
        {"brand_model": "NEW", "vin": "NEWVIN00000000001"}
    ]
    target = _Target(cargo_tab=_Tab({"vehicles": [dict(row) for row in ROWS]}))

    assert collect_conflicts(target, _plan(added), target_type="demo") == []


def test_empty_target_list_is_not_a_conflict(vehicle_target_profile):
    """Пустой список цели заполняется молча."""
    target = _Target(cargo_tab=_Tab({"vehicles": []}))

    assert collect_conflicts(target, _plan(ROWS), target_type="demo") == []


def test_profile_without_row_key_compares_whole_list(monkeypatch):
    """Без ключа строки список сравнивается целиком — прежнее поведение."""
    profiles = {"demo": {"cargo_tab": {"vehicles": FieldProfile(("brand_model", "vin"))}}}
    monkeypatch.setattr(mirror_module, "target_profiles", lambda: profiles)

    target_rows = [{"brand_model": "ДРУГАЯ МОДЕЛЬ", "vin": "X0000000000000001"}]
    target = _Target(cargo_tab=_Tab({"vehicles": target_rows}))

    conflicts = collect_conflicts(target, _plan(ROWS), target_type="demo")

    assert len(conflicts) == 1
    tab_key, field, old_value, new_value = conflicts[0]
    assert (tab_key, field) == ("cargo_tab", "vehicles")
    assert old_value == target_rows
    assert len(new_value) == 2


# ─────────────────────────────────────────────────────────────
# address_link: ссылка на запись справочника адресов
# ─────────────────────────────────────────────────────────────

#: Справочник адресов так, как его отдаёт db.crud.addresses.get_addresses.
DIRECTORY = [
    {"id": 11, "address": "183052, г. Мурманск, пр. Кольский, д. 53"},
    {"id": 12, "address": "г. Мурманск, ул. Портовая, д. 7"},
]


def test_address_link_keeps_record_id_of_same_record():
    """Запись с тем же id и тем же адресом — ссылка остаётся как пришла."""
    record_id, address = address_link(
        11, "183052, г. Мурманск, пр. Кольский, д. 53", DIRECTORY
    )

    assert record_id == 11
    assert address == "183052, г. Мурманск, пр. Кольский, д. 53"


def test_address_link_finds_record_by_normalized_address():
    """Адрес записан иначе (регистр, лишние знаки) — запись находится по смыслу."""
    record_id, address = address_link(
        None, "183052, г.Мурманск пр.Кольский д.53", DIRECTORY
    )

    assert record_id == 11
    # Наружу отдаётся адрес источника: цель показывает то, что видит оператор.
    assert address == "183052, г.Мурманск пр.Кольский д.53"


def test_address_link_matches_quotes_and_yo():
    """«ё» и кавычки в наименовании записи сравнению не мешают."""
    directory = [{"id": 5, "address": "г. Королёв, ул. Ленина, д. 5"}]

    assert address_link(None, "г. Королев, ул. Ленина, д. 5", directory)[0] == 5


def test_address_link_without_match_keeps_input_link():
    """Своей записи нет — исходная ссылка остаётся, новая не создаётся."""
    record_id, address = address_link(7, "г. Тверь, ул. Мира, д. 1", DIRECTORY)

    assert record_id == 7
    assert address == "г. Тверь, ул. Мира, д. 1"
    # Справочник не пополнился: зеркало ничего в него не пишет.
    assert len(DIRECTORY) == 2


def test_address_link_without_address_has_no_link():
    """Точка без адреса точкой не является: ни ссылки, ни текста."""
    assert address_link(7, "", DIRECTORY) == ("", "")
    assert address_link(7, None, DIRECTORY) == ("", "")


def test_address_link_reads_source_point_address_id_key():
    """
    Строка точки Экспедиторства хранит ту же ссылку ключом `address_id`.

    Справочник отдаёт `id`, а точка — `address_id`: это одна и та же ссылка,
    и правило обязано понимать оба имени.
    """
    points = [{"address_id": 12, "address": "г. Мурманск, ул. Портовая, д. 7"}]

    assert address_link(None, "г. Мурманск, ул. Портовая, д. 7", points) == (
        12, "г. Мурманск, ул. Портовая, д. 7",
    )


def test_address_link_with_empty_directory_keeps_link():
    """Своего справочника у стороны нет — ссылка переносится как есть."""
    assert address_link(7, "г. Тверь, ул. Мира, д. 1") == (
        7, "г. Тверь, ул. Мира, д. 1",
    )
