#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Вкладка «Перевозимые автомобили» (Экспедиторство).

Таблица машин с колонками:
  - VIN-код            (обязательная)
  - Марка/Модель       (обязательная)
  - Тип ТС             (обязательная)
  - Погрузка           (выпадающий список точек маршрута)
  - Выгрузка           (выпадающий список точек маршрута)
  - Масса              (поле строки для зеркала, в бланк не печатается)
  - Госномер, Год выпуска, Цвет — необязательные: элементы справочной
    карточки машины, в бланк договора перевозки они не печатаются
    (см. `ui/widgets/columns.py::VEHICLE_COLUMNS`).

Точка маршрута в строке машины — это не колонка, а ВЫБОР из списка точек
вкладки «Условия договора». В данных строки она отдаётся тремя полями:
номером пункта списка (``loading_index``), адресом (``loading_address``) и
ссылкой на запись справочника адресов (``loading_address_id``) — адрес и
ссылку переносит зеркало в клиентские типы (ШАГ «Зеркало машин»).

ШАГ FIX-6 (часть B):
  * колонки «Госномер», «Цвет» и «Год выпуска» убраны из таблицы
    по умолчанию — оператор их не заполнял, а дефолт «текущий год»
    вводил в заблуждение;
  * состав колонок настраивается: правый клик по шапке → «Какие колонки
    показывать» (галочки), выбор сохраняется в QSettings;
  * ширины: VIN 180, Марка 180, Тип ТС 140, Погрузка 250, Выгрузка 350 —
    все колонки тянутся мышью, лишнее уходит в горизонтальную прокрутку;
  * подсказка показывает полный текст ячейки.

Скрытая колонка НЕ теряет данные: значения лежат в `self._store`
(по строке таблицы) и читаются `get_data()` независимо от того, видна
колонка или нет. Показать колонку обратно — тем же меню.

Списки точек маршрута в колонках «Погрузка» / «Выгрузка» строятся из данных
вкладки «Условия договора»: если у точки есть наименование салона
(ШАГ FIX-2.5), оно показывается перед адресом.

ШАГ «Перетаскивание строк ТС»:
  * строки таблицы переносятся МЫШЬЮ: оператор тащит строку за любое место
    и меняет порядок машин. Порядок строк — это порядок ТС в договоре, а он
    связан с порядком городов выгрузки, поэтому менять его нужно без
    перепечатывания строк;
  * переносится строка ЦЕЛИКОМ — VIN, марка, тип ТС, погрузка, выгрузка,
    год, цвет: виджеты ячеек (QComboBox, QSpinBox) не теряются и значения
    не сбрасываются (см. `ui/widgets/row_reorder.py`);
  * хранилище строк (`_store`) переставляется тем же законом, что и строки,
    поэтому значения скрытых колонок остаются у своей машины;
  * пока идёт распознавание, строки тащить нельзя (`set_reorder_enabled`).
"""

import logging
from typing import Any, Dict, List, Optional, Tuple

from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout,
    QTableWidget, QTableWidgetItem, QMessageBox,
    QComboBox, QSpinBox, QLabel, QToolTip,
)
from PyQt5.QtCore import QEvent, Qt, pyqtSignal

from PyQt5.QtGui import QBrush, QColor

from core.mirror import address_link
from core.utils.address_utils import normalize_salon_text, short_place_label
from ui.tabs.base_tab import TabMixin
from ui.widgets import RecognitionPanel
from ui.widgets.columns import (
    FIELD_BRAND, FIELD_COLOR, FIELD_LOADING, FIELD_LOADING_ADDRESS,
    FIELD_LOADING_ADDRESS_ID, FIELD_MASS, FIELD_PLATE, FIELD_TYPE,
    FIELD_UNLOADING, FIELD_UNLOADING_ADDRESS, FIELD_UNLOADING_ADDRESS_ID,
    FIELD_VIN, FIELD_YEAR, VEHICLE_COLUMNS,
)
from ui.widgets.row_reorder import ReorderableTable, moved_row_index
from ui.widgets.table_helpers import (
    MODE_FIXED, has_warning_tooltip, install_column_settings_menu,
    install_tooltip_on_table, set_warning_tooltip, setup_keyed_table,
)
from ui import theme

logger = logging.getLogger("ui.tabs.vehicles_tab")

# Значение «не привязано» — попадает во все точки
NO_POINT = "— (все)"

#: Типы ТС для выпадающего списка колонки «Тип ТС».
#: «Эвакуатор» — спецмашина, которая тоже перевозится автовозом: в
#: таблицу договора она попадает наравне с легковыми, и тип не должен
#: теряться при сохранении. Остальные спецмашины (самосвал, кран и т. п.)
#: приходят из импорта/распознавания и тоже сохраняются — см.
#: _make_type_combo: незнакомый тип добавляется пунктом списка, а не
#: подменяется «Легковым автомобилем».
VEHICLE_TYPES = [
    "Легковой автомобиль", "Тягач", "Прицеп", "Фургон", "Автобус",
    "Эвакуатор",
]

#: Длина VIN по стандарту (ISO 3779). VIN другой длины — ненадёжный:
#: он не проходит проверку `core/recognizer.py::DataMapper.vin_is_valid`,
#: и его ячейка подсвечивается оператору. Число выписано отдельно, чтобы
#: вкладка не тянула ядро распознавания ради одной константы.
VIN_LENGTH = 17

#: Ключ QSettings: состав колонок и раскладка ширин этой таблицы.
COLUMNS_STORAGE_KEY = "ui/vehicles/columns"
#: Ключ ширин поднят до v2 вместе с короткими подписями точек: сохранённые
#: раньше ширины оператор растягивал под длинные адреса в ячейках, и с
#: короткими подписями они оставляли половину таблицы пустой. Раскладка
#: восстанавливается заново, дальше тянется мышью и запоминается как обычно.
WIDTHS_STORAGE_KEY = "ui/vehicles/widths_v2"

#: Ширины колонок по умолчанию (ШАГ FIX-6, часть B2).
COLUMN_WIDTHS: Dict[str, int] = {
    FIELD_VIN: 170,
    FIELD_BRAND: 180,
    FIELD_TYPE: 120,
    FIELD_LOADING: 200,
    FIELD_UNLOADING: 200,
    FIELD_MASS: 90,
    FIELD_PLATE: 120,
    FIELD_YEAR: 90,
    FIELD_COLOR: 110,
}

#: Нижние границы: уже этого колонка не сжимается (шапка не «схлопывается»).
COLUMN_MINIMUMS: Dict[str, int] = {
    FIELD_VIN: 120,
    FIELD_BRAND: 140,
    FIELD_TYPE: 100,
    FIELD_LOADING: 150,
    FIELD_UNLOADING: 150,
    FIELD_MASS: 70,
    FIELD_PLATE: 100,
    FIELD_YEAR: 80,
    FIELD_COLOR: 90,
}


class _NoDefaultSpin(QSpinBox):
    """
    Поле года выпуска без «дефолтного» значения.

    Год не подставляется сам: пустое поле печатает прочерк
    (`setSpecialValueText("—")`), а не текущий год. Раньше вкладка ставила
    текущий год всем машинам — в договоре это выглядело как заполненное
    поле, которого оператор не вводил.
    """

    def __init__(self, year: Any = None):
        super().__init__()
        self.setRange(0, 2100)
        self.setSpecialValueText("—")
        self.set_year(year)

    def set_year(self, year: Any) -> None:
        """Ставит год; пустое или неразбираемое значение — прочерк."""
        try:
            value = int(year or 0)
        except (TypeError, ValueError):
            value = 0
        self.setValue(value if 0 <= value <= 2100 else 0)

    def year(self) -> int:
        """Год числом; 0 — «не указан»."""
        return int(self.value())


class _PointCombo(QComboBox):
    """
    Список точек маршрута: в подсказке — полный адрес выбранной точки.

    В ячейке таблицы подпись короткая («Погрузка 1 — Чехов»): иначе адрес в
    шесть строк не помещается и режется посреди «тер. Пром…». Полный адрес
    нужен здесь же — навести мышь и прочитать.
    """

    def event(self, event):
        if event.type() == QEvent.ToolTip:
            data = self.currentData()
            address = ""
            if isinstance(data, dict):
                address = str(data.get("address") or "").strip()
            if address:
                QToolTip.showText(event.globalPos(), address, self)
                return True
        return super().event(event)


class VehiclesTab(TabMixin, QWidget):
    """
    Вкладка с таблицей транспортных средств.
    """

    recognize_requested = pyqtSignal(str)

    #: Запрос импорта таблицы Excel (кнопка «Импорт из Excel»).
    #: Само окно импорта открывает главное окно: вкладка не знает, из какого
    #: файла и в какое окно переносить, и не должна знать.
    import_requested = pyqtSignal()

    # ── Действия вкладки (ЭТАП 2B) ──
    create_contract_requested = pyqtSignal()
    clear_requested = pyqtSignal()

    #: Описание колонок: ключ, заголовок, обязательность (ШАГ FIX-6, часть B3).
    #: Номера колонок НЕ меняются при настройке состава — колонки прячутся,
    #: а не удаляются (иначе съехали бы делегаты и сохранённая раскладка).
    COLUMN_SPECS = VEHICLE_COLUMNS

    # Колонки таблицы — номера внутренние, стабильные.
    # Новые колонки добавляются В КОНЕЦ: номера существующих не меняются
    # (иначе сдвинулись бы делегаты и сохранённая раскладка).
    COL_VIN = 0
    COL_BRAND = 1
    COL_TYPE = 2
    COL_LOADING = 3
    COL_UNLOADING = 4
    COL_PLATE = 5
    COL_YEAR = 6
    COL_COLOR = 7
    COL_MASS = 8

    #: Заголовки по номерам колонок.
    COLUMNS = [spec.title for spec in VEHICLE_COLUMNS]

    #: Номер колонки по ключу поля (для чтения/записи ячеек).
    COLUMN_INDEX: Dict[str, int] = {
        FIELD_VIN: COL_VIN,
        FIELD_BRAND: COL_BRAND,
        FIELD_TYPE: COL_TYPE,
        FIELD_LOADING: COL_LOADING,
        FIELD_UNLOADING: COL_UNLOADING,
        FIELD_PLATE: COL_PLATE,
        FIELD_YEAR: COL_YEAR,
        FIELD_COLOR: COL_COLOR,
        FIELD_MASS: COL_MASS,
    }

    def __init__(self):
        super().__init__()

        layout = QVBoxLayout(self)

        # ── Панель распознавания ──
        # Кнопки «📥 Импорт из файла» здесь нет (задание оператора
        # 06.12.2026): файл реквизитов организации к списку машин отношения
        # не имеет, а «📥 Импорт из Excel» ниже — про машины.
        self.recognition_panel = RecognitionPanel(
            placeholder="Вставьте текст с VIN-кодами автомобилей...",
            show_file_import_button=False,
        )
        self.recognition_panel.recognize_requested.connect(self._on_recognize_requested)
        layout.addWidget(self.recognition_panel)

        # ── Кнопки управления ──
        button_layout = QHBoxLayout()

        self.btn_add = theme.secondary_button("Добавить ТС")
        self.btn_add.clicked.connect(self._on_add_vehicle)
        button_layout.addWidget(self.btn_add)

        self.btn_remove = theme.danger_button("Удалить ТС")
        self.btn_remove.clicked.connect(self._on_remove_vehicle)
        button_layout.addWidget(self.btn_remove)

        # ── Импорт таблицы заказчика ──
        # Таблицу (`Новая таблица.xlsx` и подобные) оператор получает от
        # заказчика: VIN, марка и точки маршрута уже есть в файле, и вносить
        # их руками не нужно. Кнопка живёт здесь, рядом с «Добавить ТС»:
        # это то же действие — пополнить таблицу машин.
        self.btn_import_excel = theme.secondary_button(
            "📥 Импорт из Excel",
            tooltip="Занести машины, места погрузки/выгрузки и маршрут из "
                    "таблицы заказчика",
        )
        self.btn_import_excel.clicked.connect(self._on_import_requested)
        button_layout.addWidget(self.btn_import_excel)

        # ── Масса и габариты по модели ──
        # Сначала ищем в справочнике моделей (точно), затем спрашиваем
        # GigaChat и показываем черновик на подтверждение. Автоматически
        # в накладную цифры модели не попадают: проверяет оператор.
        self.btn_specs = theme.secondary_button(
            "🔎 Габариты",
            tooltip="Масса и габариты выделенной машины: из справочника "
                    "моделей, а если там нет — черновик от GigaChat на проверку",
        )
        self.btn_specs.clicked.connect(self._on_lookup_specs)
        button_layout.addWidget(self.btn_specs)

        button_layout.addStretch()

        # ── Подпись о ненадёжных VIN (пустая, пока всё в порядке) ──
        self.vin_warning = QLabel("")
        self.vin_warning.setObjectName("vinWarning")
        self.vin_warning.setWordWrap(True)
        self.vin_warning.setVisible(False)
        button_layout.addWidget(self.vin_warning)

        layout.addLayout(button_layout)

        # ── Таблица ТС ──
        # `ReorderableTable` — та же таблица плюс перенос строк мышью:
        # строку тащат за любое место, вместе с ней едут её виджеты.
        self.table = ReorderableTable(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)

        header = self.table.horizontalHeader()

        # ── Колонки за заголовки НЕ двигаются (C.6) ──
        # Шапка остаётся на месте: мышь в этой таблице тащит СТРОКИ.
        # Раньше колонку можно было подвинуть за заголовок — вместе с
        # переносом строк в одной шапке оказалось бы два перетаскивания,
        # а порядок колонок между запусками всё равно не сохранялся.
        header.setSectionsMovable(False)

        # ── Значения скрытых колонок живут здесь, а не только в ячейках ──
        # Ключ — строка таблицы; значение — словарь полей машины.
        self._store: Dict[int, Dict[str, Any]] = {}

        self._setup_columns()

        self.table.setEditTriggers(
            QTableWidget.DoubleClicked | QTableWidget.EditKeyPressed
        )

        # Строка переехала — хранилище строк и подсветка VIN за ней.
        self.table.rows_moved.connect(self._on_rows_moved)

        layout.addWidget(self.table)

        # ── Кэш текущих списков точек ──
        self._loadings_points: List[Dict[str, str]] = []
        self._unloadings_points: List[Dict[str, str]] = []

        # ── Панель действий внизу вкладки (ЭТАП 2B) ──
        self._tab_actions = self._build_tab_actions()
        layout.addWidget(self._tab_actions)

        logger.debug(
            "VehiclesTab инициализирована: колонок %s, колонок по умолчанию %s",
            len(self.COLUMNS), len(self.COLUMN_SPECS),
        )

    # ─────────────────────────────────────────────────────────
    # Настройка таблицы: ширины, подсказки, состав колонок
    # ─────────────────────────────────────────────────────────

    def _setup_columns(self) -> None:
        """
        Ширины, подсказки и меню состава колонок (ШАГ FIX-6, часть B).

        Все колонки — Interactive (оператор тянет границы мышью), ширины
        заданы по умолчанию, лишнее уходит в горизонтальную прокрутку
        (политику прокрутки Qt включает сам, когда сумма ширин больше
        ширины таблицы). Раскладка и состав колонок сохраняются в QSettings.
        """
        setup_keyed_table(
            self.table,
            [(spec.key, MODE_FIXED, COLUMN_WIDTHS.get(spec.key, 120))
             for spec in self.COLUMN_SPECS],
            column_index_by_key=self.COLUMN_INDEX,
            storage_key=WIDTHS_STORAGE_KEY,
            minimums=COLUMN_MINIMUMS,
        )

        install_tooltip_on_table(self.table)
        install_column_settings_menu(
            self.table,
            self.COLUMN_SPECS,
            storage_key=COLUMNS_STORAGE_KEY,
            on_changed=self._reapply_column_widths,
        )

        # Оператор поправил ячейку — подсветка VIN пересчитывается сразу.
        self.table.itemChanged.connect(self._on_item_changed)

    def _on_lookup_specs(self) -> None:
        """
        Кнопка «🔎 Габариты»: масса и габариты выделенной машины по модели.

        Порядок: справочник моделей (проверенные данные) → GigaChat
        (черновик с подтверждением). В накладную масса попадает только
        после ответа оператора; подтверждённое сохраняется в справочник.
        """
        from services.etrn.model_specs import KIND_CARGO, get_spec
        from services.etrn.model_specs_llm import (
            CONFIDENCE_MIN,
            SpecsUnavailable,
            apply_result,
            ask_model_specs,
        )

        row = self.table.currentRow()
        if row < 0:
            QMessageBox.information(self, "Габариты", "Выберите строку машины.")
            return
        model = self._cell_text(row, FIELD_BRAND).strip()
        if not model:
            QMessageBox.information(
                self, "Габариты",
                "У машины не заполнена марка/модель — искать нечего.",
            )
            return

        spec = get_spec(KIND_CARGO, model)
        if spec:
            mass = str(spec.get("mass_kg") or "").strip()
            if mass:
                self._set_mass(row, mass)
            dimensions = " × ".join(
                str(spec.get(key) or "—") for key in ("length_m", "width_m", "height_m")
            )
            QMessageBox.information(
                self, "Габариты",
                f"Данные из справочника моделей.\n\n"
                f"Масса: {mass or '—'} кг\nГабариты: {dimensions} м",
            )
            return

        try:
            result = ask_model_specs(KIND_CARGO, model)
        except SpecsUnavailable as exc:
            logger.warning("GigaChat недоступен: %s", type(exc).__name__)
            QMessageBox.warning(
                self, "Габариты",
                "GigaChat недоступен. Проверьте ключ в настройках или "
                "впишите массу вручную.",
            )
            return
        if not result:
            QMessageBox.information(
                self, "Габариты",
                "Ни в справочнике, ни у GigaChat нет точных данных по этой "
                "модели. Впишите массу вручную.",
            )
            return

        values = result["values"]
        lines = [f"Модель: {model}", ""]
        if values.get("mass_kg"):
            lines.append(f"Масса: {values['mass_kg']} кг")
        if values.get("length_m"):
            lines.append(
                "Габариты: "
                + " × ".join(
                    str(values.get(key) or "—")
                    for key in ("length_m", "width_m", "height_m")
                )
                + " м"
            )
        if result.get("reason"):
            lines.append(f"Основание: {result['reason']}")
        if result.get("confidence", 0) < CONFIDENCE_MIN:
            lines.append(
                f"\nУверенность модели: {result['confidence']:.2f} — "
                "обязательно сверьте с ОТТС."
            )
        lines.append("\nПрименить и запомнить в справочнике?")
        answer = QMessageBox.question(
            self, "Габариты — черновик GigaChat", "\n".join(lines),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        if values.get("mass_kg"):
            self._set_mass(row, values["mass_kg"], draft=True)
        apply_result(KIND_CARGO, model, result)
        QMessageBox.information(
            self, "Габариты",
            "Масса подставлена, характеристики сохранены в справочник моделей.",
        )

    def _set_mass(self, row: int, value: str, *, draft: bool = False) -> None:
        """
        Записывает массу в ячейку строки (габариты в таблице не колонка).

        :param draft: True — значение пришло от GigaChat: клетка помечается
                      цветом и подсказкой, проверять по ОТТС обязательно
        """
        index = self.COLUMN_INDEX.get(FIELD_MASS)
        if index is None:
            return
        item = QTableWidgetItem(str(value))
        if draft:
            item.setBackground(QBrush(QColor(92, 78, 18)))
            item.setToolTip("Черновик GigaChat — проверьте по ОТТС")
        self.table.setItem(row, index, item)
        self._remember_row(row)

    def _on_import_requested(self) -> None:
        """
        Нажата кнопка «Импорт из Excel».

        Вкладка только сообщает о намерении: файл выбирают и переносят в
        форму через окно импорта (его открывает главное окно). Так вкладка
        остаётся про таблицу ТС и не знает про Excel и диалоги.
        """
        logger.debug("VehiclesTab: запрошен импорт таблицы Excel")
        self.import_requested.emit()

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        """
        Правка ячейки: пересчитывает подсветку VIN и подпись о ненадёжных.

        Именно пересчёт целиком, а не перекраска одной ячейки: оператор мог
        не только испортить VIN, но и починить его — тогда число в подписи
        должно уменьшиться.
        """
        if item is not None and item.column() == self.COL_VIN:
            self.refresh_vin_warnings()

    # ─────────────────────────────────────────────────────────
    # Проверка VIN: 17 символов, латиница и цифры
    # ─────────────────────────────────────────────────────────

    @staticmethod
    def vin_is_reliable(vin: Any) -> bool:
        """
        Похоже ли значение ячейки на настоящий VIN.

        VIN — ровно 17 символов; пустая ячейка надёжной не считается, но и
        ненадёжной тоже: у новой строки VIN ещё не введён, и подсвечивать
        нечего (см. `_mark_row_vin`).
        """
        value = "" if vin is None else str(vin).strip()
        return len(value) == VIN_LENGTH

    def _mark_row_vin(self, row: int) -> None:
        """
        Подсвечивает ячейку VIN, если он не 17 символов.

        Модель распознавания иногда возвращает VIN короче: часть символов
        теряется при чтении документа или при склейке строк. Такой VIN в
        договор печатать нельзя, и оператор должен увидеть это сразу —
        ячейка получает жёлтый фон темы и подсказку с длиной значения.

        Подсказка-предупреждение ставится через `set_warning_tooltip`: она
        начинается знаком «⚠», и общий помощник подсказок (наведение мыши)
        её не затирает. У надёжного VIN подсказку НЕ очищаем — её ставит
        тот же помощник, и очистка стёрла бы её.
        """
        index = self.COL_VIN
        item = self.table.item(row, index)
        if item is None:
            return

        value = item.text().strip()
        reliable = self.vin_is_reliable(value)

        if not value or reliable:
            item.setBackground(QBrush())
            # Подсказку-предупреждение снимаем, чужую (текст ячейки) не трогаем.
            if has_warning_tooltip(item):
                set_warning_tooltip(item, "")
        else:
            item.setBackground(QBrush(theme.warning_cell_color()))
            set_warning_tooltip(
                item,
                f"VIN {len(value)} символов вместо {VIN_LENGTH} — "
                f"проверьте по документу",
            )

    def refresh_vin_warnings(self) -> None:
        """
        Пересчитывает подсветку VIN и подпись «ненадёжных VIN: N».

        Вызывается после заполнения таблицы (распознавание, импорт, загрузка
        записи) и после правки ячейки оператором.
        """
        suspicious = 0
        for row in range(self.table.rowCount()):
            self._mark_row_vin(row)
            value = self._cell_text(row, FIELD_VIN)
            if value and not self.vin_is_reliable(value):
                suspicious += 1

        self._set_vin_warning(suspicious)

    def _set_vin_warning(self, suspicious: int) -> None:
        """Показывает подпись о ненадёжных VIN (или прячет её)."""
        label = getattr(self, "vin_warning", None)
        if label is None:
            return

        if suspicious:
            label.setText(
                f"⚠ Ненадёжных VIN: {suspicious}. "
                f"VIN должен быть из {VIN_LENGTH} символов — проверьте по документу."
            )
            label.setStyleSheet(theme.warning_text_qss())
            label.setVisible(True)
        else:
            label.setText("")
            label.setStyleSheet("")
            label.setVisible(False)

    def _reapply_column_widths(self) -> None:
        """
        Возвращает ширины после смены состава колонок.

        Показанная обратно колонка могла остаться с нулевой шириной (её
        ни разу не показывали) — доводим до значения по умолчанию, если
        сохранённой раскладки для неё нет.
        """
        header = self.table.horizontalHeader()
        for key, index in self.COLUMN_INDEX.items():
            if self.table.isColumnHidden(index):
                continue
            if header.sectionSize(index) < COLUMN_MINIMUMS.get(key, 80):
                header.resizeSection(index, COLUMN_WIDTHS.get(key, 120))

    # ─────────────────────────────────────────────────────────
    # Значения строки: ячейка + хранилище скрытых колонок
    # ─────────────────────────────────────────────────────────

    def _cell_text(self, row: int, field: str) -> str:
        """
        Текст ячейки по КЛЮЧУ поля: работает и для скрытой колонки.

        Скрытая колонка остаётся в модели — `item()` её отдаёт как обычно.
        Если ячейки нет вовсе (строка создана до появления колонки),
        значение берётся из хранилища строки: данные не теряются.
        """
        index = self.COLUMN_INDEX.get(field)
        if index is None:
            return ""

        item = self.table.item(row, index)
        if item is not None:
            return item.text().strip()

        stored = self._store.get(row, {}).get(field)
        return "" if stored is None else str(stored).strip()

    def _combo_value(self, row: int, field: str) -> str:
        """Значение выпадающего списка по ключу поля (или пусто)."""
        index = self.COLUMN_INDEX.get(field)
        if index is None:
            return ""

        widget = self.table.cellWidget(row, index)
        if isinstance(widget, QComboBox):
            return widget.currentText()
        return ""

    def _point_index(self, row: int, field: str) -> int:
        """Индекс выбранной точки (1..N) или 0, если «— (все)»."""
        index = self.COLUMN_INDEX.get(field)
        if index is None:
            return 0

        combo = self.table.cellWidget(row, index)
        if not isinstance(combo, QComboBox):
            return 0

        return combo.currentIndex()

    def _year_value(self, row: int) -> int:
        """Год выпуска числом; 0 — «не указан» (пустое поле)."""
        spin = self.table.cellWidget(row, self.COL_YEAR)
        if isinstance(spin, _NoDefaultSpin):
            return spin.year()
        return 0

    def _remember_row(self, row: int) -> None:
        """
        Складывает значения строки в хранилище.

        Нужно перед удалением строки и при перерисовке: если колонку
        прячут, значения её ячеек всё равно должны читаться `get_data()`.
        """
        values: Dict[str, Any] = {}
        for field, index in self.COLUMN_INDEX.items():
            widget = self.table.cellWidget(row, index)
            if isinstance(widget, QComboBox):
                values[field] = widget.currentText()
            elif isinstance(widget, _NoDefaultSpin):
                values[field] = widget.year()
            else:
                item = self.table.item(row, index)
                values[field] = item.text().strip() if item is not None else ""
        self._store[row] = values

    def _drop_row_memory(self, row: int) -> None:
        """Сдвигает хранилище строк после удаления строки `row`."""
        self._store = {
            (key - 1 if key > row else key): value
            for key, value in self._store.items()
            if key != row
        }

    # ─────────────────────────────────────────────────────────
    # Перенос строк мышью (ШАГ «Перетаскивание строк ТС»)
    # ─────────────────────────────────────────────────────────

    def set_reorder_enabled(self, enabled: bool) -> None:
        """
        Разрешает или запрещает перенос строк мышью (C.5).

        Пока идёт распознавание, строки тащить нельзя: список ТС прямо сейчас
        переписывается ответом модели, и перенос под ним потерялся бы.
        """
        self.table.set_row_reorder_enabled(enabled)

    def _on_rows_moved(self, source: int, target: int) -> None:
        """
        Строка переехала мышью: данные строки — за ней.

        Саму строку (ячейки и виджеты) уже перенёс `ReorderableTable`; здесь
        переставляется хранилище строк и пересчитывается подсветка VIN: она
        привязана к строке, а строка уехала.
        """
        self._reorder_store(source, target)
        self.refresh_vin_warnings()
        logger.info("Порядок ТС изменён: строка %s → строка %s",
                    source + 1, target + 1)

    def _reorder_store(self, source: int, target: int) -> None:
        """
        Переставляет записи хранилища тем же законом, что и строки таблицы.

        Ключ хранилища — номер строки таблицы, поэтому перенос строки обязан
        перенести и её запись: иначе значения скрытых колонок остались бы у
        прежней строки (в них лежат госномер, год и цвет машины, когда
        колонка спрятана).
        """
        self._store = {
            moved_row_index(row, source, target): values
            for row, values in self._store.items()
        }

    # ─────────────────────────────────────────────────────────
    # Синхронизация списков точек с contract_tab
    # ─────────────────────────────────────────────────────────

    def update_loadings_list(self, loadings: List[Dict[str, Any]]) -> None:
        """
        Обновляет выпадающий список погрузок в каждой строке.

        loadings — список словарей {'name', 'address', 'date', 'time_window'}
        (у точки, выбранной из справочника, есть ещё 'address_id' — ссылка
        на запись справочника адресов). Наименование салона необязательно
        (ШАГ FIX-2.5): точка, введённая руками, приходит без него, и список
        выглядит как раньше.

        Сама запись точки кладётся в пункт списка СКРЫТЫМИ данными
        (``itemData``): по ней `get_data()` отдаёт адрес и ссылку на
        справочник независимо от того, как подписан пункт.
        """
        self._loadings_points = loadings or []
        self._refresh_all_combos(
            self.COL_LOADING,
            self._build_point_entries(self._loadings_points, "Погрузка"),
        )
        logger.debug(f"Список погрузок обновлён: {len(self._loadings_points)} шт.")

    def update_unloadings_list(self, unloadings: List[Dict[str, Any]]) -> None:
        """Обновляет выпадающий список выгрузок в каждой строке."""
        self._unloadings_points = unloadings or []
        self._refresh_all_combos(
            self.COL_UNLOADING,
            self._build_point_entries(self._unloadings_points, "Выгрузка"),
        )
        logger.debug(f"Список выгрузок обновлён: {len(self._unloadings_points)} шт.")

    @staticmethod
    def _build_point_entries(
        points: List[Dict[str, Any]], title: str
    ) -> List[Tuple[str, Dict[str, Any]]]:
        """
        Пункты выпадающего списка точек: [(подпись, запись точки)].

        Первый пункт — «— (все)» с пустой записью, далее КОРОТКО:
        «Погрузка 1 — Чехов», «Выгрузка 2 — Автобиография». В ячейке видно,
        куда машина едет, и список читается за секунду; полный адрес точки
        (шесть строк «Московская область, …») — в подсказке пункта и в
        подсказке ячейки.

        Раньше подпись содержала весь адрес: строка таблицы занимала всю
        ширину, адрес обрезался посреди «тер. Пром…», а выбрать точку
        списком было тяжело.

        Запись точки едет в пункте скрытыми данными: по ней `get_data()`
        берёт адрес и id записи справочника — сама подпись для этого
        не годится (она короткая и склеена для оператора).
        """
        entries: List[Tuple[str, Dict[str, Any]]] = [(NO_POINT, {})]
        for i, p in enumerate(points or [], 1):
            if not isinstance(p, dict):
                continue
            short = short_place_label(p.get("address"), p.get("name")
                                      or p.get("salon_name") or "")
            label = f"{title} {i} — {short}" if short else f"{title} {i}"
            entries.append((label, dict(p)))
        return entries

    @staticmethod
    def _add_point_items(combo: QComboBox,
                         entries: List[Tuple[str, Dict[str, Any]]]) -> None:
        """
        Кладёт пункты точек в список и вешает на каждый полный адрес.

        Подсказка пункта — единственное место в таблице, где адрес виден
        целиком: в самой ячейке он не помещается, а вкладка «Договор» далеко.
        """
        for label, point in entries:
            combo.addItem(label, point)
            address = str((point or {}).get("address") or "").strip()
            if address:
                combo.setItemData(combo.count() - 1, address, Qt.ToolTipRole)

    def _refresh_all_combos(self, column: int,
                            entries: List[Tuple[str, Dict[str, Any]]]) -> None:
        """
        Обновляет все QComboBox в указанной колонке.

        Сохраняет текущий выбор пользователя по АДРЕСУ выбранной точки, а не
        по подписи пункта. Подпись содержит порядковый номер («Выгрузка 1 —
        …»), поэтому после перестановки или замены точек она меняется у всех
        строк — и прежний выбор терялся: машины молча становились «— (все)»
        и в договоре печатались как «Машины без привязки к конкретной
        выгрузке». Теперь машина остаётся привязана к той же точке, даже
        если та переехала на другое место в списке или у неё сменилось
        наименование. Если адреса в новом списке нет (точку удалили),
        выбор сбрасывается: привязывать машину к чужой точке нельзя.
        """
        for row in range(self.table.rowCount()):
            combo = self.table.cellWidget(row, column)
            if not isinstance(combo, QComboBox):
                continue

            selected_key = ""
            if combo.currentIndex() > 0:
                selected_point = combo.currentData()
                if isinstance(selected_point, dict):
                    selected_key = self._point_identity(selected_point)

            combo.blockSignals(True)
            try:
                combo.clear()
                self._add_point_items(combo, entries)

                new_index = 0
                if selected_key:
                    for index in range(1, combo.count()):
                        point = combo.itemData(index)
                        if (isinstance(point, dict)
                                and self._point_identity(point) == selected_key):
                            new_index = index
                            break
                combo.setCurrentIndex(new_index)
            finally:
                combo.blockSignals(False)

    @staticmethod
    def _point_identity(point: Dict[str, Any]) -> str:
        """
        Адрес точки — её устойчивый признак для сохранения выбора в строке.

        Номер пункта и подпись зависят от порядка списка, поэтому для
        привязки машины не годятся. Сравнение — как у зеркала: без учёта
        регистра, «ё», кавычек и лишних пробелов.
        """
        address = str(point.get("address") or "").strip()
        if not address:
            return ""
        return " ".join(normalize_salon_text(address).split())

    # ─────────────────────────────────────────────────────────
    # Создание ячеек-виджетов
    # ─────────────────────────────────────────────────────────

    def _make_combo(self, column: int) -> QComboBox:
        """Создаёт QComboBox для колонки Погрузка/Выгрузка."""
        if column == self.COL_LOADING:
            points = self._loadings_points
            title = "Погрузка"
        else:
            points = self._unloadings_points
            title = "Выгрузка"

        combo = _PointCombo()
        self._add_point_items(combo, self._build_point_entries(points, title))
        return combo

    def _point_data(self, row: int, field: str) -> Dict[str, Any]:
        """
        Выбранная точка строки — её запись из списка точек маршрута.

        Запись лежит скрытыми данными пункта списка (``itemData``): так
        адрес и ссылка на справочник не зависят от подписи пункта.
        Пустой dict — точка не выбрана («— (все)») или список пуст.
        """
        index = self.COLUMN_INDEX.get(field)
        if index is None:
            return {}

        combo = self.table.cellWidget(row, index)
        if not isinstance(combo, QComboBox):
            return {}

        data = combo.currentData()
        return dict(data) if isinstance(data, dict) else {}

    def _point_link(self, row: int, field: str,
                    points: List[Dict[str, Any]]) -> Tuple[Any, str]:
        """
        Ссылка на запись справочника и адрес выбранной точки: (id, адрес).

        Ссылку и адрес считает правило ядра (`core.mirror.address_link`):
        id переносится как есть, если запись с таким id и тем же адресом
        есть в списке; точка без ссылки (введена вручную, старая запись)
        сопоставляется по нормализованному адресу. Дублей в справочнике
        не появляется — зеркало ничего в него не пишет.
        """
        point = self._point_data(row, field)
        return address_link(
            point.get("address_id"), point.get("address"), points
        )

    @staticmethod
    def _make_type_combo(vehicle_type: str = "") -> QComboBox:
        """
        Создаёт список типов ТС.

        Первый пункт — пустой: у новой строки тип НЕ выбран. Раньше здесь
        молча стоял «Легковой автомобиль», то есть тип попадал в данные
        без участия оператора (ШАГ FIX-6, часть C).

        Тип, которого нет в списке, не подменяется: спецмашина из импорта
        или распознавания («Эвакуатор», «Самосвал») добавляется отдельным
        пунктом и остаётся текущим. Иначе сохранение договора молча
        теряло тип, который оператор видит в документе.
        """
        combo = QComboBox()
        combo.addItem("")
        combo.addItems(VEHICLE_TYPES)
        if not vehicle_type:
            return combo

        index = combo.findText(vehicle_type)
        if index >= 0:
            combo.setCurrentIndex(index)
            return combo

        combo.addItem(vehicle_type)
        combo.setCurrentIndex(combo.count() - 1)
        return combo

    def _init_row(self, row: int, vehicle: Optional[Dict[str, Any]] = None) -> None:
        """
        Заполняет строку таблицы значениями машины.

        Год выпуска НЕ подставляется по умолчанию (ШАГ FIX-6, часть C):
        не пришёл в данных — поле пустое, в нём прочерк. Масса и адреса
        точек тоже не выдумываются: нет значения — пустая ячейка.

        Выбор точки в списках погрузки/выгрузки идёт по номеру пункта
        (``loading_index``/``unloading_index``) — так строка машины
        сохраняется и переносится распознаванием; адрес и ссылка на
        справочник берутся у выбранного пункта в `get_data()`.
        """
        vehicle = vehicle or {}

        for field in (FIELD_VIN, FIELD_BRAND, FIELD_PLATE, FIELD_COLOR,
                      FIELD_MASS):
            index = self.COLUMN_INDEX[field]
            item = QTableWidgetItem(self._as_text(vehicle.get(field)))
            self.table.setItem(row, index, item)

        self.table.setCellWidget(
            row, self.COL_TYPE,
            self._make_type_combo(self._as_text(vehicle.get(FIELD_TYPE))),
        )
        self.table.setCellWidget(
            row, self.COL_YEAR, _NoDefaultSpin(vehicle.get(FIELD_YEAR))
        )

        # ── Погрузка / Выгрузка ──
        loading_combo = self._make_combo(self.COL_LOADING)
        unloading_combo = self._make_combo(self.COL_UNLOADING)

        loading_index = vehicle.get(FIELD_LOADING, 0) or 0
        unloading_index = vehicle.get(FIELD_UNLOADING, 0) or 0

        if 0 <= loading_index < loading_combo.count():
            loading_combo.setCurrentIndex(loading_index)
        if 0 <= unloading_index < unloading_combo.count():
            unloading_combo.setCurrentIndex(unloading_index)

        self.table.setCellWidget(row, self.COL_LOADING, loading_combo)
        self.table.setCellWidget(row, self.COL_UNLOADING, unloading_combo)

        self._remember_row(row)

    @staticmethod
    def _as_text(value: Any) -> str:
        """
        Значение ячейки строкой.

        Пустое значение (None, 0, отсутствующий ключ) — пустая строка:
        `0.0 == falsy`, поэтому проверка идёт через `is None` (AGENTS.md § 5.2).
        """
        if value is None:
            return ""
        return str(value).strip()

    # ─────────────────────────────────────────────────────────
    # Добавление / удаление
    # ─────────────────────────────────────────────────────────

    def _on_add_vehicle(self) -> None:
        """Добавляет новую пустую строку в таблицу."""
        row = self.table.rowCount()
        self.table.insertRow(row)
        self._init_row(row)
        self.refresh_vin_warnings()

        logger.debug(f"Добавлено ТС: строка {row}")

    def _on_remove_vehicle(self) -> None:
        """Удаляет выбранную строку."""
        current_row = self.table.currentRow()

        if current_row < 0:
            QMessageBox.warning(self, "Удаление ТС", "Выберите строку для удаления.")
            return

        reply = QMessageBox.question(
            self,
            "Удалить ТС",
            f"Удалить ТС из строки {current_row + 1}?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )

        if reply == QMessageBox.Yes:
            self.table.removeRow(current_row)
            self._drop_row_memory(current_row)
            self._refresh_all_combos(
                self.COL_LOADING,
                self._build_point_entries(self._loadings_points, "Погрузка"),
            )
            self._refresh_all_combos(
                self.COL_UNLOADING,
                self._build_point_entries(self._unloadings_points, "Выгрузка"),
            )
            self.refresh_vin_warnings()
            logger.info(f"ТС удалено: строка {current_row}")

    # ─────────────────────────────────────────────────────────
    # Сбор данных
    # ─────────────────────────────────────────────────────────

    def get_data(self) -> List[Dict[str, Any]]:
        """
        Собирает данные ТС из таблицы.

        Читаются ВСЕ поля строки, включая скрытые колонки: состав колонок —
        это то, что оператор видит, а не то, что попадает в данные. Год и
        цвет не подставляются по умолчанию: нет значения — пусто.

        Точка маршрута отдаётся ТРЕМЯ полями: номер пункта списка (как
        раньше, для старых вызовов), её адрес и ссылка на запись справочника
        адресов (``loading_address`` / ``loading_address_id``). Адрес и
        ссылка — то, что переносит зеркало: у целевого окна нет списка
        погрузок источника, и номер пункта ему ничего не говорит.
        """
        vehicles = []
        for row in range(self.table.rowCount()):
            self._remember_row(row)

            loading_id, loading_address = self._point_link(
                row, FIELD_LOADING, self._loadings_points
            )
            unloading_id, unloading_address = self._point_link(
                row, FIELD_UNLOADING, self._unloadings_points
            )

            vehicle = {
                FIELD_VIN: self._cell_text(row, FIELD_VIN),
                FIELD_BRAND: self._cell_text(row, FIELD_BRAND),
                FIELD_PLATE: self._cell_text(row, FIELD_PLATE),
                FIELD_YEAR: self._year_value(row),
                FIELD_COLOR: self._cell_text(row, FIELD_COLOR),
                FIELD_TYPE: self._combo_value(row, FIELD_TYPE),
                FIELD_MASS: self._cell_text(row, FIELD_MASS),
                FIELD_LOADING: self._point_index(row, FIELD_LOADING),
                FIELD_UNLOADING: self._point_index(row, FIELD_UNLOADING),
                FIELD_LOADING_ADDRESS: loading_address,
                FIELD_UNLOADING_ADDRESS: unloading_address,
                FIELD_LOADING_ADDRESS_ID: loading_id,
                FIELD_UNLOADING_ADDRESS_ID: unloading_id,
            }

            if self._is_filled(vehicle):
                vehicles.append(vehicle)

        return vehicles

    @staticmethod
    def _is_filled(vehicle: Dict[str, Any]) -> bool:
        """
        Строка таблицы считается заполненной, если в ней есть хоть что-то.

        Раньше проверялись только VIN, марка и госномер: строка с одним
        годом, типом ТС или массой молча не попадала в данные.
        """
        for field in (FIELD_VIN, FIELD_BRAND, FIELD_PLATE, FIELD_COLOR,
                      FIELD_TYPE, FIELD_MASS):
            if str(vehicle.get(field) or "").strip():
                return True
        return bool(vehicle.get(FIELD_YEAR))

    # ─────────────────────────────────────────────────────────
    # Заполнение таблицы
    # ─────────────────────────────────────────────────────────

    def fill_data(self, vehicles: List[Dict[str, Any]], *, append=False,
                  imported=False) -> None:
        """
        Заполняет таблицу данными.

        Незаданные поля остаются пустыми: подстановки «текущий год» и
        «Легковой автомобиль» убраны (ШАГ FIX-6, часть C) — они выглядели
        как данные, введённые оператором. Параметр `imported` оставлен для
        совместимости: импорт документов и так приходит со своими значениями.
        """
        if not append:
            self.table.setRowCount(0)
            self._store.clear()

        for vehicle in vehicles:
            row = self.table.rowCount()
            self.table.insertRow(row)
            self._init_row(row, vehicle)

        self.refresh_vin_warnings()
        logger.info(f"Таблица ТС заполнена: {len(vehicles)} записей")

    # ─────────────────────────────────────────────────────────
    # Очистка
    # ─────────────────────────────────────────────────────────

    def clear(self) -> None:
        """Очищает таблицу."""
        self.table.setRowCount(0)
        self._store.clear()
        self.recognition_panel.clear()
        self.refresh_vin_warnings()
        logger.debug("Таблица ТС очищена")

    # ─────────────────────────────────────────────────────────
    # Вспомогательные методы
    # ─────────────────────────────────────────────────────────

    def _get_cell_text(self, row: int, col: int) -> str:
        """Текст ячейки по НОМЕРУ колонки (совместимость с импортом документов)."""
        item = self.table.item(row, col)
        if item:
            return item.text().strip()
        return ""

    def _get_spin_value(self, row: int, col: int) -> int:
        """Значение числового поля по НОМЕРУ колонки (год выпуска)."""
        widget = self.table.cellWidget(row, col)
        if isinstance(widget, _NoDefaultSpin):
            return widget.year()
        if isinstance(widget, QSpinBox):
            return widget.value()
        return 0

    def _get_combo_value(self, row: int, col: int) -> str:
        """Значение выпадающего списка по НОМЕРУ колонки."""
        widget = self.table.cellWidget(row, col)
        if isinstance(widget, QComboBox):
            return widget.currentText()
        return ""

    def get_field(self, row: int, field: str) -> Any:
        """
        Значение поля строки по КЛЮЧУ — для импорта документов.

        Работает и когда колонка скрыта: значение лежит в модели/хранилище.
        Год отдаётся числом (0 — не указан), остальные поля — строкой.
        """
        if field == FIELD_YEAR:
            return self._year_value(row)
        if field in (FIELD_TYPE, FIELD_LOADING, FIELD_UNLOADING):
            return self._combo_value(row, field)
        return self._cell_text(row, field)

    def set_field(self, row: int, field: str, value: Any) -> None:
        """
        Ставит значение поля строки по КЛЮЧУ — для импорта документов.

        Колонка может быть скрыта: ячейка всё равно обновляется, поэтому
        подтверждённое в импорте значение не теряется.
        """
        index = self.COLUMN_INDEX.get(field)
        if index is None:
            return

        if field == FIELD_YEAR:
            spin = self.table.cellWidget(row, index)
            if isinstance(spin, _NoDefaultSpin):
                spin.set_year(value)
            return

        if field in (FIELD_TYPE, FIELD_LOADING, FIELD_UNLOADING):
            combo = self.table.cellWidget(row, index)
            if isinstance(combo, QComboBox):
                text = self._as_text(value)
                found = combo.findText(text)
                if found >= 0:
                    combo.setCurrentIndex(found)
            return

        item = self.table.item(row, index)
        if item is None:
            item = QTableWidgetItem("")
            self.table.setItem(row, index, item)
        item.setText(self._as_text(value))
