#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Импорт таблицы Excel: выбрать файл → проверить → поправить, если понял не так
→ перенести в форму.

Как это выглядит для оператора
------------------------------
    Файл: Новая таблица (1).xlsx            [+ Выбрать файл…]
    Машин: 2 · точек: 2 · раскладка определена по файлу
    Погрузка: Белый Раст   →   Выгрузка: ООО АК «Юг-Авто»
    [⇄ Поменять местами погрузку и выгрузку]
    ┌───┬───────────────────┬──────────────┬─────────────────┬──────────────┐
    │ № │ VIN               │ Марка/Модель │ Погрузка        │ Выгрузка     │
    └───┴───────────────────┴──────────────┴─────────────────┴──────────────┘
    Маршрут: Белый Раст - Адыгея
    Какая колонка что значит
    ┌─────────┬──────────────────────────────────┬───────────────────┐
    │ Колонка │ Пример значения                  │ Что это           │
    │ 1       │ 26.11.2026                       │ [Дата ▾]          │
    │ 5       │ JMR-A171                         │ [— пропустить —▾] │
    │ 6       │ ТЛЦ "Белый Раст", …              │ [Место погрузки ▾]│
    └─────────┴──────────────────────────────────┴───────────────────┘
    [x] Запомнить раскладку для таких файлов
                                    [ Отмена ] [ Перенести в форму ]

Почему так
-----------
  * В большинстве файлов заказчиков шапки нет, поэтому раскладка
    определяется по содержимому; если шапка есть — роли берутся из подписей
    («Пункт погрузки», «Пункт разгрузки»…). Но даже догадка без шапки бывает
    НЕВЕРНОЙ — и тогда оператору нужен быстрый способ поправить её руками,
    а не искать «колонку 5» в списке.
  * Главная правка — направление: «Белый Раст» у заказчика почти всегда
    ПОГРУЗКА, а салон — выгрузка. Поэтому кнопка «⇄ Поменять местами»
    переставляет две колонки одним нажатием.
  * Карта колонок показывает РЯДОМ с каждым номером пример значения из файла
    и выбор «что это»: понятно, не листая номера.
  * После любой ручной правки галочка «Запомнить раскладку» включается сама:
    следующая таблица этого заказчика разберётся уже правильно.
  * Если форма уже заполнена, диалог СПРАШИВАЕТ: заменить данные формы или
    добавить к ним. В базу импорт не пишет — данные попадают в форму,
    сохранение договора отдельной кнопкой, как и раньше.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QBrush
from PyQt5.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog,
    QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from services.table_import import (
    IMPORT_ROLES,
    ROLE_TITLES,
    TableImportError,
    build_plan,
    detect_sheet_roles,
    find_header,
    layout_signature,
    profile_columns,
    read_xlsx,
    roles_are_valid,
)
from services.table_import.columns import (
    ROLE_LOADING,
    ROLE_UNLOADING,
    saved_layout_conflicts_with_header,
    saved_layout_is_stale,
)
from services.table_import.directory import load_directory
from services.table_import.layout_ai import (
    layout_ambiguity,
    merge_roles,
    suggest_roles,
)
from services.table_import.layout_store import (
    find_layout,
    remember_layout,
)
from services.table_import.plan import ImportPlan
from ui import theme
from services.table_import.source_files import register_import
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

#: Колонки карты «какая колонка что значит»: номер, пример, смысл.
MAP_COL_NUMBER, MAP_COL_SAMPLE, MAP_COL_ROLE = range(3)
MAP_HEADERS = ("Колонка", "Пример значения", "Что это")
MAP_COLUMN_WIDTHS = (70, 520, 260)

#: Ключ QSettings: папка последнего выбранного файла (не рабочие настройки).
LAST_DIR_KEY = "ui/table_import/last_dir"

#: Файлы, которые принимает диалог.
FILE_FILTER = "Таблицы Excel (*.xlsx *.xlsm)"

#: Длина адреса в ячейке таблицы (полный — в подсказке).
ADDRESS_PREVIEW = 70
#: Длина примера значения в карте колонок.
SAMPLE_PREVIEW = 90
#: Выше этого карта колонок прокручивается.
MAP_MAX_HEIGHT = 180

#: Пункт «колонка не нужна» в карте колонок.
NO_ROLE_TITLE = "— пропустить —"


class TableImportDialog(QDialog):
    """Окно импорта таблицы Excel с предпросмотром и правкой раскладки."""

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
        #: Строка шапки прочитанного листа (-1 — шапки нет).
        self._header_row = -1
        self._path = ""
        self._plan: Optional[ImportPlan] = None
        self._directory: Optional[List[Any]] = None
        self._layout_known = False
        self._layout_title = ""
        #: Пояснения к строке файла: подсказка ИИ и пометка об устаревшей раскладке.
        self._ai_note = ""
        self._stale_note = ""

        #: {номер колонки файла: QComboBox «что это»} — карта колонок.
        self._map_combos: Dict[int, QComboBox] = {}

        self.setWindowTitle("Импорт из Excel — перевозимые машины")
        self.resize(1040, 780)
        self._build_ui()

    # ─────────────────────────────────────────────────────────
    # Построение интерфейса
    # ─────────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        """Собирает окно: файл, сводка, таблица, маршрут, карта, кнопки."""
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
            "колонки с VIN, маркой и местами погрузки/выгрузки. Если шапка "
            "есть («Пункт погрузки», «Пункт разгрузки»…), роли колонок "
            "берутся из неё."
        )
        hint.setWordWrap(True)
        hint.setEnabled(False)
        layout.addWidget(hint)

        # ── Сводка ──
        self.summary_label = QLabel("")
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        # ── Что распознано как направление + быстрая перестановка ──
        points_row = QHBoxLayout()
        self.points_label = QLabel("")
        self.points_label.setWordWrap(True)
        points_row.addWidget(self.points_label, 1)

        self.swap_button = theme.secondary_button(
            "⇄ Поменять местами погрузку и выгрузку",
            tooltip="Нажать, если импорт перепутал направление: например, "
                    "«Белый Раст» должен быть погрузкой, а салон — выгрузкой",
        )
        self.swap_button.clicked.connect(self._on_swap_clicked)
        self.swap_button.setEnabled(False)
        points_row.addWidget(self.swap_button)
        layout.addLayout(points_row)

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

        # ── Карта колонок ──
        layout.addWidget(self._build_columns_group())

        # ── Кнопки ──
        buttons = QHBoxLayout()
        self.remember_check = QCheckBox("Запомнить раскладку для таких файлов")
        self.remember_check.setToolTip(
            "Следующую таблицу этого заказчика импорт разберёт по тем же "
            "колонкам, без догадок."
        )
        buttons.addWidget(self.remember_check)

        # Новые точки выгрузки из файла заводим в справочник адресов: без
        # этого в договор и в ЭТрН попадает «чужое» юрлицо, а салон с
        # реквизитами (ИНН, КПП, структурированный адрес) так и не появляется.
        # Снятая галочка оставляет прежнее поведение — только форма.
        self.salon_check = QCheckBox(
            "Добавлять новые салоны в справочник адресов"
        )
        self.salon_check.setChecked(True)
        self.salon_check.setToolTip(
            "Точки, которых нет в справочнике, будут добавлены с "
            "наименованием из файла; ИНН и разбор адреса — из DaData."
        )
        buttons.addWidget(self.salon_check)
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

    def _build_columns_group(self) -> QGroupBox:
        """
        Карта колонок: «номер — пример значения — что это».

        Смысл колонки выбирается В СТРОКЕ рядом с её примером, поэтому
        оператору не нужно держать в голове, что «Колонка 5» — это JMR-A171.
        Показываются только колонки с данными; если файл поменялся, набор
        строк пересобирается.
        """
        group = QGroupBox("Какая колонка что значит")
        group_layout = QVBoxLayout(group)
        group_layout.setSpacing(4)

        hint = QLabel(
            "Если импорт понял не так — поправьте здесь. "
            "«Погрузку» и «выгрузку» можно поменять местами кнопкой ⇄ выше."
        )
        hint.setWordWrap(True)
        hint.setEnabled(False)
        group_layout.addWidget(hint)

        self.columns_table = QTableWidget(0, len(MAP_HEADERS))
        self.columns_table.setHorizontalHeaderLabels(list(MAP_HEADERS))
        self.columns_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.columns_table.verticalHeader().setVisible(False)
        self.columns_table.setSelectionMode(QAbstractItemView.NoSelection)
        for index, width in enumerate(MAP_COLUMN_WIDTHS):
            self.columns_table.setColumnWidth(index, width)
        self.columns_table.setMaximumHeight(MAP_MAX_HEIGHT)
        group_layout.addWidget(self.columns_table)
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
        self._header_row, header_roles = find_header(sheet)

        saved = find_layout(self._signature, sheet.width, self._storage_path)
        saved_roles = dict(saved.get("roles") or {}) if saved else {}
        # Проверяем ЛЮБУЮ сохранённую раскладку, не только старую по версии:
        # ошибочные роли могла сохранить и версия 2 (подсказка ИИ на адресных
        # колонках, 08.12.2026). Противоречие содержимому — пересчитываем.
        stale = bool(saved_roles) and (
            saved_layout_is_stale(saved_roles, self._profiles)
            or saved_layout_conflicts_with_header(
                saved_roles,
                int(saved.get("version") or 0) if saved else 0,
                header_roles,
            )
        )
        if saved is not None and not stale and roles_are_valid(
            saved_roles, sheet.width
        ):
            self._layout_known = True
            self._layout_title = str(saved.get("title") or "")
            roles = saved_roles
            self._ai_note = ""
            self._stale_note = ""
        else:
            self._layout_known = False
            self._layout_title = ""
            self._stale_note = (
                "сохранённая раскладка устарела — колонки пересчитаны"
                if stale else ""
            )
            roles = detect_sheet_roles(sheet, self._profiles)
            if not header_roles:
                # Шапка уже назвала роли: уточнять их у ИИ незачем, а
                # «дописать» дату выдачи паспорта вместо даты рейса он мог.
                roles = self._apply_ai_layout(sheet, roles)
            else:
                self._ai_note = ""

        label = f"Файл: {sheet.source}"
        for note in (self._ai_note, self._stale_note):
            if note:
                label = f"{label} · {note}"
        self.file_label.setText(label)
        self._fill_columns_map(roles)
        self.remember_check.setChecked(not self._layout_known)
        self._rebuild_plan()
        logger.info(
            "Импорт таблицы: файл прочитан, строк=%s, колонок=%s, "
            "раскладка=%s",
            sheet.height, sheet.width,
            "сохранённая" if self._layout_known else "определена",
        )
        return True

    # ─────────────────────────────────────────────────────────
    # Карта колонок
    # ─────────────────────────────────────────────────────────

    def _apply_ai_layout(self, sheet: Any,
                         roles: Dict[str, int]) -> Dict[str, int]:
        """
        Спорная раскладка: спрашиваем GigaChat, правила остаются базой.

        Вызывается ТОЛЬКО когда правил не хватает (`layout_ambiguity`) и
        только для файла без сохранённой раскладки. Ответ проверяется
        (`layout_ai.parse_roles`): не прошёл — остаются правила, оператор
        ничего не замечает, кроме обычного предпросмотра.
        """
        reason = layout_ambiguity(self._profiles)
        if not reason:
            self._ai_note = ""
            return roles
        hint = suggest_roles(sheet)
        if hint is None:
            self._ai_note = ""
            return roles
        logger.info("Импорт таблицы: раскладка подсказана ИИ (%s)", reason)
        self._ai_note = hint.note
        return merge_roles(roles, hint.roles)

    def _fill_columns_map(self, roles: Dict[str, int]) -> None:
        """
        Заполняет карту колонок по текущим ролям.

        Показываются только колонки, в которых есть значения: пустые графы
        оператору не нужны и только удлиняют список.
        """
        by_index = {index: role for role, index in roles.items()}
        self._map_combos = {}

        self.columns_table.setRowCount(0)
        for index, profile in enumerate(self._profiles):
            if not getattr(profile, "filled", 0):
                continue
            row = self.columns_table.rowCount()
            self.columns_table.insertRow(row)

            number = QTableWidgetItem(str(index + 1))
            number.setTextAlignment(Qt.AlignCenter)
            self.columns_table.setItem(row, MAP_COL_NUMBER, number)

            sample = str(getattr(profile, "sample", "") or "")
            if len(sample) > SAMPLE_PREVIEW:
                sample = sample[:SAMPLE_PREVIEW] + "…"
            sample_item = QTableWidgetItem(sample)
            sample_item.setToolTip(str(getattr(profile, "sample", "") or ""))
            self.columns_table.setItem(row, MAP_COL_SAMPLE, sample_item)

            combo = QComboBox()
            combo.addItem(NO_ROLE_TITLE, "")
            for role in IMPORT_ROLES:
                combo.addItem(ROLE_TITLES.get(role, role), role)
            chosen = by_index.get(index, "")
            position = combo.findData(chosen)
            combo.blockSignals(True)
            combo.setCurrentIndex(position if position >= 0 else 0)
            combo.blockSignals(False)
            # Слот без lambda: смысл колонки перечитывается из всей карты.
            combo.currentIndexChanged.connect(self._on_map_changed)
            self.columns_table.setCellWidget(row, MAP_COL_ROLE, combo)
            self._map_combos[index] = combo

        self.columns_table.setColumnWidth(MAP_COL_SAMPLE, 520)

    def _roles_from_map(self) -> Dict[str, int]:
        """
        Роли из карты колонок: {роль: номер колонки}.

        Если одно и то же поле выбрано у двух колонок, побеждает ЛЕВАЯ, а
        повтор виден в `_duplicate_roles` — молча терять колонку нельзя.
        """
        roles: Dict[str, int] = {}
        for index in sorted(self._map_combos):
            role = self._map_combos[index].currentData()
            if isinstance(role, str) and role and role not in roles:
                roles[role] = index
        return roles

    def _duplicate_roles(self) -> List[str]:
        """Роли, выбранные у нескольких колонок (их надо назвать оператору)."""
        seen = set()
        duplicates: List[str] = []
        for index in sorted(self._map_combos):
            role = self._map_combos[index].currentData()
            if not isinstance(role, str) or not role:
                continue
            if role in seen:
                duplicates.append(role)
            else:
                seen.add(role)
        return duplicates

    def _on_map_changed(self, _index: int = 0) -> None:
        """Оператор изменил смысл колонки — пересобирает план."""
        if not self._profiles:
            return
        logger.info("Импорт таблицы: раскладка исправлена вручную")
        self._mark_manual_change()
        self._rebuild_plan()

    def _on_swap_clicked(self) -> None:
        """
        Меняет местами погрузку и выгрузку.

        Самый частый случай: заказчик пишет «Белый Раст» в колонке выгрузки,
        хотя машины со склада ВЫЕЗЖАЮТ. Одно нажатие — и направление верное,
        а галочка «Запомнить» сохранит это для следующих файлов.
        """
        roles = self._roles_from_map()
        loading = roles.pop(ROLE_LOADING, None)
        unloading = roles.pop(ROLE_UNLOADING, None)
        if loading is None and unloading is None:
            self._set_problems([
                "В файле не нашлись места погрузки и выгрузки — менять нечего. "
                "Укажите их в карте колонок ниже."
            ])
            return

        if loading is not None:
            roles[ROLE_UNLOADING] = loading
        if unloading is not None:
            roles[ROLE_LOADING] = unloading

        logger.info("Импорт таблицы: погрузка и выгрузка поменяны местами")
        self._mark_manual_change()
        self._fill_columns_map(roles)
        self._rebuild_plan()

    def _mark_manual_change(self) -> None:
        """
        Отмечает, что раскладку поправили руками.

        Галочка «Запомнить» включается сама: если оператор потратил время на
        правку, следующая таблица того же заказчика должна разбираться уже
        правильно — иначе правку придётся повторять каждый раз.
        """
        self._layout_known = False
        self._layout_title = ""
        if not self.remember_check.isChecked():
            self.remember_check.setChecked(True)

    def _rebuild_plan(self) -> None:
        """Строит план по текущим колонкам и обновляет предпросмотр."""
        if self._sheet is None:
            return

        roles = self._roles_from_map()
        duplicates = self._duplicate_roles()
        if duplicates:
            titles = ", ".join(ROLE_TITLES.get(role, role) for role in duplicates)
            self._plan = None
            self._set_problems([
                f"«{titles}» выбрано у двух колонок — оставьте это поле "
                f"только у одной колонки."
            ])
            self._refresh_view()
            return

        if roles and not roles_are_valid(roles, self._sheet.width):
            self._plan = None
            self._set_problems([
                "Одно и то же значение выбрано у двух колонок — "
                "для каждого поля укажите свою колонку."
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
            header_row=self._header_row,
        )
        self._refresh_view()

    # ─────────────────────────────────────────────────────────
    # Предпросмотр
    # ─────────────────────────────────────────────────────────

    def _refresh_view(self) -> None:
        """Показывает план: сводка, направление, машины, маршрут, замечания."""
        plan = self._plan
        if plan is None:
            # Роли противоречат друг другу: замечание уже выставлено в
            # _rebuild_plan, здесь его НЕ стираем.
            self.table.setRowCount(0)
            self.summary_label.setText("Проверьте, что где в колонках файла.")
            self.points_label.setText("")
            self.transfer_button.setEnabled(False)
            self.swap_button.setEnabled(False)
            return

        if plan.layout_known:
            origin = "сохранённая раскладка"
        elif plan.header_row >= 0:
            origin = "раскладка определена по шапке таблицы"
        else:
            origin = "раскладка определена по файлу"
        if plan.layout_known and plan.layout_title:
            origin += f" — {plan.layout_title}"
        self.summary_label.setText(
            f"Машин: {plan.vehicle_count()} · точек: {plan.point_count()} · "
            f"{origin}"
        )
        self.points_label.setText(self._direction_text(plan))

        self._fill_table(plan)

        if not self.route_edit.isModified():
            self.route_edit.setText(plan.route)
            self.route_edit.setModified(False)

        self._set_problems(list(plan.problems))
        self.transfer_button.setEnabled(plan.vehicle_count() > 0)
        self.swap_button.setEnabled(plan.point_count() > 0)

    @staticmethod
    def _direction_text(plan: ImportPlan) -> str:
        """
        Одна строка «куда откуда»: по ней сразу видно, верно ли направление.

        В скобках — сколько точек, если их несколько.
        """
        def titles(points: Any) -> str:
            names = [(point.name or point.city or point.raw)
                     for point in points]
            names = [name for name in names if name]
            if not names:
                return "—"
            unique = list(dict.fromkeys(names))
            text = ", ".join(unique[:3])
            if len(unique) > 3:
                text += f" и ещё {len(unique) - 3}"
            return text

        return (f"Погрузка: {titles(plan.loadings)}   →   "
                f"Выгрузка: {titles(plan.unloadings)}")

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
                self._roles_from_map(),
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
        # Исходный файл — источник данных рейса. Запоминаем его: при создании
        # договора и ЭТрН он будет скопирован рядом с документами (ETRN-61).
        register_import(self._path)
        salon_report = self._save_salons()
        self._show_summary(report, salon_report)
        self.accept()

    def _save_salons(self):
        """
        Заводит новые точки в справочнике адресов (если галочка включена).

        Сеть (DaData) может тормозить — курсор ожидания честнее «замершего»
        диалога. Сбой справочника не отменяет уже выполненный перенос в форму.
        """
        if not self.salon_check.isChecked() or self._plan is None:
            return None
        from PyQt5.QtWidgets import QApplication

        from services.table_import.salons import save_plan_points

        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            return save_plan_points(self._plan)
        except Exception:  # noqa: BLE001 — импорт уже состоялся
            logger.exception("Импорт таблицы: справочник адресов не обновлён")
            return None
        finally:
            QApplication.restoreOverrideCursor()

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

    def _show_summary(self, report: Dict[str, Any],
                      salon_report: Any = None) -> None:
        """Итоговое окно: что перенесено, что записано в справочник, что проверить."""
        lines = [
            f"Данные перенесены в форму ({report.get('mode_title', '')}).",
            "",
            *report_lines(report),
        ]
        if salon_report is not None:
            extra = salon_report.summary_lines()
            if extra:
                lines.extend(["", *extra])
            lines.extend([
                "",
                "Записи справочника адресов пополнились только новыми "
                "точками из файла; договор сохраняется кнопкой "
                "«Сохранить в базу».",
            ])
        else:
            lines.extend([
                "",
                "В базу ничего не записано: договор сохраняется кнопкой "
                "«Сохранить в базу».",
            ])
        QMessageBox.information(self, "Импорт из Excel", "\n".join(lines))

    def _warn(self, text: str) -> None:
        """Сообщение об ошибке чтения файла."""
        QMessageBox.warning(self, "Импорт из Excel", text)

    def _file_title(self) -> str:
        """Короткое название раскладки — имя файла без расширения."""
        return Path(self._path).stem if self._path else ""


__all__ = [
    "FILE_FILTER",
    "HEADERS",
    "LAST_DIR_KEY",
    "MAP_HEADERS",
    "TableImportDialog",
]
