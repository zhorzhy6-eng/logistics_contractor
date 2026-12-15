# -*- coding: utf-8 -*-
"""Презентер окна ЭТрН (PLAN-A, S1.5): чистая логика без Qt.

Тесты идут в unit-слое (CI), потому что UI-тесты окна ЭТрН в CI пока не
входят (дыра S4.2). Здесь — то, что не требует виджетов: границы модуля,
нумерация накладных, подсказки, пункты комбо, значения таблицы груза.
"""

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from ui.etrn import presenter


def _dialog(**kwargs):
    """Минимальный двойник окна: только поля, которые читает презентер."""
    base = {
        "contract": SimpleNamespace(loadings=[], unloadings=[]),
        "manual_unloadings": [],
        "vehicles": [],
        "unloading_rows": [],
        "cargo_table": None,
    }
    base.update(kwargs)
    return SimpleNamespace(**base)


class _NoCells:
    """Таблица без ячеек: значения берутся только из vehicles."""

    def item(self, row, column):
        return None

    def cellWidget(self, row, column):
        return None


def test_presenter_has_no_qt_and_no_db_imports():
    """Граница S1.5: презентер не импортирует PyQt5/PySide6 и db."""
    path = (
        Path(__file__).resolve().parents[3] / "ui" / "etrn" / "presenter.py"
    )
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".")[0])
    assert "PyQt5" not in roots
    assert "PySide6" not in roots
    assert "db" not in roots
    assert "QMessageBox" not in source


@pytest.mark.parametrize("number, offset, expected", [
    ("07122026-42", 0, "07122026-42"),
    ("07122026-42", 1, "07122026-43"),
    ("07122026-42", 2, "07122026-44"),
    ("42", 1, "43"),
    ("ТЛ-894", 1, "ТЛ-895"),
    ("ТЛ", 1, "ТЛ/2"),
    ("", 1, ""),
])
def test_next_document_number(number, offset, expected):
    assert presenter.next_document_number(number, offset) == expected


def test_problems_hint_points_to_block():
    hint = presenter.problems_hint(
        ["заказчик перевозки: не заполнен телефон (в Т1 он обязателен)"]
    )
    assert "Стороны" in hint
    cargo_hint = presenter.problems_hint(
        ["груз, S9 SX Premium: не заполнена масса брутто"]
    )
    assert "Груз" in cargo_hint


def test_problems_hint_empty_for_unknown():
    assert presenter.problems_hint(["неизвестная проблема"]) == ""


def test_normalize_plate():
    assert presenter.normalize_plate(" а123вс 77 ") == "А123ВС77"
    assert presenter.normalize_plate(None) == ""


def test_loading_combo_spec_labels_selection_and_tooltip():
    dialog = _dialog(contract=SimpleNamespace(loadings=[
        {"address": "Склад 1"},
        {"address": "Склад 2"},
    ]))
    spec = presenter.loading_combo_spec(dialog, {"loading_index": 2})
    assert spec.items == [
        ("— не указано", 0), ("1. Склад 1", 1), ("2. Склад 2", 2),
    ]
    assert spec.selected_index == 2
    assert spec.tooltip == "Склад 1\nСклад 2"


def test_loading_combo_spec_truncates_long_address():
    dialog = _dialog(contract=SimpleNamespace(loadings=[
        {"address": "П" * 60},
    ]))
    spec = presenter.loading_combo_spec(dialog, {})
    address = spec.items[1][0]
    assert address.startswith("1. " + "П" * 37 + "…")
    assert address.endswith("…")


def test_loading_combo_spec_single_loading_repeats_item():
    """Одна погрузка: пункт «единственное место» дублирует data=1 (как было)."""
    dialog = _dialog(contract=SimpleNamespace(loadings=[
        {"address": "Склад 1"},
    ]))
    spec = presenter.loading_combo_spec(dialog, {"loading_index": 0})
    assert spec.items == [
        ("— не указано", 0),
        ("1. Склад 1", 1),
        ("1. единственное место", 1),
    ]
    assert spec.selected_index == 0


def test_loading_combo_spec_without_loadings_has_placeholder():
    spec = presenter.loading_combo_spec(_dialog(), {})
    assert spec.items == [("— не указано", 0)]
    assert spec.selected_index == 0
    assert spec.tooltip == "Места погрузки не заданы"


def test_unloading_combo_spec_labels_selection_and_tooltip():
    dialog = _dialog(
        contract=SimpleNamespace(
            loadings=[],
            unloadings=[
                {"address": "Уфа, адрес 1", "salon_name": "Салон 1"},
                {"address": "Уфа, адрес 2", "name": "Салон 2"},
            ],
        ),
        manual_unloadings=[{"address": "Уфа, адрес 3"}],
    )
    services = SimpleNamespace(get_address=lambda record_id: {})
    spec = presenter.unloading_combo_spec(
        dialog, services, {"unloading_index": 3},
    )
    assert spec.items == [
        ("— не указано", 0),
        ("1. Салон 1 — Уфа, адрес 1", 1),
        ("2. Салон 2 — Уфа, адрес 2", 2),
        ("3. — Уфа, адрес 3", 3),
    ]
    assert spec.selected_index == 3
    assert spec.tooltip == "Уфа, адрес 1\nУфа, адрес 2\nУфа, адрес 3"


def test_unloading_combo_spec_truncates_long_address():
    long_address = "У" * 60
    dialog = _dialog(contract=SimpleNamespace(
        loadings=[],
        unloadings=[{"address": long_address, "salon_name": "Салон"}],
    ))
    services = SimpleNamespace(get_address=lambda record_id: {})
    spec = presenter.unloading_combo_spec(dialog, services, {})
    assert spec.items[1][0] == "1. Салон — " + "У" * 42 + "…"


def test_cargo_table_rows_merge_vehicle_known_memory_and_spec():
    """Значения строки: поле машины → память по VIN → справочник моделей."""
    dialog = _dialog(
        vehicles=[
            {"vin": "V1", "brand_model": "M1", "mass": ""},
            {"vin": "V2", "brand_model": "M2", "mass": "1500"},
        ],
        cargo_table=_NoCells(),
    )
    services = SimpleNamespace(
        get_vehicle_sizes=lambda vins: {
            "V1": {"mass": "1700", "length": "4.5"},
        },
        get_spec=lambda kind, model: {
            "mass_kg": "1800", "length_m": "5", "width_m": "2",
            "height_m": "1.8", "volume_m3": "16.0",
        },
    )

    rows = presenter.cargo_table_rows(dialog, services)

    assert rows[0]["mass"] == "1700"       # память по VIN главнее справочника
    assert rows[0]["length"] == "4.5"
    assert rows[0]["width"] == "2"
    assert rows[0]["height"] == "1.8"
    assert rows[0]["volume"] == "16.0"
    assert rows[1]["mass"] == "1500"       # поле машины главнее всего
    assert rows[1]["length"] == "5"


def test_cargo_table_rows_survive_broken_memory():
    dialog = _dialog(
        vehicles=[{"vin": "V1", "brand_model": "M1"}],
        cargo_table=_NoCells(),
    )

    def boom(vins):
        raise RuntimeError("память недоступна")

    services = SimpleNamespace(
        get_vehicle_sizes=boom,
        get_spec=lambda kind, model: {"mass_kg": "1800"},
    )
    rows = presenter.cargo_table_rows(dialog, services)
    assert rows[0]["mass"] == "1800"


def test_cargo_pairs_are_unique_and_sorted():
    dialog = _dialog(
        vehicles=[
            {"vin": "V1", "loading_index": 2, "unloading_index": 1},
            {"vin": "V2", "loading_index": 1, "unloading_index": 1},
            {"vin": "V3", "loading_index": 2, "unloading_index": 1},
            {"vin": "V4", "loading_index": 1, "unloading_index": 2},
        ],
        cargo_table=_NoCells(),
    )
    assert presenter.cargo_pairs(dialog) == [(1, 1), (1, 2), (2, 1)]
