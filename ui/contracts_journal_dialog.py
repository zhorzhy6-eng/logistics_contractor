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
-------------
* показывает договоры из базы (новые сверху): дата, номер, тип, маршрут,
  водитель, заказчик, перевозчик, сумма с НДС, дата сохранения;
* ищет по номеру, дате, маршруту и названиям сторон;
* фильтрует по типу договора;
* открывает папку рейса — настоящую, из колонки `ride_folder` (08.12.2026),
  а если её нет — ищет папку по номеру договора в именах файлов `output/`;
* восстанавливает договор в форму по кнопке «Открыть в форме» (двойной
  клик по строке делает то же): вкладки заполняются снимком формы, который
  сохраняется вместе с договором;
* чистит журнал: выбранную запись, дубликаты или всё (кнопка «Очистить
  журнал…»). Файлы договоров при этом остаются на месте;
* выгружает показанный список в Excel (openpyxl уже в зависимостях).

Папка рейса: почему не пересчитывается
-------------------------------------
Раньше путь к папке считался тем же правилом, что при генерации
(`core/contracts/paths.py::contract_folder_name`): водитель + маршрут + дата.
Правило верное, но поля берутся ИЗ БАЗЫ, а в базе `contracts.route` было
пустым у 121 договора из 122: маршрут заполняет импорт таблицы, то есть уже
ПОСЛЕ нажатия «Сохранить в базу». Итог — «папка рейса не найдена» почти на
любой строке. Поэтому настоящий путь теперь хранится в договоре
(`contracts.ride_folder`), а пересчёт остался запасным путём для старых
записей и для договоров, созданных до появления колонки.
"""

import logging
import os
import re
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from PyQt5.QtCore import Qt, QUrl
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from core import data_paths
from core.contracts.paths import contract_folder_name
from db.database import (
    clear_contracts,
    delete_contract,
    delete_duplicate_contracts,
    list_contracts,
)
from ui import theme
from ui.widgets.table_helpers import MODE_FIXED, setup_point_table

logger = logging.getLogger("ui.contracts_journal")

#: Сколько договоров грузится за один раз. Больше в базе оператора за год
#: не бывает (116 за три месяца на 04.12.2026), а поиск идёт по загруженным.
DEFAULT_LIMIT = 500

#: Заголовки колонок и их ширины «по умолчанию» в пикселях.
#:
#: С 10.12.2026 ВСЕ колонки Interactive: оператор тянет границы мышью.
#: Раньше «Маршрут» стоял в режиме Stretch, и вертикальная линия между
#: «Маршрут» и «Водитель» не двигалась вовсе — жалоба оператора. Ширины
#: запоминаются между открытиями журнала (`WIDTHS_KEY`).
#: Сумма ширин по умолчанию (1215 px) укладывается в окно журнала (1260):
#: при первом открытии горизонтальной прокрутки нет, окно на 1366-экран
#: помещается. Дальше оператор тянет границы как ему удобно.
COLUMNS = (
    ("Дата", 95),
    ("Номер", 140),
    ("Тип", 120),
    ("Маршрут", 220),
    ("Водитель", 150),
    ("Заказчик", 140),
    ("Перевозчик", 140),
    ("Сумма с НДС", 100),
    ("Сохранён", 110),
)

#: Ключ QSettings: ширины колонок журнала (10.12.2026).
WIDTHS_KEY = "ui/contracts_journal/widths"

#: Ниже этого колонку сжать нельзя: в 60 px не видно ни даты, ни номера.
COLUMN_MINIMUMS = {
    "Дата": 80,
    "Номер": 100,
    "Тип": 90,
    "Маршрут": 150,
    "Водитель": 100,
    "Заказчик": 100,
    "Перевозчик": 100,
    "Сумма с НДС": 90,
    "Сохранён": 100,
}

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

#: Что чистит кнопка «Очистить журнал»: (ключ, подпись, пояснение).
CLEAN_SCOPES = (
    (
        "selected",
        "Только выбранную запись",
        "Удалить из журнала строку, которая выбрана в таблице.",
    ),
    (
        "duplicates",
        "Дубликаты (по одной записи на договор)",
        "Если номер, дата и тип совпадают, останется самая полная запись: "
        "со снимком формы, с большим числом машин и с папкой рейса. "
        "Действие идёт по всему журналу — фильтр и строка поиска не влияют.",
    ),
    (
        "all",
        "Очистить журнал полностью",
        "Удалить все строки журнала. Договоры в папке output/ и "
        "справочники останутся на месте.",
    ),
)

#: Кэш содержимого папки `output/` для поиска папки по номеру договора:
#: (путь корня, время изменения, {папка: [файлы]}).
_DOCUMENT_CACHE: Dict[str, Any] = {"root": "", "stamp": None, "names": {}}

#: Разделители кусков имени файла. Дефис — НЕ разделитель: номера договоров
#: бывают вида «2026-001», и делить их на части нельзя.
_TOKEN_SPLIT = re.compile(r"[^0-9A-Za-zА-Яа-яЁё\-]+")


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
    Папка рейса по правилу генерации (без проверки, что она есть).

    Считается ОДНИМ правилом с генерацией: водитель + маршрут + дата
    договора (`core/contracts/paths.py`). С 08.12.2026 функция — запасной
    путь: настоящая папка приходит из базы (`contracts.ride_folder`), потому
    что маршрут в базе мог остаться пустым (его заполняет импорт таблицы уже
    после сохранения).
    """
    key = {
        "driver": {"full_name": str(row.get("driver_name") or "")},
        "contract": {
            "route": str(row.get("route") or ""),
            "date": str(row.get("contract_date") or ""),
        },
    }
    return os.path.join(str(data_paths.output_dir()), contract_folder_name(key))


def stored_ride_folder(row: Dict[str, Any]) -> str:
    """
    Папка рейса, записанная в договоре при генерации документа.

    Пусто — договор создан до появления колонки `ride_folder` (или документ
    ещё не создавался): тогда журнал ищет папку сам.
    """
    return str(row.get("ride_folder") or "").strip()


def folder_with_document(contract_number: Any) -> str:
    """
    Папка `output/`, в которой лежит файл с этим номером договора.

    Нужна для договоров, сохранённых до 08.12.2026: папка в базе не
    записана, а пересчитанное имя не совпадает (в базе был пустой маршрут).
    Имя файла договора содержит номер (`Договор-заявка_08122026-10_…`),
    поэтому поиск идёт по нему — это надёжнее любых догадок по фамилии.

    Номер должен стоять в имени файла ОТДЕЛЬНЫМ куском: имя делится на
    токены по разделителям, и номер сравнивается с токеном целиком. Иначе
    короткий ручной номер вроде «10» совпал бы с числом внутри
    «08122026-10» (или с датой) и журнал открыл бы чужой рейс.

    :return: путь папки или пустая строка.
    """
    number = str(contract_number or "").strip()
    if not number:
        return ""
    for folder, names in document_names().items():
        if any(number in name_tokens(name) for name in names):
            return folder
    return ""


def name_tokens(filename: str) -> List[str]:
    """
    Куски имени файла без расширения: «Договор-заявка_08122026-10_20261208.docx»
    → «Договор-заявка», «08122026-10», «20261208».

    Дефис остаётся внутри токена: номера договоров бывают вида «2026-001».
    """
    stem = os.path.splitext(os.path.basename(str(filename or "")))[0]
    return [token for token in _TOKEN_SPLIT.split(stem) if token]


def document_names() -> Dict[str, List[str]]:
    """
    Содержимое папки `output/`: папка рейса → имена файлов.

    Обход кэшируется по пути и времени изменения корневой папки: журнал
    спрашивает имя папки при каждом перемещении по таблице, а полный обход
    диска на каждую стрелку не нужен.
    """
    root = str(data_paths.output_dir())
    try:
        stamp = os.stat(root).st_mtime_ns
    except OSError:
        return {}
    if _DOCUMENT_CACHE["root"] == root and _DOCUMENT_CACHE["stamp"] == stamp:
        return _DOCUMENT_CACHE["names"]

    names: Dict[str, List[str]] = {}
    try:
        entries = sorted(os.scandir(root), key=lambda entry: entry.name)
    except OSError:
        return {}
    for entry in entries:
        if not entry.is_dir():
            continue
        try:
            names[entry.path] = sorted(os.listdir(entry.path))
        except OSError:
            continue
    _DOCUMENT_CACHE.update(root=root, stamp=stamp, names=names)
    return names


def resolved_ride_folder(row: Dict[str, Any]) -> str:
    """
    Папка рейса договора с проверкой на диске.

    Порядок источников:
      1. `contracts.ride_folder` — записана при генерации документа;
      2. правило имени от полей базы (старые записи);
      3. поиск по номеру договора в именах файлов `output/`.

    :return: существующая папка или пустая строка.
    """
    stored = stored_ride_folder(row)
    if stored and os.path.isdir(stored):
        return stored

    computed = ride_folder(row)
    if os.path.isdir(computed):
        return computed

    return folder_with_document(row.get("contract_number"))


class JournalCleanDialog(QDialog):
    """Что именно чистить в журнале: выбранную запись, дубликаты или всё."""

    def __init__(self, parent=None, has_selection: bool = False):
        """
        :param parent: окно журнала;
        :param has_selection: выбрана ли строка (без неё «только выбранную»
            недоступна — первый пункт становится «дубликаты»).
        """
        super().__init__(parent)
        self.setWindowTitle("Очистить журнал")
        self.setMinimumWidth(480)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(8)

        hint = QLabel(
            "Что удалить из журнала? Файлы договоров и справочники "
            "(водители, перевозчики, заказчики) останутся на месте."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.radios: Dict[str, QRadioButton] = {}
        for key, title, description in CLEAN_SCOPES:
            radio = QRadioButton(title)
            radio.setToolTip(description)
            if key == "selected" and not has_selection:
                radio.setEnabled(False)
            radio.toggled.connect(self._refresh_ok)
            self.radios[key] = radio
            layout.addWidget(radio)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        )
        self.ok_button = buttons.button(QDialogButtonBox.Ok)
        self.ok_button.setText("Удалить")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        # Ни один пункт не выбран заранее: удаление необратимо, и случайный
        # Enter в открывшемся окне не должен ничего стирать.
        self._refresh_ok()

    def _refresh_ok(self, checked: bool = False) -> None:
        """«Удалить» доступно, только когда оператор выбрал действие."""
        button = getattr(self, "ok_button", None)
        if button is not None:
            button.setEnabled(bool(self.selected_scope()))

    def selected_scope(self) -> str:
        """Ключ выбранного действия («selected» / «duplicates» / «all»)."""
        for key, radio in self.radios.items():
            if radio.isChecked():
                return key
        return ""


class ContractsJournalDialog(QDialog):
    """Окно «Журнал договоров»: таблица сохранённых договоров."""

    def __init__(
        self,
        parent=None,
        on_open_contract: Optional[Callable[[Dict[str, Any]], Any]] = None,
    ):
        """
        :param parent: главное окно;
        :param on_open_contract: обработчик «Открыть в форме» — заполняет
            вкладки главного окна по договору из журнала. None — кнопка
            недоступна (так журнал открывают тесты без главного окна).
        """
        super().__init__(parent)
        self.setWindowTitle("Журнал договоров")
        self.resize(1260, 640)
        self.setMinimumSize(900, 480)

        #: Показанные строки (в том же порядке, что в таблице) — для экспорта.
        self._rows: List[Dict[str, Any]] = []
        #: Обработчик «Открыть в форме» (см. docstring).
        self._on_open_contract = on_open_contract
        #: Пункт «Удалить запись» последнего открытого меню строки (для тестов).
        self._context_delete_action = None
        #: Найденные папки рейса по ID договора: поиск по файлам `output/`
        #: — это обход папок, и на каждое перемещение по таблице его повторять
        #: незачем. Кэш сбрасывается в `reload()`.
        self._folder_cache: Dict[Any, str] = {}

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
        # Все колонки — фиксированная ширина, которую оператор меняет мышью
        # (режим Interactive, см. `setup_point_table`). Последняя колонка не
        # растягивается на остаток: иначе она заняла бы всю ширину таблицы и
        # её граница снова оказалась бы неподвижной.
        self.table.horizontalHeader().setStretchLastSection(False)
        setup_point_table(
            self.table,
            [(title, MODE_FIXED, width) for title, width in COLUMNS],
            storage_key=WIDTHS_KEY,
            minimums=COLUMN_MINIMUMS,
        )
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        # Двойной клик по строке — восстановить договор в форму (просьба
        # оператора 08.12.2026: «нажимаю — все параметры восстанавливаются»).
        self.table.doubleClicked.connect(self._on_open_contract_clicked)
        # Правая кнопка мыши — меню строки: открыть в форме, открыть папку
        # рейса, удалить запись (просьба оператора 08.12.2026).
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._on_table_context_menu)
        layout.addWidget(self.table, 1)

        bottom_row = QHBoxLayout()
        self.status_label = QLabel("", self)
        bottom_row.addWidget(self.status_label, 1)

        #: Состояние папки рейса выбранной строки — отдельной подписью:
        #: счётчик «Показано: N» в `status_label` не должен пропадать.
        self.folder_label = QLabel("", self)
        bottom_row.addWidget(self.folder_label)

        self.btn_open_form = theme.accent_button(
            "Открыть в форме",
            tooltip="Восстановить параметры договора во всех вкладках окна",
        )
        self.btn_open_form.setEnabled(False)
        self.btn_open_form.clicked.connect(self._on_open_contract_clicked)
        bottom_row.addWidget(self.btn_open_form)

        self.btn_open_folder = theme.secondary_button(
            "Открыть папку рейса",
            tooltip="Открыть папку готового документа в проводнике",
        )
        self.btn_open_folder.setEnabled(False)
        self.btn_open_folder.clicked.connect(self._on_open_folder_clicked)
        bottom_row.addWidget(self.btn_open_folder)

        self.btn_clean = theme.secondary_button(
            "Очистить журнал…",
            tooltip="Удалить выбранную запись, дубликаты или весь журнал",
        )
        self.btn_clean.clicked.connect(self._on_clean_clicked)
        bottom_row.addWidget(self.btn_clean)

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
        self._folder_cache = {}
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

    def row_folder(self, row: Dict[str, Any]) -> str:
        """
        Папка рейса выбранной строки (с кэшем на время показа списка).

        Поиск по файлам `output/` — обход папок, поэтому результат
        запоминается по ID договора до следующего `reload()`.
        """
        key = row.get("id")
        if key not in self._folder_cache:
            self._folder_cache[key] = resolved_ride_folder(row)
        return self._folder_cache[key]

    def _on_selection_changed(self) -> None:
        """Кнопки доступны по выбранной строке; в подписи — статус папки."""
        row = self.current_row()
        has_row = row is not None
        self.btn_open_folder.setEnabled(has_row)
        self.btn_open_form.setEnabled(has_row and self._on_open_contract is not None)
        if not has_row:
            self.folder_label.setText("")
            return
        folder = self.row_folder(row)
        if folder:
            self.folder_label.setText(
                f"Папка рейса: {os.path.basename(folder)}"
            )
        else:
            self.folder_label.setText(
                "Папка рейса: не найдена — по договору ещё нет документа"
            )

    # ---------------------------------------------------------
    # Действия
    # ---------------------------------------------------------
    def _on_table_context_menu(self, position) -> None:
        """
        Меню строки журнала по правой кнопке мыши.

        Пункты: «Открыть в форме», «Открыть папку рейса», «Удалить запись».
        Правый клик по пустому месту меню не показывает. Строка, на которой
        нажали, сначала выделяется — дальше работают обычные действия окна.
        """
        index = self.table.indexAt(position)
        if not index.isValid():
            return
        self.table.selectRow(index.row())
        row = self.current_row()
        if row is None:
            return

        menu = QMenu(self)
        open_form = menu.addAction("Открыть в форме")
        open_form.setEnabled(self._on_open_contract is not None)
        open_folder = menu.addAction("Открыть папку рейса")
        menu.addSeparator()
        delete_action = menu.addAction("Удалить запись")
        # Ссылка для тестов и для единообразного поиска пункта.
        delete_action.setObjectName("journalDeleteAction")
        self._context_delete_action = delete_action

        chosen = menu.exec_(self.table.viewport().mapToGlobal(position))
        if chosen is open_form:
            self._on_open_contract_clicked()
        elif chosen is open_folder:
            self._on_open_folder_clicked()
        elif chosen is delete_action:
            self.delete_row(row)

    def delete_row(self, row: Dict[str, Any]) -> int:
        """
        Удаляет одну запись журнала после подтверждения.

        Удаляется только строка базы: файл договора в папке рейса остаётся
        (поэтому в вопросе это сказано прямо). Отменить удаление нельзя.

        :return: 1 — запись удалена, 0 — отказ или ошибка.
        """
        number = str(row.get("contract_number") or "").strip()
        date = str(row.get("contract_date") or "").strip()
        title = " ".join(part for part in (number, date) if part) or "без номера"
        answer = QMessageBox.question(
            self,
            "Удалить запись",
            f"Удалить договор {title} из журнала?\n\n"
            "Файл договора в папке рейса останется на месте. "
            "Отменить это действие нельзя.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return 0
        return self.clean_journal("selected", row)

    def _on_open_contract_clicked(self) -> None:
        """«Открыть в форме»: восстановить договор во вкладках главного окна."""
        row = self.current_row()
        if row is None:
            return
        if self._on_open_contract is None:
            self.status_label.setText("Открыть в форме можно только из главного окна")
            return
        try:
            self._on_open_contract(row)
        except Exception as error:  # noqa: BLE001 — окно не должно падать
            logger.exception("Журнал договоров: не удалось открыть договор в форме")
            QMessageBox.critical(
                self, "Журнал договоров",
                "Не удалось открыть договор в форме:\n"
                f"{error}",
            )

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
        folder = self.row_folder(row)
        if not folder:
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

    def _on_clean_clicked(self) -> None:
        """«Очистить журнал…»: что чистить — спрашиваем отдельным окном."""
        row = self.current_row()
        dialog = JournalCleanDialog(self, has_selection=row is not None)
        if dialog.exec_() != QDialog.Accepted:
            return
        scope = dialog.selected_scope()
        if not scope:
            return
        self.clean_journal(scope, row)

    def clean_journal(
        self, scope: str, row: Optional[Dict[str, Any]] = None
    ) -> int:
        """
        Удаляет записи журнала (только база, файлы договоров остаются).

        :param scope: «selected» (нужна `row`), «duplicates» или «all»;
        :param row: выбранная запись для scope = «selected»;
        :return: сколько записей удалено.
        """
        removed = 0
        try:
            if scope == "selected":
                if row is None:
                    self.status_label.setText("Нечего удалять — строка не выбрана")
                    return 0
                removed = 1 if delete_contract(int(row["id"])) else 0
            elif scope == "duplicates":
                removed = int(delete_duplicate_contracts())
            elif scope == "all":
                answer = QMessageBox.question(
                    self,
                    "Очистить журнал",
                    "Удалить ВСЕ записи журнала?\n\n"
                    "Договоры в папке output/ и справочники останутся на месте. "
                    "Отменить это действие нельзя.",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if answer != QMessageBox.Yes:
                    return 0
                removed = int(clear_contracts())
            else:
                logger.warning(f"Журнал договоров: неизвестное действие '{scope}'")
                return 0
        except Exception as error:  # noqa: BLE001 — окно не должно падать
            logger.exception("Журнал договоров: ошибка очистки")
            QMessageBox.critical(
                self, "Очистить журнал",
                "Не удалось удалить записи:\n"
                f"{error}",
            )
            return 0

        self.reload()
        self.status_label.setText(f"Удалено записей: {removed}")
        logger.info(f"Журнал договоров: удалено записей {removed} (действие {scope})")
        QMessageBox.information(
            self, "Очистить журнал",
            f"Удалено записей: {removed}.\n"
            "Файлы договоров в папке output/ не тронуты.",
        )
        return removed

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
    "CLEAN_SCOPES",
    "COLUMNS",
    "ContractsJournalDialog",
    "JournalCleanDialog",
    "TYPE_TITLES",
    "document_names",
    "folder_with_document",
    "format_money",
    "format_saved",
    "name_tokens",
    "resolved_ride_folder",
    "ride_folder",
    "stored_ride_folder",
    "type_title",
    "write_journal_xlsx",
]
