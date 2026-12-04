#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Константы справочника: колонки, роли узлов дерева, ключи раскладки.

Вынесено из ui/db_manager_dialog.py (шаг «разбиение огромных файлов»,
04.12.2026). ui/db_manager_dialog.py ре-экспортирует их: на прежние
имена опираются тесты и приватная часть.
"""

import logging

from PyQt5.QtCore import Qt



from ui.widgets.table_helpers import (
    MODE_FIXED,
)

logger = logging.getLogger("ui.db_manager_dialog")



#: Значения аргумента open_tab: какую вкладку открыть в режиме выбора.
#: Совпадают с индексами вкладок QTabWidget в __init__ (перевозчики, водители,
#: заказчики) — по ним же выбирается таблица и обработчик.
OPEN_TAB_CARRIERS = "carriers"
OPEN_TAB_DRIVERS = "drivers"
OPEN_TAB_CUSTOMERS = "customers"

#: Вкладка QTabWidget по имени режима выбора.
OPEN_TAB_INDEX = {
    OPEN_TAB_CARRIERS: 0,
    OPEN_TAB_DRIVERS: 1,
    OPEN_TAB_CUSTOMERS: 2,
}

#: Колонки таблиц справочника (ШАГ FIX-6, часть E).
#: Все колонки Interactive: оператор тянет границы мышью, длинные
#: наименования и ФИО видно целиком, лишнее уходит в горизонтальную
#: прокрутку. Раскладка запоминается в QSettings — у каждой таблицы свой
#: ключ (`ui/db_manager/…`), как у остальных таблиц проекта.
ORGANIZATIONS_COLUMNS_CONFIG = (
    (0, MODE_FIXED, 60),    # ID
    (1, MODE_FIXED, 320),   # Наименование
    (2, MODE_FIXED, 130),   # ИНН
    (3, MODE_FIXED, 120),   # КПП
    (4, MODE_FIXED, 250),   # Директор
    (5, MODE_FIXED, 90),    # Статус
)

DRIVERS_COLUMNS_CONFIG = (
    (0, MODE_FIXED, 60),    # ID
    (1, MODE_FIXED, 260),   # ФИО
    (2, MODE_FIXED, 220),   # Перевозчик (ШАГ «Привязка водителей…»)
    (3, MODE_FIXED, 110),   # Дата рождения
    (4, MODE_FIXED, 140),   # Паспорт
    (5, MODE_FIXED, 140),   # Телефон
    (6, MODE_FIXED, 90),    # Статус
)

#: Нижние границы ширин: ниже них колонка не сжимается.
ORGANIZATIONS_COLUMN_MINIMUMS = {0: 50, 1: 160, 2: 100, 3: 90, 4: 140, 5: 80}
DRIVERS_COLUMN_MINIMUMS = {0: 50, 1: 160, 2: 160, 3: 110, 4: 140, 5: 140, 6: 80}

# ── Дерево перевозчиков (ШАГ «Дерево перевозчиков») ──
# Вкладка «Перевозчики» — не таблица, а дерево: верхний уровень —
# перевозчики, дети — их водители (drivers.default_carrier_id).
# Колонок пять (без «ID» таблицы организаций): запись лежит в данных узла,
# а не в отдельной колонке. У водителя своих ИНН и КПП нет, поэтому те же
# колонки означают другое: «Директор» — дата рождения, «Статус» — телефон.
CARRIER_TREE_HEADERS = ("Наименование", "ИНН", "КПП", "Директор", "Статус")

CARRIER_TREE_COLUMNS_CONFIG = (
    (0, MODE_FIXED, 340),   # Наименование (у водителя — «👤 ФИО»)
    (1, MODE_FIXED, 130),   # ИНН
    (2, MODE_FIXED, 120),   # КПП
    (3, MODE_FIXED, 220),   # Директор / дата рождения водителя
    (4, MODE_FIXED, 150),   # Статус / телефон водителя
)

CARRIER_TREE_COLUMN_MINIMUMS = {0: 200, 1: 100, 2: 90, 3: 140, 4: 120}

#: Номера колонок дерева перевозчиков (читаются по имени, а не по числу).
CARRIER_COL_NAME = 0
CARRIER_COL_INN = 1
CARRIER_COL_KPP = 2
CARRIER_COL_DIRECTOR = 3
CARRIER_COL_STATUS = 4

#: Колонка, в данных которой лежит запись узла (одна на все колонки).
NODE_COLUMN = 0

#: Роли данных узла: сама запись справочника и вид узла.
NODE_RECORD_ROLE = Qt.UserRole
NODE_KIND_ROLE = Qt.UserRole + 1

NODE_KIND_CARRIER = "carrier"
NODE_KIND_DRIVER = "driver"

#: Приставки узлов: по ним видно уровень дерева.
CARRIER_NODE_PREFIX = "🚛 "
DRIVER_NODE_PREFIX = "👤 "

#: Что показывать вместо пустого ФИО водителя.
DRIVER_WITHOUT_NAME = "(без ФИО)"

#: Подпись мягко удалённой записи (колонка «Статус», как и раньше).
DELETED_STATUS_TITLE = "удалён"

#: Ключи QSettings для раскладки таблиц справочника.
ORGANIZATIONS_WIDTHS_KEY = "ui/db_manager/organizations"
DRIVERS_WIDTHS_KEY = "ui/db_manager/drivers"
#: Раскладка дерева перевозчиков.
CARRIER_TREE_WIDTHS_KEY = "ui/db_manager/carriers_tree"
#: Раскладка таблицы истории работы водителя у перевозчиков.
DRIVER_CARRIERS_WIDTHS_KEY = "ui/db_manager/driver_carriers"

#: Номера колонок таблицы водителей: читаются по имени, чтобы добавление
#: колонки «Перевозчик» не сдвинуло молча остальные (ШАГ «Привязка
#: водителей к перевозчикам»).
DRIVER_COL_ID = 0
DRIVER_COL_NAME = 1
DRIVER_COL_CARRIER = 2
DRIVER_COL_BIRTH_DATE = 3
DRIVER_COL_PASSPORT = 4
DRIVER_COL_PHONE = 5
DRIVER_COL_STATUS = 6

#: Пункт фильтра «Все перевозчики» и «без перевозчика» в списке водителей.
CARRIER_FILTER_ALL = -1
CARRIER_FILTER_NONE = 0


# ═════════════════════════════════════════════════════════════
# Диалоги редактирования
# ═════════════════════════════════════════════════════════════
