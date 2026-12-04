#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Панель чата Максимилиана (справа в окне).

Вынесено из ui/agent_widget.py (шаг «разбиение огромных файлов»,
04.12.2026); имя AgentPanel ре-экспортируется из ui/agent_widget.
"""

import logging
from typing import Any, List, Optional

from PyQt5.QtCore import (
    QEvent, QSize, Qt,
    QTimer, pyqtSignal,
)
from PyQt5.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QTextEdit, QToolButton,
    QVBoxLayout, QWidget,
)

from core.agent.personas import DEFAULT_PERSONA, persona
from ui import theme
from ui.agent_avatar import CatAvatar

logger = logging.getLogger("ui.agent_widget")
from ui.agent_widget_core import (
    PANEL_AVATAR_SIZE,
    PANEL_HEADER_SPACING,
    PANEL_TOOL_SIZE,
    PANEL_TOOL_SPACING,
    PANEL_WIDTH,
)


class AgentPanel(QFrame):
    """
    Боковая панель: аватар, имя, история диалога, поле ввода.

    Панель не знает про настройки и модель: она показывает то, что ей дают
    (``append_message``), и сообщает о нажатиях сигналами.
    """

    #: Оператор отправил сообщение.
    submitted = pyqtSignal(str)
    #: Оператор просит очистить историю.
    clear_requested = pyqtSignal()
    #: Оператор просит открыть настройки Максимилиана.
    settings_requested = pyqtSignal()
    #: Оператор просит открыть диагностику программы (задание, часть 3).
    diagnostics_requested = pyqtSignal()
    #: Оператор включил/выключил режим «Обучение» (подсказки на каждом шаге).
    tutorial_toggled = pyqtSignal(bool)
    #: Оператор просит юридическую проверку формы (уровень 1 юр. помощи).
    #: Панель только сообщает о нажатии: проверку и диалог открывает
    #: AgentWidget — у панели нет ни формы, ни каталога правил.
    legal_check_requested = pyqtSignal()
    #: Оператор просит открыть окно «Шаблоны» (анализ и правка бланков).
    #: Панель сигналит, окно открывает AgentWidget: у панели нет доступа к
    #: файлам шаблонов и каталогу правок.
    templates_requested = pyqtSignal()

    def __init__(self, agent_name: str = "Максимилиан",
                 persona_key: str = DEFAULT_PERSONA,
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("agentPanel")
        self.setFrameShape(QFrame.NoFrame)
        self.setFixedWidth(PANEL_WIDTH)
        #: Владелец (AgentWidget): им панель закрывается, потому что показ —
        #: это анимация и место в окне, а не просто show()/hide().
        self._owner: Optional[Any] = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        layout.addWidget(self._build_header(agent_name, persona_key))
        #: Разделитель под шапкой: отделяет «кто говорит» от «что сказано».
        divider = QFrame()
        divider.setObjectName("divider")
        divider.setFixedHeight(1)
        layout.addWidget(divider)

        # ── История диалога ──
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setObjectName("agentScroll")
        self.history = QWidget()
        self.history_layout = QVBoxLayout(self.history)
        self.history_layout.setContentsMargins(0, 0, 0, 0)
        self.history_layout.setSpacing(8)
        self.history_layout.addStretch()
        self.scroll.setWidget(self.history)
        #: Защита от рекурсии при подгонке высоты списка: подгонка меняет
        #: высоту виджета, а это снова присылает событие Resize окна
        #: просмотра (см. _fit_history).
        self._fitting = False
        #: Второй проход прокрутки (см. scroll_to_bottom_now). Таймер —
        #: ребёнок панели: умирает вместе с ней и не выстреливает в удалённый
        #: виджет. `QTimer.singleShot(0, метод)` такой гарантии не даёт.
        self._scroll_timer = QTimer(self)
        self._scroll_timer.setSingleShot(True)
        self._scroll_timer.setInterval(0)
        self._scroll_timer.timeout.connect(self._scroll_to_bottom_end)
        layout.addWidget(self.scroll, 1)

        # ── Строка состояния агента ──
        self.status = QLabel("")
        self.status.setObjectName("mutedLabel")
        self.status.setWordWrap(True)
        self.status.setVisible(False)
        layout.addWidget(self.status)

        # ── Поле ввода ──
        self.input = QTextEdit()
        self.input.setObjectName("agentInput")
        self.input.setPlaceholderText(
            "Спросите: «что такое ИНН?», «найди Иванова», "
            "«заполни перевозчика»"
        )
        self.input.setFixedHeight(64)
        self.input.installEventFilter(self)
        layout.addWidget(self.input)

        self.btn_send = theme.primary_button("Отправить")
        self.btn_send.clicked.connect(self.emit_submitted)
        #: Подсказка о клавишах рядом с «Отправить». Enter отправляет,
        #: Shift+Enter переносит строку (см. eventFilter) — без подписи
        #: оператор узнаёт об этом случайно, потеряв перенос строки.
        self.hint_label = QLabel(self.SEND_HINT)
        self.hint_label.setObjectName("agentHint")
        self.hint_label.setToolTip(
            "Enter — отправить сообщение, Shift+Enter — перенос строки"
        )
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addWidget(self.hint_label, 1)
        row.addWidget(self.btn_send, 0)
        layout.addLayout(row)

        # Фильтр ставится ПОСЛЕ построения всех виджетов: окно просмотра
        # присылает Resize уже во время сборки панели, а обработчику нужны
        # self.history_layout и self.history (см. _fit_history).
        self.scroll.viewport().installEventFilter(self)

        self._pending = 0

    # ── Построение шапки панели ──
    def _build_header(self, agent_name: str, persona_key: str) -> QWidget:
        """
        Шапка панели: аватар с именем и ДВА ряда кнопок.

        Почему два ряда. Раньше аватар, имя с подписью и шесть кнопок стояли
        в одном `QHBoxLayout`: на 350 px панели имени доставалось 57 px из
        99 нужных («Максимилиан» → «Максим»), подписи образа — 34 из 68
        («Кот-логист» → «Кот-логи»), а кнопки сжимались до 25 px, и эмодзи
        в них обрезались. Строка была переполнена ВСЕГДА, при любом наборе
        настроек, поэтому «подвинуть» её было нельзя — только разложить.

        Теперь: верхний ряд — аватар (64), имя с подписью (занимают всё
        свободное место) и «✕»; нижний ряд — действия панели (⚙ 🔧 🎓 ⚖ 📄)
        с фиксированным размером кнопок и отступом между ними. Имя и подпись
        центрируются по вертикали относительно аватара, а не прижимаются
        к его верхнему краю.
        """
        frame = QFrame()
        frame.setObjectName("agentHeader")

        column = QVBoxLayout(frame)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)

        # ── Верхний ряд: аватар, имя с подписью, «закрыть» ──
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(PANEL_HEADER_SPACING)

        self.avatar = CatAvatar(PANEL_AVATAR_SIZE, persona_key, frame)
        top.addWidget(self.avatar, 0, Qt.AlignTop | Qt.AlignLeft)

        titles = QVBoxLayout()
        titles.setContentsMargins(0, 0, 0, 0)
        titles.setSpacing(2)
        # Имя и подпись не переносятся: это две строки шапки. Место под них
        # считается раскладкой (stretch 1), а не фиксированной шириной.
        self.name_label = QLabel(agent_name)
        self.name_label.setObjectName("agentName")
        self.role_label = QLabel(persona(persona_key).title)
        self.role_label.setObjectName("agentRole")
        titles.addStretch()
        titles.addWidget(self.name_label)
        titles.addWidget(self.role_label)
        titles.addStretch()
        top.addLayout(titles, 1)

        self.btn_close = self._tool_button(
            "✕", "Закрыть панель", "Закрыть панель"
        )
        self.btn_close.clicked.connect(self._on_close_clicked)
        top.addWidget(self.btn_close, 0, Qt.AlignTop | Qt.AlignRight)

        column.addLayout(top)

        # ── Нижний ряд: действия панели ──
        # Кнопки стоят справа, под «✕»: это вспомогательные действия, а не
        # часть диалога. Отступ между ними задан явно (PANEL_TOOL_SPACING):
        # вплотную друг к другу они читались как одна серая полоса.
        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(PANEL_TOOL_SPACING)
        actions.addStretch()

        self.btn_settings = self._tool_button(
            "⚙", "Настройки Максимилиана", "Настройки Максимилиана"
        )
        self.btn_settings.clicked.connect(self.settings_requested)
        actions.addWidget(self.btn_settings)

        #: Кнопка диагностики (задание, часть 3, пункт A.3): панель — то
        #: место, куда оператор приходит сказать «сломалось».
        self.btn_diagnostics = self._tool_button(
            "🔧",
            "Диагностика программы: проверить состояние и собрать отчёт",
            "Диагностика программы",
        )
        self.btn_diagnostics.clicked.connect(self.diagnostics_requested)
        actions.addWidget(self.btn_diagnostics)

        #: Кнопка режима «Обучение» (задание: система обучения): подсказки
        #: на каждом шаге заполнения. Состояние хранится в настройках.
        self.btn_tutorial = self._tool_button(
            "🎓", "Обучение: подсказки на каждом шаге заполнения", "Обучение"
        )
        self.btn_tutorial.setCheckable(True)
        self.btn_tutorial.toggled.connect(self.tutorial_toggled)
        actions.addWidget(self.btn_tutorial)

        #: Кнопка юридической проверки формы: нормы права против заполненного.
        #: Стоит рядом с диагностикой и обучением: это такие же
        #: вспомогательные действия панели, а не часть диалога.
        self.btn_legal = self._tool_button(
            "⚖",
            "Юридическая проверка формы: ставка НДС, срок оплаты, маршрут, "
            "водительское удостоверение",
            "Юридическая проверка формы",
        )
        self.btn_legal.clicked.connect(self.legal_check_requested)
        actions.addWidget(self.btn_legal)

        #: Кнопка «Шаблоны»: анализ бланка и правка через диалог «было / стало».
        self.btn_templates = self._tool_button(
            "📄",
            "Шаблоны договоров: анализ бланка и правка через подтверждение",
            "Шаблоны договоров",
        )
        self.btn_templates.clicked.connect(self.templates_requested)
        actions.addWidget(self.btn_templates)

        column.addLayout(actions)
        return frame

    def _tool_button(self, symbol: str, tooltip: str,
                     accessible_name: str) -> QToolButton:
        """
        Кнопка-иконка шапки панели: квадрат PANEL_TOOL_SIZE.

        Размер задан ЖЁСТКО, а не через `sizeHint`: у эмодзи-подписи разная
        ширина в разных шрифтах Windows, и кнопки «плясали» по ширине,
        сжимая текст рядом. Здесь же задаётся и доступное имя: иконка без
        подписи должна читаться программой чтения с экрана.
        """
        button = QToolButton()
        button.setText(symbol)
        button.setObjectName("agentToolButton")
        button.setToolTip(tooltip)
        button.setAccessibleName(accessible_name)
        button.setAutoRaise(True)
        button.setCursor(Qt.PointingHandCursor)
        button.setFixedSize(QSize(PANEL_TOOL_SIZE, PANEL_TOOL_SIZE))
        return button

    def _on_close_clicked(self) -> None:
        """
        Кнопка «✕»: закрывает панель через владельца (AgentWidget).

        Панель не умеет убирать себя сама: её показом и скрытием управляет
        AgentWidget (анимация, место в окне). Если владельца нет (панель
        в тесте), просто прячемся.
        """
        owner = self._owner
        if owner is not None:
            owner.hide_panel()
        else:
            self.hide()

    def set_owner(self, owner: Any) -> None:
        """Запоминает владельца панели (AgentWidget)."""
        self._owner = owner

    def set_tutorial_mode(self, enabled: bool) -> None:
        """Ставит кнопку «Обучение» в нужное состояние, не стреляя сигналом."""
        if self.btn_tutorial.isChecked() != bool(enabled):
            self.btn_tutorial.blockSignals(True)
            self.btn_tutorial.setChecked(bool(enabled))
            self.btn_tutorial.blockSignals(False)

    # ── Сообщения ──
    def append_message(self, text: str, author: str = "agent",
                       tool_names: Optional[List[str]] = None) -> None:
        """
        Добавляет сообщение в историю.

        :param author: «user», «agent» или «system» (служебная строка).

        Высота пузыря считается по ширине (``setHeightForWidth``), а не
        берётся из ``sizeHint``: у QLabel с переносом строк sizeHint — это
        «одна строка», и длинный ответ обрезался снизу. Замер до правки:
        текст на 386 символов занимал 116 px при нужных 209, а ответ на
        2240 символов — те же 116 px при нужных 1539. Оператор видел, что
        длинные юридические предупреждения обрываются, хотя ни `…`, ни
        многоточия в коде панели нет: обрезала РАСКЛАДКА, а не текст.
        """
        bubble = QLabel(text)
        bubble.setWordWrap(True)
        bubble.setTextInteractionFlags(Qt.TextSelectableByMouse)
        # QSizePolicy(w, h) НЕ выставляет флаг heightForWidth — его надо
        # включить явно, иначе раскладка снова возьмёт высоту из sizeHint.
        policy = QSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        policy.setHeightForWidth(True)
        bubble.setSizePolicy(policy)
        bubble.setMinimumWidth(1)

        if author == "user":
            bubble.setObjectName("agentBubbleUser")
        elif author == "system":
            bubble.setObjectName("agentBubbleSystem")
        else:
            bubble.setObjectName("agentBubbleAgent")
        if tool_names:
            bubble.setToolTip("Инструменты: " + ", ".join(tool_names))

        self.history_layout.insertWidget(self.history_layout.count() - 1, bubble)
        self._fit_history()
        self._scroll_to_bottom()

    def _fit_history(self) -> None:
        """
        Подгоняет высоту списка сообщений под содержимое.

        `QScrollArea` с `widgetResizable` держит внутренний виджет ровно по
        размеру окна просмотра. Список длиннее окна от этого НЕ
        прокручивался: полоса прокрутки оставалась с максимумом 0 (замер
        до правки: 12 сообщений, раскладке нужно 1000 px, виджет — 378 px,
        максимум полосы — 0). Оператор видел последние сообщения
        обрезанными, а до предыдущих не мог добраться вовсе — это и есть
        жалоба «текст в чате обрезается».

        Минимальная высота берётся из `heightForWidth` раскладки: она
        учитывает перенос строк в каждом пузыре. Вызывается при добавлении
        сообщения, очистке истории и изменении ширины окна просмотра.
        """
        if self._fitting:
            return
        width = self.scroll.viewport().width()
        if width <= 0:
            return
        self._fitting = True
        try:
            need = self.history_layout.heightForWidth(width)
            if need > 0 and self.history.minimumHeight() != need:
                self.history.setMinimumHeight(need)
        finally:
            self._fitting = False

    def set_history(self, messages) -> None:
        """Показывает историю диалога (после загрузки из базы)."""
        self.clear_messages()
        for message in messages:
            role = getattr(message, "role", "")
            if role == "user":
                self.append_message(str(getattr(message, "content", "")), "user")
            elif role == "assistant":
                content = str(getattr(message, "content", "")).strip()
                if content:
                    self.append_message(content, "agent")

    def clear_messages(self) -> None:
        """Убирает все сообщения из истории."""
        while self.history_layout.count() > 1:
            item = self.history_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        # Высота возвращается к нулю требований: иначе пустой список
        # остался бы «длинным», и полоса прокрутки висела бы зря.
        self._fitting = True
        try:
            self.history.setMinimumHeight(0)
        finally:
            self._fitting = False

    # ── Состояние ──
    def set_status(self, text: str, busy: bool = False) -> None:
        """Показывает состояние («думаю…», ошибка) и переключает аватар."""
        self.status.setText(text)
        self.status.setVisible(bool(text))
        self.avatar.set_thinking(busy)
        self.btn_send.setEnabled(not busy)
        self.input.setEnabled(not busy)

    def set_persona(self, persona_key: str) -> None:
        """Меняет образ панели (аватар и подпись образа)."""
        self.avatar.set_persona(persona_key)
        self.role_label.setText(persona(persona_key).title)

    def set_agent_name(self, name: str) -> None:
        """Меняет подпись имени в шапке панели."""
        self.name_label.setText(name)

    # ── Ввод ──
    #: Что показывается при попытке отправить пустое сообщение.
    EMPTY_INPUT_HINT = "Введите запрос."
    #: Подсказка о клавишах рядом с кнопкой «Отправить».
    SEND_HINT = "Enter — отправить"

    def emit_submitted(self) -> None:
        """
        Отправляет текст из поля ввода.

        Пустое сообщение НЕ уходит и НЕ молчит (проблема #15): раньше
        нажатие «Отправить» с пустым полем не делало ничего, и оператор
        не понимал, сломалось ли что-то. Теперь панель показывает
        «Введите запрос.» и возвращает фокус в поле.
        """
        text = self.input.toPlainText().strip()
        if not text:
            self.set_status(self.EMPTY_INPUT_HINT)
            self.input.setFocus()
            return
        self.input.clear()
        self.set_status("")
        self.submitted.emit(text)

    def eventFilter(self, source, event) -> bool:  # noqa: N802 — имя метода Qt
        """
        Enter отправляет сообщение, Shift+Enter — перенос строки.

        Фильтр, а не подкласс QTextEdit: поведение поля нужно только здесь,
        и отдельный класс ради двух строк кода не нужен.

        Второй фильтр — на окне просмотра истории: панель выезжает
        анимацией, её ширина меняется, и перенос строк в сообщениях должен
        пересчитываться вместе с ней (иначе высота списка «застыла» бы на
        ширине первого показа).

        Исключения из фильтра не выпускаются наружу: событие может прийти,
        когда окно уже разрушается (выход из программы, удаление окна в
        тестах), а исключение, вылетевшее из виртуального метода Qt, —
        это путь к нативному обрыву процесса (`0xC0000409`), а не к
        аккуратному отказу.
        """
        try:
            if source is self.input and event.type() == QEvent.KeyPress:
                if event.key() in (Qt.Key_Return, Qt.Key_Enter):
                    if not (event.modifiers() & Qt.ShiftModifier):
                        self.emit_submitted()
                        return True
            elif (source is self.scroll.viewport()
                  and event.type() == QEvent.Resize):
                self._fit_history()
            return super().eventFilter(source, event)
        except RuntimeError:
            return False

    def _scroll_to_bottom(self) -> None:
        """
        Прокручивает историю к последнему сообщению.

        Прокрутка откладывается на один такт: только что добавленный пузырь
        ещё не пересчитал свою высоту, и `maximum()` вернул бы старое
        значение. Отложенный вызов — метод панели (без lambda: замыкания
        на виджеты в проекте запрещены, AGENTS.md § 5.1).
        """
        QTimer.singleShot(0, self.scroll_to_bottom_now)

    def scroll_to_bottom_now(self) -> None:
        """Прокрутка вниз немедленно (вызывается по таймеру и тестами)."""
        self._fit_history()
        bar = self.scroll.verticalScrollBar()
        bar.setValue(bar.maximum())
        # Диапазон полосы QScrollArea пересчитывает по LayoutRequest, то есть
        # уже ПОСЛЕ этого прохода. Замер: после первой прокрутки значение
        # 164 при максимуме 183 — последняя строка оставалась под краем.
        # Поэтому второй проход, а не «на всякий случай».
        # Таймер — ЧЛЕН панели, а не `QTimer.singleShot`: таймер-ребёнок
        # умирает вместе с панелью и не может выстрелить в удалённый виджет
        # (в тестах и при выходе панель удаляется сразу после сообщения).
        self._scroll_timer.start()

    def _scroll_to_bottom_end(self) -> None:
        """Доводит прокрутку до конца после пересчёта раскладки."""
        try:
            bar = self.scroll.verticalScrollBar()
            bar.setValue(bar.maximum())
        except RuntimeError:
            # Панель уже разрушена — прокручивать нечего.
            return


# ─────────────────────────────────────────────────────────────
# Главный объект: иконка + панель + плавающий кот
# ─────────────────────────────────────────────────────────────

