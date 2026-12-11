#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
UI-LAYOUT: применение раскладки к окну (ui/layout_apply.py + примесь).

Окно целиком здесь не строится (это дорого и требует базы): берётся
лёгкий каркас из тех же объектов — ``QTabWidget`` + ``SideNav`` + две
раскладки кнопок (шапка и панель действий). Примесь работает с ними так же,
как с настоящим окном.

Что проверяется
---------------
* заводская раскладка ничего не меняет (главное требование оператора:
  «чтобы всё работало как раньше»);
* скрытый раздел прячется, но остаётся живым виджетом с данными;
* порядок разделов меняется в САЙДБАРЕ, а страницы QTabWidget не
  переставляются (на них опираются сбор данных, зеркало и агент);
* кнопку можно скрыть, переставить и перенести в другое место;
* неизвестные ключи профиля игнорируются, повторное применение
  идемпотентно.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt5.QtCore import QObject  # noqa: E402
from PyQt5.QtWidgets import (  # noqa: E402
    QFrame, QHBoxLayout, QLabel, QPushButton, QTabWidget, QWidget,
)

from ui import layout_profile as lp  # noqa: E402
from ui.layout_mixin import LayoutCustomizationMixin  # noqa: E402
from ui.navigation import NAV_INDEX_PROPERTY, SideNav  # noqa: E402

TAB_TITLES = ("Перевозчик", "Водитель", "Тягач и полуприцеп",
              "Перевозимые авто", "Договор")
TAB_IDS = ("carrier", "driver", "trailer", "vehicles", "contract")


class _Harness(LayoutCustomizationMixin, QObject):
    """
    Мини-окно: вкладки, сайдбар, шапка и панель действий.

    Повторяет структуру настоящих окон: `tabs`, `side_nav`,
    `_header_layout`, `_action_layout`, зарегистрированные кнопки.
    Наследует QObject — иначе у окна нет `sender()`, а именно им слот
    динамической кнопки находит нажатую команду.
    """

    CONTRACT_TYPE = "perevozka"

    def __init__(self):
        QObject.__init__(self)
        # Корневой виджет держит рамки: без родителя Qt-объекты удаляются
        # сборщиком мусора вместе с локальными переменными конструктора.
        from PyQt5.QtWidgets import QVBoxLayout

        self.root = QWidget()
        outer = QVBoxLayout(self.root)

        self.tabs = QTabWidget()
        self.tabs.tabBar().setVisible(False)
        self.side_nav = SideNav("Разделы")
        outer.addWidget(self.side_nav)
        outer.addWidget(self.tabs)
        for title in TAB_TITLES:
            self.tabs.addTab(QWidget(), title)
            self.side_nav.add_item(title)
        # Как в настоящих окнах: пункт сайдбара переключает страницу.
        self.side_nav.navigate.connect(self.tabs.setCurrentIndex)

        self.header_frame = QFrame()
        self._header_layout = QHBoxLayout(self.header_frame)
        outer.addWidget(self.header_frame)
        self._header_layout.addWidget(QLabel("Договоры перевозки"))
        self._header_layout.addStretch()
        self.btn_create = QPushButton("Создать договор")
        self.btn_exit = QPushButton("Выход")
        self._header_layout.addWidget(self.btn_create)
        self._header_layout.addWidget(self.btn_exit)

        self.actions_frame = QFrame()
        self._action_layout = QHBoxLayout(self.actions_frame)
        outer.addWidget(self.actions_frame)
        self.btn_a = QPushButton("Распознать данные")
        self.btn_b = QPushButton("ЭТрН")
        self.btn_c = QPushButton("Журнал договоров")
        for button in (self.btn_a, self.btn_b, self.btn_c):
            self._action_layout.addWidget(button)
        self._action_layout.addStretch()

        self.register_layout_button("create_contract", self.btn_create)
        self.register_layout_button("recognize", self.btn_a)
        self.register_layout_button("etrn", self.btn_b)
        self.register_layout_button("journal", self.btn_c)

    # Методы, которые примесь ищет у окна.
    def _layout_tab_ids(self):
        return list(TAB_IDS)

    def _layout_slots(self):
        return {"header": self._header_layout, "actions": self._action_layout}

    def _layout_tails(self):
        return {"header": self.btn_exit}


@pytest.fixture
def window(qt_app):
    """Свежее окно-заглушка на каждый тест."""
    harness = _Harness()
    yield harness
    harness.tabs.deleteLater()


def _nav_titles(window) -> list:
    """Подписи пунктов сайдбара в порядке на экране."""
    return [TAB_TITLES[index] for index in window.side_nav.order()]


def _nav_visible(window) -> list:
    """Подписи пунктов, которые видны на экране (в порядке экрана)."""
    return [
        TAB_TITLES[index] for index in window.side_nav.order()
        if window.side_nav.button_for_tab(index).isVisibleTo(window.side_nav)
    ]


def _profile(window_key="perevozka", **kwargs):
    """Профиль с отличиями от заводского."""
    layout = lp.default_layout()
    for kind, values in kwargs.items():
        layout = lp.with_layout(layout, window_key, kind, **values)
    return layout


# ─────────────────────────────────────────────────────────────
# Заводская раскладка ничего не меняет
# ─────────────────────────────────────────────────────────────
def test_factory_layout_changes_nothing(window):
    before_nav = _nav_titles(window)
    before_tabs = [window.tabs.tabText(index) for index in range(window.tabs.count())]
    before_header = [
        window._header_layout.itemAt(index).widget()
        for index in range(window._header_layout.count())
    ]

    window.apply_layout(lp.default_layout())

    assert _nav_titles(window) == before_nav
    assert [window.tabs.tabText(i) for i in range(window.tabs.count())] == before_tabs
    assert [
        window._header_layout.itemAt(index).widget()
        for index in range(window._header_layout.count())
    ] == before_header
    for index in range(window.tabs.count()):
        assert window.tabs.isTabVisible(index)


def test_empty_profile_keeps_buttons_visible(window):
    window.apply_layout(lp.default_layout())
    assert window.btn_a.isVisibleTo(window._action_layout.parentWidget())
    assert window.btn_b.isVisibleTo(window._action_layout.parentWidget())


# ─────────────────────────────────────────────────────────────
# Разделы
# ─────────────────────────────────────────────────────────────
def test_hidden_tab_disappears_but_keeps_data(window):
    page = window.tabs.widget(3)
    page.setProperty("marker", "данные перевозимых авто")

    window.apply_layout(_profile(tabs={"hidden": ["vehicles"]}))

    assert window.tabs.isTabVisible(3) is False
    # Страница осталась живым виджетом с данными и прежним родителем.
    assert page.property("marker") == "данные перевозимых авто"
    assert window.tabs.widget(3) is page


def test_hidden_tab_hides_its_nav_item(window):
    window.apply_layout(_profile(tabs={"hidden": ["driver"]}))
    button = window.side_nav.button_for_tab(1)
    assert button is not None
    assert button.isVisibleTo(window.side_nav) is False


def test_tab_order_changes_sidebar_not_tabs(window):
    window.apply_layout(_profile(tabs={"order": ["contract", "driver"]}))

    # Сайдбар: профиль первый, остальные — как было.
    assert _nav_titles(window)[:2] == ["Договор", "Водитель"]
    # Страницы QTabWidget остались в заводском порядке: индексы стабильны.
    assert window.tabs.tabText(0) == "Перевозчик"
    assert window.tabs.tabText(4) == "Договор"


def test_nav_click_still_opens_right_page_after_reorder(window):
    window.apply_layout(_profile(tabs={"order": ["contract", "carrier"]}))
    first_index = window.side_nav.order()[0]
    assert TAB_TITLES[first_index] == "Договор"
    first_button = window.side_nav.button_for_tab(first_index)
    assert first_button is not None

    # Нажатие сообщает номер РАЗДЕЛА (а не позицию кнопки).
    first_button.click()
    assert window.tabs.currentIndex() == TAB_IDS.index("contract")


def test_hidden_current_tab_switches_to_first_visible(window):
    window.tabs.setCurrentIndex(0)
    window.apply_layout(_profile(tabs={"hidden": ["carrier"]}))
    assert window.tabs.isTabVisible(0) is False
    assert window.tabs.currentIndex() == 1


def test_unknown_tab_key_is_ignored(window):
    window.apply_layout(_profile(tabs={"hidden": ["нет-такой"], "order": ["нет-такой"]}))
    for index in range(window.tabs.count()):
        assert window.tabs.isTabVisible(index)
    assert _nav_titles(window) == list(TAB_TITLES)


def test_tab_layout_of_other_window_does_not_touch_this_one(window):
    window.apply_layout(_profile("arenda_ts", tabs={"hidden": ["driver"]}))
    for index in range(window.tabs.count()):
        assert window.tabs.isTabVisible(index)


def test_all_tabs_hidden_keeps_first_visible(window):
    """Скрыть все разделы нельзя: окно осталось бы без выхода к настройке."""
    window.tabs.setCurrentIndex(3)
    window.apply_layout(_profile(tabs={"hidden": list(TAB_IDS)}))
    visible = [index for index in range(window.tabs.count()) if window.tabs.isTabVisible(index)]
    assert visible == [0]
    assert window.tabs.currentIndex() == 0
    assert window.side_nav.button_for_tab(0).isVisibleTo(window.side_nav) is True


# ─────────────────────────────────────────────────────────────
# Кнопки
# ─────────────────────────────────────────────────────────────
def test_hidden_button_disappears(window):
    parent = window._action_layout.parentWidget()
    window.apply_layout(_profile(buttons={"hidden": ["journal"]}))
    assert window.btn_c.isVisibleTo(parent) is False
    assert window.btn_a.isVisibleTo(parent) is True


def test_button_order_changes(window):
    window.apply_layout(_profile(buttons={"order": ["journal", "recognize"]}))
    ordered = [
        window._action_layout.itemAt(index).widget()
        for index in range(window._action_layout.count())
    ]
    assert ordered[:2] == [window.btn_c, window.btn_a]
    assert window.btn_b in ordered


def test_button_moves_to_header_before_exit(window):
    layout = lp.with_slot(
        lp.default_layout(), "perevozka", "etrn", lp.SLOT_HEADER,
    )
    window.apply_layout(layout)

    header_items = [
        window._header_layout.itemAt(index).widget()
        for index in range(window._header_layout.count())
    ]
    assert window.btn_b in header_items
    assert header_items.index(window.btn_b) == header_items.index(window.btn_exit) - 1
    assert window._action_layout.indexOf(window.btn_b) == -1


def test_button_move_and_order_together(window):
    layout = lp.with_slot(
        lp.default_layout(), "perevozka", "journal", lp.SLOT_HEADER,
    )
    layout = lp.with_layout(
        layout, "perevozka", lp.KIND_BUTTONS,
        order=["journal", "create_contract", "etrn"],
    )
    window.apply_layout(layout)

    header_items = [
        window._header_layout.itemAt(index).widget()
        for index in range(window._header_layout.count())
    ]
    # Кнопка создаётся перед «Выходом», а «Создать договор» — по порядку.
    assert header_items.index(window.btn_c) < header_items.index(window.btn_exit)
    assert header_items.index(window.btn_create) < header_items.index(window.btn_exit)
    assert header_items.index(window.btn_c) < header_items.index(window.btn_create)
    assert window.btn_exit is header_items[-1]


def test_apply_is_idempotent(window):
    layout = _profile(tabs={"hidden": ["vehicles"]}, buttons={"hidden": ["journal"]})
    window.apply_layout(layout)
    first_nav = _nav_titles(window)
    window.apply_layout(layout)
    window.apply_layout(layout)
    assert _nav_titles(window) == first_nav
    assert window.tabs.isTabVisible(3) is False


def test_layout_button_cannot_be_hidden(qt_app):
    """«Интерфейс» — дорога назад к настройке, её скрыть нельзя."""
    class _WithLayoutButton(_Harness):
        def __init__(self):
            super().__init__()
            self.btn_layout = QPushButton("Интерфейс")
            self._action_layout.addWidget(self.btn_layout)
            self.register_layout_button("layout", self.btn_layout)

    harness = _WithLayoutButton()
    layout = _profile(buttons={"hidden": ["layout"]})
    harness.apply_layout(layout)
    assert harness.btn_layout.isVisibleTo(harness.actions_frame) is True
    harness.tabs.deleteLater()


# ─────────────────────────────────────────────────────────────
# Профиль из настроек и сохранение
# ─────────────────────────────────────────────────────────────
class _SettingsStub:
    """Сервис настроек с одним значением (вместо файла)."""

    def __init__(self, value):
        self.value = value
        self.saved = []

    def get(self, key, default=None):
        if key == lp.LAYOUT_SETTINGS_KEY:
            return self.value
        return default

    def update(self, values, save=True):
        self.saved.append(dict(values))
        return True


def test_layout_profile_reads_settings(window, monkeypatch):
    stub = _SettingsStub({"windows": {"perevozka": {"tabs": {"hidden": ["driver"]}}}})
    monkeypatch.setattr(type(window), "_settings_service", staticmethod(lambda: stub))
    profile = window.layout_profile()
    assert lp.hidden_ids(profile, "perevozka", lp.KIND_TABS) == ["driver"]


def test_broken_settings_give_factory_layout(window, monkeypatch):
    class _Broken:
        def get(self, *args, **kwargs):
            raise OSError("файл настроек недоступен")

    monkeypatch.setattr(type(window), "_settings_service", staticmethod(lambda: _Broken()))
    assert lp.is_default(window.layout_profile())
    # И применение не падает.
    window.apply_layout()


def test_save_layout_profile_writes_settings(window, monkeypatch):
    stub = _SettingsStub(None)
    monkeypatch.setattr(type(window), "_settings_service", staticmethod(lambda: stub))
    profile = _profile(tabs={"hidden": ["driver"]})
    assert window._save_layout_profile(profile) is True
    assert stub.saved
    assert lp.LAYOUT_SETTINGS_KEY in stub.saved[0]


# ─────────────────────────────────────────────────────────────
# Состояние для диалога
# ─────────────────────────────────────────────────────────────
def test_layout_state_lists_tabs_and_buttons(window):
    state = window.layout_state()
    assert len(state) == 1
    entry = state[0]
    assert entry["key"] == "perevozka"
    assert entry["title"] == "Экспедиторство"
    assert [tab_id for tab_id, _title in entry["tabs"]] == list(TAB_IDS)
    assert [command for command, _title in entry["buttons"]] == [
        "create_contract", "recognize", "etrn", "journal",
    ]
    assert dict(entry["buttons"])["create_contract"] == "Создать договор"


def test_layout_state_title_of_tab_comes_from_widget(window):
    state = window.layout_state()
    titles = dict(state[0]["tabs"])
    assert titles["driver"] == "Водитель"


# ─────────────────────────────────────────────────────────────
# Динамическая кнопка (необязательная команда)
# ─────────────────────────────────────────────────────────────
def test_optional_button_is_not_created_by_default(window):
    window.apply_layout(lp.default_layout())
    assert "layout" not in window.layout_buttons()


def test_optional_button_is_created_when_profile_mentions_it(qt_app):
    class _WindowWithHandler(_Harness):
        CONTRACT_TYPE = "arenda_ts"

        def __init__(self):
            super().__init__()
            self.opened = 0

        def _layout_tab_ids(self):
            return list(TAB_IDS)

        def _on_open_layout_settings(self):
            self.opened += 1

    harness = _WindowWithHandler()
    layout = lp.with_layout(
        lp.default_layout(), "arenda_ts", lp.KIND_BUTTONS, order=["layout"],
    )
    harness.apply_layout(layout)

    assert "layout" in harness.layout_buttons()
    button = harness.layout_buttons()["layout"]
    assert button.text() == "Интерфейс"
    button.click()
    assert harness.opened == 1
    harness.tabs.deleteLater()
