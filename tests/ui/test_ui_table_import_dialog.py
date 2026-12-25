#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Окно импорта таблицы Excel (ui/table_import_dialog.py).

Проверяется путь оператора: выбрать файл → увидеть, что импорт понял →
при необходимости поправить колонки → перенести в форму. База — изолированная
(фикстура `isolated_db`), файл — синтетический: настоящие таблицы заказчика
в репозиторий не попадают (там ФИО водителей).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt5.QtWidgets import QMessageBox

from services.table_import.columns import (
    ROLE_LOADING,
    ROLE_LOADING_NAME,
    ROLE_UNLOADING,
    ROLE_UNLOADING_NAME,
    ROLE_VIN,
    layout_signature,
    profile_columns,
)
from services.table_import.layout_store import (
    LAYOUT_VERSION,
    find_layout,
    load_layouts,
    remember_layout,
)
from services.table_import.reader import read_xlsx
from ui.table_import_dialog import COL_VIN, COL_WARN, TableImportDialog

CHEKHOV_ADDRESS = ("Московская область, г Чехов, д Люторецкое, "
                   "тер. Промзона Люторецкое, влд. 4, стр. 1")
KAZAN_ADDRESS = "Республика Татарстан, г. Казань, ул. Пробная, д. 20"
VIN_1 = "LMGJF3S8XT1001446"
VIN_2 = "LMGJU3G85T1067580"


class FakeVehiclesTab:
    def __init__(self, vehicles=None):
        self._vehicles = list(vehicles or [])

    def get_data(self):
        return list(self._vehicles)

    def fill_data(self, rows, append=False, imported=False):
        if append:
            self._vehicles.extend(rows)
        else:
            self._vehicles = list(rows)


class FakeContractTab:
    def __init__(self, loadings=None, unloadings=None, route=""):
        self._loadings = list(loadings or [])
        self._unloadings = list(unloadings or [])
        self._route = route
        self.filled = None
        self.loadings_changed = _Signal()
        self.unloadings_changed = _Signal()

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


class _Signal:
    def __init__(self):
        self.emitted = 0

    def emit(self):
        self.emitted += 1


class FakeWindow:
    def __init__(self, vehicles=None, loadings=None, unloadings=None,
                 route=""):
        self.vehicles_tab = FakeVehiclesTab(vehicles)
        self.contract_tab = FakeContractTab(loadings, unloadings, route)


@pytest.fixture
def address_book(isolated_db):
    """Справочник: склад Чехов (погрузка) и салон в Казани (выгрузка)."""
    isolated_db.save_address("loading", CHEKHOV_ADDRESS)
    isolated_db.save_address("unloading", KAZAN_ADDRESS,
                             salon_name='ООО "ТЕРРА АВТО"',
                             salon_city="Казань")
    return isolated_db


@pytest.fixture
def quiet_messages(monkeypatch):
    """Модальные окна в offscreen блокируют прогон — подменяем на запись."""
    shown: list = []
    monkeypatch.setattr(QMessageBox, "information",
                        staticmethod(lambda *a, **k: shown.append(a)))
    monkeypatch.setattr(QMessageBox, "warning",
                        staticmethod(lambda *a, **k: shown.append(a)))
    monkeypatch.setattr(QMessageBox, "critical",
                        staticmethod(lambda *a, **k: shown.append(a)))
    return shown


def make_file(path: Path) -> Path:
    """Файл заказчика без шапки: дата, VIN, модель, комплектация, склад,
    салон, адрес, водитель, тягач, номер, дата."""
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["30.11.2026", VIN_1, "S9", "SX Premium",
                  "Chekhov 1 Osnovnoy sklad (avto)", 'ООО "ТЕРРА АВТО"',
                  KAZAN_ADDRESS, "Иванов Иван Иванович", "volvo",
                  "04KG667ARJ", "02.12.2026"])
    sheet.append(["30.11.2026", VIN_2, "GS8IIFL", "GX Premium",
                  "Chekhov 1 Osnovnoy sklad (avto)", 'ООО "ТЕРРА АВТО"',
                  KAZAN_ADDRESS, "Иванов Иван Иванович", "volvo",
                  "04KG667ARJ", "02.12.2026"])
    workbook.save(str(path))
    workbook.close()
    return path


def dialog_for(qt_app, window=None, storage=None) -> TableImportDialog:
    dialog = TableImportDialog(window or FakeWindow(), storage_path=storage)
    return dialog


# ── Предпросмотр ────────────────────────────────────────────────────────────

def test_dialog_starts_empty(qt_app):
    dialog = dialog_for(qt_app)
    assert dialog.table.rowCount() == 0
    assert dialog.transfer_button.isEnabled() is False
    assert dialog.summary_label.text() == ""
    dialog.deleteLater()


def test_load_file_shows_machines_and_route(qt_app, address_book, work_file):
    path = make_file(work_file("table.xlsx"))
    dialog = dialog_for(qt_app, storage=work_file("layouts.json"))
    assert dialog.load_file(path) is True

    assert dialog.table.rowCount() == 2
    assert dialog.table.item(0, COL_VIN).text() == VIN_1
    assert dialog.table.item(0, 2).text() == "S9 SX Premium"
    assert "Чехов" in dialog.table.item(0, 3).text()
    assert "ТЕРРА АВТО" in dialog.table.item(0, 4).text()
    assert dialog.route_edit.text() == "Чехов - Казань"
    assert "Машин: 2" in dialog.summary_label.text()
    assert dialog.transfer_button.isEnabled() is True
    dialog.deleteLater()


def test_roles_detected_for_file(qt_app, address_book, work_file):
    dialog = dialog_for(qt_app, storage=work_file("layouts.json"))
    dialog.load_file(make_file(work_file("table.xlsx")))
    roles = dialog._roles_from_map()
    assert roles[ROLE_VIN] == 1
    assert roles[ROLE_UNLOADING] == 6
    assert dialog.remember_check.isChecked() is True, \
        "новый файл — раскладку предлагается запомнить"
    dialog.deleteLater()


def test_column_map_shows_samples_next_to_number(qt_app, address_book, work_file):
    """В карте колонок рядом с номером видно значение — не надо искать «колонку 5»."""
    dialog = dialog_for(qt_app, storage=work_file("layouts.json"))
    dialog.load_file(make_file(work_file("table.xlsx")))

    assert dialog.columns_table.rowCount() >= 5
    samples = [dialog.columns_table.item(row, 1).text()
               for row in range(dialog.columns_table.rowCount())]
    assert any(VIN_1 in sample for sample in samples)
    assert any("Chekhov" in sample for sample in samples)
    # Смысл колонки с VIN — в её строке, а не в отдельном списке ролей.
    assert dialog._map_combos[1].currentData() == ROLE_VIN
    dialog.deleteLater()


def test_swap_button_flips_direction(qt_app, address_book, work_file):
    """Склад — погрузка, салон — выгрузка: одно нажатие меняет направление."""
    dialog = dialog_for(qt_app, storage=work_file("layouts.json"))
    dialog.load_file(make_file(work_file("table.xlsx")))
    assert dialog.route_edit.text() == "Чехов - Казань"

    dialog.swap_button.click()

    roles = dialog._roles_from_map()
    assert roles[ROLE_LOADING] == 6, "салон стал погрузкой"
    assert roles[ROLE_UNLOADING] == 4, "склад стал выгрузкой"
    assert dialog.route_edit.text() == "Казань - Чехов"
    assert "Погрузка: ООО" in dialog.points_label.text()
    dialog.deleteLater()


def test_swap_checks_remember(qt_app, address_book, work_file):
    """После ручной правки раскладка запоминается сама."""
    dialog = dialog_for(qt_app, storage=work_file("layouts.json"))
    dialog.load_file(make_file(work_file("table.xlsx")))
    dialog.remember_check.setChecked(False)

    dialog.swap_button.click()
    assert dialog.remember_check.isChecked() is True
    dialog.deleteLater()


def test_broken_file_is_reported_not_crash(qt_app, quiet_messages, work_file):
    path = work_file("broken.xlsx")
    path.write_text("не excel", encoding="utf-8")
    dialog = dialog_for(qt_app, storage=work_file("layouts.json"))
    assert dialog.load_file(path) is False
    assert quiet_messages, "оператор видит сообщение об ошибке"
    assert dialog.transfer_button.isEnabled() is False
    dialog.deleteLater()


def test_file_without_vin_disables_transfer(qt_app, address_book,
                                            work_file, monkeypatch):
    from openpyxl import Workbook

    path = work_file("no_vin.xlsx")
    workbook = Workbook()
    workbook.active.append(["просто", "текст", "без", "винов"])
    workbook.save(str(path))
    workbook.close()

    dialog = dialog_for(qt_app, storage=work_file("layouts.json"))
    assert dialog.load_file(path) is True
    assert dialog.transfer_button.isEnabled() is False
    assert "VIN" in dialog.problems_label.text()
    dialog.deleteLater()


# ── Правка колонок (часть «В») ──────────────────────────────────────────────

def test_manual_role_change_rebuilds_plan(qt_app, address_book, work_file):
    """Оператор снял VIN у колонки — план пересобран и перенос заблокирован."""
    dialog = dialog_for(qt_app, storage=work_file("layouts.json"))
    dialog.load_file(make_file(work_file("table.xlsx")))
    assert dialog.table.rowCount() == 2

    # Колонке 2 (VIN) сказали «пропустить» — машин в плане быть не может.
    combo = dialog._map_combos[1]
    combo.setCurrentIndex(combo.findData(""))

    assert dialog._plan is not None
    assert dialog._plan.is_empty
    assert dialog.table.rowCount() == 0
    assert dialog.transfer_button.isEnabled() is False
    assert "VIN" in dialog.problems_label.text()
    dialog.deleteLater()


def test_duplicate_roles_are_reported(qt_app, address_book, work_file):
    dialog = dialog_for(qt_app, storage=work_file("layouts.json"))
    dialog.load_file(make_file(work_file("table.xlsx")))

    # Колонке выгрузки (7) назначили VIN — а он уже у колонки 2.
    combo = dialog._map_combos[6]
    combo.setCurrentIndex(combo.findData(ROLE_VIN))
    assert dialog._plan is None
    assert "двух колонок" in dialog.problems_label.text()
    assert "VIN-код" in dialog.problems_label.text()
    dialog.deleteLater()


# ── Перенос в форму ─────────────────────────────────────────────────────────

def test_transfer_fills_window_and_remembers_layout(qt_app, address_book,
                                                    work_file, quiet_messages):
    window = FakeWindow()
    storage = work_file("layouts.json")
    dialog = dialog_for(qt_app, window=window, storage=storage)
    path = make_file(work_file("table.xlsx"))
    dialog.load_file(path)
    dialog.remember_check.setChecked(True)

    dialog._on_transfer()

    assert len(window.vehicles_tab.get_data()) == 2
    assert window.contract_tab.filled is not None
    assert window.contract_tab.filled["route"] == "Чехов - Казань"
    assert quiet_messages, "оператор видит итог переноса"

    width = read_xlsx(path).width
    signature = dialog._signature
    saved = find_layout(signature, width, storage)
    assert saved is not None, "раскладка сохранена"
    assert saved["roles"] == dialog._roles_from_map()


def test_transfer_does_not_remember_when_unchecked(qt_app, address_book,
                                                   work_file, quiet_messages):
    window = FakeWindow()
    storage = work_file("layouts.json")
    dialog = dialog_for(qt_app, window=window, storage=storage)
    dialog.load_file(make_file(work_file("table.xlsx")))
    dialog.remember_check.setChecked(False)

    dialog._on_transfer()
    assert load_layouts(storage) == {}
    assert len(window.vehicles_tab.get_data()) == 2


def test_saved_layout_is_used_on_next_file(qt_app, address_book, work_file,
                                           quiet_messages):
    storage = work_file("layouts.json")
    first = dialog_for(qt_app, storage=storage)
    first.load_file(make_file(work_file("one.xlsx")))
    first.remember_check.setChecked(True)
    first._on_transfer()
    first.deleteLater()

    second = dialog_for(qt_app, storage=storage)
    second.load_file(make_file(work_file("two.xlsx")))
    assert second._plan is not None
    assert second._plan.layout_known is True
    assert "сохранённая раскладка" in second.summary_label.text()
    second.deleteLater()


def test_transfer_asks_when_form_is_filled(qt_app, address_book, work_file,
                                           quiet_messages, monkeypatch):
    window = FakeWindow(vehicles=[{"vin": "СТАРЫЙ-ВИН"}])
    dialog = dialog_for(qt_app, window=window, storage=work_file("layouts.json"))
    dialog.load_file(make_file(work_file("table.xlsx")))

    asked: list = []
    monkeypatch.setattr(dialog, "_ask_mode",
                        _answer(asked, "append"))
    dialog._on_transfer()

    assert asked, "у заполненной формы спросили режим"
    assert len(window.vehicles_tab.get_data()) == 3, "машины добавлены"


def test_transfer_cancel_keeps_form(qt_app, address_book, work_file,
                                    quiet_messages, monkeypatch):
    window = FakeWindow(vehicles=[{"vin": "СТАРЫЙ-ВИН"}])
    dialog = dialog_for(qt_app, window=window, storage=work_file("layouts.json"))
    dialog.load_file(make_file(work_file("table.xlsx")))
    monkeypatch.setattr(dialog, "_ask_mode", _answer([], "cancel"))

    dialog._on_transfer()
    assert len(window.vehicles_tab.get_data()) == 1
    assert not quiet_messages, "переноса не было — и итога нет"


def _answer(asked: list, mode: str):
    """Подмена `_ask_mode`: запоминает вызов и отдаёт выбранный режим."""
    def ask() -> str:
        asked.append(mode)
        return mode
    return ask


# ── Новые салоны в справочнике адресов ──────────────────────────────────────

NEW_ADDRESS = "Тестовая область, г Тестоград, ул. Новая, д. 5"
NEW_SALON_NAME = 'ООО "Новый Салон"'


def make_file_with_new_salon(path: Path) -> Path:
    """Файл, где адрес выгрузки отсутствует в справочнике."""
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["30.11.2026", VIN_1, "S9", "SX Premium",
                  "Chekhov 1 Osnovnoy sklad (avto)", NEW_SALON_NAME,
                  NEW_ADDRESS, "Иванов Иван Иванович", "volvo",
                  "04KG667ARJ", "02.12.2026"])
    workbook.save(str(path))
    workbook.close()
    return path


def _new_salon_rows(address_book):
    from db.crud.addresses import get_addresses

    return [
        row for row in get_addresses("unloading", limit=5000)
        if row.get("address") == NEW_ADDRESS
    ]


def test_salon_checkbox_is_checked_by_default(qt_app):
    dialog = dialog_for(qt_app)
    assert dialog.salon_check.isChecked() is True
    assert "справочник" in dialog.salon_check.text().lower()
    dialog.deleteLater()


def test_transfer_adds_new_salon_to_address_book(qt_app, address_book,
                                                 work_file, quiet_messages,
                                                 monkeypatch):
    """Новая точка выгрузки заводится в справочнике с именем из файла."""
    from services.table_import import salons as salons_module

    # Сеть не нужна: без клиента запись создаётся с адресом и названием.
    monkeypatch.setattr(salons_module, "_default_client", lambda: None)
    dialog = dialog_for(qt_app, storage=work_file("layouts.json"))
    dialog.load_file(make_file_with_new_salon(work_file("new.xlsx")))

    dialog._on_transfer()

    rows = _new_salon_rows(address_book)
    assert len(rows) == 1, "новая точка выгрузки добавлена в справочник"
    assert rows[0]["salon_name"] == NEW_SALON_NAME
    summary = str(quiet_messages[-1][2]) if quiet_messages else ""
    assert "справочник адресов" in summary.lower()


def test_unchecked_salon_box_keeps_address_book_untouched(qt_app, address_book,
                                                          work_file,
                                                          quiet_messages,
                                                          monkeypatch):
    from services.table_import import salons as salons_module

    monkeypatch.setattr(salons_module, "_default_client", lambda: None)
    dialog = dialog_for(qt_app, storage=work_file("layouts.json"))
    dialog.load_file(make_file_with_new_salon(work_file("new.xlsx")))
    dialog.salon_check.setChecked(False)

    dialog._on_transfer()

    assert _new_salon_rows(address_book) == []
    assert any("В базу ничего не записано" in str(item[2])
               for item in quiet_messages)


# ── Устаревшая сохранённая раскладка ───────────────────────────────────────

def _make_stale_layout(path: Path, storage: Path) -> tuple:
    """
    Файл + «старая» сохранённая раскладка без версии и с ошибочными ролями.

    Как в рабочей базе до ETRN-49: погрузкой сохранено юрлицо (колонка 6),
    выгрузкой — адрес. Подпись файла при этом та же, поэтому раньше такая
    раскладка применялась снова и ошибка повторялась.
    """
    sheet = read_xlsx(path)
    signature = layout_signature(profile_columns(sheet))
    remember_layout(
        signature, sheet.width,
        {ROLE_VIN: 1, ROLE_LOADING: 5, ROLE_UNLOADING: 6},
        path=storage,
    )
    data = json.loads(storage.read_text(encoding="utf-8"))
    for value in data["layouts"].values():
        value.pop("version", None)
    storage.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return sheet, signature


def test_stale_saved_layout_is_recomputed(qt_app, address_book, work_file):
    path = make_file(work_file("table.xlsx"))
    storage = work_file("layouts.json")
    sheet, _signature = _make_stale_layout(path, storage)

    dialog = dialog_for(qt_app, storage=storage)
    assert dialog.load_file(path) is True

    assert "устарела" in dialog.file_label.text()
    assert dialog._map_combos[4].currentData() == ROLE_LOADING
    assert dialog._map_combos[6].currentData() == ROLE_UNLOADING
    dialog.deleteLater()


def test_recomputed_layout_is_saved_with_rules_version(
    qt_app, address_book, work_file, quiet_messages, monkeypatch
):
    from services.table_import import salons as salons_module

    monkeypatch.setattr(salons_module, "_default_client", lambda: None)
    path = make_file(work_file("table.xlsx"))
    storage = work_file("layouts.json")
    _sheet, signature = _make_stale_layout(path, storage)

    dialog = dialog_for(qt_app, storage=storage)
    dialog.load_file(path)
    dialog._on_transfer()

    saved = load_layouts(storage)[signature]
    assert saved["version"] == LAYOUT_VERSION, "пересчитанная раскладка помечена"


# ── Подсказка раскладки через ИИ ───────────────────────────────────────────

def _make_three_address_file(path: Path) -> Path:
    """Спорная раскладка: три адресные колонки (для правил это много)."""
    from openpyxl import Workbook

    third = "197730, Город Санкт-Петербург, п Белоостров, ш Новое, Дом 49"
    workbook = Workbook()
    sheet = workbook.active
    for vin in (VIN_1, VIN_2):
        sheet.append(["07.12.2026", vin, "S9", "SX Premium",
                      CHEKHOV_ADDRESS, KAZAN_ADDRESS, third])
    workbook.save(str(path))
    workbook.close()
    return path


def test_ambiguous_layout_asks_ai_and_shows_hint(qt_app, address_book, work_file,
                                                 monkeypatch):
    from services.table_import.layout_ai import AiLayout
    from ui import table_import_dialog as dialog_module

    called: list = []

    def fake_suggest(sheet, client=None, limit=4):
        called.append(sheet.width)
        return AiLayout(roles={ROLE_LOADING: 4, ROLE_UNLOADING: 5},
                        note="раскладка подсказана ИИ — проверьте колонки")

    monkeypatch.setattr(dialog_module, "suggest_roles", fake_suggest)
    dialog = dialog_for(qt_app, storage=work_file("layouts.json"))
    dialog.load_file(_make_three_address_file(work_file("amb.xlsx")))

    assert called, "спорная раскладка ушла в ИИ"
    assert "подсказана ИИ" in dialog.file_label.text()
    assert dialog._map_combos[4].currentData() == ROLE_LOADING
    dialog.deleteLater()


def test_clear_layout_does_not_ask_ai(qt_app, address_book, work_file,
                                      monkeypatch):
    from ui import table_import_dialog as dialog_module

    called: list = []
    monkeypatch.setattr(
        dialog_module, "suggest_roles",
        lambda sheet, client=None, limit=4: called.append(True),
    )
    dialog = dialog_for(qt_app, storage=work_file("layouts.json"))
    dialog.load_file(make_file(work_file("table.xlsx")))

    assert called == [], "понятную раскладку ИИ не спрашиваем"
    assert "подсказана ИИ" not in dialog.file_label.text()
    dialog.deleteLater()


def test_bad_version2_layout_is_still_recomputed(qt_app, address_book, work_file):
    """
    Раскладка с версией 2, но без мест, тоже пересчитывается.

    Так выглядела сохранённая раскладка 08.12.2026: подсказка ИИ назвала
    адреса «наименованиями» и вытеснила погрузку/выгрузку — в таблице машин
    появлялся JMR-A203 в погрузке.
    """
    path = _make_three_address_file(work_file("amb.xlsx"))
    sheet = read_xlsx(path)
    signature = layout_signature(profile_columns(sheet))
    storage = work_file("layouts.json")
    remember_layout(
        signature, sheet.width,
        {ROLE_VIN: 1, ROLE_LOADING_NAME: 4, ROLE_UNLOADING_NAME: 5},
        path=storage,
    )

    dialog = dialog_for(qt_app, storage=storage)
    assert dialog.load_file(path) is True

    assert "устарела" in dialog.file_label.text()
    assert dialog._map_combos[4].currentData() == ROLE_LOADING
    assert dialog._map_combos[6].currentData() == ROLE_UNLOADING
    dialog.deleteLater()


# ── Форма с шапкой: «Пункт погрузки» / «Пункт разгрузки» ────────────────────

HEADER_FORM_HEADER = (
    "Номер Лота", "VIN", "Марка", "Модель", "Город погрузки",
    "Пункт погрузки", "Город доставки", "Пункт разгрузки", "Дилер",
    "Прописка", "Планируемая дата погрузки",
)
DRIVER_REGISTRATION = ("Тюменская область, Тюменский район, с. Червишево, "
                       "ул. Строителей, д. 5, кв. 24")
KALUGA_LOADING = ("Калуга, Калужская область, с. Росва, "
                  "индустриальный парк Росва")


def make_header_file(path: Path) -> Path:
    """
    Форма «ЗАЯВКА на перевозку автомобилей»: шапка в третьей строке,
    прописка водителя — адрес правее выгрузки, получатель — колонка «Дилер».
    """
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.append([None, "ЗАЯВКА на перевозку автомобилей"])
    sheet.append(["Дата заявки:", "23.12.2026"])
    sheet.append(list(HEADER_FORM_HEADER))
    sheet.append(["СЛ1", VIN_1, "Haval", "H3", "Новомосковск",
                  CHEKHOV_ADDRESS, "Сургут", KAZAN_ADDRESS,
                  'ООО "ТЕРРА АВТО"', DRIVER_REGISTRATION, "25.12.2026"])
    sheet.append(["СЛ1", VIN_2, "Haval", "M6", "Калуга",
                  KALUGA_LOADING, "Сургут", KAZAN_ADDRESS,
                  'ООО "ТЕРРА АВТО"', DRIVER_REGISTRATION, "26.12.2026"])
    sheet.append([None, None, "Заказчик"])
    workbook.save(str(path))
    workbook.close()
    return path


def test_header_form_roles_come_from_labels(qt_app, address_book, work_file,
                                            monkeypatch):
    """Шапка задаёт погрузку/выгрузку; прописка роль не получает."""
    from ui import table_import_dialog as dialog_module

    called: list = []
    monkeypatch.setattr(
        dialog_module, "suggest_roles",
        lambda *args, **kwargs: called.append(True),
    )
    path = make_header_file(work_file("header.xlsx"))
    dialog = dialog_for(qt_app, storage=work_file("layouts.json"))

    assert dialog.load_file(path) is True

    assert dialog._header_row == 2
    assert dialog._map_combos[5].currentData() == ROLE_LOADING
    assert dialog._map_combos[7].currentData() == ROLE_UNLOADING
    assert dialog._map_combos[8].currentData() == ROLE_UNLOADING_NAME
    assert dialog._map_combos[9].currentData() == "", (
        "прописка водителя не должна быть местом маршрута"
    )
    assert "по шапке" in dialog.summary_label.text()
    assert called == [], "с шапкой ИИ не спрашиваем"
    plan = dialog._plan
    assert [point.raw for point in plan.loadings] == [
        CHEKHOV_ADDRESS, KALUGA_LOADING
    ]
    assert [point.raw for point in plan.unloadings] == [KAZAN_ADDRESS]
    assert plan.route == "Новомосковск, Калуга - Сургут"
    assert [vehicle.loading_index for vehicle in plan.vehicles] == [1, 2]
    assert [vehicle.unloading_index for vehicle in plan.vehicles] == [1, 1]
    assert plan.loading_date == "25.12.2026"
    dialog.deleteLater()


def test_old_saved_header_layout_with_registration_as_unloading_is_recomputed(
    qt_app, address_book, work_file
):
    """
    Сохранённая до правил с шапкой раскладка (выгрузка — «Прописка»)
    расходится с подписями — роли пересчитываются по шапке.
    """
    path = make_header_file(work_file("header.xlsx"))
    sheet = read_xlsx(path)
    signature = layout_signature(profile_columns(sheet))
    storage = work_file("layouts.json")
    remember_layout(
        signature, sheet.width,
        {ROLE_VIN: 1, ROLE_LOADING: 5, ROLE_UNLOADING: 9},
        title="Житнево-Новомосковск", path=storage,
    )
    data = json.loads(storage.read_text(encoding="utf-8"))
    for value in data["layouts"].values():
        value["version"] = 2
    storage.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    dialog = dialog_for(qt_app, storage=storage)

    assert dialog.load_file(path) is True
    assert "устарела" in dialog.file_label.text()
    assert dialog._map_combos[5].currentData() == ROLE_LOADING
    assert dialog._map_combos[7].currentData() == ROLE_UNLOADING
    assert dialog._map_combos[9].currentData() == ""
    dialog.deleteLater()
