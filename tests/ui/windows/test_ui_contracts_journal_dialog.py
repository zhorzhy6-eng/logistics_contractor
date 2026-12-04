#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Окно «Журнал договоров» (ui/contracts_journal_dialog.py).

Зачем отдельный файл
--------------------
До шага 04.12.2026 сохранённые договоры в интерфейсе не показывались нигде:
116 записей в базе оператора, а найти договор за прошлый месяц можно было
только перебором папок `output/` в проводнике. Окно читает `list_contracts`,
показывает вид договора, открывает папку рейса и выгружает список в Excel.

Сеть и настоящая база не нужны: список подменяется через monkeypatch
`ui.contracts_journal_dialog.list_contracts` (подменять надо ИМЕННО этот
модуль — так же, как в `ui.main_window.load`).
"""

import os
from pathlib import Path

import pytest
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import QFileDialog, QMessageBox, QWidget

from core.contracts.paths import contract_folder_name
from ui.main_window.layout import LayoutMixin

import ui.contracts_journal_dialog as journal

#: Две записи журнала: с типом и без (старый договор до миграции).
ROWS = [
    {
        "id": 2,
        "contract_number": "2026-002",
        "contract_date": "2026-12-04",
        "route": "Чехов - Ростов-на-Дону",
        "contract_type": "perevozka",
        "price_with_vat": 150000,
        "prepayment_amount": 45000,
        "prepayment_percent": 30,
        "driver_name": "Иванов Иван Иванович",
        "customer_name": "ООО «Заказчик-Тест»",
        "carrier_name": "ООО «Перевозчик-Тест»",
        "created_at": "2026-12-04 15:52:01",
    },
    {
        "id": 1,
        "contract_number": "OLD-1",
        "contract_date": "2026-01-15",
        "route": "Старый рейс",
        "contract_type": "",
        "price_with_vat": None,
        "driver_name": "Петров Пётр Петрович",
        "customer_name": "",
        "carrier_name": "",
        "created_at": "2026-01-15 10:00:00",
    },
]


@pytest.fixture
def loader(monkeypatch):
    """Подменяет чтение базы и запоминает аргументы вызовов."""
    calls = []

    def fake_list_contracts(search_term="", contract_type="", limit=500):
        calls.append({"search": search_term, "type": contract_type, "limit": limit})
        return [dict(row) for row in ROWS]

    monkeypatch.setattr(journal, "list_contracts", fake_list_contracts)
    return calls


@pytest.fixture(autouse=True)
def no_dialogs(monkeypatch):
    """Модальные окна в offscreen не показываются, а запоминаются."""
    shown = {"information": [], "critical": []}
    monkeypatch.setattr(
        QMessageBox, "information",
        staticmethod(lambda parent, title, text, *a, **k: shown["information"].append(text)),
    )
    monkeypatch.setattr(
        QMessageBox, "critical",
        staticmethod(lambda parent, title, text, *a, **k: shown["critical"].append(text)),
    )
    return shown


def make_dialog(qt_app):
    return journal.ContractsJournalDialog()


# ─────────────────────────────────────────────────────────────
# 1. Таблица
# ─────────────────────────────────────────────────────────────

def test_table_has_columns_and_rows(qt_app, loader):
    """Таблица строится по COLUMNS, строки — из базы."""
    dialog = make_dialog(qt_app)

    assert dialog.table.columnCount() == len(journal.COLUMNS)
    headers = [dialog.table.horizontalHeaderItem(i).text()
               for i in range(dialog.table.columnCount())]
    assert headers == [title for title, _ in journal.COLUMNS]
    assert dialog.table.rowCount() == 2


def test_row_values_are_human_readable(qt_app, loader):
    """Тип, сумма и дата сохранения показаны в читаемом виде."""
    dialog = make_dialog(qt_app)

    assert dialog.table.item(0, 1).text() == "2026-002"
    assert dialog.table.item(0, 2).text() == "Экспедиторство"
    assert dialog.table.item(0, 7).text() == "150 000,00"
    assert dialog.table.item(0, 8).text() == "04.12.2026 15:52"
    # Пустая сумма и старый договор без типа — не «None».
    assert dialog.table.item(1, 2).text() == "Экспедиторство"
    assert dialog.table.item(1, 7).text() == ""


def test_search_passes_term_and_type(qt_app, loader):
    """Поиск и фильтр уходят в базу, а не фильтруют только таблицу."""
    dialog = make_dialog(qt_app)
    loader.clear()

    dialog.search_edit.setText("Иванов")
    dialog.type_combo.setCurrentIndex(1)  # «Экспедиторство»
    dialog.reload()

    assert loader, "чтение базы не вызвано"
    assert loader[-1]["search"] == "Иванов"
    assert loader[-1]["type"] == "perevozka"


def test_empty_result_is_reported(qt_app, monkeypatch):
    """Пустой список — «Показано: 0», без исключений."""
    monkeypatch.setattr(journal, "list_contracts",
                        lambda **kwargs: [])
    dialog = make_dialog(qt_app)

    assert dialog.table.rowCount() == 0
    assert "0" in dialog.status_label.text()


def test_base_error_is_shown_and_does_not_crash(qt_app, monkeypatch, no_dialogs):
    """Ошибка чтения базы показывается окном, список остаётся пустым."""

    def broken(**kwargs):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(journal, "list_contracts", broken)
    dialog = make_dialog(qt_app)

    assert dialog.table.rowCount() == 0
    assert no_dialogs["critical"], "оператор не узнал о проблеме"


# ─────────────────────────────────────────────────────────────
# 2. Папка рейса
# ─────────────────────────────────────────────────────────────

def test_ride_folder_uses_generation_rule(qt_app, loader):
    """Папка считается тем же правилом, что при генерации договора."""
    row = ROWS[0]

    expected_name = contract_folder_name({
        "driver": {"full_name": row["driver_name"]},
        "contract": {"route": row["route"], "date": row["contract_date"]},
    })
    folder = journal.ride_folder(row)

    assert Path(folder).name == expected_name
    assert "Иванов_И.И." in Path(folder).name


def test_selection_enables_open_button(qt_app, loader):
    """Кнопка «Открыть папку рейса» активна только при выбранной строке."""
    dialog = make_dialog(qt_app)
    assert dialog.btn_open_folder.isEnabled() is False

    dialog.table.selectRow(0)

    assert dialog.btn_open_folder.isEnabled() is True
    assert dialog.current_row()["contract_number"] == "2026-002"


def test_open_missing_folder_reports(qt_app, loader, no_dialogs):
    """Папки нет (документ ещё не создан) — понятное сообщение, не падение."""
    dialog = make_dialog(qt_app)

    opened = dialog.open_ride_folder(ROWS[0])

    assert opened is False
    assert no_dialogs["information"]
    assert "не найдена" in dialog.status_label.text()


def test_open_existing_folder_calls_desktop(qt_app, loader, monkeypatch, tmp_path):
    """Папка есть — открывается системным файловым менеджером."""
    folder = tmp_path / "ride"
    folder.mkdir()
    monkeypatch.setattr(journal, "ride_folder", lambda row: str(folder))
    opened_urls = []
    monkeypatch.setattr(
        QDesktopServices, "openUrl",
        staticmethod(lambda url: opened_urls.append(url.toLocalFile()) or True),
    )

    dialog = make_dialog(qt_app)

    assert dialog.open_ride_folder(ROWS[0]) is True
    assert opened_urls and os.path.samefile(opened_urls[0], str(folder))


# ─────────────────────────────────────────────────────────────
# 3. Экспорт в Excel
# ─────────────────────────────────────────────────────────────

def test_export_writes_xlsx(qt_app, loader, monkeypatch, tmp_path):
    """Экспорт пишет книгу с шапкой и данными."""
    from openpyxl import load_workbook

    target = tmp_path / "journal.xlsx"
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName",
        staticmethod(lambda *a, **k: (str(target), "Книга Excel (*.xlsx)")),
    )

    dialog = make_dialog(qt_app)
    path = dialog.export_rows(dialog._rows)

    assert path == str(target)
    sheet = load_workbook(target).active
    assert [cell.value for cell in sheet[1]] == [t for t, _ in journal.COLUMNS]
    assert sheet.max_row == 3  # шапка + две записи
    assert sheet.cell(row=2, column=2).value == "2026-002"
    assert sheet.cell(row=2, column=3).value == "Экспедиторство"


def test_export_cancelled_returns_none(qt_app, loader, monkeypatch):
    """Отказ в диалоге сохранения — файла нет, ошибки нет."""
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName",
        staticmethod(lambda *a, **k: ("", "")),
    )
    dialog = make_dialog(qt_app)

    assert dialog.export_rows(dialog._rows) is None


def test_export_empty_list_does_nothing(qt_app, loader, monkeypatch):
    """Экспортировать нечего — диалог не открывается."""
    from PyQt5.QtWidgets import QDialog

    called = []
    monkeypatch.setattr(
        QDialog, "exec_", lambda self: called.append(True) or 0,
    )
    dialog = make_dialog(qt_app)

    assert dialog.export_rows([]) is None


# ─────────────────────────────────────────────────────────────
# 4. Кнопка главного окна и помощники
# ─────────────────────────────────────────────────────────────

class MainWindowStub(QWidget):
    """Заглушка главного окна: нужны только лог и слот журнала."""

    def __init__(self):
        super().__init__()
        self._journal_dialog = None
        self.actions = []

    def _log_ui_action(self, name, **details):
        self.actions.append(name)


def test_journal_button_opens_one_reusable_dialog(qt_app, loader):
    """Слот открывает окно, второй раз — показывает то же (с перечитыванием)."""
    window = MainWindowStub()
    loader.clear()

    LayoutMixin._on_open_contracts_journal(window)
    first = window._journal_dialog
    assert first is not None
    assert window.actions, "нажатие не попало в журнал действий"

    calls_after_first = len(loader)
    LayoutMixin._on_open_contracts_journal(window)

    assert window._journal_dialog is first, "окно создано повторно"
    assert len(loader) == calls_after_first + 1, "список не перечитан"


@pytest.mark.parametrize("key,expected", [
    ("perevozka", "Экспедиторство"),
    ("", "Экспедиторство"),
    ("formika", "Формика"),
    ("logistiks_rus", "Логистикс Рус"),
    ("arenda_ts", "Аренда ТС"),
    ("unknown", "unknown"),
])
def test_type_title(key, expected):
    """Название типа: известные — по-русски, неизвестные — как есть."""
    assert journal.type_title(key) == expected


@pytest.mark.parametrize("value,expected", [
    (150000, "150 000,00"),
    (150000.5, "150 000,50"),
    (0, "0,00"),
    (None, ""),
    ("", ""),
])
def test_format_money(value, expected):
    """Сумма: пробелы между тысячами и запятая в копейках."""
    assert journal.format_money(value) == expected


@pytest.mark.parametrize("value,expected", [
    ("2026-12-04 15:52:01", "04.12.2026 15:52"),
    ("2026-01-15 10:00:00", "15.01.2026 10:00"),
    ("", ""),
    ("мусор", "мусор"),
])
def test_format_saved(value, expected):
    """Дата сохранения в формате оператора."""
    assert journal.format_saved(value) == expected
