#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты вкладки «Перевозимые автомобили»: масса и точки маршрута в строке.

ШАГ «Зеркало перевозимых автомобилей». Проверяется ИСТОЧНИК данных:

  * колонка «Масса» есть, пуста по умолчанию и читается `get_data()`;
  * выбранная точка погрузки/выгрузки отдаётся не только номером пункта
    списка, но и адресом и ссылкой на запись справочника адресов;
  * точка без ссылки (введена вручную) ссылку получает по нормализованному
    адресу, а если записи нет — остаётся без ссылки (дублей не появляется);
  * обновление списка точек и перенос строк мышью ссылки не теряют.

Данные синтетические, ПДн нет. Qt — в offscreen-режиме.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

pytest.importorskip("PyQt5")

from PyQt5.QtWidgets import QApplication  # noqa: E402

from ui.tabs.vehicles_tab import VehiclesTab  # noqa: E402
from ui.widgets.columns import (  # noqa: E402
    FIELD_LOADING, FIELD_LOADING_ADDRESS, FIELD_LOADING_ADDRESS_ID,
    FIELD_MASS, FIELD_UNLOADING, FIELD_UNLOADING_ADDRESS,
    FIELD_UNLOADING_ADDRESS_ID, FIELD_VIN,
)

VIN_1 = "EC3TEUMB0T0002608"
VIN_2 = "EC3TEUMB0T0002609"

#: Точки так, как их отдаёт contract_tab.get_loadings(): запись справочника
#: адресов + отображаемый адрес.
LOADINGS = [
    {
        "name": "ООО «Салон Север»",
        "address": "183052, г. Мурманск, пр. Кольский, д. 53",
        "address_id": 11,
        "date": "2026-09-24",
        "time_window": "09:00-18:00",
    },
    {
        "name": "ООО «Салон Юг»",
        "address": "г. Мурманск, ул. Портовая, д. 7",
        "address_id": 12,
        "date": "2026-09-24",
        "time_window": "10:00-12:00",
    },
]

#: Выгрузки: у второй записи ссылки нет — точка введена вручную.
UNLOADINGS = [
    {
        "name": "ООО «Салон Кавказ»",
        "address": "г. Пятигорск, Бештаугорское шоссе 17",
        "address_id": 22,
        "date": "2026-09-27",
        "time_window": "",
    },
    {
        "name": "",
        "address": "г. Пятигорск, Бештаугорское шоссе 17",
        "date": "2026-09-27",
        "time_window": "",
    },
]


@pytest.fixture(scope="module")
def qt_app():
    """Одно приложение Qt на модуль (offscreen)."""
    return QApplication.instance() or QApplication([])


@pytest.fixture
def tab(qt_app) -> VehiclesTab:
    """Вкладка с одним заполненным списком точек."""
    tab = VehiclesTab()
    tab.update_loadings_list(LOADINGS)
    tab.update_unloadings_list(UNLOADINGS)
    return tab


def _select_point(tab: VehiclesTab, row: int, field: str, point_number: int) -> None:
    """Выбирает в строке точку с номером `point_number` (1 — первая точка)."""
    column = tab.COL_LOADING if field == FIELD_LOADING else tab.COL_UNLOADING
    combo = tab.table.cellWidget(row, column)
    combo.setCurrentIndex(point_number)


# ─────────────────────────────────────────────────────────────
# Масса — поле строки
# ─────────────────────────────────────────────────────────────

def test_mass_column_is_visible_and_known(tab):
    """Колонка «Масса» есть в шапке и в карте полей строки."""
    from ui.widgets.table_helpers import visible_column_keys

    headers = [
        tab.table.horizontalHeaderItem(index).text()
        for index in range(tab.table.columnCount())
        if not tab.table.isColumnHidden(index)
    ]

    assert "Масса" in headers
    assert tab.COLUMN_INDEX[FIELD_MASS] == tab.COL_MASS
    assert FIELD_MASS in visible_column_keys(tab.table)


def test_mass_is_empty_by_default(tab):
    """Масса не подставляется: у новой строки пустая ячейка, а не «0»."""
    tab._on_add_vehicle()

    assert tab._cell_text(0, FIELD_MASS) == ""
    assert tab.get_data() == []


def test_mass_round_trip(tab):
    """Масса заполняется из данных и возвращается в данных."""
    tab.fill_data([{FIELD_VIN: VIN_1, FIELD_MASS: "1500"}])

    assert tab.get_data()[0][FIELD_MASS] == "1500"


def test_mass_typed_into_cell_is_read(tab):
    """Масса, введённая в ячейку, попадает в данные (как её вводит оператор)."""
    tab._on_add_vehicle()
    tab.table.item(0, tab.COL_MASS).setText("1 500")

    assert tab.get_data()[0][FIELD_MASS] == "1 500"


def test_mass_only_row_is_data(tab):
    """Строка с одной массой — заполненная: раньше такие терялись молча."""
    tab._on_add_vehicle()
    tab.set_field(0, FIELD_MASS, "1500")

    assert len(tab.get_data()) == 1
    assert tab.get_data()[0][FIELD_MASS] == "1500"


# ─────────────────────────────────────────────────────────────
# Точки маршрута: адрес и ссылка на запись справочника
# ─────────────────────────────────────────────────────────────

def test_loading_point_gives_address_and_reference(tab):
    """Выбранная погрузка отдаёт номер пункта, адрес и id записи справочника."""
    tab.fill_data([{FIELD_VIN: VIN_1}])
    _select_point(tab, 0, FIELD_LOADING, 2)

    vehicle = tab.get_data()[0]

    assert vehicle[FIELD_LOADING] == 2
    assert vehicle[FIELD_LOADING_ADDRESS] == "г. Мурманск, ул. Портовая, д. 7"
    assert vehicle[FIELD_LOADING_ADDRESS_ID] == 12
    assert isinstance(vehicle[FIELD_LOADING_ADDRESS_ID], int)


def test_unloading_point_without_reference_found_by_address(tab):
    """
    Точка без ссылки получает её по адресу — без дубля в справочнике.

    Вторая выгрузка введена вручную (id нет), но адрес у неё тот же, что у
    записи справочника: зеркало должно перенести ссылку на существующую
    запись, а не считать точку чужой.
    """
    tab.fill_data([{FIELD_VIN: VIN_1}])
    _select_point(tab, 0, FIELD_UNLOADING, 2)

    vehicle = tab.get_data()[0]

    assert vehicle[FIELD_UNLOADING_ADDRESS] == "г. Пятигорск, Бештаугорское шоссе 17"
    assert vehicle[FIELD_UNLOADING_ADDRESS_ID] == 22


def test_no_point_selected_has_no_address(tab):
    """Не выбрана точка — ни адреса, ни ссылки (номер пункта 0)."""
    tab.fill_data([{FIELD_VIN: VIN_1}])

    vehicle = tab.get_data()[0]

    assert vehicle[FIELD_LOADING] == 0
    assert vehicle[FIELD_LOADING_ADDRESS] == ""
    assert vehicle[FIELD_LOADING_ADDRESS_ID] == ""


def test_manual_point_has_address_but_no_reference(tab):
    """Точка, которой нет в справочнике, переносится адресом без ссылки."""
    tab.update_loadings_list([
        {"name": "", "address": "г. Тверь, ул. Мира, д. 1", "date": "",
         "time_window": ""},
    ])
    tab.fill_data([{FIELD_VIN: VIN_1}])
    _select_point(tab, 0, FIELD_LOADING, 1)

    vehicle = tab.get_data()[0]

    assert vehicle[FIELD_LOADING_ADDRESS] == "г. Тверь, ул. Мира, д. 1"
    assert vehicle[FIELD_LOADING_ADDRESS_ID] == ""


def test_refreshing_points_keeps_selected_reference(tab):
    """Добавили погрузку — выбор и ссылка прежней точки не потерялись."""
    tab.fill_data([{FIELD_VIN: VIN_1}])
    _select_point(tab, 0, FIELD_LOADING, 1)

    tab.update_loadings_list(LOADINGS + [{
        "name": "", "address": "г. Тверь, ул. Мира, д. 1",
        "address_id": 13, "date": "", "time_window": "",
    }])

    vehicle = tab.get_data()[0]

    assert vehicle[FIELD_LOADING] == 1
    assert vehicle[FIELD_LOADING_ADDRESS_ID] == 11


def test_row_reorder_keeps_point_references(tab):
    """Строку перенесли мышью — адрес и ссылка переехали вместе с машиной."""
    tab.fill_data([{FIELD_VIN: VIN_1}, {FIELD_VIN: VIN_2}])
    _select_point(tab, 0, FIELD_LOADING, 1)
    _select_point(tab, 1, FIELD_LOADING, 2)

    assert tab.table.move_row(0, 1) is True

    vehicles = tab.get_data()

    assert [vehicle[FIELD_VIN] for vehicle in vehicles] == [VIN_2, VIN_1]
    assert vehicles[0][FIELD_LOADING_ADDRESS_ID] == 12
    assert vehicles[1][FIELD_LOADING_ADDRESS_ID] == 11


# ─────────────────────────────────────────────────────────────
# Подписи точек в ячейках: короткие, полный адрес — в подсказке
# ─────────────────────────────────────────────────────────────

def test_point_labels_are_short(tab):
    """
    В ячейке — «Погрузка 1 — Салон Север», а не весь адрес.

    Раньше подпись содержала адрес целиком: колонка занимала пол-экрана,
    адрес резался посреди слова, и выбрать точку списком было неудобно.
    """
    tab._on_add_vehicle()
    loading = tab.table.cellWidget(0, tab.COL_LOADING)
    unloading = tab.table.cellWidget(0, tab.COL_UNLOADING)

    assert loading.itemText(1) == "Погрузка 1 — Салон Север"
    assert loading.itemText(2) == "Погрузка 2 — Салон Юг"
    assert unloading.itemText(1) == "Выгрузка 1 — Салон Кавказ"
    # У второй выгрузки наименования нет — берётся город из адреса.
    assert unloading.itemText(2) == "Выгрузка 2 — Пятигорск"


def test_point_item_tooltip_keeps_full_address(tab):
    """Полный адрес точки никуда не делся — он в подсказке пункта списка."""
    from PyQt5.QtCore import Qt

    tab._on_add_vehicle()
    combo = tab.table.cellWidget(0, tab.COL_LOADING)

    assert combo.itemData(1, Qt.ToolTipRole) == LOADINGS[0]["address"]
    assert combo.itemData(2, Qt.ToolTipRole) == LOADINGS[1]["address"]


def test_selected_point_keeps_address_and_link(tab):
    """Короткая подпись не ломает данные: адрес и ссылка на справочник на месте."""
    tab.fill_data([{FIELD_VIN: VIN_1}])
    _select_point(tab, 0, FIELD_LOADING, 1)

    vehicle = tab.get_data()[0]
    assert vehicle[FIELD_LOADING_ADDRESS] == LOADINGS[0]["address"]
    assert vehicle[FIELD_LOADING_ADDRESS_ID] == LOADINGS[0]["address_id"]


# ─────────────────────────────────────────────────────────────
# Привязка машины к точке переживает перестановку списка точек
# ─────────────────────────────────────────────────────────────

#: Две РАЗНЫЕ выгрузки: по ним видно, к какой точке привязана машина.
DISTINCT_UNLOADINGS = [
    {
        "name": "ООО «Юг»",
        "address": "г. Краснодар, ул. Ростовское шоссе, д. 33",
        "address_id": 31,
        "date": "",
        "time_window": "",
    },
    {
        "name": "ООО «Кавказ»",
        "address": "357203, Ставропольский край, г. Минеральные Воды, "
                   "ул. Автомобильная, д. 25",
        "address_id": 32,
        "date": "",
        "time_window": "",
    },
]


def test_reordering_points_keeps_vehicle_bindings(qt_app):
    """
    Точки переставили — машины привязаны к тем же адресам, а номера пунктов
    обновились вместе с порядком.

    Раньше выбор восстанавливался по подписи «Выгрузка 1 — …»: после
    перестановки ни одна подпись не находилась, и все машины молча
    сбрасывались на «— (все)» — в договоре появлялся блок «Машины без
    привязки к конкретной выгрузке».
    """
    tab = VehiclesTab()
    tab.update_loadings_list(LOADINGS)
    tab.update_unloadings_list(DISTINCT_UNLOADINGS)
    tab.fill_data([
        {FIELD_VIN: VIN_1, FIELD_UNLOADING: 1},
        {FIELD_VIN: VIN_2, FIELD_UNLOADING: 2},
    ])

    tab.update_unloadings_list([
        DISTINCT_UNLOADINGS[1],
        DISTINCT_UNLOADINGS[0],
    ])

    first, second = tab.get_data()
    assert first[FIELD_UNLOADING] == 2
    assert first[FIELD_UNLOADING_ADDRESS] == DISTINCT_UNLOADINGS[0]["address"]
    assert first[FIELD_UNLOADING_ADDRESS_ID] == 31
    assert second[FIELD_UNLOADING] == 1
    assert second[FIELD_UNLOADING_ADDRESS] == DISTINCT_UNLOADINGS[1]["address"]
    assert second[FIELD_UNLOADING_ADDRESS_ID] == 32


def test_renamed_point_keeps_vehicle_binding(qt_app):
    """Сменилось наименование точки — привязка к её адресу сохраняется."""
    tab = VehiclesTab()
    tab.update_unloadings_list(DISTINCT_UNLOADINGS[:1])
    tab.fill_data([{FIELD_VIN: VIN_1, FIELD_UNLOADING: 1}])

    renamed = dict(DISTINCT_UNLOADINGS[0], name="ООО «Новое имя»")
    tab.update_unloadings_list([renamed])

    vehicle = tab.get_data()[0]
    assert vehicle[FIELD_UNLOADING] == 1
    assert vehicle[FIELD_UNLOADING_ADDRESS] == DISTINCT_UNLOADINGS[0]["address"]
    assert vehicle[FIELD_UNLOADING_ADDRESS_ID] == 31


def test_removed_point_clears_binding_instead_of_switching_address(qt_app):
    """Точку удалили — выбор сбрасывается, а не переезжает на чужой адрес."""
    tab = VehiclesTab()
    tab.update_unloadings_list(DISTINCT_UNLOADINGS)
    tab.fill_data([{FIELD_VIN: VIN_1, FIELD_UNLOADING: 1}])

    tab.update_unloadings_list([DISTINCT_UNLOADINGS[1]])

    vehicle = tab.get_data()[0]
    assert vehicle[FIELD_UNLOADING] == 0
    assert vehicle[FIELD_UNLOADING_ADDRESS] == ""
