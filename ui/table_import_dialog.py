#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Импорт таблицы Excel: выбрать файл → проверить → перенести в форму.

Как это выглядит для оператора
------------------------------
    Файл: Новая таблица (3).xlsx            [+ Выбрать файл…]
    Машин: 6 · точек: 3 · раскладка: определена по файлу
    ┌───┬───────────────────┬──────────────────┬──────────────┬──────────────┐
    │ № │ VIN               │ Марка/Модель     │ Погрузка     │ Выгрузка     │
    │ 1 │ LMGJF3S83T1001403 │ S9 SX Premium    │ Чехов, …     │ ТЕРРА АВТО,… │
    └───┴───────────────────┴──────────────────┴──────────────┴──────────────┘
    Маршрут: Чехов - Пермь, Владимир
    ▸ Колонки файла (раскладка определена по содержимому)
    [x] Запомнить раскладку для таких файлов
                                    [ Отмена ] [ Перенести в форму ]

Почему так
-----------
  * В файлах заказчиков НЕТ шапки, поэтому главный экран — то, что импорт
    ПОНЯЛ: машины, точки и маршрут. Ошибку видно сразу, до переноса.
  * Раскладка определяется по содержимому, но её можно поправить в блоке
    «Колонки файла»; галочка «Запомнить» сохраняет правку для файлов этого
    заказчика (следующий файл разберётся без догадки).
  * Если форма уже заполнена, диалог СПРАШИВАЕТ: заменить данные формы или
    добавить к ним. Молча ничего не перезаписывается.
  * В базу импорт не пишет: данные попадают только в форму, сохранение
    договора — отдельной кнопкой, как и раньше.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from PyQt5.QtGui import QBrush
from PyQt5.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog,
    QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from services.table_import import (
    IMPORT_ROLES,
    ROLE_TITLES,
    TableImportError,
    build_plan,
    detect_roles,
    layout_signature,
    profile_columns,
    read_xlsx,
    roles_are_valid,
)
from services.table_import.directory import load_directory
from services.table_import.layout_store import find_layout, remember_layout
from services.table_import.plan import ImportPlan
from ui import theme
from ui.table_import_apply import (
    MODE_APPEND,
    MODE_CANCEL,
    MODE_REPLACE,
    apply_import_plan,
    existing_vins,
    form_is_filled,
    report_lines,
)
from ui.widgets.table_helpers import _settings  # единый формат QSettings (INI)

logger = logging.getLogger("ui.table_import_dialog")

#: Колонки таблицы машин: оператор проверяет то, что импорт понял.
COL_NUM, COL_VIN, COL_BRAND, COL_LOADING, COL_UNLOADING, COL_WARN = range(6)
HEADERS = ("№", "VIN", "Марка/Модель", "Погрузка", "Выгрузка", "Проверьте")
COLUMN_WIDTHS = (40, 180, 190, 280, 280, 220)

#: Ключ QSettings: папка последнего выбранного файла (не рабочие настройки).
LAST_DIR_KEY = "ui/table_import/last_dir"

#: Файлы, которые принимает диалог.
FILE_FILTER = "Таблицы Excel (*.xlsx *.xlsm)"

#: Длина адреса в ячейке таблицы (полный — в подсказке).
ADDRESS_PREVIEW = 70


class TableImportDialog(QDialog):
    """Окно импорта таблицы Excel с предпросмотром и переносом в форму."""

    def __init__(self, window: Any = None, parent: Optional[QWidget] = None,
                 storage_path: Optional[Any] = None):
        # Родителем может быть только виджет: в тестах окно формы —
        # «заглушка» без Qt, и передавать его в QDialog нельзя.
        parent_widget = parent if parent is not None else None
        if parent_widget is None and isinstance(window, QWidget):
            parent_widget = window
        super().__init__(parent_widget)
        #: Окно, в форму которого переносим (None — только предпросмотр).
        self._window = window if window is not None else parent
        #: Файл сохранённых раскладок (в тестах — свой путь).
        self._storage_path = storage_path

        self._sheet = None
        self._profiles: List[Any] = []
        self._signature = ""
        self._path = ""
        self._plan: Optional[ImportPlan] = None
        self._directory: Optional[List[Any]] = None
        self._layout_known = False
        self._layout_title = ""

        #: {роль: QComboBox} — блок «Колонки файла».
        self._role_combos: Dict[str, QComboBox] = {}

        self.setWindowTitle("Импорт из Excel — перевозимые машины")
        self.resize(1040, 720)
        self._build_ui()

    # ─────────────────────────────────────────────────────────
    # Построение интерфейса
    # ─────────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        """Собирает окно: файл, сводка, таблица, маршрут, колонки, кнопки."""
        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        # ── Строка файла ──
        file_row = QHBoxLayout()
        self.file_label = QLabel("Файл не выбран")
        self.file_label.setObjectName("tableImportFile")
        font = self.file_label.font()
        font.setBold(True)
        self.file_label.setFont(font)
        file_row.addWidget(self.file_label, 1)

        self.choose_button = theme.secondary_button(
            "📂 Выбрать файл…",
            tooltip="Выбрать таблицу Excel с перевозимыми машинами",
        )
        self.choose_button.clicked.connect(self._on_choose_file)
        file_row.addWidget(self.choose_button)
        layout.addLayout(file_row)

        hint = QLabel(
            "Таблицу можно выбрать как есть, без шапки: импорт сам найдёт "
            "колонки с VIN, маркой и местами погрузки/выгрузки."
        )
        hint.setWordWrap(True)
        hint.setEnabled(False)
        layout.addWidget(hint)

        # ── Сводка ──
        self.summary_label = QLabel("")
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        # ── Таблица машин ──
        self.table = QTableWidget(0, len(HEADERS))
        self.table.setHorizontalHeaderLabels(list(HEADERS))
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().setVisible(False)
        for index, width in enumerate(COLUMN_WIDTHS):
            self.table.setColumnWidth(index, width)
        layout.addWidget(self.table, 1)

        # ── Маршрут ──
        route_row = QHBoxLayout()
        route_row.addWidget(QLabel("Маршрут:"))
        self.route_edit = QLineEdit()
        self.route_edit.setPlaceholderText("Чехов, Клин - Краснодар, Тахтамукай")
        route_row.addWidget(self.route_edit, 1)
        layout.addLayout(route_row)

        route_hint = QLabel(
            "Маршрут собран из городов точек и его можно поправить: в форму "
            "уйдёт то, что написано здесь."
        )
        route_hint.setWordWrap(True)
        route_hint.setEnabled(False)
        layout.addWidget(route_hint)

        # ── Замечания импорта ──
        self.problems_label = QLabel("")
        self.problems_label.setWordWrap(True)
        self.problems_label.setVisible(False)
        layout.addWidget(self.problems_label)

        # ── Колонки файла (раскладка) ──
        layout.addWidget(self._build_roles_group())

        # ── Кнопки ──
        buttons = QHBoxLayout()
        self.remember_check = QCheckBox("Запомнить раскладку для таких файлов")
        self.remember_check.setToolTip(
            "Следующую таблицу этого заказчика импорт разберёт по тем же "
            "колонкам, без догадок."
        )
        buttons.addWidget(self.remember_check)
        buttons.addStretch()

        self.cancel_button = theme.secondary_button("Отмена")
        self.cancel_button.clicked.connect(self.reject)
        buttons.addWidget(self.cancel_button)

        self.transfer_button = theme.accent_button(
            "Перенести в форму",
            tooltip="Заполнить «Перевозимые авто» и «Договор» данными из файла",
        )
        self.transfer_button.setEnabled(False)
        self.transfer_button.clicked.connect(self._on_transfer)
        buttons.addWidget(self.transfer_button)
        layout.addLayout(buttons)

    def _build_roles_group(self) -> QGroupBox:
        """
        Блок «Колонки файла»: какие графы файла считаются чем.

        Сворачиваемый: по умолчанию импорт уже определил колонки, и трогать
        здесь ничего не нужно. Открывают, когда файл новый и раскладка
        угадана неверно.
        """
        group = QGroupBox("Колонки файла — определение по содержимому")
        group.setCheckable(True)
        group.setChecked(False)
        grid = QGridLayout(group)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)

        for position, role in enumerate(IMPORT_ROLES):
            row, column = divmod(position, 2)
            label = QLabel(ROLE_TITLES.get(role, role) + ":")
            combo = QComboBox()
            combo.setMinimumWidth(240)
            combo.addItem("— нет —", -1)
            # Слот без lambda: роли перечитываются из всех списков сразу.
            combo.currentIndexChanged.connect(self._on_roles_changed)
            self._role_combos[role] = combo
            grid.addWidget(label, row, column * 2)
            grid.addWidget(combo, row, column * 2 + 1)
        return group

    # ─────────────────────────────────────────────────────────
    # Выбор файла и разбор
    # ─────────────────────────────────────────────────────────

    def _on_choose_file(self) -> None:
        """Диалог выбора файла (папку запоминаем в QSettings)."""
        start_dir = str(_settings().value(LAST_DIR_KEY, "") or "")
        path, _selected = QFileDialog.getOpenFileName(
            self, "Выберите таблицу Excel", start_dir, FILE_FILTER
        )
        if not path:
            logger.info("Импорт таблицы: выбор файла отменён")
            return
        _settings().setValue(LAST_DIR_KEY, str(Path(path).parent))
        self.load_file(path)

    def load_file(self, path: Any) -> bool:
        """
        Читает файл и показывает предпросмотр.

        :return: True, если файл прочитан (даже если данных в нём не нашлось).
        """
        try:
            sheet = read_xlsx(path)
        except TableImportError as exc:
            logger.info("Импорт таблицы: файл не прочитан (%s)", type(exc).__name__)
            self._warn(str(exc))
            return False

        self._sheet = sheet
        self._path = str(path)
        self._profiles = profile_columns(sheet)
        self._signature = layout_signature(self._profiles)

        saved = find_layout(self._signature, sheet.width, self._storage_path)
        if saved is not None and roles_are_valid(
            dict(saved.get("roles") or {}), sheet.width
        ):
            self._layout_known = True
            self._layout_title = str(saved.get("title") or "")
            roles = dict(saved.get("roles") or {})
        else:
            self._layout_known = False
            self._layout_title = ""
            roles = detect_roles(self._profiles)

        self.file_label.setText(f"Файл: {sheet.source}")
        self._fill_roles_box(roles)
        self.remember_check.setChecked(not self._layout_known)
        self._rebuild_plan()
        logger.info(
            "Импорт таблицы: файл прочитан, строк=%s, колонок=%s, "
            "раскладка=%s",
            sheet.height, sheet.width,
            "сохранённая" if self._layout_known else "определена",
        )
        return True

    def _fill_roles_box(self, roles: Dict[str, int]) -> None:
        """Заполняет списки колонок: «— нет —» + по пункту на колонку файла."""
        for role, combo in self._role_combos.items():
            combo.blockSignals(True)
            combo.clear()
            combo.addItem("— нет —", -1)
            for index, profile in enumerate(self._profiles):
                sample = str(getattr(profile, "sample", "") or "")[:45]
                combo.addItem(f"Колонка {index + 1}: {sample or '—'}", index)
            chosen = int(roles.get(role, -1))
            position = combo.findData(chosen)
            combo.setCurrentIndex(position if position >= 0 else 0)
            combo.blockSignals(False)

    def _roles_from_box(self) -> Dict[str, int]:
        """Роли из списков окна: {роль: номер колонки}."""
        roles: Dict[str, int] = {}
        for role, combo in self._role_combos.items():
            data = combo.currentData()
            if isinstance(data, int) and data >= 0:
                roles[role] = data
        return roles

    def _on_roles_changed(self, _index: int = 0) -> None:
        """Оператор поправил раскладку — пересобирает план."""
        if not self._profiles:
            return
        logger.info("Импорт таблицы: раскладка исправлена вручную")
        self._layout_known = False
        self._layout_title = ""
        self._rebuild_plan()

    def _rebuild_plan(self) -> None:
        """Строит план по текущим колонкам и обновляет предпросмотр."""
        if self._sheet is None:
            return

        roles = self._roles_from_box()
        if roles and not roles_are_valid(roles, self._sheet.width):
            self._plan = None
            self._set_problems([
                "Одна и та же колонка выбрана для разных полей — "
                "укажите для каждого поля свою колонку."
            ])
            self._refresh_view()
            return

        if self._directory is None:
            self._directory = load_directory()

        self._plan = build_plan(
            self._sheet,
            roles,
            self._directory,
            signature=self._signature,
            layout_known=self._layout_known,
            layout_title=self._layout_title,
            existing_vins=existing_vins(self._window),
        )
        self._refresh_view()

    # ─────────────────────────────────────────────────────────
    # Предпросмотр
    # ─────────────────────────────────────────────────────────

    def _refresh_view(self) -> None:
        """Показывает план: сводка, таблица машин, маршрут, замечания."""
        plan = self._plan
        if plan is None:
            # Роли противоречат друг другу: замечание уже выставлено в
            # _rebuild_plan, здесь его НЕ стираем.
            self.table.setRowCount(0)
            self.summary_label.setText("Проверьте колонки файла.")
            self.transfer_button.setEnabled(False)
            return

        origin = ("сохранённая раскладка" if plan.layout_known
                  else "раскладка определена по файлу")
        if plan.layout_known and plan.layout_title:
            origin += f" — {plan.layout_title}"
        self.summary_label.setText(
            f"Машин: {plan.vehicle_count()} · точек: {plan.point_count()} · "
            f"{origin}"
        )

        self._fill_table(plan)

        if not self.route_edit.isModified():
            self.route_edit.setText(plan.route)
            self.route_edit.setModified(False)

        self._set_problems(list(plan.problems))
        self.transfer_button.setEnabled(plan.vehicle_count() > 0)

    def _fill_table(self, plan: ImportPlan) -> None:
        """Заполняет таблицу машин (строки с предупреждениями подсвечены)."""
        loadings = list(plan.loadings)
        unloadings = list(plan.unloadings)

        self.table.setRowCount(0)
        for number, vehicle in enumerate(plan.vehicles, start=1):
            row = self.table.rowCount()
            self.table.insertRow(row)
            loading = loadings[vehicle.loading_index - 1] \
                if 0 < vehicle.loading_index <= len(loadings) else None
            unloading = unloadings[vehicle.unloading_index - 1] \
                if 0 < vehicle.unloading_index <= len(unloadings) else None

            values = (
                str(number),
                vehicle.vin,
                vehicle.brand_model,
                self._point_label(loading),
                self._point_label(unloading),
                "; ".join(vehicle.warnings),
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(self._cell_tooltip(column, value, loading, unloading))
                self.table.setItem(row, column, item)

            if vehicle.warnings:
                warn_cell = self.table.item(row, COL_WARN)
                warn_cell.setBackground(QBrush(theme.warning_cell_color()))
                if loading is not None and not loading.found:
                    self.table.item(row, COL_LOADING).setBackground(
                        QBrush(theme.warning_cell_color())
                    )
                if unloading is not None and not unloading.found:
                    self.table.item(row, COL_UNLOADING).setBackground(
                        QBrush(theme.warning_cell_color())
                    )

    @staticmethod
    def _cell_tooltip(column: int, value: str, loading: Any,
                      unloading: Any) -> str:
        """Подсказка ячейки: полный адрес точки и её источник."""
        if column == COL_LOADING and loading is not None:
            return TableImportDialog._point_tooltip(loading)
        if column == COL_UNLOADING and unloading is not None:
            return TableImportDialog._point_tooltip(unloading)
        return value

    @staticmethod
    def _point_tooltip(point: Any) -> str:
        parts = [str(point.address or point.raw or "")]
        if point.found:
            parts.append(f"найдено в справочнике: {point.how}")
        else:
            parts.append("НЕ найдено в справочнике — проверьте адрес")
        return "\n".join(part for part in parts if part)

    @staticmethod
    def _point_label(point: Any) -> str:
        """Подпись точки в таблице: «Чехов, <адрес>» или предупреждение."""
        if point is None:
            return ""
        if not point.found:
            return f"⚠ {point.raw}"
        address = str(point.address or point.raw or "")
        if len(address) > ADDRESS_PREVIEW:
            address = address[:ADDRESS_PREVIEW] + "…"
        name = str(point.name or point.city or "").strip()
        return f"{name}, {address}" if name else address

    def _set_problems(self, problems: List[str]) -> None:
        """
        Показывает замечания импорта (не ошибки: перенос от них не блокируется).

        Внимание оператора нужно там, где данные могут быть неверны:
        ненайденные адреса, повторы VIN, сдвинутая раскладка.
        """
        text = "\n".join(f"• {problem}" for problem in problems)
        self.problems_label.setText(text)
        self.problems_label.setStyleSheet(theme.warning_text_qss() if text else "")
        self.problems_label.setVisible(bool(text))

    # ─────────────────────────────────────────────────────────
    # Перенос в форму
    # ─────────────────────────────────────────────────────────

    def _on_transfer(self) -> None:
        """Переносит план в форму (задав вопрос, если форма не пуста)."""
        if self._plan is None or self._plan.is_empty:
            return

        mode = MODE_REPLACE
        if self._window is not None and form_is_filled(self._window):
            mode = self._ask_mode()
            if mode == MODE_CANCEL:
                logger.info("Импорт таблицы: перенос отменён оператором")
                return

        if self.remember_check.isChecked() and self._sheet is not None:
            remember_layout(
                self._signature,
                self._sheet.width,
                self._roles_from_box(),
                title=self._file_title(),
                path=self._storage_path,
            )

        report = apply_import_plan(
            self._window,
            self._plan,
            replace=(mode == MODE_REPLACE),
            route=self.route_edit.text().strip(),
        )
        logger.info(
            "Импорт таблицы перенесён: режим=%s, машин=%s, замечаний=%s",
            report.get("mode"), report.get("vehicles"),
            len(report.get("problems") or ()),
        )
        self._show_summary(report)
        self.accept()

    def _ask_mode(self) -> str:
        """
        Спрашивает, что делать с уже заполненной формой.

        Три кнопки вместо «Да/Нет»: оператору нужно видеть оба варианта и
        иметь возможность отказаться.
        """
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle("Форма уже заполнена")
        box.setText(
            "В форме уже есть машины или точки маршрута.\n\n"
            "Что сделать с данными из файла?"
        )
        replace = box.addButton("Заменить данные формы", QMessageBox.AcceptRole)
        append = box.addButton("Добавить к заполненному", QMessageBox.ActionRole)
        box.addButton("Отмена", QMessageBox.RejectRole)
        box.exec_()

        clicked = box.clickedButton()
        if clicked is replace:
            return MODE_REPLACE
        if clicked is append:
            return MODE_APPEND
        return MODE_CANCEL

    def _show_summary(self, report: Dict[str, Any]) -> None:
        """Итоговое окно: что перенесено и что стоит проверить."""
        lines = [
            f"Данные перенесены в форму ({report.get('mode_title', '')}).",
            "",
            *report_lines(report),
            "",
            "В базу ничего не записано: договор сохраняется кнопкой "
            "«Сохранить в базу».",
        ]
        QMessageBox.information(self, "Импорт из Excel", "\n".join(lines))

    def _warn(self, text: str) -> None:
        """Сообщение об ошибке чтения файла."""
        QMessageBox.warning(self, "Импорт из Excel", text)

    def _file_title(self) -> str:
        """Короткое название раскладки — имя файла без расширения."""
        return Path(self._path).stem if self._path else ""


__all__ = ["FILE_FILTER", "HEADERS", "LAST_DIR_KEY", "TableImportDialog"]
