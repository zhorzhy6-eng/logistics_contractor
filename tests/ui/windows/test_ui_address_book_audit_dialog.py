#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Окно «Проверка справочника адресов» (ui/address_book_audit_dialog.py).

Зачем
-----
Справочник оператора собирался импортами файлов дилеров, и после них
оставались дефекты: наименование юрлица в адресе, города «санкт-» и
«Оренбургская», дубли. Правила проверки — в `db/crud/addresses.py`
(проверены в tests/integration/db/test_db_address_audit.py), а здесь —
что окно показывает результат понятно и ничего не правит.

База не нужна: чтение отчёта подменяется через monkeypatch
`ui.address_book_audit_dialog.audit_addresses`.
"""

import pytest
from PyQt5.QtWidgets import QMessageBox

import ui.address_book_audit_dialog as audit_module

AUDIT = {
    "total": 618,
    "duplicates_count": 2,
    "duplicates": [
        {"point_type": "unloading", "address": "г. Мурманск, пр. Кольский, д. 53",
         "ids": [10, 11], "count": 2},
        {"point_type": "loading", "address": "г. Чехов, д. 1",
         "ids": [20, 21, 22], "count": 3},
    ],
    "name_in_address_count": 1,
    "name_in_address": [
        {"id": 30, "address": "ООО «АВТОЮГ СТАВРОПОЛЬ»", "salon_name": ""},
    ],
    "empty_address_count": 1,
    "empty_address": [40],
    "empty_city_count": 1,
    "empty_city": [{"id": 50, "address": "г. Великий Новгород, ул. Тестовая, 1"}],
    "suspicious_city_count": 2,
    "suspicious_city": [
        {"id": 60, "address": "г. Сургут, ул. Тестовая, 2", "city": "санкт-",
         "reason": "город обрезан"},
        {"id": 61, "address": "г. Оренбург, ул. Тестовая, 3",
         "city": "Оренбургская", "reason": "вместо города регион"},
    ],
}


@pytest.fixture
def loader(monkeypatch):
    """Подменяет чтение справочника и запоминает вызовы."""
    calls = []

    def fake_audit(**kwargs):
        calls.append(kwargs)
        return {key: value for key, value in AUDIT.items()}

    monkeypatch.setattr(audit_module, "audit_addresses", fake_audit)
    return calls


@pytest.fixture(autouse=True)
def no_dialogs(monkeypatch):
    """Модальные окна подменяются (offscreen-режим)."""
    seen = {"critical": [], "information": []}
    monkeypatch.setattr(
        QMessageBox, "critical",
        staticmethod(lambda parent, title, text, *a, **k: seen["critical"].append(text)),
    )
    monkeypatch.setattr(
        QMessageBox, "information",
        staticmethod(lambda parent, title, text, *a, **k: seen["information"].append(text)),
    )
    return seen


def make_dialog(qt_app):
    return audit_module.AddressBookAuditDialog()


# ─────────────────────────────────────────────────────────────
# 1. Раскладка отчёта в строки
# ─────────────────────────────────────────────────────────────

def test_problems_cover_all_categories():
    """Каждая категория отчёта попадает в таблицу."""
    problems = audit_module.audit_problems(AUDIT)
    categories = [row[0] for row in problems]

    assert categories.count("Дубли адресов") == 2
    assert categories.count("Наименование в адресе") == 1
    assert categories.count("Пустой адрес") == 1
    assert categories.count("Нет города") == 1
    assert categories.count("Сомнительный город") == 2


def test_duplicate_row_shows_ids_and_point_type():
    """У дубля видны записи и что это — погрузка или выгрузка."""
    problems = audit_module.audit_problems(AUDIT)
    duplicate = problems[0]

    assert duplicate[1] == "10, 11"
    assert "выгрузка" in duplicate[2]
    assert "записей: 2" in duplicate[2]


def test_city_row_shows_reason():
    """Сомнительный город показывает причину, а не только значение."""
    problems = audit_module.audit_problems(AUDIT)
    city = next(row for row in problems if row[0] == "Сомнительный город")

    assert "санкт-" in city[2]
    assert "город обрезан" in city[2]


def test_summary_counts():
    """Шапка перечисляет счётчики по категориям."""
    text = audit_module.summary_text(AUDIT)

    assert "Записей 618" in text
    assert "дублей 2" in text
    assert "наименование в адресе 1" in text
    assert "без города 1" in text
    assert "сомнительный город 2" in text


def test_empty_audit_has_no_problems():
    """Пустой отчёт — пустая таблица и ноль проблем."""
    empty = {"total": 0, "duplicates": [], "name_in_address": [],
             "empty_address": [], "empty_city": [], "suspicious_city": []}

    assert audit_module.audit_problems(empty) == []


# ─────────────────────────────────────────────────────────────
# 2. Окно
# ─────────────────────────────────────────────────────────────

def test_dialog_fills_table(qt_app, loader):
    """Таблица заполняется строками отчёта, шапка — счётчиками."""
    dialog = make_dialog(qt_app)

    assert dialog.table.columnCount() == len(audit_module.COLUMNS)
    assert dialog.table.rowCount() == 7
    assert "Записей 618" in dialog.summary_label.text()
    assert "618" in dialog.summary_label.text()


def test_dialog_reads_book_once_at_open(qt_app, loader):
    """Открытие окна читает справочник один раз; «Обновить» — ещё раз."""
    dialog = make_dialog(qt_app)
    assert len(loader) == 1

    dialog.reload()

    assert len(loader) == 2


def test_dialog_has_no_edit_buttons(qt_app, loader):
    """Окно только читает: кнопок удаления/правки в нём нет."""
    dialog = make_dialog(qt_app)

    assert dialog.btn_reload.text() == "Обновить"
    assert dialog.btn_close.text() == "Закрыть"
    names = [button.text() for button in dialog.findChildren(type(dialog.btn_close))]
    assert not any("Удал" in name or "Редакт" in name for name in names)


def test_dialog_clean_book_message(qt_app, monkeypatch):
    """Чистый справочник — «проблем не найдено»."""
    monkeypatch.setattr(
        audit_module, "audit_addresses",
        lambda **kwargs: {"total": 3, "duplicates": [], "name_in_address": [],
                          "empty_address": [], "empty_city": [],
                          "suspicious_city": []},
    )
    dialog = make_dialog(qt_app)

    assert dialog.table.rowCount() == 0
    assert "не найдено" in dialog.status_label.text()


def test_dialog_read_error_is_shown(qt_app, monkeypatch, no_dialogs):
    """Ошибка чтения базы — окно с причиной, окно не падает."""

    def broken(**kwargs):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(audit_module, "audit_addresses", broken)
    dialog = make_dialog(qt_app)

    assert dialog.table.rowCount() == 0
    assert no_dialogs["critical"], "оператор не узнал о проблеме"
