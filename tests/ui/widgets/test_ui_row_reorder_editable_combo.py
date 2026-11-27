#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты копирования выпадающего списка при переносе строки (ui/widgets/row_reorder).

ШАГ «Груз как в Экспедиторстве». В таблице «Груз» разовой аренды точки
погрузки и выгрузки — РЕДАКТИРУЕМЫЕ списки точек маршрута: точку можно
выбрать из списка, а можно вписать адрес руками или получить его
распознаванием. При переносе строки мышью Qt уничтожает виджеты удаляемой
строки, поэтому `clone_cell_widget` копирует список заново — и вписанный
текст обязан пережить эту пересборку, иначе адрес молча пропадёт.

Qt — в offscreen-режиме.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

pytest.importorskip("PyQt5")

from PyQt5.QtWidgets import QApplication, QComboBox  # noqa: E402

from ui.widgets.row_reorder import ReorderableTable, clone_cell_widget  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    """Одно приложение Qt на модуль (offscreen)."""
    return QApplication.instance() or QApplication([])


def _editable_combo(qapp) -> QComboBox:
    """Редактируемый список точек: пустой пункт + две точки (адрес в itemData)."""
    combo = QComboBox()
    combo.setEditable(True)
    combo.addItem("", "")
    combo.addItem("ООО «Салон», г. Москва, ул. Мира, д. 1", "г. Москва, ул. Мира, д. 1")
    combo.addItem("г. Тверь, ул. Мира, д. 2", "г. Тверь, ул. Мира, д. 2")
    return combo


def test_clone_keeps_typed_text(qapp):
    """Вписанный руками адрес копируется вместе со списком."""
    combo = _editable_combo(qapp)
    combo.setEditText("г. Тверь, ул. Новая, д. 5")

    clone = clone_cell_widget(combo)

    assert clone.isEditable() is True
    assert clone.currentText() == "г. Тверь, ул. Новая, д. 5"
    assert clone.count() == combo.count()


def test_clone_keeps_selected_item_and_hidden_address(qapp):
    """Выбранный пункт переезжает вместе со скрытыми данными (адресом)."""
    combo = _editable_combo(qapp)
    combo.setCurrentIndex(1)

    clone = clone_cell_widget(combo)

    assert clone.currentIndex() == 1
    assert clone.currentData() == "г. Москва, ул. Мира, д. 1"


def test_row_move_keeps_typed_address(qapp):
    """Перенос строки таблицы не теряет адрес, вписанный в список."""
    table = ReorderableTable(2, 1)
    first = _editable_combo(qapp)
    first.setEditText("г. Тверь, ул. Новая, д. 5")
    second = _editable_combo(qapp)
    second.setCurrentIndex(2)
    table.setCellWidget(0, 0, first)
    table.setCellWidget(1, 0, second)

    assert table.move_row(0, 1) is True

    moved = table.cellWidget(1, 0)
    assert moved.currentText() == "г. Тверь, ул. Новая, д. 5"
    assert table.cellWidget(0, 0).currentData() == "г. Тверь, ул. Мира, д. 2"
