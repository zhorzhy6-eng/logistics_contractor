#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PLAN-A S4.3. Публичный контракт UI: окно «Экспедиторство» и настраиваемая
раскладка интерфейса.

Заменяет два стража раскладки (`test_ui_main_window_layout.py` и
`test_ui_layout_wiring.py`). Проверяется то, на что опираются внешний код,
приватные окна и оператор:

* `MainWindow` импортируется по публичным путям, это QMainWindow, состав и
  порядок миксинов сохранён, у миксинов нет своего `__init__`;
* публичные имена и старые реэкспорты пакета `ui.main_window` на месте;
* `RecognitionTask`/`RecognitionSignals` — те же объекты общего раннера,
  отмена и слабая ссылка владельца сигналов работают;
* настраиваемая раскладка реально применяется при сборке `MainWindow` и
  `BaseContractWindow` — проверено поведением, а не текстом исходника;
* в `connect` нет `lambda`/`partial` — единственная проверка по AST: она
  охраняет реальный нативный дефект (цикл Python ↔ Qt → 0xC0000005).
"""

from __future__ import annotations

import ast
import gc
import importlib
import logging
import os
import weakref
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

PROJECT_ROOT = next(
    _path for _path in Path(__file__).resolve().parents
    if (_path / "pytest.ini").is_file()
)

#: Миксины `MainWindow` в порядке наследования (он же порядок в MRO).
MIXINS_IN_MRO_ORDER = (
    ("ui.main_window.layout", "LayoutMixin"),
    ("ui.main_window.settings", "SettingsMixin"),
    ("ui.main_window.theme", "ThemeMixin"),
    ("ui.main_window.data", "DataMixin"),
    ("ui.main_window.contract", "ContractMixin"),
    ("ui.main_window.save", "SaveMixin"),
    ("ui.main_window.load", "LoadMixin"),
    ("ui.main_window.driver_match", "DriverMatchMixin"),
    ("ui.main_window.recognition", "RecognitionMixin"),
    ("ui.main_window.close", "CloseMixin"),
)

#: Имена, которые пакет `ui.main_window` обязан отдавать наружу:
#: на них смотрят внешний код, старые тесты и приватная часть.
PUBLIC_PACKAGE_NAMES = (
    "_action_icon",
    "_tab_icon",
    "_themed_icon",
    "_resource_path",
    "_validate_gigachat_key",
    "_PROJECT_ROOT",
    "TEMPLATES_DIR",
    "logger",
    "load_organization_by_id",
    "MainWindow",
    "RecognitionTask",
    "RecognitionSignals",
    "BulkPasteDialog",
)


def _load_class(module_name: str, class_name: str):
    module = importlib.import_module(module_name)
    return getattr(module, class_name)


# ─────────────────────────────────────────────────────────
# 1. MainWindow: публичный путь, наследование, сигналы
# ─────────────────────────────────────────────────────────
def test_main_window_importable_from_public_paths():
    from PyQt5.QtWidgets import QMainWindow
    from ui.main_window import MainWindow
    from ui.main_window.window import MainWindow as WindowMainWindow

    assert MainWindow is WindowMainWindow
    assert issubclass(MainWindow, QMainWindow)


def test_main_window_mixin_order_is_preserved():
    """Порядок миксинов в MRO — контракт инициализации окна."""
    from PyQt5.QtWidgets import QMainWindow
    from ui.diagnostics_menu import DiagnosticsMenuMixin
    from ui.main_window import MainWindow

    expected = [
        _load_class(module_name, class_name)
        for module_name, class_name in MIXINS_IN_MRO_ORDER
    ]
    expected += [DiagnosticsMenuMixin, QMainWindow]
    mro = list(MainWindow.__mro__)
    positions = [mro.index(cls) for cls in expected]
    assert positions == sorted(positions), [
        f"{cls.__name__}@{mro.index(cls)}" for cls in expected
    ]


def test_layout_mixin_first_and_qmainwindow_last():
    from PyQt5.QtWidgets import QMainWindow
    from ui.main_window import MainWindow
    from ui.main_window.layout import LayoutMixin

    assert MainWindow.__bases__[0] is LayoutMixin
    assert MainWindow.__bases__[-1] is QMainWindow


@pytest.mark.parametrize(
    "module_name,class_name", MIXINS_IN_MRO_ORDER,
    ids=[class_name for _, class_name in MIXINS_IN_MRO_ORDER],
)
def test_mixins_have_no_own_init(module_name, class_name):
    """Свой `__init__` у миксина сломал бы порядок инициализации MainWindow."""
    mixin = _load_class(module_name, class_name)
    assert "__init__" not in vars(mixin), (
        f"{class_name} завёл свой __init__: инициализацию ведёт MainWindow"
    )


@pytest.mark.parametrize("name", PUBLIC_PACKAGE_NAMES)
def test_public_names_available_from_package(name):
    """Имя из прежнего модуля / внешнего контракта доступно из пакета."""
    import ui.main_window as package

    assert hasattr(package, name), f"ui.main_window.{name} пропало"


def test_icon_helpers_are_the_ui_icons_objects():
    """Алиасы иконок ведут к тем же функциям `ui.icons`."""
    import ui.icons as icons
    import ui.main_window as package

    assert package._action_icon is icons.action_icon
    assert package._tab_icon is icons.tab_icon
    assert package._themed_icon is icons.themed_icon
    assert package._resource_path is icons.resource_path


def test_validate_gigachat_key_behaviour():
    from ui.main_window import _validate_gigachat_key
    from ui.main_window.settings import _validate_gigachat_key as settings_helper

    assert _validate_gigachat_key is settings_helper
    assert _validate_gigachat_key("") is not None
    assert _validate_gigachat_key("abc") is None


def test_templates_dir_points_to_templates():
    import ui.main_window as package

    assert Path(package.TEMPLATES_DIR).name == "templates"
    assert Path(package.TEMPLATES_DIR).is_dir()


def test_main_window_public_signals_declared():
    from ui.main_window import MainWindow

    assert "switch_to_type_requested" in vars(MainWindow)
    assert "exit_requested" in vars(MainWindow)


def test_contract_type_matches_mirror_source():
    from core.mirror import SOURCE_TYPE
    from ui.main_window import MainWindow

    assert MainWindow.CONTRACT_TYPE == SOURCE_TYPE


def test_tab_keys_contract():
    from ui.main_window import MainWindow

    assert MainWindow._tab_keys(None) == (
        "carrier_tab", "driver_tab", "trailer_tab",
        "vehicles_tab", "contract_tab", "customer_tab",
    )


# ─────────────────────────────────────────────────────────
# 2. Классы распознавания — один общий раннер
# ─────────────────────────────────────────────────────────
def test_recognition_classes_come_from_shared_runner():
    from ui.main_window import BulkPasteDialog, RecognitionSignals, RecognitionTask
    from ui.main_window.recognition import (
        BulkPasteDialog as PackageBulkPasteDialog,
        RecognitionSignals as PackageSignals,
        RecognitionTask as PackageTask,
    )
    from ui.recognition_runner import (
        RecognitionSignals as RunnerSignals,
        RecognitionTask as RunnerTask,
    )

    assert RecognitionTask is PackageTask is RunnerTask
    assert RecognitionSignals is PackageSignals is RunnerSignals
    assert BulkPasteDialog is PackageBulkPasteDialog


def test_recognition_task_cancel_and_weak_owner():
    from ui.main_window.recognition import RecognitionTask

    task = RecognitionTask(None, "текст")
    assert task.is_cancelled is False
    task.cancel()
    assert task.is_cancelled is True
    assert task.signals.owner() is task
    assert isinstance(task.signals._task_ref, weakref.ref)

    signals = task.signals
    del task
    gc.collect()
    assert signals.owner() is None


# ─────────────────────────────────────────────────────────
# 3. Логгеры
# ─────────────────────────────────────────────────────────
def test_package_and_mixins_share_one_logger():
    import ui.main_window as package

    assert isinstance(package.logger, logging.Logger)
    assert package.logger.name == "ui.main_window"
    for module_name, _class_name in MIXINS_IN_MRO_ORDER:
        module = importlib.import_module(module_name)
        assert module.logger is package.logger, module_name


# ─────────────────────────────────────────────────────────
# 4. Настраиваемая раскладка: подключение и применение
# ─────────────────────────────────────────────────────────
def test_layout_mixin_is_part_of_both_windows():
    from ui.layout_mixin import LayoutCustomizationMixin
    from ui.main_window.layout import LayoutMixin
    from ui.windows.base_window import BaseContractWindow

    assert issubclass(LayoutMixin, LayoutCustomizationMixin)
    assert issubclass(BaseContractWindow, LayoutCustomizationMixin)


def test_layout_tab_ids_contract():
    from ui.main_window.layout import LayoutMixin

    assert LayoutMixin.TAB_IDS == (
        "carrier", "driver", "trailer", "vehicles", "contract",
    )
    assert len(LayoutMixin.TAB_IDS) == len(set(LayoutMixin.TAB_IDS))


def _quiet_no_gigachat(self, show_dialog=True):
    return False


def test_main_window_applies_saved_layout_on_build(qt_app, monkeypatch):
    """
    Сохранённый профиль применяется САМИМ окном при сборке.

    Проверка поведением: подменяем только источник профиля, строим окно и
    смотрим, что раздел скрыт, а слоты шапки и панели действий на месте.
    """
    from PyQt5.QtWidgets import QMessageBox
    from ui import layout_profile as lp
    from ui.layout_mixin import LayoutCustomizationMixin
    from ui.main_window import MainWindow

    profile = lp.with_layout(
        lp.default_layout(), MainWindow.CONTRACT_TYPE, lp.KIND_TABS,
        hidden=["driver"],
    )

    def saved_profile(self):
        return profile

    monkeypatch.setattr(LayoutCustomizationMixin, "layout_profile", saved_profile)
    monkeypatch.setattr(MainWindow, "_init_gigachat_client", _quiet_no_gigachat)
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: None))
    monkeypatch.setattr(QMessageBox, "critical", staticmethod(lambda *a, **k: None))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: None))

    win = MainWindow()
    try:
        tab_ids = list(win._layout_tab_ids())
        assert tab_ids.index("driver") == 1
        assert win.tabs.isTabVisible(tab_ids.index("driver")) is False
        assert win.tabs.isTabVisible(tab_ids.index("carrier")) is True
        assert {"header", "actions"} <= set(win._layout_slots())
        assert win.layout_buttons().get("layout") is win.btn_layout
    finally:
        win.system_theme_watcher.stop()
        win._force_close = True
        win.close()
        win.deleteLater()


def test_base_window_applies_saved_layout_on_build(qt_app, monkeypatch):
    """Каркас окна типа тоже применяет сохранённый профиль при сборке."""
    from ui import layout_profile as lp
    from ui.layout_mixin import LayoutCustomizationMixin
    from ui.windows.base_window import BaseContractWindow

    class ProbeWindow(BaseContractWindow):
        CONTRACT_TYPE = "perevozka"
        WINDOW_TITLE = "Проверка контракта раскладки"
        TAB_CONFIGS = [
            ("Заказчик", "customer.svg"),
            ("Груз", "contract.svg"),
        ]

    profile = lp.with_layout(
        lp.default_layout(), "perevozka", lp.KIND_TABS, hidden=["Заказчик"],
    )

    def saved_profile(self):
        return profile

    monkeypatch.setattr(LayoutCustomizationMixin, "layout_profile", saved_profile)

    win = ProbeWindow()
    try:
        assert win.tabs.isTabVisible(0) is False
        assert win.tabs.isTabVisible(1) is True
        assert "header" in win._layout_slots()
    finally:
        win.force_close()


def test_ui_layout_setting_default_and_roundtrip(work_file):
    """Ключ `ui_layout` есть в настройках и переживает запись/чтение."""
    import json

    from core.settings_service import SettingsService
    from ui import layout_profile as lp

    assert "ui_layout" in SettingsService.DEFAULTS
    assert SettingsService.DEFAULTS["ui_layout"] == {"version": 1, "windows": {}}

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


# ─────────────────────────────────────────────────────────
# 5. Реальный нативный дефект: lambda/partial в connect запрещены
# ─────────────────────────────────────────────────────────
def _connect_offenders(callback: str) -> list[str]:
    """Вызовы `.connect(...)`, в аргументы которых подставлен lambda/partial."""
    offenders: list[str] = []
    for path in sorted((PROJECT_ROOT / "ui").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "connect"
            ):
                continue
            arguments = list(node.args) + [kw.value for kw in node.keywords]
            for argument in arguments:
                found = False
                for inner in ast.walk(argument):
                    if callback == "lambda" and isinstance(inner, ast.Lambda):
                        found = True
                    if callback == "partial" and isinstance(inner, ast.Call):
                        func = inner.func
                        if (
                            (isinstance(func, ast.Attribute) and func.attr == "partial")
                            or (isinstance(func, ast.Name) and func.id == "partial")
                        ):
                            found = True
                    if found:
                        break
                if found:
                    offenders.append(
                        f"{path.relative_to(PROJECT_ROOT).as_posix()}:{node.lineno}"
                    )
    return offenders


@pytest.mark.parametrize("callback", ["lambda", "partial"])
def test_no_lambda_or_partial_in_qt_connect(callback):
    """
    `lambda`/`partial` в `connect` дают цикл Python ↔ Qt → 0xC0000005.

    Единственная проверка исходников в этом файле: поведением этот
    нативный дефект надёжно не поймать, а стоит он дорого.
    """
    assert _connect_offenders(callback) == [], (
        f"{callback} в connect: {_connect_offenders(callback)}"
    )
