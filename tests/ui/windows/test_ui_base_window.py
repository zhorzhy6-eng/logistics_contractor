#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты базового окна типа договора (ui/windows/base_window.py, ЭТАП 2C).

Каркас окна проверяется на подклассе с двумя вкладками: разметка вкладок
из TAB_CONFIGS, синхронизация сайдбара, селектор типа в шапке, кнопка
«Выход», заглушки действий и поведение закрытия (hide, а не уничтожение).

Qt — в offscreen-режиме.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt5.QtWidgets import QApplication, QMessageBox, QWidget  # noqa: E402

import ui.windows.base_window as base_window_module  # noqa: E402
from core.contracts.picker_order import picker_items, picker_title  # noqa: E402
from core.mirror import MirrorPlan  # noqa: E402
from ui.windows.base_window import (  # noqa: E402
    MIRROR_BUTTON_TITLE,
    MIRROR_SOURCE_PROPERTY,
    BaseContractWindow,
    clear_source_windows,
    find_source_window,
    register_source_window,
)

#: Ключ типа для окна-двойника. Клиентский тип берётся, только если он есть
#: в реестре (подключена приватная часть): селектор показывает ТОЛЬКО
#: зарегистрированные типы, и на незарегистрированный ключ он не встанет.
#: Без приватной части остаётся публичное «Экспедиторство» — каркас окна
#: от ключа типа не зависит, поэтому тест проверяет то же самое.
DEMO_TYPE = "formika" if "formika" in dict(picker_items()) else "perevozka"


class DemoWindow(BaseContractWindow):
    """Подкласс для тестов: две вкладки, как у настоящих окон типов."""

    CONTRACT_TYPE = DEMO_TYPE
    WINDOW_TITLE = "Тестовое окно"
    TAB_CONFIGS = [
        ("Заказчик", "customer.svg"),
        ("Груз", "contract.svg"),
    ]


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def messages(monkeypatch):
    """Перехватывает QMessageBox.information: список показанных текстов."""
    shown = []

    def fake_information(parent, title, text, *args, **kwargs):
        shown.append((title, text))
        return QMessageBox.Ok

    monkeypatch.setattr(QMessageBox, "information", staticmethod(fake_information))
    return shown


@pytest.fixture
def window(qt_app, messages):
    win = DemoWindow()
    win.show()
    yield win
    win.force_close()


# ─────────────────────────────────────────────────────────────
# Разметка окна
# ─────────────────────────────────────────────────────────────

def test_tabs_follow_tab_configs(window):
    assert window.tabs.count() == 2
    assert window.tab_titles() == ["Заказчик", "Груз"]


def test_side_nav_matches_tabs(window):
    assert window.side_nav.count() == 2
    assert window.side_nav.item_text(0) == "Заказчик"
    assert window.side_nav.item_text(1) == "Груз"


def test_side_nav_switches_tabs(window):
    window.side_nav.buttons()[1].click()

    assert window.tabs.currentIndex() == 1
    assert window.side_nav.current_index() == 1


def test_programmatic_tab_change_highlights_side_nav(window):
    window.tabs.setCurrentIndex(0)

    assert window.side_nav.current_index() == 0


def test_window_title_comes_from_subclass(window):
    """Название из подкласса ГЛАВНЕЕ подписи типа из списка типов."""
    assert window.windowTitle() == "Тестовое окно"
    assert window.windowTitle() != picker_title(DEMO_TYPE)


def test_every_tab_has_action_panel(window):
    for index in range(window.tabs.count()):
        tab = window.tabs.widget(index)
        assert tab.btn_create_contract.parent() is not None
        assert tab.btn_clear_form.parent() is not None
        assert tab.btn_recognize.parent() is not None


# ─────────────────────────────────────────────────────────────
# Селектор типа договора в шапке
# ─────────────────────────────────────────────────────────────

def test_selector_shows_current_type(window):
    assert window.selector.current_type() == DEMO_TYPE
    # Подпись пункта берётся из списка типов: с приватной частью — рабочее
    # название клиентского типа, без неё — название «Экспедиторства».
    assert window.selector.combo.currentText() == picker_title(DEMO_TYPE)


def test_selector_selection_emits_switch_request(qt_app, messages):
    win = DemoWindow()
    other = next((k for k in win.selector.keys() if k != DEMO_TYPE), None)
    if other is None:
        win.force_close()
        pytest.skip("в списке типов только один пункт: нет приватной части")

    collected = []
    win.switch_to_type_requested.connect(collected.append)
    try:
        win.selector.combo.setCurrentIndex(win.selector.keys().index(other))
        assert collected == [other]
    finally:
        win.force_close()


def test_programmatic_selector_change_does_not_emit(qt_app, messages):
    win = DemoWindow()
    collected = []
    win.switch_to_type_requested.connect(collected.append)
    try:
        win.selector.set_current_type("perevozka")
        assert collected == []
        assert win.selector.current_type() == "perevozka"
    finally:
        win.force_close()


# ─────────────────────────────────────────────────────────────
# Кнопка «Выход»
# ─────────────────────────────────────────────────────────────

def test_exit_button_exists_in_header(window):
    assert window.btn_exit.parent() is not None
    assert window.btn_exit.text() == "Выход"
    assert window.btn_exit.objectName() == "secondary"


def test_exit_button_emits_exit_request(qt_app, messages):
    win = DemoWindow()
    collected = []
    win.exit_requested.connect(lambda: collected.append(True))
    try:
        win.btn_exit.click()
        assert collected == [True]
    finally:
        win.force_close()


# ─────────────────────────────────────────────────────────────
# Заглушки действий
# ─────────────────────────────────────────────────────────────

def test_create_contract_button_shows_placeholder(window, messages):
    tab = window.tabs.widget(0)
    tab.btn_create_contract.click()

    assert len(messages) == 1
    _title, text = messages[0]
    assert picker_title(DEMO_TYPE) in text
    assert "разработке" in text or "следующих версиях" in text


def test_clear_button_shows_placeholder(window, messages):
    tab = window.tabs.widget(1)
    tab.btn_clear_form.click()

    assert len(messages) == 1
    _title, text = messages[0]
    assert picker_title(DEMO_TYPE) in text


def test_recognize_button_calls_prompt_lookup(window, monkeypatch, messages):
    calls = []

    def fake_get_prompt(contract_type):
        calls.append(contract_type)
        return None

    monkeypatch.setattr(base_window_module, "get_prompt", fake_get_prompt)

    tab = window.tabs.widget(0)
    tab.btn_recognize.click()

    assert calls == [DEMO_TYPE]
    assert len(messages) == 1
    assert "ещё не написан" in messages[0][1]


def test_recognize_reports_existing_prompt(window, monkeypatch, messages):
    monkeypatch.setattr(base_window_module, "get_prompt", lambda _t: "текст промпта")

    window.tabs.widget(0).btn_recognize.click()

    assert "Промпт: задан" in messages[0][1]


# ─────────────────────────────────────────────────────────────
# Закрытие окна
# ─────────────────────────────────────────────────────────────

def test_close_hides_window_without_destroying_it(qt_app, messages):
    win = DemoWindow()
    win.show()

    win.close()

    # окно живо (обращение к нему не падает), но скрыто
    assert win.isVisible() is False
    assert win.tabs.count() == 2
    assert win.selector.current_type() == DEMO_TYPE

    win.force_close()


def test_force_close_really_closes_window(qt_app, messages):
    win = DemoWindow()
    win.show()

    win.force_close()

    assert win.isVisible() is False
    assert getattr(win, "_force_close", False) is True


def test_base_window_declares_required_signals(qt_app, messages):
    win = DemoWindow()
    try:
        assert hasattr(win, "switch_to_type_requested")
        assert hasattr(win, "exit_requested")
        # сигналы можно подключать — значит, это настоящие pyqtSignal
        win.switch_to_type_requested.connect(lambda _key: None)
        win.exit_requested.connect(lambda: None)
    finally:
        win.force_close()


def test_unknown_contract_type_does_not_break_window(qt_app, messages):
    class BrokenWindow(BaseContractWindow):
        CONTRACT_TYPE = "unknown_type"

    win = BrokenWindow()
    try:
        assert win.windowTitle() == "unknown_type"
        assert win.tabs.count() == 0
    finally:
        win.force_close()


# ─────────────────────────────────────────────────────────────
# Зеркало машин: список строк раскладывается через fill_mirror_data
# ─────────────────────────────────────────────────────────────

class _RowsTab(QWidget):
    """Заглушка вкладки, которая умеет ДОПОЛНЯТЬ строки по ключу."""

    def __init__(self):
        super().__init__()
        self.data = {"vehicles": []}
        self.calls = []

    def get_data(self):
        return {"vehicles": [dict(row) for row in self.data.get("vehicles") or []]}

    def fill_data(self, payload):
        self.calls.append(("fill_data", dict(payload)))
        self.data = dict(payload)

    def fill_mirror_data(self, payload, *, overwrite=True):
        self.calls.append(("fill_mirror_data", dict(payload), overwrite))
        rows = list(self.data.get("vehicles") or [])
        if overwrite:
            rows = list(payload.get("vehicles") or [])
        else:
            known = {row.get("vin") for row in rows}
            rows += [
                row for row in payload.get("vehicles") or []
                if row.get("vin") not in known
            ]
        self.data = {"vehicles": rows}


class _PlainTab(QWidget):
    """Заглушка вкладки без fill_mirror_data: обычный fill_data."""

    def __init__(self):
        super().__init__()
        self.data: dict = {}
        self.calls = []

    def get_data(self):
        return dict(self.data)

    def fill_data(self, payload):
        self.calls.append(dict(payload))
        self.data.update(payload)


class _RowWindow(BaseContractWindow):
    """Окно-цель с одной вкладкой-списком строк."""

    CONTRACT_TYPE = DEMO_TYPE
    WINDOW_TITLE = "Тестовое окно (строки)"
    TAB_CONFIGS = [("Груз", "contract.svg")]
    _TAB_KEYS = ("cargo_tab",)

    def __init__(self):
        self._tab = _RowsTab()
        super().__init__()

    def _make_tab(self, title, icon_key):
        return self._tab


class _PlainWindow(BaseContractWindow):
    """Окно-цель с обычной вкладкой (без построчного слияния)."""

    CONTRACT_TYPE = DEMO_TYPE
    WINDOW_TITLE = "Тестовое окно (поля)"
    TAB_CONFIGS = [("Заказчик", "customer.svg")]
    _TAB_KEYS = ("customer_tab",)

    def __init__(self, data=None):
        self._tab = _PlainTab()
        self._tab.data = dict(data or {})
        super().__init__()

    def _make_tab(self, title, icon_key):
        return self._tab


def _rows_plan(rows):
    return MirrorPlan(tabs={"cargo_tab": {"vehicles": [dict(row) for row in rows]}})


def test_mirror_uses_fill_mirror_data_for_row_lists(qt_app, messages):
    """Вкладка со списком строк получает кусок плана своим методом."""
    win = _RowWindow()
    try:
        win.apply_mirror_plan(_rows_plan([{"vin": "V1"}]), overwrite_existing=False)

        assert win._tab.calls == [
            ("fill_mirror_data", {"vehicles": [{"vin": "V1"}]}, False)
        ]
        assert win._tab.data == {"vehicles": [{"vin": "V1"}]}
    finally:
        win.force_close()


def test_filled_row_list_is_not_dropped_in_keep_mode(qt_app, messages):
    """
    В режиме «не перезаписывать» список строк не выбрасывается целиком.

    Поле «vehicles» целиком непустое, но вкладка умеет дополнить список:
    ей отдаются все строки плана, иначе новая машина не появилась бы.
    """
    win = _RowWindow()
    win._tab.data = {"vehicles": [{"vin": "OLD"}]}
    try:
        win.apply_mirror_plan(
            _rows_plan([{"vin": "OLD"}, {"vin": "NEW"}]), overwrite_existing=False
        )

        _, payload, overwrite = win._tab.calls[0]
        assert overwrite is False
        assert [row["vin"] for row in payload["vehicles"]] == ["OLD", "NEW"]
        assert [row["vin"] for row in win._tab.data["vehicles"]] == ["OLD", "NEW"]
    finally:
        win.force_close()


def test_plain_tab_in_keep_mode_gets_only_empty_fields(qt_app, messages):
    """Обычная вкладка в режиме «не перезаписывать» сохраняет заполненное."""
    win = _PlainWindow({"number": "СТАРЫЙ"})
    try:
        plan = MirrorPlan(tabs={"customer_tab": {
            "number": "НОВЫЙ", "date": "2026-09-23",
        }})

        win.apply_mirror_plan(plan, overwrite_existing=False)

        assert win._tab.calls == [{"date": "2026-09-23"}]
    finally:
        win.force_close()


def test_row_conflict_values_are_rendered_with_titles(window):
    """Строка машины в диалоге печатается подписями, а не английскими ключами."""
    text = window._mirror_value_text(
        {"brand_model": "JETOUR T2", "vin": "EC3TEUMB0T0002608",
         "loading_point": "", "mass": "1500"}
    )

    assert "VIN: EC3TEUMB0T0002608" in text
    assert "Масса: 1500" in text
    assert "loading_point" not in text          # пустое поле не печатается
    assert window._mirror_field_title("mass") == "Масса"


def test_row_conflict_dialog_names_tab_and_vehicle(window):
    """Диалог конфликтов показывает «было / стало» конкретной машины."""
    rendered = window._format_mirror_conflicts([
        (
            "cargo_tab", "vehicles",
            {"brand_model": "JETOUR T2", "vin": "EC3TEUMB0T0002608", "mass": "1500"},
            {"brand_model": "JETOUR T2", "vin": "EC3TEUMB0T0002608", "mass": "1600"},
        ),
    ])

    assert "Перевозимые ТС" in rendered
    assert "Масса: 1500" in rendered
    assert "Масса: 1600" in rendered

# ─────────────────────────────────────────────────────────────
# Кнопки зеркала: по одной на источник (Экспедиторство, аренда, …)
# ─────────────────────────────────────────────────────────────

class _SourceTargetWindow(BaseContractWindow):
    """Окно-цель с одной вкладкой: тип есть в подменённых картах целей."""

    CONTRACT_TYPE = "demo_target"
    WINDOW_TITLE = "Тестовое окно (источники)"
    TAB_CONFIGS = [("Груз", "contract.svg")]
    _TAB_KEYS = ("cargo_tab",)

    def __init__(self):
        self._tab = _RowsTab()
        super().__init__()

    def _make_tab(self, title, icon_key):
        return self._tab


@pytest.fixture
def two_mirror_sources(monkeypatch):
    """Две карты источников: Экспедиторство (публичное) и «демо»."""
    monkeypatch.setattr(
        base_window_module, "SUPPORTED_TARGETS", {"demo_target"}
    )
    monkeypatch.setattr(
        base_window_module, "supported_sources",
        lambda: {"perevozka", "demo_source"},
    )
    monkeypatch.setattr(
        base_window_module, "source_labels",
        lambda: {
            "perevozka": MIRROR_BUTTON_TITLE,
            "demo_source": "Отзеркалить из Демо",
        },
    )


def test_mirror_buttons_built_per_source(qt_app, messages, two_mirror_sources):
    """У цели две кнопки: старая (Экспедиторство) и новая (демо-источник)."""
    win = _SourceTargetWindow()
    try:
        assert set(win.mirror_buttons) == {"perevozka", "demo_source"}
        assert win.btn_mirror is win.mirror_buttons["perevozka"]
        assert win.btn_mirror.text() == MIRROR_BUTTON_TITLE
        assert win.mirror_button("demo_source").text() == "Отзеркалить из Демо"
        assert win.mirror_button("demo_source").property(
            MIRROR_SOURCE_PROPERTY
        ) == "demo_source"
        assert win.mirror_button("нет_такого") is None
    finally:
        win.force_close()


def test_non_target_has_no_mirror_buttons(qt_app, messages, two_mirror_sources,
                                          monkeypatch):
    """Не цель зеркала — кнопок нет вовсе."""
    monkeypatch.setattr(
        base_window_module, "SUPPORTED_TARGETS", {"чужой_тип"}
    )
    win = _SourceTargetWindow()
    try:
        assert win.mirror_buttons == {}
        assert win.btn_mirror is None
    finally:
        win.force_close()


def test_mirror_button_click_passes_its_source(qt_app, two_mirror_sources,
                                               monkeypatch):
    """Нажатие кнопки переносит именно из её источника (ключ в свойстве)."""
    calls = []

    def fake_mirror_from_source(window, target_type, source_type="perevozka",
                                source_window=None):
        calls.append((window is not None, target_type, source_type))
        return None

    monkeypatch.setattr(
        "core.mirror.mirror_from_source", fake_mirror_from_source
    )
    warnings = []
    monkeypatch.setattr(
        QMessageBox, "warning",
        staticmethod(lambda parent, title, text, *args, **kwargs: warnings.append(text)),
    )
    win = _SourceTargetWindow()
    try:
        win.mirror_button("demo_source").click()
        win.btn_mirror.click()

        assert calls == [
            (True, "demo_target", "demo_source"),
            (True, "demo_target", "perevozka"),
        ]
        assert len(warnings) == 2
    finally:
        win.force_close()


def test_mirror_tooltips_follow_their_source(qt_app, messages,
                                             two_mirror_sources, monkeypatch):
    """Подсказка каждой кнопки говорит о СВОЁМ источнике."""
    monkeypatch.setattr(
        base_window_module, "find_expedition_window", lambda: None
    )
    monkeypatch.setattr(
        base_window_module, "find_source_window", lambda source_type: None
    )
    win = _SourceTargetWindow()
    try:
        win._refresh_mirror_button()

        assert "не открывалось" in win.btn_mirror.toolTip()
        assert "не открывалось" in win.mirror_button("demo_source").toolTip()
        assert "Экспедиторства" in win.btn_mirror.toolTip()
        assert "Демо" in win.mirror_button("demo_source").toolTip()
    finally:
        win.force_close()


class _FakeSource:
    """Заглушка окна-источника для поиска по типу."""

    CONTRACT_TYPE = "demo_source"

    def __init__(self, visible):
        self._visible = visible

    def isVisible(self):
        return self._visible


def test_find_source_window_prefers_visible_window(qt_app):
    """Из нескольких окон источника выбирается видимое — то, где работает оператор."""
    clear_source_windows()
    hidden = _FakeSource(False)
    visible = _FakeSource(True)
    register_source_window(hidden)
    register_source_window(visible)
    try:
        assert find_source_window("demo_source") is visible
        # Чужой тип не находится. Не «perevozka»: на CI без приватной части
        # DEMO_TYPE == "perevozka", и DemoWindow из прошлых тестов этого же
        # процесса — законный кандидат такого типа (topLevelWidgets).
        other_type = "formika" if DEMO_TYPE != "formika" else "perevozka"
        assert find_source_window(other_type) is None
    finally:
        clear_source_windows()


def test_find_source_window_unknown_type_is_none(qt_app):
    """Неизвестный тип источника — окна нет."""
    clear_source_windows()
    try:
        assert find_source_window("нет_такого") is None
    finally:
        clear_source_windows()
