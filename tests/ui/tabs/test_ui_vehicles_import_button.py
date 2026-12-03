#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Кнопка «Импорт из Excel» на вкладке «Перевозимые авто».

Оператор получает таблицу от заказчика и раньше копировал VIN и адреса
руками. Кнопка стоит рядом с «Добавить ТС» и только СООБЩАЕТ о намерении:
файл выбирается и переносится в форму через диалог, который открывает
главное окно (вкладка не знает про Excel).
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _tab(qt_app):
    from ui.tabs.vehicles_tab import VehiclesTab

    widget = VehiclesTab()
    widget.setParent(None)
    return widget


def test_import_button_exists(qt_app):
    tab = _tab(qt_app)
    assert tab.btn_import_excel is not None
    assert "Импорт из Excel" in tab.btn_import_excel.text()
    assert tab.btn_import_excel.toolTip(), "у кнопки есть подсказка"
    assert "таблиц" in tab.btn_import_excel.toolTip().lower()
    tab.deleteLater()


def test_import_button_is_in_tab_button_row(qt_app):
    """Кнопка импорта — там же, где пополнение таблицы машин."""
    tab = _tab(qt_app)
    assert tab.btn_add is not None
    assert tab.btn_remove is not None
    assert tab.btn_import_excel.parentWidget() is tab
    assert tab.btn_add.parentWidget() is tab
    tab.deleteLater()


def test_click_emits_import_requested(qt_app):
    from PyQt5.QtTest import QSignalSpy

    tab = _tab(qt_app)
    spy = QSignalSpy(tab.import_requested)
    tab.btn_import_excel.click()
    assert len(spy) == 1
    tab.deleteLater()


def test_import_does_not_change_vehicle_table(qt_app):
    """Нажатие кнопки само по себе строк не добавляет: сначала предпросмотр."""
    tab = _tab(qt_app)
    tab.btn_add.click()
    before = tab.table.rowCount()
    tab.btn_import_excel.click()
    assert tab.table.rowCount() == before
    tab.deleteLater()
