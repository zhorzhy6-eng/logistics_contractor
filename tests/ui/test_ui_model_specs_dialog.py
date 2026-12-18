#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Окно «Справочник моделей»: таблица, сохранение, импорт и экспорт CSV.

Проверяется то, ради чего окно существует: модели правятся целиком, а
CSV позволяет залить характеристики пачкой (например, собранные по ОТТС)
и выгрузить шаблон для заполнения.

База — временная (`isolated_db`), файлы — во `tmp_path`, данные
синтетические.
"""

import csv
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt5.QtWidgets import QApplication, QMessageBox  # noqa: E402


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def dialogs(monkeypatch):
    """Модальные окна не останавливают тест."""
    from ui import model_specs_dialog as module

    shown = {"information": [], "warning": []}
    monkeypatch.setattr(
        module.QMessageBox, "information",
        staticmethod(lambda *args, **kwargs: shown["information"].append(args)),
    )
    monkeypatch.setattr(
        module.QMessageBox, "warning",
        staticmethod(lambda *args, **kwargs: shown["warning"].append(args)),
    )
    return shown


@pytest.fixture
def window(isolated_db, qt_app):
    from ui.model_specs_dialog import ModelSpecsDialog

    dialog = ModelSpecsDialog()
    yield dialog
    dialog.deleteLater()


def test_window_starts_empty(window):
    assert window.table.rowCount() == 0


def test_add_and_save_row(window, dialogs):
    window._on_add()
    assert window.table.rowCount() == 1

    window.table.item(0, 1).setText("GS8IIFL GX Premium")
    window.table.item(0, 3).setText("1680")
    window.table.item(0, 4).setText("4.73")
    window._on_save()

    from services.etrn.model_specs import get_spec

    spec = get_spec("cargo", "GS8IIFL GX Premium")
    assert spec is not None
    assert spec["mass_kg"] == "1680"
    assert spec["length_m"] == "4.73"
    assert dialogs["information"]


def test_save_without_values_warns(window, dialogs):
    window._on_add()
    window.table.item(0, 1).setText("Пустая модель")

    window._on_save()

    assert dialogs["warning"], "сохранять нечего — предупреждение"


def test_import_csv(window, dialogs, monkeypatch, tmp_path):
    from ui import model_specs_dialog as module

    path = tmp_path / "specs.csv"
    with open(path, "w", encoding="utf-8-sig", errors="strict", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["kind", "model", "mass_kg", "length_m", "volume_m3"])
        writer.writerow(["cargo", "GS8", "1680", "4.73", ""])
        writer.writerow(["truck", "VOLVO FH", "", "", "99"])
    monkeypatch.setattr(
        module.QFileDialog, "getOpenFileName",
        staticmethod(lambda *args, **kwargs: (str(path), "CSV (*.csv)")),
    )

    window._on_import()

    from services.etrn.model_specs import get_spec

    assert get_spec("cargo", "GS8")["mass_kg"] == "1680"
    assert get_spec("truck", "VOLVO FH")["volume_m3"] == "99"
    assert window.table.rowCount() == 2


def test_import_csv_cp1251(window, dialogs, monkeypatch, tmp_path):
    """Внешний CSV из Excel в cp1251 читается без замены кириллицы."""
    from ui import model_specs_dialog as module

    path = tmp_path / "specs-cp1251.csv"
    path.write_bytes(
        "kind,model,mass_kg,length_m,volume_m3\r\n"
        "cargo,ГАЗель Next,3500,5.5,\r\n".encode("cp1251")
    )
    monkeypatch.setattr(
        module.QFileDialog, "getOpenFileName",
        staticmethod(lambda *args, **kwargs: (str(path), "CSV (*.csv)")),
    )

    window._on_import()

    from services.etrn.model_specs import get_spec

    assert get_spec("cargo", "ГАЗель Next")["mass_kg"] == "3500"
    assert window.table.rowCount() == 1


def test_export_csv(window, dialogs, monkeypatch, tmp_path):
    from ui import model_specs_dialog as module
    from services.etrn.model_specs import save_spec

    save_spec("cargo", "GS8", {"mass_kg": "1680"})
    window.fill_table()

    path = tmp_path / "out.csv"
    monkeypatch.setattr(
        module.QFileDialog, "getSaveFileName",
        staticmethod(lambda *args, **kwargs: (str(path), "CSV (*.csv)")),
    )

    window._on_export()

    assert path.exists()
    with open(path, "r", encoding="utf-8-sig", errors="strict", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows and rows[0]["model"] == "GS8"
    assert rows[0]["mass_kg"] == "1680"


def test_import_cancelled(window, dialogs, monkeypatch):
    from ui import model_specs_dialog as module

    monkeypatch.setattr(
        module.QFileDialog, "getOpenFileName",
        staticmethod(lambda *args, **kwargs: ("", "")),
    )

    window._on_import()

    assert not dialogs["information"], "отмена — без сообщений"


def test_source_column_shows_llm(window, dialogs):
    """Видно, откуда данные: подтверждённая подсказка помечается llm."""
    from services.etrn.model_specs import save_spec

    save_spec("cargo", "GS8", {"mass_kg": "2020"}, source="llm")
    window.fill_table()

    assert window.table.item(0, 2).text() == "llm"


def test_restore_builtin_replaces_drafts(window, dialogs, monkeypatch):
    """Кнопка «Вернуть проверенные данные» заменяет черновики."""
    from services.etrn.model_specs import get_spec, save_spec
    from ui import model_specs_dialog as module

    save_spec("cargo", "GS4 GL 4WD", {"mass_kg": "1430"})
    monkeypatch.setattr(
        module.QMessageBox, "question",
        staticmethod(lambda *args, **kwargs: QMessageBox.Yes),
    )

    window._on_restore_builtin()

    assert get_spec("cargo", "GS4 GL 4WD")["mass_kg"] == "1745"
    assert dialogs["information"]


def test_restore_builtin_cancelled(window, dialogs, monkeypatch):
    from services.etrn.model_specs import get_spec, save_spec
    from ui import model_specs_dialog as module

    save_spec("cargo", "GS4 GL 4WD", {"mass_kg": "1430"})
    monkeypatch.setattr(
        module.QMessageBox, "question",
        staticmethod(lambda *args, **kwargs: QMessageBox.No),
    )

    window._on_restore_builtin()

    assert get_spec("cargo", "GS4 GL 4WD")["mass_kg"] == "1430"


def test_add_models_from_database(window, dialogs, isolated_db):
    """Кнопка «Модели из базы» подтягивает модели из сохранённых договоров."""
    from db.crud.vehicles import save_vehicles

    save_vehicles([
        {"brand_model": "GS8IIFL GX Premium", "vin": "A1"},
        {"brand_model": "JETOUR X70PLUS", "vin": "A2"},
        {"brand_model": "GS8IIFL GX Premium", "vin": "A3"},
    ])

    window._on_add_from_db()

    titles = [
        window.table.item(row, 1).text()
        for row in range(window.table.rowCount())
    ]
    assert titles == ["GS8IIFL GX Premium", "JETOUR X70PLUS"]
    assert dialogs["information"]


def test_add_models_from_database_twice(window, dialogs, isolated_db):
    """Повторное нажатие не дублирует строки."""
    from db.crud.vehicles import save_vehicles

    save_vehicles([{"brand_model": "GS8", "vin": "A1"}])

    window._on_add_from_db()
    window._on_add_from_db()

    assert window.table.rowCount() == 1


def test_add_models_from_database_empty(window, dialogs, isolated_db):
    window._on_add_from_db()

    assert window.table.rowCount() == 0
    assert dialogs["information"], "пустая база — сообщение"
