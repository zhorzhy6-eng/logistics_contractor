#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Плавающий кот Максимилиана (иконка в статус-баре окна).

Вынесено из ui/agent_widget.py (шаг «разбиение огромных файлов»,
04.12.2026); имя FloatingCat ре-экспортируется из ui/agent_widget.
"""

import logging
from typing import Any, Optional

from PyQt5.QtCore import (
    QEvent, QSize, Qt,
    pyqtSignal,
)
from PyQt5.QtWidgets import (
    QApplication, QVBoxLayout, QWidget,
)

from core.agent.personas import DEFAULT_PERSONA
from ui.agent_avatar import CatAvatar

logger = logging.getLogger("ui.agent_widget")
from ui.agent_widget_core import (
    FLOATING_SIZE,
    _status_bar_height,
)



class FloatingCat(QWidget):
    """
    Плавающий кот в правом нижнем углу: моргает, «думает», таскается.

    Окно без рамки и всегда сверху — это украшение, а не рабочее окно:
    оно не должно попадать в панель задач и мешать формам.

    РОДИТЕЛЬ ОБЯЗАТЕЛЕН. Без родителя кот — самостоятельное окно верхнего
    уровня: главное окно закрывается, а он остаётся висеть на экране, пока
    жив процесс (баг #18). Поэтому `parent` передаётся ЯВНО и по имени
    (`FloatingCat(persona_key=…, parent=window)`): позиционный вызов
    `FloatingCat(persona_key)` попадал в `parent` и родителя не ставил.

    Видимость кота — не «показывать всегда», а «показывать, когда уместно»
    (`_sync_visibility`). Причина: `Qt.Tool` + `WindowStaysOnTopHint` — это
    отдельное окно верхнего уровня, и Qt НЕ прячет его вместе с родителем.
    На платформе `offscreen` кот при `window.hide()` исчезал, поэтому тесты
    были зелёными, а на настоящей Windows — оставался висеть поверх всех
    программ, даже когда окно программы скрыто или свёрнуто (баг #18 в
    отчёте оператора: «после закрытия программы кот остаётся на экране»).
    Теперь кот прячется, когда:
      * окно программы скрыто (крестик) или свёрнуто;
      * программа неактивна (оператор ушёл в другое приложение);
      * окно заблокировано модальным диалогом;
      * открыта панель Максимилиана (иначе кот накрывает её поле ввода);
      * настройка `show_floating` выключена или кот уже закрыт.
    Показать/спрятать кота по этим причинам — `set_enabled`, `set_panel_open`,
    `close_cat`: прямой `show()`/`hide()` в обход состояния не используется.
    """

    #: Кот нажат (открыть панель).
    clicked = pyqtSignal()

    def __init__(self, persona_key: str = DEFAULT_PERSONA,
                 parent: Optional[QWidget] = None):
        if parent is None:
            # Ошибку видно сразу и в логе: молча созданное окно верхнего
            # уровня — это ровно тот баг, который здесь и закрыт.
            logger.error(
                "Плавающий кот создан БЕЗ родителя — он не закроется вместе "
                "с окном. Передайте parent=window."
            )
        super().__init__(parent)
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedSize(QSize(FLOATING_SIZE, FLOATING_SIZE))
        self.setToolTip("Максимилиан — нажмите, чтобы открыть панель")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.avatar = CatAvatar(FLOATING_SIZE, persona_key, self)
        layout.addWidget(self.avatar)

        self._drag_offset = None
        self._moved = False
        #: Кот закрыт по-настоящему (нужно панели и тестам).
        self._closed = False
        #: Окно программы, за которым кот следит (родитель).
        self._owner: Optional[QWidget] = parent
        #: Настройка «показывать кота» (agent.show_floating).
        self._enabled = False
        #: Панель Максимилиана открыта — кот уступает ей место.
        self._panel_open = False
        #: Окно заблокировано модальным диалогом (QEvent.WindowBlocked).
        self._blocked = False
        #: Кота перетащил оператор: в угол окна больше не переставляем.
        self._moved_by_user = False

        # Окно программы сообщает о скрытии, сворачивании и показе — кот
        # обязан это слышать: своего механизма «спрятаться с родителем»
        # у окна верхнего уровня нет.
        if parent is not None:
            parent.installEventFilter(self)

        app = QApplication.instance()
        if app is not None:
            # Программа ушла в фон — кот не должен висеть поверх чужих окон.
            app.applicationStateChanged.connect(self.on_application_state_changed)

    # ── Состояние видимости ──
    def set_enabled(self, enabled: bool) -> None:
        """Включает и выключает показ кота (настройка show_floating)."""
        self._enabled = bool(enabled)
        self._sync_visibility()

    def set_panel_open(self, opened: bool) -> None:
        """
        Сообщает коту, открыта ли панель Максимилиана.

        Пока панель открыта, кот прячется: он стоит в правом нижнем углу
        окна, а там — поле ввода и кнопка «Отправить». Кот, лежащий поверх
        кнопки отправки, — это и есть «плавает по экрану, мешает».
        """
        self._panel_open = bool(opened)
        self._sync_visibility()

    def on_application_state_changed(self, state: Any = None) -> None:
        """Программа стала активной или ушла в фон — пересматриваем видимость."""
        self._sync_visibility()

    def _sync_visibility(self) -> None:
        """Показывает или прячет кота по обстановке (см. докстроку класса)."""
        if not self._is_wanted_visible():
            if self.isVisible():
                self.hide()
            return
        self._place_at_corner()
        self.show()
        self.raise_()

    def _is_wanted_visible(self) -> bool:
        """Уместно ли сейчас показывать кота."""
        if self._closed or not self._enabled:
            return False
        if self._panel_open or self._blocked:
            return False
        owner = self._owner
        if owner is not None and (not owner.isVisible() or owner.isMinimized()):
            return False
        app = QApplication.instance()
        if app is not None and app.applicationState() == Qt.ApplicationInactive:
            return False
        return True

    def _place_at_corner(self) -> None:
        """Ставит кота в угол окна, если оператор его не перетаскивал."""
        if self._moved_by_user or self._owner is None:
            return
        self.move_to_corner(self._owner)

    def close_cat(self) -> None:
        """
        Закрывает кота по-настоящему: останавливает анимацию и прячет окно.

        Вызывается при закрытии окна программы (`force_close` →
        `AgentWidget.shutdown`) — кот не должен пережить программу. Метод
        идемпотентен: повторный вызов ничего не делает.
        """
        if self._closed:
            return
        self._closed = True
        try:
            self.avatar.stop_animation()
        except RuntimeError:
            pass
        # Подписки снимаются ЗДЕСЬ, а не «когда-нибудь»: живая связь
        # «сигнал приложения → метод Python», дожившая до завершения
        # интерпретатора, роняет процесс (0xC0000005, см. shutdown).
        app = QApplication.instance()
        if app is not None:
            try:
                app.applicationStateChanged.disconnect(
                    self.on_application_state_changed
                )
            except (TypeError, RuntimeError):
                pass
        if self._owner is not None:
            try:
                self._owner.removeEventFilter(self)
            except (TypeError, RuntimeError):
                pass
            self._owner = None
        self.hide()
        self.close()
        logger.info("Плавающий кот закрыт вместе с окном")

    @property
    def is_closed(self) -> bool:
        """Кот закрыт вместе с окном программы?"""
        return self._closed

    def set_persona(self, persona_key: str) -> None:
        """Меняет образ плавающего кота."""
        self.avatar.set_persona(persona_key)

    def set_thinking(self, thinking: bool) -> None:
        """«Думает» — глаза широко открыты."""
        self.avatar.set_thinking(thinking)

    # ── Реакция на окно программы и модальные диалоги ──
    def eventFilter(self, source, event) -> bool:  # noqa: N802 — имя метода Qt
        """
        Окно программы скрылось, свернулось или показалось — кот следом.

        Это и есть лечение бага #18 на настоящей Windows: `Qt.Tool`-окно
        с родителем НЕ скрывается вместе с ним (проверено живой пробой
        `tests/_tmp/cat_native_probe.py`: после `window.hide()` кот остался
        видимым). Фильтр стоит на окне-родителе, поэтому ловит и крестик
        (там `closeEvent` прячет окно), и сворачивание, и возврат.
        """
        if source is self._owner:
            kind = event.type()
            try:
                if kind in (QEvent.Show, QEvent.Hide, QEvent.Close,
                            QEvent.WindowStateChange):
                    self._sync_visibility()
                elif kind in (QEvent.Move, QEvent.Resize):
                    # Окно подвинули или растянули — кот остаётся в его углу.
                    self._place_at_corner()
            except RuntimeError:
                # Окно или кот уже разрушены (выход из программы, удаление
                # окна в тестах). Исключение, вылетевшее из фильтра событий
                # Qt, обработчик не ждёт — это путь к нативному обрыву
                # процесса, поэтому молчим осознанно.
                return False
        return super().eventFilter(source, event)

    def event(self, event) -> bool:  # noqa: N802 — имя метода Qt
        """
        Модальный диалог перекрывает кота — на время диалога прячемся.

        `WindowStaysOnTopHint` ставит кота выше и диалога: без этого он
        закрывал бы собой кнопки «Да / Нет» в подтверждении действия агента.
        """
        kind = event.type()
        if kind == QEvent.WindowBlocked:
            self._blocked = True
            try:
                self._sync_visibility()
            except RuntimeError:
                return False
        elif kind == QEvent.WindowUnblocked:
            self._blocked = False
            try:
                self._sync_visibility()
            except RuntimeError:
                return False
        return super().event(event)

    # ── Перетаскивание и клик ──
    def mousePressEvent(self, event) -> None:  # noqa: N802 — имя метода Qt
        if event.button() == Qt.LeftButton:
            self._drag_offset = event.globalPos() - self.frameGeometry().topLeft()
            self._moved = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPos() - self._drag_offset)
            self._moved = True
            # Оператор поставил кота сам — в угол окна больше не двигаем.
            self._moved_by_user = True
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton and not self._moved:
            self.clicked.emit()
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def move_to_corner(self, window: Optional[QWidget] = None) -> None:
        """
        Ставит кота в правый нижний угол окна (или экрана).

        Кот поднимается НАД статус-баром: в его правом краю живёт иконка
        Максимилиана, и накладываться на неё кот не должен (F.3).
        """
        reserved = 0
        if window is not None and window.isVisible():
            frame = window.frameGeometry()
            reserved = _status_bar_height(window)
        else:
            screen = QApplication.primaryScreen()
            frame = screen.availableGeometry() if screen else None
        if frame is None:
            return
        self.move(
            frame.right() - FLOATING_SIZE - 16,
            frame.bottom() - FLOATING_SIZE - 16 - reserved,
        )


# ─────────────────────────────────────────────────────────────
# Панель диалога (D.1.2)
# ─────────────────────────────────────────────────────────────

