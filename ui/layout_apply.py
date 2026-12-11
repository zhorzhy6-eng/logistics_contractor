#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Применение раскладки к живому окну (UI-LAYOUT): Qt-слой.

Здесь только техника: скрыть/показать раздел, переставить пункты в
сайдбаре, перенести и переставить кнопки. Решение «что именно скрыто»
принимает профиль (ui/layout_profile.py), а «какие это кнопки» —
реестр команд (ui/commands.py).

Три правила, из-за которых этот модуль выглядит осторожно
---------------------------------------------------------
1. **Ничего не пересоздаётся.** Вкладки и кнопки остаются теми же
   объектами со своими сигналами: меняется только видимость и позиция.
   Пересоздание ломало бы ссылки вкладок, тесты и агентские инструменты.
2. **Заводская раскладка = код.** Пустой профиль ничего не трогает; все
   функции при пустых списках ведут себя как «ничего не делать».
3. **Скрытый раздел сохраняет данные.** ``QTabWidget.setTabVisible``
   прячет страницу, но виджет живёт: поля, сигналы и ``get_data`` работают
   как раньше (договор собирается со всех вкладок, даже скрытых).
"""

import logging
from typing import Dict, Iterable, List, Optional, Sequence

from PyQt5.QtWidgets import QLayout, QPushButton, QTabWidget

from ui.navigation import NAV_INDEX_PROPERTY, SideNav

logger = logging.getLogger("ui.layout_apply")


# ─────────────────────────────────────────────────────────────
# Разделы (вкладки + сайдбар)
# ─────────────────────────────────────────────────────────────
def tab_ids_for_titles(titles: Sequence[str]) -> List[str]:
    """
    Ключи разделов для окон типов: ключ — заголовок вкладки из TAB_CONFIGS.

    Заголовок стабилен внутри версии окна и не зависит от порядка; если
    заголовок переименуют, старая запись профиля просто перестанет
    находиться (раздел вернётся в заводское состояние).
    """
    return [str(title) for title in titles]


def apply_tab_layout(
    tabs: QTabWidget,
    side_nav: SideNav,
    *,
    tab_ids: Sequence[str],
    hidden: Iterable[str] = (),
    order: Iterable[str] = (),
) -> None:
    """
    Применяет раскладку разделов к окну.

    :param tabs: виджет вкладок окна (страницы в заводском порядке).
    :param side_nav: боковая навигация, построенная по тем же индексам.
    :param tab_ids: ключ раздела для каждого индекса вкладки.
    :param hidden: скрытые ключи.
    :param order: предпочтительный порядок ключей (может быть неполным).
    """
    ids = list(tab_ids)
    hidden_set = {str(item) for item in hidden}
    count = min(len(ids), tabs.count())
    if count <= 0:
        return

    # 1. Видимость: и страница, и пункт навигации.
    for index in range(count):
        visible = ids[index] not in hidden_set
        _set_tab_visible(tabs, index, visible)
        side_nav.set_item_visible(index, visible)

    # 2. Порядок пунктов сайдбара. Сам QTabWidget не переставляем: порядок
    #    страниц читают сборщики данных, зеркало и инструменты агента,
    #    а на экране виден только сайдбар (верхние ярлыки скрыты).
    preferred = [str(item) for item in order]
    by_id = {ids[index]: index for index in range(count)}
    desired: List[int] = []
    for item in preferred:
        index = by_id.get(item)
        if index is not None and index not in desired:
            desired.append(index)
    for index in range(count):
        if index not in desired:
            desired.append(index)
    side_nav.set_item_order(desired)

    # 3. Текущий раздел не должен оказаться скрытым.
    _ensure_visible_current(tabs, side_nav, ids, hidden_set)
    side_nav.set_current_index(tabs.currentIndex())


def _set_tab_visible(tabs: QTabWidget, index: int, visible: bool) -> None:
    """
    Прячет/показывает страницу, не удаляя её.

    ``setTabVisible`` появился в Qt 5.15; на старом Qt есть только
    ``setTabEnabled`` — тогда скрываем через него (поведение программы не
    зависит от видимости страницы).
    """
    set_visible = getattr(tabs, "setTabVisible", None)
    if callable(set_visible):
        set_visible(index, visible)
        return
    tabs.setTabEnabled(index, visible)


def _ensure_visible_current(tabs: QTabWidget, side_nav: SideNav,
                            ids: Sequence[str],
                            hidden_set: Iterable[str]) -> None:
    """Если текущий раздел скрыт — переключаемся на первый видимый."""
    hidden = {str(item) for item in hidden_set}
    current = tabs.currentIndex()
    if 0 <= current < len(ids) and ids[current] not in hidden:
        return
    for index, item in enumerate(ids):
        if item not in hidden:
            tabs.setCurrentIndex(index)
            return
    if ids:
        # Оператор скрыл ВСЕ разделы: пустое окно без разделов — тупик, из
        # которого он сам не выберется. Показываем и выбираем первый раздел.
        logger.warning(
            "Раскладка: скрыты все разделы окна — показываю первый %r", ids[0]
        )
        _set_tab_visible(tabs, 0, True)
        side_nav.set_item_visible(0, True)
        tabs.setCurrentIndex(0)


# ─────────────────────────────────────────────────────────────
# Кнопки
# ─────────────────────────────────────────────────────────────
def apply_button_layout(
    *,
    layouts: Dict[str, QLayout],
    buttons: Dict[str, QPushButton],
    hidden: Iterable[str] = (),
    order: Iterable[str] = (),
    slots: Optional[Dict[str, str]] = None,
    tail_widgets: Optional[Dict[str, QPushButton]] = None,
) -> None:
    """
    Ставит кнопки в нужное место, задаёт порядок и видимость.

    :param layouts: место → раскладка окна (`{"header": ..., "actions": ...}`).
    :param buttons: имя команды → кнопка (уже созданная окном).
    :param hidden: имена скрытых команд.
    :param order: предпочтительный порядок имён.
    :param slots: имя команды → место (переопределение заводского места).
    :param tail_widgets: кнопки, которые остаются в КОНЦЕ места и в порядок
        не входят (например, «Выход» в шапке).
    """
    if not buttons or not layouts:
        return

    hidden_set = {str(item) for item in hidden}
    slot_overrides = dict(slots or {})
    tails = dict(tail_widgets or {})

    # 1. Перенос между местами.
    current_slot = _button_slots(layouts, buttons)
    for command_id, button in buttons.items():
        target = str(slot_overrides.get(command_id) or current_slot.get(command_id) or "")
        source = current_slot.get(command_id) or ""
        if target in layouts and source and target != source:
            layouts[source].removeWidget(button)
            _insert_at_tail(layouts[target], button, tails.get(target))
            current_slot[command_id] = target

    # 2. Порядок внутри каждого места.
    preferred = [str(item) for item in order]
    for slot, layout in layouts.items():
        in_slot = [
            command_id for command_id in buttons
            if current_slot.get(command_id) == slot
        ]
        desired = _desired_order(in_slot, preferred)
        _reorder_in_layout(layout, [buttons[item] for item in desired],
                           tails.get(slot))

    # 3. Видимость.
    for command_id, button in buttons.items():
        button.setVisible(command_id not in hidden_set)


def _desired_order(available: Sequence[str], preferred: Sequence[str]) -> List[str]:
    """Порядок внутри одного места: по профилю, затем остальные как было."""
    result = [item for item in preferred if item in available]
    for item in available:
        if item not in result:
            result.append(item)
    return result


def _button_slots(layouts: Dict[str, QLayout],
                  buttons: Dict[str, QPushButton]) -> Dict[str, str]:
    """Существующее место каждой кнопки (по факту, а не по профилю)."""
    result: Dict[str, str] = {}
    for command_id, button in buttons.items():
        for slot, layout in layouts.items():
            if layout.indexOf(button) >= 0:
                result[command_id] = slot
                break
    return result


def _tail_index(layout: QLayout, tail: Optional[QPushButton] = None) -> int:
    """
    Куда вставлять кнопки этого места: перед «хвостом» и тянущимися
    распорками в конце.

    Шапка: хвост — «Выход», он остаётся крайним правым. Панель действий:
    хвоста-кнопки нет, но в конце стоит растяжка (addStretch) — кнопки
    должны встать ПЕРЕД ней, иначе они «прыгают» вправо и меняют вид окна.
    """
    if tail is not None:
        tail_index = layout.indexOf(tail)
        if tail_index >= 0:
            # Кнопки встают ПЕРЕД хвостом: в шапке это «Выход», он остаётся
            # крайним правым, а кнопки — слева от него.
            return tail_index
    index = layout.count()
    while index > 0:
        item = layout.itemAt(index - 1)
        if item is None or item.widget() is not None:
            break
        index -= 1
    return index


def _insert_at_tail(layout: QLayout, widget: QPushButton,
                    tail: Optional[QPushButton] = None) -> None:
    """Вставляет кнопку в место: перед «хвостом» и распорками в конце."""
    layout.insertWidget(_tail_index(layout, tail), widget)


def _reorder_in_layout(layout: QLayout, widgets: Sequence[QPushButton],
                       tail: Optional[QPushButton] = None) -> None:
    """
    Переставляет кнопки места в заданном порядке, не трогая остальные
    элементы (заголовки, растяжки, селектор типа).
    """
    present = [widget for widget in widgets if layout.indexOf(widget) >= 0]
    if len(present) < 2:
        return

    # Индекс считается ПОСЛЕ удаления: иначе он указывает на позицию в
    # старом списке элементов, а он уже сдвинулся.
    for widget in present:
        layout.removeWidget(widget)
    base = _tail_index(layout, tail)
    for offset, widget in enumerate(present):
        layout.insertWidget(base + offset, widget)


__all__ = [
    "apply_button_layout", "apply_tab_layout", "tab_ids_for_titles",
    "NAV_INDEX_PROPERTY",
]
