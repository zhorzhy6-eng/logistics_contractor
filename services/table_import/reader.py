#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Чтение таблицы Excel с перевозимыми машинами.

Модуль отвечает ТОЛЬКО за чтение: файл → прямоугольная сетка строк. Никакой
трактовки колонок здесь нет — этим занимаются `columns.py` (роли колонок) и
`plan.py` (план импорта).

Почему отдельный читатель, а не сразу разбор
--------------------------------------------
Файлы заказчиков приходят без шапки и с разным порядком граф. Читатель
приводит их к одному виду, где разбор уже не зависит от формата ячейки:

  * числа Excel (`15801.0`) → `15801`, даты (`datetime`) → `04.12.2026`,
    время → `09:00`, проценты и «пустые» пробелы → обычный текст;
  * перенос строки внутри ячейки заменяется пробелом (адреса приходят
    многострочными);
  * ПОЛНОСТЬЮ пустые строки и колонки выбрасываются: в файле
    «Новая таблица (1).xlsx» лист размечен до 1000 строк, а данных там 6 —
    без чистки профиль колонки считался бы по пустым строкам.

Модуль ничего не пишет в файл и ничего не импортирует из Qt/БД: его можно
проверять на синтетической сетке (см. `tests/unit/services/test_table_import_reader.py`).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path
from typing import Any, List, Tuple

logger = logging.getLogger("services.table_import.reader")

#: Формат даты в файлах заказчиков — он же формат колонки «Дата» в форме.
DATE_FORMAT = "%d.%m.%Y"
#: Формат времени в форме («Время с/по»).
TIME_FORMAT = "%H:%M"

#: Сколько строк листа читаем. Файлы заказчиков — до сотни строк; лимит
#: защищает от случайно выбранного файла-выгрузки на сотни тысяч строк.
MAX_ROWS = 5000
#: Сколько колонок читаем. В файлах их 24–26; лимит — та же защита.
MAX_COLUMNS = 80


class TableImportError(Exception):
    """Таблицу не удалось прочитать: файла нет, xlsx битый, данных нет."""


@dataclass(frozen=True)
class Sheet:
    """
    Прочитанная таблица: только значимые строки и колонки.

    `rows` — кортеж кортежей; ширина у всех строк одинаковая (короткие строки
    добиты пустыми значениями), поэтому к любой строке можно обратиться по
    номеру колонки без проверок длины.
    """

    source: str
    rows: Tuple[Tuple[str, ...], ...]
    sheet_name: str = ""

    @property
    def width(self) -> int:
        """Сколько колонок осталось после чистки пустых."""
        return len(self.rows[0]) if self.rows else 0

    @property
    def height(self) -> int:
        """Сколько строк с данными."""
        return len(self.rows)

    def column(self, index: int) -> List[str]:
        """Значения одной колонки (пустая строка, если колонки нет)."""
        if index < 0 or index >= self.width:
            return [""] * self.height
        return [row[index] for row in self.rows]

    def text(self, row: int, index: int) -> str:
        """Значение ячейки или пустая строка."""
        if row < 0 or row >= self.height or index < 0 or index >= self.width:
            return ""
        return self.rows[row][index]

    def is_empty(self) -> bool:
        return not self.rows


def normalize_cell(value: Any) -> str:
    """
    Значение ячейки Excel строкой, как его видит оператор.

    Правила (проверены на файлах заказчиков):
      * `None` → пусто;
      * `bool` проверяется ДО чисел: в Python `True == 1`, иначе вышло бы «1»;
      * `datetime`/`date` → `04.12.2026`; `time` → `09:00`;
      * число → без хвоста `.0` (`15801.0` → `15801`), дробное — как есть;
      * перенос строки и повторные пробелы схлопываются: адрес, вставленный
        из письма, часто занимает 2–3 строки, а в форме должен быть одной.
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Да" if value else "Нет"
    if isinstance(value, datetime):
        return value.strftime(DATE_FORMAT)
    if isinstance(value, date):
        return value.strftime(DATE_FORMAT)
    if isinstance(value, time):
        return value.strftime(TIME_FORMAT)
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else str(value)
    if isinstance(value, int):
        return str(value)

    text = str(value).replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    return " ".join(text.split())


def _rows_from_worksheet(worksheet: Any) -> List[List[str]]:
    """Строки листа строками, не длиннее MAX_COLUMNS, без хвостовых пустых."""
    collected: List[List[str]] = []
    for number, values in enumerate(worksheet.iter_rows(values_only=True)):
        if number >= MAX_ROWS:
            logger.warning("Таблица импорта: строк больше %s — читаем первые %s",
                           MAX_ROWS, MAX_ROWS)
            break
        row = [normalize_cell(value) for value in list(values)[:MAX_COLUMNS]]
        while row and not row[-1]:
            row.pop()
        collected.append(row)
    return collected


def _trim_empty(rows: List[List[str]]) -> List[List[str]]:
    """
    Убирает пустые строки и колонки, выравнивает ширину строк.

    Пустые строки в файлах — норма (между блоками машин вставляют пустую
    строку), а пустые колонки получаются из-за разметки листа. И то и другое
    для разбора не значимо, но сбивает профили колонок.
    """
    rows = [row for row in rows if any(cell for cell in row)]
    if not rows:
        return []
    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    keep = [index for index in range(width) if any(row[index] for row in rows)]
    return [[row[index] for index in keep] for row in rows]


def read_xlsx(path: Any) -> Sheet:
    """
    Читает первый непустой лист книги Excel.

    Порядок листов не важен: берётся первый лист, в котором есть значения.
    Файл с одним листом (так приходят все таблицы заказчиков) читается за
    один проход.

    :raises TableImportError: файла нет, формат не xlsx, книга битая, листов
        с данными нет.
    """
    file_path = Path(str(path))
    if not file_path.is_file():
        raise TableImportError(f"Файл не найден: {file_path.name}")

    try:
        import openpyxl
    except ImportError as exc:  # pragma: no cover — openpyxl в requirements
        raise TableImportError(
            "openpyxl не установлен — чтение Excel недоступно"
        ) from exc

    try:
        workbook = openpyxl.load_workbook(
            str(file_path), data_only=True, read_only=True
        )
    except Exception as exc:  # noqa: BLE001 — файл может быть занят или битым
        logger.warning("Таблица импорта не открылась (%s)", type(exc).__name__)
        raise TableImportError(
            "Не удалось открыть файл Excel. Возможно, он повреждён или "
            "открыт другой программой."
        ) from exc

    try:
        for worksheet in workbook.worksheets:
            if worksheet is None:
                continue
            rows = _trim_empty(_rows_from_worksheet(worksheet))
            if not rows:
                continue
            sheet = Sheet(
                source=file_path.name,
                rows=tuple(tuple(row) for row in rows),
                sheet_name=str(getattr(worksheet, "title", "") or ""),
            )
            logger.info(
                "Таблица импорта прочитана: строк=%s, колонок=%s, лист=%r",
                sheet.height, sheet.width, sheet.sheet_name,
            )
            return sheet
    finally:
        try:
            workbook.close()
        except Exception:  # noqa: BLE001 — закрытие не должно ломать импорт
            pass

    raise TableImportError("В файле нет данных: все листы пустые.")


__all__ = [
    "DATE_FORMAT",
    "MAX_COLUMNS",
    "MAX_ROWS",
    "TIME_FORMAT",
    "Sheet",
    "TableImportError",
    "normalize_cell",
    "read_xlsx",
]
