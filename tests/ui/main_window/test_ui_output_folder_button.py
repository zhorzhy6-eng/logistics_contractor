#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Кнопка «📂 Папка договоров» в главном окне (07.12.2026).

Зачем
-----
Договоры и файлы ЭТрН сохраняются в `<корень программы>/output`
(`core/data_paths.py::output_dir`). До этого шага оператор не знал, куда
именно, и искал документы по всему диску. Кнопка открывает эту папку одним
нажатием.

Что проверяется
---------------
  * кнопка создаётся в панели действий и подключена к своему обработчику;
  * обработчик создаёт папку, если её ещё нет (первый запуск), и открывает
    именно её;
  * путь пишется в статус-бар — оператор видит, где документы;
  * ошибка записи/открытия не поднимается наружу: обработчик показывает
    сообщение с путём и возвращает управление окну.

Окно целиком здесь не строится (это дорого и требует базы): проверяется
раскладка по исходнику и сам обработчик на заглушке с теми же вызовами,
что есть у настоящего окна.
"""

import ast
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core import data_paths  # noqa: E402
from ui.main_window.layout import LayoutMixin  # noqa: E402

#: Корень проекта — по маркеру (pytest.ini), а не по числу parents.
PROJECT_ROOT = next(
    _path for _path in Path(__file__).resolve().parents
    if (_path / "pytest.ini").is_file()
)
LAYOUT_SOURCE = (PROJECT_ROOT / "ui" / "main_window" / "layout.py").read_text(
    encoding="utf-8"
)


# ─────────────────────────────────────────────────────────────
# Заглушки: только те вызовы, которые делает обработчик
# ─────────────────────────────────────────────────────────────

class _StubStatusBar:
    """Статус-бар: запоминает показанные сообщения."""

    def __init__(self, messages):
        self._messages = messages

    def showMessage(self, text, _timeout=0):  # noqa: N802 — API Qt
        self._messages.append(text)


class _StubWindow(LayoutMixin):
    """
    Окно-заглушка для обработчика кнопки.

    У реального `MainWindow` обработчик берёт `_log_ui_action`,
    `_open_folder` (миксин договоров) и статус-бар — здесь они подменены
    записывающими заглушками. Наследование от `LayoutMixin` не обязательно,
    но так обработчик живёт там же, где в настоящем окне.
    """

    def __init__(self):
        self.opened = []
        self.actions = []
        self.messages = []

    def _log_ui_action(self, action, **_kwargs):
        self.actions.append(action)

    def _open_folder(self, folder):
        self.opened.append(folder)
        return True

    def statusBar(self):  # noqa: N802 — API Qt
        return _StubStatusBar(self.messages)


# ─────────────────────────────────────────────────────────────
# 1. Раскладка: кнопка создаётся и подключена
# ─────────────────────────────────────────────────────────────

def test_action_bar_creates_output_folder_button():
    """В панели действий есть кнопка «📂 Папка договоров»."""
    tree = ast.parse(LAYOUT_SOURCE)

    labels = [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]
    assert "📂 Папка договоров" in labels

    toolbar = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "_build_action_bar"
    )
    attrs = {
        node.attr for node in ast.walk(toolbar)
        if isinstance(node, ast.Attribute)
    }
    assert "btn_output_folder" in attrs, "кнопка не создаётся в панели действий"


def test_button_is_connected_to_its_handler():
    """Сигнал подключён именно к обработчику папки (не к соседней кнопке)."""
    assert (
        "self.btn_output_folder.clicked.connect(self._on_open_output_folder)"
        in LAYOUT_SOURCE
    )


def test_handler_has_single_home():
    """Обработчик объявлен в LayoutMixin (его же ждёт карта раскладки)."""
    assert "_on_open_output_folder" in vars(LayoutMixin)


# ─────────────────────────────────────────────────────────────
# 2. Обработчик: создаёт папку и открывает её
# ─────────────────────────────────────────────────────────────

def test_handler_opens_documents_folder(monkeypatch, tmp_path):
    """Папка документов создаётся (если нет) и открывается."""
    program = tmp_path / "program"
    monkeypatch.setattr(data_paths, "app_root", lambda: program)

    window = _StubWindow()
    window._on_open_output_folder()

    folder = program / "output"
    assert folder.is_dir(), "папку документов обработчик обязан создать"
    assert window.opened == [str(folder)]
    assert window.actions == ["нажата кнопка «Папка договоров»"]
    assert window.messages and str(folder) in window.messages[0]


def test_handler_reuses_existing_folder(monkeypatch, tmp_path):
    """Существующая папка с договорами не пересоздаётся и не чистится."""
    program = tmp_path / "program"
    folder = program / "output"
    folder.mkdir(parents=True)
    trip = folder / "Иванов_И.И._Москва-Тверь_07.12.2026"
    trip.mkdir()
    (trip / "договор.docx").write_text("документ", encoding="utf-8")
    monkeypatch.setattr(data_paths, "app_root", lambda: program)

    window = _StubWindow()
    window._on_open_output_folder()

    assert window.opened == [str(folder)]
    assert (trip / "договор.docx").read_text(encoding="utf-8") == "документ"


def test_handler_reports_error_without_raising(monkeypatch, tmp_path):
    """
    Папку создать нельзя — сообщение с путём, исключение наружу не летит.

    Так бывает, если программу поставили туда, где нет прав на запись.
    Главное окно не должно падать из-за кнопки.
    """
    from PyQt5.QtWidgets import QMessageBox

    program = tmp_path / "program"
    monkeypatch.setattr(data_paths, "app_root", lambda: program)

    def _denied():
        raise OSError("нет прав")

    monkeypatch.setattr(data_paths, "ensure_output_dir", _denied)

    warnings = []
    monkeypatch.setattr(
        QMessageBox, "warning",
        classmethod(lambda cls, _parent, title, text: warnings.append((title, text))),
    )

    window = _StubWindow()
    window._on_open_output_folder()  # не должно бросить

    assert window.opened == [], "папку, которую не удалось создать, не открываем"
    assert warnings and str(program / "output") in warnings[0][1]
