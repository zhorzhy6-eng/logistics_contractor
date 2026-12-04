#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Механика панели Максимилиана: константы, ожидание подтверждений,
вызовы в потоке интерфейса, рабочий поток, диалог подтверждения.

Вынесено из ui/agent_widget.py (шаг «разбиение огромных файлов»,
04.12.2026). ui/agent_widget.py ре-экспортирует прежние имена:
тесты и приватная часть импортируют их оттуда.
"""

import logging
from typing import Any, Dict, Optional

from PyQt5.QtCore import (
    QObject, QSize, Qt,
    QTimer, pyqtSignal, pyqtSlot,
)
from PyQt5.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QLabel, QMessageBox,
    QPushButton, QToolButton,
    QVBoxLayout, QWidget,
)

from core.agent.agent import Agent, AgentReply
from core.agent.personas import DEFAULT_PERSONA
from core.agent.tools import Tool
from ui.agent_avatar import avatar_icon

logger = logging.getLogger("ui.agent_widget")


PANEL_WIDTH = 350
#: Длительность выезда панели, мс (задание, часть D.1.2).
PANEL_ANIMATION_MS = 200
#: Размеры аватара: иконка, панель, плавающий кот (задание, часть D.2).
ICON_SIZE = 32
PANEL_AVATAR_SIZE = 64
FLOATING_SIZE = 96
#: Кнопка-иконка в шапке панели: строго квадрат 32×32 (см. `_tool_button`).
#: Было «как получится»: QToolButton сжимался до 25 px, эмодзи в нём
#: обрезались, а шесть кнопок в одном ряду с именем отнимали у имени
#: 57 px из 99 нужных — «Максимилиан» превращался в «Максим».
PANEL_TOOL_SIZE = 32
#: Расстояние между кнопками действий в шапке панели. 8 px — тот же шаг,
#: что в истории сообщений: вплотную кнопки читались одной серой полосой.
PANEL_TOOL_SPACING = 8
#: Расстояние между аватаром и текстом в шапке панели.
PANEL_HEADER_SPACING = 12
#: Как часто проверять, есть ли что подсказать без вопроса (часть 4), мс.
#: Сама подсказка показывается не чаще, чем разрешает настройка
#: `proactive_interval` (по умолчанию 5 минут) — см. proactivity.py.
SUGGESTION_CHECK_MS = 5000
#: Пауза после действия оператора перед проверкой формы, мс: оператор
#: заполняет поля подряд, и подсказка посреди ввода только мешала бы.
SUGGESTION_IDLE_MS = 2000

#: Инструмент, для которого подтверждение показывается ОСОБЫМ диалогом —
#: таблицей «поле → значение → куда» с правкой значений (задание, часть 1).
#: Для остальных опасных действий остаётся обычный вопрос «Да / Нет».
FILL_PREVIEW_TOOL = "parse_and_fill"

#: Сколько рабочий поток ждёт ответа оператора на вопрос о подтверждении.
#: Оператор может думать сколько угодно — ждём долго; ограничение стоит
#: только чтобы закрытая панель не подвесила агента навсегда.
CONFIRM_WAIT_SECONDS = 1800.0

#: Сколько рабочий поток ждёт выполнения инструмента в потоке интерфейса.
#: Внутри бывают и сетевые проверки (DaData), поэтому запас большой.
GUI_CALL_WAIT_SECONDS = 300.0

#: Инструменты, которые ТРОГАЮТ ФОРМУ — то есть виджеты. Их вызов обязан
#: идти в потоке интерфейса: агент работает в рабочем потоке, а виджет,
#: созданный или изменённый из чужого потока, Qt роняет вместе с программой
#: («Cannot create children for a parent that is in a different thread»,
#: «Cannot set parent, new parent is in a different thread»). Проверено
#: стресс-тестом 15.10.2026: прогон умирал на автозаполнении (№83).
GUI_TOOLS = (
    "get_current_form", "get_form_state", "get_open_tabs", "get_current_window",
    "get_selected_row", "get_recent_actions", "validate_current_form",
    "check_required", "fill_field", "fill_from_entity", "fill_entity_fields",
    "parse_and_fill", "apply_recognized_fields", "suggest_next_field",
    "suggest_from_history", "warn_expiring", "diagnose",
)


class _PendingConfirmation:
    """
    Запрос подтверждения, который рабочий поток передал интерфейсу.

    Рабочий поток не может показать диалог (виджеты живут в главном) и не
    может просто «вызвать сигнал и пойти дальше» — ему нужен ОТВЕТ. Поэтому
    запрос кладётся сюда, главный поток показывает диалог и кладёт ответ,
    а рабочий ждёт на ``event``.
    """

    __slots__ = ("tool", "arguments", "event", "answer", "handled")

    def __init__(self, tool: Tool, arguments: Dict[str, Any]):
        import threading

        self.tool = tool
        self.arguments = arguments
        self.event = threading.Event()
        self.answer = False
        #: Диалог показан (нужно, чтобы отличить «отказ» от «никто не пришёл»).
        self.handled = False

    def answer_with(self, value: bool) -> None:
        """Главный поток кладёт ответ и будит рабочего."""
        self.answer = bool(value)
        self.handled = True
        self.event.set()

    def wait(self, timeout: float) -> bool:
        """Рабочий поток ждёт ответа (True — ответ пришёл)."""
        return bool(self.event.wait(timeout))


class _PendingGuiCall:
    """
    Вызов инструмента, который рабочий поток передал интерфейсу.

    Устроен как ``_PendingConfirmation``: рабочий ждёт на ``threading.Event``,
    поток интерфейса выполняет вызов и кладёт результат (или исключение).
    """

    __slots__ = ("function", "arguments", "event", "result", "error")

    def __init__(self, function: Any, arguments: Dict[str, Any]):
        import threading

        self.function = function
        self.arguments = arguments
        self.event = threading.Event()
        self.result: Any = None
        self.error: Optional[BaseException] = None

    def finish(self, result: Any) -> None:
        """Поток интерфейса кладёт результат и будит рабочего."""
        self.result = result
        self.event.set()

    def fail(self, error: BaseException) -> None:
        """Поток интерфейса кладёт ошибку и будит рабочего."""
        self.error = error
        self.event.set()

    def wait(self, timeout: float) -> bool:
        return bool(self.event.wait(timeout))


class _GuiTool:
    """
    Инструмент, который выполняется в ПОТОКЕ ИНТЕРФЕЙСА.

    Обёртка вместо правки самих инструментов: `core/agent/tools.py` про Qt не
    знает и знать не должен, а решение «этот инструмент трогает виджеты»
    принимает интерфейс (см. ``GUI_TOOLS``).
    """

    def __init__(self, widget: Any, name: str, function: Any):
        self.widget = widget
        self.name = name
        self.function = function

    def __call__(self, **arguments: Any) -> Any:
        return run_in_gui_thread(self.widget, self.function, arguments)

    def __repr__(self) -> str:  # pragma: no cover — для отладки
        return f"<GuiTool {self.name}>"


def run_in_gui_thread(widget: Any, function: Any,
                      arguments: Dict[str, Any]) -> Any:
    """
    Выполняет функцию в потоке интерфейса и возвращает её результат.

    Из потока интерфейса функция вызывается сразу. Из рабочего (там работает
    агент) — передаётся сигналом ``gui_call_requested``; рабочий ЖДЁТ, пока
    главный поток её выполнит, и получает результат или исключение.

    :raises RuntimeError: если поток интерфейса не ответил за отведённое
        время (окно закрыто) — инструмент сообщит об этом модели, а не
        подвесит программу навсегда.
    """
    if widget.is_gui_thread():
        return function(**arguments)

    pending = _PendingGuiCall(function, arguments)
    widget._gui_call = pending
    widget.gui_call_requested.emit()
    if not pending.wait(GUI_CALL_WAIT_SECONDS):
        widget._gui_call = None
        raise RuntimeError(
            "интерфейс не ответил на вызов инструмента за "
            f"{GUI_CALL_WAIT_SECONDS:.0f} с"
        )
    if pending.error is not None:
        raise pending.error
    return pending.result


def ask_in_gui_thread(widget: Any, tool: Tool,
                      arguments: Dict[str, Any]) -> bool:
    """
    Спрашивает оператора, показывая диалог В ПОТОКЕ ИНТЕРФЕЙСА.

    Зачем отдельная функция. Агент работает в рабочем потоке, а диалог —
    виджет. Создание виджета в рабочем потоке (да ещё с родителем из
    главного) роняет процесс: Qt отвечает «QObject::setParent: Cannot set
    parent, new parent is in a different thread» и завершает программу
    аварийно. Проверено 15.10.2026 на прогоне 200 запросов: три падения
    подряд на запросе «Перевозчик: ООО «Ромашка»…» (инструмент
    ``parse_and_fill`` — он единственный спрашивает подтверждение диалогом
    превью).

    Как устроено: из главного потока диалог показывается сразу; из рабочего
    запрос уходит сигналом ``confirmation_requested``, рабочий ждёт на
    ``threading.Event``, а главный поток показывает диалог и кладёт ответ.

    :return: ответ оператора (False — отказ, ошибка или интерфейса рядом нет).
    """
    if _current_thread() is _gui_thread():
        return bool(widget._confirm_in_gui_thread(tool, arguments))

    pending = _PendingConfirmation(tool, arguments)
    widget._confirmation = pending
    widget.confirmation_requested.emit()
    if not pending.wait(CONFIRM_WAIT_SECONDS):
        logger.warning(
            "Ответа на подтверждение (%s) не дождались за %.0f с — действие "
            "отменено", tool.name, CONFIRM_WAIT_SECONDS,
        )
        return False
    if not pending.handled:
        return False
    return bool(pending.answer)


def _gui_thread() -> Any:
    """Поток интерфейса (поток, в котором живёт QApplication)."""
    app = QApplication.instance()
    thread = getattr(app, "thread", None) if app is not None else None
    return thread() if thread is not None else None


def _current_thread() -> Any:
    """Текущий поток Qt."""
    from PyQt5.QtCore import QThread

    return QThread.currentThread()


# ─────────────────────────────────────────────────────────────
# Рабочий поток: запрос к агенту
# ─────────────────────────────────────────────────────────────

class AgentTaskSignals(QObject):
    """Сигналы задачи агента (Qt требует QObject для сигналов)."""

    #: Ответ готов: (текст, имена инструментов, достигнут ли лимит шагов)
    finished = pyqtSignal(str, list, bool)
    #: Ошибка запроса: текст для оператора
    failed = pyqtSignal(str)
    #: Промежуточный шаг («Выполняю: поиск водителя»)
    activity = pyqtSignal(str)


class AgentRequest:
    """Один запрос к агенту: агент, сообщение и признак отмены."""

    def __init__(self, agent: Agent, message: str):
        self.agent = agent
        self.message = message
        #: Запрос отменили (выход из программы): результат уже не нужен.
        self.cancelled = False


class AgentWorker(QObject):
    """
    Работа с агентом в отдельном потоке.

    Поток — не пул: `QThread` агент создаёт, останавливает и дожидается
    САМ. Пул (`QThreadPool`) для одного длинного запроса оказался хуже:
    он живёт до разрушения окна, а окно Qt удаляет отложенно, поэтому
    пул с потоками доживал до завершения интерпретатора и ронял процесс
    (`0xC0000005`; проверено A/B-пробой tests/_tmp/_probe_exit_ab.py —
    с агентом выход падал 4 раза из 4, без агента — 4 из 4 чистых).
    """

    #: Работа закончена: текст ответа, инструменты, достигнут ли лимит шагов.
    finished = pyqtSignal(str, list, bool)
    #: Запрос не удался: текст ошибки.
    failed = pyqtSignal(str)
    #: Промежуточный шаг («Выполняю: поиск водителя»).
    activity = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self._request: Optional[AgentRequest] = None

    @pyqtSlot(object)
    def process(self, request: AgentRequest) -> None:
        """Выполняет запрос и сообщает результат сигналами."""
        try:
            reply: AgentReply = request.agent.send(request.message)
        except Exception as e:  # noqa: BLE001 — сеть не должна ронять поток
            logger.exception("Запрос к Максимилиану не удался")
            if not request.cancelled:
                self.failed.emit(f"{type(e).__name__}: {e}")
            return
        if request.cancelled:
            logger.info("Ответ Максимилиана получен после отмены — не отдаём")
            return
        self.finished.emit(
            reply.text, list(reply.tool_names), bool(reply.step_limit_reached)
        )


class ConfirmationDialog(QDialog):
    """
    «Максимилиан хочет выполнить действие. Подтвердить?»

    Кнопки: [Да] [Нет] [Показать детали]. Третий вариант не закрывает
    диалог: он показывает аргументы вызова (что именно запишется в форму)
    и возвращает оператора к вопросу.

    Реализация — свой QDialog, а не QMessageBox. Причина практическая:
    агент вызывает подтверждение из РАБОЧЕГО потока (там же идёт запрос к
    GigaChat), и QMessageBox в этом сценарии роняет процесс
    (access violation при показе модального окна из чужого потока).
    Диалог с явными кнопками ведёт себя предсказуемо.

    Для тестов и проб есть ``auto_answer``: диалог сам нажимает «Да» или
    «Нет» через заданное время. Без этого проверка заполнения формы
    требовала бы живого оператора.
    """

    def __init__(self, tool: Tool, arguments: Dict[str, Any], parent=None):
        super().__init__(parent)
        self._tool = tool
        self._arguments = dict(arguments or {})
        self._reference_dialog = None
        self._auto_timer: Optional[QTimer] = None
        #: Ответ, который диалог даст сам (None — ждём оператора).
        self._auto_answer: Optional[bool] = None

        self.setWindowTitle("Максимилиан")
        self.setWindowModality(Qt.ApplicationModal)
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 12)
        layout.setSpacing(10)

        question = QLabel(tool.confirmation_text(self._arguments))
        question.setWordWrap(True)
        layout.addWidget(question)

        hint = QLabel("Заполнение формы можно отменить: данные в базе не меняются.")
        hint.setObjectName("mutedLabel")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.yes_button = QPushButton("Да")
        self.no_button = QPushButton("Нет")
        self.details_button = QPushButton("Показать детали")
        self.no_button.setDefault(True)

        buttons = QHBoxLayout()
        buttons.addWidget(self.details_button)
        buttons.addStretch()
        buttons.addWidget(self.no_button)
        buttons.addWidget(self.yes_button)
        layout.addLayout(buttons)

        self.yes_button.clicked.connect(self.accept)
        self.no_button.clicked.connect(self.reject)
        self.details_button.clicked.connect(self._show_details)
        self._confirmed = False

    def accept(self) -> None:
        """Диалог подтверждён оператором."""
        self._confirmed = True
        super().accept()

    def _show_details(self) -> None:
        """
        Показывает аргументы вызова, не закрывая диалог.

        Вложенный QMessageBox создаётся БЕЗ родителя, но удерживается
        ссылкой (``self._reference_dialog``): объект, убранный сборщиком
        мусора Python раньше, чем Qt закончит с ним работать, роняет
        процесс (access violation, грабли проекта).
        """
        box = QMessageBox()
        box.setWindowTitle("Детали вызова")
        box.setIcon(QMessageBox.Information)
        box.setText(f"Инструмент: {self._tool.name}")
        lines = [f"{key} = {value!r}" for key, value in self._arguments.items()]
        box.setDetailedText("\n".join(lines) or "аргументов нет")
        self._reference_dialog = box
        try:
            box.exec_()
        finally:
            self._reference_dialog = None
            box.deleteLater()

    def auto_answer(self, answer: bool, delay_ms: int = 0) -> None:
        """
        Отвечает за оператора через ``delay_ms`` (тесты, пробы, скриншоты).

        Диалог всё равно показывается, поэтому проверяется настоящий путь
        подтверждения, а не обходной. Слот — метод диалога, без замыкания
        на кнопку: замыкание даёт цикл ссылок Python ↔ Qt и роняет процесс
        при завершении (AGENTS.md § 5.1).
        """
        self._auto_answer = bool(answer)
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(self._apply_auto_answer)
        timer.start(max(0, int(delay_ms)))
        self._auto_timer = timer

    def _apply_auto_answer(self) -> None:
        """Закрывает диалог ответом, который задал auto_answer()."""
        if self._auto_answer:
            self.accept()
        else:
            self.reject()

    def is_confirmed(self) -> bool:
        """Оператор нажал «Да»."""
        return self._confirmed

    def confirmation_text(self) -> str:
        """Текст вопроса (нужно тестам)."""
        return self._tool.confirmation_text(self._arguments)


def ask_confirmation(tool: Tool, arguments: Dict[str, Any], parent=None,
                     auto_answer: Optional[bool] = None,
                     auto_delay_ms: int = 0) -> bool:
    """
    Диалог подтверждения для агента (передаётся в AgentContext.confirm).

    Вызывается и из рабочего потока: Qt показывает модальное окно и в
    неглавном потоке, а оператор всё равно ждёт ответа агента.

    :param auto_answer: True/False — ответить за оператора (пробы и
        скриншоты); None — спросить по-настоящему.
    """
    # Родителем может оказаться любой объект (панель, окно, заглушка в
    # тесте): не-виджет в этом месте роняет Qt, поэтому проверяем тип.
    safe_parent = parent if isinstance(parent, QWidget) else None
    dialog = ConfirmationDialog(tool, arguments, safe_parent)
    if auto_answer is not None:
        dialog.auto_answer(auto_answer, auto_delay_ms)
    try:
        dialog.exec_()
        return dialog.is_confirmed()
    finally:
        # Явно отпускаем C++-объект: диалог создан без родителя, и сборщик
        # мусора Python мог бы убрать его раньше, чем Qt закончит работу.
        dialog.deleteLater()


# ─────────────────────────────────────────────────────────────
# Иконка в углу (D.1.1)
# ─────────────────────────────────────────────────────────────

class AgentIconButton(QToolButton):
    """Маленький кот в правом нижнем углу окна: клик открывает панель."""

    def __init__(self, persona_key: str = DEFAULT_PERSONA, parent=None):
        super().__init__(parent)
        self.setObjectName("agentIconButton")
        self.setAutoRaise(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
        self.setFixedSize(QSize(ICON_SIZE + 12, ICON_SIZE + 12))
        self.set_persona(persona_key)
        self.setToolTip("Максимилиан — нажмите, чтобы открыть")

    def set_persona(self, persona_key: str) -> None:
        """Меняет образ на иконке."""
        self._persona = persona_key
        self.setIcon(avatar_icon(ICON_SIZE, persona_key))


# ─────────────────────────────────────────────────────────────
# Плавающий кот (D.1.3)
# ─────────────────────────────────────────────────────────────


def _status_bar_height(window: QWidget) -> int:
    """
    Высота статус-бара окна (0 — бара нет).

    Нужна плавающему коту: в правом краю статус-бара живёт иконка агента,
    и кот не должен её закрывать (задание, часть F.3). Пока раскладка не
    прошла, ``height()`` ещё не настоящая — берём запрошенную высоту.
    """
    status = getattr(window, "statusBar", None)
    if not callable(status):
        return 0
    bar = status()
    if bar is None:
        return 0
    return max(0, int(bar.height()), int(bar.sizeHint().height()))


