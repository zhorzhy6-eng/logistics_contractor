#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Базовое окно для новых типов договоров (ЭТАП 2C).

Каркас:
  * шапка: название окна, селектор типа, кнопки «Отзеркалить из
    Экспедиторства» (у типов-целей, ШАГ FIX-4) и «Выход»;
  * body: SideNav слева + QTabWidget справа (по образцу MainWindow);
  * вкладки размечены в TAB_CONFIGS подкласса;
  * панель действий «Создать договор» / «Очистить вкладку» внизу каждой вкладки;
  * селектор эмитит switch_to_type_requested(str), main.py ловит и переключает.

Что НЕ делает:
  * не генерирует документы;
  * не вызывает GigaChat (распознавание — в окнах типов).

Зеркало данных (ШАГ FIX-4)
--------------------------
Оператор заполняет один рейс дважды: сначала в «Экспедиторстве» (договор
с перевозчиком), потом в окне клиентского типа (заявка генподрядчику).
Списки машин, точек маршрута, водитель и автовоз в этих документах
совпадают, поэтому в шапке окна-цели есть кнопка «Отзеркалить из
Экспедиторства»: она собирает данные источника, строит план переноса
(core/mirror.py) и раскладывает его по вкладкам.

Источник (MainWindow, «Экспедиторство») — НЕ подкласс BaseContractWindow,
поэтому он регистрируется здесь слабой ссылкой (register_source_window),
а цель находит его через find_expedition_window(). Ссылка слабая: окна
живут до выхода из приложения, и сильная ссылка не дала бы им закрыться.

Окна типов живут всё время приложения: закрытие крестиком — это hide()
(данные в форме не теряются), реальное закрытие — force_close(), его
вызывает WindowManager.close_all() при выходе.
"""

import logging
import os
import weakref
from typing import Any, Dict, List, Mapping, Optional, Tuple

from PyQt5.QtCore import QSize, pyqtSignal
from PyQt5.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
    QTabWidget, QVBoxLayout, QWidget,
)

from core.contracts.factory import GeneratorFactory
from core.contracts.picker_order import picker_title
from core.mirror import (
    SOURCE_TYPE, SUPPORTED_TARGETS, MirrorPlan, collect_conflicts,
    collect_source_for, is_empty, source_has_data, source_labels,
    supported_sources, text,
)
from core.prompts import get_prompt
from core.vat import normalize_entity_type, normalize_vat_rate
from ui import theme
from ui.controls.contract_type_selector import ContractTypeSelector
from ui.diagnostics_menu import DiagnosticsMenuMixin
from ui.icons import action_icon, tab_icon
from ui.layout_mixin import LayoutCustomizationMixin
from ui.navigation import SideNav
from ui.qt_shutdown import cancel_running_tasks, wait_for_thread_pools, wait_for_threads

logger = logging.getLogger("ui.windows.base_window")

#: Заголовок кнопки публичного источника (Экспедиторство) — для совместимости.
#: Остальные кнопки подписаны из карт источников (core.mirror.source_labels).
MIRROR_BUTTON_TITLE = "Отзеркалить из Экспедиторства"

#: Свойство кнопки зеркала: ключ типа окна-источника, из которого переносить.
MIRROR_SOURCE_PROPERTY = "mirror_source"

#: Заголовок окна-источника по умолчанию (MainWindow).
SOURCE_WINDOW_TITLE = "Генератор договоров перевозки"

#: Подписи полей плана для диалога конфликтов. Ключи — те же, что несёт
#: core/mirror.py; незнакомые поля печатаются своим ключом. Здесь же поля
#: СТРОКИ машины: построчный конфликт показывает пару «было / стало» именно
#: этой машины, и в диалоге нужны подписи, а не английские ключи.
MIRROR_FIELD_TITLES: Dict[str, str] = {
    "number": "Номер",
    "date": "Дата",
    "loading_date": "Дата погрузки",
    "loading_plan_date": "Плановая дата погрузки",
    "route": "Направление",
    "loading_address": "Адрес погрузки",
    "unloading_address": "Адрес выгрузки",
    "shipper_name": "Грузоотправитель",
    "loading_addresses": "Адреса погрузки",
    "consignees": "Грузополучатели",
    "vehicles": "Перевозимые ТС",
    "brand_model": "Марка/модель",
    "vin": "VIN",
    "loading_point": "Точка погрузки",
    "unloading_point": "Точка выгрузки",
    "mass": "Масса",
    "full_name": "ФИО водителя",
    "birth_date": "Дата рождения",
    "tractor_brand": "Марка тягача",
    "tractor_plate": "Госномер тягача",
    "tractor_type": "Тип ТС",
    "trailer_brand": "Марка полуприцепа",
    "trailer_plate": "Госномер полуприцепа",
}

# ─────────────────────────────────────────────────────────────
# Реестр окон-источников (Экспедиторство, аренда, …)
# ─────────────────────────────────────────────────────────────
#: Слабые ссылки на окна-источники. Список, а не одно значение:
#: в тестах окна создаются и закрываются пачками, и по закрытии ссылка
#: должна исчезнуть сама, без «уборки» из окна-цели.
_SOURCE_WINDOWS: List["weakref.ref"] = []


def _field_title(field: str) -> str:
    """Подпись поля плана по ключу (незнакомое печатается своим ключом)."""
    return MIRROR_FIELD_TITLES.get(str(field), str(field))


def _shorten(rendered: str, limit: int) -> str:
    """Строка для диалога: короче предела — как есть, длиннее — с многоточием."""
    if len(rendered) <= limit:
        return rendered
    return rendered[:limit - 1] + "…"


def register_source_window(window: Any) -> None:
    """
    Регистрирует окно-источник для зеркала данных.

    Вызывается MainWindow в конце __init__: цель ищет источник по реестру,
    а не по типу класса — иначе ui/windows зависел бы от ui/main_window.
    Окна остальных источников (аренда и т. п.) цель находит поиском по
    CONTRACT_TYPE среди окон приложения; реестр — быстрый путь.
    """
    if window is None:
        return

    _SOURCE_WINDOWS[:] = [ref for ref in _SOURCE_WINDOWS if ref() is not None]
    if any(ref() is window for ref in _SOURCE_WINDOWS):
        return

    try:
        _SOURCE_WINDOWS.append(weakref.ref(window))
    except TypeError:
        # Объект без слабых ссылок (заглушка в тесте): регистрировать нечего.
        logger.warning("Зеркало: окно-источник не поддерживает слабые ссылки")
        return

    logger.debug(
        "Зеркало: окно-источник зарегистрировано (%s)", type(window).__name__
    )


def clear_source_windows() -> None:
    """Сбрасывает реестр окна-источника (нужно тестам)."""
    _SOURCE_WINDOWS.clear()


def _window_type(window: Any) -> str:
    """
    Ключ типа окна (CONTRACT_TYPE) строкой; "" — если ключа нет.

    Значение читается лениво и молча: у заглушки в тесте атрибута может не
    быть вовсе, а свойство может упасть.
    """
    try:
        contract_type = getattr(window, "CONTRACT_TYPE", None)
    except Exception:  # noqa: BLE001 — свойство заглушки может упасть
        return ""
    return text(contract_type)


def find_source_window(source_type: str) -> Optional[Any]:
    """
    Окно-источник зеркала по ключу типа (None — окна нет).

    Два пути: реестр (окно зарегистрировало себя при создании) и, как
    запасной, поиск среди окон приложения по CONTRACT_TYPE. Если подходящих
    окон несколько (в тестах остаются скрытые), выбирается ВИДИМОЕ: оператор
    работает в нём, а скрытые — это переключение типа, а не второй рейс.
    """
    wanted = text(source_type)
    if not wanted:
        return None

    candidates: List[Any] = []
    for ref in list(_SOURCE_WINDOWS):
        window = ref()
        if window is not None and _window_type(window) == wanted:
            candidates.append(window)

    app = QApplication.instance()
    if app is not None:
        for widget in app.topLevelWidgets():
            if widget not in candidates and _window_type(widget) == wanted:
                candidates.append(widget)

    for window in candidates:
        try:
            if window.isVisible():
                return window
        except Exception:  # noqa: BLE001 — заглушка может не быть виджетом
            continue
    return candidates[0] if candidates else None


def find_expedition_window() -> Optional[Any]:
    """
    Окно «Экспедиторство» — источник зеркала (или None, если его нет).

    Отдельная функция осталась ради совместимости: и старые вызовы, и тесты
    подменяют именно её.
    """
    return find_source_window(SOURCE_TYPE)

class BaseContractWindow(LayoutCustomizationMixin, DiagnosticsMenuMixin, QMainWindow):
    """Общий каркас окна типа договора: шапка, сайдбар, вкладки-заглушки."""

    #: Ключ типа (значение ContractType) — обязателен у подкласса.
    CONTRACT_TYPE: str = ""
    #: Заголовок окна — обязателен у подкласса.
    WINDOW_TITLE: str = ""
    #: Вкладки: (заголовок, ключ иконки в resources/icons/tabs/).
    TAB_CONFIGS: List[Tuple[str, str]] = []

    #: Классы вкладок: заголовок из TAB_CONFIGS → класс настоящей вкладки.
    #: Пусто — каркас ставит заглушку «в разработке». Окно типа объявляет
    #: словарь и НЕ переопределяет _make_tab (ETRN-58).
    TAB_CLASSES: Mapping[str, type] = {}

    #: Старое имя того же словаря: окна типов, ещё не переименованные,
    #: продолжают работать. Новый код использует TAB_CLASSES.
    _TAB_BY_TITLE: Mapping[str, type] = {}

    #: Ключи вкладок окна по порядку — те же имена, что у сборщиков данных
    #: окон типов (data.build) и у плана зеркала (core/mirror.py).
    _TAB_KEYS: Tuple[str, ...] = (
        "customer_tab", "cargo_tab", "route_tab",
        "driver_tab", "vehicle_tab", "price_tab",
    )

    #: Пользователь выбрал другой тип в селекторе.
    switch_to_type_requested = pyqtSignal(str)
    #: Пользователь нажал «Выход».
    exit_requested = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle(self.WINDOW_TITLE or picker_title(self.CONTRACT_TYPE))
        self.resize(1200, 900)
        self._init_ui()

        # Снимок заводских значений формы: у вкладок есть значения по
        # умолчанию (сегодняшняя дата, имя заказчика Логистикса, дата
        # рождения водителя). По нему `mirror_conflicts` отличает «оператор
        # заполнил» от «форма сама поставила» — иначе вопрос «Перезаписать?»
        # при связанном создании возникал бы на пустой форме.
        self._default_tab_data = self._tab_data_snapshot()

        # Подсказка кнопки зеркала — по состоянию источника (ШАГ FIX-4):
        # кнопка живёт в шапке, а источник заполняют в другом окне.
        self._refresh_mirror_button()

        # ── Максимилиан: иконка в углу и панель (задание, часть D.4) ──
        # Импорт и установка внутри метода: агент — надстройка, и его сбой
        # не должен мешать открытию окна (см. install_agent_safely).
        from ui.agent_widget import install_agent_safely

        install_agent_safely(self)

        # ── Диагностика: «Справка → Диагностика» (задание, часть 3, A.1) ──
        self.init_diagnostics_menu()

        logger.info(
            "Окно типа %r создано: вкладок=%s",
            self.CONTRACT_TYPE, self.tabs.count(),
        )

    def _tab_keys(self) -> Tuple[str, ...]:
        """
        Ключи вкладок окна в порядке добавления.

        Нужно инструментам агента (core/agent/tools.py): раскладка окна
        читается одинаково у всех типов, а не по именам атрибутов, которые
        у каждого окна свои.
        """
        return tuple(self._TAB_KEYS)

    # ---------------------------------------------------------
    # Построение интерфейса
    # ---------------------------------------------------------
    def _init_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(20, 16, 20, 8)
        main_layout.setSpacing(12)

        main_layout.addWidget(self._build_header())

        # ── Body: сайдбар + вкладки (как в MainWindow) ──
        self.tabs = QTabWidget()
        self.tabs.setIconSize(QSize(24, 24))
        # Верхние ярлыки скрыты: разделы переключает сайдбар. Сам QTabWidget
        # остаётся — страницы, их порядок и сигналы такие же, как в MainWindow.
        self.tabs.tabBar().setVisible(False)

        self.side_nav = SideNav("Разделы")
        for tab_title, icon_key in self.TAB_CONFIGS:
            tab = self._make_tab(tab_title, icon_key)
            self.tabs.addTab(tab, tab_icon(icon_key), tab_title)
            self.side_nav.add_item(tab_title, tab_icon(icon_key))

        self.side_nav.navigate.connect(self.tabs.setCurrentIndex)
        self.tabs.currentChanged.connect(self._sync_side_nav)

        body = QHBoxLayout()
        body.setSpacing(12)
        body.addWidget(self.side_nav)
        body.addWidget(self.tabs, 1)
        main_layout.addLayout(body)

        self._sync_side_nav(self.tabs.currentIndex())
        self.statusBar().showMessage("Готово")

        # ── Настраиваемая раскладка (UI-LAYOUT) ──
        # Заводской профиль (пустой) ничего не меняет. Сохранённый — прячет
        # и переставляет разделы окна «Разовая аренда» и других типов
        # (каркас общий), а также создаёт необязательные кнопки.
        self.apply_layout()

    def _layout_slots(self):
        """
        Места кнопок окна типа: шапка (других панелей у каркаса нет).

        UI-LAYOUT работает по этим местам: кнопку зеркала или созданную
        «Создать договор» можно скрыть или переставить, «Выход» остаётся
        крайним.
        """
        header = getattr(self, "_header_layout", None)
        return {"header": header} if header is not None else {}

    def _build_header(self) -> QFrame:
        """
        Шапка: название окна, селектор типа и кнопки действий.

        Кнопка «Отзеркалить из Экспедиторства» (ШАГ FIX-4) появляется только
        у типов-целей зеркала (клиентский тип A, клиентский тип B): у Аренды, клиентского типа C и
        самого Экспедиторства её нет — там переносить нечего.
        """
        header_frame = QFrame()
        header_frame.setObjectName("appHeader")
        header = QHBoxLayout(header_frame)
        header.setContentsMargins(16, 10, 16, 10)
        header.setSpacing(12)

        heading = QVBoxLayout()
        heading.setSpacing(2)
        title = QLabel(self.WINDOW_TITLE or picker_title(self.CONTRACT_TYPE))
        title.setObjectName("appHeading")
        subtitle = QLabel("Тип договора в разработке")
        subtitle.setObjectName("appSubheading")
        heading.addWidget(title)
        heading.addWidget(subtitle)
        header.addLayout(heading)
        header.addStretch()

        self.selector = ContractTypeSelector(self.CONTRACT_TYPE)
        # Сигнал в сигнал: логика переключения окон живёт в main.py,
        # виджет только сообщает о выборе пользователя.
        self.selector.contract_type_selected.connect(self.switch_to_type_requested)
        header.addWidget(self.selector)

        # По кнопке на каждый источник зеркала (Экспедиторство, аренда, …).
        # `btn_mirror` — кнопка публичного источника: атрибут сохранён ради
        # совместимости (тесты и старый код ищут именно его).
        self.mirror_buttons: Dict[str, Any] = self._build_mirror_buttons()
        self.btn_mirror = self.mirror_buttons.get(SOURCE_TYPE)
        for source_type, button in self.mirror_buttons.items():
            header.addWidget(button)
            # Кнопка зеркала — команда раскладки: её можно скрыть или
            # переставить (UI-LAYOUT), действие при этом не меняется.
            self.register_layout_button(f"mirror:{source_type}", button)

        self.btn_exit = theme.secondary_button(
            "Выход", tooltip="Закрыть программу"
        )
        self.btn_exit.clicked.connect(self.exit_requested)
        header.addWidget(self.btn_exit)

        self._header_layout = header
        return header_frame

    def mirror_button(self, source_type: str):
        """Кнопка зеркала для источника (None — у типа нет такой кнопки)."""
        return self.mirror_buttons.get(text(source_type))

    def _build_mirror_buttons(self) -> Dict[str, Any]:
        """
        Кнопки «Отзеркалить из <источник>» — по одной на источник зеркала.

        Кнопки живут у типов-целей и ВСЕГДА активны: перенос сам скажет, если
        источника нет или он пуст. Выключенная кнопка этого не объяснила бы —
        оператор видел бы серую кнопку без причины (состояние источника
        меняется в другом окне, а оно скрыто).

        Подписи берутся из карт источников (``source_labels``): название
        клиентского окна — приватная информация, в публичном коде его нет.
        Кнопка публичного источника сохраняется атрибутом btn_mirror.
        """
        if self.CONTRACT_TYPE not in SUPPORTED_TARGETS:
            return {}

        labels = source_labels()
        buttons: Dict[str, Any] = {}
        # Порядок: сначала Экспедиторство (публичный источник), затем
        # остальные по ключу — так кнопки не «переезжают» между версиями
        # у оператора.
        ordered = [SOURCE_TYPE]
        ordered.extend(sorted(supported_sources() - {SOURCE_TYPE}))
        for source_type in ordered:
            if source_type not in supported_sources():
                continue
            label = labels.get(source_type) or f"Отзеркалить из {source_type}"
            # Слот — метод окна, без lambda: замыкание на окно даёт цикл
            # ссылок Python ↔ Qt и роняет процесс (AGENTS.md § 5.1).
            button = theme.secondary_button(
                label, tooltip=self._mirror_tooltip(source_type, ready=False)
            )
            button.setProperty(MIRROR_SOURCE_PROPERTY, source_type)
            button.clicked.connect(self._on_mirror_clicked)
            buttons[source_type] = button
        return buttons

    @staticmethod
    def _mirror_tooltip(source_type: str, *, ready: bool) -> str:
        """Подсказка кнопки зеркала: готова ли цель переносить данные."""
        label = source_labels().get(source_type) or source_type
        if ready:
            return (
                "Перенести данные рейса из окна-источника: машины, точки "
                "маршрута, водителя и автовоз"
            )
        return f"{label}: данных в источнике пока нет — заполните его"

    @staticmethod
    def _find_mirror_source(source_type: str) -> Optional[Any]:
        """
        Окно-источник для подсказки кнопки.

        У Экспедиторства — своя функция поиска: её подменяют старые вызовы
        и тесты, и поведение кнопки не должно от этого зависеть. Остальные
        источники ищутся общим поиском по ключу типа.
        """
        if text(source_type) == SOURCE_TYPE:
            return find_expedition_window()
        return find_source_window(source_type)

    def _refresh_mirror_button(self) -> None:
        """
        Обновляет подсказки кнопок зеркала по состоянию их источников.

        Активность кнопок не меняется (см. _build_mirror_buttons), а вот
        подсказка полезна: она говорит, есть ли в источнике данные и куда
        он делся, если его ещё не открывали. Состояние источника живёт
        в другом окне, поэтому метод вызывается ещё и при показе окна.
        """
        buttons = getattr(self, "mirror_buttons", None) or {}
        labels = source_labels()
        for source_type, button in buttons.items():
            label = labels.get(source_type) or source_type
            window = self._find_mirror_source(source_type)
            if window is None:
                button.setToolTip(
                    f"{label}: окно-источник ещё не открывалось — откройте "
                    "его в селекторе типа договора и заполните данные"
                )
                continue

            if not source_has_data(collect_source_for(window, source_type)):
                button.setToolTip(
                    f"{label}: в окне-источнике пока нет данных (ВИН, "
                    "адреса) — заполните его и повторите"
                )
                continue

            button.setToolTip(self._mirror_tooltip(source_type, ready=True))

    def showEvent(self, event) -> None:
        """
        При показе окна обновляем подсказку кнопки зеркала.

        Источник заполняют в другом окне, поэтому состояние кнопки надо
        перечитывать при каждом возврате к цели, а не один раз в __init__.
        """
        super().showEvent(event)
        self._refresh_mirror_button()

    def _make_tab(self, title: str, icon_key: str) -> QWidget:
        """
        Фабрика вкладки по заголовку из TAB_CONFIGS.

        Класс берётся из `TAB_CLASSES` (новое имя) или старого
        `_TAB_BY_TITLE`; класса нет — каркас отдаёт заглушку «в разработке».
        Окна типов объявляют словарь классов и больше не переопределяют
        этот хук ради одной строки (ETRN-58).

        :param title: заголовок вкладки из TAB_CONFIGS.
        :param icon_key: ключ иконки вкладки (ресурсы каркаса).
        :return: виджет страницы QTabWidget.
        """
        tab_class = self.TAB_CLASSES.get(title) or self._TAB_BY_TITLE.get(title)
        if tab_class is None:
            logger.debug(
                "Окно типа %r: для вкладки %r класса нет — заглушка",
                self.CONTRACT_TYPE, title,
            )
            return self._make_placeholder_tab(title)
        return tab_class()

    def _make_placeholder_tab(self, title: str) -> QWidget:
        """Вкладка-заглушка: сообщение и панель действий."""
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(10)

        label = QLabel(f"Вкладка «{title}» в разработке")
        label.setObjectName("sectionHint")
        layout.addWidget(label)
        layout.addStretch()

        layout.addWidget(self._build_tab_actions(tab))

        return tab

    def _build_tab_actions(self, tab: QWidget) -> QFrame:
        """
        Панель «Создать договор» + «Очистить вкладку» (заглушки).

        Кнопки, как и у вкладок MainWindow (ЭТАП 2B), сохраняются атрибутами
        самой вкладки: btn_create_contract, btn_clear_form, btn_recognize.
        """
        frame = QFrame()
        frame.setObjectName("actionBar")
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(8)

        tab.btn_create_contract = theme.accent_button(
            "Создать договор",
            tooltip="Проверить данные и сформировать договор DOCX",
        )
        tab.btn_create_contract.setIcon(action_icon("contract.svg"))
        tab.btn_create_contract.setIconSize(QSize(18, 18))
        tab.btn_create_contract.clicked.connect(self._on_create_contract)
        layout.addWidget(tab.btn_create_contract)

        tab.btn_clear_form = theme.secondary_button(
            "Очистить вкладку",
            tooltip="Очистить поля только этой вкладки (остальные не трогаются)",
        )
        tab.btn_clear_form.setIcon(action_icon("clear.svg"))
        tab.btn_clear_form.setIconSize(QSize(18, 18))
        tab.btn_clear_form.clicked.connect(self._on_clear_tab)
        layout.addWidget(tab.btn_clear_form)

        tab.btn_recognize = theme.primary_button("Распознать данные")
        tab.btn_recognize.setIcon(action_icon("recognize.svg"))
        tab.btn_recognize.setIconSize(QSize(18, 18))
        tab.btn_recognize.clicked.connect(self._on_recognize)
        layout.addWidget(tab.btn_recognize)

        layout.addStretch()
        return frame

    def _sync_side_nav(self, index: int) -> None:
        """Подсвечивает пункт сайдбара при смене вкладки."""
        side_nav = getattr(self, "side_nav", None)
        if side_nav is not None:
            side_nav.set_current_index(index)

    # ---------------------------------------------------------
    # Вспомогательное (для тестов и внешнего кода)
    # ---------------------------------------------------------
    def tab_titles(self) -> List[str]:
        """Заголовки вкладок в порядке добавления."""
        return [self.tabs.tabText(i) for i in range(self.tabs.count())]

    def refresh_icons(self) -> None:
        """
        Пересобирает иконки под активную тему.

        Пока окна-заглушки создаются в текущей теме; метод нужен на будущее,
        когда окна типов станут рабочими и переживут смену оформления.
        """
        for index, (_title, icon_key) in enumerate(self.TAB_CONFIGS):
            icon = tab_icon(icon_key)
            self.tabs.setTabIcon(index, icon)
            self.side_nav.set_item_icon(index, icon)
        for tab in self._tabs():
            for attr, name in (
                ("btn_create_contract", "contract.svg"),
                ("btn_clear_form", "clear.svg"),
                ("btn_recognize", "recognize.svg"),
            ):
                button = getattr(tab, attr, None)
                if button is not None:
                    button.setIcon(action_icon(name))

    def _tabs(self) -> List[QWidget]:
        """Вкладки окна (страницы QTabWidget)."""
        return [self.tabs.widget(i) for i in range(self.tabs.count())]

    def _sender_tab(self) -> Optional[QWidget]:
        """
        Вкладка, которой принадлежит отправитель сигнала.

        Кнопки панели действий лежат внутри вкладки, но подниматься к ней
        нужно по иерархии виджетов: sender() — это кнопка, а не страница
        QTabWidget.
        """
        widget = self.sender()
        while widget is not None and self.tabs.indexOf(widget) < 0:
            widget = widget.parentWidget()
        return widget

    # ---------------------------------------------------------
    # Зеркало данных: источник → это окно (ШАГ FIX-4)
    # ---------------------------------------------------------
    def _mirror_source_of(self, button: Any = None) -> str:
        """
        Источник нажатой кнопки зеркала (ключ типа окна-источника).

        Ключ лежит свойством кнопки: у цели может быть несколько источников
        (Экспедиторство, аренда, …), и один слот обслуживает их все. Кнопка
        без свойства (старый код) — публичный источник.
        """
        widget = button if button is not None else self.sender()
        if widget is not None:
            try:
                key = text(widget.property(MIRROR_SOURCE_PROPERTY))
            except Exception:  # noqa: BLE001 — заглушка может не быть виджетом
                key = ""
            if key:
                return key
        return SOURCE_TYPE

    def _on_mirror_clicked(self) -> None:
        """
        «Отзеркалить из <источник>»: план → конфликты → раскладка.

        Источник берётся из свойства нажатой кнопки — поэтому Экспедиторство
        и остальные источники переносятся одним и тем же кодом. Импорт внутри
        метода: core.mirror знает про ui, а ui про него — только в момент
        нажатия; на импорте модулей это был бы цикл.
        """
        from core.mirror import mirror_from_source, source_title

        source_type = self._mirror_source_of()
        source_name = source_title(source_type)

        plan = mirror_from_source(
            self, self.CONTRACT_TYPE, source_type=source_type
        )
        if plan is None:
            QMessageBox.warning(
                self, "Зеркало",
                f"Не удалось получить данные из {source_name}.\n"
                "Убедитесь, что окно-источник открыто и содержит "
                "данные (ВИН, адреса)."
            )
            return

        if plan.conflicts:
            answer = self._ask_mirror_conflicts(plan.conflicts)
            if answer is None:
                logger.info(
                    "Зеркало: перенос отменён пользователем (источник=%s, тип=%s)",
                    source_type, self.CONTRACT_TYPE,
                )
                return
            overwrite_existing = answer
        else:
            overwrite_existing = False

        self._apply_mirror_plan(plan, overwrite_existing)
        self._refresh_mirror_button()

        QMessageBox.information(
            self, "Зеркало",
            f"Данные перенесены из {source_name}."
        )

    def _ask_mirror_conflicts(self, conflicts: List[tuple]) -> Optional[bool]:
        """
        Диалог конфликтов: что делать с уже заполненными полями цели.

        Показывается только тогда, когда такие поля есть (иначе вопроса не
        возникает). В списке — «Вкладка.Поле», старое и новое значение:
        пользователь видит, что именно потеряет, а что получит.

        :return: True — «Перезаписать всё»; False — «Не перезаписывать
            заполненное»; None — «Отмена» (перенос не выполняется).
        """
        box = QMessageBox(self)
        box.setWindowTitle("Зеркало")
        box.setIcon(QMessageBox.Question)
        box.setText(
            f"В целевом окне уже заполнено полей: {len(conflicts)}"
        )
        box.setInformativeText(
            self._format_mirror_conflicts(conflicts)
            + "\n\nПерезаписать эти поля данными из Экспедиторства?"
        )

        overwrite_button = box.addButton(
            "Перезаписать всё", QMessageBox.AcceptRole
        )
        keep_button = box.addButton(
            "Не перезаписывать заполненное", QMessageBox.DestructiveRole
        )
        cancel_button = box.addButton("Отмена", QMessageBox.RejectRole)
        box.setDefaultButton(keep_button)
        box.setEscapeButton(cancel_button)

        box.exec_()

        clicked = box.clickedButton()
        if clicked is overwrite_button:
            logger.info("Зеркало: пользователь выбрал «Перезаписать всё»")
            return True
        if clicked is keep_button:
            logger.info(
                "Зеркало: пользователь выбрал «Не перезаписывать заполненное»"
            )
            return False

        logger.info("Зеркало: пользователь отменил перенос")
        return None

    def _format_mirror_conflicts(self, conflicts: List[tuple]) -> str:
        """
        Список конфликтов текстом: «Вкладка.Поле: было → станет».

        Значения обрезаются: в диалоге нужен смысл, а не адрес целиком;
        полное значение пользователь видит в самой форме.
        """
        lines: List[str] = []
        for tab_key, name, old_value, new_value in conflicts:
            lines.append(
                f"• {self._mirror_tab_title(tab_key)}.{self._mirror_field_title(name)}:\n"
                f"    Было: {self._mirror_value_text(old_value)}\n"
                f"    Станет: {self._mirror_value_text(new_value)}"
            )
        return "\n".join(lines)

    def _mirror_tab_title(self, tab_key: str) -> str:
        """Заголовок вкладки по её ключу (для диалога и лога)."""
        index = self._TAB_KEYS.index(tab_key) if tab_key in self._TAB_KEYS else -1
        if 0 <= index < self.tabs.count():
            return self.tabs.tabText(index)
        return tab_key

    def _mirror_field_title(self, field: str) -> str:
        """
        Подпись поля для диалога.

        Своих подписей у полей плана нет, а имена ключей английские:
        небольшая карта переводит частые поля, остальные печатаются как есть
        (ключ понятен и в диалоге, и в отчёте).
        """
        return _field_title(field)

    @staticmethod
    def _mirror_value_text(value: Any, limit: int = 60) -> str:
        """
        Значение для диалога: списки — по количеству, строки — обрезкой.

        Словарь — это ОДНА СТРОКА списка (построчный конфликт машины):
        печатаются только заполненные поля с подписями, чтобы оператор
        увидел, какая именно машина и что в ней меняется. Обрезается не вся
        строка, а длина каждого поля: иначе масса в её конце была бы скрыта
        многоточием, и оператор не увидел бы, ЧТО меняется.
        """
        if isinstance(value, (list, tuple)):
            return f"{len(value)} записей"
        if isinstance(value, dict):
            parts = [
                f"{_field_title(key)}: {_shorten(text(item), limit)}"
                for key, item in value.items() if text(item)
            ]
            return " · ".join(parts) if parts else "—"
        return _shorten(text(value), limit) or "—"

    def _apply_mirror_plan(self, plan: MirrorPlan,
                           overwrite_existing: bool) -> None:
        """
        Раскладывает данные плана по вкладкам окна.

        Каждая вкладка получает СВОЙ кусок плана: план собран ядром зеркала
        (core/mirror.py), а раскладка — это вызов fill_data() у вкладки.
        В режиме «не перезаписывать» из куска убираются поля, которые в цели
        уже заполнены, — тогда заполненное остаётся как есть.

        Исключение — вкладка, у которой есть метод ``fill_mirror_data``: она
        умеет ДОПОЛНЯТЬ список строк по ключу строки (VIN). Такой вкладке
        отдаётся весь кусок плана вместе с решением «перезаписывать или
        нет»: иначе список машин нельзя было бы дополнить новой строкой,
        не затерев уже заполненные (поле «vehicles» целиком непустое).
        """
        for tab_key, data in plan.tabs.items():
            tab = self._tab_by_key(tab_key)
            if tab is None:
                logger.warning(
                    "Зеркало: вкладка %r не найдена — раздел пропущен", tab_key
                )
                continue

            payload = dict(data)
            merger = getattr(tab, "fill_mirror_data", None)
            if callable(merger):
                merger(payload, overwrite=overwrite_existing)
                continue

            if not overwrite_existing:
                current = self._tab_data(tab)
                payload = {
                    key: value for key, value in payload.items()
                    if not self._is_filled(current.get(key))
                }
                if not payload:
                    continue

            tab.fill_data(payload)

        logger.info(
            "Зеркало: данные перенесены (тип=%s, вкладок=%s, полей=%s, "
            "перезапись=%s)",
            self.CONTRACT_TYPE, len(plan.tabs), plan.field_count(),
            "да" if overwrite_existing else "нет",
        )

    def _tab_by_key(self, key: str):
        """
        Вкладка окна по ключу плана.

        Ключи те же, что у сборщиков данных окон типов: customer_tab,
        cargo_tab, route_tab, driver_tab, vehicle_tab, price_tab. Ищутся
        по порядку вкладок окна (_TAB_KEYS), а не по именам атрибутов:
        атрибуты поднимает _bind_tabs конкретного окна, и у каждого типа
        они свои.
        """
        if key not in self._TAB_KEYS:
            return None

        index = self._TAB_KEYS.index(key)
        if index >= self.tabs.count():
            return None
        return self.tabs.widget(index)

    @staticmethod
    def _tab_data(tab: Any) -> Dict[str, Any]:
        """Текущие данные вкладки: get_data() словарём (иначе пусто)."""
        getter = getattr(tab, "get_data", None)
        if getter is None:
            return {}
        try:
            data = getter()
        except Exception as e:  # noqa: BLE001 — вкладка не должна ронять перенос
            logger.error(
                "Зеркало: вкладка %s не отдала данные (%s)",
                type(tab).__name__, type(e).__name__,
            )
            return {}
        return dict(data) if isinstance(data, dict) else {}

    @staticmethod
    def _is_filled(value: Any) -> bool:
        """
        Заполнено ли поле цели.

        Пустое — None, пустая строка, пустой список, bool (в форме такого
        поля нет). Ноль заполненным считается: это ставка, сумма или год,
        а не пустое место (правило одно с core/mirror.py::is_empty).
        """
        return not is_empty(value)

    # ---------------------------------------------------------
    # Связанные договоры: применение данных к окну-цели (задача 2)
    # ---------------------------------------------------------
    # Три публичные операции, которых не хватало «Экспедиторству» при
    # создании пары договоров за один прогон: разложить план зеркала,
    # принудительно поставить сумму в вкладку стоимости и сгенерировать
    # документ БЕЗ собственных диалогов успеха (общий покажет источник).
    # Кнопка «Отзеркалить» в шапке работает по-прежнему через
    # `_on_mirror_clicked` — её поведение и диалоги не менялись.

    def _tab_data_snapshot(self) -> Dict[str, Dict[str, Any]]:
        """Снимок данных всех вкладок: заводские значения формы."""
        snapshot: Dict[str, Dict[str, Any]] = {}
        for key in self._TAB_KEYS:
            tab = self._tab_by_key(key)
            if tab is not None:
                snapshot[key] = self._tab_data(tab)
        return snapshot

    def mirror_conflicts(self, plan: MirrorPlan) -> List[tuple]:
        """
        Что зеркало изменит из того, что заполнил ОПЕРАТОР.

        Отличие от `core.mirror.collect_conflicts` одно: значения, равные
        снимку заводских значений формы, конфликтом не считаются. Оператор
        не вводил сегодняшнюю дату и имя заказчика — спрашивать о них
        «Перезаписать?» незачем.

        :return: [(вкладка, поле, старое, новое)] — пусто, если перенос
            ничего не меняет в заполненном оператором.
        """
        baseline = getattr(self, "_default_tab_data", None)
        return collect_conflicts(
            self, plan, target_type=self.CONTRACT_TYPE, baseline=baseline
        )

    def apply_mirror_plan(self, plan: MirrorPlan,
                          overwrite_existing: bool = True) -> None:
        """
        Раскладывает готовый план зеркала по вкладкам окна.

        Публичная обёртка над `_apply_mirror_plan`: вызывается из окна
        «Экспедиторство» при связанном создании. Диалогов не показывает —
        решение «перезаписывать или нет» принимает вызывающий.
        """
        self._apply_mirror_plan(plan, overwrite_existing)

    def apply_price_amount(self, amount: Any, entity_type: Any = "",
                           vat_rate: Any = "") -> bool:
        """
        Принудительно ставит сумму, форму и НДС в вкладку стоимости цели.

        Всё идёт через общий `fill_data` вкладки — тот же путь, что у
        распознавания и ручного ввода, поэтому база без НДС и налог
        пересчитаются по правилам типа. Ключ `price_with_vat` — ИТОГ с НДС:
        именно его вводит оператор в целевых окнах.

        Форма (`entity_type`) и ставка (`vat_rate`) необязательны: пустое
        значение ключа не кладёт, и вкладка остаётся со своими значениями
        (так работал прежний вызов с одной суммой). Значения нормализуются
        правилами ядра (`core/vat.py`): неизвестная форма или ставка в
        вкладку не попадают — иначе в бланк ушёл бы мусор.

        :param amount: итог с НДС — число или строка с разделителями.
        :param entity_type: «ООО» / «ИП» (пусто — не менять).
        :param vat_rate: «Без НДС» / «0%» / «10%» / «22%» (пусто — не менять).
        :return: True, если сумма подставлена.
        """
        try:
            value = float(
                str(amount).replace(" ", "").replace("\u00a0", "")
                .replace("₽", "").replace(",", ".")
            )
        except (TypeError, ValueError):
            logger.warning(
                "Связанные договоры: сумма не распознана как число (тип=%s)",
                self.CONTRACT_TYPE,
            )
            return False

        if value <= 0:
            logger.warning(
                "Связанные договоры: сумма должна быть больше нуля (тип=%s)",
                self.CONTRACT_TYPE,
            )
            return False

        tab = self._tab_by_key("price_tab")
        filler = getattr(tab, "fill_data", None)
        if not callable(filler):
            logger.error(
                "Связанные договоры: у окна типа %r нет вкладки стоимости",
                self.CONTRACT_TYPE,
            )
            return False

        payload: Dict[str, Any] = {"price_with_vat": value}

        form = normalize_entity_type(entity_type)
        if form:
            payload["entity_type"] = form
        elif text(entity_type):
            logger.warning(
                "Связанные договоры: форма %r не распознана (тип=%s)",
                type(entity_type).__name__, self.CONTRACT_TYPE,
            )

        rate = normalize_vat_rate(vat_rate)
        if rate:
            payload["vat_rate"] = rate
        elif text(vat_rate):
            logger.warning(
                "Связанные договоры: ставка НДС не распознана (тип=%s)",
                self.CONTRACT_TYPE,
            )

        try:
            filler(payload)
        except Exception as e:  # noqa: BLE001 — цена не должна ронять создание
            logger.error(
                "Связанные договоры: вкладка стоимости не приняла данные (%s)",
                type(e).__name__,
            )
            return False

        logger.info(
            "Связанные договоры: сумма %.2f, форма=%s, НДС=%s подставлены "
            "(тип=%s)",
            value, payload.get("entity_type", "—"),
            payload.get("vat_rate", "—"), self.CONTRACT_TYPE,
        )
        return True

    def generate_document(self, confirm: bool = True,
                          output_dir: Optional[str] = None,
                          unique_name: bool = False) -> Optional[str]:
        """
        Собирает данные окна, проверяет их и генерирует документ.

        Этот метод и есть «целевое окно генерирует свой документ»: тот же
        сбор данных и тот же валидатор типа, что у кнопки «Создать договор»,
        но БЕЗ диалога успеха — его показывает вызывающая сторона, одна на
        все документы.

        :param confirm: спрашивать ли у оператора подтверждение при
            замечаниях валидатора (диалог окна `_confirm_validation`).
            False — сгенерировать молча (тесты, повторная генерация).
        :param output_dir: корень вывода; None — общая папка договоров
            (внутри неё документ ложится в папку рейса).
        :param unique_name: True — если файл с таким именем уже есть, взять
            свободное имя `..._v2.docx` (второе зеркало того же типа не
            затирает первое). Передаётся в `BaseContractGenerator.generate`.
        :return: путь готового файла или None, если генерация отменена
            оператором.
        """
        collector = getattr(self, "_collect_data", None)
        if not callable(collector):
            logger.error(
                "Связанные договоры: окно типа %r не умеет собирать данные",
                self.CONTRACT_TYPE,
            )
            return None

        data = collector()
        validator = GeneratorFactory.get_validator(self.CONTRACT_TYPE)
        report = validator.check(data)

        if confirm:
            confirmer = getattr(self, "_confirm_validation", None)
            if callable(confirmer) and not confirmer(report):
                logger.info(
                    "Связанные договоры: генерация типа %r отменена после "
                    "проверки данных", self.CONTRACT_TYPE,
                )
                return None

        generator = GeneratorFactory.get_generator(self.CONTRACT_TYPE)
        if unique_name:
            # Не все генераторы (частные типы вроде аренды) принимают новый
            # аргумент; unique_name приходит только зеркалам, а они на
            # базовом generate(). Явная ветка не ломает прежний вызов.
            path = generator.generate(data, output_dir, unique_name=True)
        else:
            path = generator.generate(data, output_dir)
        logger.info(
            "Связанные договоры: документ типа %r создан (%s)",
            self.CONTRACT_TYPE, os.path.basename(str(path)),
        )
        return path

    # ---------------------------------------------------------
    # Проверка данных перед генерацией
    # ---------------------------------------------------------

    def _confirm_validation(self, report) -> bool:
        """
        Показывает результат проверки данных и спрашивает, продолжать ли.

        :return: True — можно создавать документ: замечаний нет или оператор
            нажал «Создать договор»; False — оператор выбрал «Исправить».

        Раньше этот диалог был скопирован в каждое окно типа (ETRN-58):
        тексты и кнопки совпадали, отличался только префикс журнала. Теперь
        диалог один на каркас; окна типов его не переопределяют.
        """
        if report.is_clean:
            logger.info(
                "Проверка данных [%s] пройдена без замечаний",
                self.CONTRACT_TYPE,
            )
            return True

        logger.warning(
            "Проверка данных [%s]: ошибок=%s, замечаний=%s",
            self.CONTRACT_TYPE, len(report.errors), len(report.warnings),
        )

        box = QMessageBox(self)
        box.setWindowTitle(
            "Проверьте данные" if report.has_errors else "Замечания к данным"
        )
        box.setIcon(
            QMessageBox.Critical if report.has_errors else QMessageBox.Warning
        )
        box.setText(
            "В данных есть ошибки. Договор можно создать, но проверьте "
            "реквизиты."
            if report.has_errors
            else "В данных есть замечания. Поля, отмеченные ниже, останутся "
                 "пустыми (у денежных полей будет 0.00, у текстовых — пусто)."
        )
        box.setInformativeText(report.format_text())
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.No)

        yes_button = box.button(QMessageBox.Yes)
        no_button = box.button(QMessageBox.No)
        if yes_button is not None:
            yes_button.setText("Создать договор")
        if no_button is not None:
            no_button.setText("Исправить")

        return box.exec_() == QMessageBox.Yes

    # ---------------------------------------------------------
    # Заглушки действий
    # ---------------------------------------------------------
    def _on_create_contract(self) -> None:
        logger.info(
            "UI: «Создать договор» для типа %s — ещё не реализовано",
            self.CONTRACT_TYPE,
        )
        QMessageBox.information(
            self, "В разработке",
            f"Генерация договора типа «{picker_title(self.CONTRACT_TYPE)}» "
            f"появится в следующих версиях."
        )

    def _on_import_table(self) -> None:
        """
        Импорт таблицы Excel заказчика (кнопка на вкладке «Груз», 10.12.2026).

        Работает так же, как в Экспедиторстве: тот же диалог, тот же разбор
        файла и тот же перенос `ui.table_import_apply` — окно типов только
        даёт диалогу свои вкладки (секция маршрута и «Груз»). Файл выбирается
        в диалоге, в базу ничего не пишется: данные попадают в ФОРМУ.

        Импорт внутри метода: модуль тянет openpyxl и справочник адресов, а
        нужен он только по нажатию кнопки.
        """
        from ui.table_import_dialog import TableImportDialog

        logger.info(
            "UI: окно типа %s — открыт импорт таблицы Excel", self.CONTRACT_TYPE
        )
        result = TableImportDialog(self).exec_()
        logger.info("UI: импорт таблицы закрыт, результат=%s", result)

    def _on_clear_tab(self) -> None:
        """
        Очистка вкладки — заглушка (ЭТАП 2C).

        Вкладка берётся у отправителя сигнала (sender()), а не из замыкания:
        lambda, захватывающая вкладку, создаёт цикл ссылок Python ↔ Qt и
        роняет процесс при выходе (грабли ЭТАПА 2B).
        """
        tab = self._sender_tab()
        tab_title = self.tabs.tabText(self.tabs.indexOf(tab)) if tab is not None else ""
        logger.info(
            "UI: «Очистить вкладку» для типа %s, вкладка %r — ещё не реализовано",
            self.CONTRACT_TYPE, tab_title,
        )
        QMessageBox.information(
            self, "В разработке",
            f"Очистка вкладки для типа «{picker_title(self.CONTRACT_TYPE)}» "
            f"появится в следующих версиях."
        )

    def _on_recognize(self) -> None:
        """Набросок распознавания (ЭТАП 2C): вызывает get_prompt и логирует."""
        prompt = get_prompt(self.CONTRACT_TYPE)
        logger.info(
            "UI: набросок распознавания, тип=%s, промпт задан=%s",
            self.CONTRACT_TYPE, prompt is not None,
        )
        QMessageBox.information(
            self, "В разработке",
            f"Распознавание для типа «{picker_title(self.CONTRACT_TYPE)}» "
            f"появится в следующих версиях.\n\n"
            f"Промпт: {'задан' if prompt else 'ещё не написан'}."
        )

    # ---------------------------------------------------------
    # Закрытие окна — скрытие
    # ---------------------------------------------------------
    def closeEvent(self, event) -> None:
        """
        Закрытие окна = скрытие (ЭТАП 2C).

        Окна типов живут всё время приложения: крестик не должен терять
        данные формы. Реальное завершение — force_close() из
        WindowManager.close_all().

        Плавающий кот прячется вместе с окном (баг #18): он окно верхнего
        уровня и без явного закрытия оставался на экране.
        """
        if getattr(self, "_force_close", False):
            event.accept()
            return

        self._close_floating_cat()
        logger.info("Окно типа %s скрыто (окно не уничтожено)", self.CONTRACT_TYPE)
        event.ignore()
        self.hide()

    def _close_floating_cat(self) -> None:
        """Закрывает плавающего кота Максимилиана (баг #18)."""
        agent_widget = getattr(self, "agent_widget", None)
        if agent_widget is None:
            return
        try:
            agent_widget.close_floating()
        except Exception as e:  # noqa: BLE001 — кот не должен мешать закрытию
            logger.warning("Плавающий кот не закрыт: %s", e)

    def force_close(self) -> None:
        """Реальное закрытие (используется WindowManager.close_all())."""
        # Сначала свои рабочие потоки: пул распознавания — Qt-ребёнок окна, и
        # его разрушение с работающей задачей (GigaChat) роняет процесс
        # (access violation при выходе). Отменяем текущее распознавание, чтобы
        # ожидание было коротким и результат уже не применялся.
        cancel_running_tasks(self, "recognition_task")

        # Максимилиан отпускает свои ресурсы ДО закрытия окна: живой
        # QShortcut и пул агента, оставленные сборщику мусора, роняют
        # процесс при завершении (см. ui/agent_widget.py::shutdown).
        agent_widget = getattr(self, "agent_widget", None)
        if agent_widget is not None:
            agent_widget.shutdown()

        # Кот закрывается отдельно и ЯВНО (баг #18).
        self._close_floating_cat()

        wait_for_thread_pools(self)
        # Потоки ждут отдельно от пулов: поток запроса к модели у
        # Максимилиана живёт вне пула (см. ui/qt_shutdown.py::wait_for_threads).
        wait_for_threads(self)

        self._force_close = True
        self.blockSignals(True)
        self.close()
        self.deleteLater()


__all__ = [
    "BaseContractWindow",
    "MIRROR_BUTTON_TITLE",
    "MIRROR_FIELD_TITLES",
    "MIRROR_SOURCE_PROPERTY",
    "SOURCE_WINDOW_TITLE",
    "clear_source_windows",
    "find_expedition_window",
    "find_source_window",
    "register_source_window",
]
