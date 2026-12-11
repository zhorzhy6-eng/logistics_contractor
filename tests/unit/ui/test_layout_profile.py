#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
UI-LAYOUT: модель профиля раскладки (ui/layout_profile.py).

Модуль не знает про Qt, поэтому проверяется как обычные данные: чтение,
нормализация, порядок, JSON и «плохой профиль не ломает раскладку».
"""

import json

import pytest

from ui import layout_profile as lp


# ─────────────────────────────────────────────────────────────
# Заводская раскладка
# ─────────────────────────────────────────────────────────────
def test_default_layout_is_empty_and_default():
    layout = lp.default_layout()
    assert layout == {"version": 1, "windows": {}}
    assert lp.is_default(layout)
    assert lp.window_section(layout, "perevozka") == lp.empty_window()


def test_empty_window_has_all_braches():
    window = lp.empty_window()
    assert window[lp.KIND_TABS] == {"hidden": [], "order": []}
    assert window[lp.KIND_BUTTONS]["hidden"] == []
    assert window[lp.KIND_BUTTONS]["order"] == []
    assert window[lp.KIND_BUTTONS]["slot"] == {}


def test_window_keys_are_known_contract_types():
    # Ключи окон — значения ContractType, а не литералы: раскладка адресуется
    # тому же ключу, что реестр типов.
    from core.contracts.contract_types import ContractType

    assert set(lp.WINDOW_KEYS) == {ContractType.PEREVOZKA.value, ContractType.ARENDA_TS.value}
    assert set(lp.WINDOW_TITLES) == set(lp.WINDOW_KEYS)


# ─────────────────────────────────────────────────────────────
# Нормализация: битый профиль не ломает программу
# ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("raw", [None, "", 42, [], "строка", {"windows": 5}])
def test_normalize_returns_default_for_junk(raw):
    assert lp.is_default(lp.normalize_layout(raw))


def test_normalize_drops_unknown_windows():
    layout = lp.normalize_layout({"windows": {"chuzhoy": {"tabs": {"hidden": ["x"]}}}})
    assert "chuzhoy" not in layout["windows"]


def test_normalize_drops_unknown_slot():
    layout = lp.normalize_layout({
        "windows": {"perevozka": {"buttons": {"slot": {"btn_etrn": "zhaba"}}}},
    })
    assert layout["windows"] == {}


def test_normalize_keeps_known_slot():
    layout = lp.normalize_layout({
        "windows": {"perevozka": {"buttons": {"slot": {"btn_etrn": "header"}}}},
    })
    assert lp.slot_of(layout, "perevozka", "btn_etrn", lp.SLOT_ACTIONS) == lp.SLOT_HEADER
    assert lp.slot_of(layout, "perevozka", "btn_journal", lp.SLOT_ACTIONS) == lp.SLOT_ACTIONS


def test_normalize_cleans_ids():
    layout = lp.normalize_layout({
        "windows": {"perevozka": {"tabs": {
            "hidden": ["carrier", "carrier", "  ", None, 5, "x" * 200],
        }}},
    })
    assert lp.hidden_ids(layout, "perevozka", lp.KIND_TABS) == ["carrier"]


def test_normalize_strips_spaces_around_ids():
    layout = lp.normalize_layout({
        "windows": {"perevozka": {"tabs": {"order": ["  driver  "]}}},
    })
    assert lp.order_ids(layout, "perevozka", lp.KIND_TABS) == ["driver"]


def test_normalize_preserves_old_profile_without_version():
    layout = lp.normalize_layout({
        "windows": {"arenda_ts": {"tabs": {"hidden": ["Экипаж"]}}},
    })
    assert layout["version"] == lp.LAYOUT_VERSION
    assert lp.hidden_ids(layout, "arenda_ts", lp.KIND_TABS) == ["Экипаж"]


def test_normalize_caps_list_length():
    many = [f"item{i}" for i in range(lp.MAX_ITEMS + 20)]
    layout = lp.normalize_layout({
        "windows": {"perevozka": {"tabs": {"order": many}}},
    })
    assert len(lp.order_ids(layout, "perevozka", lp.KIND_TABS)) == lp.MAX_ITEMS


def test_normalize_accepts_cyrillic_ids():
    # У окон типа ключ раздела — подпись вкладки (русская), это нормально.
    layout = lp.normalize_layout({
        "windows": {"arenda_ts": {"tabs": {"hidden": ["Тягач и полуприцеп"]}}},
    })
    assert lp.is_hidden(layout, "arenda_ts", lp.KIND_TABS, "Тягач и полуприцеп")


# ─────────────────────────────────────────────────────────────
# Порядок
# ─────────────────────────────────────────────────────────────
def test_ordered_ids_puts_preferred_first_and_keeps_rest():
    available = ["carrier", "driver", "trailer", "vehicles", "contract"]
    assert lp.ordered_ids(available, ["contract", "driver"]) == [
        "contract", "driver", "carrier", "trailer", "vehicles",
    ]


def test_ordered_ids_ignores_unknown_and_duplicates():
    available = ["a", "b", "c"]
    assert lp.ordered_ids(available, ["zzz", "b", "b", "a"]) == ["b", "a", "c"]


def test_ordered_ids_never_loses_new_items():
    # Профиль, сохранённый до появления раздела, не должен его терять.
    assert lp.ordered_ids(["a", "b", "new"], ["b"]) == ["b", "a", "new"]


def test_ordered_ids_empty_preferred_keeps_natural_order():
    assert lp.ordered_ids(["a", "b"], []) == ["a", "b"]


def test_visible_ids_excludes_hidden():
    available = ["a", "b", "c"]
    assert lp.visible_ids(available, ["b"], ["c", "a"]) == ["c", "a"]


def test_visible_ids_all_hidden():
    assert lp.visible_ids(["a", "b"], ["a", "b"]) == []


# ─────────────────────────────────────────────────────────────
# Изменение профиля
# ─────────────────────────────────────────────────────────────
def test_with_layout_sets_hidden_and_order():
    layout = lp.with_layout(
        lp.default_layout(), "perevozka", lp.KIND_TABS,
        hidden=["vehicles"], order=["contract", "driver"],
    )
    assert lp.hidden_ids(layout, "perevozka", lp.KIND_TABS) == ["vehicles"]
    assert lp.order_ids(layout, "perevozka", lp.KIND_TABS) == ["contract", "driver"]


def test_with_layout_does_not_mutate_source():
    source = lp.default_layout()
    lp.with_layout(source, "perevozka", lp.KIND_TABS, hidden=["vehicles"])
    assert lp.is_default(source)


def test_with_layout_none_keeps_previous_value():
    layout = lp.with_layout(
        lp.default_layout(), "perevozka", lp.KIND_TABS, hidden=["vehicles"],
    )
    layout = lp.with_layout(layout, "perevozka", lp.KIND_TABS, order=["driver"])
    assert lp.hidden_ids(layout, "perevozka", lp.KIND_TABS) == ["vehicles"]
    assert lp.order_ids(layout, "perevozka", lp.KIND_TABS) == ["driver"]


def test_with_layout_empty_lists_return_to_default():
    layout = lp.with_layout(
        lp.default_layout(), "perevozka", lp.KIND_TABS, hidden=["vehicles"],
    )
    layout = lp.with_layout(layout, "perevozka", lp.KIND_TABS, hidden=[], order=[""])
    assert lp.is_default(layout)


def test_layouts_of_two_windows_are_independent():
    layout = lp.with_layout(
        lp.default_layout(), "perevozka", lp.KIND_TABS, hidden=["vehicles"],
    )
    layout = lp.with_layout(layout, "arenda_ts", lp.KIND_TABS, hidden=["Экипаж"])
    assert lp.hidden_ids(layout, "perevozka", lp.KIND_TABS) == ["vehicles"]
    assert lp.hidden_ids(layout, "arenda_ts", lp.KIND_TABS) == ["Экипаж"]


def test_with_slot_moves_button():
    layout = lp.with_slot(lp.default_layout(), "arenda_ts", "create_contract", lp.SLOT_HEADER)
    assert lp.slot_of(layout, "arenda_ts", "create_contract", lp.SLOT_ACTIONS) == lp.SLOT_HEADER


def test_with_slot_unknown_slot_removes_record():
    layout = lp.with_slot(lp.default_layout(), "perevozka", "btn_etrn", lp.SLOT_HEADER)
    layout = lp.with_slot(layout, "perevozka", "btn_etrn", "нет-такого")
    assert lp.is_default(layout)


def test_reset_window_returns_factory_look():
    layout = lp.with_layout(
        lp.default_layout(), "perevozka", lp.KIND_TABS, hidden=["vehicles"],
    )
    layout = lp.with_layout(layout, "arenda_ts", lp.KIND_TABS, hidden=["Экипаж"])
    layout = lp.reset_window(layout, "perevozka")
    assert not lp.is_hidden(layout, "perevozka", lp.KIND_TABS, "vehicles")
    assert lp.is_hidden(layout, "arenda_ts", lp.KIND_TABS, "Экипаж")


# ─────────────────────────────────────────────────────────────
# JSON
# ─────────────────────────────────────────────────────────────
def test_json_roundtrip_keeps_cyrillic_and_structure():
    layout = lp.with_layout(
        lp.default_layout(), "arenda_ts", lp.KIND_TABS,
        hidden=["Экипаж"], order=["Договор", "Арендатор"],
    )
    text = lp.layout_to_json(layout)
    assert "Экипаж" in text and "\\u" not in text
    restored, error = lp.layout_from_json(text)
    assert error == ""
    assert lp.hidden_ids(restored, "arenda_ts", lp.KIND_TABS) == ["Экипаж"]
    assert lp.order_ids(restored, "arenda_ts", lp.KIND_TABS) == ["Договор", "Арендатор"]


def test_json_from_broken_text_returns_default_and_message():
    layout, error = lp.layout_from_json("{это не json")
    assert error
    assert lp.is_default(layout)


def test_json_from_empty_text_returns_message():
    layout, error = lp.layout_from_json("")
    assert error
    assert lp.is_default(layout)


def test_json_from_list_returns_message():
    layout, error = lp.layout_from_json(json.dumps([1, 2, 3]))
    assert error
    assert lp.is_default(layout)


def test_json_from_normalized_text_is_stable():
    text = lp.layout_to_json(lp.default_layout())
    again = lp.layout_to_json(lp.normalize_layout(json.loads(text)))
    assert text == again
