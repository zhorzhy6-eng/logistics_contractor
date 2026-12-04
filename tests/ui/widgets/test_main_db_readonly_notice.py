#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Старт приложения: окно «База данных доступна только для чтения».

Почему это отдельный тест
-------------------------
Проверка прав на базу идёт при первом соединении (`init_database()` →
`db/connection.py`), ДО создания `QApplication`: там же причина пишется в
журнал уровнем ERROR. Но у собранного `.exe` консоли нет, а окно показывать
ещё нельзя — Qt не создан. Поэтому `main.py::_warn_if_database_readonly`
забирает причину уже после старта Qt (`db/write_access.take_startup_problem`)
и показывает одно окно на запуск.

Что проверяется:

1. проблем нет — окна нет (нормальный запуск ничего лишнего не показывает);
2. проблема есть — окно с заголовком и текстом-подсказкой показывается
   РОВНО один раз (второй вызов молчит: причина уже изъята);
3. текст окна — тот же, что ушёл в журнал (одна правда, не две).
"""

import importlib
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt5.QtWidgets import QApplication, QMessageBox  # noqa: E402

# Корень проекта — по маркеру (pytest.ini), а не по числу parents.
PROJECT_ROOT = next(
    _path for _path in Path(__file__).resolve().parents
    if (_path / "pytest.ini").is_file()
)
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class WarningRecorder:
    """Подмена QMessageBox.warning: помнит заголовок и текст, окно не показывает."""

    def __init__(self):
        self.calls = []

    def __call__(self, parent, title, text, *args, **kwargs):
        self.calls.append({"parent": parent, "title": title, "text": text})
        return QMessageBox.Ok


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def main_module(monkeypatch):
    """
    `main.py`, импортированный с подменённым argv и заглушкой логирования.

    Так же, как tests/unit/core/test_main_user_data.py: настоящая настройка
    логирования здесь не нужна, а глобальные хендлеры помешали бы остальным
    тестам. Модуль убирается из `sys.modules`: иначе следующий тест получил
    бы кэш с чужим `_ARGS`.
    """
    import config.logging_config as logging_config

    monkeypatch.setattr(logging_config, "setup_logging", lambda *a, **k: None)
    monkeypatch.setattr(sys, "argv", ["main.py"])
    sys.modules.pop("main", None)

    module = importlib.import_module("main")
    sys.modules.pop("main", None)
    return module


@pytest.fixture(autouse=True)
def clean_startup_problem():
    """Запомненная причина не протекает между тестами."""
    from db import write_access

    write_access.reset_startup_problem()
    yield
    write_access.reset_startup_problem()


def test_no_problem_no_window(main_module, monkeypatch, qt_app):
    """Нормальный запуск: причины нет — окна нет."""
    recorder = WarningRecorder()
    monkeypatch.setattr(QMessageBox, "warning", recorder)

    assert main_module._warn_if_database_readonly() is False
    assert recorder.calls == []


def test_problem_is_shown_once(main_module, monkeypatch, qt_app):
    """Причина показывается ровно один раз и с заголовком окна."""
    from db import write_access

    message = write_access.readonly_message(
        r"C:\Users\Оператор\AppData\Roaming\LogisticsContractor\contracts.db",
        "проверка записи при старте: attempt to write a readonly database",
    )
    write_access.record_startup_problem(message)

    recorder = WarningRecorder()
    monkeypatch.setattr(QMessageBox, "warning", recorder)

    assert main_module._warn_if_database_readonly() is True
    assert main_module._warn_if_database_readonly() is False, (
        "второе окно за запуск не показывается"
    )

    assert len(recorder.calls) == 1
    call = recorder.calls[0]
    assert call["title"] == main_module.DATABASE_PROBLEM_TITLE
    assert call["title"] == "База данных доступна только для чтения"
    # Оператор видит шаги, а не сырой текст SQLite.
    assert "вторую копию" in call["text"]
    assert "Только чтение" in call["text"]
    assert call["text"] == message, "окно и журнал говорят одно и то же"


# ─────────────────────────────────────────────────────────────
# Повреждённая база и ежедневная копия (шаг 04.12.2026)
# ─────────────────────────────────────────────────────────────
# `_startup_database_checks()` работает ДО QApplication: копия и
# integrity_check в Qt не нуждаются. Текст для окна возвращается, а само
# окно показывает `_show_database_problem()` уже после старта Qt.

class CriticalRecorder:
    """Подмена QMessageBox.critical: помнит заголовок и текст."""

    def __init__(self):
        self.calls = []

    def __call__(self, parent, title, text, *args, **kwargs):
        self.calls.append({"parent": parent, "title": title, "text": text})
        return QMessageBox.Ok


def _make_database(path) -> None:
    """Маленькая настоящая база SQLite."""
    import sqlite3

    connection = sqlite3.connect(str(path))
    try:
        connection.execute("CREATE TABLE IF NOT EXISTS contracts (id INTEGER PRIMARY KEY)")
        connection.commit()
    finally:
        connection.close()


def test_no_problem_no_corrupt_window(main_module, monkeypatch, qt_app):
    """Пустой текст — окна о повреждении нет."""
    recorder = CriticalRecorder()
    monkeypatch.setattr(QMessageBox, "critical", recorder)

    assert main_module._show_database_problem("") is False
    assert recorder.calls == []


def test_corrupt_database_window_has_steps(main_module, monkeypatch, qt_app):
    """Окно о повреждении: заголовок, папка backup и шаги восстановления."""
    recorder = CriticalRecorder()
    monkeypatch.setattr(QMessageBox, "critical", recorder)

    problem = main_module._database_corrupt_message()
    assert main_module._show_database_problem(problem) is True

    assert len(recorder.calls) == 1
    call = recorder.calls[0]
    assert call["title"] == main_module.DATABASE_CORRUPT_TITLE
    assert "повреждён" in call["text"]
    assert "backup" in call["text"]
    assert "contracts.db" in call["text"]
    # Шаги пронумерованы — оператору нужна инструкция, а не диагноз.
    assert "1." in call["text"] and "4." in call["text"]


def test_startup_checks_healthy_database_makes_backup_once(main_module, monkeypatch,
                                                           tmp_path):
    """Здоровая база: копия появляется при первом вызове и не дублируется."""
    import db.database as database

    db_path = tmp_path / "contracts.db"
    _make_database(db_path)
    monkeypatch.setattr(database, "DB_PATH", str(db_path))

    assert main_module._startup_database_checks() == ""
    backup_dir = tmp_path / "backup"
    first = sorted(backup_dir.glob("*.db"))
    assert len(first) == 1, "ежедневная копия не создана"

    assert main_module._startup_database_checks() == ""
    assert len(sorted(backup_dir.glob("*.db"))) == 1, "копия продублирована"


def test_startup_checks_missing_database_is_not_an_error(main_module, monkeypatch,
                                                         tmp_path):
    """Базы ещё нет (первый запуск) — ни ошибки, ни копии."""
    import db.database as database

    monkeypatch.setattr(database, "DB_PATH", str(tmp_path / "contracts.db"))

    assert main_module._startup_database_checks() == ""
    assert not (tmp_path / "backup").exists()


def test_startup_checks_corrupt_database_returns_message(main_module, monkeypatch,
                                                         tmp_path):
    """Битый файл: причина уходит в журнал и возвращается для окна."""
    import db.database as database

    db_path = tmp_path / "contracts.db"
    db_path.write_bytes(b"broken database" * 100)
    monkeypatch.setattr(database, "DB_PATH", str(db_path))

    problem = main_module._startup_database_checks()

    assert problem, "окно о повреждении не подготовлено"
    assert "повреждён" in problem
    # Копию битой базы не делаем: она затёрла бы свежие копии в ротации.
    assert not (tmp_path / "backup").exists()
