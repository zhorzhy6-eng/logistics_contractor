#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Диалог справочника адресов погрузки/выгрузки.

Справочник выгрузки (point_type='unloading') — это справочник САЛОНОВ
(ШАГ FIX-2.2): у записи есть код салона (JMR-Axxx), наименование юр. лица,
ИНН и город. Из него грузополучатель заявки берётся целиком: наименование
идёт из графы «Юр. Лицо», адрес — из графы «Адрес доставки автомобилей».

Позволяет выбирать, добавлять, редактировать и удалять адреса.
Поддерживает импорт из Excel-файла (графы ищутся по заголовкам — см.
db.database.read_salons_rows).

Сортировка: включена по клику на заголовок, при загрузке — по алфавиту.

Ширины колонок (ШАГ FIX-5, уточнено в ШАГЕ FIX-6/D): ВСЕ колонки можно
тянуть мышью — ID 60, Код 100, Наименование 220, Город 140, Адрес 380,
«Использован» 90; раскладка запоминается в QSettings и восстанавливается
при следующем открытии, а длинный текст ячейки виден целиком во
всплывающей подсказке.

В connect — только методы и слоты, без lambda: lambda, захватывающая окно,
создаёт цикл ссылок Python ↔ Qt.
"""

import logging
from typing import Dict, Any, Optional, List

from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QTableWidget, QTableWidgetItem,
    QMessageBox, QLineEdit, QAbstractItemView, QFormLayout, QFileDialog,
)
from PyQt5.QtCore import Qt, QTimer

from db.database import (
    get_addresses, save_address, update_address, delete_address,
    import_addresses_from_list, count_addresses, read_salons_rows,
)

from ui import theme
from ui.widgets.table_helpers import (
    MODE_FIXED,
    install_tooltip_on_table, save_column_widths, setup_point_table,
)

logger = logging.getLogger("ui.address_book_dialog")

#: Колонки таблицы справочника: код, наименование салона, город, адрес, счётчик.
COL_ID = 0
COL_CODE = 1
COL_SALON_NAME = 2
COL_SALON_CITY = 3
COL_ADDRESS = 4
COL_USAGE = 5

#: Поля салона, которые диалог хранит и возвращает наружу.
SALON_FIELDS = ("salon_name", "salon_code", "salon_inn", "salon_city")

#: Режимы и ширины колонок таблицы справочника (ШАГ FIX-6, часть D).
#: ВСЕ колонки — Interactive: оператор тянет границу мышью, и ширина
#: запоминается. Раньше наименование и адрес были Stretch, а остальные —
#: по содержимому: такую колонку Qt пересчитывает сам, и ручная правка
#: (а с ней и сохранение раскладки) не работала (см. ШАГ FIX-5).
COLUMNS_CONFIG = (
    (COL_ID, MODE_FIXED, 60),
    (COL_CODE, MODE_FIXED, 100),
    (COL_SALON_NAME, MODE_FIXED, 220),
    (COL_SALON_CITY, MODE_FIXED, 140),
    (COL_ADDRESS, MODE_FIXED, 380),
    (COL_USAGE, MODE_FIXED, 90),
)

#: Нижние границы ширин: ниже этих значений колонка не сжимается —
#: шапка не «схлопывается» до «Наиме», «Адре».
COLUMN_MINIMUMS = {
    COL_ID: 50,
    COL_CODE: 90,
    COL_SALON_NAME: 150,
    COL_SALON_CITY: 110,
    COL_ADDRESS: 200,
    COL_USAGE: 80,
}

#: Ключ QSettings для раскладки колонок справочника.
WIDTHS_KEY = "ui/address_book_dialog/columns"


class EditAddressDialog(QDialog):
    """Диалог добавления/редактирования одной записи справочника."""

    def __init__(self, address: str = "", date: str = "", time_window: str = "",
                 salon_name: str = "", salon_code: str = "",
                 salon_inn: str = "", salon_city: str = "",
                 title: str = "Адрес", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(500)

        layout = QVBoxLayout(self)

        form = QFormLayout()
        self.address_edit = QLineEdit(address)
        self.address_edit.setPlaceholderText("Полный адрес")
        form.addRow("Адрес *:", self.address_edit)

        # ── Поля салона (ШАГ FIX-2.2) ──
        self.salon_code_edit = QLineEdit(salon_code)
        self.salon_code_edit.setPlaceholderText("Например JMR-A048")
        form.addRow("Код:", self.salon_code_edit)

        self.salon_name_edit = QLineEdit(salon_name)
        self.salon_name_edit.setPlaceholderText("ООО «...»")
        form.addRow("Наименование салона:", self.salon_name_edit)

        self.salon_inn_edit = QLineEdit(salon_inn)
        self.salon_inn_edit.setPlaceholderText("10 или 12 цифр")
        form.addRow("ИНН:", self.salon_inn_edit)

        self.salon_city_edit = QLineEdit(salon_city)
        self.salon_city_edit.setPlaceholderText("Город салона")
        form.addRow("Город:", self.salon_city_edit)

        self.date_edit = QLineEdit(date)
        self.date_edit.setPlaceholderText("ДД.ММ.ГГГГ (опционально)")
        form.addRow("Дата:", self.date_edit)

        self.time_edit = QLineEdit(time_window)
        self.time_edit.setPlaceholderText("09:00–20:00 (опционально)")
        form.addRow("Время:", self.time_edit)

        layout.addLayout(form)

        buttons = QHBoxLayout()
        buttons.addStretch()

        btn_cancel = QPushButton("Отмена")
        btn_cancel.clicked.connect(self.reject)
        buttons.addWidget(btn_cancel)

        # Роли кнопок — из темы (ui/theme.py): цвета меняются вместе с
        # оформлением, локальных стилей у кнопок нет.
        btn_save = theme.accent_button("💾 Сохранить")
        btn_save.clicked.connect(self._on_save)
        buttons.addWidget(btn_save)

        layout.addLayout(buttons)

    def _on_save(self):
        if not self.address_edit.text().strip():
            QMessageBox.warning(self, "Ошибка", "Адрес обязателен.")
            return
        self.accept()

    def get_data(self) -> Dict[str, str]:
        """Данные записи: адрес, даты и поля салона (пустые — пустыми строками)."""
        return {
            "address": self.address_edit.text().strip(),
            "date": self.date_edit.text().strip(),
            "time_window": self.time_edit.text().strip(),
            "salon_name": self.salon_name_edit.text().strip(),
            "salon_code": self.salon_code_edit.text().strip(),
            "salon_inn": self.salon_inn_edit.text().strip(),
            "salon_city": self.salon_city_edit.text().strip(),
        }


class AddressBookDialog(QDialog):
    """
    Диалог справочника адресов.
    point_type: 'loading' | 'unloading'
    """

    def __init__(self, point_type: str, parent=None):
        super().__init__(parent)

        self.point_type = point_type
        self.selected_address: Optional[Dict[str, str]] = None

        # ── Состояние пагинации (Шаг 4 оптимизации) ──
        self.PAGE_SIZE = 500
        self._offset = 0
        self._total = 0

        title_map = {
            "loading": "📋 Справочник адресов погрузки",
            "unloading": "📋 Справочник мест выгрузки (салоны)",
        }
        self.setWindowTitle(title_map.get(point_type, "📋 Справочник адресов"))
        self.setMinimumSize(1100, 600)

        layout = QVBoxLayout(self)

        # ── Заголовок ──
        title = QLabel(self.windowTitle())
        title.setObjectName("pageTitle")
        layout.addWidget(title)

        # ── Поиск ──
        search_layout = QHBoxLayout()
        search_layout.addWidget(QLabel("🔍 Поиск:"))
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText(
            "Код, наименование салона, ИНН или адрес..."
        )
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self._on_search)
        search_layout.addWidget(self.search_input, 1)

        btn_reset = QPushButton("Сбросить")
        btn_reset.clicked.connect(self._on_reset_search)
        search_layout.addWidget(btn_reset)

        layout.addLayout(search_layout)

        # ── Таблица ──
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels([
            "ID", "Код", "Наименование салона", "Город", "Адрес", "Использован",
        ])

        # ── СОРТИРОВКА ──
        self.table.setSortingEnabled(True)

        # ── ШИРИНЫ КОЛОНОК, ПОДСКАЗКИ И РАСКЛАДКА (ШАГ FIX-5, ШАГ FIX-6/D) ──
        # Все колонки тянутся мышью и запоминаются между сеансами, а длинный
        # адрес виден целиком во всплывающей подсказке.
        setup_point_table(
            self.table,
            COLUMNS_CONFIG,
            storage_key=WIDTHS_KEY,
            minimums=COLUMN_MINIMUMS,
        )
        install_tooltip_on_table(self.table)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.doubleClicked.connect(self._on_pick)
        layout.addWidget(self.table)

        # ── Пагинация (Шаг 4 оптимизации) ──
        # Раньше запрос отдавал максимум 500 адресов, и при росте справочника
        # часть записей была недоступна. Теперь страницы догружаются.
        pager = QHBoxLayout()
        self.lbl_count = QLabel("")
        self.lbl_count.setObjectName("mutedLabel")
        pager.addWidget(self.lbl_count)
        pager.addStretch()

        self.btn_more = QPushButton("Показать ещё")
        self.btn_more.setEnabled(False)
        self.btn_more.clicked.connect(self._on_show_more)
        pager.addWidget(self.btn_more)
        layout.addLayout(pager)

        # ── Кнопки ──
        buttons = QHBoxLayout()

        btn_add = QPushButton("➕ Добавить в справочник")
        btn_add.clicked.connect(self._on_add)
        buttons.addWidget(btn_add)

        btn_import = theme.secondary_button("📥 Импорт из Excel")
        btn_import.clicked.connect(self._on_import_excel)
        buttons.addWidget(btn_import)

        btn_edit = QPushButton("✏ Редактировать")
        btn_edit.clicked.connect(self._on_edit)
        buttons.addWidget(btn_edit)

        btn_delete = theme.danger_button("🗑 Удалить")
        btn_delete.clicked.connect(self._on_delete)
        buttons.addWidget(btn_delete)

        buttons.addStretch()

        btn_pick = theme.primary_button("✓ Выбрать")
        btn_pick.clicked.connect(self._on_pick)
        buttons.addWidget(btn_pick)

        btn_close = QPushButton("Закрыть")
        btn_close.clicked.connect(self.reject)
        buttons.addWidget(btn_close)

        layout.addLayout(buttons)

        # ── Debounce поиска (Шаг 4/5 оптимизации) ──
        # Запрос к базе уходит не на каждую букву, а через 250 мс после
        # последнего нажатия — набор текста не тормозит из-за поиска.
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(250)
        self._search_timer.timeout.connect(self._reload_first_page)

        self._load_data()

    # ─────────────────────────────────────────────────────────
    # Поиск / загрузка
    # ─────────────────────────────────────────────────────────
    def _on_search(self, text: str):
        """
        Перезапускает таймер поиска (debounce 250 мс).

        Раньше запрос уходил на каждое нажатие клавиши; теперь — после паузы.
        """
        self._search_timer.start()

    def _on_reset_search(self):
        """Кнопка «Сбросить»: очищает строку поиска (без lambda в connect)."""
        self.search_input.clear()

    def _current_search(self) -> str:
        return self.search_input.text().strip()

    def _reload_first_page(self):
        """Загружает первую страницу с учётом текущего поиска."""
        self._offset = 0
        self._load_data(search=self._current_search(), reset=True)

    def _on_show_more(self):
        """Догружает следующую страницу адресов."""
        self._load_data(search=self._current_search(), reset=False)

    def _update_pager(self):
        """Обновляет счётчик «Показано X из Y» и доступность кнопки догрузки."""
        shown = self.table.rowCount()
        self.lbl_count.setText(f"Показано {shown} из {self._total}")
        rest = max(self._total - shown, 0)
        self.btn_more.setEnabled(rest > 0)
        self.btn_more.setText(f"Показать ещё {min(self.PAGE_SIZE, rest)}" if rest else "Все адреса показаны")

    def _load_data(self, search: str = "", reset: bool = True):
        """
        Загружает страницу адресов.

        :param search: подстрока адреса (пусто — без фильтра)
        :param reset: True — начать с первой страницы (поиск, добавление,
                      редактирование), False — догрузить следующую порцию
        """
        try:
            total = count_addresses(self.point_type, search)
            items = get_addresses(
                self.point_type, search=search, limit=self.PAGE_SIZE, offset=self._offset
            )
            self._total = total
        except Exception as e:
            logger.error(f"Ошибка загрузки справочника: {e}")
            items = []

        # Отключаем сортировку на время заполнения
        self.table.setSortingEnabled(False)
        if reset:
            self.table.setRowCount(0)

        for item in items:
            row = self.table.rowCount()
            self.table.insertRow(row)

            item_id = QTableWidgetItem(str(item.get("id", "")))
            item_id.setData(Qt.UserRole, item)
            self.table.setItem(row, COL_ID, item_id)

            self.table.setItem(
                row, COL_CODE, QTableWidgetItem(item.get("salon_code", "") or "")
            )
            self.table.setItem(
                row, COL_SALON_NAME,
                QTableWidgetItem(item.get("salon_name", "") or ""),
            )
            self.table.setItem(
                row, COL_SALON_CITY,
                QTableWidgetItem(item.get("salon_city", "") or ""),
            )
            self.table.setItem(
                row, COL_ADDRESS, QTableWidgetItem(item.get("address", "") or "")
            )
            self.table.setItem(
                row, COL_USAGE,
                QTableWidgetItem(f"{item.get('usage_count', 0)} раз"),
            )

        # Включаем сортировку и сортируем по «Адрес» (колонка 4).
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(COL_ADDRESS, Qt.AscendingOrder)

        self._offset += len(items)
        self._update_pager()

        logger.debug(
            f"Загружено адресов: {len(items)} из {self._total} "
            f"(offset={self._offset - len(items)}, тип={self.point_type})"
        )

    def _get_selected(self) -> Optional[Dict[str, Any]]:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, COL_ID)
        if not item:
            return None
        return item.data(Qt.UserRole)

    # ─────────────────────────────────────────────────────────
    # Добавление / редактирование / удаление
    # ─────────────────────────────────────────────────────────
    def _on_add(self):
        dialog = EditAddressDialog(title="Новая запись справочника", parent=self)
        if dialog.exec_():
            data = dialog.get_data()
            save_address(
                self.point_type,
                data["address"],
                data["date"],
                data["time_window"],
                data["salon_name"],
                data["salon_code"],
                data["salon_inn"],
                data["salon_city"],
            )
            self._reload_first_page()

    def _on_edit(self):
        selected = self._get_selected()
        if not selected:
            QMessageBox.warning(self, "Редактирование", "Выберите запись.")
            return

        dialog = EditAddressDialog(
            address=selected.get("address", ""),
            date=selected.get("date", "") or "",
            time_window=selected.get("time_window", "") or "",
            salon_name=selected.get("salon_name", "") or "",
            salon_code=selected.get("salon_code", "") or "",
            salon_inn=selected.get("salon_inn", "") or "",
            salon_city=selected.get("salon_city", "") or "",
            title="Редактирование записи справочника",
            parent=self,
        )
        if dialog.exec_():
            data = dialog.get_data()
            update_address(
                selected["id"],
                data["address"],
                data["date"],
                data["time_window"],
                data["salon_name"],
                data["salon_code"],
                data["salon_inn"],
                data["salon_city"],
            )
            self._reload_first_page()

    def _on_delete(self):
        selected = self._get_selected()
        if not selected:
            QMessageBox.warning(self, "Удаление", "Выберите запись.")
            return

        reply = QMessageBox.question(
            self, "Удаление",
            f"Удалить запись из справочника?\n\n{selected.get('address', '')}",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            delete_address(selected["id"])
            self._reload_first_page()

    # ─────────────────────────────────────────────────────────
    # Импорт из Excel
    # ─────────────────────────────────────────────────────────
    def _on_import_excel(self):
        """
        Импорт справочника из Excel.

        Графы файла ищутся по ЗАГОЛОВКАМ (db.database.read_salons_rows):
        КОД → код салона, ИНН → ИНН, «Юр. Лицо» / «Наименование салона» →
        наименование, Город → город, «Адрес доставки автомобилей» / «Адрес» →
        адрес. Лишние графы (e-mail, телефоны, комментарии, региональный
        менеджер) не читаются.

        Наименование, заклеенное в хвост адреса, отделяется ещё при чтении
        файла (core.address_utils.split_salon_name). Старые записи, куда
        прежний импорт записал наименование вместо адреса, починяются в
        import_addresses_from_list.

        Если шапка не распознана, работаем как раньше — по первой колонке,
        но файл с графой «Наименование» запасным путём не читаем: иначе
        наименования снова попадут в адреса.
        """
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Выберите Excel-файл со списком адресов",
            "",
            "Excel-файлы (*.xlsx *.xls);;Все файлы (*.*)",
        )
        if not path:
            return

        rows = read_salons_rows(path)
        if not rows:
            rows = self._read_first_column(path)
            if not rows:
                QMessageBox.warning(
                    self, "Импорт",
                    "В файле не найдено ни одного адреса "
                    "(нет графы «Адрес доставки» и первая колонка пуста?)."
                )
                return
            logger.info(
                "Импорт справочника: шапка не распознана — читаю первую колонку"
            )

        reply = QMessageBox.question(
            self, "Импорт",
            f"Найдено записей: {len(rows)}.\n\n"
            f"Импортировать их в справочник «{self.point_type}»?\n\n"
            f"Дубликаты будут учтены как «+1 использование».",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )
        if reply != QMessageBox.Yes:
            return

        stats: Dict[str, int] = {}
        added = import_addresses_from_list(self.point_type, rows, stats=stats)

        message = [
            f"Обработано записей: {len(rows)}",
            f"Добавлено новых: {added}",
        ]
        if stats.get("repaired"):
            message.append(f"Исправлено старых записей: {stats['repaired']}")
        if stats.get("merged"):
            message.append(f"Слито дублей: {stats['merged']}")
        if not stats.get("repaired"):
            message.append(f"Уже были в справочнике: {len(rows) - added}")

        QMessageBox.information(
            self, "Импорт завершён", "\n".join(message)
        )
        logger.info(
            f"Импорт из Excel: обработано={len(rows)}, добавлено={added}, "
            f"починено={stats.get('repaired', 0)}, "
            f"слито={stats.get('merged', 0)}, "
            f"артефактов={stats.get('removed', 0)}"
        )

        self._reload_first_page()

    @staticmethod
    def _read_first_column(path: str) -> List[Dict[str, str]]:
        """
        Запасной путь импорта: первая колонка файла как список адресов.

        Так читались файлы прежнего формата (одна колонка «Адрес»). Если
        файл не похож на справочник салонов (нет ожидаемой шапки), этот
        путь сохраняет прежнее поведение импорта.

        Исключение — файл с графой «Наименование»: это таблица салонов,
        и первая колонка у него — наименования, а не адреса. Такой файл
        запасным путём не читается, иначе наименования снова попадут
        в адреса.
        """
        try:
            import openpyxl
        except ImportError:
            logger.warning("openpyxl не установлен — импорт из Excel невозможен")
            return []

        try:
            workbook = openpyxl.load_workbook(path, data_only=True, read_only=True)
        except Exception as e:  # noqa: BLE001 — файл может быть занят или битым
            logger.error(f"Не удалось прочитать файл импорта ({type(e).__name__})")
            return []

        try:
            sheet = workbook.active
            header = next(
                sheet.iter_rows(min_row=1, max_row=1, values_only=True), None
            )
            header_text = " ".join(
                str(value).strip().lower()
                for value in (header or ())
                if value is not None
            )
            # Файл с графой «Наименование» — это таблица салонов, а не
            # список адресов. Запасной путь по первой колонке залил бы
            # наименования в адреса (так уже было до фикса).
            if "наименован" in header_text or (
                "салон" in header_text and "адрес" in header_text
            ):
                logger.warning(
                    "Файл похож на таблицу салонов — запасное чтение первой "
                    "колонки не применяется"
                )
                return []

            addresses: List[Dict[str, str]] = []
            skipped_header = False
            for row in sheet.iter_rows(min_row=1, max_col=1, values_only=True):
                value = row[0] if row else None
                if value is None:
                    continue
                text = str(value).strip()
                if not text:
                    continue
                if not skipped_header and "адрес" in text.lower():
                    skipped_header = True
                    continue
                addresses.append({
                    "address": text,
                    "date": "",
                    "time_window": "",
                })
            return addresses
        except Exception as e:  # noqa: BLE001 — чтение не должно ронять диалог
            logger.error(f"Ошибка чтения файла импорта ({type(e).__name__})")
            return []
        finally:
            try:
                workbook.close()
            except Exception:  # noqa: BLE001
                pass

    # ─────────────────────────────────────────────────────────
    # Выбор
    # ─────────────────────────────────────────────────────────
    def _on_pick(self):
        selected = self._get_selected()
        if not selected:
            QMessageBox.warning(self, "Выбор", "Выберите адрес из списка.")
            return
        # Наружу отдаётся вся запись: грузополучателю нужны и наименование
        # салона («Юр. Лицо»), и адрес выгрузки («Адрес доставки»). id — это
        # ссылка на запись справочника: её хранит строка точки, и по ней
        # зеркало видит, что обе стороны смотрят на одну запись (ШАГ «Зеркало
        # машин»). Старые вызовы ключ не читают — для них ничего не меняется.
        self.selected_address = {
            "id": selected.get("id", ""),
            "address": selected.get("address", ""),
            "date": selected.get("date", "") or "",
            "time_window": selected.get("time_window", "") or "",
            "salon_name": selected.get("salon_name", "") or "",
            "salon_code": selected.get("salon_code", "") or "",
            "salon_inn": selected.get("salon_inn", "") or "",
            "salon_city": selected.get("salon_city", "") or "",
        }
        self.accept()

    # ─────────────────────────────────────────────────────────
    # Закрытие
    # ─────────────────────────────────────────────────────────
    def done(self, result: int) -> None:
        """
        Сохраняет раскладку колонок при любом способе закрытия (ШАГ FIX-5).

        Кнопки «Выбрать» и «Закрыть» (и Esc) зовут QDialog.done(), а он
        прячет диалог, НЕ посылая closeEvent, — на одном closeEvent запись
        раскладки пропустила бы оба рабочих пути закрытия.
        """
        save_column_widths(self.table, WIDTHS_KEY)
        super().done(result)

    def closeEvent(self, event) -> None:
        """
        Сохраняет раскладку колонок при закрытии крестиком (ШАГ FIX-5).

        Диалог модальный: момент закрытия — последний, когда ширины ещё
        можно записать. Таблицы на вкладках сохраняют раскладку сами, по
        факту изменения ширины: окна типов не закрываются, а прячутся
        (см. ui/windows/base_window.py).
        """
        save_column_widths(self.table, WIDTHS_KEY)
        super().closeEvent(event)
