#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
UI-LAYOUT: подключение раскладки к настоящим окнам.

Окна целиком здесь не строятся (это дорого и требует базы), поэтому
проверяется ИСХОДНИК: вызов применения раскладки на месте, места кнопок
сохранены, кнопки заявлены под именами команд, а в `connect` нет lambda
(иначе цикл ссылок Python ↔ Qt и падение 0xC0000005).

Такой страж ловит самую вероятную поломку: механизм работает в тестах-
заглушках, а окно его не вызывает.
"""

import ast
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

PROJECT_ROOT = next(
    _path for _path in Path(__file__).resolve().parents
    if (_path / "pytest.ini").is_file()
)
LAYOUT_SOURCE = (PROJECT_ROOT / "ui" / "main_window" / "layout.py").read_text(encoding="utf-8")
BASE_WINDOW_SOURCE = (PROJECT_ROOT / "ui" / "windows" / "base_window.py").read_text(
    encoding="utf-8"
)
NAVIGATION_SOURCE = (PROJECT_ROOT / "ui" / "navigation.py").read_text(encoding="utf-8")

NEW_MODULES = (
    PROJECT_ROOT / "ui" / "layout_profile.py",
    PROJECT_ROOT / "ui" / "commands.py",
    PROJECT_ROOT / "ui" / "layout_apply.py",
    PROJECT_ROOT / "ui" / "layout_mixin.py",
    PROJECT_ROOT / "ui" / "layout_dialog.py",
)


# ─────────────────────────────────────────────────────────────
# Экспедиторство
# ─────────────────────────────────────────────────────────────
def test_main_window_applies_layout_after_build():
    assert "self.apply_layout()" in LAYOUT_SOURCE
    # Применение идёт ПОСЛЕ сборки вкладок и панелей, иначе применять не к чему.
    assert LAYOUT_SOURCE.index("self._build_tabs(main_layout)") < LAYOUT_SOURCE.index(
        "self.apply_layout()"
    )


def test_main_window_keeps_slots_for_layout():
    assert "self._header_layout = header" in LAYOUT_SOURCE
    assert "self._action_layout = top_bar" in LAYOUT_SOURCE


def test_main_window_has_layout_button():
    assert 'theme.secondary_button(\n            "Интерфейс",' in LAYOUT_SOURCE
    assert "self.btn_layout.clicked.connect(self._on_open_layout_settings)" in LAYOUT_SOURCE


@pytest.mark.parametrize("command_id", [
    "create_contract", "recognize", "import_documents", "save_db", "open_db",
    "journal", "output_folder", "etrn", "settings", "layout",
])
def test_main_window_registers_command(command_id):
    assert f'("{command_id}", self.' in LAYOUT_SOURCE


def test_main_window_tab_ids_cover_all_tabs():
    from ui.main_window.layout import LayoutMixin

    assert LayoutMixin.TAB_IDS == ("carrier", "driver", "trailer", "vehicles", "contract")
    assert len(LayoutMixin.TAB_IDS) == len(set(LayoutMixin.TAB_IDS))


# ─────────────────────────────────────────────────────────────
# Окна типов (Разовая аренда и остальные)
# ─────────────────────────────────────────────────────────────
def test_base_window_applies_layout_after_build():
    assert "self.apply_layout()" in BASE_WINDOW_SOURCE
    assert BASE_WINDOW_SOURCE.index("self.side_nav.navigate.connect") < BASE_WINDOW_SOURCE.index(
        "self.apply_layout()"
    )


def test_base_window_keeps_header_slot():
    assert "self._header_layout = header" in BASE_WINDOW_SOURCE
    assert "def _layout_slots(self)" in BASE_WINDOW_SOURCE


def test_base_window_registers_mirror_buttons():
    assert 'self.register_layout_button(f"mirror:{source_type}", button)' in BASE_WINDOW_SOURCE


def test_base_window_inherits_layout_mixin():
    from ui.layout_mixin import LayoutCustomizationMixin
    from ui.windows.base_window import BaseContractWindow

    assert issubclass(BaseContractWindow, LayoutCustomizationMixin)


def test_main_window_has_layout_mixin_through_layout_mixin():
    from ui.layout_mixin import LayoutCustomizationMixin
    from ui.main_window.layout import LayoutMixin

    assert issubclass(LayoutMixin, LayoutCustomizationMixin)


# ─────────────────────────────────────────────────────────────
# Сайдбар: номер раздела, а не позиция кнопки
# ─────────────────────────────────────────────────────────────
def test_side_nav_uses_tab_index_property():
    assert "def button_for_tab" in NAVIGATION_SOURCE
    assert "def set_item_visible" in NAVIGATION_SOURCE
    assert "def set_item_order" in NAVIGATION_SOURCE
    assert "def order" in NAVIGATION_SOURCE
    # Выделение пункта — по свойству, а не по позиции: раскладка переставляет
    # кнопки, и позиция перестала совпадать с номером раздела.
    assert "button.property(NAV_INDEX_PROPERTY) == index" in NAVIGATION_SOURCE


# ─────────────────────────────────────────────────────────────
# Настройки
# ─────────────────────────────────────────────────────────────
def test_settings_have_layout_key():
    from core.settings_service import SettingsService

    assert "ui_layout" in SettingsService.DEFAULTS
    default = SettingsService.DEFAULTS["ui_layout"]
    assert default == {"version": 1, "windows": {}}


def test_settings_roundtrip_keeps_layout(work_file):
    """Профиль переживает запись и чтение settings.json."""
    import json

    from core.settings_service import SettingsService
    from ui import layout_profile as lp

    path = work_file("settings.json")
    path.write_text(json.dumps({"ui_layout": {"windows": {}}}), encoding="utf-8")
    service = SettingsService(str(path))
    profile = lp.with_layout(
        lp.default_layout(), "arenda_ts", lp.KIND_TABS, hidden=["Экипаж"],
    )
    assert service.update({"ui_layout": profile}) is True

    again = SettingsService(str(path))
    assert lp.hidden_ids(
        lp.normalize_layout(again.get("ui_layout")), "arenda_ts", lp.KIND_TABS,
    ) == ["Экипаж"]


# ─────────────────────────────────────────────────────────────
# Грабли Qt: lambda в connect
# ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("path", NEW_MODULES, ids=lambda p: p.name)
def test_no_lambda_in_connect(path):
    """
    `lambda` в `connect` запрещена в проекте: замыкание на окно даёт цикл
    ссылок Python ↔ Qt и native-падение при выходе (AGENTS.md § 5.1).
    """
    for line in path.read_text(encoding="utf-8").splitlines():
        if ".connect(" not in line:
            continue
        assert "lambda" not in line, f"{path.name}: lambda в connect — {line.strip()}"
        assert "partial(" not in line, f"{path.name}: partial в connect — {line.strip()}"


@pytest.mark.parametrize("path", NEW_MODULES, ids=lambda p: p.name)
def test_new_modules_parse_as_python(path):
    ast.parse(path.read_text(encoding="utf-8"))
