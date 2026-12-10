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

08.12.2026 добавились три вещи (жалоба оператора):
  * папка рейса берётся из договора (`ride_folder`), а не пересчитывается по
    полям — пересчёт остался запасным путём, плюс поиск по номеру договора в
    именах файлов `output/`;
  * «Открыть в форме» — параметры договора возвращаются во вкладки окна;
  * «Очистить журнал…» — удалить выбранную запись, дубликаты или всё.

Сеть и настоящая база не нужны: список подменяется через monkeypatch
`ui.contracts_journal_dialog.list_contracts` (подменять надо ИМЕННО этот
модуль — так же, как в `ui.main_window.load`), а удаление — через
`ui.contracts_journal_dialog.delete_contract` и соседние функции.
"""

import os
from pathlib import Path

import pytest
from PyQt5.QtCore import QPoint
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import (
    QDialog, QFileDialog, QHeaderView, QMenu, QMessageBox, QWidget,
)

from core import data_paths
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


def test_all_journal_columns_are_resizable(qt_app, loader):
    """
    Каждую колонку журнала можно растянуть мышью (10.12.2026).

    Раньше «Маршрут» стоял в режиме Stretch, и вертикальная линия между
    «Маршрут» и «Водитель» не двигалась — оператор не мог расширить колонку.
    В режиме Interactive двигаются все границы.
    """
    dialog = make_dialog(qt_app)
    header = dialog.table.horizontalHeader()

    for column in range(dialog.table.columnCount()):
        assert header.sectionResizeMode(column) == QHeaderView.Interactive, (
            dialog.table.horizontalHeaderItem(column).text()
        )


def test_route_column_can_be_widened(qt_app, loader):
    """Именно «Маршрут»: граница с «Водителем» двигается, ширина меняется."""
    dialog = make_dialog(qt_app)
    header = dialog.table.horizontalHeader()
    route_column = [title for title, _ in journal.COLUMNS].index("Маршрут")
    before = header.sectionSize(route_column)

    header.resizeSection(route_column, before + 80)

    assert header.sectionSize(route_column) == before + 80


def test_journal_column_widths_are_remembered(qt_app, loader):
    """Растянул колонку — при следующем открытии журнала она такая же."""
    from ui.widgets.table_helpers import flush_widths_saver

    dialog = make_dialog(qt_app)
    header = dialog.table.horizontalHeader()
    route_column = [title for title, _ in journal.COLUMNS].index("Маршрут")
    header.resizeSection(route_column, 420)
    flush_widths_saver(dialog.table)
    dialog.close()
    dialog.deleteLater()

    again = make_dialog(qt_app)
    try:
        assert again.table.horizontalHeader().sectionSize(route_column) == 420
    finally:
        again.close()


def test_journal_columns_have_minimum_width(qt_app, loader):
    """Колонку нельзя сжать «в ноль»: минимумы заданы по смыслу колонки."""
    dialog = make_dialog(qt_app)
    header = dialog.table.horizontalHeader()

    assert header.minimumSectionSize() <= min(journal.COLUMN_MINIMUMS.values())
    for title, minimum in journal.COLUMN_MINIMUMS.items():
        column = [name for name, _ in journal.COLUMNS].index(title)
        assert header.sectionSize(column) >= minimum, title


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


# ─────────────────────────────────────────────────────────────
# 5. Папка рейса: настоящее место документа (08.12.2026)
# ─────────────────────────────────────────────────────────────
# Жалоба оператора: кнопка «Открыть папку рейса» ругалась «папка не найдена»
# на 121 строке из 122. Причина: имя папки пересчитывалось из полей базы, а
# маршрут в базе был пуст (его заполняет импорт таблицы уже после
# сохранения). Теперь папка берётся из договора, а пересчёт — запасной путь.

def test_stored_folder_wins(qt_app, tmp_path, monkeypatch):
    """Папка из договора (`ride_folder`) — первый источник."""
    folder = tmp_path / "Иванов_И.И._Москва-Тула_04.12.2026"
    folder.mkdir()
    monkeypatch.setattr(data_paths, "output_dir", lambda: tmp_path)
    row = dict(ROWS[0], ride_folder=str(folder))

    assert journal.resolved_ride_folder(row) == str(folder)


def test_computed_folder_is_second_source(qt_app, tmp_path, monkeypatch):
    """Нет `ride_folder` — работает прежнее правило имени от полей."""
    monkeypatch.setattr(data_paths, "output_dir", lambda: tmp_path)
    row = dict(ROWS[0])
    name = contract_folder_name({
        "driver": {"full_name": row["driver_name"]},
        "contract": {"route": row["route"], "date": row["contract_date"]},
    })
    (tmp_path / name).mkdir()

    assert journal.resolved_ride_folder(row) == str(tmp_path / name)


def test_folder_found_by_contract_number(qt_app, tmp_path, monkeypatch):
    """
    Запасной путь для старых договоров: папка по номеру в имени файла.

    Имя документа содержит номер договора, поэтому папка находится, даже
    если маршрут в базе пуст и имя папки пересчитать нельзя.
    """
    monkeypatch.setattr(data_paths, "output_dir", lambda: tmp_path)
    ride = tmp_path / "Без_водителя_04.12.2026"
    ride.mkdir()
    (ride / "Договор-заявка_2026-002_20261204.docx").write_text("x")

    assert journal.resolved_ride_folder(dict(ROWS[0])) == str(ride)


def test_folder_search_compares_whole_tokens(qt_app, tmp_path, monkeypatch):
    """
    Короткий номер не совпадает с частью другого номера.

    «10» внутри «08122026-10» — не тот договор: номер сравнивается куском
    имени файла целиком, иначе открывался бы чужой рейс.
    """
    monkeypatch.setattr(data_paths, "output_dir", lambda: tmp_path)
    ride = tmp_path / "Чужой_рейс"
    ride.mkdir()
    (ride / "Договор-заявка_08122026-10_20261208.docx").write_text("x")

    assert journal.folder_with_document("10") == ""
    assert journal.folder_with_document("08122026-10") == str(ride)


def test_name_tokens():
    """Имя файла делится на куски, дефис внутри номера сохраняется."""
    assert journal.name_tokens("Договор-заявка_2026-002_20261204.docx") == [
        "Договор-заявка", "2026-002", "20261204",
    ]


def test_missing_folder_is_reported_as_empty(qt_app, tmp_path, monkeypatch):
    """Ничего не нашли — пустая строка (окно скажет «папка не найдена»)."""
    monkeypatch.setattr(data_paths, "output_dir", lambda: tmp_path)

    assert journal.resolved_ride_folder(dict(ROWS[0])) == ""


def test_open_uses_resolved_folder(qt_app, loader, tmp_path, monkeypatch):
    """Кнопка открывает найденную папку, а не только записанную в договор."""
    folder = tmp_path / "Рейс"
    folder.mkdir()
    monkeypatch.setattr(
        journal, "resolved_ride_folder", lambda row: str(folder)
    )
    opened = []
    monkeypatch.setattr(
        QDesktopServices, "openUrl",
        staticmethod(lambda url: opened.append(url.toLocalFile()) or True),
    )
    dialog = make_dialog(qt_app)

    assert dialog.open_ride_folder(ROWS[0]) is True
    assert opened and os.path.samefile(opened[0], str(folder))


# ─────────────────────────────────────────────────────────────
# 6. «Открыть в форме»: параметры договора — обратно в окна
# ─────────────────────────────────────────────────────────────

def test_open_form_button_calls_handler(qt_app, loader):
    """Кнопка передаёт выбранную строку обработчику главного окна."""
    calls = []
    dialog = journal.ContractsJournalDialog(on_open_contract=calls.append)
    dialog.table.selectRow(0)
    assert dialog.btn_open_form.isEnabled() is True

    dialog.btn_open_form.click()

    assert len(calls) == 1
    assert calls[0]["contract_number"] == "2026-002"


def test_open_form_disabled_without_handler(qt_app, loader):
    """Журнал без главного окна открыть договор в форме не может."""
    dialog = make_dialog(qt_app)
    dialog.table.selectRow(0)

    assert dialog.btn_open_form.isEnabled() is False


def test_double_click_opens_form(qt_app, loader):
    """Двойной клик по строке — то же, что кнопка «Открыть в форме»."""
    calls = []
    dialog = journal.ContractsJournalDialog(on_open_contract=calls.append)
    dialog.table.selectRow(0)

    dialog._on_open_contract_clicked()

    assert len(calls) == 1


def test_selection_reports_folder_state(qt_app, loader, monkeypatch):
    """При выборе строки видно, найдена ли папка рейса."""
    monkeypatch.setattr(journal, "resolved_ride_folder", lambda row: "")
    dialog = make_dialog(qt_app)

    dialog.table.selectRow(0)

    assert "не найдена" in dialog.folder_label.text()


# ─────────────────────────────────────────────────────────────
# 7. «Очистить журнал»: выбранная / дубликаты / всё
# ─────────────────────────────────────────────────────────────

@pytest.fixture
def clean_calls(monkeypatch):
    """Подменяет удаление в журнале и запоминает вызовы."""
    calls = []

    def fake_delete(contract_id):
        calls.append(("selected", contract_id))
        return True

    def fake_duplicates():
        calls.append(("duplicates", None))
        return 3

    def fake_clear():
        calls.append(("all", None))
        return 7

    monkeypatch.setattr(journal, "delete_contract", fake_delete)
    monkeypatch.setattr(journal, "delete_duplicate_contracts", fake_duplicates)
    monkeypatch.setattr(journal, "clear_contracts", fake_clear)
    return calls


def test_clean_selected_row(qt_app, loader, clean_calls):
    """Удаление выбранной записи — по её ID."""
    dialog = make_dialog(qt_app)
    dialog.table.selectRow(0)

    removed = dialog.clean_journal("selected", dialog.current_row())

    assert removed == 1
    assert clean_calls == [("selected", ROWS[0]["id"])]


def test_clean_duplicates(qt_app, loader, clean_calls):
    """Удаление дубликатов отвечает числом удалённых записей."""
    dialog = make_dialog(qt_app)

    removed = dialog.clean_journal("duplicates")

    assert removed == 3
    assert clean_calls == [("duplicates", None)]
    assert "3" in dialog.status_label.text()


def test_clean_all_asks_confirmation(qt_app, loader, clean_calls, monkeypatch):
    """Полная очистка спрашивает подтверждение; «Нет» — ничего не удаляет."""
    monkeypatch.setattr(
        QMessageBox, "question",
        staticmethod(lambda *a, **k: QMessageBox.No),
    )
    dialog = make_dialog(qt_app)

    assert dialog.clean_journal("all") == 0
    assert clean_calls == []


def test_clean_all_confirmed(qt_app, loader, clean_calls, monkeypatch):
    """Подтверждённая очистка удаляет всё и сообщает число."""
    monkeypatch.setattr(
        QMessageBox, "question",
        staticmethod(lambda *a, **k: QMessageBox.Yes),
    )
    dialog = make_dialog(qt_app)

    assert dialog.clean_journal("all") == 7
    assert clean_calls == [("all", None)]


def test_clean_selected_without_row_does_nothing(qt_app, loader, clean_calls):
    """Строка не выбрана — удалять нечего."""
    dialog = make_dialog(qt_app)

    assert dialog.clean_journal("selected", None) == 0
    assert clean_calls == []


def test_clean_dialog_requires_explicit_choice(qt_app):
    """
    Окно чистки открывается без выбранного действия.

    Удаление необратимо, поэтому «Удалить» недоступно, пока оператор сам не
    выбрал, что чистить: случайный Enter ничего не стирает.
    """
    dialog = journal.JournalCleanDialog(has_selection=True)

    assert dialog.selected_scope() == ""
    assert dialog.ok_button.isEnabled() is False

    dialog.radios["selected"].setChecked(True)
    assert dialog.selected_scope() == "selected"
    assert dialog.ok_button.isEnabled() is True


def test_clean_dialog_disables_row_action_without_selection(qt_app):
    """Без выбранной строки пункт «только выбранную» недоступен."""
    dialog = journal.JournalCleanDialog(has_selection=False)

    assert dialog.radios["selected"].isEnabled() is False
    assert dialog.radios["duplicates"].isEnabled() is True


# ─────────────────────────────────────────────────────────────
# 8. Правая кнопка мыши на строке (08.12.2026)
# ─────────────────────────────────────────────────────────────

@pytest.fixture
def context_menu(monkeypatch):
    """
    Подменяет показ меню: запоминает пункты и возвращает выбранный.

    Модальный `QMenu.exec_` в offscreen останавливает прогон, поэтому тест
    «нажимает» пункт: `pick` — имя пункта (objectName) или подпись.
    """
    state = {"menu": None, "pick": "", "by_label": False}

    def fake_exec(menu, *args, **kwargs):
        state["menu"] = menu
        for action in menu.actions():
            if state["by_label"] and action.text() == state["pick"]:
                return action
            if not state["by_label"] and action.objectName() == state["pick"]:
                return action
        return None

    monkeypatch.setattr(QMenu, "exec_", fake_exec)
    return state


def _first_row_position(dialog):
    """Точка внутри первой строки таблицы (для правого клика)."""
    dialog.table.setGeometry(0, 0, 800, 400)
    index = dialog.table.model().index(0, 0)
    return dialog.table.visualRect(index).center()


def test_context_menu_deletes_row(
    qt_app, loader, context_menu, clean_calls, monkeypatch
):
    """Правая кнопка → «Удалить запись»: подтверждение и удаление строки."""
    monkeypatch.setattr(
        QMessageBox, "question",
        staticmethod(lambda *a, **k: QMessageBox.Yes),
    )
    dialog = make_dialog(qt_app)
    context_menu["pick"] = "journalDeleteAction"

    dialog._on_table_context_menu(_first_row_position(dialog))

    assert clean_calls == [("selected", ROWS[0]["id"])]
    assert context_menu["menu"] is not None
    labels = [
        action.text()
        for action in context_menu["menu"].actions()
        if action.text()
    ]
    assert "Открыть в форме" in labels
    assert "Открыть папку рейса" in labels
    assert "Удалить запись" in labels


def test_context_menu_delete_can_be_cancelled(
    qt_app, loader, context_menu, clean_calls, monkeypatch
):
    """Отказ в подтверждении — строка остаётся."""
    monkeypatch.setattr(
        QMessageBox, "question",
        staticmethod(lambda *a, **k: QMessageBox.No),
    )
    dialog = make_dialog(qt_app)
    context_menu["pick"] = "journalDeleteAction"

    dialog._on_table_context_menu(_first_row_position(dialog))

    assert clean_calls == []


def test_context_menu_opens_form(qt_app, loader, context_menu):
    """Правая кнопка → «Открыть в форме» передаёт строку обработчику."""
    calls = []
    dialog = journal.ContractsJournalDialog(on_open_contract=calls.append)
    context_menu["pick"] = "Открыть в форме"
    context_menu["by_label"] = True

    dialog._on_table_context_menu(_first_row_position(dialog))

    assert len(calls) == 1
    assert calls[0]["contract_number"] == "2026-002"


def test_context_menu_ignores_empty_area(qt_app, loader, context_menu):
    """Правый клик по пустому месту меню не открывает."""
    dialog = make_dialog(qt_app)

    dialog._on_table_context_menu(QPoint(2, 2000))

    assert context_menu["menu"] is None


def test_delete_row_without_confirmation_does_nothing(
    qt_app, loader, clean_calls, monkeypatch
):
    """`delete_row` без согласия оператора запись не удаляет."""
    monkeypatch.setattr(
        QMessageBox, "question",
        staticmethod(lambda *a, **k: QMessageBox.No),
    )
    dialog = make_dialog(qt_app)

    assert dialog.delete_row(dict(ROWS[0])) == 0
    assert clean_calls == []

