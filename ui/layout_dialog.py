#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Диалог «Настройки → Интерфейс» (UI-LAYOUT).

Что оператор здесь делает
-------------------------
* выбирает окно: «Экспедиторство» или «Разовая аренда» (показывает только
  те окна, которые умеют настраиваться);
* снимает галочку у раздела — он прячется, но данные в нём остаются;
* перетаскивает разделы и кнопки в нужном порядке (или стрелками);
* снимает галочку у кнопки — она пропадает из окна;
* выбирает для кнопки место: «шапка» или «панель действий»;
* кнопкой «Сбросить это окно» возвращает заводской вид.

Сохраняется только ОТЛИЧИЕ от заводского вида (ui/layout_profile.py),
поэтому «Сбросить» — это удаление записи, а не копия чужой раскладки.
"""

import logging
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QGroupBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QPushButton, QVBoxLayout, QWidget,
)

from ui import layout_profile as lp

logger = logging.getLogger("ui.layout_dialog")

#: Значение места кнопки → подпись в диалоге.
SLOT_LABELS: Dict[str, str] = {
    lp.SLOT_HEADER: "Шапка окна",
    lp.SLOT_ACTIONS: "Панель действий",
}


def profile_from_lists(
    window_key: str,
    *,
    tabs: Sequence[Tuple[str, bool]],
    buttons: Sequence[Tuple[str, bool]],
    slots: Optional[Dict[str, str]] = None,
    base: Optional[Dict[str, Any]] = None,
    factory_tabs: Optional[Sequence[str]] = None,
    factory_buttons: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """
    Собирает раскладку ОДНОГО окна из состояния списков диалога.

    Чистая функция (без Qt) — по ней проверяется, что галочки и порядок
    превращаются ровно в тот профиль, который потом читает окно.

    :param tabs: [(ключ раздела, виден)] в порядке списка.
    :param buttons: [(имя команды, видна)] в порядке списка.
    :param slots: имя команды → место (только отличающиеся от заводского).
    :param base: профиль-основа: другие окна сохраняются как есть.
    :param factory_tabs: заводской порядок разделов. Если порядок списка
        совпадает с ним, в профиль он не пишется вовсе — иначе «заводской
        вид» перестал бы определяться как пустой профиль.
    :param factory_buttons: то же для кнопок.
    """
    profile = lp.normalize_layout(base)
    key = str(window_key)

    tab_order = [str(item[0]) for item in tabs]
    hidden_tabs = [str(item[0]) for item in tabs if not item[1]]
    stored_tab_order = tab_order
    if factory_tabs is not None and tab_order == [str(item) for item in factory_tabs]:
        stored_tab_order = []
    profile = lp.with_layout(
        profile, key, lp.KIND_TABS, hidden=hidden_tabs, order=stored_tab_order,
    )

    button_order = [str(item[0]) for item in buttons]
    hidden_buttons = [str(item[0]) for item in buttons if not item[1]]
    stored_button_order = button_order
    if factory_buttons is not None and button_order == [
        str(item) for item in factory_buttons
    ]:
        stored_button_order = []
    profile = lp.with_layout(
        profile, key, lp.KIND_BUTTONS,
        hidden=hidden_buttons, order=stored_button_order,
    )
    profile = lp.with_slots(profile, key, dict(slots or {}))
    return profile


class LayoutDialog(QDialog):
    """Настройка разделов и кнопок окон."""

    def __init__(self, states: Sequence[Dict[str, Any]],
                 profile: Optional[Dict[str, Any]] = None,
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Интерфейс: разделы и кнопки")
        self.resize(720, 640)

        self._states: List[Dict[str, Any]] = [dict(state) for state in states]
        if profile is None:
            profile = self._profile_from_settings()
        self._profile: Dict[str, Any] = lp.normalize_layout(profile)
        #: Имя команды → место, выбранное оператором в этом сеансе.
        self._slots: Dict[str, str] = {}
        self._current_key: str = ""

        self._build_ui()
        self._load_windows()
        if self._states:
            self._select_window(0)

    # ── Данные ──
    @staticmethod
    def _profile_from_settings() -> Dict[str, Any]:
        """Текущая раскладка из настроек (битая — заводская)."""
        try:
            from core.settings_service import get_settings_service

            raw = get_settings_service().get(lp.LAYOUT_SETTINGS_KEY)
        except Exception as e:  # noqa: BLE001 — настройки не должны ронять диалог
            logger.warning("Раскладка: настройки не прочитаны (%s)", e)
            return lp.default_layout()
        return lp.normalize_layout(raw)

    def result_profile(self) -> Dict[str, Any]:
        """Итоговая раскладка (с уже сохранённым состоянием открытого окна)."""
        self._store_current_window()
        return lp.normalize_layout(self._profile)

    # ── Построение ──
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        top = QFormLayout()
        self.window_combo = QComboBox()
        self.window_combo.currentIndexChanged.connect(self._on_window_changed)
        top.addRow("Окно:", self.window_combo)
        root.addLayout(top)

        hint = QLabel(
            "Снятая галочка прячет раздел или кнопку — данные и действия "
            "остаются рабочими. Порядок меняется перетаскиванием или "
            "стрелками. Заводской вид возвращает «Сбросить это окно»."
        )
        hint.setWordWrap(True)
        root.addWidget(hint)

        lists = QHBoxLayout()
        lists.setSpacing(12)

        self.tabs_list = self._make_list("Разделы")
        self.buttons_list = self._make_list("Кнопки")
        self.buttons_list.currentItemChanged.connect(self._on_button_selected)

        tabs_box = QGroupBox("Разделы окна")
        tabs_layout = QVBoxLayout(tabs_box)
        tabs_layout.addWidget(self.tabs_list)
        tabs_buttons = QHBoxLayout()
        up_tabs = QPushButton("Вверх")
        up_tabs.clicked.connect(self._on_tab_up)
        down_tabs = QPushButton("Вниз")
        down_tabs.clicked.connect(self._on_tab_down)
        tabs_buttons.addWidget(up_tabs)
        tabs_buttons.addWidget(down_tabs)
        tabs_buttons.addStretch()
        tabs_layout.addLayout(tabs_buttons)

        buttons_box = QGroupBox("Кнопки окна")
        buttons_layout = QVBoxLayout(buttons_box)
        buttons_layout.addWidget(self.buttons_list)
        buttons_buttons = QHBoxLayout()
        up_buttons = QPushButton("Вверх")
        up_buttons.clicked.connect(self._on_button_up)
        down_buttons = QPushButton("Вниз")
        down_buttons.clicked.connect(self._on_button_down)
        buttons_buttons.addWidget(up_buttons)
        buttons_buttons.addWidget(down_buttons)
        buttons_buttons.addStretch()
        buttons_layout.addLayout(buttons_buttons)

        self.slot_combo = QComboBox()
        for slot in lp.SLOTS:
            self.slot_combo.addItem(SLOT_LABELS.get(slot, slot), slot)
        self.slot_combo.setEnabled(False)
        self.slot_combo.currentIndexChanged.connect(self._on_slot_changed)
        slot_row = QHBoxLayout()
        slot_row.addWidget(QLabel("Место выбранной кнопки:"))
        slot_row.addWidget(self.slot_combo, 1)
        buttons_layout.addLayout(slot_row)

        lists.addWidget(tabs_box, 1)
        lists.addWidget(buttons_box, 1)
        root.addLayout(lists, 1)

        bottom = QHBoxLayout()
        reset_button = QPushButton("Сбросить это окно")
        reset_button.clicked.connect(self._on_reset_window)
        bottom.addWidget(reset_button)

        export_button = QPushButton("Экспорт…")
        export_button.setToolTip("Сохранить раскладку в файл — можно перенести на другой компьютер")
        export_button.clicked.connect(self._on_export)
        bottom.addWidget(export_button)

        import_button = QPushButton("Импорт…")
        import_button.setToolTip("Загрузить раскладку из файла")
        import_button.clicked.connect(self._on_import)
        bottom.addWidget(import_button)
        bottom.addStretch()

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("Применить")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        bottom.addWidget(buttons)
        root.addLayout(bottom)

    @staticmethod
    def _make_list(title: str) -> QListWidget:
        """Список с галочками и перетаскиванием (без lambda в connect)."""
        widget = QListWidget()
        widget.setSelectionMode(QAbstractItemView.SingleSelection)
        widget.setDragDropMode(QAbstractItemView.InternalMove)
        widget.setDefaultDropAction(Qt.MoveAction)
        widget.setToolTip(title)
        return widget

    def _load_windows(self) -> None:
        """Заполняет выбор окна; окон без состояния не показывает."""
        self.window_combo.blockSignals(True)
        self.window_combo.clear()
        for state in self._states:
            key = str(state.get("key") or "")
            title = str(state.get("title") or key)
            self.window_combo.addItem(title, key)
        self.window_combo.blockSignals(False)
        has_windows = bool(self._states)
        self.window_combo.setEnabled(has_windows and len(self._states) > 1)

    # ── Окно / состояние ──
    def _state_by_key(self, key: str) -> Optional[Dict[str, Any]]:
        for state in self._states:
            if str(state.get("key") or "") == str(key):
                return state
        return None

    def _on_window_changed(self, index: int) -> None:
        """Выбрано другое окно: сохранить текущее и показать новое."""
        self._select_window(index)

    def _select_window(self, index: int) -> None:
        if index < 0:
            return
        self._store_current_window()
        key = self.window_combo.itemData(index) if index < self.window_combo.count() else ""
        state = self._state_by_key(str(key or ""))
        if state is None:
            return
        self._current_key = str(state.get("key") or "")
        self._fill_lists(state)

    def _fill_lists(self, state: Dict[str, Any]) -> None:
        """Показывает разделы и кнопки окна по текущему профилю."""
        key = self._current_key
        hidden_tabs = set(lp.hidden_ids(self._profile, key, lp.KIND_TABS))
        tab_order = lp.ordered_ids(
            [str(item[0]) for item in state.get("tabs") or []],
            lp.order_ids(self._profile, key, lp.KIND_TABS),
        )
        titles = {str(item[0]): str(item[1]) for item in state.get("tabs") or []}

        self.tabs_list.blockSignals(True)
        self.tabs_list.clear()
        for tab_id in tab_order:
            item = QListWidgetItem(titles.get(tab_id, tab_id))
            item.setData(Qt.UserRole, tab_id)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked if tab_id in hidden_tabs else Qt.Checked)
            self.tabs_list.addItem(item)
        self.tabs_list.blockSignals(False)

        hidden_buttons = set(lp.hidden_ids(self._profile, key, lp.KIND_BUTTONS))
        button_order = lp.ordered_ids(
            [str(item[0]) for item in state.get("buttons") or []],
            lp.order_ids(self._profile, key, lp.KIND_BUTTONS),
        )
        button_titles = {str(item[0]): str(item[1]) for item in state.get("buttons") or []}

        self.buttons_list.blockSignals(True)
        self.buttons_list.clear()
        for command_id in button_order:
            item = QListWidgetItem(button_titles.get(command_id, command_id))
            item.setData(Qt.UserRole, command_id)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(
                Qt.Unchecked if command_id in hidden_buttons else Qt.Checked
            )
            self.buttons_list.addItem(item)
        self.buttons_list.blockSignals(False)

        self._slots = dict(lp.slot_map(self._profile, key))
        self.slot_combo.setEnabled(self.buttons_list.count() > 0)
        self._sync_slot_combo()

    def _store_current_window(self) -> None:
        """Пишет текущее состояние списков в профиль (перед сменой окна)."""
        key = self._current_key
        if not key or not self.window_combo.count():
            return
        state = self._state_by_key(key) or {}
        tabs = self._list_state(self.tabs_list)
        buttons = self._list_state(self.buttons_list)
        if not tabs and not buttons:
            return
        # base=self._profile: настройки ДРУГИХ окон не теряются при
        # переключении в диалоге.
        self._profile = profile_from_lists(
            key,
            tabs=tabs,
            buttons=buttons,
            slots=self._slots,
            base=self._profile,
            factory_tabs=[str(item[0]) for item in state.get("tabs") or []],
            factory_buttons=[str(item[0]) for item in state.get("buttons") or []],
        )

    @staticmethod
    def _list_state(widget: QListWidget) -> List[Tuple[str, bool]]:
        """[(ключ, виден)] в порядке списка."""
        result: List[Tuple[str, bool]] = []
        for row in range(widget.count()):
            item = widget.item(row)
            command_id = str(item.data(Qt.UserRole) or "")
            if command_id:
                result.append((command_id, item.checkState() == Qt.Checked))
        return result

    # ── Место кнопки ──
    def _on_button_selected(self, current, _previous=None) -> None:
        self._sync_slot_combo()

    def _sync_slot_combo(self) -> None:
        command_id = self._selected_button_id()
        has_selection = bool(command_id)
        self.slot_combo.blockSignals(True)
        if has_selection:
            slot = self._slots.get(command_id, lp.SLOT_ACTIONS)
            index = self.slot_combo.findData(slot)
            self.slot_combo.setCurrentIndex(index if index >= 0 else 0)
        self.slot_combo.blockSignals(False)
        self.slot_combo.setEnabled(has_selection)

    def _selected_button_id(self) -> str:
        item = self.buttons_list.currentItem()
        return str(item.data(Qt.UserRole) or "") if item is not None else ""

    def _on_slot_changed(self, _index: int) -> None:
        command_id = self._selected_button_id()
        slot = str(self.slot_combo.currentData() or "")
        if command_id and slot in lp.SLOTS:
            self._slots[command_id] = slot

    # ── Перестановки ──
    def _on_tab_up(self) -> None:
        self._move_item(self.tabs_list, -1)

    def _on_tab_down(self) -> None:
        self._move_item(self.tabs_list, 1)

    def _on_button_up(self) -> None:
        self._move_item(self.buttons_list, -1)

    def _on_button_down(self) -> None:
        self._move_item(self.buttons_list, 1)

    @staticmethod
    def _move_item(widget: QListWidget, delta: int) -> None:
        row = widget.currentRow()
        target = row + delta
        if row < 0 or not (0 <= target < widget.count()):
            return
        item = widget.takeItem(row)
        widget.insertItem(target, item)
        widget.setCurrentRow(target)

    # ── Сброс и подтверждение ──
    def _on_reset_window(self) -> None:
        """Заводской вид текущего окна (удаляет его настройку из профиля)."""
        key = self._current_key
        if not key:
            return
        self._profile = lp.reset_window(self._profile, key)
        state = self._state_by_key(key)
        if state is not None:
            self._fill_lists(state)

    def _on_accept(self) -> None:
        self._store_current_window()
        self.accept()

    # ── Экспорт и импорт ──
    def export_profile(self, path: str) -> str:
        """
        Пишет раскладку в файл.

        :return: текст ошибки (пусто — сохранили).
        """
        try:
            with open(path, "w", encoding="utf-8", errors="strict") as handle:
                handle.write(lp.layout_to_json(self.result_profile()))
        except OSError as e:
            logger.warning("Раскладка: экспорт не удался (%s)", e)
            return f"Не удалось записать файл: {e}"
        return ""

    def import_profile(self, path: str) -> str:
        """
        Читает раскладку из файла и сразу показывает её в списках.

        Битый файл ничего не меняет: профиль остаётся прежним, оператору
        возвращается понятное сообщение.

        :return: текст ошибки (пусто — загрузили).
        """
        try:
            with open(path, "r", encoding="utf-8", errors="strict") as handle:
                text = handle.read()
        except OSError as e:
            logger.warning("Раскладка: импорт не прочитан (%s)", e)
            return f"Не удалось прочитать файл: {e}"

        profile, error = lp.layout_from_json(text)
        if error:
            return error
        self._store_current_window()
        self._profile = profile
        # Показываем загруженную раскладку БЕЗ обратной записи списков в
        # профиль: иначе _select_window перезаписал бы только что
        # прочитанный файл прежним состоянием списков.
        state = self._state_by_key(self._current_key)
        if state is not None:
            self._fill_lists(state)
        elif self._states:
            self._select_window(0)
        return ""

    def _on_export(self) -> None:
        """Диалог сохранения файла раскладки."""
        from PyQt5.QtWidgets import QFileDialog

        path, _filter = QFileDialog.getSaveFileName(
            self, "Сохранить раскладку", "раскладка-интерфейса.json",
            "JSON (*.json)",
        )
        if not path:
            return
        error = self.export_profile(path)
        if error:
            from PyQt5.QtWidgets import QMessageBox

            QMessageBox.warning(self, "Экспорт раскладки", error)

    def _on_import(self) -> None:
        """Диалог выбора файла раскладки."""
        from PyQt5.QtWidgets import QFileDialog, QMessageBox

        path, _filter = QFileDialog.getOpenFileName(
            self, "Открыть раскладку", "", "JSON (*.json)",
        )
        if not path:
            return
        error = self.import_profile(path)
        if error:
            QMessageBox.warning(self, "Импорт раскладки", error)


__all__ = ["LayoutDialog", "SLOT_LABELS", "profile_from_lists"]
