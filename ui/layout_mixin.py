#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Настраиваемая раскладка окна (UI-LAYOUT): общая часть для окон.

Что делает примесь
------------------
1. Читает профиль раскладки из настроек (``ui_layout``) и применяет его к
   уже построенному окну: скрывает/показывает разделы, переставляет пункты
   сайдбара, ставит кнопки в нужное место.
2. Даёт окну единый список «что можно настроить» (`layout_state`) для
   диалога «Интерфейс».
3. Создаёт НЕОБЯЗАТЕЛЬНЫЕ кнопки (например, «Создать договор» в шапке
   аренды): их нет в заводском виде, они появляются только если оператор
   добавил их в раскладку.

Чего примесь не делает
----------------------
Не пересоздаёт вкладки и не трогает данные: разделы остаются живыми
виджетами, форма собирается по-прежнему со всех вкладок, скрытая вкладка
просто не показывается.

Окно обязано задать три вещи (по умолчанию примесь выводит их из того, что
уже есть):
* ``_layout_window_key()`` — ключ профиля (значение ContractType);
* ``_layout_tab_ids()`` — ключ каждого раздела по порядку вкладок;
* ``_layout_slots()`` — место → раскладка окна (шапка, панель действий).
"""

import logging
from typing import Any, Dict, List, Optional, Tuple

from PyQt5.QtWidgets import QLayout, QPushButton

from ui import commands as command_registry
from ui import layout_profile as lp
from ui.layout_apply import apply_button_layout, apply_tab_layout

logger = logging.getLogger("ui.layout_mixin")


class LayoutCustomizationMixin:
    """Примесь: профиль раскладки, реестр кнопок окна, применение."""

    #: Ключ профиля; пусто — берётся CONTRACT_TYPE окна.
    LAYOUT_WINDOW_KEY: str = ""

    # ── Что окно сообщает о себе ──
    def _layout_window_key(self) -> str:
        """Ключ профиля для этого окна."""
        key = str(getattr(self, "LAYOUT_WINDOW_KEY", "") or "").strip()
        if key:
            return key
        return str(getattr(self, "CONTRACT_TYPE", "") or "").strip()

    def _layout_tab_ids(self) -> List[str]:
        """
        Ключ каждого раздела окна по порядку вкладок.

        Окно типов переопределяет: ключ — заголовок из TAB_CONFIGS.
        """
        titles = getattr(self, "TAB_CONFIGS", ()) or ()
        return [str(item[0]) for item in titles]

    def _layout_slots(self) -> Dict[str, QLayout]:
        """Место → раскладка окна. Переопределяет каждое окно."""
        return {}

    def _layout_tails(self) -> Dict[str, QPushButton]:
        """Кнопки, которые остаются последними в своём месте."""
        exit_button = getattr(self, "btn_exit", None)
        if isinstance(exit_button, QPushButton):
            return {"header": exit_button}
        return {}

    # ── Реестр кнопок окна ──
    def layout_buttons(self) -> Dict[str, QPushButton]:
        """Имя команды → кнопка окна (в порядке регистрации)."""
        buttons = getattr(self, "_layout_buttons", None)
        if not isinstance(buttons, dict):
            buttons = {}
            self._layout_buttons = buttons
        return buttons

    def register_layout_button(self, command_id: str, button: QPushButton) -> None:
        """Заявляет кнопку окна для раскладки."""
        if not command_id or not isinstance(button, QPushButton):
            return
        self.layout_buttons()[str(command_id)] = button

    # ── Профиль ──
    @staticmethod
    def _settings_service():
        """Сервис настроек (в тестах подменяется)."""
        from core.settings_service import get_settings_service

        return get_settings_service()

    def layout_profile(self) -> Dict[str, Any]:
        """
        Текущий профиль раскладки (уже нормализованный).

        Любая ошибка чтения настроек даёт заводскую раскладку: интерфейс не
        должен зависеть от того, что лежит в файле.
        """
        try:
            raw = self._settings_service().get(lp.LAYOUT_SETTINGS_KEY, None)
        except Exception as e:  # noqa: BLE001 — настройки не должны ронять окно
            logger.warning("Раскладка: настройки не прочитаны (%s) — заводская", e)
            return lp.default_layout()
        return lp.normalize_layout(raw)

    # ── Применение ──
    def apply_layout(self, profile: Optional[Dict[str, Any]] = None) -> None:
        """
        Применяет раскладку к окну: разделы, затем кнопки.

        Идемпотентно: повторный вызов с тем же профилем ничего не меняет.
        """
        window_key = self._layout_window_key()
        layout = lp.normalize_layout(profile) if profile is not None else self.layout_profile()

        tabs = getattr(self, "tabs", None)
        side_nav = getattr(self, "side_nav", None)
        tab_ids = list(self._layout_tab_ids())
        if tabs is not None and side_nav is not None and tab_ids:
            apply_tab_layout(
                tabs, side_nav,
                tab_ids=tab_ids,
                hidden=lp.hidden_ids(layout, window_key, lp.KIND_TABS),
                order=lp.order_ids(layout, window_key, lp.KIND_TABS),
            )

        self._create_optional_buttons(layout, window_key)
        slots = self._layout_slots()
        if slots:
            # «Интерфейс» не скрывается никогда: это единственная дорога
            # назад к настройке, которую оператор спрятал.
            hidden_buttons = [
                item for item in lp.hidden_ids(layout, window_key, lp.KIND_BUTTONS)
                if item != command_registry.LAYOUT_COMMAND_ID
            ]
            apply_button_layout(
                layouts=slots,
                buttons=self.layout_buttons(),
                hidden=hidden_buttons,
                order=lp.order_ids(layout, window_key, lp.KIND_BUTTONS),
                slots=lp.slot_map(layout, window_key),
                tail_widgets=self._layout_tails(),
            )

        logger.debug(
            "Раскладка окна %r применена: разделов=%s, кнопок=%s",
            window_key, len(tab_ids), len(self.layout_buttons()),
        )

    def _create_optional_buttons(self, layout: Dict[str, Any],
                                 window_key: str) -> None:
        """
        Создаёт кнопки, которых нет в заводском виде, если они в профиле.

        Профиль упоминает кнопку — она появляется в своём месте. Упоминание
        в списке скрытых тоже создаёт кнопку: оператор мог скрыть её, не
        удаляя из порядка.
        """
        mentioned = set(lp.order_ids(layout, window_key, lp.KIND_BUTTONS))
        mentioned.update(lp.hidden_ids(layout, window_key, lp.KIND_BUTTONS))
        mentioned.update(lp.slot_map(layout, window_key))
        if not mentioned:
            return

        slots = self._layout_slots()
        tails = self._layout_tails()
        for command_id in sorted(mentioned):
            if command_id in self.layout_buttons():
                continue
            item = command_registry.spec(window_key, command_id)
            if item is None or item.created_by_default:
                continue
            if not command_registry.handler_available(self, command_id):
                logger.debug(
                    "Раскладка: у окна %r нет метода для команды %r — пропуск",
                    window_key, command_id,
                )
                continue
            if self._create_command_button(item, slots, tails) is None:
                continue

    def _create_command_button(self, item: "command_registry.CommandSpec",
                               slots: Dict[str, QLayout],
                               tails: Dict[str, QPushButton]) -> Optional[QPushButton]:
        """Создаёт кнопку команды и ставит её в место по умолчанию."""
        slot = item.slot if item.slot in slots else ""
        if not slot:
            return None
        from ui import theme

        button = (
            theme.accent_button(item.title, tooltip=item.tooltip)
            if item.kind == command_registry.KIND_ACCENT
            else theme.secondary_button(item.title, tooltip=item.tooltip)
        )
        if item.icon:
            try:
                from ui.icons import action_icon

                button.setIcon(action_icon(item.icon))
            except Exception:  # noqa: BLE001 — иконка не критична
                logger.debug("Раскладка: иконка %r не загрузилась", item.icon)
        button.setProperty(command_registry.COMMAND_ID_PROPERTY, item.id)
        # Слот без lambda: команда читается у отправителя сигнала.
        button.clicked.connect(self._on_layout_command_clicked)
        from ui.layout_apply import _insert_at_tail

        _insert_at_tail(slots[slot], button, tails.get(slot))
        self.register_layout_button(item.id, button)
        logger.info("Раскладка: создана кнопка %r (%s)", item.id, item.title)
        return button

    # ── Обработчики ──
    def _on_layout_command_clicked(self) -> None:
        """Нажатие динамической кнопки: вызвать метод окна по имени команды."""
        # sender() есть только у QObject; у окон-заглушек в тестах его нет.
        get_sender = getattr(self, "sender", None)
        sender = get_sender() if callable(get_sender) else None
        command_id = sender.property(command_registry.COMMAND_ID_PROPERTY) if sender else ""
        item = command_registry.spec(self._layout_window_key(), str(command_id or ""))
        if item is None:
            logger.warning("Раскладка: нажата неизвестная команда %r", command_id)
            return
        handler = getattr(self, item.handler, None)
        if not callable(handler):
            logger.warning("Раскладка: у окна нет метода %r", item.handler)
            return
        handler()

    def _on_open_layout_settings(self) -> None:
        """
        Открывает диалог раскладки и сразу применяет результат.

        В диалоге участвуют ВСЕ открытые окна, которые умеют настраиваться:
        «Экспедиторство» и уже открытые окна типов (они прячутся, а не
        закрываются — значит, остаются в ``topLevelWidgets``). Настройка
        сохраняется в settings.json и применяется без перезапуска.
        """
        from ui.layout_dialog import LayoutDialog

        dialog = LayoutDialog(self._collect_layout_states(), parent=self)
        if not dialog.exec_():
            return
        profile = dialog.result_profile()
        self._save_layout_profile(profile)
        for window in self._windows_with_layout():
            try:
                window.apply_layout(profile)
            except Exception as e:  # noqa: BLE001 — одно окно не должно рвать другие
                logger.warning("Раскладка: окно не перестроилось (%s)", e)

    def _save_layout_profile(self, profile: Dict[str, Any]) -> bool:
        """Пишет профиль в настройки (без перезапуска программы)."""
        try:
            saved = self._settings_service().update({lp.LAYOUT_SETTINGS_KEY: profile})
        except Exception as e:  # noqa: BLE001
            logger.error("Раскладка: профиль не сохранён (%s)", e)
            return False
        if not saved:
            logger.warning("Раскладка: настройки не записаны на диск")
        return bool(saved)

    def _windows_with_layout(self) -> List[Any]:
        """
        Окна, которые умеют настраиваться: это окно и открытые окна типов.

        Порядок — по WINDOW_KEYS (сначала «Экспедиторство», затем типы),
        чтобы диалог не прыгал между запусками.
        """
        from PyQt5.QtWidgets import QApplication

        windows: List[Any] = []
        candidates = [self] + list(QApplication.topLevelWidgets())
        for widget in candidates:
            if not hasattr(widget, "layout_state") or not hasattr(widget, "apply_layout"):
                continue
            if not callable(getattr(widget, "layout_state", None)):
                continue
            if widget in windows:
                continue
            windows.append(widget)

        def sort_key(window: Any) -> Tuple[int, int]:
            key = ""
            try:
                key = str(window._layout_window_key())
            except Exception:  # noqa: BLE001
                key = ""
            position = lp.WINDOW_KEYS.index(key) if key in lp.WINDOW_KEYS else len(lp.WINDOW_KEYS)
            return (position, 0 if window is self else 1)

        return sorted(windows, key=sort_key)

    def _collect_layout_states(self) -> List[Dict[str, Any]]:
        """Состояние всех настраиваемых окон для диалога (по одному на ключ)."""
        states: List[Dict[str, Any]] = []
        seen = set()
        for window in self._windows_with_layout():
            try:
                for state in window.layout_state():
                    key = str(state.get("key") or "")
                    if not key or key in seen:
                        continue
                    seen.add(key)
                    states.append(state)
            except Exception as e:  # noqa: BLE001
                logger.warning("Раскладка: состояние окна не собрано (%s)", e)
        return states

    # ── Список для диалога ──
    def layout_state(self) -> List[Dict[str, Any]]:
        """
        Что можно настраивать в этом окне.

        :return: список окон: ``{"key": ..., "title": ..., "tabs": [...],
            "buttons": [...]}`` — по одному на окно, которое умеет
            настраиваться (у окна типов — оно само).
        """
        window_key = self._layout_window_key()
        tabs: List[Tuple[str, str]] = []
        tabs_widget = getattr(self, "tabs", None)
        for index, tab_id in enumerate(self._layout_tab_ids()):
            title = tab_id
            if tabs_widget is not None and index < tabs_widget.count():
                title = tabs_widget.tabText(index) or tab_id
            tabs.append((tab_id, title))

        buttons: List[Tuple[str, str]] = []
        for command_id, button in self.layout_buttons().items():
            title = button.text() if isinstance(button, QPushButton) else command_id
            buttons.append((command_id, str(title).replace("&", "")))

        return [{
            "key": window_key,
            "title": lp.WINDOW_TITLES.get(window_key, window_key),
            "tabs": tabs,
            "buttons": buttons,
        }]


__all__ = ["LayoutCustomizationMixin"]
