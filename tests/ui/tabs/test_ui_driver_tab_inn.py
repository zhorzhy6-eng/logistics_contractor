#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Вкладка «Водитель»: ИНН и кнопка поиска в сервисе ФНС.

Что проверяется:

  * поле ИНН есть на вкладке, get_data() отдаёт его, fill_data() заполняет,
    clear() очищает;
  * кнопка «🔎» просит подтверждение и НЕ отправляет данные без согласия;
  * найденный ИНН (state=1) подставляется в поле;
  * «не найден» (state=0) поле не трогает и сообщает об этом;
  * капча и недоступность сервиса не считаются ошибкой программы — поле
    остаётся пустым, оператор получает текст.

Сеть подменяется: настоящих запросов в ФНС нет, данные синтетические.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt5.QtWidgets import QApplication, QMessageBox, QPushButton  # noqa: E402

SYNTHETIC_INN = "500100732259"


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def tab(isolated_db, qt_app):
    from ui.tabs.driver_tab import DriverTab

    widget = DriverTab()
    yield widget
    widget.deleteLater()


@pytest.fixture
def dialogs(monkeypatch):
    """Модальные окна не должны останавливать тест: запоминаем вызовы."""
    from ui.tabs import driver_tab as module

    shown = {"question": [], "information": [], "warning": []}
    monkeypatch.setattr(
        module.QMessageBox, "question",
        staticmethod(lambda *args, **kwargs: shown["question"].append(args)
                     or QMessageBox.Yes),
    )
    monkeypatch.setattr(
        module.QMessageBox, "information",
        staticmethod(lambda *args, **kwargs: shown["information"].append(args)),
    )
    monkeypatch.setattr(
        module.QMessageBox, "warning",
        staticmethod(lambda *args, **kwargs: shown["warning"].append(args)),
    )
    return shown


class FakeClient:
    """Подменяет клиент ФНС: возвращает заданный результат или падает."""

    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = []

    def find_inn(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.result


def patch_client(monkeypatch, client):
    from infrastructure.api import fns_inn

    monkeypatch.setattr(fns_inn, "FnsInnClient", lambda *a, **k: client)
    return client


def fill_passport(tab):
    tab.full_name.setText("Тестов Тест Тестович")
    tab.passport_series.setText("45 09")
    tab.passport_number.setText("123456")
    tab.birth_date.setDate(tab.birth_date.date().currentDate())


# ─────────────────────────────────────────────────────────────
# Поле ИНН
# ─────────────────────────────────────────────────────────────

def test_inn_field_exists(tab):
    assert tab.inn is not None
    assert tab.btn_find_inn.text() == "🔎"
    assert isinstance(tab.btn_find_inn, QPushButton)


def test_inn_in_get_data(tab):
    tab.inn.setText(SYNTHETIC_INN)

    assert tab.get_data()["inn"] == SYNTHETIC_INN


def test_inn_filled_and_cleared(tab):
    tab.fill_data({"inn": SYNTHETIC_INN})
    assert tab.inn.text() == SYNTHETIC_INN

    tab.clear()
    assert tab.inn.text() == ""


def test_inn_not_touched_when_absent(tab):
    tab.inn.setText(SYNTHETIC_INN)

    tab.fill_data({"full_name": "Тестов Тест Тестович"})

    assert tab.inn.text() == SYNTHETIC_INN


# ─────────────────────────────────────────────────────────────
# Поиск в ФНС
# ─────────────────────────────────────────────────────────────

def test_find_inn_requires_passport(tab, dialogs):
    tab.full_name.setText("Тестов Тест Тестович")

    tab._on_find_inn()

    assert dialogs["warning"], "должно быть предупреждение о нехватке данных"


def test_find_inn_asks_before_sending(tab, dialogs, monkeypatch):
    from ui.tabs import driver_tab as module

    monkeypatch.setattr(
        module.QMessageBox, "question",
        staticmethod(lambda *args, **kwargs: QMessageBox.No),
    )
    client = patch_client(monkeypatch, FakeClient(result={"state": 1, "inn": SYNTHETIC_INN}))
    fill_passport(tab)

    tab._on_find_inn()

    assert client.calls == [], "без согласия данные не отправляются"
    assert tab.inn.text() == ""


def test_find_inn_fills_field(tab, dialogs, monkeypatch):
    client = patch_client(
        monkeypatch, FakeClient(result={"state": 1, "inn": SYNTHETIC_INN})
    )
    fill_passport(tab)

    tab._on_find_inn()

    assert tab.inn.text() == SYNTHETIC_INN
    assert client.calls[0]["full_name"] == "Тестов Тест Тестович"
    assert client.calls[0]["passport_series"] == "45 09"
    assert client.calls[0]["passport_number"] == "123456"


def test_find_inn_not_found_keeps_field(tab, dialogs, monkeypatch):
    patch_client(monkeypatch, FakeClient(result={"state": 0, "inn": ""}))
    fill_passport(tab)

    tab._on_find_inn()

    assert tab.inn.text() == ""
    assert dialogs["information"], "оператор должен узнать, что ИНН не найден"


def test_find_inn_bad_checksum_is_not_saved(tab, dialogs, monkeypatch):
    patch_client(monkeypatch, FakeClient(result={"state": 1, "inn": "500100732258"}))
    fill_passport(tab)

    tab._on_find_inn()

    assert tab.inn.text() == ""
    assert dialogs["warning"], "неверная контрольная сумма — предупреждение"


def test_find_inn_captcha(tab, dialogs, monkeypatch):
    from infrastructure.api import fns_inn

    patch_client(monkeypatch, FakeClient(error=fns_inn.FnsCaptchaRequired("капча")))
    fill_passport(tab)

    tab._on_find_inn()

    assert tab.inn.text() == ""
    assert dialogs["information"]


def test_find_inn_service_down(tab, dialogs, monkeypatch):
    from infrastructure.api import fns_inn

    patch_client(monkeypatch, FakeClient(error=fns_inn.FnsInnError("нет сети")))
    fill_passport(tab)

    tab._on_find_inn()

    assert tab.inn.text() == ""
    assert dialogs["warning"]


def test_find_inn_pending_reports(tab, dialogs, monkeypatch):
    patch_client(monkeypatch, FakeClient(result={"state": -1, "inn": ""}))
    fill_passport(tab)

    tab._on_find_inn()

    assert tab.inn.text() == ""
    assert dialogs["warning"]
