#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Перенос плана импорта в форму (ui/table_import_apply.py).

Проверяется то, чего не видно в диалоге: порядок вызовов (сначала точки, потом
машины), номера точек при добавлении к заполненной форме, слияние маршрута и
поведение, когда вкладки нет.

Вкладки подменены «заглушками» с тем же контрактом: `get_loadings`,
`get_unloadings`, `get_data`, `fill_data` и два сигнала. Qt не нужен, но
`sip`-циклов здесь тоже нет — объекты обычные Python.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from services.table_import.plan import ImportPlan, PointRow, VehicleRow
from ui.table_import_apply import (
    MODE_APPEND,
    MODE_REPLACE,
    apply_import_plan,
    existing_vins,
    form_is_filled,
    report_lines,
)


class FakeSignal:
    """Сигнал вкладки: считает испускания."""

    def __init__(self) -> None:
        self.emitted = 0

    def emit(self) -> None:
        self.emitted += 1


class FakeContractTab:
    """Вкладка «Договор»: точки и маршрут."""

    def __init__(self, loadings=None, unloadings=None, route=""):
        self._loadings = list(loadings or [])
        self._unloadings = list(unloadings or [])
        self._route = route
        self.filled = None
        self.loadings_changed = FakeSignal()
        self.unloadings_changed = FakeSignal()

    def get_loadings(self):
        return list(self._loadings)

    def get_unloadings(self):
        return list(self._unloadings)

    def get_data(self):
        return {"route": self._route}

    def fill_data(self, data):
        self.filled = data
        self._loadings = list(data.get("loadings") or [])
        self._unloadings = list(data.get("unloadings") or [])
        self._route = str(data.get("route") or "")


class FakeVehiclesTab:
    """Вкладка «Перевозимые авто»: таблица машин."""

    def __init__(self, vehicles=None):
        self._vehicles = list(vehicles or [])
        self.calls = []

    def get_data(self):
        return list(self._vehicles)

    def fill_data(self, rows, append=False, imported=False):
        self.calls.append({"rows": list(rows), "append": append})
        if append:
            self._vehicles.extend(rows)
        else:
            self._vehicles = list(rows)


class FakeWindow:
    """Окно с двумя вкладками."""

    def __init__(self, contract=None, vehicles=None):
        self.contract_tab = contract if contract is not None else FakeContractTab()
        self.vehicles_tab = vehicles if vehicles is not None else FakeVehiclesTab()


def point(address: str, name: str = "", city: str = "") -> PointRow:
    return PointRow(raw=address, address=address, name=name, city=city,
                    how="адрес", score=1.0, record_id=1)


def plan_of(*vehicles) -> ImportPlan:
    """
    План с одной погрузкой и двумя выгрузками.

    Номера точек в машинах — 1 и 2, как их отдаёт `build_plan`.
    """
    return ImportPlan(
        source="Новая таблица.xlsx",
        loadings=(point("Склад, Чехов", city="Чехов"),),
        unloadings=(point("Салон, Казань", 'ООО "ТЕРРА"', "Казань"),
                    point("Салон, Пермь", 'ООО "ТЕРРА"', "Пермь")),
        vehicles=tuple(vehicles) or (
            VehicleRow(vin="LMGJF3S8XT1001446", brand_model="S9 SX Premium",
                       loading_index=1, unloading_index=1),
        ),
        route="Чехов - Казань",
    )


# ── Режим «заменить» ────────────────────────────────────────────────────────

def test_replace_fills_points_then_vehicles():
    window = FakeWindow()
    report = apply_import_plan(window, plan_of(), replace=True)

    assert report["mode"] == MODE_REPLACE
    assert report["vehicles"] == 1
    assert report["loadings"] == 1
    assert report["unloadings"] == 2
    assert report["route"] == "Чехов - Казань"

    filled = window.contract_tab.filled
    assert [item["address"] for item in filled["loadings"]] == ["Склад, Чехов"]
    assert filled["route"] == "Чехов - Казань"

    call = window.vehicles_tab.calls[-1]
    assert call["append"] is False
    assert call["rows"][0]["loading_index"] == 1
    assert call["rows"][0]["unloading_index"] == 1
    assert call["rows"][0]["brand_model"] == "S9 SX Premium"


def test_replace_emits_point_signals():
    """Окно обновляет списки точек у машин по этим сигналам."""
    window = FakeWindow()
    apply_import_plan(window, plan_of(), replace=True)
    assert window.contract_tab.loadings_changed.emitted == 1
    assert window.contract_tab.unloadings_changed.emitted == 1


def test_route_from_dialog_overrides_plan():
    """Оператор поправил маршрут в поле — в форму уходит его текст."""
    window = FakeWindow()
    report = apply_import_plan(window, plan_of(), replace=True,
                               route="Чехов - Казань, Пермь")
    assert report["route"] == "Чехов - Казань, Пермь"
    assert window.contract_tab.filled["route"] == "Чехов - Казань, Пермь"


# ── Режим «добавить» ────────────────────────────────────────────────────────

def test_append_keeps_existing_points_and_shifts_indexes():
    contract = FakeContractTab(
        loadings=[{"name": "", "address": "Старый склад", "date": "",
                   "time_window": ""}],
        unloadings=[{"name": "", "address": "Старый салон", "date": "",
                     "time_window": ""}],
        route="Москва - Ижевск",
    )
    window = FakeWindow(contract=contract)
    report = apply_import_plan(window, plan_of(), replace=False)

    assert report["mode"] == MODE_APPEND
    addresses = [item["address"] for item in contract.filled["loadings"]]
    assert addresses[0] == "Старый склад", "существующая точка остаётся первой"
    assert addresses[-1] == "Склад, Чехов"

    call = window.vehicles_tab.calls[-1]
    assert call["append"] is True
    assert call["rows"][0]["loading_index"] == 2, "сдвиг на старую погрузку"
    assert call["rows"][0]["unloading_index"] == 2, "сдвиг на старую выгрузку"

    assert contract.filled["route"] == "Москва, Чехов - Ижевск, Казань"


def test_append_keeps_existing_vehicles():
    vehicles = FakeVehiclesTab(vehicles=[{"vin": "СТАРЫЙ-ВИН"}])
    window = FakeWindow(vehicles=vehicles)
    apply_import_plan(window, plan_of(), replace=False)
    assert vehicles.get_data()[0]["vin"] == "СТАРЫЙ-ВИН"
    assert len(vehicles.get_data()) == 2


# ── Неполное окно и отчёт ───────────────────────────────────────────────────

def test_window_without_tabs_is_reported():
    class Empty:
        pass

    report = apply_import_plan(Empty(), plan_of())
    assert report["vehicles"] == 0
    assert report["problems"], "причина попадает в отчёт"


def test_window_without_contract_tab_still_fills_vehicles():
    class OnlyVehicles:
        def __init__(self):
            self.vehicles_tab = FakeVehiclesTab()

    window = OnlyVehicles()
    report = apply_import_plan(window, plan_of())
    assert report["vehicles"] == 1
    assert report["loadings"] == 0
    assert any("«Договор»" in problem for problem in report["problems"])
    # Номера точек без вкладки договора не выставляются — иначе они ссылались
    # бы на несуществующие пункты списка.
    assert window.vehicles_tab.calls[-1]["rows"][0]["loading_index"] == 0


def test_broken_tab_does_not_raise():
    class BrokenContract(FakeContractTab):
        def fill_data(self, data):
            raise RuntimeError("вкладка сломалась")

    window = FakeWindow(contract=BrokenContract())
    report = apply_import_plan(window, plan_of())
    assert report["vehicles"] == 1, "машины переносятся, несмотря на отказ вкладки"
    assert any("«Договор»" in problem for problem in report["problems"])


def test_empty_plan_is_reported():
    window = FakeWindow()
    report = apply_import_plan(window, ImportPlan(source="пусто.xlsx"))
    assert report["vehicles"] == 0
    assert any("ни одной машины" in problem for problem in report["problems"])


# ── Состояние формы ─────────────────────────────────────────────────────────

def test_form_is_filled_by_points():
    assert form_is_filled(FakeWindow()) is False
    filled = FakeContractTab(loadings=[{"address": "Склад"}])
    assert form_is_filled(FakeWindow(contract=filled)) is True


def test_form_is_filled_by_vehicles():
    vehicles = FakeVehiclesTab(vehicles=[{"vin": "LMGJF3S8XT1001446"}])
    assert form_is_filled(FakeWindow(vehicles=vehicles)) is True


def test_existing_vins_are_uppercased():
    vehicles = FakeVehiclesTab(vehicles=[{"vin": " lmgjf3s8xt1001446 "},
                                         {"vin": ""}])
    assert existing_vins(FakeWindow(vehicles=vehicles)) == ["LMGJF3S8XT1001446"]


def test_report_lines_mention_route_and_problems():
    report = {"vehicles": 2, "loadings": 1, "unloadings": 3,
              "route": "Чехов - Казань", "problems": ["одна", "две"]}
    lines = report_lines(report)
    text = "\n".join(lines)
    assert "Машин: 2" in text
    assert "Чехов - Казань" in text
    assert "одна" in text
