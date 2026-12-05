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

Колонок три: наименование салона, город, адрес. ID, код салона и счётчик
использований из таблицы убраны (шаг «Справочник: три колонки»): оператору
они не нужны, а ширина списка из-за них падала. Сами поля никуда не
делись — код и ИНН по-прежнему ищутся поиском и правятся в карточке
записи; id записи лежит в ячейке наименования (Qt.UserRole).

Ширины колонок: наименование (320) и город (160) тянутся мышью, адрес
растягивается на всё оставшееся место — на широком окне справа не
остаётся пустого поля. Раскладка наименования и города запоминается в
QSettings и восстанавливается при следующем открытии, а длинный текст
ячейки виден целиком во всплывающей подсказке. Ключ раскладки
версионирован (_V2): сохранённые ширины прежних шести колонок к новой
таблице неприменимы.

В connect — только методы и слоты, без lambda: lambda, захватывающая окно,
создаёт цикл ссылок Python ↔ Qt.
"""

import logging
from typing import Dict, Any, Optional, List

from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QTableWidget, QTableWidgetItem,
    QMessageBox, QLineEdit, QAbstractItemView, QFormLayout, QFileDialog,
    QGroupBox, QWidget,
)
from PyQt5.QtCore import Qt, QTimer

from db.database import (
    get_addresses, save_address, update_address, delete_address,
    import_addresses_from_list, count_addresses, read_salons_rows,
    set_address_details,
)

from ui import theme
from ui.widgets.table_helpers import (
    MODE_FIXED,
    MODE_STRETCH,
    install_tooltip_on_table, save_column_widths, setup_point_table,
)

logger = logging.getLogger("ui.address_book_dialog")

#: Колонки таблицы справочника: наименование салона, город, адрес.
#: ID, код салона и счётчик использований в таблице не показываются.
COL_SALON_NAME = 0
COL_SALON_CITY = 1
COL_ADDRESS = 2

#: Поля салона, которые диалог хранит и возвращает наружу.
SALON_FIELDS = ("salon_name", "salon_code", "salon_inn", "salon_city")

#: Колонки «обогащения» записи (данные DaData). Нужны ЭТрН (структурированный
#: адрес и реквизиты организации), договору не нужны — поэтому в таблицах
#: формы и справочника их нет, только в карточке записи.
DETAILS_COLUMNS = (
    "postal_code", "region", "region_code", "area", "settlement",
    "street", "house", "block", "flat", "fias_id", "timezone",
    "geo_lat", "geo_lon", "salon_kpp", "salon_ogrn", "salon_phone",
    "salon_email", "salon_status", "enriched_at",
)

#: Режимы и ширины колонок таблицы справочника.
#: Наименование и город — фиксированные и тянутся мышью (ширина
#: запоминается в QSettings, см. ШАГ FIX-5/FIX-6). Адрес — Stretch: он
#: самый длинный, и таблица из трёх колонок без растяжения оставляла бы
#: справа пустое поле на широком окне. Руками тянуть адрес нечего: он и
#: так занимает всё оставшееся место, а сузить наименование или город
#: по-прежнему можно.
COLUMNS_CONFIG = (
    (COL_SALON_NAME, MODE_FIXED, 320),
    (COL_SALON_CITY, MODE_FIXED, 160),
    (COL_ADDRESS, MODE_STRETCH, 0),
)

#: Нижние границы ширин: ниже этих значений колонка не сжимается —
#: шапка не «схлопывается» до «Наиме», «Горо».
COLUMN_MINIMUMS = {
    COL_SALON_NAME: 200,
    COL_SALON_CITY: 120,
}

#: Ключ QSettings для раскладки колонок справочника.
#: Суффикс _V2 — состав колонок сменился (было шесть, стало три), и
#: сохранённые ширины прежней таблицы к новой не подходят.
WIDTHS_KEY = "ui/address_book_dialog/columns_v2"


class EditAddressDialog(QDialog):
    """
    Диалог добавления/редактирования одной записи справочника.

    Сверху — три практичные графы договора (адрес, код, наименование,
    ИНН, город, дата, время). Ниже — сворачиваемый блок «Данные из DaData
    (для ЭТрН)»: индекс, регион с кодом, район, населённый пункт, улица,
    дом, корпус, КПП, ОГРН, телефон, e-mail и статус организации.

    Почему свёрнут. Договору эти поля не нужны: в таблицах формы и
    справочника по-прежнему три графы. ЭТрН — документ программы; его
    реквизиты оператор заполняет здесь же одной кнопкой, но видит их
    только тот, кто раскрыл блок или пришёл заполнять накладную.
    """

    def __init__(self, address: str = "", date: str = "", time_window: str = "",
                 salon_name: str = "", salon_code: str = "",
                 salon_inn: str = "", salon_city: str = "",
                 details: Optional[Dict[str, Any]] = None,
                 title: str = "Адрес", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(560)

        #: Значения, полученные от DaData (накапливаются между нажатиями).
        self._details: Dict[str, str] = {
            key: str((details or {}).get(key) or "").strip()
            for key in DETAILS_COLUMNS
        }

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

        # ── Кнопка поиска данных ──
        # Стоит ВНЕ сворачиваемого блока: она видна всегда, потому что
        # заполняет и договорные графы (город, ИНН, наименование), и
        # реквизиты ЭТрН.
        lookup_row = QHBoxLayout()
        self.btn_dadata = QPushButton("🔎 Заполнить из DaData")
        self.btn_dadata.setToolTip(
            "Найти адрес и организацию в DaData: индекс, регион, КПП, "
            "ОГРН, телефон. Заполненное вручную не затирается."
        )
        self.btn_dadata.clicked.connect(self._on_fill_dadata)
        lookup_row.addWidget(self.btn_dadata)
        self.status_label = QLabel("")
        lookup_row.addWidget(self.status_label, 1)
        layout.addLayout(lookup_row)

        # ── Данные из DaData (для ЭТрН) ──
        # Блок свёрнут по умолчанию и раскрывается галочкой в заголовке:
        # карточка справочника не должна выглядеть формой накладной.
        self.details_box = QGroupBox("Данные из DaData (для ЭТрН)")
        self.details_box.setCheckable(True)
        self.details_box.setChecked(self._has_details())
        details_layout = QVBoxLayout(self.details_box)
        self.details_content = QWidget()
        details_form = QFormLayout(self.details_content)

        self.postal_code_edit = QLineEdit(self._details["postal_code"])
        self.postal_code_edit.setPlaceholderText("6 цифр")
        details_form.addRow("Индекс:", self.postal_code_edit)

        self.region_edit = QLineEdit(self._details["region"])
        details_form.addRow("Регион:", self.region_edit)

        self.region_code_edit = QLineEdit(self._details["region_code"])
        self.region_code_edit.setPlaceholderText("код субъекта, например 77")
        details_form.addRow("Код региона:", self.region_code_edit)

        self.area_edit = QLineEdit(self._details["area"])
        details_form.addRow("Район:", self.area_edit)

        self.settlement_edit = QLineEdit(self._details["settlement"])
        details_form.addRow("Населённый пункт:", self.settlement_edit)

        self.street_edit = QLineEdit(self._details["street"])
        details_form.addRow("Улица:", self.street_edit)

        self.house_edit = QLineEdit(self._details["house"])
        details_form.addRow("Дом:", self.house_edit)

        self.block_edit = QLineEdit(self._details["block"])
        details_form.addRow("Корпус:", self.block_edit)

        self.kpp_edit = QLineEdit(self._details["salon_kpp"])
        details_form.addRow("КПП:", self.kpp_edit)

        self.ogrn_edit = QLineEdit(self._details["salon_ogrn"])
        details_form.addRow("ОГРН:", self.ogrn_edit)

        self.phone_edit = QLineEdit(self._details["salon_phone"])
        details_form.addRow("Телефон:", self.phone_edit)

        self.email_edit = QLineEdit(self._details["salon_email"])
        details_form.addRow("E-mail:", self.email_edit)

        self.timezone_edit = QLineEdit(self._details["timezone"])
        self.timezone_edit.setPlaceholderText("+03:00")
        details_form.addRow("Часовой пояс:", self.timezone_edit)

        self.status_detail_label = QLabel(self._details["salon_status"])
        details_form.addRow("Статус организации:", self.status_detail_label)

        details_layout.addWidget(self.details_content)
        self.details_content.setVisible(self.details_box.isChecked())
        self.details_box.toggled.connect(self.details_content.setVisible)
        layout.addWidget(self.details_box)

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

    # ─────────────────────────────────────────────────────────
    # Обогащение через DaData
    # ─────────────────────────────────────────────────────────

    def _has_details(self) -> bool:
        """Есть ли уже сохранённые данные DaData (тогда блок раскрыт)."""
        return any(self._details.values())

    def _current_details(self) -> Dict[str, str]:
        """Текущие значения блока в формате колонок справочника."""
        return {
            "postal_code": self.postal_code_edit.text().strip(),
            "region": self.region_edit.text().strip(),
            "region_code": self.region_code_edit.text().strip(),
            "area": self.area_edit.text().strip(),
            "settlement": self.settlement_edit.text().strip(),
            "street": self.street_edit.text().strip(),
            "house": self.house_edit.text().strip(),
            "block": self.block_edit.text().strip(),
            "flat": self._details.get("flat", ""),
            "fias_id": self._details.get("fias_id", ""),
            "timezone": self.timezone_edit.text().strip(),
            "geo_lat": self._details.get("geo_lat", ""),
            "geo_lon": self._details.get("geo_lon", ""),
            "salon_kpp": self.kpp_edit.text().strip(),
            "salon_ogrn": self.ogrn_edit.text().strip(),
            "salon_phone": self.phone_edit.text().strip(),
            "salon_email": self.email_edit.text().strip(),
            "salon_status": self._details.get("salon_status", ""),
            "enriched_at": self._details.get("enriched_at", ""),
        }

    def _apply_details(self, values: Dict[str, str]) -> None:
        """Переносит найденные значения в поля карточки."""
        widgets = {
            "postal_code": self.postal_code_edit,
            "region": self.region_edit,
            "region_code": self.region_code_edit,
            "area": self.area_edit,
            "settlement": self.settlement_edit,
            "street": self.street_edit,
            "house": self.house_edit,
            "block": self.block_edit,
            "salon_kpp": self.kpp_edit,
            "salon_ogrn": self.ogrn_edit,
            "salon_phone": self.phone_edit,
            "salon_email": self.email_edit,
            "timezone": self.timezone_edit,
        }
        for column, widget in widgets.items():
            value = values.get(column)
            if value:
                widget.setText(value)
        if values.get("salon_status"):
            self.status_detail_label.setText(values["salon_status"])
        # Служебные поля (ГАР, координаты, время обогащения) в форме не
        # показываются — они нужны генератору ЭТрН, а не оператору.
        for column in ("flat", "fias_id", "geo_lat", "geo_lon", "enriched_at"):
            value = values.get(column)
            if value:
                self._details[column] = value
        self._details.update(self._current_details())
        if not self.details_box.isChecked():
            self.details_box.setChecked(True)

    def _on_fill_dadata(self) -> None:
        """
        Один запрос к DaData: разбор адреса + реквизиты организации.

        Сеть здесь синхронная: оператор нажал кнопку и ждёт ответа
        (обычно меньше секунды). Ошибка сервиса не мешает сохранить
        карточку — показываем текст и продолжаем работать.
        """
        # Ленивый импорт: модуль UI не должен тянуть клиент (и хранилище
        # ключей) при построении окна, а тесты подменяют класс целиком.
        from infrastructure.api.dadata import DadataClient
        from services.enrich_address import enrich_record, summarize

        try:
            client = DadataClient()
        except ValueError as exc:
            QMessageBox.warning(self, "DaData", str(exc))
            return

        record = {
            "address": self.address_edit.text().strip(),
            "salon_name": self.salon_name_edit.text().strip(),
            "salon_inn": self.salon_inn_edit.text().strip(),
        }
        record.update(self._current_details())

        self.btn_dadata.setEnabled(False)
        try:
            result = enrich_record(client, record, overwrite=False)
        finally:
            self.btn_dadata.setEnabled(True)

        self._apply_details(result["values"])
        # Город из разбора адреса: заполняем только пустое поле — правило
        # «ручную правку не затираем» (см. services/enrich_address).
        text = summarize(result)
        if not text:
            text = ["DaData ничего нового не нашла"]
        self.status_label.setText(text[0])
        QMessageBox.information(self, "DaData", "\n".join(text))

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

    def get_details(self) -> Dict[str, str]:
        """Колонки обогащения для set_address_details (пустые — "")."""
        self._details.update(self._current_details())
        return dict(self._details)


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
        # Колонок три: наименование салона, город, адрес. ID, код и счётчик
        # использований убраны — оператору они не нужны.
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([
            "Наименование салона", "Город", "Адрес",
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

        # Проверка справочника (шаг «справочник», 04.12.2026): дубли,
        # наименование в адресе, пустые и сомнительные города. Только чтение.
        self.btn_audit = theme.secondary_button(
            "🔍 Проверить справочник",
            tooltip="Показать дубли, наименования в адресах и проблемы городов",
        )
        self.btn_audit.clicked.connect(self._on_audit)
        buttons.addWidget(self.btn_audit)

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

            # Полная запись лежит в ячейке наименования (Qt.UserRole):
            # по ней работают правка, удаление и возврат выбранного адреса.
            item_name = QTableWidgetItem(item.get("salon_name", "") or "")
            item_name.setData(Qt.UserRole, item)
            self.table.setItem(row, COL_SALON_NAME, item_name)

            self.table.setItem(
                row, COL_SALON_CITY,
                QTableWidgetItem(item.get("salon_city", "") or ""),
            )
            self.table.setItem(
                row, COL_ADDRESS, QTableWidgetItem(item.get("address", "") or "")
            )

        # Включаем сортировку и сортируем по «Адрес».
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
        item = self.table.item(row, COL_SALON_NAME)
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
            addr_id = save_address(
                self.point_type,
                data["address"],
                data["date"],
                data["time_window"],
                data["salon_name"],
                data["salon_code"],
                data["salon_inn"],
                data["salon_city"],
            )
            # Обогащение пишется отдельной функцией: save_address его не
            # знает и не может затереть (шаг «справочник + DaData»).
            if addr_id:
                set_address_details(addr_id, dialog.get_details())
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
            details=selected,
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
            # Данные DaData — отдельным вызовом: update_address правит
            # только графы договора, обогащение он не трогает.
            set_address_details(selected["id"], dialog.get_details())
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

    def _on_audit(self):
        """
        Проверка справочника: дубли, наименование в адресе, города.

        Открывает окно `AddressBookAuditDialog` (только чтение — ничего не
        правит). Импорт внутри метода: окно проверки нужно по кнопке, а не
        при каждом открытии справочника.
        """
        from ui.address_book_audit_dialog import AddressBookAuditDialog

        logger.info("Открыта проверка справочника адресов")
        AddressBookAuditDialog(self).exec_()
        logger.info("Проверка справочника закрыта")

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
            # Файл с графой «Наименование» или «Юридическое название» —
            # это таблица салонов, а не список адресов. Запасной путь по
            # первой колонке залил бы наименования в адреса (так уже было
            # до фикса).
            if (
                "наименован" in header_text
                or "юридическ" in header_text
                or ("салон" in header_text and "адрес" in header_text)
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
