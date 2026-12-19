#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Вкладка «Условия договора».
Содержит:
  - форму перевозчика (ООО / ИП) и ставку НДС — из них вычисляется
    «тип перевозчика», по которому выбирается бланк
  - маршрут
  - места погрузки/выгрузки (таблицы «Наименование | Адрес | Дата | Время»)
  - ПЛАНОВЫЕ даты подачи ТС и завершения выгрузки (для шаблона)
  - стоимость и порядок оплаты
  - особые условия

Наименование салона (ШАГ FIX-2.5) подтягивается из справочника адресов:
при вводе адреса вкладка ищет запись с похожим адресом и, если наименование
в строке ещё пустое, подставляет его. Ручной ввод не затирается: любое
заполненное наименование остаётся как есть.

Отправляет сигналы loadings_changed / unloadings_changed при изменении
таблиц погрузок/выгрузок, чтобы другие вкладки могли обновить свои списки.
"""

import logging
import re
from typing import Dict, Any, List, Optional, Tuple

from PyQt5.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QFormLayout, QLineEdit,
    QDateEdit, QTimeEdit, QDoubleSpinBox, QComboBox, QTextEdit,
    QLabel, QGroupBox, QHBoxLayout, QScrollArea,
    QMessageBox, QTableWidget, QTableWidgetItem,
    QAbstractItemView,
)
from PyQt5.QtCore import QDate, QEvent, QSize, QTime, QTimer, Qt, pyqtSignal

from core.dates import parse_date
from core.utils.route_text import route_from_points
from core.data.price_block import build_price_block
from core.vat import (
    DEFAULT_ENTITY_TYPE, DEFAULT_VAT_RATE, ENTITY_TYPES, VAT_RATES,
    compute_carrier_type, compute_vat, normalize_entity_type,
    normalize_vat_rate, split_carrier_type, total_from_base, vat_rate_number,
)
from ui.icons import action_icon
from ui.tabs.base_tab import TabMixin
from ui.widgets import RecognitionPanel
from ui.widgets.table_helpers import (
    MODE_CONTENTS, MODE_FIXED, MODE_STRETCH,
    install_tooltip_on_table, make_table_expandable, setup_point_table,
)
from ui import theme
from ui.address_book_dialog import AddressBookDialog
from ui.customer_selection import (
    customer_title, find_customer, unique_customers,
    preferred_customer_index,
)
from ui.widgets.linked_contracts import (
    CARRIER_SECTION_TITLE, LinkedContractChoice, LinkedContractsPanel,
)
from db.database import get_addresses, get_all_organizations, load_organization_by_id

logger = logging.getLogger("ui.tabs.contract_tab")

MAX_POINTS = 10

#: Колонки таблиц погрузок и выгрузок (порядок — как в бланке договора:
#: сначала наименование салона, затем адрес).
COL_NAME = 0
COL_ADDRESS = 1
COL_DATE = 2
COL_TIME = 3

#: Заголовки колонок таблиц точек маршрута. Формат прямо в заголовке: дата и
#: время вводятся текстом, и раньше оператор узнавал формат только из ошибки
#: «Дата выгрузки раньше даты погрузки» (08.12.2026).
POINT_HEADERS = ("Наименование", "Адрес *", "Дата", "Время")

#: Подпись раздела точек: формат даты и времени пишется прямо в заголовке
#: раздела. В шапке колонки он не помещается (Qt обрезает текст заголовка),
#: а подсказка под таблицей исчезает, как только появилась первая точка.
POINTS_FORMAT_HINT = "дата — ДД.ММ.ГГГГ, время — ЧЧ:ММ или 08:00-20:00"

#: Подсказка под пустой таблицей: что делать с точкой.
POINTS_HINT = (
    "Введите адрес в строке или выберите готовую точку кнопкой "
    "«Из справочника». Дата и время — по желанию, они печатаются в договоре."
)

#: Режимы и ширины колонок таблиц точек (ШАГ FIX-5). Адрес — главная
#: колонка, она тянется по ширине таблицы; наименование — по содержимому;
#: дата и время фиксированные: в них 10 и 5 символов, растягивать нечего.
POINT_COLUMNS_CONFIG = (
    (COL_NAME, MODE_CONTENTS, 0),
    (COL_ADDRESS, MODE_STRETCH, 0),
    (COL_DATE, MODE_FIXED, 100),
    (COL_TIME, MODE_FIXED, 120),
)

#: Нижние границы ширин: «Дат» и «Вре» в шапке — это слишком узкие колонки.
#: Заголовки с форматом («Дата (ДД.ММ.ГГГГ)») шире прежних.
POINT_COLUMN_MINIMUMS = {COL_NAME: 100, COL_DATE: 90, COL_TIME: 110}

#: Формат даты точки (как в бланке и в плановых датах).
POINT_DATE_FORMAT = "ДД.ММ.ГГГГ"

#: Как выглядит время точки: «08:00» или окно «08:00-20:00».
_TIME_TOKEN_RE = re.compile(r"(?<!\d)(\d{1,2})\s*[:.]\s*(\d{2})(?!\d)")

#: Разделители внутри окна времени («08:00 - 20:00» → «08:00-20:00»).
_TIME_RANGE_RE = re.compile(r"\s*[–—−-]\s*")


def _two_digit_time(match) -> str:
    """Кусок времени «8:5» → «08:05»: одна цифра часа дополняется нулём."""
    hour = int(match.group(1))
    minute = match.group(2)
    if len(minute) == 1:
        minute = "0" + minute
    return f"{hour:02d}:{minute}"


def normalize_point_date(text: str) -> str:
    """Дата точки в виде «ДД.ММ.ГГГГ»; неразобранный текст — как есть."""
    parsed = parse_date(text, warn=False)
    if parsed is None:
        return text
    return parsed.strftime("%d.%m.%Y")


#: Ячейка времени целиком: одно время или окно «08:00-20:00».
FULL_TIME_RE = re.compile(
    r"^\s*(\d{1,2})\s*[:.]\s*(\d{2})"
    r"(?:\s*[–—−-]\s*(\d{1,2})\s*[:.]\s*(\d{2}))?\s*$"
)


def normalize_point_time(text: str) -> str:
    """
    Время точки: «8:00-20:00» → «08:00-20:00», «08.00» → «08:00».

    Нормализуется ТОЛЬКО ячейка, целиком похожая на время или окно времени.
    Иначе «08.12.2026», введённая не в ту колонку, превратилась бы в
    «08:12.2026» (проверено ревью 08.12.2026) — дата должна остаться датой,
    даже если её вводят не туда.
    """
    match = FULL_TIME_RE.match(text)
    if not match:
        return text
    from_hour, from_minute, to_hour, to_minute = match.groups()
    window = f"{int(from_hour):02d}:{from_minute}"
    if to_hour is not None and to_minute is not None:
        window += f"-{int(to_hour):02d}:{to_minute}"
    return window

#: Нижняя граница ВЫСОТЫ таблиц точек: 120 пикселей — это шапка (около 21)
#: и две полные строки по 40 (ROW_HEIGHT_TWO_LINES). Было 80: видно было
#: полторы строки, и адрес второй точки оператор не читал.
POINT_TABLE_MIN_HEIGHT = 120

#: Верхний предел высоты таблицы точек. Дальше — прокрутка внутри таблицы:
#: больше десяти строк (MAX_POINTS) не бывает, поэтому предел только
#: страховка от разъехавшейся вёрстки.
POINT_TABLE_MAX_HEIGHT = 560

#: Сколько пикселей добавлять к посчитанной высоте (рамка и запас).
POINT_TABLE_PADDING = 10

#: Ключи QSettings для раскладки колонок (у таблиц она своя).
LOADINGS_WIDTHS_KEY = "ui/contract_tab/loadings_columns"
UNLOADINGS_WIDTHS_KEY = "ui/contract_tab/unloadings_columns"

#: Пауза перед поиском салона в справочнике: запрос уходит после того, как
#: пользователь перестал печатать адрес, а не на каждую букву.
SALON_LOOKUP_DELAY_MS = 400

#: Сколько первых полей адреса участвует в запасном запросе («г. Москва,
#: ул. Перерва, д. 19» → «г. Москва, ул. Перерва»): полный адрес из UI
#: почти никогда не совпадает с адресом справочника посимвольно.
SALON_FALLBACK_PARTS = 2

#: Размер выборки при поиске салона: имя ищем среди первых совпадений —
#: страница справочника целиком здесь не нужна.
SALON_SEARCH_LIMIT = 20


class PlanDateEdit(QDateEdit):
    """Дата с календарём без случайного изменения колёсиком мыши."""

    def wheelEvent(self, event):
        event.ignore()


class PlanTimeEdit(QTimeEdit):
    """Время, которое меняется только при явном редактировании."""

    def wheelEvent(self, event):
        event.ignore()


class NoWheelComboBox(QComboBox):
    """Не переключает пункт при прокрутке формы."""

    def wheelEvent(self, event):
        event.ignore()


class NoWheelDoubleSpinBox(QDoubleSpinBox):
    """Не меняет стоимость при прокрутке формы."""

    def wheelEvent(self, event):
        event.ignore()


class ContractTab(TabMixin, QWidget):
    """Вкладка с условиями договора."""

    recognize_requested = pyqtSignal(str)

    # ── Действия вкладки (ЭТАП 2B) ──
    create_contract_requested = pyqtSignal()
    clear_requested = pyqtSignal()

    # ── Сигналы для синхронизации с другими вкладками ──
    loadings_changed = pyqtSignal()
    unloadings_changed = pyqtSignal()

    # ── Заказчик (09.12.2026): выбор на этой вкладке вместо отдельной ──
    #: Выбран другой заказчик (словарь записи справочника или None).
    #: Главное окно по нему заполняет модель данных договора.
    customer_selected = pyqtSignal(object)
    #: Нажата «Реквизиты…»: окно открывает карточку заказчика
    #: (пустой словарь — завести нового).
    customer_details_requested = pyqtSignal(object)

    def __init__(self):
        super().__init__()

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        # Нужна фильтру колеса: таблица без своей прокрутки отдаёт колесо ей.
        self._scroll_area = scroll

        content_widget = QWidget()
        layout = QVBoxLayout(content_widget)

        # ── Панель распознавания ──
        # Кнопки «📥 Импорт из файла» здесь нет (задание оператора
        # 06.12.2026): реквизиты организации в условиях договора не нужны.
        self.recognition_panel = RecognitionPanel(
            placeholder="Вставьте текст с условиями договора (маршрут, даты, стоимость)...",
            show_file_import_button=False,
        )
        self.recognition_panel.recognize_requested.connect(self._on_recognize_requested)
        layout.addWidget(self.recognition_panel)

        # ── Основные условия ──
        main_group = QGroupBox("Основные условия")
        main_layout = QFormLayout(main_group)

        self.number = QLineEdit()
        self.number.setPlaceholderText("Например: 08122026-10 — формируется автоматом")
        self.number.setToolTip(
            "Номер договора. Поле заполняется автоматически (дата + число), "
            "но его можно исправить вручную. Кнопка «Новый» даёт другой номер, "
            "очистка вкладки номер НЕ меняет."
        )
        number_row = QHBoxLayout()
        number_row.setContentsMargins(0, 0, 0, 0)
        number_row.setSpacing(6)
        number_row.addWidget(self.number, 1)
        self.btn_new_number = theme.secondary_button(
            "Новый", tooltip="Сформировать другой номер договора"
        )
        self.btn_new_number.clicked.connect(self._on_new_number_clicked)
        number_row.addWidget(self.btn_new_number)
        main_layout.addRow("Номер договора *", number_row)

        self.date = QDateEdit()
        self.date.setDisplayFormat("dd.MM.yyyy")
        self.date.setCalendarPopup(True)
        self.date.setDate(QDate.currentDate())
        main_layout.addRow("Дата заключения *", self.date)

        # ── Заказчик: выбор из справочника вместо отдельной вкладки ──
        # Заказчиков в работе два (ООО «ТЕХНОЛОГИСТИКА», ИП Хейгетян), и
        # пятнадцать полей реквизитов на каждый договор не нужны: выбираем
        # запись, а правим её в карточке по кнопке.
        self.customer_combo = NoWheelComboBox()
        self.customer_combo.setMinimumWidth(340)
        self.customer_combo.setToolTip(
            "Заказчик договора. Список — из справочника заказчиков без "
            "дублей (одна запись на организацию). Реквизиты правятся "
            "кнопкой «Реквизиты…»."
        )
        self.customer_combo.currentIndexChanged.connect(
            self._on_customer_combo_changed
        )
        self.btn_customer_details = theme.secondary_button(
            "Реквизиты…",
            tooltip="Открыть и изменить реквизиты выбранного заказчика",
        )
        self.btn_customer_details.clicked.connect(
            self._on_customer_details_clicked
        )
        # ── Рамка внимания вокруг заказчика (ETRN-60) ──
        # Ошибка выбора заказчика — самая дорогая из «тихих»: договор
        # печатается с чужими реквизитами и подписантом. Поэтому поле стоит
        # не обычной строкой формы, а рамкой цвета предупреждения темы:
        # жирная подпись, подсказка «проверьте», обводка. Оформление — из
        # ui/theme.py (AttentionFrame), чтобы смена темы перекрашивала её.
        self.customer_box = theme.attention_frame(
            tooltip=(
                "Выбор заказчика определяет реквизиты, банк и подписанта "
                "в договоре — проверьте его перед созданием документа"
            )
        )
        box_layout = QVBoxLayout(self.customer_box)
        box_layout.setContentsMargins(12, 8, 12, 8)
        box_layout.setSpacing(6)

        self.customer_title = theme.attention_title("Заказчик договора *")
        box_layout.addWidget(self.customer_title)

        self.customer_hint = QLabel(
            "Проверьте заказчика: от него зависят реквизиты, банк и подпись "
            "в договоре"
        )
        self.customer_hint.setWordWrap(True)
        self.customer_hint.setStyleSheet(
            f"color: {theme.palette().get('text_muted')}; font-size: 9pt;"
        )
        box_layout.addWidget(self.customer_hint)

        customer_row = QHBoxLayout()
        customer_row.setContentsMargins(0, 0, 0, 0)
        customer_row.setSpacing(6)
        customer_row.addWidget(self.customer_combo, 1)
        customer_row.addWidget(self.btn_customer_details)
        box_layout.addLayout(customer_row)

        main_layout.addRow(self.customer_box)

        layout.addWidget(main_group)

        # ── Маршрут ──
        route_group = QGroupBox("Маршрут и погрузка/выгрузка")
        route_layout = QVBoxLayout(route_group)

        route_form = QFormLayout()
        self.route = QLineEdit()
        self.route.setPlaceholderText(
            "Заполняется по местам погрузки и выгрузки: Белоостров - Ростов-на-Дону"
        )
        self.route.setToolTip(
            "Маршрут печатается в договоре и попадает в имя папки рейса. "
            "Поле заполняется само по городам точек, пока его не правили руками; "
            "кнопка «По точкам» пересобирает его заново."
        )
        self.route.textEdited.connect(self._on_route_edited)
        route_row = QHBoxLayout()
        route_row.setContentsMargins(0, 0, 0, 0)
        route_row.setSpacing(6)
        route_row.addWidget(self.route, 1)
        self.btn_route_from_points = theme.secondary_button(
            "По точкам", tooltip="Собрать маршрут из городов погрузки и выгрузки"
        )
        self.btn_route_from_points.clicked.connect(self._on_route_from_points_clicked)
        route_row.addWidget(self.btn_route_from_points)
        route_form.addRow("Маршрут *", route_row)
        route_layout.addLayout(route_form)

        # ── Таблица «Места погрузки» ──
        loading_label = QLabel(f"Места погрузки (до 10): {POINTS_FORMAT_HINT}")
        loading_label.setStyleSheet("font-weight: bold; font-size: 10pt; margin-top: 6px;")
        route_layout.addWidget(loading_label)

        load_btns = QHBoxLayout()
        self.btn_add_loading = theme.secondary_button(
            "Добавить", tooltip="Добавить место погрузки (до 10)"
        )
        self.btn_add_loading.clicked.connect(self._on_add_loading)
        load_btns.addWidget(self.btn_add_loading)

        self.btn_book_loading = theme.secondary_button(
            "Из справочника",
            tooltip="Выбрать готовый склад или салон из справочника адресов",
        )
        self.btn_book_loading.clicked.connect(self._on_open_loading_book)
        load_btns.addWidget(self.btn_book_loading)

        load_btns.addStretch()
        self.btn_remove_loading = self._make_remove_button(
            "Удалить выбранную погрузку (Delete)"
        )
        self.btn_remove_loading.clicked.connect(self._on_remove_loading)
        load_btns.addWidget(self.btn_remove_loading)
        route_layout.addLayout(load_btns)

        self.loadings_table = self._make_points_table(LOADINGS_WIDTHS_KEY)
        self._init_loading_row(0)
        route_layout.addWidget(self.loadings_table)

        self.loadings_hint = self._make_points_hint()
        route_layout.addWidget(self.loadings_hint)

        # ── Таблица «Места выгрузки» ──
        unloading_label = QLabel(f"Места выгрузки (до 10): {POINTS_FORMAT_HINT}")
        unloading_label.setStyleSheet("font-weight: bold; font-size: 10pt; margin-top: 6px;")
        route_layout.addWidget(unloading_label)

        unload_btns = QHBoxLayout()
        self.btn_add_unloading = theme.secondary_button(
            "Добавить", tooltip="Добавить место выгрузки (до 10)"
        )
        self.btn_add_unloading.clicked.connect(self._on_add_unloading)
        unload_btns.addWidget(self.btn_add_unloading)

        self.btn_book_unloading = theme.secondary_button(
            "Из справочника",
            tooltip="Выбрать готовый салон из справочника адресов",
        )
        self.btn_book_unloading.clicked.connect(self._on_open_unloading_book)
        unload_btns.addWidget(self.btn_book_unloading)

        unload_btns.addStretch()
        self.btn_remove_unloading = self._make_remove_button(
            "Удалить выбранную выгрузку (Delete)"
        )
        self.btn_remove_unloading.clicked.connect(self._on_remove_unloading)
        unload_btns.addWidget(self.btn_remove_unloading)
        route_layout.addLayout(unload_btns)

        self.unloadings_table = self._make_points_table(UNLOADINGS_WIDTHS_KEY)
        self._init_unloading_row(0)
        route_layout.addWidget(self.unloadings_table)

        self.unloadings_hint = self._make_points_hint()
        route_layout.addWidget(self.unloadings_hint)

        layout.addWidget(route_group)

        # ═══════════════════════════════════════════════════════════
        # ── ПЛАНОВЫЕ ДАТЫ (для шаблона договора) ──
        # ═══════════════════════════════════════════════════════════
        # Пока оператор не трогал поля, даты берутся из точек маршрута:
        # подача — из первой погрузки, завершение — из последней выгрузки.
        # Раньше здесь всегда стояли «сегодня» и «сегодня + 3» и молча
        # печатались в договоре — дата рейса расходилась с реальной.
        plan_group = QGroupBox("Плановые даты (печатаются в договоре)")
        plan_layout = QFormLayout(plan_group)

        self.loading_plan_date = PlanDateEdit()
        self.loading_plan_date.setDisplayFormat("dd.MM.yyyy")
        self.loading_plan_date.setCalendarPopup(True)
        self.loading_plan_date.setDate(QDate.currentDate())
        self.loading_plan_date.setFixedWidth(150)
        self.loading_plan_date.setToolTip(
            "Плановая дата подачи ТС под погрузку — печатается в договоре. "
            "Берётся из даты первой погрузки, пока дату не поставили вручную."
        )
        self.loading_plan_date.dateChanged.connect(self._on_plan_loading_changed)
        plan_layout.addRow("Плановая дата подачи ТС:", self.loading_plan_date)

        self.plan_loading_note = self._make_plan_note()
        plan_layout.addRow("", self.plan_loading_note)

        time_layout = QHBoxLayout()

        self.loading_plan_time_from = PlanTimeEdit()
        self.loading_plan_time_from.setDisplayFormat("HH:mm")
        self.loading_plan_time_from.setTime(QTime(8, 0))
        self.loading_plan_time_from.setFixedWidth(90)
        time_layout.addWidget(QLabel("с"))
        time_layout.addWidget(self.loading_plan_time_from)

        self.loading_plan_time_to = PlanTimeEdit()
        self.loading_plan_time_to.setDisplayFormat("HH:mm")
        self.loading_plan_time_to.setTime(QTime(20, 0))
        self.loading_plan_time_to.setFixedWidth(90)
        time_layout.addWidget(QLabel("по"))
        time_layout.addWidget(self.loading_plan_time_to)
        time_layout.addStretch()

        plan_layout.addRow("Время подачи:", time_layout)

        self.unloading_plan_date = PlanDateEdit()
        self.unloading_plan_date.setDisplayFormat("dd.MM.yyyy")
        self.unloading_plan_date.setCalendarPopup(True)
        self.unloading_plan_date.setDate(QDate.currentDate().addDays(3))
        self.unloading_plan_date.setFixedWidth(150)
        self.unloading_plan_date.setToolTip(
            "Плановая дата завершения выгрузки — печатается в договоре. "
            "Берётся из даты последней выгрузки, пока дату не поставили вручную."
        )
        self.unloading_plan_date.dateChanged.connect(
            self._on_plan_unloading_changed
        )
        plan_layout.addRow("Плановая дата завершения выгрузки:", self.unloading_plan_date)

        self.plan_unloading_note = self._make_plan_note()
        plan_layout.addRow("", self.plan_unloading_note)

        # ── Место на экране (11.12.2026, задание оператора) ──
        # Блок стоит сразу ПОД «Основные условия», то есть под полем
        # «Заказчик договора»: плановые даты печатаются в договоре и
        # проверяются вместе с заказчиком, а не после длинной таблицы точек
        # маршрута. Порядок задаётся вставкой по индексу: сам блок собирается
        # ЗДЕСЬ (после маршрута), но показывается выше него.
        layout.insertWidget(layout.indexOf(main_group) + 1, plan_group)

        # ═══════════════════════════════════════════════════════════
        # ── СТОИМОСТЬ УСЛУГ: СЛЕВА ДОГОВОР, СПРАВА ЗЕРКАЛО ──
        # ═══════════════════════════════════════════════════════════
        # Форма стороны и ставка НДС выбираются ЗДЕСЬ (шаг «Ставки НДС»):
        # раньше форма была переключателем «Тип перевозчика», а «с НДС или
        # без» — радиокнопками, и это расходилось с видом перевозчика из
        # справочника. Теперь форма и ставка — один источник истины, а
        # `carrier_type` вкладка вычисляет из них (core/vat.py).
        #
        # Правая половина (19.12.2026, задание оператора): сюда переехало
        # окно «Создание договора». Слева — договор с перевозчиком, справа —
        # зеркало с китайской стороной; зеркал может быть несколько
        # (например, Джитуры и Гаки), поэтому это список карточек, а не
        # радиокнопки «одно из». Модального окна при «Создать договор»
        # больше нет — весь выбор сделан здесь, до нажатия кнопки.
        price_group = QGroupBox("Стоимость услуг")
        self.price_group = price_group
        price_layout = QHBoxLayout(price_group)
        price_layout.setContentsMargins(16, 12, 16, 12)
        price_layout.setSpacing(24)

        # ── Левая колонка: договор с перевозчиком (прежние поля) ──
        carrier_column = QWidget()
        carrier_layout = QVBoxLayout(carrier_column)
        carrier_layout.setContentsMargins(0, 0, 0, 0)
        carrier_layout.setSpacing(6)

        carrier_heading = QLabel(CARRIER_SECTION_TITLE)
        carrier_heading.setObjectName("sectionHeading")
        carrier_layout.addWidget(carrier_heading)

        carrier_form = QFormLayout()
        carrier_form.setContentsMargins(0, 0, 0, 0)
        carrier_form.setHorizontalSpacing(12)
        carrier_form.setVerticalSpacing(7)
        carrier_form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        carrier_layout.addLayout(carrier_form)
        carrier_layout.addStretch()
        price_layout.addWidget(carrier_column, 1)

        #: Форма левой колонки — по ней тесты и подсказки читают подписи.
        self.price_form = carrier_form

        self.entity_type = NoWheelComboBox()
        self.entity_type.addItems(list(ENTITY_TYPES))
        self.entity_type.setCurrentText(DEFAULT_ENTITY_TYPE)
        self.entity_type.setToolTip(
            "Форма перевозчика: ООО или ИП. От неё зависит бланк договора — "
            "и это единственное место, где она выбирается: на вкладке "
            "«Перевозчик» форма подстраивается под это поле."
        )
        carrier_form.addRow("Форма (бланк)", self.entity_type)

        self.vat_rate = NoWheelComboBox()
        self.vat_rate.addItems(list(VAT_RATES))
        self.vat_rate.setCurrentText(DEFAULT_VAT_RATE)
        self.vat_rate.setToolTip(
            "Ставка НДС Перевозчика (исполнителя). «Без НДС» — перевозчик "
            "не плательщик налога (УСН до 20 млн ₽), «5%» и «7%» — "
            "специальные ставки УСН без вычетов, «0%» — ставка есть, налог "
            "нулевой."
        )
        carrier_form.addRow("Ставка НДС", self.vat_rate)

        self.price_input = NoWheelDoubleSpinBox()
        self.price_input.setRange(0, 100000000)
        self.price_input.setDecimals(2)
        self.price_input.setSuffix(" ₽")
        # Стоимость НЕ подставляется: пустое поле — ноль, о незаполненной
        # стоимости скажет валидатор. Раньше здесь стояло 400 000 ₽ —
        # число выглядело как введённое оператором (ШАГ FIX-6, часть C).
        self.price_input.setValue(0)
        self.price_input.setToolTip(
            "Стоимость услуг — ИТОГ с НДС, который видит заказчик (сумма "
            "договора). База без НДС и сам налог вкладка считает из неё."
        )
        carrier_form.addRow("Стоимость (итог с НДС) *", self.price_input)

        # ── Расчётные поля: только для чтения ──
        # Оформление «только для чтения» берётся из темы (ui/theme.py):
        # локальный стиль нужен потому, что Qt не пересчитывает QSS при
        # изменении свойства readOnly у уже отрисованного поля.
        self.vat_amount = QLineEdit()
        self.vat_amount.setReadOnly(True)
        self.vat_amount.setProperty("readonlyField", True)
        self.vat_amount.setStyleSheet(theme.readonly_field_qss())
        self.vat_amount.setToolTip(
            "Считается из «Стоимости»: НДС уже включён в итог, здесь он "
            "показан отдельно. Поле не редактируется."
        )
        carrier_form.addRow("НДС в том числе", self.vat_amount)

        self.price_without_vat = QLineEdit()
        self.price_without_vat.setReadOnly(True)
        self.price_without_vat.setProperty("readonlyField", True)
        self.price_without_vat.setStyleSheet(theme.readonly_field_qss())
        self.price_without_vat.setToolTip(
            "Считается из «Стоимости»: итог минус НДС. Поле не редактируется."
        )
        carrier_form.addRow("Без НДС (расчёт)", self.price_without_vat)

        self.payment_days = QLineEdit()
        self.payment_days.setPlaceholderText("10")
        self.payment_days.setMaxLength(3)
        self.payment_days.setText("10")
        self.payment_days.setToolTip(
            "Срок оплаты в днях — печатается в договоре («оплата в течение N "
            "дней»). По умолчанию 10."
        )
        carrier_form.addRow("Оплата в течение, дней *", self.payment_days)

        # ── Предоплата (разбивка оплаты на предоплату и окончательный расчёт) ──
        # Вводить можно ЛЮБОЕ из двух полей: оператор называет либо сумму
        # в рублях, либо процент, и второе поле пересчитывается. База
        # процента — «Стоимость», то есть итог договора (та же величина, что
        # печатается в договоре). При изменении стоимости сумма предоплаты
        # НЕ пересчитывается (её ввёл оператор) — обновляется только процент.
        #
        # Показывается ОДНО поле: какое — выбирает переключатель слева
        # (08.12.2026). Два одинаково выглядящих поля «₽» и «%» заставляли
        # гадать, какое из них главное; второе значение по-прежнему
        # пересчитывается и сохраняется, его просто не видно.
        self.prepayment_mode = NoWheelComboBox()
        self.prepayment_mode.addItem("Сумма, ₽", "amount")
        self.prepayment_mode.addItem("Процент, %", "percent")
        self.prepayment_mode.setToolTip(
            "Чем задаётся предоплата: суммой в рублях или процентом от "
            "«Стоимости». Второе значение считается автоматически."
        )
        self.prepayment_mode.setFixedWidth(140)
        self.prepayment_mode.currentIndexChanged.connect(
            self._on_prepayment_mode_changed
        )

        self.prepayment_amount = NoWheelDoubleSpinBox()
        self.prepayment_amount.setRange(0, 100000000)
        self.prepayment_amount.setDecimals(2)
        self.prepayment_amount.setSuffix(" ₽")
        self.prepayment_amount.setValue(0)
        self.prepayment_amount.setToolTip(
            "Сумма предоплаты в рублях. 0 — предоплата не предусмотрена. "
            "Процент в поле «%» пересчитается."
        )

        self.prepayment_percent = NoWheelDoubleSpinBox()
        self.prepayment_percent.setRange(0, 100)
        self.prepayment_percent.setDecimals(2)
        self.prepayment_percent.setSuffix(" %")
        self.prepayment_percent.setValue(0)
        self.prepayment_percent.setToolTip(
            "Процент предоплаты от «Стоимости». Сумма в рублях "
            "пересчитается."
        )

        prepayment_row = QHBoxLayout()
        prepayment_row.setContentsMargins(0, 0, 0, 0)
        prepayment_row.setSpacing(6)
        prepayment_row.addWidget(self.prepayment_mode)
        prepayment_row.addWidget(self.prepayment_amount, 1)
        prepayment_row.addWidget(self.prepayment_percent, 1)
        carrier_form.addRow("Предоплата", prepayment_row)

        # ── Правая колонка: зеркало с китайской стороной ──
        # Список карточек (а не одна радиокнопка): зеркал может быть
        # несколько. Типы-цели вкладка получает снаружи — от менеджера окон
        # (`set_linked_target_titles`), поэтому публичный код не знает
        # названий клиентских типов.
        self.linked_panel = LinkedContractsPanel(
            defaults_provider=self._linked_source_defaults
        )
        self.linked_panel.setToolTip(
            "Договоры с китайской стороной (зеркало). Каждый собирается из "
            "данных договора слева; можно добавить несколько."
        )
        price_layout.addWidget(self.linked_panel, 1)

        # ── Место на экране (11.12.2026, задание оператора) ──
        # «Стоимость услуг» — сразу ПОД «Плановыми датами»: даты и деньги
        # заполняются вместе, а длинная таблица точек маршрута уходит ниже
        # и не разрывает эту пару. Порядок задаётся вставкой по индексу:
        # блок собирается ЗДЕСЬ, но показывается выше маршрута.
        layout.insertWidget(layout.indexOf(plan_group) + 1, price_group)

        # ── Особые условия ──
        special_group = QGroupBox("Особые условия")
        special_layout = QVBoxLayout(special_group)

        self.special_conditions = QTextEdit()
        self.special_conditions.setPlaceholderText("Дополнительные условия договора...")
        self.special_conditions.setFixedHeight(200)
        special_layout.addWidget(self.special_conditions)

        layout.addWidget(special_group)

        layout.addStretch()

        scroll.setWidget(content_widget)

        main_layout = QVBoxLayout(self)
        main_layout.addWidget(scroll)

        # ── Панель действий внизу вкладки (ЭТАП 2B) ──
        # Добавляется в основной layout (вне прокрутки): поля вкладки идут
        # сверху вниз, и фиксированные высоты внутри scroll не меняются.
        self._tab_actions = self._build_tab_actions()
        main_layout.addWidget(self._tab_actions)

        # ── Сигналы расчёта ──
        self.price_input.valueChanged.connect(self._calculate_price)
        self.vat_rate.currentIndexChanged.connect(self._on_vat_rate_changed)
        self.entity_type.currentTextChanged.connect(self._on_entity_type_changed)
        # Предоплата двусторонняя: ввод суммы считает процент, ввод процента
        # считает сумму. Слоты защищены флагом _prepayment_syncing, иначе
        # setValue одного поля вызывал бы слот второго и так по кругу.
        self.prepayment_amount.valueChanged.connect(self._on_prepayment_changed)
        self.prepayment_percent.valueChanged.connect(
            self._on_prepayment_percent_changed
        )

        # ── Сигналы изменения таблиц погрузок/выгрузок ──
        self.loadings_table.itemChanged.connect(self._on_table_item_changed)
        self.unloadings_table.itemChanged.connect(self._on_table_item_changed)
        # Delete в таблице удаляет выбранную строку — привычное действие,
        # раньше для этого нужно было нажать кнопку.
        self.loadings_table.installEventFilter(self)
        self.unloadings_table.installEventFilter(self)

        # ── Поиск салона в справочнике (одна ячейка за раз) ──
        # Таймер один на вкладку: ввод идёт в одну ячейку, а держать
        # таймер на каждую строку обеих таблиц — лишние объекты.
        self._salon_cell: Optional[tuple] = None
        self._salon_timer = QTimer(self)
        self._salon_timer.setSingleShot(True)
        self._salon_timer.setInterval(SALON_LOOKUP_DELAY_MS)
        self._salon_timer.timeout.connect(self._lookup_salon_name)

        # Процент предоплаты и флаг синхронизации полей: до первого расчёта
        # предоплаты нет, синхронизация не идёт.
        self._prepayment_percent = 0.0
        self._prepayment_syncing = False

        # ── Автозаполнение от точек (08.12.2026) ──
        # Маршрут и плановые даты собираются из точек, ПОКА оператор не задал
        # их руками: у поля маршрута правил текст, у дат — дата менялась
        # вручную. Флаг `syncing` не даёт программной установке считаться
        # ручной правкой.
        self._route_auto = True
        self._plan_loading_auto = True
        self._plan_unloading_auto = True
        self._plan_syncing = False

        # Заказчик: записи справочника (без дублей) и «из документа» —
        # заказчик, которого в справочнике нет (пришёл из распознавания).
        self._customer_records: List[Dict[str, Any]] = []
        self._pending_customer: Optional[Dict[str, Any]] = None

        self._generate_contract_number()
        self._calculate_price()
        self._apply_prepayment_mode("amount")
        self._refresh_auto_fields()

        logger.debug("ContractTab инициализирована")

    # ─────────────────────────────────────────────────────────
    # Мелкие элементы вкладки
    # ─────────────────────────────────────────────────────────

    @staticmethod
    def _make_remove_button(tooltip: str):
        """
        Кнопка удаления строки точки: иконка корзины, без текста.

        Раньше это была красная кнопка «Удалить погрузку» между «Добавить» и
        «Из справочника»: три равные кнопки, где редкое действие стояло в
        середине частых. Теперь удаление — иконкой справа от частых кнопок,
        плюс клавиша Delete в самой таблице.
        """
        button = theme.ghost_button("", tooltip=tooltip)
        button.setIcon(action_icon("trash.svg"))
        button.setIconSize(QSize(18, 18))
        button.setFixedWidth(36)
        return button

    @staticmethod
    def _make_points_hint() -> QLabel:
        """
        Подсказка под пустой таблицей точек.

        Пустая строка таблицы не говорит, что в неё вводить и что рядом есть
        справочник; подсказка исчезает, как только появилась заполненная
        точка.
        """
        hint = QLabel(POINTS_HINT)
        hint.setWordWrap(True)
        hint.setStyleSheet("color: gray; font-size: 9pt; margin-top: 2px;")
        return hint

    @staticmethod
    def _make_plan_note() -> QLabel:
        """Серая пометка у плановой даты: откуда взялось значение."""
        note = QLabel("")
        note.setStyleSheet("color: gray; font-size: 9pt;")
        return note

    def _make_points_table(self, storage_key: str) -> QTableWidget:
        """
        Таблица точек маршрута: четыре колонки, ширины, подсказки, раскладка.

        Обе таблицы вкладки (погрузки и выгрузки) устроены одинаково,
        отличается только ключ хранения раскладки, поэтому настройка живёт
        здесь, а не дублируется дважды (ШАГ FIX-5).

        Высота: таблица растягивается по вертикали, длинный адрес
        переносится по словам, строка вмещает две строки текста
        (ШАГ «Высота таблиц точек»).
        """
        table = QTableWidget(1, len(POINT_HEADERS))
        table.setHorizontalHeaderLabels(list(POINT_HEADERS))
        setup_point_table(
            table,
            POINT_COLUMNS_CONFIG,
            storage_key=storage_key,
            minimums=POINT_COLUMN_MINIMUMS,
        )
        install_tooltip_on_table(table)
        make_table_expandable(table)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setMinimumHeight(POINT_TABLE_MIN_HEIGHT)
        return table

    # ─────────────────────────────────────────────────────────
    # Инициализация строк
    # ─────────────────────────────────────────────────────────

    def _init_loading_row(self, row: int, address: str = "", date_str: str = "",
                          time_str: str = "", name: str = "",
                          address_id: Any = None) -> None:
        self.loadings_table.setItem(row, COL_NAME, QTableWidgetItem(name))
        self._set_address_cell(self.loadings_table, row, address, address_id)
        self.loadings_table.setItem(row, COL_DATE, QTableWidgetItem(date_str))
        self.loadings_table.setItem(row, COL_TIME, QTableWidgetItem(time_str))

    def _init_unloading_row(self, row: int, address: str = "", date_str: str = "",
                            time_str: str = "", name: str = "",
                            address_id: Any = None) -> None:
        self.unloadings_table.setItem(row, COL_NAME, QTableWidgetItem(name))
        self._set_address_cell(self.unloadings_table, row, address, address_id)
        self.unloadings_table.setItem(row, COL_DATE, QTableWidgetItem(date_str))
        self.unloadings_table.setItem(row, COL_TIME, QTableWidgetItem(time_str))

    @staticmethod
    def _set_address_cell(table: QTableWidget, row: int, address: str,
                          address_id: Any = None) -> None:
        """
        Ячейка адреса точки + скрытая ссылка на запись справочника.

        Ссылка (id записи) живёт в данных ячейки (``Qt.UserRole``) и в текст
        не попадает: оператору она не нужна, а зеркалу машин нужна — по ней
        оно переносит точку как ссылку, а не как строку. Пустая ссылка —
        точка введена вручную или пришла из старой записи.
        """
        item = QTableWidgetItem(address)
        if address_id not in (None, ""):
            item.setData(Qt.UserRole, address_id)
        table.setItem(row, COL_ADDRESS, item)

    # ─────────────────────────────────────────────────────────
    # Сигналы при изменении таблиц
    # ─────────────────────────────────────────────────────────

    def _on_table_item_changed(self, item) -> None:
        """
        Реагирует на правку ячейки таблицы точек маршрута.

        Изменение адреса дополнительно запускает поиск салона: адрес —
        ключ, по которому наименование берётся из справочника. Остальные
        колонки (и ручная правка наименования) только оповещают соседние
        вкладки.

        Здесь же дата и время приводятся к одному виду («08.12.2026»,
        «08:00-20:00»): колонки текстовые, и раньше формат не подсказывался
        ничем, кроме ошибки валидатора.
        """
        table = self.sender()
        if table is self.loadings_table:
            self.loadings_changed.emit()
        elif table is self.unloadings_table:
            self.unloadings_changed.emit()
        else:
            return

        if item.column() in (COL_DATE, COL_TIME):
            self._normalize_point_cell(table, item)

        if item.column() == COL_ADDRESS:
            # Адрес правит оператор — ссылка на запись справочника устарела:
            # это уже другой адрес, и зеркало не должно выдавать его за
            # запись, выбранную из справочника. Снимаем скрытые данные
            # ячейки (без сигналов: правка данных не должна запускать
            # обработчик второй раз).
            if item.data(Qt.UserRole) is not None:
                table.blockSignals(True)
                try:
                    item.setData(Qt.UserRole, None)
                finally:
                    table.blockSignals(False)
            self._salon_cell = (table, item.row())
            self._salon_timer.start()

        # Точки изменились — маршрут и плановые даты (если они не ручные)
        # пересобираются сразу, чтобы не всплыло ошибкой при создании.
        self._refresh_auto_fields()

    def _normalize_point_cell(self, table: QTableWidget, item) -> None:
        """
        Приводит дату/время точки к одному виду, не теряя введённое.

        «8.12.2026» и «08/12/2026» → «08.12.2026»; «8:00-20:00» и «08.00»
        → «08:00-20:00», «08:00». Неразобранный текст остаётся как есть:
        стирать ввод оператора из-за формата нельзя, об этом скажет валидатор.
        """
        text = item.text()
        if not text.strip():
            return
        if item.column() == COL_DATE:
            normalized = normalize_point_date(text)
        else:
            normalized = normalize_point_time(text)

        if normalized == item.text():
            return
        table.blockSignals(True)
        try:
            item.setText(normalized)
        finally:
            table.blockSignals(False)

    # ─────────────────────────────────────────────────────────
    # Автозаполнение от точек: маршрут и плановые даты
    # ─────────────────────────────────────────────────────────
    # Зачем: маршрут и плановые даты печатаются в договоре, но вводились
    # руками, хотя рядом лежат те же места с адресами и датами. На рабочей
    # базе 08.12.2026 маршрут был пуст у 121 договора из 122, а плановые даты
    # молча оставались заводскими «сегодня / сегодня + 3». Теперь оба поля
    # заполняются из точек, ПОКА оператор не задал их сам; ручное значение
    # автозаполнение не трогает.

    def _refresh_auto_fields(self) -> None:
        """Пересобирает маршрут, плановые даты, подсказки и высоту таблиц."""
        self._refresh_route()
        self._refresh_plan_dates()
        self._update_points_hints()
        self._sync_points_heights()

    def _sync_points_heights(self) -> None:
        """
        Высота таблиц точек под число строк: добавил точку — таблица выросла.

        Раньше обе таблицы стояли в 120 пикселях независимо от числа точек:
        при трёх-пяти местах появлялась внутренняя прокрутка — маленькое окно
        внутри страницы, и колесо мыши крутило то таблицу, то страницу.
        Теперь таблица показывает все строки (до MAX_POINTS), а прокручивается
        только сама вкладка. Ровно одна строка остаётся высотой 120, чтобы
        пустая таблица не схлопывалась в полоску.
        """
        for table in (self.loadings_table, self.unloadings_table):
            rows = max(1, table.rowCount())
            header = max(table.horizontalHeader().sizeHint().height(), 24)
            row_height = table.verticalHeader().defaultSectionSize()
            height = max(
                POINT_TABLE_MIN_HEIGHT,
                header + rows * row_height + POINT_TABLE_PADDING,
            )
            height = min(height, POINT_TABLE_MAX_HEIGHT)
            if table.minimumHeight() == height and table.maximumHeight() == height:
                continue
            table.setMinimumHeight(height)
            table.setMaximumHeight(height)

    def _refresh_route(self) -> None:
        """Маршрут по городам точек — только если его не правили руками."""
        if not self._route_auto:
            return
        route = route_from_points(self.get_loadings(), self.get_unloadings())
        if self.route.text().strip() == route:
            return
        self.route.setText(route)

    def _on_route_edited(self, _text: str = "") -> None:
        """Оператор набрал маршрут сам — автозаполнение больше не вмешивается."""
        self._route_auto = False

    def _on_route_from_points_clicked(self) -> None:
        """
        Кнопка «По точкам»: принудительно собрать маршрут из точек.

        Пустая сборка (в адресах нет городов) НЕ стирает введённый маршрут:
        оператор нажал кнопку, чтобы получить текст, а не потерять свой.
        """
        route = route_from_points(self.get_loadings(), self.get_unloadings())
        if not route:
            logger.info("Маршрут: в точках нет городов — строка оставлена как есть")
            return
        self._route_auto = True
        self.route.setText(route)
        logger.info("Маршрут собран по точкам погрузки и выгрузки")

    def _refresh_plan_dates(self) -> None:
        """
        Плановые даты — из точек, пока их не задали вручную.

        Подача берётся из даты первой погрузки, завершение выгрузки — из
        даты последней выгрузки. Если в точках даты нет, поле остаётся как
        было и пометка говорит, что дату нужно проверить.
        """
        loadings = self.get_loadings()
        unloadings = self.get_unloadings()

        self._plan_syncing = True
        try:
            if self._plan_loading_auto:
                date = self._point_date(loadings[0]) if loadings else None
                if date is not None:
                    self.loading_plan_date.setDate(date)
        finally:
            self._plan_syncing = False

        self._plan_syncing = True
        try:
            if self._plan_unloading_auto:
                date = self._point_date(unloadings[-1]) if unloadings else None
                if date is not None:
                    self.unloading_plan_date.setDate(date)
        finally:
            self._plan_syncing = False

        self._refresh_plan_notes(loadings, unloadings)

    @staticmethod
    def _point_date(point: Dict[str, Any]) -> Optional[QDate]:
        """Дата точки как QDate (None — даты нет или она не разобралась)."""
        parsed = parse_date((point or {}).get("date"), warn=False)
        if parsed is None:
            return None
        return QDate(parsed.year, parsed.month, parsed.day)

    def _refresh_plan_notes(self, loadings: List[Dict], unloadings: List[Dict]) -> None:
        """Серые пометки: откуда взята плановая дата и что её стоит проверить."""
        if not self._plan_loading_auto:
            self.plan_loading_note.setText("дата задана вручную")
        elif loadings and self._point_date(loadings[0]) is not None:
            self.plan_loading_note.setText("взята из даты погрузки №1")
        else:
            self.plan_loading_note.setText("в точках нет даты — проверьте")

        if not self._plan_unloading_auto:
            self.plan_unloading_note.setText("дата задана вручную")
        elif unloadings and self._point_date(unloadings[-1]) is not None:
            self.plan_unloading_note.setText(
                f"взята из даты выгрузки №{len(unloadings)}"
            )
        else:
            self.plan_unloading_note.setText("в точках нет даты — проверьте")

    def _on_plan_loading_changed(self, _date=None) -> None:
        """Дату подачи правит оператор — дальше автозаполнение её не трогает."""
        if self._plan_syncing:
            return
        self._plan_loading_auto = False
        self._refresh_plan_notes(self.get_loadings(), self.get_unloadings())

    def _on_plan_unloading_changed(self, _date=None) -> None:
        """Дату завершения выгрузки правит оператор."""
        if self._plan_syncing:
            return
        self._plan_unloading_auto = False
        self._refresh_plan_notes(self.get_loadings(), self.get_unloadings())

    def _update_points_hints(self) -> None:
        """Подсказка «что вводить» видна, пока в таблице нет заполненных точек."""
        self.loadings_hint.setVisible(not self.get_loadings())
        self.unloadings_hint.setVisible(not self.get_unloadings())

    # ─────────────────────────────────────────────────────────
    # Заказчик: выбор из справочника и карточка реквизитов
    # ─────────────────────────────────────────────────────────
    # До 09.12.2026 у заказчика была своя вкладка с 15 полями. Заказчиков в
    # работе два, поля заполнялись из справочника и почти никогда не правились
    # вручную — вкладка занимала место и требовала прокрутки. Теперь здесь
    # селектор: реквизиты выбираются одной строкой, а карточка правится в
    # диалоге (открывает главное окно).

    def load_customers(self, preferred_id: Any = None) -> None:
        """
        Перечитывает список заказчиков из справочника.

        Дубли схлопываются (одна организация — одна строка), остаётся самая
        полная запись. Выбирается `preferred_id` (например, заказчик текущего
        договора), иначе — прежний выбор, иначе первый в списке.
        """
        try:
            records = get_all_organizations(is_carrier=False)
        except Exception as error:  # noqa: BLE001 — список не должен ронять вкладку
            logger.warning(f"Заказчики: справочник не прочитан ({error})")
            records = []
        self._customer_records = unique_customers(records)

        current_id = preferred_id
        if current_id in (None, ""):
            current_id = self.current_customer_id()

        blocked = self.customer_combo.blockSignals(True)
        try:
            self.customer_combo.clear()
            for record in self._customer_records:
                self.customer_combo.addItem(
                    customer_title(record) or "(без наименования)",
                    record.get("id"),
                )
            if self._pending_customer:
                # Заказчик из документа, которого нет в справочнике: показываем
                # отдельной строкой, чтобы оператор видел, что это не запись
                # справочника, и мог завести её кнопкой «Реквизиты…».
                self.customer_combo.addItem(
                    self._pending_customer_title(), None
                )
            # Выбор: текущий → заказчик по умолчанию (JCS) → первый.
            from db.crud.default_parties import default_customer_inn

            index = preferred_customer_index(
                self._customer_records, current_id,
                default_inn=default_customer_inn(),
                # «Заказчик у нас всегда JCS»: по умолчанию он главнее
                # сохранённого выбора (дефект 11.12.2026).
                prefer_default=True,
            )
            if index >= 0:
                self.customer_combo.setCurrentIndex(index)
            else:
                self._select_index_by_id(current_id)
        finally:
            self.customer_combo.blockSignals(blocked)
        logger.info(
            f"Заказчики: записей в справочнике {len(records)}, "
            f"в списке {len(self._customer_records)}"
        )

    def _has_pending_item(self) -> bool:
        """Есть ли в списке строка «заказчик из документа»."""
        return any(
            self.customer_combo.itemData(index) is None
            for index in range(self.customer_combo.count())
        )

    def _pending_customer_title(self) -> str:
        """Подпись строки «заказчик из документа, не из справочника»."""
        title = customer_title(self._pending_customer) or "без наименования"
        return f"{title} (из документа)"

    def _select_index_by_id(self, customer_id: Any) -> None:
        """Ставит выбор на запись с этим id (нет такой — первая строка)."""
        if customer_id not in (None, ""):
            for index in range(self.customer_combo.count()):
                if str(self.customer_combo.itemData(index)) == str(customer_id):
                    self.customer_combo.setCurrentIndex(index)
                    return
        if self.customer_combo.count():
            self.customer_combo.setCurrentIndex(0)

    def current_customer_id(self) -> Any:
        """ID выбранного заказчика (None — заказчик из документа)."""
        return self.customer_combo.currentData()

    def current_customer_record(self) -> Dict[str, Any]:
        """
        Запись выбранного заказчика целиком (все реквизиты).

        Для заказчика «из документа» возвращается то, что пришло с данными;
        пустой словарь — если ничего не выбрано.
        """
        customer_id = self.current_customer_id()
        if customer_id in (None, ""):
            return dict(self._pending_customer or {})
        record = find_customer(
            self._customer_records, {"id": customer_id}
        )
        if record is not None:
            return dict(record)
        # Справочник перечитали и запись пропала — берём из базы напрямую.
        try:
            loaded = load_organization_by_id(int(customer_id), is_carrier=False)
        except Exception as error:  # noqa: BLE001
            logger.warning(f"Заказчик ID={customer_id} не прочитан: {error}")
            loaded = None
        return dict(loaded or {})

    def select_customer_record(self, record: Optional[Dict[str, Any]]) -> None:
        """
        Ставит выбор на запись справочника по пришедшим данным.

        Используется распознаванием, «Открыть в форме» и загрузкой из базы:
        ищет по id, затем по ИНН, затем по наименованию. Не находит — держит
        данные «из документа» отдельной строкой списка.
        """
        record = dict(record or {})
        found = find_customer(self._customer_records, record)
        if found is not None:
            self._pending_customer = None
            if self._has_pending_item():
                # Строка «(из документа)» от прошлого выбора больше не нужна:
                # перечитываем список, иначе в нём останется чужой заказчик.
                self.load_customers(preferred_id=found.get("id"))
            else:
                self._select_index_by_id(found.get("id"))
        else:
            self._pending_customer = record if record else None
            self.load_customers(preferred_id=self.current_customer_id())
            last = self.customer_combo.count() - 1
            if self._pending_customer is not None and last >= 0 and \
                    self.customer_combo.itemData(last) is None:
                blocked = self.customer_combo.blockSignals(True)
                try:
                    self.customer_combo.setCurrentIndex(last)
                finally:
                    self.customer_combo.blockSignals(blocked)
        self.customer_selected.emit(self.current_customer_record())

    def clear_customer(self) -> None:
        """Сбрасывает выбор заказчика (очистка формы)."""
        self._pending_customer = None
        self.load_customers()
        self.customer_selected.emit(self.current_customer_record())

    def _on_customer_combo_changed(self, _index: int = 0) -> None:
        """Оператор выбрал другого заказчика."""
        logger.info(
            "Договор: выбран заказчик %r",
            customer_title(self.current_customer_record()),
        )
        self.customer_selected.emit(self.current_customer_record())

    def _on_customer_details_clicked(self) -> None:
        """Кнопка «Реквизиты…»: окно откроет карточку выбранного заказчика."""
        self.customer_details_requested.emit(self.current_customer_record())

    # ─────────────────────────────────────────────────────────
    # Номер договора
    # ─────────────────────────────────────────────────────────

    def _on_new_number_clicked(self) -> None:
        """Кнопка «Новый»: сформировать другой номер договора."""
        self._generate_contract_number()
        logger.info("Договор: сформирован новый номер по кнопке «Новый»")

    # ─────────────────────────────────────────────────────────
    # Предоплата: режим (сумма или процент)
    # ─────────────────────────────────────────────────────────

    def _on_prepayment_mode_changed(self, _index: int = 0) -> None:
        """Переключатель «Сумма / Процент»: показываем одно поле из двух."""
        mode = str(self.prepayment_mode.currentData() or "amount")
        self._apply_prepayment_mode(mode)

    def _apply_prepayment_mode(self, mode: str) -> None:
        """Показывает поле выбранного режима; второе остаётся пересчитанным."""
        show_percent = mode == "percent"
        self.prepayment_amount.setVisible(not show_percent)
        self.prepayment_percent.setVisible(show_percent)
        index = self.prepayment_mode.findData(mode)
        if index >= 0 and self.prepayment_mode.currentIndex() != index:
            blocked = self.prepayment_mode.blockSignals(True)
            try:
                self.prepayment_mode.setCurrentIndex(index)
            finally:
                self.prepayment_mode.blockSignals(blocked)

    def _prepayment_mode_from_data(self, data: Dict[str, Any]) -> str:
        """
        Какой режим предоплаты показать по данным.

        Приоритет — сохранённый режим (`prepayment_mode` в снимке формы или
        черновике): оператор, вводивший сумму, должен снова увидеть сумму, а
        не пересчитанный процент. У старых записей ключа нет — тогда режим
        угадывается по тому, что задано.
        """
        saved = str(data.get("prepayment_mode") or "").strip()
        if saved in ("amount", "percent"):
            return saved
        try:
            percent = float(data.get("prepayment_percent") or 0)
        except (TypeError, ValueError):
            percent = 0.0
        return "percent" if percent > 0 else "amount"

    def eventFilter(self, obj, event):
        """
        Клавиатура и колесо мыши на таблицах точек.

        Колесо над таблицей, у которой нет своей прокрутки (все строки видны),
        листает СТРАНИЦУ: иначе событие «съедала» таблица, и вкладка стояла
        на месте.

        Delete в таблице удаляет выбранную строку. Кнопка удаления на панели
        осталась, но привычное действие — клавиша. Ограничения, чтобы не
        удалить лишнее:
          * только Delete (НЕ Backspace: им чистят текст в ячейке);
          * только когда таблица не в режиме редактирования ячейки —
            иначе клавиша должна работать по тексту, а не по строке;
          * только при выбранной строке (иначе — то же предупреждение,
            что и у кнопки).
        """
        if event.type() == QEvent.Wheel and obj in (
            self.loadings_table, self.unloadings_table
        ):
            bar = obj.verticalScrollBar()
            if bar is None or bar.maximum() <= bar.minimum():
                scroll = getattr(self, "_scroll_area", None)
                if scroll is not None:
                    QApplication.sendEvent(scroll.viewport(), event)
                    return True
            return super().eventFilter(obj, event)

        if event.type() == QEvent.KeyPress and event.key() == Qt.Key_Delete:
            if self._points_table_is_editing(obj):
                return super().eventFilter(obj, event)
            if obj is self.loadings_table:
                self._on_remove_loading()
                return True
            if obj is self.unloadings_table:
                self._on_remove_unloading()
                return True
        return super().eventFilter(obj, event)

    @staticmethod
    def _points_table_is_editing(table) -> bool:
        """
        Открыт ли в таблице редактор ячейки.

        Отдельный метод, а не проверка на месте: в тестах его можно подменить
        (Python-уровень), не трогая C++ метод `QAbstractItemView.state` —
        подмена последнего роняет процесс нативным падением (проверено).
        """
        editor = getattr(QAbstractItemView, "EditingState", None)
        if editor is None:
            return False
        return table.state() == editor

    # ─────────────────────────────────────────────────────────
    # Подтягивание наименования салона из справочника
    # ─────────────────────────────────────────────────────────

    def _lookup_salon_name(self) -> None:
        """
        Ищет салон по адресу и подставляет наименование в соседнюю колонку.

        Правила (ШАГ FIX-2.5):
          * ищем только когда адрес заполнен, а наименование ПУСТОЕ —
            ручной ввод и уже подставленное значение не затираются;
          * ничего не нашли — оставляем пустое наименование, адрес не трогаем.
        """
        cell = self._salon_cell
        self._salon_cell = None
        if cell is None:
            return

        table, row = cell
        if row < 0 or row >= table.rowCount():
            return

        address = self._get_cell(table, row, COL_ADDRESS).strip()
        name = self._get_cell(table, row, COL_NAME).strip()
        if not address or name:
            return

        salon_name = self._find_salon_name(table, address)
        if not salon_name:
            return

        # Сигналы блокируем: подстановка не должна запускать новый поиск
        # и рассылать сигналы соседним вкладкам.
        table.blockSignals(True)
        table.setItem(row, COL_NAME, QTableWidgetItem(salon_name))
        table.blockSignals(False)

        # Список точек у соседней вкладки изменился (в нём есть наименование).
        self._emit_points_changed(table)
        logger.info(f"Салон подтянут из справочника: строка {row}")

    def _find_salon_name(self, table: QTableWidget, address: str) -> str:
        """
        Первое наименование салона из справочника по адресу.

        Справочник ищет подстроку: сначала пробуем адрес целиком, затем —
        его начало (первые два поля). Ошибки чтения базы не поднимаются
        наверх: без справочника вкладка должна работать как раньше.
        """
        point_type = "loading" if table is self.loadings_table else "unloading"

        for query in self._salon_queries(address):
            try:
                records = get_addresses(point_type, search=query, limit=SALON_SEARCH_LIMIT)
            except Exception as e:  # noqa: BLE001 — справочник может быть недоступен
                logger.error(
                    f"Поиск салона в справочнике не удался ({type(e).__name__})"
                )
                return ""

            for record in records:
                salon_name = str(record.get("salon_name") or "").strip()
                if salon_name:
                    return salon_name

        return ""

    @staticmethod
    def _salon_queries(address: str) -> List[str]:
        """Запросы к справочнику: адрес целиком, затем его начало."""
        queries = [address]
        parts = [part.strip() for part in address.split(",") if part.strip()]
        if len(parts) > SALON_FALLBACK_PARTS:
            queries.append(", ".join(parts[:SALON_FALLBACK_PARTS]))
        return queries

    def _emit_points_changed(self, table: QTableWidget) -> None:
        """Сигнал «точки изменились» — тот же, что при правке ячейки."""
        if table is self.loadings_table:
            self.loadings_changed.emit()
        else:
            self.unloadings_changed.emit()

    # ─────────────────────────────────────────────────────────
    # Публичные методы для получения актуальных списков
    # ─────────────────────────────────────────────────────────

    def get_loadings(self) -> List[Dict[str, Any]]:
        """Возвращает список погрузок (только заполненные адреса)."""
        return self._read_table(self.loadings_table)

    def get_unloadings(self) -> List[Dict[str, Any]]:
        """Возвращает список выгрузок (только заполненные адреса)."""
        return self._read_table(self.unloadings_table)

    # ─────────────────────────────────────────────────────────
    # Форма и ставка НДС → пересчёт стоимости
    # ─────────────────────────────────────────────────────────

    def current_vat_rate(self) -> str:
        """Ставка НДС из списка: «22%», «10%», «5%», «7%», «0%», «Без НДС»."""
        return self.vat_rate.currentText()

    def current_vat_rate_number(self) -> float:
        """Ставка НДС числом: «22%» → 22.0, «Без НДС» и «0%» → 0.0."""
        return vat_rate_number(self.current_vat_rate())

    def current_entity_type(self) -> str:
        """Форма перевозчика: «ООО» или «ИП»."""
        return self.entity_type.currentText()

    def computed_carrier_type(self) -> str:
        """
        Вид перевозчика — из формы и ставки (его читает генератор).

        Отдельным методом, а не строкой в get_data(): то же значение нужно
        и при загрузке записи, и в тестах стыка «вкладка → бланк».
        """
        return compute_carrier_type(
            self.current_entity_type(), self.current_vat_rate()
        )

    def _on_vat_rate_changed(self, index: int) -> None:
        """Смена ставки НДС: суммы пересчитываются, в лог — только ставка."""
        self._calculate_price()
        logger.info(f"Ставка НДС: {self.current_vat_rate()}")

    def _on_entity_type_changed(self, _text: str = "") -> None:
        """Смена формы: зеркала, ещё не переопределённые оператором, следуют."""
        self._sync_linked_defaults()

    # ─────────────────────────────────────────────────────────
    # Зеркало с китайской стороной (зона «Стоимость услуг»)
    # ─────────────────────────────────────────────────────────

    def _linked_source_defaults(self) -> Tuple[str, str, float]:
        """(форма, ставка НДС, сумма) договора слева — образец для зеркала."""
        return (
            self.current_entity_type(),
            self.current_vat_rate(),
            float(self.price_input.value() or 0.0),
        )

    def _sync_linked_defaults(self) -> None:
        """
        Передаёт значения договора слева в карточки зеркала.

        Карточка обновляет только поля, которые оператор в ней не менял
        («как слева»), — своя сумма зеркала не затирается.
        """
        panel = getattr(self, "linked_panel", None)
        if panel is None:
            return
        entity, rate, amount = self._linked_source_defaults()
        panel.set_source_defaults(entity, rate, amount)

    def set_linked_target_titles(self, titles) -> None:
        """
        Задаёт доступные типы-цели зеркала: [(ключ типа, подпись)].

        Вызывается главным окном (`_linked_target_titles`): вкладка сама не
        знает ни менеджера окон, ни названий клиентских типов.
        """
        panel = getattr(self, "linked_panel", None)
        if panel is not None:
            panel.set_target_titles(titles or ())

    def linked_choices(self) -> List[LinkedContractChoice]:
        """Выбранные зеркала в порядке карточек (пусто — только договор)."""
        panel = getattr(self, "linked_panel", None)
        return panel.choices() if panel is not None else []

    def linked_validation_problem(self) -> str:
        """Почему зеркала ещё нельзя создавать ("" — всё готово)."""
        panel = getattr(self, "linked_panel", None)
        return panel.validation_problem() if panel is not None else ""

    def focus_linked_problem(self) -> bool:
        """Фокус в первое проблемное поле зеркала (оператору видно, что не так)."""
        panel = getattr(self, "linked_panel", None)
        return panel.focus_problem() if panel is not None else False

    def apply_entity_type(self, entity_type: Any) -> bool:
        """
        Форма перевозчика из справочника — в поле «Форма».

        Нужна при загрузке перевозчика из базы: по форме выбирается бланк
        (ООО или ИП). Ставка НДС не трогается — в справочнике её нет, а
        угадывать её по виду стороны нельзя: ООО бывает и на ОСН, и на УСН.

        :return: True, если форма установлена.
        """
        normalized = normalize_entity_type(entity_type)
        if not normalized:
            logger.debug("Форма стороны из справочника не распознана — пропущена")
            return False

        self.entity_type.setCurrentText(normalized)
        logger.info(f"Форма перевозчика из справочника: {normalized}")
        return True

    def _apply_party_and_rate(self, data: Dict[str, Any]) -> None:
        """
        Форма и ставка НДС из данных (распознавание, база, старые записи).

        Сначала берутся явные поля `entity_type` и `vat_rate`. Если их нет,
        вид восстанавливается из `carrier_type` — так он хранился до этого
        шага: «ООО (с НДС)» → ООО и 22 %, «ИП без НДС» → ИП и «Без НДС».
        Ничего не пришло — поля не трогаются: распознавание без блока
        стоимости не должно сбрасывать выбор оператора.
        """
        entity_type = normalize_entity_type(data.get("entity_type"))
        vat_rate = normalize_vat_rate(data.get("vat_rate"))

        if not entity_type or not vat_rate:
            legacy_entity, legacy_rate = split_carrier_type(data.get("carrier_type"))
            entity_type = entity_type or legacy_entity
            vat_rate = vat_rate or legacy_rate

        if entity_type:
            self.entity_type.setCurrentText(entity_type)
        if vat_rate:
            self.vat_rate.setCurrentText(vat_rate)

    # ─────────────────────────────────────────────────────────
    # Кнопки +/- таблиц
    # ─────────────────────────────────────────────────────────

    def _on_add_loading(self) -> None:
        if self.loadings_table.rowCount() >= MAX_POINTS:
            QMessageBox.warning(self, "Ограничение", f"Максимум {MAX_POINTS} мест погрузки.")
            return
        row = self.loadings_table.rowCount()
        self.loadings_table.insertRow(row)
        self._init_loading_row(row)
        self._refresh_auto_fields()
        self.loadings_changed.emit()

    def _on_remove_loading(self) -> None:
        """
        Удаляет выбранную строку погрузки.

        Удалить можно и последнюю строку: пустая таблица — норма, о пустом
        разделе скажет валидатор при создании договора (ШАГ FIX-5).
        """
        row = self.loadings_table.currentRow()
        if row < 0:
            QMessageBox.warning(self, "Удаление", "Выберите строку для удаления.")
            return
        self.loadings_table.removeRow(row)
        self._refresh_auto_fields()
        self.loadings_changed.emit()

    def _on_add_unloading(self) -> None:
        if self.unloadings_table.rowCount() >= MAX_POINTS:
            QMessageBox.warning(self, "Ограничение", f"Максимум {MAX_POINTS} мест выгрузки.")
            return
        row = self.unloadings_table.rowCount()
        self.unloadings_table.insertRow(row)
        self._init_unloading_row(row)
        self._refresh_auto_fields()
        self.unloadings_changed.emit()

    def _on_remove_unloading(self) -> None:
        """
        Удаляет выбранную строку выгрузки.

        Последнюю строку удалить тоже можно (см. _on_remove_loading):
        пустая таблица — норма, за пустой раздел отвечает валидатор.
        """
        row = self.unloadings_table.currentRow()
        if row < 0:
            QMessageBox.warning(self, "Удаление", "Выберите строку для удаления.")
            return
        self.unloadings_table.removeRow(row)
        self._refresh_auto_fields()
        self.unloadings_changed.emit()

    # ─────────────────────────────────────────────────────────
    # Справочник адресов
    # ─────────────────────────────────────────────────────────

    def _on_open_loading_book(self) -> None:
        """
        Кнопка «Из справочника» у мест погрузки.

        Отдельный слот, а не lambda с аргументом: lambda в connect,
        захватывающая вкладку, создаёт цикл ссылок Python ↔ Qt и роняет
        процесс при выходе (грабли 2B.7).
        """
        self._on_open_book("loading")

    def _on_open_unloading_book(self) -> None:
        """Кнопка «Из справочника» у мест выгрузки (см. _on_open_loading_book)."""
        self._on_open_book("unloading")

    def _on_open_book(self, point_type: str) -> None:
        """
        Выбор точки из справочника: в строку идут И наименование, И адрес.

        У справочника выгрузки это справочник салонов (ШАГ FIX-2.2), поэтому
        вместе с адресом берётся наименование юр. лица — ровно то, что
        печатается в заголовке блока выгрузки.
        """
        dialog = AddressBookDialog(point_type, parent=self)
        if dialog.exec_():
            selected = dialog.selected_address
            if not selected:
                return

            table = self.loadings_table if point_type == "loading" else self.unloadings_table

            row = table.currentRow()

            def _row_is_empty(r: int) -> bool:
                addr = table.item(r, COL_ADDRESS)
                return not addr or not addr.text().strip()

            if row < 0 or not _row_is_empty(row):
                found = False
                for r in range(table.rowCount()):
                    if _row_is_empty(r):
                        row = r
                        found = True
                        break
                if not found:
                    if table.rowCount() >= MAX_POINTS:
                        QMessageBox.warning(self, "Ограничение", f"Максимум {MAX_POINTS} мест.")
                        return
                    row = table.rowCount()
                    table.insertRow(row)
                    if point_type == "loading":
                        self._init_loading_row(row)
                    else:
                        self._init_unloading_row(row)

            # ── Блокируем сигналы, чтобы не было лишних emit-ов и поиска ──
            table.blockSignals(True)
            table.setItem(row, COL_NAME, QTableWidgetItem(selected.get("salon_name", "")))
            # Ссылка на запись справочника едет вместе с адресом: её читает
            # строка машины, когда зеркало переносит точку в цель.
            self._set_address_cell(
                table, row, selected.get("address", ""), selected.get("id")
            )
            table.setItem(row, COL_DATE, QTableWidgetItem(selected.get("date", "")))
            table.setItem(row, COL_TIME, QTableWidgetItem(selected.get("time_window", "")))
            table.blockSignals(False)

            table.selectRow(row)

            # ── Один явный emit ──
            self._refresh_auto_fields()
            self._emit_points_changed(table)

            logger.info(f"Адрес из справочника вставлен в строку {row} ({point_type})")

    # ─────────────────────────────────────────────────────────
    # Чтение таблиц
    # ─────────────────────────────────────────────────────────

    def _read_table(self, table: QTableWidget) -> List[Dict[str, Any]]:
        """
        Строки таблицы точками маршрута.

        Наименование салона уходит ключом `name` (как его ждёт генератор);
        строка без адреса точкой не считается — она пустая. У точки,
        выбранной из справочника, есть ключ `address_id` — ссылка на запись
        справочника адресов. Ключа нет, если ссылки нет: старые вызовы и
        точки, введённые руками, получают ровно тот же словарь, что раньше.
        """
        result = []
        for row in range(table.rowCount()):
            name = self._get_cell(table, row, COL_NAME)
            address = self._get_cell(table, row, COL_ADDRESS)
            date_str = self._get_cell(table, row, COL_DATE)
            time_str = self._get_cell(table, row, COL_TIME)
            if address.strip():
                point: Dict[str, Any] = {
                    "name": name.strip(),
                    "address": address.strip(),
                    "date": date_str.strip(),
                    "time_window": time_str.strip(),
                }
                record_id = self._get_address_link(table, row)
                if record_id not in (None, ""):
                    point["address_id"] = record_id
                result.append(point)
        return result

    @staticmethod
    def _get_address_link(table: QTableWidget, row: int) -> Any:
        """Ссылка на запись справочника у ячейки адреса (None — ссылки нет)."""
        item = table.item(row, COL_ADDRESS)
        if item is None:
            return None
        return item.data(Qt.UserRole)

    @staticmethod
    def _get_cell(table: QTableWidget, row: int, col: int) -> str:
        item = table.item(row, col)
        return item.text() if item else ""

    # ─────────────────────────────────────────────────────────
    # Заполнение таблиц
    # ─────────────────────────────────────────────────────────

    def _fill_table(self, table: QTableWidget, items: List[Dict[str, Any]],
                    init_func) -> None:
        table.blockSignals(True)
        table.setRowCount(0)
        if not items:
            items = [{"name": "", "address": "", "date": "", "time_window": ""}]
        for item in items:
            row = table.rowCount()
            table.insertRow(row)
            init_func(
                row,
                item.get("address", ""),
                item.get("date", ""),
                item.get("time_window", ""),
                self._point_name(item),
                item.get("address_id"),
            )
        table.blockSignals(False)

    @staticmethod
    def _point_name(item: Dict[str, Any]) -> str:
        """
        Наименование салона из данных точки.

        Ключ `name` — свой для вкладки; `salon_name` принимается как
        запасной (так поле называется в справочнике салонов и в ответе
        распознавания клиентского типа).
        """
        name = item.get("name") or item.get("salon_name") or ""
        return str(name).strip()

    # ─────────────────────────────────────────────────────────
    # Автогенерация номера
    # ─────────────────────────────────────────────────────────

    def _generate_contract_number(self) -> None:
        import random
        from datetime import datetime
        current_date = datetime.now()
        suffix = random.randint(10, 99)
        number = f"{current_date.strftime('%d%m%Y')}-{suffix}"
        self.number.setText(number)
        logger.info(f"Сгенерирован номер договора: {number}")

    # ─────────────────────────────────────────────────────────
    # Авторасчёт стоимости
    # ─────────────────────────────────────────────────────────

    def _calculate_price(self) -> None:
        """
        Пересчитывает базу без НДС и налог от введённой стоимости.

        «Стоимость» — это ИТОГ договора (сумма, которую видит заказчик):
        оператор вводит одну сумму, а вкладка вынимает из неё НДС («НДС в том
        числе»). Раньше было наоборот: вводилась база, налог считался сверху
        и прибавлялся, из-за чего сумма в договоре была больше введённой.

        «Без НДС» и «0%» дают нулевой налог: в первом случае перевозчик не
        плательщик, во втором ставка есть, а налог нулевой.
        """
        try:
            price_with_vat = float(self.price_input.value())
        except (ValueError, TypeError):
            price_with_vat = 0.0

        vat = compute_vat(price_with_vat, self.current_vat_rate())

        self.vat_amount.setText(f"{vat['sum_nds']:.2f} ₽")
        self.price_without_vat.setText(f"{vat['sum_wo_nds']:.2f} ₽")

        self._sync_prepayment_percent_from_amount()
        # Зеркала, ещё не переопределённые оператором, получают новую
        # стоимость слева (свои суммы в карточках не трогаются).
        self._sync_linked_defaults()

    # ─────────────────────────────────────────────────────────
    # Предоплата: двусторонний ввод (сумма ↔ процент)
    # ─────────────────────────────────────────────────────────

    def _current_total_with_vat(self) -> float:
        """
        Текущий итог с НДС — база для процента предоплаты.

        Это ровно та сумма, которую оператор ввёл в поле «Стоимость» и
        которая печатается в договоре как итог. Значение читается из самого
        поля (а не из подписи «Стоимость без НДС»), чтобы процент считался
        от того же числа, что уходит в договор.
        """
        try:
            return round(float(self.price_input.value() or 0), 2)
        except (ValueError, TypeError):
            return 0.0

    def _sync_prepayment_percent_from_amount(self) -> None:
        """
        Обновляет ПРОЦЕНТ по текущей сумме предоплаты и итогу договора.

        Вызывается после изменения стоимости: сумму предоплаты оператор
        ввёл руками, поэтому она не трогается — пересчитывается только
        процент.
        """
        if self._prepayment_syncing:
            return

        total = self._current_total_with_vat()
        prepay = float(self.prepayment_amount.value() or 0)

        if total > 0 and prepay > 0:
            percent = round(prepay / total * 100, 2)
        else:
            # Стоимости ещё нет или предоплаты нет — процент нулевой.
            percent = 0.0

        self._prepayment_syncing = True
        try:
            self.prepayment_percent.setValue(percent)
            self._prepayment_percent = percent
        finally:
            self._prepayment_syncing = False

    def _on_prepayment_changed(self) -> None:
        """Оператор изменил СУММУ предоплаты — пересчитать процент."""
        if self._prepayment_syncing:
            return

        self._prepayment_syncing = True
        try:
            total = self._current_total_with_vat()
            prepay = float(self.prepayment_amount.value() or 0)
            if total > 0 and prepay > 0:
                percent = round(prepay / total * 100, 2)
                self.prepayment_percent.setValue(percent)
                self._prepayment_percent = percent
            else:
                self.prepayment_percent.setValue(0)
                self._prepayment_percent = 0.0
        finally:
            self._prepayment_syncing = False

    def _on_prepayment_percent_changed(self) -> None:
        """Оператор изменил ПРОЦЕНТ — пересчитать сумму предоплаты."""
        if self._prepayment_syncing:
            return

        self._prepayment_syncing = True
        try:
            total = self._current_total_with_vat()
            percent = float(self.prepayment_percent.value() or 0)
            if total > 0 and percent > 0:
                amount = round(total * percent / 100, 2)
                self.prepayment_amount.setValue(amount)
                self._prepayment_percent = percent
            else:
                self.prepayment_amount.setValue(0)
                self._prepayment_percent = 0.0
        finally:
            self._prepayment_syncing = False

    def _apply_prepayment(self, data: Dict[str, Any]) -> None:
        """
        Восстанавливает поля предоплаты из данных (распознавание, база).

        Пара «сумма + процент» берётся из данных как есть: сохранённый
        процент приоритетнее пересчитанного, иначе при загрузке из базы он
        «поехал» бы от округления суммы. Если пришла только одна величина —
        вторая считается от неё. Если нет ни одной — поля не трогаются:
        распознавание без блока стоимости не должно стирать введённое.

        Оба поля заполняются под флагом синхронизации, и расчёт делается
        ОДИН раз после него: иначе каждый `setValue` тянул бы за собой слот
        второго поля.
        """
        if "prepayment_amount" not in data and "prepayment_percent" not in data:
            return

        amount = self._prepayment_number(data.get("prepayment_amount"), 100000000)
        percent = self._prepayment_number(data.get("prepayment_percent"), 100)
        if amount is None and percent is None:
            return

        self._prepayment_syncing = True
        try:
            if amount is not None:
                self.prepayment_amount.setValue(amount)
            if percent is not None:
                self.prepayment_percent.setValue(percent)
        finally:
            self._prepayment_syncing = False

        if amount is not None and percent is None:
            # Процента в данных нет — считаем его по сумме.
            self._on_prepayment_changed()
            self._apply_prepayment_mode("amount")
        elif percent is not None and amount is None:
            # Суммы в данных нет — считаем её по проценту.
            self._on_prepayment_percent_changed()
            self._apply_prepayment_mode("percent")
        else:
            # Обе величины пришли из данных: сохранённый процент
            # приоритетнее пересчитанного.
            self._prepayment_percent = percent
            self._apply_prepayment_mode(
                self._prepayment_mode_from_data(data)
            )

    @staticmethod
    def _prepayment_number(value: Any, limit: float) -> Optional[float]:
        """
        Число из значения поля предоплаты; None — если это не число.

        Значения вне допустимых границ тоже дают None: подставлять
        «предоплату» из мусора нельзя, поле останется как есть.
        """
        if value is None or value == "":
            return None
        try:
            number = float(value)
        except (ValueError, TypeError):
            return None
        if 0 <= number <= limit:
            return number
        return None

    # ─────────────────────────────────────────────────────────
    # Сбор данных
    # ─────────────────────────────────────────────────────────

    def get_data(self) -> Dict[str, Any]:
        """
        Условия договора одним словарём.

        Форма и ставка НДС уходят как есть (`entity_type`, `vat_rate`), а
        `carrier_type` ВЫЧИСЛЯЕТСЯ из них: по нему генератор выбирает бланк
        (ООО → shablon_ooo.docx, ИП с НДС → shablon_ip_with_vat.docx,
        ИП без НДС → shablon_ip_without_vat.docx).

        «Стоимость» — ИТОГ договора, поэтому `price_with_vat` — это ровно
        введённое число, а `price_without_vat` и `vat_amount` посчитаны из
        него тем же правилом, что и в генераторе («НДС в том числе»).
        `price_input` остаётся для распознавания и ручного ввода: под этим
        именем сумма приходит из модели.
        """
        vat_rate_text = self.current_vat_rate()
        vat_rate_num = self.current_vat_rate_number()

        try:
            payment_days = int(self.payment_days.text().strip() or 0)
        except (ValueError, TypeError):
            payment_days = 0

        try:
            price_with_vat = round(float(self.price_input.value() or 0), 2)
        except (ValueError, TypeError):
            price_with_vat = 0.0

        # Суммы — общим блоком ядра: то же правило, что у аренды и
        # клиентских типов (ETRN-57). Ноль в поле итога — значение: для
        # формы суммы 0.00 печатаются, а не «нет данных».
        price = build_price_block(
            total=price_with_vat,
            vat_rate=vat_rate_text,
            vat_rate_num=vat_rate_num,
            zero_is_value=True,
        )

        loadings = self._read_table(self.loadings_table)
        unloadings = self._read_table(self.unloadings_table)

        # Маршрут — ровно то, что видит оператор: поле заполняется по точкам
        # автоматически (`_refresh_route`), а если его очистили руками —
        # остаётся пустым, и валидатор скажет об этом. Подставлять в обход
        # поля собранный текст нельзя: оператор такого текста не видел.
        route_text = self.route.text().strip()

        loading_address = loadings[0]["address"] if loadings else ""
        loading_date = loadings[0]["date"] if loadings else ""
        loading_time_window = loadings[0]["time_window"] if loadings else ""

        unloading_address_1 = unloadings[0]["address"] if len(unloadings) > 0 else ""
        unloading_address_2 = unloadings[1]["address"] if len(unloadings) > 1 else ""
        unloading_date = unloadings[-1]["date"] if unloadings else ""
        unloading_time_window = unloadings[-1]["time_window"] if unloadings else ""

        loading_plan_date_iso = self.loading_plan_date.date().toString("yyyy-MM-dd")
        loading_plan_time_from_str = self.loading_plan_time_from.time().toString("HH:mm")
        loading_plan_time_to_str = self.loading_plan_time_to.time().toString("HH:mm")
        unloading_plan_date_iso = self.unloading_plan_date.date().toString("yyyy-MM-dd")

        try:
            prepay_amount = float(self.prepayment_amount.value() or 0)
        except (ValueError, TypeError):
            prepay_amount = 0.0

        return {
            "number": self.number.text().strip(),
            "date": self.date.date().toString("yyyy-MM-dd"),
            "route": route_text,
            "loadings": loadings,
            "unloadings": unloadings,
            "loading_address": loading_address,
            "loading_date": loading_date,
            "loading_time_window": loading_time_window,
            "unloading_address_1": unloading_address_1,
            "unloading_address_2": unloading_address_2,
            "unloading_date": unloading_date,
            "unloading_time_window": unloading_time_window,
            "entity_type": self.current_entity_type(),
            "carrier_type": self.computed_carrier_type(),
            "vat_rate": price["vat_rate"],
            "vat_rate_num": price["vat_rate_num"],
            "price_input": self.price_input.value(),
            "price_with_vat": price["price_with_vat"],
            "price_without_vat": price["price_without_vat"],
            "vat_amount": price["vat_amount"],
            "payment_days": payment_days,
            "prepayment_amount": prepay_amount,
            "prepayment_percent": getattr(self, "_prepayment_percent", 0.0),
            # Чем предоплата задана: суммой или процентом. Без этого ключа
            # после «Открыть в форме» оператор видел поле процента (он всегда
            # пересчитан и > 0), хотя вводил сумму.
            "prepayment_mode": str(
                self.prepayment_mode.currentData() or "amount"
            ),
            "special_conditions": self.special_conditions.toPlainText().strip(),
            "loading_plan_date": loading_plan_date_iso,
            "loading_plan_time_from": loading_plan_time_from_str,
            "loading_plan_time_to": loading_plan_time_to_str,
            "loading_plan_time_full": f"с {loading_plan_time_from_str} по {loading_plan_time_to_str}",
            "unloading_plan_date": unloading_plan_date_iso,
            # Признаки «поле заполнено автоматически»: по ним восстановленный
            # из журнала/черновика договор продолжает следовать за точками,
            # как обещает подсказка. В колонки базы эти ключи не попадают
            # (save_contract пишет только свои поля), живут в снимке формы.
            "route_auto": bool(getattr(self, "_route_auto", True)),
            "loading_plan_auto": bool(getattr(self, "_plan_loading_auto", True)),
            "unloading_plan_auto": bool(
                getattr(self, "_plan_unloading_auto", True)
            ),
        }

    # ─────────────────────────────────────────────────────────
    # Заполнение из распознанных данных
    # ─────────────────────────────────────────────────────────

    def fill_data(self, data: Dict[str, Any]) -> None:
        """
        Заполняет условия договора.

        Как и на других вкладках, обновляется только то, что реально пришло:
        при распознавании ответ бывает частичным, и пустые значения не должны
        сбрасывать введённые вручную номер, даты, стоимость и срок оплаты.
        """
        if not data:
            return

        if data.get("number"):
            self.number.setText(data["number"])

        if data.get("date"):
            self._set_date(self.date, data["date"])

        if data.get("route"):
            self.route.setText(data["route"])

        # ── Погрузки ──
        loadings = data.get("loadings")
        if not loadings and data.get("loading_address"):
            loadings = [{
                "name": self._point_name(data),
                "address": data.get("loading_address", ""),
                "date": data.get("loading_date", ""),
                "time_window": data.get("loading_time_window", ""),
            }]
        if loadings:
            self._fill_table(self.loadings_table, loadings, self._init_loading_row)

        # ── Выгрузки ──
        unloadings = data.get("unloadings")
        if not unloadings:
            legacy = []
            if data.get("unloading_address_1"):
                legacy.append({
                    "name": data.get("unloading_name_1", ""),
                    "address": data.get("unloading_address_1", ""),
                    "date": data.get("unloading_date", ""),
                    "time_window": data.get("unloading_time_window", ""),
                })
            if data.get("unloading_address_2"):
                legacy.append({
                    "name": data.get("unloading_name_2", ""),
                    "address": data.get("unloading_address_2", ""),
                    "date": data.get("unloading_date", ""),
                    "time_window": data.get("unloading_time_window", ""),
                })
            unloadings = legacy
        if unloadings:
            self._fill_table(self.unloadings_table, unloadings, self._init_unloading_row)

        # ── Форма и ставка НДС ──
        self._apply_party_and_rate(data)

        # ── Стоимость ──
        # Значения по умолчанию здесь не подставляются: иначе распознавание
        # без блока «contract» вернуло бы НДС и срок оплаты к 22% и 10 дням.
        # Порядок источников:
        #   1) `price_with_vat` — ИТОГ (так его отдаёт эта же вкладка и
        #      хранит база): он и есть та сумма, которую вводит оператор;
        #   2) `price_input` — сумма от распознавания или ручного ввода;
        #   3) только `price_without_vat` (записи, сохранённые до перехода на
        #      «НДС в том числе») — итог восстанавливается умножением базы на
        #      (1 + ставка/100), то есть ровно так, как он считался раньше.
        price_total = data.get("price_with_vat")
        if price_total in (None, ""):
            price_total = data.get("price_input")
        if price_total in (None, ""):
            price_base = data.get("price_without_vat")
            if price_base not in (None, ""):
                try:
                    price_total = total_from_base(
                        float(price_base), self.current_vat_rate()
                    )
                except (ValueError, TypeError):
                    price_total = None
                    logger.warning("Стоимость без НДС в данных не число — поле не тронуто")
        if price_total not in (None, ""):
            try:
                self.price_input.setValue(float(price_total))
            except (ValueError, TypeError):
                logger.warning("Стоимость в данных не число — поле не тронуто")

        payment_days = data.get("payment_days", "")
        if payment_days:
            self.payment_days.setText(str(payment_days))

        # ── Предоплата ──
        # Поля восстанавливаются парой: если в данных есть и сумма, и процент,
        # берётся СОХРАНЁННЫЙ процент (иначе при загрузке из базы он «поехал»
        # бы от округления суммы). Если есть только сумма — процент
        # считается от неё, если только процент — по нему считается сумма.
        # Заполнение идёт ПОСЛЕДНИМ, после _calculate_price() ниже: иначе
        # пересчёт стоимости переписал бы восстановленный процент.
        prepayment_from_data = data

        if data.get("special_conditions"):
            self.special_conditions.setPlainText(data["special_conditions"])

        # ── Плановые даты ──
        # Пришедшие в данных даты — это выбор оператора или снимок формы,
        # поэтому автозаполнение от точек их больше не трогает. Нет даты в
        # данных — поле остаётся «автоматическим» и берётся из точек.
        plan_loading_date = data.get("loading_plan_date", "")
        self._plan_syncing = True
        try:
            if plan_loading_date:
                self._set_date(self.loading_plan_date, plan_loading_date)
            elif loadings:
                first_loading_date = loadings[0].get("date", "")
                if first_loading_date:
                    self._set_date(self.loading_plan_date, first_loading_date)
        finally:
            self._plan_syncing = False

        plan_time_from = data.get("loading_plan_time_from", "")
        plan_time_to = data.get("loading_plan_time_to", "")

        if plan_time_from and plan_time_to:
            try:
                self.loading_plan_time_from.setTime(QTime.fromString(plan_time_from, "HH:mm"))
                self.loading_plan_time_to.setTime(QTime.fromString(plan_time_to, "HH:mm"))
            except Exception:
                pass
        elif loadings:
            tw = loadings[0].get("time_window", "") or ""
            m = re.search(r"(\d{1,2}:\d{2})\s*[-–—]\s*(\d{1,2}:\d{2})", tw)
            if m:
                self.loading_plan_time_from.setTime(QTime.fromString(m.group(1), "HH:mm"))
                self.loading_plan_time_to.setTime(QTime.fromString(m.group(2), "HH:mm"))

        plan_unloading_date = data.get("unloading_plan_date", "")
        self._plan_syncing = True
        try:
            if plan_unloading_date:
                self._set_date(self.unloading_plan_date, plan_unloading_date)
            elif unloadings:
                last_unloading_date = unloadings[-1].get("date", "")
                if last_unloading_date:
                    self._set_date(self.unloading_plan_date, last_unloading_date)
        finally:
            self._plan_syncing = False

        self._calculate_price()

        # Предоплата — последней: _calculate_price() обновляет процент по
        # сумме, а из данных процент мог прийти своим (см. выше).
        self._apply_prepayment(prepayment_from_data)

        # Маршрут из данных — это ручное значение: автозаполнение от точек
        # его не перетирает. Пустой маршрут в данных — наоборот, собираем
        # по точкам (поля могли прийти отдельно, без маршрута). Если данные
        # принесли признак «поле было автоматическим» (снимок формы журнала
        # или черновик) — уважаем его, иначе маршрут «замирает» после
        # восстановления, хотя его собирала вкладка.
        data_route_auto = data.get("route_auto")
        if data_route_auto is None:
            self._route_auto = not bool(str(data.get("route") or "").strip())
        else:
            self._route_auto = bool(data_route_auto)

        data_loading_auto = data.get("loading_plan_auto")
        self._plan_loading_auto = (
            bool(data_loading_auto) if data_loading_auto is not None
            else not bool(plan_loading_date)
        )
        data_unloading_auto = data.get("unloading_plan_auto")
        self._plan_unloading_auto = (
            bool(data_unloading_auto) if data_unloading_auto is not None
            else not bool(plan_unloading_date)
        )

        # Точки заменены целиком — маршрут, даты и подсказки пересобираем.
        self._refresh_auto_fields()

        # Отправляем сигналы после заполнения
        self.loadings_changed.emit()
        self.unloadings_changed.emit()

        logger.info("Данные договора заполнены")

    # ─────────────────────────────────────────────────────────
    # Очистка
    # ─────────────────────────────────────────────────────────

    def clear(self) -> None:
        """
        Очищает вкладку для нового договора.

        Номер договора перегенерируется: «Очистить вкладку» начинает НОВЫЙ
        договор, а старый номер уже ушёл в журнал и в документ. Второй договор
        с тем же номером и датой журнал считает дублем (JOURNAL-1) и при
        чистке слил бы две настоящие записи в одну. Номер восстановленного
        договора приходит из данных (`fill_data`) и очисткой не меняется,
        потому что его там нет.
        """
        self._generate_contract_number()
        self.date.setDate(QDate.currentDate())
        self.route.clear()
        self._route_auto = True

        self.loadings_table.blockSignals(True)
        self.loadings_table.setRowCount(0)
        self.loadings_table.insertRow(0)
        self._init_loading_row(0)
        self.loadings_table.blockSignals(False)

        self.unloadings_table.blockSignals(True)
        self.unloadings_table.setRowCount(0)
        self.unloadings_table.insertRow(0)
        self._init_unloading_row(0)
        self.unloadings_table.blockSignals(False)

        # Плановые даты снова «автоматические»: пока точек нет — сегодня и
        # сегодня + 3, а с датами точек они обновятся сами.
        self._plan_syncing = True
        try:
            self.loading_plan_date.setDate(QDate.currentDate())
            self.unloading_plan_date.setDate(QDate.currentDate().addDays(3))
        finally:
            self._plan_syncing = False
        self._plan_loading_auto = True
        self._plan_unloading_auto = True
        self.loading_plan_time_from.setTime(QTime(8, 0))
        self.loading_plan_time_to.setTime(QTime(20, 0))

        self.entity_type.setCurrentText(DEFAULT_ENTITY_TYPE)
        self.vat_rate.setCurrentText(DEFAULT_VAT_RATE)

        # Зеркала относятся к этому же договору: «Очистить вкладку» начинает
        # новый договор — старые карточки зеркал убираем, чтобы они не ушли
        # в следующий документ.
        panel = getattr(self, "linked_panel", None)
        if panel is not None:
            panel.clear_rows()

        # Стоимость возвращается к ПУСТОМУ значению (0), а не к 400 000 ₽:
        # подстановка выглядела как ввод оператора (ШАГ FIX-6, часть C).
        self.price_input.setValue(0)
        self.payment_days.setText("10")
        # Предоплата: оба поля к нулю. Значения ставятся под флагом
        # синхронизации, чтобы setValue не тянул за собой встречный расчёт.
        self._prepayment_syncing = True
        try:
            self.prepayment_amount.setValue(0)
            self.prepayment_percent.setValue(0)
        finally:
            self._prepayment_syncing = False
        self._prepayment_percent = 0.0
        self.special_conditions.clear()

        self._calculate_price()
        self.recognition_panel.clear()
        self._apply_prepayment_mode("amount")
        self._refresh_auto_fields()

        # Отправляем сигналы после очистки
        self.loadings_changed.emit()
        self.unloadings_changed.emit()

        logger.debug("Поля договора очищены")

    # ─────────────────────────────────────────────────────────
    # Подсказка статус-бара
    # ─────────────────────────────────────────────────────────

    def status_hint(self) -> str:
        """
        Что осталось заполнить — вместо «Заполнено N из 28».

        Счётчик «N из M» считал служебные ключи (`carrier_type`,
        `price_input`, `unloading_address_2`), и по нему нельзя было понять,
        что именно мешает создать договор. Здесь — только ОШИБКИ общего
        валидатора (`core/validation/validator.py::_check_contract`): срок
        оплаты там предупреждение, поэтому в список не входит. Машины живут
        на другой вкладке, их добавляет окно (`LayoutMixin`), иначе подсказка
        обещала бы «Готово» при пустом списке ТС.
        """
        missing: List[str] = []
        if not self.number.text().strip():
            missing.append("номер")
        if not self.get_data().get("route"):
            missing.append("маршрут")
        if not self.get_loadings():
            missing.append("погрузка")
        if not self.get_unloadings():
            missing.append("выгрузка")
        try:
            price = float(self.price_input.value() or 0)
        except (ValueError, TypeError):
            price = 0.0
        if price <= 0:
            missing.append("стоимость")

        if not missing:
            return "Готово к созданию"
        return "Осталось: " + ", ".join(missing)
