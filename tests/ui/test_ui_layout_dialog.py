#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
UI-LAYOUT: диалог «Интерфейс» (ui/layout_dialog.py).

Диалог — тонкая оболочка над моделью профиля, поэтому проверяется:
* чистая сборка профиля из состояния списков (`profile_from_lists`);
* галочка «виден/скрыт» превращается в `hidden`;
* порядок списка уходит в `order` и возвращается при повторном открытии;
* «Сбросить это окно» убирает настройку именно этого окна;
* окно без состояния не появляется в выборе, а чужие ключи не портят файл.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from PyQt5.QtCore import Qt  # noqa: E402

from ui import layout_profile as lp  # noqa: E402
from ui.layout_dialog import LayoutDialog, profile_from_lists  # noqa: E402

#: Корень проекта — по маркеру (pytest.ini), а не по числу parents.
PROJECT_ROOT = next(
    _path for _path in Path(__file__).resolve().parents
    if (_path / "pytest.ini").is_file()
)

TAB_IDS = ("carrier", "driver", "contract")
BUTTON_IDS = ("create_contract", "recognize", "etrn")


def _state(key="perevozka", title="Экспедиторство"):
    return {
        "key": key,
        "title": title,
        "tabs": [("carrier", "Перевозчик"), ("driver", "Водитель"), ("contract", "Договор")],
        "buttons": [("create_contract", "Создать договор"), ("recognize", "Распознать"),
                    ("etrn", "ЭТрН")],
    }


# ─────────────────────────────────────────────────────────────
# Чистая сборка профиля
# ─────────────────────────────────────────────────────────────
def test_profile_from_lists_hides_unchecked():
    profile = profile_from_lists(
        "perevozka",
        tabs=[("carrier", True), ("driver", False), ("contract", True)],
        buttons=[("etrn", False)],
    )
    assert lp.hidden_ids(profile, "perevozka", lp.KIND_TABS) == ["driver"]
    assert lp.hidden_ids(profile, "perevozka", lp.KIND_BUTTONS) == ["etrn"]


def test_profile_from_lists_keeps_order():
    profile = profile_from_lists(
        "perevozka",
        tabs=[("contract", True), ("carrier", True), ("driver", True)],
        buttons=[("etrn", True), ("recognize", True)],
    )
    assert lp.order_ids(profile, "perevozka", lp.KIND_TABS) == ["contract", "carrier", "driver"]
    assert lp.order_ids(profile, "perevozka", lp.KIND_BUTTONS) == ["etrn", "recognize"]


def test_profile_from_lists_all_visible_is_factory_order():
    """Всё видно и порядок заводской — профиль не должен отличаться от пустого
    только списками: скрытых нет, порядок записан (это осознанный выбор)."""
    profile = profile_from_lists(
        "perevozka",
        tabs=[(tab_id, True) for tab_id in TAB_IDS],
        buttons=[(command, True) for command in BUTTON_IDS],
    )
    assert lp.hidden_ids(profile, "perevozka", lp.KIND_TABS) == []
    assert lp.order_ids(profile, "perevozka", lp.KIND_TABS) == list(TAB_IDS)


def test_profile_from_lists_slots():
    profile = profile_from_lists(
        "perevozka",
        tabs=[],
        buttons=[("etrn", True)],
        slots={"etrn": lp.SLOT_HEADER},
    )
    assert lp.slot_of(profile, "perevozka", "etrn", lp.SLOT_ACTIONS) == lp.SLOT_HEADER


def test_profile_from_lists_ignores_unknown_slot():
    profile = profile_from_lists(
        "perevozka", tabs=[], buttons=[("etrn", True)], slots={"etrn": "на-луне"},
    )
    assert lp.slot_of(profile, "perevozka", "etrn", lp.SLOT_ACTIONS) == lp.SLOT_ACTIONS


# ─────────────────────────────────────────────────────────────
# Диалог
# ─────────────────────────────────────────────────────────────
@pytest.fixture
def dialog(qt_app):
    """Диалог с одним окном и заводской раскладкой."""
    widget = LayoutDialog([_state()], profile=lp.default_layout())
    yield widget
    widget.close()
    widget.deleteLater()


def _item(widget, command_id):
    for row in range(widget.count()):
        item = widget.item(row)
        if item.data(Qt.UserRole) == command_id:
            return item
    return None


def test_dialog_fills_lists_from_state(dialog):
    assert dialog.window_combo.count() == 1
    assert dialog.window_combo.currentData() == "perevozka"
    assert dialog.tabs_list.count() == 3
    assert dialog.buttons_list.count() == 3
    assert dialog.buttons_list.item(0).text() == "Создать договор"


def test_dialog_unchecked_tab_is_saved_as_hidden(dialog):
    _item(dialog.tabs_list, "driver").setCheckState(Qt.Unchecked)
    profile = dialog.result_profile()
    assert lp.hidden_ids(profile, "perevozka", lp.KIND_TABS) == ["driver"]


def test_dialog_unchecked_button_is_saved_as_hidden(dialog):
    _item(dialog.buttons_list, "etrn").setCheckState(Qt.Unchecked)
    profile = dialog.result_profile()
    assert lp.hidden_ids(profile, "perevozka", lp.KIND_BUTTONS) == ["etrn"]


def test_dialog_keeps_custom_order(qt_app):
    profile = lp.with_layout(
        lp.default_layout(), "perevozka", lp.KIND_TABS,
        order=["contract", "carrier", "driver"],
    )
    widget = LayoutDialog([_state()], profile=profile)
    titles = [widget.tabs_list.item(row).text() for row in range(widget.tabs_list.count())]
    assert titles[0] == "Договор"
    widget.close()
    widget.deleteLater()


def test_dialog_reset_window_returns_factory_view(qt_app):
    profile = lp.with_layout(
        lp.default_layout(), "perevozka", lp.KIND_TABS, hidden=["driver"],
    )
    widget = LayoutDialog([_state()], profile=profile)
    assert _item(widget.tabs_list, "driver").checkState() == Qt.Unchecked

    widget._on_reset_window()
    assert _item(widget.tabs_list, "driver").checkState() == Qt.Checked
    assert lp.is_default(widget.result_profile())
    widget.close()
    widget.deleteLater()


def test_dialog_two_windows_are_independent(qt_app):
    profile = lp.with_layout(
        lp.default_layout(), "perevozka", lp.KIND_TABS, hidden=["driver"],
    )
    widget = LayoutDialog(
        [_state(), _state("arenda_ts", "Разовая аренда")], profile=profile,
    )
    # Первое окно показывает свою настройку.
    assert _item(widget.tabs_list, "driver").checkState() == Qt.Unchecked
    # Переключаемся на второе — раскладка заводская.
    widget.window_combo.setCurrentIndex(1)
    assert widget._current_key == "arenda_ts"
    assert _item(widget.tabs_list, "driver").checkState() == Qt.Checked

    result = widget.result_profile()
    assert lp.is_hidden(result, "perevozka", lp.KIND_TABS, "driver")
    assert not lp.is_hidden(result, "arenda_ts", lp.KIND_TABS, "driver")
    widget.close()
    widget.deleteLater()


def test_dialog_slot_change_is_saved(qt_app):
    widget = LayoutDialog([_state()], profile=lp.default_layout())
    row = None
    for index in range(widget.buttons_list.count()):
        if widget.buttons_list.item(index).data(Qt.UserRole) == "etrn":
            row = index
    widget.buttons_list.setCurrentRow(row)
    header_index = widget.slot_combo.findData(lp.SLOT_HEADER)
    widget.slot_combo.setCurrentIndex(header_index)

    profile = widget.result_profile()
    assert lp.slot_of(profile, "perevozka", "etrn", lp.SLOT_ACTIONS) == lp.SLOT_HEADER
    widget.close()
    widget.deleteLater()


def test_dialog_without_states_does_not_fail(qt_app):
    widget = LayoutDialog([], profile=lp.default_layout())
    assert widget.window_combo.count() == 0
    assert widget.result_profile() == lp.default_layout()
    widget.close()
    widget.deleteLater()


# ─────────────────────────────────────────────────────────────
# Экспорт и импорт раскладки
# ─────────────────────────────────────────────────────────────
def test_export_writes_json(dialog, work_file):
    _item(dialog.tabs_list, "driver").setCheckState(Qt.Unchecked)
    path = work_file("layout.json")
    assert dialog.export_profile(str(path)) == ""

    text = path.read_text(encoding="utf-8")
    restored, error = lp.layout_from_json(text)
    assert error == ""
    assert lp.hidden_ids(restored, "perevozka", lp.KIND_TABS) == ["driver"]


def test_export_to_bad_path_returns_message(dialog):
    # Каталог вместо файла — запись невозможна, программа не падает.
    error = dialog.export_profile(str(PROJECT_ROOT))
    assert error


def test_import_applies_profile(dialog, work_file):
    profile = lp.with_layout(
        lp.default_layout(), "perevozka", lp.KIND_TABS, hidden=["contract"],
    )
    path = work_file("imported.json")
    path.write_text(lp.layout_to_json(profile), encoding="utf-8")

    assert dialog.import_profile(str(path)) == ""
    # Галочка обновилась в списке, а итоговый профиль содержит настройку.
    assert _item(dialog.tabs_list, "contract").checkState() == Qt.Unchecked
    result = dialog.result_profile()
    assert lp.is_hidden(result, "perevozka", lp.KIND_TABS, "contract")


def test_import_broken_file_keeps_profile(dialog, work_file):
    path = work_file("broken.json")
    path.write_text("{это не json", encoding="utf-8")
    error = dialog.import_profile(str(path))
    assert error
    assert lp.is_default(dialog.result_profile())


def test_import_missing_file_returns_message(dialog):
    error = dialog.import_profile(str(PROJECT_ROOT / "нет-такого-файла.json"))
    assert error
