#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Вкладка «Водитель»: универсальный документ, удостоверяющий личность.

Проверяется то, ради чего шаг CIS-PASSPORT.2:

  * вид, страна, номер и срок действия иностранного документа (ID-карта
    Кыргызской Республики) заполняются и возвращаются из get_data();
  * длинный буквенно-цифровой номер ВУ (DL...) не обрезается;
  * буквенная серия (AB12, ZI) не чистится от букв, а российская «6024»
    по-прежнему становится «60 24»;
  * пустые даты выдачи и срока действия отдаются пустой строкой, а не
    сегодняшним числом;
  * clear() очищает новые поля.

Qt поднимается в offscreen-режиме, база — временная (isolated_db).
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt5.QtWidgets import QApplication  # noqa: E402


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def tab(qt_app, isolated_db):
    from ui.tabs.driver_tab import DriverTab

    widget = DriverTab()
    yield widget
    widget.deleteLater()


FOREIGN_ID_CARD = {
    "full_name": "Иванов Иван Иванович",
    "birth_date": "1990-02-01",
    "birth_place": "Кыргызская Республика",
    "document_type": "ID-карта",
    "document_country": "Кыргызской Республики",
    "passport_series": "",
    "passport_number": "ID0000001",
    "passport_issue_date": "",
    "document_expiry_date": "2031-12-31",
    "passport_issuer": "",
    "license_series": "ZI",
    "license_number": "DL0000002",
    "license_issue_date": "2022-05-30",
    "license_expiry_date": "2032-05-30",
    "license_categories": "A, B, BE, C, C1E, CE, D, D1",
}


def test_foreign_identity_document_fields_are_filled(tab):
    tab.fill_data(FOREIGN_ID_CARD)
    data = tab.get_data()

    assert data["document_type"] == "ID-карта"
    assert data["document_country"] == "Кыргызской Республики"
    assert data["passport_number"] == "ID0000001"
    assert data["passport_series"] == ""
    assert data["passport_issue_date"] == ""
    assert data["document_expiry_date"] == "2031-12-31"
    assert data["license_series"] == "ZI"
    assert data["license_number"] == "DL0000002"
    assert data["license_categories"] == "A, B, BE, C, C1E, CE, D, D1"


def test_long_alphanumeric_numbers_are_not_truncated_or_cleaned(tab):
    tab.fill_data(
        {
            "passport_series": "AB12",
            "passport_number": "AB1234567",
            "license_series": "ZI",
            "license_number": "DL0503013",
        }
    )
    data = tab.get_data()

    assert data["passport_series"] == "AB12"
    assert data["passport_number"] == "AB1234567"
    assert data["license_series"] == "ZI"
    assert data["license_number"] == "DL0503013"


def test_russian_numeric_series_is_formatted_as_before(tab):
    tab.fill_data(
        {"passport_series": "6024", "passport_number": "123456",
         "license_series": "9936", "license_number": "123456"}
    )
    data = tab.get_data()

    assert data["passport_series"] == "60 24"
    assert data["license_series"] == "99 36"


def test_clear_clears_document_and_returns_empty_dates(tab):
    tab.fill_data(FOREIGN_ID_CARD)
    assert tab.get_data()["document_expiry_date"] == "2031-12-31"

    tab.clear()
    data = tab.get_data()

    assert data["document_type"] == ""
    assert data["document_country"] == ""
    assert data["passport_number"] == ""
    assert data["passport_issue_date"] == ""
    assert data["document_expiry_date"] == ""
