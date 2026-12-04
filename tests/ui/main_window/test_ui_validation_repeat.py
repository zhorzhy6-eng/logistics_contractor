#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Повторные замечания не показываются второй раз (ui/main_window/data.py).

Зачем
-----
В журнале оператора один и тот же диалог «замечаний=9» повторялся десятки
раз: форма не менялась, а перед каждым договором снова появлялось окно с
тем же списком. Оператор привыкает жать «Создать договор» не читая — защита
от ошибок обесценивается.

Правило шага 04.12.2026: если набор замечаний ТОТ ЖЕ, что оператор уже
принял в этом окне, диалог не показывается (в статус-баре — короткая
запись). Изменился набор — диалог снова. Ошибки показываются ВСЕГДА.

Полное окно не строится: слот вызывается у заглушки QMainWindow (нужны
только statusBar и журнал действий), модальное окно подменяется.
"""

import pytest
from PyQt5.QtWidgets import QMainWindow, QMessageBox

from core.validation.validator import ValidationReport
from ui.main_window.data import DataMixin


class WindowStub(DataMixin, QMainWindow):
    """Заглушка главного окна: только то, что нужно слоту."""

    def __init__(self):
        super().__init__()
        self.actions = []

    def _log_ui_action(self, name, **details):
        self.actions.append(name)


@pytest.fixture
def dialog_calls(monkeypatch):
    """Подменяет модальное окно: ответ задаётся в тесте, вызовы считаются."""
    calls = {"answers": [], "shown": 0}

    def fake_exec(box):
        calls["shown"] += 1
        if calls["answers"]:
            return calls["answers"].pop(0)
        return QMessageBox.No

    monkeypatch.setattr(QMessageBox, "exec_", fake_exec)
    return calls


def warning_report(*items) -> ValidationReport:
    return ValidationReport(warnings=list(items or ("Реквизиты перевозчика не заполнены",)))


def test_clean_report_needs_no_dialog(qt_app, dialog_calls):
    """Чистый отчёт — сразу True, окна нет."""
    window = WindowStub()

    assert DataMixin._confirm_validation(window, ValidationReport()) is True
    assert dialog_calls["shown"] == 0


def test_first_time_shows_dialog_and_remembers(qt_app, dialog_calls):
    """Первый раз — диалог; «Создать договор» запоминает набор замечаний."""
    window = WindowStub()
    dialog_calls["answers"] = [QMessageBox.Yes]

    assert DataMixin._confirm_validation(window, warning_report()) is True
    assert dialog_calls["shown"] == 1

    # Тот же набор — второй раз окна нет.
    assert DataMixin._confirm_validation(window, warning_report()) is True
    assert dialog_calls["shown"] == 1


def test_changed_warnings_show_dialog_again(qt_app, dialog_calls):
    """Форма изменилась — другой набор замечаний, диалог снова."""
    window = WindowStub()
    dialog_calls["answers"] = [QMessageBox.Yes, QMessageBox.Yes]

    assert DataMixin._confirm_validation(window, warning_report("Замечание А"))
    assert dialog_calls["shown"] == 1

    assert DataMixin._confirm_validation(window, warning_report("Замечание Б"))
    assert dialog_calls["shown"] == 2


def test_refusal_does_not_remember(qt_app, dialog_calls):
    """«Исправить» — решение не запоминается: следующий раз окно снова."""
    window = WindowStub()
    dialog_calls["answers"] = [QMessageBox.No, QMessageBox.No]

    assert DataMixin._confirm_validation(window, warning_report()) is False
    assert dialog_calls["shown"] == 1

    assert DataMixin._confirm_validation(window, warning_report()) is False
    assert dialog_calls["shown"] == 2


def test_errors_are_always_shown(qt_app, dialog_calls):
    """Ошибки не «запоминаются»: они показываются при каждом создании."""
    window = WindowStub()
    dialog_calls["answers"] = [QMessageBox.Yes, QMessageBox.Yes]
    report = ValidationReport(errors=["Не указан номер договора"], warnings=["Мелочь"])

    assert DataMixin._confirm_validation(window, report) is True
    assert DataMixin._confirm_validation(window, report) is True

    assert dialog_calls["shown"] == 2, "ошибка скрыта повтором"


def test_signature_depends_on_errors_and_warnings():
    """Отпечаток различает ошибки, замечания и пустой отчёт."""
    first = ValidationReport(warnings=["A"])
    second = ValidationReport(warnings=["A"])
    other = ValidationReport(warnings=["B"])
    with_error = ValidationReport(errors=["E"], warnings=["A"])

    assert DataMixin._validation_signature(first) == DataMixin._validation_signature(second)
    assert DataMixin._validation_signature(first) != DataMixin._validation_signature(other)
    assert DataMixin._validation_signature(first) != DataMixin._validation_signature(with_error)
    assert DataMixin._validation_signature(ValidationReport()) == ((), ())


def test_status_bar_reports_repeat(qt_app, dialog_calls):
    """Повтор объясняется в статус-баре, а не молчанием."""
    window = WindowStub()
    dialog_calls["answers"] = [QMessageBox.Yes]
    DataMixin._confirm_validation(window, warning_report())

    DataMixin._confirm_validation(window, warning_report())

    assert "уже приняли" in window.statusBar().currentMessage()
