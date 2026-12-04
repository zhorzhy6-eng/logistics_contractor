#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Журнал договоров: сохранённые договоры из базы, папка рейса, экспорт в Excel.

Зачем
-----
До этого шага сохранённые договоры жили только в таблице `contracts` и в
папках `output/`: в интерфейсе их не было видно нигде (окно «База данных»
показывает три справочника — перевозчиков, водителей, заказчиков). Найти
договор за прошлый месяц можно было только перебором папок в проводнике.
К 04.12.2026 в рабочей базе оператора 116 договоров.

Что умеет окно
--------------
* показывает договоры из базы (новые сверху): дата, номер, тип, маршрут,
  водитель, заказчик, перевозчик, сумма с НДС, дата сохранения;
* ищет по номеру, дате, маршруту и названиям сторон;
* фильтрует по типу договора;
* открывает папку рейса — имя папки считается тем же правилом, что при
  генерации (`core/contracts/paths.py::contract_folder_name`), поэтому
  отдельная колонка с путём к файлу не нужна;
* выгружает показанный список в Excel (openpyxl уже в зависимостях).

Окно только читает базу: удалять, править и «перегенерировать» договоры
отсюда нельзя — это отдельная задача, и она требует пути открытия договора
в форму.
"""

import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional

from PyQt5.QtCore import Qt, QUrl
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from core import data_paths
from core.contracts.paths import contract_folder_name
from db.database import list_contracts
from ui import theme

logger = logging.getLogger("ui.contracts_journal")

#: Сколько договоров грузится за один раз. Больше в базе оператора за год
#: не бывает (116 за три месяца на 04.12.2026), а поиск идёт по загруженным.
DEFAULT_LIMIT = 500

#: Заголовки колонок и их ширины в пикселях (0 — растягивается).
COLUMNS = (
    ("Дата", 95),
    ("Номер", 150),
    ("Тип", 130),
    ("Маршрут", 0),
    ("Водитель", 160),
    ("Заказчик", 150),
    ("Перевозчик", 150),
    ("Сумма с НДС", 110),
    ("Сохранён", 120),
)

#: Человекочитаемые названия типов договоров. Ключи — значения
#: `core.contracts.contract_types.ContractType`. Пустой тип у договоров,
#: сохранённых до миграции: писали их только из «Экспедиторства».
TYPE_TITLES = {
    "": "Экспедиторство",
    "perevozka": "Экспедиторство",
    "expediciya": "Экспедиторская заявка",
    "formika": "Формика",
    "logistiks_rus": "Логистикс Рус",
    "arenda_ts": "Аренда ТС",
    "zayavka_excel": "Заявка Excel",
}

#: Пункты фильтра «Тип»: (ключ, подпись). Первый — «все типы».
TYPE_FILTERS = (
    ("", "Все типы"),
    ("perevozka", "Экспедиторство"),
    ("formika", "Формика"),
    ("logistiks_rus", "Логистикс Рус"),
    ("arenda_ts", "Аренда ТС"),
)


def type_title(key: Any) -> str:
    """Название типа договора по ключу (неизвестный ключ показывается как есть)."""
    text = str(key or "").strip()
    return TYPE_TITLES.get(text, text or "—")


def format_money(value: Any) -> str:
    """
    Сумма для журнала: «150 000,00» (пробелы между тысячами).

    Пустое/нечисловое значение — пустая строка: в журнале лучше пусто, чем
    «0,00» у договора, где сумма не заполнена.
    """
    if value is None or value == "":
        return ""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    text = f"{number:,.2f}".replace(",", " ").replace(".", ",")
    return text


def format_saved(value: Any) -> str:
    """Дата сохранения «2026-12-04 15:52:01» → «04.12.2026 15:52»."""
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return text
    return moment.strftime("%d.%m.%Y %H:%M")


def ride_folder(row: Dict[str, Any]) -> str:
    """
    Путь к папке рейса договора (ещё не проверено, что папка есть).

    Имя папки считается ОДНИМ правилом с генерацией: водитель + маршрут +
    дата договора (`core/contracts/paths.py`). Отдельная колонка с путём к
    файлу в базе не нужна: она бы разошлась с реальными папками после
    перегенерации.
    """
    key = {
        "driver": {"full_name": str(row.get("driver_name") or "")},
        "contract": {
            "route": str(row.get("route") or ""),
            "date": str(row.get("contract_date") or ""),
        },
    }
    return os.path.join(str(data_paths.output_dir()), contract_folder_name(key))


class ContractsJournalDialog(QDialog):
    """Окно «Журнал договоров»: таблица сохранённых договоров."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Журнал договоров")
        self.resize(1180, 640)
        self.setMinimumSize(900, 480)

        #: Показанные строки (в том же порядке, что в таблице) — для экспорта.
        self._rows: List[Dict[str, Any]] = []

        self._build_ui()
        self.reload()

    # ---------------------------------------------------------
    # Построение интерфейса
    # ---------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        top_row = QHBoxLayout()
        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText(
            "Поиск: номер, дата, маршрут, водитель, заказчик, перевозчик"
        )
        self.search_edit.setClearButtonEnabled(True)
        # returnPressed — явное действие оператора; поиск по вводу не
        # запускается, чтобы не дёргать базу на каждую букву.
        self.search_edit.returnPressed.connect(self.reload)
        top_row.addWidget(self.search_edit, 1)

        self.type_combo = QComboBox(self)
        for key, title in TYPE_FILTERS:
            self.type_combo.addItem(title, key)
        self.type_combo.currentIndexChanged.connect(self.reload)
        top_row.addWidget(self.type_combo)

        self.btn_reload = theme.secondary_button(
            "Найти", tooltip="Обновить список по строке поиска и типу"
        )
        self.btn_reload.clicked.connect(self.reload)
        top_row.addWidget(self.btn_reload)

        layout.addLayout(top_row)

        self.table = QTableWidget(self)
        self.table.setColumnCount(len(COLUMNS))
        self.table.setHorizontalHeaderLabels([title for title, _ in COLUMNS])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        for index, (_title, width) in enumerate(COLUMNS):
            if width:
                self.table.setColumnWidth(index, width)
            else:
                header = self.table.horizontalHeader()
                header.setSectionResizeMode(index, QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        self.table.doubleClicked.connect(self._on_open_folder_clicked)
        layout.addWidget(self.table, 1)

        bottom_row = QHBoxLayout()
        self.status_label = QLabel("", self)
        bottom_row.addWidget(self.status_label, 1)

        self.btn_open_folder = theme.secondary_button(
            "Открыть папку рейса",
            tooltip="Открыть папку output/<водитель_маршрут_дата> в проводнике",
        )
        self.btn_open_folder.setEnabled(False)
        self.btn_open_folder.clicked.connect(self._on_open_folder_clicked)
        bottom_row.addWidget(self.btn_open_folder)

        self.btn_export = theme.secondary_button(
            "Экспорт в Excel", tooltip="Сохранить показанный список в .xlsx"
        )
        self.btn_export.clicked.connect(self._on_export_clicked)
        bottom_row.addWidget(self.btn_export)

        self.btn_close = theme.secondary_button("Закрыть")
        self.btn_close.clicked.connect(self.reject)
        bottom_row.addWidget(self.btn_close)

        layout.addLayout(bottom_row)

    # ---------------------------------------------------------
    # Данные
    # ---------------------------------------------------------
    def reload(self) -> None:
        """Перечитывает список по строке поиска и фильтру типа."""
        term = self.search_edit.text().strip()
        type_key = str(self.type_combo.currentData() or "")
        try:
            rows = list_contracts(
                search_term=term, contract_type=type_key, limit=DEFAULT_LIMIT
            )
        except Exception as error:  # noqa: BLE001 — окно не должно падать
            logger.exception("Журнал договоров: не удалось прочитать список")
            rows = []
            self.status_label.setText("Не удалось прочитать договоры из базы")
            QMessageBox.critical(
                self, "Журнал договоров",
                "Не удалось прочитать договоры из базы:\n"
                f"{error}",
            )
        else:
            logger.info(f"Журнал договоров: загружено записей {len(rows)}")
            self.status_label.setText(
                f"Показано: {len(rows)}"
                + (f" (поиск: «{term}»)" if term else "")
            )
        self._rows = list(rows)
        self._fill_table()
        self._on_selection_changed()

    def _fill_table(self) -> None:
        """Раскладывает строки в таблицу."""
        self.table.setRowCount(len(self._rows))
        for row_index, row in enumerate(self._rows):
            values = (
                str(row.get("contract_date") or ""),
                str(row.get("contract_number") or ""),
                type_title(row.get("contract_type")),
                str(row.get("route") or ""),
                str(row.get("driver_name") or ""),
                str(row.get("customer_name") or ""),
                str(row.get("carrier_name") or ""),
                format_money(row.get("price_with_vat")),
                format_saved(row.get("created_at")),
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column != 3:  # маршрут — единственная растягиваемая колонка
                    item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                self.table.setItem(row_index, column, item)

    def current_row(self) -> Optional[Dict[str, Any]]:
        """Выбранный договор (None — ничего не выбрано)."""
        selected = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not selected:
            return None
        index = selected[0].row()
        if 0 <= index < len(self._rows):
            return self._rows[index]
        return None

    def _on_selection_changed(self) -> None:
        self.btn_open_folder.setEnabled(self.current_row() is not None)

    # ---------------------------------------------------------
    # Действия
    # ---------------------------------------------------------
    def _on_open_folder_clicked(self) -> None:
        row = self.current_row()
        if row is None:
            return
        self.open_ride_folder(row)

    def open_ride_folder(self, row: Dict[str, Any]) -> bool:
        """
        Открывает папку рейса в проводнике.

        :return: True, если папка найдена и открыта.
        """
        folder = ride_folder(row)
        if not os.path.isdir(folder):
            logger.warning("Журнал договоров: папка рейса не найдена")
            self.status_label.setText("Папка рейса не найдена — договор ещё не создан")
            QMessageBox.information(
                self, "Журнал договоров",
                "Папка рейса не найдена: по этому договору документ ещё не "
                "создавался (или папку переименовали).",
            )
            return False

        try:
            opened = QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
        except Exception as error:  # noqa: BLE001 — Qt не должен ронять окно
            logger.warning(f"Журнал договоров: папка не открылась ({error})")
            opened = False
        if not opened:
            self.status_label.setText("Не удалось открыть папку")
            return False
        self.status_label.setText("Папка рейса открыта")
        return True

    def _on_export_clicked(self) -> None:
        self.export_rows(self._rows)

    def export_rows(self, rows: List[Dict[str, Any]]) -> Optional[str]:
        """
        Выгружает строки в Excel.

        :return: путь файла или None (отказ/ошибка).
        """
        if not rows:
            self.status_label.setText("Экспортировать нечего — список пуст")
            return None

        suggested = os.path.join(
            str(data_paths.output_dir()),
            f"Журнал_договоров_{datetime.now().strftime('%Y-%m-%d')}.xlsx",
        )
        path, _filter = QFileDialog.getSaveFileName(
            self, "Экспорт журнала договоров", suggested, "Книга Excel (*.xlsx)"
        )
        if not path:
            return None
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        try:
            write_journal_xlsx(path, rows)
        except Exception as error:  # noqa: BLE001 — причина показывается окном
            logger.exception("Журнал договоров: ошибка экспорта")
            QMessageBox.critical(
                self, "Экспорт в Excel",
                "Не удалось сохранить файл:\n"
                f"{error}\n\nЕсли файл открыт в Excel, закройте его и повторите.",
            )
            return None
        logger.info(f"Журнал договоров: экспортировано записей {len(rows)}")
        self.status_label.setText(f"Сохранено в Excel: {os.path.basename(path)}")
        return path


def write_journal_xlsx(path: str, rows: List[Dict[str, Any]]) -> str:
    """
    Пишет журнал в .xlsx (openpyxl).

    Отдельной функцией: экспорт проверяется тестом без окна.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Font

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Договоры"

    headers = [title for title, _ in COLUMNS]
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True)

    for row in rows:
        sheet.append([
            str(row.get("contract_date") or ""),
            str(row.get("contract_number") or ""),
            type_title(row.get("contract_type")),
            str(row.get("route") or ""),
            str(row.get("driver_name") or ""),
            str(row.get("customer_name") or ""),
            str(row.get("carrier_name") or ""),
            row.get("price_with_vat"),
            format_saved(row.get("created_at")),
        ])

    widths = (12, 20, 18, 40, 24, 22, 22, 14, 18)
    from openpyxl.utils import get_column_letter

    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width

    workbook.save(path)
    return path


__all__ = [
    "COLUMNS",
    "ContractsJournalDialog",
    "TYPE_TITLES",
    "format_money",
    "format_saved",
    "ride_folder",
    "type_title",
    "write_journal_xlsx",
]
