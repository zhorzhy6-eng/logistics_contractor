#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты чтения таблицы импорта (services/table_import/reader.py).

Проверяется приведение значений Excel к тексту оператора и чистка листа:
  * числа без хвоста «.0» (в файлах заказчиков номер заявки приходит
    числом `15801.0`);
  * даты и время — в формате формы (`04.12.2026`, `09:00`);
  * перенос строки внутри ячейки схлопывается (адреса приходят
    многострочными);
  * пустые строки и колонки выбрасываются: в «Новая таблица (1).xlsx»
    лист размечен до 1000 строк, а данных 6;
  * битый/пустой файл даёт `TableImportError`, а не исключение openpyxl.

Файлы создаются в tests/_tmp (папка в .gitignore) — настоящие файлы
заказчика в репозиторий не попадают: в них ФИО водителей.
"""

from __future__ import annotations

from datetime import date, datetime, time

import pytest

from services.table_import.reader import (
    Sheet,
    TableImportError,
    normalize_cell,
    read_xlsx,
)


# ── normalize_cell ──────────────────────────────────────────────────────────

def test_normalize_none_is_empty():
    assert normalize_cell(None) == ""


def test_normalize_bool_before_int():
    """bool — подкласс int: проверка стоит ДО чисел, иначе было бы «1»."""
    assert normalize_cell(True) == "Да"
    assert normalize_cell(False) == "Нет"


def test_normalize_datetime_uses_form_format():
    assert normalize_cell(datetime(2026, 12, 4, 9, 30)) == "04.12.2026"
    assert normalize_cell(date(2026, 1, 5)) == "05.01.2026"
    assert normalize_cell(time(9, 0)) == "09:00"


def test_normalize_number_drops_trailing_zero():
    assert normalize_cell(15801.0) == "15801"
    assert normalize_cell(15801) == "15801"
    assert normalize_cell(12.5) == "12.5"


def test_normalize_text_collapses_line_breaks():
    assert normalize_cell("  Москва,\n ул. Ленина,\r\n д. 5 ") == "Москва, ул. Ленина, д. 5"


def test_normalize_zero_is_not_empty():
    """0.0 == falsy: ноль в ячейке — это значение, а не пустота (AGENTS § 5.2)."""
    assert normalize_cell(0) == "0"
    assert normalize_cell(0.0) == "0"


# ── read_xlsx ───────────────────────────────────────────────────────────────

def _write_book(path, rows, title="Лист1"):
    """Создаёт книгу Excel из списка строк."""
    from openpyxl import Workbook

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = title
    for row in rows:
        worksheet.append(row)
    workbook.save(str(path))
    workbook.close()
    return path


def test_read_xlsx_drops_empty_rows_and_columns(work_file):
    path = work_file("table.xlsx")
    _write_book(path, [
        [None, None, None],
        ["S9", "LMGJF3S8XT1001446", None],
        [None, None, None],
        ["GS8IIFL", "LMGJU3G85T1067580", None],
    ])
    sheet = read_xlsx(path)
    assert isinstance(sheet, Sheet)
    assert sheet.height == 2
    assert sheet.width == 2
    assert sheet.rows == (("S9", "LMGJF3S8XT1001446"),
                          ("GS8IIFL", "LMGJU3G85T1067580"))


def test_read_xlsx_keeps_row_order_and_values(work_file):
    path = work_file("table.xlsx")
    _write_book(path, [
        [15801.0, "JETOUR DASHING", datetime(2026, 12, 4)],
        ["LMGAE3G84T1005925", "GS4", datetime(2026, 12, 2)],
    ])
    sheet = read_xlsx(path)
    assert sheet.rows == (
        ("15801", "JETOUR DASHING", "04.12.2026"),
        ("LMGAE3G84T1005925", "GS4", "02.12.2026"),
    )


def test_read_xlsx_takes_first_non_empty_sheet(work_file):
    from openpyxl import Workbook

    path = work_file("table.xlsx")
    workbook = Workbook()
    empty = workbook.active
    empty.title = "Пусто"
    filled = workbook.create_sheet("Данные")
    filled.append(["S9", "LMGJF3S8XT1001446"])
    workbook.save(str(path))
    workbook.close()

    sheet = read_xlsx(path)
    assert sheet.sheet_name == "Данные"
    assert sheet.rows == (("S9", "LMGJF3S8XT1001446"),)


def test_read_xlsx_missing_file_raises():
    with pytest.raises(TableImportError):
        read_xlsx("нет-такого-файла.xlsx")


def test_read_xlsx_empty_book_raises(work_file):
    path = work_file("empty.xlsx")
    _write_book(path, [[None, None], [None, None]])
    with pytest.raises(TableImportError):
        read_xlsx(path)


def test_read_xlsx_not_a_book_raises(work_file):
    path = work_file("broken.xlsx")
    path.write_text("это не excel", encoding="utf-8")
    with pytest.raises(TableImportError):
        read_xlsx(path)


# ── Sheet ───────────────────────────────────────────────────────────────────

def test_sheet_helpers_survive_bad_indexes():
    sheet = Sheet(source="x.xlsx", rows=(("a", "b"), ("c", "d")))
    assert sheet.width == 2
    assert sheet.height == 2
    assert sheet.column(0) == ["a", "c"]
    assert sheet.column(5) == ["", ""]
    assert sheet.text(0, 1) == "b"
    assert sheet.text(9, 9) == ""
    assert not sheet.is_empty()


def test_empty_sheet_is_empty():
    assert Sheet(source="x.xlsx", rows=()).is_empty()
    assert Sheet(source="x.xlsx", rows=()).width == 0
