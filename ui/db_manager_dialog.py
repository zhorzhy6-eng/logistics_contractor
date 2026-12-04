#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Диалог управления базой данных.
Позволяет просматривать, искать, редактировать, загружать и удалять:
- водителей (включая тягач и прицеп)
- заказчиков
- перевозчиков

Двойной клик по строке = загрузить запись в форму и закрыть диалог.

Сортировка: включена по клику на заголовок, при загрузке — по алфавиту.

Вкладка «Перевозчики» — дерево (ШАГ «Дерево перевозчиков»)
----------------------------------------------------------
Верхний уровень — перевозчики, дети — водители, привязанные к перевозчику
через `drivers.default_carrier_id`. Стрелка «+»/«−» раскрывает список;
двойной клик по перевозчику подтягивает ТОЛЬКО перевозчика (водителя
оператор впишет сам, если тот временный), двойной клик по водителю —
и водителя, и его перевозчика. Поиск фильтрует оба уровня: совпал
перевозчик — видны все его водители, совпал водитель — виден его
перевозчик и сам водитель.

Два режима работы
-----------------
Режим выбирается аргументом `open_tab` (шаг FIX-1-T2):

  * без него — прежний менеджер базы (кнопка «База данных» в
    «Экспедиторстве»): видны все три вкладки, запись уходит в форму
    по «📂 Загрузить в форму» или двойному клику и вызывается один из
    обработчиков on_load_driver / on_load_customer / on_load_carrier;
  * с ним — режим ВЫБОРА записи для конкретной вкладки: открывается одна
    вкладка (OPEN_TAB_*), кнопки создания, правки и удаления скрыты —
    диалог не меняет справочник, а только отдаёт выбранную запись в
    on_pick(record). Так справочник переиспользуют вкладки аренды, не
    обзаводясь собственной базой и не путая роли сторон.
  * в режиме выбора вкладки «Перевозчики» можно задать ВТОРОЙ обработчик —
    on_pick_driver: тогда двойной клик по водителю в дереве отдаёт оба
    уровня (перевозчика в on_pick, водителя в on_pick_driver). Так работает
    аренда: «Арендодатель» получает перевозчика, «Экипаж» — водителя.
    Без on_pick_driver поведение прежнее: уходит только перевозчик.

Роли аренды и таблицы справочника (см. db/database.py)
-----------------------------------------------------
  * Арендатор — НАША сторона договора аренды, её реквизиты лежат там же,
    где реквизиты заказчика: таблица customers (save_organization(...,
    is_carrier=False));
  * Арендодатель — вторая сторона, таблица carriers (is_carrier=True).
Отдельной таблицы для аренды нет и не заводится.
"""

import logging
from typing import Dict, Any, Optional, Callable, List, Set, Tuple

from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QTabWidget,
    QWidget, QTableWidget, QTableWidgetItem, QPushButton, QMessageBox, QLabel, QAbstractItemView,
    QLineEdit, QFormLayout, QScrollArea, QGroupBox, QTextEdit,
    QCheckBox, QComboBox, QDateEdit, QTreeWidget, QTreeWidgetItem,
)
from PyQt5.QtCore import Qt, QTimer, QDate

from core import audit

from db.database import (
    get_all_drivers,
    get_all_organizations,
    delete_driver,
    delete_organization,
    restore_driver,
    restore_organization,
    save_driver,
    save_organization,
    search_drivers,
    search_organizations,
    update_driver,
    update_organization,
    save_driver_vehicle,
    load_driver_vehicle,
    get_driver_carriers,
    link_driver_to_carrier,
    unlink_driver_from_carrier,
    set_default_carrier,
)

from ui import theme
from ui.carrier_drivers_dialog import CarrierDriversDialog
from ui.driver_carrier_dialog import DriverCarrierDialog
from ui.tabs.driver_tab import CARRIER_NONE_TITLE
from ui.widgets.table_helpers import (
    MODE_FIXED,
    install_tooltip_on_table, save_all_column_widths, setup_point_table,
)

# Константы вынесены в ui/db_manager_constants.py, но остаются
# доступны отсюда: на прежние имена опираются тесты и приватная часть.
from ui.db_manager_constants import (  # noqa: F401 — ре-экспорт
    OPEN_TAB_CARRIERS,
    OPEN_TAB_DRIVERS,
    OPEN_TAB_CUSTOMERS,
    OPEN_TAB_INDEX,
    ORGANIZATIONS_COLUMNS_CONFIG,
    DRIVERS_COLUMNS_CONFIG,
    ORGANIZATIONS_COLUMN_MINIMUMS,
    DRIVERS_COLUMN_MINIMUMS,
    CARRIER_TREE_HEADERS,
    CARRIER_TREE_COLUMNS_CONFIG,
    CARRIER_TREE_COLUMN_MINIMUMS,
    CARRIER_COL_NAME,
    CARRIER_COL_INN,
    CARRIER_COL_KPP,
    CARRIER_COL_DIRECTOR,
    CARRIER_COL_STATUS,
    NODE_COLUMN,
    NODE_RECORD_ROLE,
    NODE_KIND_ROLE,
    NODE_KIND_CARRIER,
    NODE_KIND_DRIVER,
    CARRIER_NODE_PREFIX,
    DRIVER_NODE_PREFIX,
    DRIVER_WITHOUT_NAME,
    DELETED_STATUS_TITLE,
    ORGANIZATIONS_WIDTHS_KEY,
    DRIVERS_WIDTHS_KEY,
    CARRIER_TREE_WIDTHS_KEY,
    DRIVER_CARRIERS_WIDTHS_KEY,
    DRIVER_COL_ID,
    DRIVER_COL_NAME,
    DRIVER_COL_CARRIER,
    DRIVER_COL_BIRTH_DATE,
    DRIVER_COL_PASSPORT,
    DRIVER_COL_PHONE,
    DRIVER_COL_STATUS,
    CARRIER_FILTER_ALL,
    CARRIER_FILTER_NONE,
)

# Диалоги редактирования вынесены в ui/db_manager_editors.py; имена
# ре-экспортируются, и подменяются тестами ИМЕННО в этом модуле.
from ui.db_manager_editors import (  # noqa: F401 — ре-экспорт
    DriverCarrierHistoryDialog,
    EditCarrierDialog,
    EditDriverDialog,
)
from ui.db_manager_tree import CarrierTreeMixin

logger = logging.getLogger("ui.db_manager_dialog")


class DbManagerDialog(CarrierTreeMixin, QDialog):
    """Диалог управления базой данных (менеджер записей или режим выбора)."""

    # Сколько строк максимум показывать при поиске
    # (защита от вывода тысяч строк в таблицу)
    SEARCH_LIMIT = 500

    def __init__(
        self,
        parent=None,
        on_load_driver: Optional[Callable] = None,
        on_load_customer: Optional[Callable] = None,
        on_load_carrier: Optional[Callable] = None,
        *,
        open_tab: str = "",
        show_deleted: bool = False,
        on_pick: Optional[Callable] = None,
        on_pick_driver: Optional[Callable] = None,
    ):
        """
        :param open_tab: "" — прежний менеджер базы (три вкладки, правка и
            удаление записей); "carriers" / "drivers" / "customers" — режим
            выбора записи: одна вкладка, кнопки правки скрыты, выбранная
            запись уходит в on_pick(record).
        :param show_deleted: показывать ли мягко удалённые записи. В режиме
            выбора по умолчанию скрыты: выбирать убранное из справочника
            незачем (переключатель на вкладке остаётся доступен).
        :param on_pick: обработчик выбранной записи в режиме выбора.
        :param on_pick_driver: ДОПОЛНИТЕЛЬНЫЙ обработчик водителя — только для
            режима выбора вкладки «Перевозчики» (open_tab="carriers").
            Двойной клик по водителю в дереве отдаёт ОБА уровня: перевозчика
            — как обычно, через on_pick, а водителя — сюда. Без этого
            обработчика поведение прежнее: уходит только перевозчик
            (см. _load_driver_node). Экспедиторство обработчик не задаёт.
        """
        super().__init__(parent)

        #: Режим выбора записи ("" — менеджер базы, как раньше).
        self.picker_tab = open_tab if open_tab in OPEN_TAB_INDEX else ""
        self.on_pick = on_pick
        self.on_pick_driver = on_pick_driver

        self.on_load_driver = on_load_driver
        self.on_load_customer = on_load_customer
        self.on_load_carrier = on_load_carrier

        self.setWindowTitle(
            "🗄 Управление базой данных" if not self.picker_tab
            else "🗄 Выбор записи из справочника"
        )
        self.setMinimumSize(1100, 650)

        layout = QVBoxLayout(self)

        if self.picker_tab:
            layout.addWidget(theme.page_title(
                "Выбор записи из справочника",
                "💡 Двойной клик по записи — выбрать её и заполнить вкладку\n"
                "💡 Стрелка «+» у перевозчика — показать его водителей\n"
                "💡 Клик по заголовку столбца — сортировка\n"
                "💡 Справочник общий: то, что сохранено здесь, видно и в других "
                "окнах программы",
            ))
        else:
            layout.addWidget(theme.page_title(
                "Управление сохранёнными записями",
                "💡 Двойной клик по записи — загрузить её в форму\n"
                "💡 Перевозчик: стрелка «+» показывает его водителей, двойной "
                "клик по водителю подтягивает и водителя, и перевозчика\n"
                "💡 Клик по заголовку столбца — сортировка\n"
                "💡 «➕ Добавить» создаёт новую запись вручную\n"
                "💡 Удаление мягкое: запись скрывается из справочника и её можно "
                "вернуть кнопкой «♻ Восстановить»",
            ))

        # ── Показ мягко удалённых записей (вариант В) ──
        self.chk_deleted = QCheckBox("Показывать удалённые")
        self.chk_deleted.setChecked(bool(show_deleted))
        self.chk_deleted.setToolTip(
            "Показать записи, убранные из справочника. Их можно восстановить."
        )
        self.chk_deleted.stateChanged.connect(self._on_toggle_deleted)
        layout.addWidget(self.chk_deleted)

        self.tabs = QTabWidget()

        self.carriers_tab = self._create_carrier_tab()
        self.tabs.addTab(self.carriers_tab, "🚛 Перевозчики")

        self.drivers_tab = self._create_driver_tab()
        self.tabs.addTab(self.drivers_tab, "👤 Водители")

        self.customers_tab = self._create_org_tab(is_carrier=False)
        self.tabs.addTab(self.customers_tab, "🏢 Заказчики")

        if self.picker_tab:
            # Оставляем одну вкладку: выбор идёт по нужной роли, и спутать
            # перевозчика с заказчиком (а в аренде — арендодателя с
            # арендатором) нельзя.
            for name in (OPEN_TAB_CARRIERS, OPEN_TAB_DRIVERS, OPEN_TAB_CUSTOMERS):
                if name != self.picker_tab:
                    self.tabs.setTabVisible(OPEN_TAB_INDEX[name], False)
            self.tabs.setCurrentIndex(OPEN_TAB_INDEX[self.picker_tab])

        layout.addWidget(self.tabs)

        close_layout = QHBoxLayout()
        close_layout.addStretch()

        self.btn_close = theme.secondary_button("Закрыть")
        self.btn_close.clicked.connect(self.accept)
        close_layout.addWidget(self.btn_close)

        layout.addLayout(close_layout)

        # ── Debounce поиска (Шаг 5 оптимизации) ──
        # Слоты таймеров — связанные методы БЕЗ параметров: `lambda` в
        # `connect` создаёт цикл ссылок Python ↔ Qt (AGENTS.md § 5.1).
        self._org_search_text = {True: "", False: ""}
        self._org_timers = {}
        for is_carrier, slot in (
            (True, self._on_carrier_org_filter_timeout),
            (False, self._on_customer_org_filter_timeout),
        ):
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(250)
            timer.timeout.connect(slot)
            self._org_timers[is_carrier] = timer

        self._driver_search_text = ""
        self._driver_timer = QTimer(self)
        self._driver_timer.setSingleShot(True)
        self._driver_timer.setInterval(250)
        self._driver_timer.timeout.connect(self._apply_driver_filter)

        # ── Поиск по дереву перевозчиков (ШАГ «Дерево перевозчиков») ──
        # Фильтруются оба уровня сразу, поэтому запрос идёт к базе через
        # паузу, как и у таблиц: на каждое нажатие клавиши — лишняя работа.
        self._carrier_search_text = ""
        self._carrier_timer = QTimer(self)
        self._carrier_timer.setSingleShot(True)
        self._carrier_timer.setInterval(250)
        self._carrier_timer.timeout.connect(self._apply_carrier_tree_filter)

        #: Раскрытые перевозчики: состояние переживает перестройку дерева
        #: (после правки, удаления или поиска).
        self._expanded_carrier_ids: Set[int] = set()

        self._load_all()

        logger.debug(
            f"DbManagerDialog инициализирован (режим выбора: "
            f"{self.picker_tab or 'нет'})"
        )

    # ─────────────────────────────────────────────────────────
    # Закрытие: раскладка колонок (часть D ночного прогона)
    # ─────────────────────────────────────────────────────────

    def _save_widths(self) -> None:
        """
        Записывает раскладку всех таблиц и дерева диалога.

        Автозапись ширин отложена на полсекунды: если оператор растянул
        колонку и сразу закрыл диалог, таймер не успевает сработать, и
        раскладка терялась. На закрытии ширины пишутся явно — все
        четыре таблицы сразу (`save_all_column_widths` ищет их сам).
        """
        try:
            save_all_column_widths(self)
        except Exception as e:  # noqa: BLE001 — раскладка не важнее закрытия
            logger.warning("Раскладка колонок не сохранена: %s", e)

    def done(self, result: int) -> None:
        """
        Сохраняет раскладку при любом способе закрытия.

        Кнопки «Закрыть» и «Загрузить в форму» зовут `accept()`/`done()`,
        Esc — `reject()`; все они идут через `done()` и НЕ посылают
        `closeEvent`, поэтому одного closeEvent было бы мало.
        """
        self._save_widths()
        super().done(result)

    def closeEvent(self, event) -> None:
        """Сохраняет раскладку при закрытии крестиком."""
        self._save_widths()
        super().closeEvent(event)

    # ─────────────────────────────────────────────────────────
    # Вкладки
    # ─────────────────────────────────────────────────────────

    def _create_org_tab(self, is_carrier: bool) -> QWidget:
        """
        Вкладка справочника организаций ТАБЛИЦЕЙ (заказчики).

        Перевозчики живут в дереве (`_create_carrier_tab`): у них есть
        подчинённый уровень — водители. Общие части вкладок (строка поиска,
        панель кнопок) вынесены в помощники, чтобы обе вкладки выглядели
        одинаково и подписи кнопок не разъезжались.
        """
        widget = QWidget()
        layout = QVBoxLayout(widget)

        search_input = self._build_org_search_row(
            layout, "Наименование, ИНН или ФИО директора..."
        )

        table = QTableWidget()
        table.setColumnCount(6)
        table.setHorizontalHeaderLabels(
            ["ID", "Наименование", "ИНН", "КПП", "Директор", "Статус"]
        )

        # ── СОРТИРОВКА ──
        table.setSortingEnabled(True)

        # ── ШИРИНЫ, ПОДСКАЗКИ И РАСКЛАДКА (ШАГ FIX-6, часть E) ──
        # Раньше ширины задавались здесь вручную и нигде не запоминались:
        # после перезапуска раскладка возвращалась к исходной. Теперь — общий
        # помощник: все колонки Interactive, у каждой свой минимум, длинное
        # наименование видно в подсказке, раскладка живёт в QSettings.
        setup_point_table(
            table,
            ORGANIZATIONS_COLUMNS_CONFIG,
            storage_key=ORGANIZATIONS_WIDTHS_KEY,
            minimums=ORGANIZATIONS_COLUMN_MINIMUMS,
        )
        install_tooltip_on_table(table)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setWordWrap(False)

        # ── Двойной клик = загрузить в форму ──
        table.doubleClicked.connect(self._on_load_customer)

        #: Роль таблицы: по этому признаку выбирается таблица-источник и
        #: обработчик записи (в аренде — арендатор / арендодатель).
        table.setProperty("is_carrier", is_carrier)

        self.customers_table = table

        layout.addWidget(table)

        buttons = self._build_org_button_bar(layout, is_carrier)

        # В режиме выбора справочник только читают: кнопки, которые его
        # меняют, прячем — оставляем «Загрузить в форму».
        if self.picker_tab:
            self._apply_picker_mode(buttons)

        search_input.textChanged.connect(self._on_customer_search_changed)

        return widget

    def _create_carrier_tab(self) -> QWidget:
        """
        Вкладка «Перевозчики» — дерево «перевозчик → его водители».

        Верхний уровень — перевозчики, дети — водители, привязанные через
        `drivers.default_carrier_id`. Дети заполняются сразу, без ленивой
        подгрузки: водителей у одного перевозчика единицы, а поиск и
        сортировка должны видеть оба уровня.
        """
        widget = QWidget()
        layout = QVBoxLayout(widget)

        search_input = self._build_org_search_row(
            layout, "Перевозчик, ИНН, ФИО директора или водителя..."
        )

        tree = QTreeWidget()
        tree.setColumnCount(len(CARRIER_TREE_HEADERS))
        tree.setHeaderLabels(list(CARRIER_TREE_HEADERS))

        # ── Раскрытие, выделение, сортировка ──
        # Стрелки «+»/«−» раскрывают узел; двойной клик занят загрузкой
        # записи в форму, поэтому раскрывать им ничего не нужно.
        tree.setRootIsDecorated(True)
        tree.setAlternatingRowColors(True)
        tree.setSelectionBehavior(QAbstractItemView.SelectRows)
        tree.setEditTriggers(QAbstractItemView.NoEditTriggers)
        tree.setSortingEnabled(True)
        tree.header().setSectionsMovable(True)
        tree.header().setStretchLastSection(False)

        # Ширины, минимумы, подсказки и раскладка — общий помощник таблиц:
        # шапка дерева настраивается так же (table_header умеет QTreeWidget).
        setup_point_table(
            tree,
            CARRIER_TREE_COLUMNS_CONFIG,
            storage_key=CARRIER_TREE_WIDTHS_KEY,
            minimums=CARRIER_TREE_COLUMN_MINIMUMS,
        )
        install_tooltip_on_table(tree)

        # ── Двойной клик = загрузить запись в форму ──
        # Перевозчик — только перевозчик, водитель — водитель и его
        # перевозчик (разбирает _on_carrier_item_double_clicked). Щелчок по
        # стрелке «+»/«−» сюда не приходит: Qt отдаёт украшение узла себе
        # (QTreeView::mouseDoubleClickEvent не шлёт doubleClicked для него).
        tree.itemDoubleClicked.connect(self._on_carrier_item_double_clicked)

        # Состояние раскрытия переживает перестройку дерева (правка,
        # удаление, поиск): запоминаем раскрытые перевозчики по ID.
        tree.itemExpanded.connect(self._on_carrier_node_expanded)
        tree.itemCollapsed.connect(self._on_carrier_node_collapsed)

        #: Признак роли вкладки — как у таблиц организаций.
        tree.setProperty("is_carrier", True)

        self.carriers_tree = tree
        layout.addWidget(tree)

        buttons = self._build_org_button_bar(layout, is_carrier=True)

        if self.picker_tab:
            self._apply_picker_mode(buttons)

        search_input.textChanged.connect(self._on_carrier_search_changed)

        return widget

    def _build_org_search_row(
        self, layout: QVBoxLayout, placeholder: str
    ) -> QLineEdit:
        """
        Строка поиска вкладки справочника: поле и кнопка «Сбросить».

        Возвращает поле: вкладка сама решает, что делать с текстом
        (у заказчиков фильтр по таблице, у перевозчиков — по дереву).
        Кнопка «Сбросить» подключена к `clear()` самого поля — очистка
        вызовет textChanged, и список вернётся к полному (без lambda).
        """
        search_layout = QHBoxLayout()
        search_layout.addWidget(QLabel("🔍 Поиск:"))
        search_input = QLineEdit()
        search_input.setPlaceholderText(placeholder)
        search_input.setClearButtonEnabled(True)
        search_layout.addWidget(search_input, 1)
        btn_reset = theme.secondary_button("Сбросить")
        btn_reset.clicked.connect(search_input.clear)
        search_layout.addWidget(btn_reset)
        layout.addLayout(search_layout)
        return search_input

    def _build_org_button_bar(
        self, layout: QVBoxLayout, is_carrier: bool
    ) -> Tuple[QPushButton, ...]:
        """
        Панель кнопок вкладки справочника — общая для дерева и таблицы.

        Подписи, роли темы и порядок кнопок заданы здесь один раз (на это
        опираются тесты менеджера базы), а обработчики берутся у своей роли.
        Слоты — связанные методы БЕЗ параметров: `lambda` в `connect`
        запрещены (AGENTS.md § 5.1, цикл ссылок Python ↔ Qt).

        :return: кнопки в порядке добавления — их получает `_apply_picker_mode`.
        """
        if is_carrier:
            on_add = self._on_add_carrier
            on_load = self._on_load_carrier
            on_edit = self._on_edit_carrier
            on_delete = self._on_delete_carrier
            on_restore = self._on_restore_carrier
            add_tooltip = "Создать нового перевозчика вручную"
        else:
            on_add = self._on_add_customer
            on_load = self._on_load_customer
            on_edit = self._on_edit_customer
            on_delete = self._on_delete_customer
            on_restore = self._on_restore_customer
            add_tooltip = "Создать нового заказчика вручную"

        button_layout = QHBoxLayout()

        btn_add = theme.primary_button("➕ Добавить", tooltip=add_tooltip)
        btn_add.clicked.connect(on_add)
        button_layout.addWidget(btn_add)

        btn_load = theme.secondary_button("📂 Загрузить в форму")
        btn_load.clicked.connect(on_load)
        button_layout.addWidget(btn_load)

        btn_edit = theme.secondary_button("✏ Редактировать")
        btn_edit.clicked.connect(on_edit)
        button_layout.addWidget(btn_edit)

        btn_delete = theme.danger_button("🗑 Удалить")
        btn_delete.clicked.connect(on_delete)
        button_layout.addWidget(btn_delete)

        btn_restore = theme.secondary_button(
            "♻ Восстановить",
            tooltip="Вернуть мягко удалённую запись в справочник",
        )
        btn_restore.clicked.connect(on_restore)
        button_layout.addWidget(btn_restore)

        button_layout.addStretch()
        layout.addLayout(button_layout)

        return (btn_add, btn_load, btn_edit, btn_delete, btn_restore)

    # ── Слоты кнопок вкладок справочника ──
    # Отдельные методы без параметров, а не lambda с ролью: сигнал clicked
    # передаёт признак нажатия, а замыкание завело бы цикл ссылок
    # Python ↔ Qt (AGENTS.md § 5.1).

    def _on_add_carrier(self) -> None:
        """«➕ Добавить» на вкладке «Перевозчики»."""
        self._on_add_org(True)

    def _on_load_carrier(self) -> None:
        """«📂 Загрузить в форму» на вкладке «Перевозчики»."""
        self._on_load_org(True)

    def _on_edit_carrier(self) -> None:
        """«✏ Редактировать» на вкладке «Перевозчики»."""
        self._on_edit_org(True)

    def _on_delete_carrier(self) -> None:
        """«🗑 Удалить» на вкладке «Перевозчики»."""
        self._on_delete_org(True)

    def _on_restore_carrier(self) -> None:
        """«♻ Восстановить» на вкладке «Перевозчики»."""
        self._on_restore_org(True)

    def _on_add_customer(self) -> None:
        """«➕ Добавить» на вкладке «Заказчики»."""
        self._on_add_org(False)

    def _on_load_customer(self) -> None:
        """«📂 Загрузить в форму» / двойной клик на вкладке «Заказчики»."""
        self._on_load_org(False)

    def _on_edit_customer(self) -> None:
        """«✏ Редактировать» на вкладке «Заказчики»."""
        self._on_edit_org(False)

    def _on_delete_customer(self) -> None:
        """«🗑 Удалить» на вкладке «Заказчики»."""
        self._on_delete_org(False)

    def _on_restore_customer(self) -> None:
        """«♻ Восстановить» на вкладке «Заказчики»."""
        self._on_restore_org(False)

    def _on_customer_search_changed(self, text: str) -> None:
        """Ввод в поиске заказчиков: отложенная фильтрация таблицы."""
        self._schedule_org_filter(False, text)

    def _on_customer_org_filter_timeout(self) -> None:
        """Сработал таймер поиска заказчиков: применяем фильтр таблицы."""
        self._apply_org_filter(False)

    def _on_carrier_org_filter_timeout(self) -> None:
        """Сработал таймер поиска перевозчиков (вкладка-дерево)."""
        self._apply_org_filter(True)

    def _on_carrier_search_changed(self, text: str) -> None:
        """Ввод в поиске перевозчиков: отложенная фильтрация дерева."""
        self._schedule_carrier_tree_filter(text)


    def _create_driver_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)

        search_layout = QHBoxLayout()
        search_layout.addWidget(QLabel("🔍 Поиск:"))
        search_input = QLineEdit()
        search_input.setPlaceholderText("ФИО, паспорт или телефон...")
        search_input.setClearButtonEnabled(True)
        search_layout.addWidget(search_input, 1)
        btn_reset = theme.secondary_button("Сбросить")
        search_layout.addWidget(btn_reset)
        layout.addLayout(search_layout)

        # ── Фильтр по перевозчику (ШАГ «Привязка водителей
        # к перевозчикам») ──
        # Показывает водителей, закреплённых за одним перевозчиком, либо
        # тех, у кого привязки нет вовсе.
        filter_layout = QHBoxLayout()
        filter_layout.addWidget(QLabel("Перевозчик:"))
        self.carrier_filter = QComboBox()
        self.carrier_filter.setMinimumWidth(280)
        self.carrier_filter.setToolTip(
            "Показать водителей, закреплённых за перевозчиком.\n"
            "«— без перевозчика —» — те, у кого привязки нет."
        )
        filter_layout.addWidget(self.carrier_filter, 1)
        filter_layout.addStretch()
        layout.addLayout(filter_layout)

        self._fill_carrier_filter()
        self.carrier_filter.currentIndexChanged.connect(
            self._on_carrier_filter_changed
        )

        table = QTableWidget()
        table.setColumnCount(len(DRIVERS_COLUMNS_CONFIG))
        table.setHorizontalHeaderLabels(
            ["ID", "ФИО", "Перевозчик", "Дата рождения",
             "Паспорт", "Телефон", "Статус"]
        )

        # ── СОРТИРОВКА ──
        table.setSortingEnabled(True)

        # ── ШИРИНЫ, ПОДСКАЗКИ И РАСКЛАДКА (ШАГ FIX-6, часть E) ──
        # См. таблицу организаций: общий помощник, все колонки Interactive,
        # минимумы, подсказки и сохранение раскладки в QSettings.
        setup_point_table(
            table,
            DRIVERS_COLUMNS_CONFIG,
            storage_key=DRIVERS_WIDTHS_KEY,
            minimums=DRIVERS_COLUMN_MINIMUMS,
        )
        install_tooltip_on_table(table)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setWordWrap(False)

        # ── Двойной клик = загрузить водителя ──
        table.doubleClicked.connect(self._on_load_driver)

        self.drivers_table = table
        layout.addWidget(table)

        button_layout = QHBoxLayout()

        btn_add = theme.primary_button(
            "➕ Добавить",
            tooltip="Создать нового водителя вручную",
        )
        btn_add.clicked.connect(self._on_add_driver)
        button_layout.addWidget(btn_add)

        btn_load = theme.secondary_button("📂 Загрузить в форму")
        btn_load.clicked.connect(self._on_load_driver)
        button_layout.addWidget(btn_load)

        btn_edit = theme.secondary_button("✏ Редактировать")
        btn_edit.clicked.connect(self._on_edit_driver)
        button_layout.addWidget(btn_edit)

        btn_delete = theme.danger_button("🗑 Удалить")
        btn_delete.clicked.connect(self._on_delete_driver)
        button_layout.addWidget(btn_delete)

        btn_restore = theme.secondary_button(
            "♻ Восстановить",
            tooltip="Вернуть мягко удалённого водителя в справочник",
        )
        btn_restore.clicked.connect(self._on_restore_driver)
        button_layout.addWidget(btn_restore)

        # ── Карточка перевозчика водителя (ШАГ «Дерево перевозчиков») ──
        # На вкладке «Перевозчики» этой кнопки нет: там дерево, и до
        # перевозчика водителя видно по родителю. Здесь же водитель один,
        # и к его перевозчику нужен быстрый путь.
        self.btn_carrier_card = theme.secondary_button(
            "🚛 Перевозчик…",
            tooltip=(
                "Открыть карточку перевозчика выбранного водителя.\n"
                "Если водитель ни за кем не закреплён — подскажем, что делать."
            ),
        )
        self.btn_carrier_card.clicked.connect(self._on_open_driver_carrier)
        self.btn_carrier_card.setEnabled(False)
        button_layout.addWidget(self.btn_carrier_card)

        button_layout.addStretch()
        layout.addLayout(button_layout)

        # Кнопка карточки активна только при выбранном водителе: открывать
        # нечего, пока строка не выбрана.
        table.itemSelectionChanged.connect(self._on_driver_selection_changed)

        if self.picker_tab:
            self._apply_picker_mode(
                (btn_add, btn_load, btn_edit, btn_delete, btn_restore)
            )
            # В режиме выбора справочник только читают: карточка перевозчика
            # здесь такая же правка, как «✏ Редактировать».
            self.btn_carrier_card.setVisible(False)

        search_input.textChanged.connect(self._schedule_driver_filter)
        btn_reset.clicked.connect(search_input.clear)

        return widget

    def _apply_picker_mode(self, buttons: tuple) -> None:
        """
        Настраивает кнопки вкладки для режима выбора записи.

        Справочник в этом режиме только читают: «Добавить», «Редактировать»,
        «Удалить» и «Восстановить» скрываются, а кнопка загрузки называется
        «Выбрать» — по ней видно, что запись уйдёт в форму, а не откроется
        здесь. Нажатие на неё по-прежнему идёт в _on_load_org /
        _on_load_driver: логика выбора одна и та же.
        """
        add_btn, load_btn, edit_btn, delete_btn, restore_btn = buttons
        add_btn.setVisible(False)
        edit_btn.setVisible(False)
        delete_btn.setVisible(False)
        restore_btn.setVisible(False)
        load_btn.setText("📂 Выбрать")
        load_btn.setToolTip("Заполнить вкладку выбранной записью")

    # ─────────────────────────────────────────────────────────
    # Загрузка данных
    # ─────────────────────────────────────────────────────────

    def _show_deleted(self) -> bool:
        """Включён ли режим показа мягко удалённых записей."""
        try:
            return bool(self.chk_deleted.isChecked())
        except AttributeError:  # до создания чекбокса (не должно случаться)
            return False

    def _on_toggle_deleted(self) -> None:
        """Переключатель «Показывать удалённые»: перечитываем все вкладки."""
        self._log_ui_action(
            "показ удалённых записей",
            enabled=self._show_deleted(),
        )
        self._load_all()

    def _log_ui_action(self, action: str, **details) -> None:
        """DEBUG-лог действий в менеджере базы (как в MainWindow)."""
        tail = " | " + " | ".join(f"{k}={v}" for k, v in details.items()) if details else ""
        logger.debug(f"UI: {action}{tail}")

    def _load_all(self) -> None:
        self._load_organizations(is_carrier=True)
        self._load_organizations(is_carrier=False)
        self._load_drivers()

    def _load_organizations(self, is_carrier: bool) -> None:
        """
        Перечитывает вкладку справочника организаций.

        У перевозчиков вкладка — дерево (ШАГ «Дерево перевозчиков»),
        у заказчиков — таблица: роль выбирает представление.
        """
        if is_carrier:
            self._load_carriers_tree()
            return

        try:
            orgs = get_all_organizations(
                is_carrier=is_carrier, include_deleted=self._show_deleted()
            )
        except Exception as e:
            logger.error(f"Ошибка загрузки организаций: {e}")
            orgs = []

        table = self._org_table(is_carrier)
        self._fill_org_table(table, orgs)
        logger.info(f"Загружено организаций: {len(orgs)} (is_carrier={is_carrier})")

    def _fill_org_table(self, table: QTableWidget, orgs: List[Dict[str, Any]]) -> None:
        # Отключаем сортировку, пока заполняем
        table.setSortingEnabled(False)
        table.setRowCount(0)

        for org in orgs:
            row = table.rowCount()
            table.insertRow(row)

            item_id = QTableWidgetItem(str(org.get("id", "")))
            item_id.setData(Qt.UserRole, org)
            table.setItem(row, 0, item_id)

            table.setItem(row, 1, QTableWidgetItem(org.get("full_name", "")))
            table.setItem(row, 2, QTableWidgetItem(org.get("inn", "")))
            table.setItem(row, 3, QTableWidgetItem(org.get("kpp", "")))
            table.setItem(row, 4, QTableWidgetItem(org.get("director_name", "")))

            status = "удалён" if org.get("is_deleted") else ""
            item_status = QTableWidgetItem(status)
            if status:
                item_status.setForeground(theme.deleted_row_color())
            table.setItem(row, 5, item_status)

        # Включаем сортировку и сортируем по «Наименование» (колонка 1)
        table.setSortingEnabled(True)
        table.sortByColumn(1, Qt.AscendingOrder)

    # ─────────────────────────────────────────────────────────
    # Дерево перевозчиков (ШАГ «Дерево перевозчиков»)
    # ─────────────────────────────────────────────────────────


    def _load_drivers(self) -> None:
        try:
            # with_carrier_name=True: в колонке «Перевозчик» показывается
            # основной перевозчик водителя (drivers.default_carrier_id).
            drivers = get_all_drivers(
                include_deleted=self._show_deleted(),
                with_carrier_name=True,
            )
        except Exception as e:
            logger.error(f"Ошибка загрузки водителей: {e}")
            drivers = []

        table = self.drivers_table
        self._fill_driver_table(table, drivers)
        logger.info(f"Загружено водителей: {len(drivers)}")

    def _fill_driver_table(self, table: QTableWidget, drivers: List[Dict[str, Any]]) -> None:
        # Отключаем сортировку, пока заполняем
        table.setSortingEnabled(False)
        table.setRowCount(0)

        shown = 0
        for driver in drivers:
            if not self._driver_matches_carrier_filter(driver):
                continue

            row = table.rowCount()
            table.insertRow(row)
            shown += 1

            item_id = QTableWidgetItem(str(driver.get("id", "")))
            item_id.setData(Qt.UserRole, driver)
            table.setItem(row, DRIVER_COL_ID, item_id)

            table.setItem(
                row, DRIVER_COL_NAME, QTableWidgetItem(driver.get("full_name", ""))
            )

            # ── Перевозчик ──
            # В колонке — основной перевозчик; если у водителя есть ещё
            # история работы, об этом говорит подсказка «+N».
            item_carrier = QTableWidgetItem(str(driver.get("carrier_name") or ""))
            tooltip = self._carrier_tooltip(driver)
            if tooltip:
                item_carrier.setToolTip(tooltip)
            table.setItem(row, DRIVER_COL_CARRIER, item_carrier)

            table.setItem(
                row, DRIVER_COL_BIRTH_DATE,
                QTableWidgetItem(driver.get("birth_date", "")),
            )

            passport = f"{driver.get('passport_series', '')} {driver.get('passport_number', '')}".strip()
            table.setItem(row, DRIVER_COL_PASSPORT, QTableWidgetItem(passport))
            table.setItem(
                row, DRIVER_COL_PHONE, QTableWidgetItem(driver.get("phone", ""))
            )

            status = "удалён" if driver.get("is_deleted") else ""
            item_status = QTableWidgetItem(status)
            if status:
                item_status.setForeground(theme.deleted_row_color())
            table.setItem(row, DRIVER_COL_STATUS, item_status)

        # Включаем сортировку и сортируем по «ФИО» (колонка 1)
        table.setSortingEnabled(True)
        table.sortByColumn(DRIVER_COL_NAME, Qt.AscendingOrder)

        if shown != len(drivers):
            logger.debug(
                f"Фильтр по перевозчику: показано {shown} из {len(drivers)}"
            )

    def _carrier_tooltip(self, driver: Dict[str, Any]) -> str:
        """
        Подсказка колонки «Перевозчик».

        Если у водителя есть ещё перевозчики в истории работы, к названию
        основного добавляется «+N» (сколько ещё) — иначе о них не узнать.
        """
        name = str(driver.get("carrier_name") or "").strip()
        extra = self._extra_carriers(driver)

        if not extra:
            return name
        return (
            f"{name or 'Основной не указан'}\n"
            f"Ещё перевозчиков в истории: +{len(extra)} "
            f"({', '.join(extra)})"
        )

    def _extra_carriers(self, driver: Dict[str, Any]) -> List[str]:
        """Названия перевозчиков из истории водителя, кроме основного."""
        driver_id = driver.get("id")
        if not driver_id:
            return []

        try:
            links = get_driver_carriers(driver_id)
        except Exception as e:  # noqa: BLE001 — подсказка не должна ломать список
            logger.warning(f"История работы водителя недоступна: {e}")
            return []

        main_id = driver.get("default_carrier_id")
        names: List[str] = []
        for link in links:
            if main_id and link.get("carrier_id") == main_id:
                continue
            name = str(
                link.get("carrier_name") or link.get("carrier_short_name") or ""
            ).strip()
            if name and name not in names:
                names.append(name)
        return names

    # ─────────────────────────────────────────────────────────
    # Фильтр водителей по перевозчику
    # ─────────────────────────────────────────────────────────

    def _fill_carrier_filter(self) -> int:
        """
        Заполняет фильтр «Перевозчик:» списком справочника.

        Пункты: «Все» (по умолчанию), «— без перевозчика —» и каждый
        перевозчик. itemData: ALL / NONE / id перевозчика.

        :return: сколько перевозчиков в фильтре.
        """
        try:
            carriers = get_all_organizations(is_carrier=True)
        except Exception as e:  # noqa: BLE001 — без справочника фильтр пуст
            logger.warning(f"Справочник перевозчиков недоступен: {e}")
            carriers = []

        self.carrier_filter.blockSignals(True)
        self.carrier_filter.clear()
        self.carrier_filter.addItem("Все", CARRIER_FILTER_ALL)
        self.carrier_filter.addItem("— без перевозчика —", CARRIER_FILTER_NONE)

        for org in carriers:
            name = str(org.get("full_name") or org.get("short_name") or "").strip()
            if not name:
                continue
            self.carrier_filter.addItem(name, org.get("id"))

        self.carrier_filter.blockSignals(False)
        return self.carrier_filter.count() - 2

    def _carrier_filter_value(self) -> int:
        """Выбранное значение фильтра (ALL по умолчанию)."""
        try:
            value = self.carrier_filter.currentData()
        except AttributeError:  # фильтр ещё не создан (не должно случаться)
            return CARRIER_FILTER_ALL
        return CARRIER_FILTER_ALL if value is None else int(value)

    def _driver_matches_carrier_filter(self, driver: Dict[str, Any]) -> bool:
        """Проходит ли водитель через фильтр «Перевозчик:»."""
        value = self._carrier_filter_value()
        if value == CARRIER_FILTER_ALL:
            return True

        carrier_id = driver.get("default_carrier_id")
        if value == CARRIER_FILTER_NONE:
            return carrier_id in (None, "", 0)

        try:
            return int(carrier_id) == value
        except (TypeError, ValueError):
            return False

    def _on_carrier_filter_changed(self):
        """Смена фильтра: перечитываем список водителей."""
        value = self._carrier_filter_value()
        self._log_ui_action("фильтр водителей по перевозчику", carrier_id=value)

        # Фильтр сам список не перечитывает: пункты берутся из справочника
        # при открытии диалога, а фильтрация идёт по уже загруженным строкам.
        # Поиск при этом сохраняется: он тоже отбирает строки.
        if self._driver_search_text.strip():
            self._apply_driver_filter()
        else:
            self._load_drivers()

    # ─────────────────────────────────────────────────────────
    # Фильтрация
    # ─────────────────────────────────────────────────────────

    def _schedule_org_filter(self, is_carrier: bool, text: str) -> None:
        """
        Откладывает фильтрацию организаций (Шаг 5 оптимизации).

        Запрос к базе уходит не на каждое нажатие клавиши, а через 250 мс
        после того, как пользователь перестал печатать.
        """
        self._org_search_text[is_carrier] = text or ""
        self._org_timers[is_carrier].start()

    def _apply_org_filter(self, is_carrier: bool) -> None:
        """Фильтрация организаций целиком в SQL (без выгрузки всей таблицы)."""
        text = (self._org_search_text.get(is_carrier) or "").strip()

        if not text:
            self._load_organizations(is_carrier)
            return

        try:
            orgs = search_organizations(
                text,
                is_carrier=is_carrier,
                limit=self.SEARCH_LIMIT,
                include_deleted=self._show_deleted(),
            )
        except Exception as e:
            logger.error(f"Ошибка поиска организаций: {e}")
            orgs = []

        table = self._org_table(is_carrier)
        self._fill_org_table(table, orgs)
        logger.info(f"Поиск организаций: запрос {len(text)} симв., найдено {len(orgs)}")

    def _schedule_driver_filter(self, text: str) -> None:
        """Откладывает фильтрацию водителей (debounce 250 мс)."""
        self._driver_search_text = text or ""
        self._driver_timer.start()

    def _apply_driver_filter(self) -> None:
        """
        Фильтрация водителей целиком в SQL.

        Раньше здесь выгружалась вся таблица водителей и фильтровалась
        в Python — на 20 000 записях это ~80 мс на каждое нажатие клавиши.
        Теперь поиск идёт по ФИО, паспорту и телефону средствами SQLite.
        """
        text = (self._driver_search_text or "").strip()

        if not text:
            self._load_drivers()
            return

        try:
            found = search_drivers(
                text,
                limit=self.SEARCH_LIMIT,
                include_deleted=self._show_deleted(),
                with_carrier_name=True,
            )
        except Exception as e:
            logger.error(f"Ошибка поиска водителей: {e}")
            found = []

        self._fill_driver_table(self.drivers_table, found)
        logger.info(f"Поиск водителей: запрос {len(text)} симв., найдено {len(found)}")

    # ─────────────────────────────────────────────────────────
    # Действия
    # ─────────────────────────────────────────────────────────

    def _org_table(self, is_carrier: bool) -> Optional[QTableWidget]:
        """
        Таблица организаций нужной роли (заказчики).

        Перевозчики в ШАГЕ «Дерево перевозчиков» переехали на дерево:
        таблицы у этой роли больше нет, поэтому для неё возвращается None,
        а запись берётся из узла (`_carrier_tab_selection`).

        Основной путь — именованный атрибут customers_table: он создаётся
        в __init__ и всегда соответствует своей роли. Признак is_carrier на
        таблице — запасной вариант и метка для тестов: у QVariant пустое
        значение и False неразличимы, поэтому сравнение идёт по
        exact-значению, а не по приведению к bool.
        """
        if is_carrier:
            return None

        table = getattr(self, "customers_table", None)
        if table is not None:
            return table

        for candidate in self.findChildren(QTableWidget):
            if candidate.property("is_carrier") is False:
                return candidate

        logger.error("Таблица заказчиков не найдена")
        return None

    def _picker_load(self, is_carrier: bool, record: Dict[str, Any]) -> bool:
        """
        Отдаёт выбранную запись в режиме выбора (on_pick).

        Обработчик записи один: вкладка, открывшая диалог, сама знает, куда
        её положить. Поэтому роль (is_carrier) здесь только в логе — она
        говорит, из какой таблицы пришла запись.

        :return: True — запись передана; False — диалог работает менеджером
            базы и обработчика выбора у него нет.
        """
        if not self.picker_tab:
            return False
        if self.on_pick is None:
            logger.warning("Режим выбора открыт без обработчика записи")
            return False

        logger.info(
            f"Выбор записи из справочника: таблица "
            f"{'carriers' if is_carrier else 'customers'}"
        )
        self.on_pick(record)
        return True

    def _on_load_org(self, is_carrier: bool) -> None:
        """
        «📂 Загрузить в форму» на вкладке справочника организаций.

        У перевозчиков вкладка — дерево: выбран может быть любой уровень,
        и разбирает его `_load_carrier_item`. У заказчиков — таблица.
        """
        if is_carrier:
            self._load_carrier_item(self._selected_carrier_node())
            return

        table = self._org_table(is_carrier)
        row = -1 if table is None else table.currentRow()

        if row < 0:
            QMessageBox.warning(self, "Загрузка", "Выберите запись из списка.")
            return

        item = table.item(row, 0)
        org = item.data(Qt.UserRole) if item else None

        if not org:
            QMessageBox.warning(self, "Загрузка", "Не удалось прочитать запись.")
            return

        try:
            # Режим выбора: запись уходит во вкладку, которая открыла диалог
            # (в аренде — «Арендатор» или «Арендодатель»).
            if self._picker_load(False, org):
                self.accept()
                return

            if self.on_load_customer:
                self.on_load_customer(org)
            self.accept()
        except Exception as e:
            logger.error(f"Ошибка загрузки организации: {e}")
            QMessageBox.critical(self, "Ошибка", f"Не удалось загрузить запись:\n\n{e}")

    # ── Дерево перевозчиков: загрузка узла в форму ──

    def _on_carrier_item_double_clicked(
        self, item: QTreeWidgetItem, column: int
    ) -> None:
        """
        Двойной клик по узлу дерева перевозчиков.

        Перевозчик → в форму уходит ТОЛЬКО перевозчик: вкладка «Водитель»
        не трогается, оператор сам решит, кого вписать (например, временного
        водителя, которого нет в базе). Водитель → в форму уходит И водитель,
        И его перевозчик (перевозчика подтягивает MainWindow).

        Щелчок по стрелке «+»/«−» сюда не приходит: Qt считает украшение
        узла своим (QTreeView::mouseDoubleClickEvent не шлёт doubleClicked,
        если клик пришёлся на украшение) — узел только раскрывается.
        Двойной клик по пустому месту дерева тоже ничего не делает: узла нет,
        а без узла и записи нет (для кнопки «Загрузить в форму» подсказка
        «Выберите запись из списка» остаётся — см. `_load_carrier_item`).
        """
        if item is None:
            return
        self._load_carrier_item(item)

    def _load_carrier_item(self, item: Optional[QTreeWidgetItem]) -> None:
        """Загружает в форму узел дерева перевозчиков (перевозчика или водителя)."""
        record = self._node_record(item)
        if not record:
            QMessageBox.warning(self, "Загрузка", "Выберите запись из списка.")
            return

        try:
            if self._node_kind(item) == NODE_KIND_DRIVER:
                self._load_driver_node(item, record)
                return
            self._load_carrier_record(record)
        except Exception as e:
            logger.error(f"Ошибка загрузки записи дерева перевозчиков: {e}")
            QMessageBox.critical(self, "Ошибка", f"Не удалось загрузить запись:\n\n{e}")

    def _load_driver_node(
        self, item: Optional[QTreeWidgetItem], driver: Dict[str, Any]
    ) -> None:
        """
        Водитель, выбранный в дереве перевозчиков.

        В режиме ВЫБОРА вкладка «Перевозчики» отдаёт условия работы с
        перевозчиком (так её открывает аренда — «Арендодатель»), поэтому
        выбранный водитель означает «водитель вот этого перевозчика».
        Перевозчик уходит как обычно — через on_pick.

        Если у диалога задан on_pick_driver (аренда: «Арендодатель» +
        «Экипаж»), вторым вызовом уходит и САМ водитель: оператор дважды не
        выбирает одно и то же. Без этого обработчика — прежнее поведение:
        только перевозчик (Экспедиторство и все прочие вызовы не меняются).

        Перед передачей в запись подмешивается ТС водителя
        (_load_driver_vehicle_into): принимающая вкладка заполняет по нему
        «Тягач и полуприцеп» — ровно так же, как водитель приходит из
        таблицы «Водители» (там это делает _load_driver_record).
        """
        if self.picker_tab == OPEN_TAB_CARRIERS:
            parent = self._node_record(item.parent() if item is not None else None)
            if parent:
                self._load_carrier_record(parent)
                self._load_driver_vehicle_into(driver)
                self._pick_driver_record(driver)
                return
            logger.warning("Узел водителя без перевозчика — загружаем водителя")

        self._load_driver_record(driver)

    def _load_driver_vehicle_into(self, driver: Dict[str, Any]) -> None:
        """
        Подмешивает в запись водителя его тягач и прицеп.

        Источник — driver_vehicles (load_driver_vehicle): справочник хранит
        марку, госномер, цвет и год тягача и прицепа. Складывается в
        driver["tractor"] / driver["trailer"] тем же форматом, что в
        _load_driver_record, поэтому принимающая сторона (MainWindow в
        «Экспедиторстве», «Арендодатель» в аренде) читает запись одинаково —
        из таблицы «Водители» и из дерева перевозчиков.

        Ничего не возвращает и не поднимает исключений: у водителя может не
        быть ТС, а запись может прийти не словарём — водитель всё равно
        полезен, о неудаче пишем предупреждение в лог (без значений).
        """
        if not isinstance(driver, dict):
            return

        driver_id = driver.get("id")
        if not driver_id:
            return

        try:
            vehicle = load_driver_vehicle(driver_id)
        except Exception as e:  # noqa: BLE001 — ТС не критичны для загрузки
            logger.warning(
                f"Тягач/прицеп водителя ID={driver_id} не прочитан: {e}"
            )
            return

        if not vehicle:
            return

        driver["tractor"] = {
            "brand_model": vehicle.get("tractor_brand", "") or "",
            "plate_number": vehicle.get("tractor_plate", "") or "",
            "color": vehicle.get("tractor_color", "") or "",
            "year": vehicle.get("tractor_year", "") or "",
        }
        driver["trailer"] = {
            "brand_model": vehicle.get("trailer_brand", "") or "",
            "plate_number": vehicle.get("trailer_plate", "") or "",
            "color": vehicle.get("trailer_color", "") or "",
            "year": vehicle.get("trailer_year", "") or "",
        }

    def _pick_driver_record(self, driver: Dict[str, Any]) -> bool:
        """
        Отдаёт водителя отдельному обработчику выбора (on_pick_driver).

        Нужен там, где одной записи мало: в аренде двойной клик по водителю
        заполняет И «Арендодателя» (перевозчик — через on_pick), И «Экипаж»
        (водитель — через этот обработчик).

        :return: True — водитель передан; False — обработчика нет (тогда
            диалог ведёт себя как прежде).
        """
        if self.on_pick_driver is None:
            return False

        logger.info(
            f"Выбор записи из справочника: водитель ID={driver.get('id')} "
            f"(дерево перевозчиков)"
        )
        self.on_pick_driver(driver)
        return True

    def _load_carrier_record(self, org: Dict[str, Any]) -> None:
        """Отдаёт перевозчика в форму; вкладка «Водитель» не трогается."""
        logger.info(f"Загрузка перевозчика из справочника: ID={org.get('id')}")

        if self._picker_load(True, org):
            self.accept()
            return

        if self.on_load_carrier:
            self.on_load_carrier(org)
        self.accept()

    def _on_load_driver(self) -> None:
        table = self.drivers_table
        row = table.currentRow()

        if row < 0:
            QMessageBox.warning(self, "Загрузка", "Выберите запись из списка.")
            return

        item = table.item(row, 0)
        driver = item.data(Qt.UserRole) if item else None

        if not driver:
            QMessageBox.warning(self, "Загрузка", "Не удалось прочитать запись.")
            return

        self._load_driver_record(driver)

    def _load_driver_record(self, driver: Dict[str, Any]) -> None:
        """
        Отдаёт водителя в форму — общий путь таблицы и дерева.

        Тягач/прицеп подмешиваются в запись здесь же
        (_load_driver_vehicle_into): MainWindow заполняет ими вкладку
        «Тягач и полуприцеп», и из дерева перевозчиков водитель должен
        прийти с тем же набором полей, что из таблицы «Водители».
        """
        try:
            # Подгружаем тягач/прицеп и подмешиваем в данные водителя
            self._load_driver_vehicle_into(driver)

            if self._picker_load(False, driver):
                self.accept()
                return

            if self.on_load_driver:
                self.on_load_driver(driver)
            self.accept()
        except Exception as e:
            logger.error(f"Ошибка загрузки водителя: {e}")
            QMessageBox.critical(self, "Ошибка", f"Не удалось загрузить запись:\n\n{e}")

    def _on_edit_org(self, is_carrier: bool) -> None:
        """
        «✏ Редактировать» на вкладке справочника.

        В дереве перевозчиков выбран может быть водитель: тогда открывается
        диалог ВОДИТЕЛЯ (свой у перевозчика — диалог организации).
        """
        if is_carrier:
            kind, record = self._carrier_tab_selection()
            if not record:
                QMessageBox.warning(self, "Редактирование", "Выберите запись.")
                return
            if kind == NODE_KIND_DRIVER:
                self._edit_driver_record(record)
            else:
                self._edit_org_record(record, True)
            return

        table = self._org_table(is_carrier)
        row = table.currentRow()

        if row < 0:
            QMessageBox.warning(self, "Редактирование", "Выберите запись.")
            return

        item = table.item(row, 0)
        org = item.data(Qt.UserRole) if item else None

        if not org:
            QMessageBox.warning(self, "Редактирование", "Не удалось прочитать запись.")
            return

        self._edit_org_record(org, is_carrier)

    def _edit_org_record(self, org: Dict[str, Any], is_carrier: bool) -> None:
        """Правка организации: диалог и сохранение (общий путь таблицы и дерева)."""
        org_id = org.get("id")
        dialog = EditCarrierDialog(org, is_carrier=is_carrier, parent=self)
        accepted = dialog.exec_()

        # «👤 Водители…» пишет привязки в базу сразу: таблицы обновляем, даже
        # если карточку перевозчика оператор в итоге не сохранил.
        if getattr(dialog, "drivers_changed", False):
            self._refresh_driver_views()

        if not accepted:
            return

        new_data = dialog.get_data()
        ok = update_organization(org_id, new_data, is_carrier=is_carrier)
        if ok:
            if is_carrier:
                # Перевозчик — дерево, а у водителей в таблице колонка
                # «Перевозчик»: обновляем оба представления.
                self._refresh_driver_views()
            else:
                self._load_organizations(is_carrier=False)
            QMessageBox.information(self, "Готово", "Данные обновлены.")
        else:
            QMessageBox.critical(self, "Ошибка", "Не удалось сохранить изменения.")

    def _on_edit_driver(self) -> None:
        table = self.drivers_table
        row = table.currentRow()

        if row < 0:
            QMessageBox.warning(self, "Редактирование", "Выберите запись.")
            return

        item = table.item(row, 0)
        driver = item.data(Qt.UserRole) if item else None

        if not driver:
            QMessageBox.warning(self, "Редактирование", "Не удалось прочитать запись.")
            return

        self._edit_driver_record(driver)

    def _edit_driver_record(self, driver: Dict[str, Any]) -> None:
        """Правка водителя (и его ТС) — общий путь таблицы и дерева."""
        driver_id = driver.get("id")
        dialog = EditDriverDialog(driver, parent=self)

        if dialog.exec_():
            driver_data = dialog.get_driver_data()
            ok1 = update_driver(driver_id, driver_data)

            # Привязка к перевозчику: значение записано update_driver,
            # а запись истории (driver_carriers) заводит set_default_carrier —
            # если активной связи с этим перевозчиком ещё нет.
            if driver_data.get("default_carrier_id"):
                set_default_carrier(driver_id, driver_data.get("default_carrier_id"))

            vehicle_data = dialog.get_vehicle_data()
            ok2 = save_driver_vehicle(driver_id, vehicle_data)

            if ok1 and ok2:
                self._refresh_driver_views()
                QMessageBox.information(self, "Готово", "Данные водителя и ТС обновлены.")
            else:
                QMessageBox.critical(self, "Ошибка", "Не удалось сохранить изменения.")

    def _on_add_org(self, is_carrier: bool) -> None:
        """
        Создание новой организации вручную (перевозчик или заказчик).

        Открывает тот же диалог, что и редактирование, но с пустыми полями
        (в него не передаётся id), а по «Сохранить» вызывается
        save_organization(), то есть создаётся новая запись.
        """
        entity = "carrier" if is_carrier else "customer"
        logger.info(f"Открытие диалога добавления организации (is_carrier={is_carrier})")
        self._log_ui_action("нажата кнопка «➕ Добавить»", entity=entity)

        try:
            dialog = EditCarrierDialog({}, is_carrier=is_carrier, parent=self)
            if dialog.exec_() != QDialog.Accepted:
                logger.info(f"Создание организации отменено пользователем ({entity})")
                return

            data = dialog.get_data()
            org_id = save_organization(data, is_carrier=is_carrier)

            logger.info(f"Организация создана: ID={org_id}, is_carrier={is_carrier}")
            audit.log_event("organization_created", org_id=org_id, entity=entity)

            self._load_organizations(is_carrier=is_carrier)
            QMessageBox.information(self, "Готово", "Запись добавлена.")
        except Exception as e:
            logger.exception("Ошибка создания организации")
            QMessageBox.critical(
                self, "Ошибка", f"Не удалось добавить запись:\n{e}"
            )

    def _on_add_driver(self) -> None:
        """
        Создание нового водителя вручную (вместе с тягачом/прицепом).

        В диалог не передаётся id, поэтому _load_driver_vehicle() ничего не
        подгружает, все поля пустые. После save_driver() при заполненных
        полях ТС сохраняется и строка driver_vehicles.
        """
        logger.info("Открытие диалога добавления водителя")
        self._log_ui_action("нажата кнопка «➕ Добавить»", entity="driver")

        try:
            dialog = EditDriverDialog({}, parent=self)
            if dialog.exec_() != QDialog.Accepted:
                logger.info("Создание водителя отменено пользователем")
                return

            driver_data = dialog.get_driver_data()
            driver_id = save_driver(driver_data)

            # Основной перевозчик выбран — заводим и запись истории
            # (driver_carriers); само значение уже записано save_driver.
            if driver_data.get("default_carrier_id"):
                set_default_carrier(driver_id, driver_data.get("default_carrier_id"))

            vehicle_data = dialog.get_vehicle_data()
            if any(str(value or "").strip() for value in vehicle_data.values()):
                save_driver_vehicle(driver_id, vehicle_data)
                logger.info(f"Тягач/прицеп созданы для водителя ID={driver_id}")
            else:
                logger.debug("Поля тягача/прицепа пусты — запись ТС не создаётся")

            logger.info(f"Водитель создан: ID={driver_id}")
            audit.log_event("driver_created", driver_id=driver_id)

            self._refresh_driver_views()
            QMessageBox.information(self, "Готово", "Водитель добавлен.")
        except Exception as e:
            logger.exception("Ошибка создания водителя")
            QMessageBox.critical(
                self, "Ошибка", f"Не удалось добавить водителя:\n{e}"
            )

    def _refresh_driver_views(self) -> None:
        """
        Перечитывает оба представления водителей.

        Водитель виден и в таблице вкладки «Водители», и дочерним узлом
        дерева перевозчиков (ШАГ «Дерево перевозчиков»). После правки,
        добавления, удаления и восстановления обновлять нужно оба, иначе
        дерево покажет прежнюю привязку.
        """
        self._load_drivers()
        self._load_carriers_tree()

    def _on_delete_org(self, is_carrier: bool) -> None:
        """«🗑 Удалить»: у перевозчиков — узел дерева (перевозчик или водитель)."""
        if is_carrier:
            kind, record = self._carrier_tab_selection()
            if not record:
                QMessageBox.warning(self, "Удаление", "Выберите запись из списка.")
                return
            if kind == NODE_KIND_DRIVER:
                self._delete_driver_record(record)
            else:
                self._delete_org_record(record, True)
            return

        table = self._org_table(is_carrier)
        row = table.currentRow()

        if row < 0:
            QMessageBox.warning(self, "Удаление", "Выберите запись из списка.")
            return

        item = table.item(row, 0)
        org = item.data(Qt.UserRole) if item else None

        if not org:
            QMessageBox.warning(self, "Удаление", "Не удалось прочитать запись.")
            return

        self._delete_org_record(org, is_carrier)

    def _delete_org_record(self, org: Dict[str, Any], is_carrier: bool) -> None:
        """Мягкое удаление организации (общий путь таблицы и дерева)."""
        org_id = org.get("id")
        org_name = org.get("full_name", "без названия")

        reply = QMessageBox.question(
            self,
            "Удаление",
            f"Убрать запись из справочника?\n\n{org_name}\n\n"
            f"Запись не стирается: договоры и связанные ТС сохранятся, "
            f"а саму запись можно вернуть кнопкой «♻ Восстановить».",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )

        if reply != QMessageBox.Yes:
            return

        try:
            success = delete_organization(org_id, is_carrier=is_carrier)
            if success:
                self._load_organizations(is_carrier=is_carrier)
                QMessageBox.information(
                    self, "Успех",
                    "Запись убрана из справочника.\n"
                    "Вернуть её можно кнопкой «♻ Восстановить»."
                )
                logger.info(f"Организация удалена (мягко): ID={org_id}")
            else:
                QMessageBox.critical(self, "Ошибка", "Не удалось удалить запись.")
        except Exception as e:
            logger.error(f"Ошибка удаления: {e}")
            QMessageBox.critical(self, "Ошибка", f"Не удалось удалить:\n\n{e}")

    def _on_restore_org(self, is_carrier: bool) -> None:
        """«♻ Восстановить»: у перевозчиков — узел дерева (организация или водитель)."""
        if is_carrier:
            kind, record = self._carrier_tab_selection()
            if not record:
                QMessageBox.warning(self, "Восстановление", "Выберите запись из списка.")
                return
            if kind == NODE_KIND_DRIVER:
                self._restore_driver_record(record)
            else:
                self._restore_org_record(record, True)
            return

        table = self._org_table(is_carrier)
        row = table.currentRow()

        if row < 0:
            QMessageBox.warning(self, "Восстановление", "Выберите запись из списка.")
            return

        item = table.item(row, 0)
        org = item.data(Qt.UserRole) if item else None

        if not org:
            QMessageBox.warning(
                self, "Восстановление", "Не удалось прочитать запись."
            )
            return

        self._restore_org_record(org, is_carrier)

    def _restore_org_record(self, org: Dict[str, Any], is_carrier: bool) -> None:
        """Возвращает мягко удалённую организацию в справочник."""
        if not org.get("is_deleted"):
            QMessageBox.information(
                self, "Восстановление", "Эта запись и так доступна в справочнике."
            )
            return

        org_id = org.get("id")
        try:
            if restore_organization(org_id, is_carrier=is_carrier):
                self._load_organizations(is_carrier=is_carrier)
                QMessageBox.information(
                    self, "Готово", "Запись возвращена в справочник."
                )
                logger.info(f"Организация восстановлена: ID={org_id}")
            else:
                QMessageBox.critical(self, "Ошибка", "Не удалось восстановить запись.")
        except Exception as e:
            logger.error(f"Ошибка восстановления: {e}")
            QMessageBox.critical(
                self, "Ошибка", f"Не удалось восстановить:\n\n{e}"
            )

    def _on_delete_driver(self) -> None:
        table = self.drivers_table
        row = table.currentRow()

        if row < 0:
            QMessageBox.warning(self, "Удаление", "Выберите запись из списка.")
            return

        item = table.item(row, 0)
        driver = item.data(Qt.UserRole) if item else None

        if not driver:
            QMessageBox.warning(self, "Удаление", "Не удалось прочитать запись.")
            return

        self._delete_driver_record(driver)

    def _delete_driver_record(self, driver: Dict[str, Any]) -> None:
        """Мягкое удаление водителя (общий путь таблицы и дерева)."""
        driver_id = driver.get("id")
        driver_name = driver.get("full_name", "без имени")

        reply = QMessageBox.question(
            self,
            "Удаление",
            f"Убрать водителя из справочника?\n\n{driver_name}\n\n"
            f"Запись не стирается: договоры и данные тягача/прицепа сохранятся, "
            f"а водителя можно вернуть кнопкой «♻ Восстановить».",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )

        if reply != QMessageBox.Yes:
            return

        try:
            success = delete_driver(driver_id)
            if success:
                self._refresh_driver_views()
                QMessageBox.information(
                    self, "Успех",
                    "Водитель убран из справочника.\n"
                    "Вернуть его можно кнопкой «♻ Восстановить»."
                )
                logger.info(f"Водитель удалён (мягко): ID={driver_id}")
            else:
                QMessageBox.critical(self, "Ошибка", "Не удалось удалить водителя.")
        except Exception as e:
            logger.error(f"Ошибка удаления водителя: {e}")
            QMessageBox.critical(self, "Ошибка", f"Не удалось удалить:\n\n{e}")

    def _on_restore_driver(self) -> None:
        """Возвращает мягко удалённого водителя в справочник."""
        table = self.drivers_table
        row = table.currentRow()

        if row < 0:
            QMessageBox.warning(self, "Восстановление", "Выберите запись из списка.")
            return

        item = table.item(row, 0)
        driver = item.data(Qt.UserRole) if item else None

        if not driver:
            QMessageBox.warning(
                self, "Восстановление", "Не удалось прочитать запись."
            )
            return

        self._restore_driver_record(driver)

    def _restore_driver_record(self, driver: Dict[str, Any]) -> None:
        """Возвращает мягко удалённого водителя в справочник (таблица и дерево)."""
        if not driver.get("is_deleted"):
            QMessageBox.information(
                self, "Восстановление", "Этот водитель и так доступен в справочнике."
            )
            return

        driver_id = driver.get("id")
        try:
            if restore_driver(driver_id):
                self._refresh_driver_views()
                QMessageBox.information(
                    self, "Готово", "Водитель возвращён в справочник."
                )
                logger.info(f"Водитель восстановлен: ID={driver_id}")
            else:
                QMessageBox.critical(
                    self, "Ошибка", "Не удалось восстановить водителя."
                )
        except Exception as e:
            logger.error(f"Ошибка восстановления водителя: {e}")
            QMessageBox.critical(
                self, "Ошибка", f"Не удалось восстановить:\n\n{e}"
            )

    # ─────────────────────────────────────────────────────────
    # Карточка перевозчика выбранного водителя (вкладка «Водители»)
    # ─────────────────────────────────────────────────────────

    def _on_driver_selection_changed(self) -> None:
        """Выбор строки в таблице водителей: кнопка карточки перевозчика."""
        button = getattr(self, "btn_carrier_card", None)
        if button is None:  # до создания кнопки (не должно случаться)
            return
        button.setEnabled(self._driver_row_record() is not None)

    def _driver_row_record(self) -> Optional[Dict[str, Any]]:
        """Запись водителя, выбранная в таблице вкладки «Водители»."""
        table = getattr(self, "drivers_table", None)
        row = -1 if table is None else table.currentRow()
        if row < 0:
            return None

        item = table.item(row, DRIVER_COL_ID)
        record = item.data(Qt.UserRole) if item else None
        return record if isinstance(record, dict) else None

    def _on_open_driver_carrier(self) -> None:
        """
        «🚛 Перевозчик…»: диалог привязки водителя к перевозчику.

        Открывается список всех перевозчиков: текущий выделен и помечен «✓»,
        там же можно привязать другого, отвязать (с подтверждением) и
        загрузить перевозчика в форму. Вкладка «Водитель» диалогом не
        трогается — он про привязку к справочнику.
        """
        self._log_ui_action("нажата кнопка «🚛 Перевозчик…»")

        driver = self._driver_row_record()
        if driver is None:
            QMessageBox.warning(self, "Перевозчик", "Выберите водителя из списка.")
            return

        dialog = DriverCarrierDialog(
            driver,
            parent=self,
            on_load_carrier=self.on_load_carrier,
        )
        dialog.exec_()

        if dialog.changed:
            # Привязка поменялась — обновляем таблицу водителей и дерево.
            self._refresh_driver_views()