#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Окно «Проверка справочника адресов»: дубли, наименование в адресе, города.

Зачем
-----
Справочник адресов оператора — 618 записей, собранных импортами файлов
дилеров (Гаки, Джитуры, result.xlsx). После этих импортов в рабочей базе
оставались дефекты: в графе адреса — наименование юрлица («ООО «АВТОЮГ
СТАВРОПОЛЬ»»), города вида «санкт-» и «Оренбургская», дубли адресов.
Из-за них договор печатается с мусором, а точка не находится при импорте
таблицы заказчика.

Проверка ТОЛЬКО ЧИТАЕТ: ничего не правит и не удаляет. Оператор видит, что
именно не так, и решает сам (правит в карточке или удаляет). Слияние
дублей — отдельная задача: это изменение данных, его нельзя делать молча.

Правила проверки живут в `db/crud/addresses.py::audit_addresses`
(там же дубли по нормализованному адресу: индекс, регистр, пунктуация не
делают адрес другим). Окно лишь показывает результат.
"""

import logging
from typing import Any, Dict, List, Tuple

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from db.crud.addresses import audit_addresses
from ui import theme

logger = logging.getLogger("ui.address_book_audit")

#: Заголовки таблицы проблем.
COLUMNS = (
    ("Проблема", 200),
    ("Запись", 160),
    ("Что именно", 0),
)

#: Сколько проблем показывать в таблице (остальное — только в счётчике).
MAX_ROWS = 200

#: Порядок категорий в отчёте и их названия.
CATEGORY_TITLES = (
    ("duplicates", "Дубли адресов"),
    ("name_in_address", "Наименование в адресе"),
    ("empty_address", "Пустой адрес"),
    ("empty_city", "Нет города"),
    ("suspicious_city", "Сомнительный город"),
)


def audit_problems(audit: Dict[str, Any]) -> List[Tuple[str, str, str]]:
    """
    Проблемы отчёта → строки таблицы: (категория, запись, подробности).

    Отдельной функцией, чтобы тест мог проверить раскладку без окна.
    """
    problems: List[Tuple[str, str, str]] = []

    for item in audit.get("duplicates") or []:
        ids = ", ".join(str(value) for value in item.get("ids") or [])
        point = "погрузка" if item.get("point_type") == "loading" else "выгрузка"
        problems.append((
            "Дубли адресов",
            ids,
            f"{item.get('address', '')} ({point}, записей: {item.get('count', 0)})",
        ))

    for item in audit.get("name_in_address") or []:
        problems.append((
            "Наименование в адресе",
            str(item.get("id", "")),
            str(item.get("address", "")),
        ))

    for address_id in audit.get("empty_address") or []:
        problems.append(("Пустой адрес", str(address_id), ""))

    for item in audit.get("empty_city") or []:
        problems.append((
            "Нет города",
            str(item.get("id", "")),
            str(item.get("address", "")),
        ))

    for item in audit.get("suspicious_city") or []:
        problems.append((
            "Сомнительный город",
            str(item.get("id", "")),
            f"«{item.get('city', '')}» — {item.get('reason', '')}",
        ))

    return problems


def summary_text(audit: Dict[str, Any]) -> str:
    """Строка «Записей N · дублей X · …» для шапки окна."""
    total = int(audit.get("total") or 0)
    parts = [
        f"Записей {total}",
        f"дублей {int(audit.get('duplicates_count') or 0)}",
        f"наименование в адресе {int(audit.get('name_in_address_count') or 0)}",
        f"без города {int(audit.get('empty_city_count') or 0)}",
        f"сомнительный город {int(audit.get('suspicious_city_count') or 0)}",
        f"пустой адрес {int(audit.get('empty_address_count') or 0)}",
    ]
    return " · ".join(parts)


class AddressBookAuditDialog(QDialog):
    """Окно проверки справочника адресов (только чтение)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Проверка справочника адресов")
        self.resize(900, 560)
        self.setMinimumSize(680, 420)

        #: Последний отчёт (см. db.crud.addresses.audit_addresses).
        self.audit: Dict[str, Any] = {}

        self._build_ui()
        self.reload()

    # ---------------------------------------------------------
    # Построение
    # ---------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        self.summary_label = QLabel("", self)
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        self.hint_label = QLabel(
            "Проверка только читает справочник. Исправлять записи — в карточке "
            "адреса; дубли по этой проверке не удаляются.",
            self,
        )
        self.hint_label.setWordWrap(True)
        layout.addWidget(self.hint_label)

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
                self.table.horizontalHeader().setSectionResizeMode(
                    index, QHeaderView.Stretch
                )
        layout.addWidget(self.table, 1)

        bottom = QHBoxLayout()
        self.status_label = QLabel("", self)
        bottom.addWidget(self.status_label, 1)

        self.btn_reload = theme.secondary_button(
            "Обновить", tooltip="Перечитать справочник и пересобрать отчёт"
        )
        self.btn_reload.clicked.connect(self.reload)
        bottom.addWidget(self.btn_reload)

        self.btn_close = theme.secondary_button("Закрыть")
        self.btn_close.clicked.connect(self.reject)
        bottom.addWidget(self.btn_close)

        layout.addLayout(bottom)

    # ---------------------------------------------------------
    # Данные
    # ---------------------------------------------------------
    def reload(self) -> None:
        """Перечитывает справочник и заполняет таблицу."""
        try:
            self.audit = audit_addresses()
        except Exception as error:  # noqa: BLE001 — окно не должно падать
            logger.exception("Проверка справочника: не удалось прочитать данные")
            self.audit = {}
            self.summary_label.setText("Не удалось проверить справочник")
            self.table.setRowCount(0)
            QMessageBox.critical(
                self, "Проверка справочника",
                "Не удалось прочитать справочник адресов:\n"
                f"{error}",
            )
            return

        self.summary_label.setText(summary_text(self.audit))
        problems = audit_problems(self.audit)
        self._fill_table(problems)
        if problems:
            self.status_label.setText(
                f"Показано проблем: {len(problems)}"
                + (" (счётчики — в шапке)" if len(problems) > MAX_ROWS else "")
            )
        else:
            self.status_label.setText(
                "Проблем не найдено: адреса, наименования и города в порядке."
            )
        logger.info(
            "Проверка справочника: проблем %s из %s записей",
            len(problems), self.audit.get("total", 0),
        )

    def _fill_table(self, problems: List[Tuple[str, str, str]]) -> None:
        shown = problems[:MAX_ROWS]
        self.table.setRowCount(len(shown))
        for row_index, (category, record, detail) in enumerate(shown):
            for column, value in enumerate((category, record, detail)):
                item = QTableWidgetItem(value)
                if column != 2:
                    item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                self.table.setItem(row_index, column, item)


__all__ = [
    "CATEGORY_TITLES",
    "COLUMNS",
    "MAX_ROWS",
    "AddressBookAuditDialog",
    "audit_problems",
    "summary_text",
]
