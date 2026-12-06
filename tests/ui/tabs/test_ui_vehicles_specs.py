#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты кнопки «🔎 Габариты» на вкладке «Перевозимые авто».

Порядок, который проверяется: справочник моделей (проверенные данные) →
GigaChat (черновик с подтверждением) → ручной ввод. Ничего не попадает
в таблицу без явного действия оператора.

Сеть и модальные окна подменяются, база — временная.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt5.QtWidgets import QApplication, QMessageBox, QTableWidgetItem  # noqa: E402

MODEL = "GS8IIFL GX Premium"


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def tab(isolated_db, qt_app):
    from ui.tabs.vehicles_tab import VehiclesTab

    widget = VehiclesTab()
    yield widget
    widget.deleteLater()


@pytest.fixture
def dialogs(monkeypatch):
    """Модальные окна не останавливают тест."""
    from ui.tabs import vehicles_tab as module

    shown = {"question": [], "information": [], "warning": []}
    monkeypatch.setattr(
        module.QMessageBox, "question",
        staticmethod(lambda *args, **kwargs: shown["question"].append(args)
                     or QMessageBox.Yes),
    )
    monkeypatch.setattr(
        module.QMessageBox, "information",
        staticmethod(lambda *args, **kwargs: shown["information"].append(args)),
    )
    monkeypatch.setattr(
        module.QMessageBox, "warning",
        staticmethod(lambda *args, **kwargs: shown["warning"].append(args)),
    )
    return shown


def prepare_row(tab, model: str = MODEL) -> int:
    """Строка с моделью, выделенная в таблице."""
    tab._on_add_vehicle()
    row = tab.table.rowCount() - 1
    tab.table.setItem(row, tab.COL_BRAND, QTableWidgetItem(model))
    tab.table.setCurrentCell(row, tab.COL_VIN)
    return row


def test_button_exists(tab):
    assert tab.btn_specs.text() == "🔎 Габариты"


def test_no_row_selected(tab, dialogs):
    tab._on_lookup_specs()

    assert dialogs["information"], "нужно попросить выбрать строку"


def test_empty_model(tab, dialogs):
    tab._on_add_vehicle()
    tab.table.setCurrentCell(0, tab.COL_VIN)

    tab._on_lookup_specs()

    assert dialogs["information"], "без модели искать нечего"


def test_from_directory(tab, dialogs, isolated_db):
    """Справочник: масса берётся без обращения к GigaChat."""
    from services.etrn.model_specs import save_spec

    save_spec("cargo", MODEL, {"mass_kg": "2020", "length_m": "4.98"})
    row = prepare_row(tab)

    tab._on_lookup_specs()

    assert tab.table.item(row, tab.COL_MASS).text() == "2020"
    assert dialogs["information"]


def test_from_gigachat_with_confirmation(tab, dialogs, monkeypatch):
    from services.etrn import model_specs_llm

    monkeypatch.setattr(
        model_specs_llm, "ask_model_specs",
        lambda kind, model, client=None: {
            "values": {"mass_kg": "2020", "length_m": "4.98"},
            "confidence": 0.95, "reason": "gac.ru", "model": model,
        },
    )
    saved = []
    monkeypatch.setattr(
        model_specs_llm, "apply_result",
        lambda kind, model, result: saved.append((kind, model)) or True,
    )
    row = prepare_row(tab)

    tab._on_lookup_specs()

    assert dialogs["question"], "перед применением — подтверждение"
    assert tab.table.item(row, tab.COL_MASS).text() == "2020"
    assert saved and saved[0][0] == "cargo"


def test_gigachat_value_is_marked_draft(tab, dialogs, monkeypatch):
    """Масса из GigaChat помечается как черновик, а не выдаётся за точную."""
    from services.etrn import model_specs_llm

    monkeypatch.setattr(
        model_specs_llm, "ask_model_specs",
        lambda kind, model, client=None: {
            "values": {"mass_kg": "1915"}, "confidence": 0.9,
        },
    )
    monkeypatch.setattr(model_specs_llm, "apply_result", lambda *a, **k: True)
    row = prepare_row(tab, "Aion V EX")

    tab._on_lookup_specs()

    item = tab.table.item(row, tab.COL_MASS)
    assert "gigachat" in item.toolTip().lower()


def test_gigachat_rejected_by_operator(tab, dialogs, monkeypatch):
    from services.etrn import model_specs_llm
    from ui.tabs import vehicles_tab as module

    monkeypatch.setattr(
        model_specs_llm, "ask_model_specs",
        lambda kind, model, client=None: {
            "values": {"mass_kg": "2020"}, "confidence": 0.5,
        },
    )
    monkeypatch.setattr(
        module.QMessageBox, "question",
        staticmethod(lambda *args, **kwargs: QMessageBox.No),
    )
    row = prepare_row(tab)

    tab._on_lookup_specs()

    assert tab.table.item(row, tab.COL_MASS) is None or (
        tab.table.item(row, tab.COL_MASS).text() == ""
    )


def test_gigachat_no_data(tab, dialogs, monkeypatch):
    from services.etrn import model_specs_llm

    monkeypatch.setattr(
        model_specs_llm, "ask_model_specs", lambda kind, model, client=None: None
    )
    prepare_row(tab, "Неизвестная модель")

    tab._on_lookup_specs()

    assert dialogs["information"], "нужно сказать, что данных нет"


def test_gigachat_unavailable(tab, dialogs, monkeypatch):
    from services.etrn import model_specs_llm

    def boom(kind, model, client=None):
        raise model_specs_llm.SpecsUnavailable("нет ключа")

    monkeypatch.setattr(model_specs_llm, "ask_model_specs", boom)
    prepare_row(tab)

    tab._on_lookup_specs()

    assert dialogs["warning"], "недоступность GigaChat — предупреждение"
