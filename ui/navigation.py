#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Боковая навигация главного окна (сайдбар).

Виджет — только оформление и ввод: он показывает разделы и сообщает
выбранный индекс сигналом ``navigate(int)``. Никакой логики приложения
здесь нет: страницы по-прежнему живут в ``QTabWidget`` главного окна
(ui/main_window.py), сайдбар лишь переключает его текущую страницу.

Такое разделение сохраняет прежнее поведение вкладок: сигналы
``currentChanged``, порядок страниц, ``self.tabs.setCurrentWidget(...)``
и статус-бар работают как раньше.
"""

import logging
from typing import List, Optional

from PyQt5.QtCore import QSize, Qt, pyqtSignal
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import (
    QFrame, QLabel, QPushButton, QVBoxLayout, QWidget,
)

logger = logging.getLogger("ui.navigation")

#: Свойство кнопки пункта: его номер. Слот берёт номер у отправителя сигнала,
#: поэтому в connect не нужна lambda (цикл ссылок Python ↔ Qt, грабли 2B.7).
NAV_INDEX_PROPERTY = "nav_index"


class SideNav(QFrame):
    """Список разделов слева: иконка, подпись, активный пункт выделен."""

    #: Выбран раздел с таким индексом (индекс совпадает с индексом вкладки).
    navigate = pyqtSignal(int)

    def __init__(
        self,
        title: str = "Подготовка данных и оформление документов",
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setObjectName("sideNav")

        self._buttons: List[QPushButton] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 12, 8, 12)
        root.setSpacing(6)

        self.section_title = QLabel(title)
        self.section_title.setObjectName("navSectionTitle")
        self.section_title.setWordWrap(True)
        root.addWidget(self.section_title)

        separator = QFrame()
        separator.setObjectName("navSeparator")
        separator.setFixedHeight(1)
        root.addWidget(separator)

        self._items_layout = QVBoxLayout()
        self._items_layout.setContentsMargins(0, 4, 0, 0)
        self._items_layout.setSpacing(2)
        root.addLayout(self._items_layout)

        root.addStretch(1)

    # ── Наполнение ──
    def add_item(self, text: str, icon: Optional[QIcon] = None,
                 tooltip: str = "") -> QPushButton:
        """Добавляет пункт навигации и возвращает созданную кнопку."""
        button = QPushButton(text)
        button.setObjectName("navItem")
        button.setCheckable(True)
        button.setAutoExclusive(False)  # эксклюзивность обеспечивает сам SideNav
        button.setCursor(Qt.PointingHandCursor)
        button.setIconSize(QSize(20, 20))
        if icon is not None and not icon.isNull():
            button.setIcon(icon)
        if tooltip:
            button.setToolTip(tooltip)
        else:
            button.setToolTip(text)

        index = len(self._buttons)
        # Номер пункта лежит свойством на самой кнопке, а слот — метод SideNav:
        # lambda, захватывающая self, создаёт цикл ссылок Python ↔ Qt, который
        # роняет процесс при выходе (грабли 2B.7).
        button.setProperty(NAV_INDEX_PROPERTY, index)
        button.clicked.connect(self._on_item_clicked)

        self._items_layout.addWidget(button)
        self._buttons.append(button)
        return button

    # ── Состояние ──
    def _on_item_clicked(self, _checked: bool = False) -> None:
        """
        Пункт навигации нажат: сообщаем его номер сигналом navigate.

        Номер берётся у отправителя сигнала (свойство NAV_INDEX_PROPERTY) —
        так слот остаётся обычным методом, без lambda в connect.
        """
        button = self.sender()
        index = button.property(NAV_INDEX_PROPERTY) if button is not None else None
        if not isinstance(index, int):
            logger.warning("SideNav: у нажатой кнопки нет номера пункта — пропуск")
            return
        self.navigate.emit(index)

    def count(self) -> int:
        """Сколько пунктов в навигации."""
        return len(self._buttons)

    def item_text(self, index: int) -> str:
        """Подпись пункта."""
        if 0 <= index < len(self._buttons):
            return self._buttons[index].text()
        return ""

    def current_index(self) -> int:
        """Индекс выделенного пункта (-1, если ничего не выбрано)."""
        for index, button in enumerate(self._buttons):
            if button.isChecked():
                return index
        return -1

    def set_current_index(self, index: int) -> None:
        """
        Выделяет пункт без повторной эмиссии navigate.

        Вызывается главным окном при смене вкладки (в том числе программной,
        например после загрузки записи из справочника).

        Пункт ищется по СВОЕМУ номеру (свойство NAV_INDEX_PROPERTY), а не по
        позиции в списке: раскладка (UI-LAYOUT) переставляет пункты, а номер
        раздела остаётся прежним. В заводском виде позиция и номер совпадают,
        поэтому поведение не меняется.
        """
        for button in self._buttons:
            was_blocked = button.blockSignals(True)
            button.setChecked(button.property(NAV_INDEX_PROPERTY) == index)
            button.blockSignals(was_blocked)

    def set_item_icon(self, index: int, icon: QIcon) -> None:
        """Меняет иконку пункта (например, при переключении на тёмную тему)."""
        button = self.button_for_tab(index)
        if button is not None and icon is not None and not icon.isNull():
            button.setIcon(icon)

    # ── Раскладка (UI-LAYOUT) ──
    def button_for_tab(self, tab_index: int) -> Optional[QPushButton]:
        """
        Кнопка пункта по номеру раздела.

        Номер раздела — свойство кнопки; позиция в списке от раскладки
        зависит и для поиска не годится.
        """
        for button in self._buttons:
            if button.property(NAV_INDEX_PROPERTY) == tab_index:
                return button
        return None

    def set_item_visible(self, tab_index: int, visible: bool) -> None:
        """Показать/скрыть пункт навигации (сам раздел скрывает окно)."""
        button = self.button_for_tab(tab_index)
        if button is not None:
            button.setVisible(bool(visible))

    def set_item_order(self, tab_indices: List[int]) -> None:
        """
        Порядок пунктов по номерам разделов.

        Переставляются ТОЛЬКО кнопки: служебные рамки и заголовок раздела
        остаются на месте. Номера разделов не меняются, поэтому переход на
        страницу продолжает работать по прежнему `navigate`.
        """
        if not tab_indices:
            return
        buttons: List[QPushButton] = []
        for tab_index in tab_indices:
            button = self.button_for_tab(tab_index)
            if button is not None:
                buttons.append(button)
        if len(buttons) < 2:
            return
        for button in buttons:
            self._items_layout.removeWidget(button)
        for button in buttons:
            self._items_layout.addWidget(button)

    def order(self) -> List[int]:
        """
        Номера разделов в порядке на экране.

        Раскладка переставляет кнопки, поэтому `buttons()` (порядок
        создания) и порядок на экране — разные вещи. Нужен диалогу
        настроек и тестам.
        """
        result: List[int] = []
        for position in range(self._items_layout.count()):
            item = self._items_layout.itemAt(position)
            widget = item.widget() if item is not None else None
            value = widget.property(NAV_INDEX_PROPERTY) if widget is not None else None
            if isinstance(value, int):
                result.append(value)
        return result

    def buttons(self) -> List[QPushButton]:
        """Кнопки пунктов (для тестов и обновления иконок)."""
        return list(self._buttons)


__all__ = ["SideNav"]
