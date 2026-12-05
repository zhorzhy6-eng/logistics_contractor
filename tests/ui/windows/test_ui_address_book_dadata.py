#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты карточки записи справочника: блок «Данные из DaData (для ЭТрН)».

Проверяется ui/address_book_dialog.py::EditAddressDialog:

  * при открытии записи без данных DaData блок свёрнут — карточка
    справочника не выглядит формой накладной;
  * при открытии записи с данными DaData блок раскрыт и поля заполнены;
  * кнопка «Заполнить из DaData» раскладывает ответ сервиса по полям и
    пишет служебные поля (ГАР, координаты) в get_details();
  * get_details() отдаёт значения для set_address_details, get_data() —
    прежние семь граф договора (контракт не менялся).

Сеть не используется: клиент DaData подменяется заглушкой.
Все данные синтетические.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from ui.address_book_dialog import (  # noqa: E402
    DETAILS_COLUMNS,
    EditAddressDialog,
)

CLEANED = {
    "value": "г Москва, ул Земляной Вал, д 9",
    "city": "Москва",
    "street": "ул Земляной Вал",
    "house": "9",
    "region": "г Москва",
    "postal_code": "105064",
    "fias_id": "0c5b2444-70a0-4932-980c-b4dc0d3f02b5",
    "geo_lat": "55.75",
    "geo_lon": "37.65",
    "region_code": "77",
    "settlement": "",
    "area": "",
    "block": "",
    "timezone": "UTC+3",
    "timezone_offset": "+03:00",
}

PARTY = {
    "inn": "7701234567",
    "kpp": "770101001",
    "ogrn": "1027700132195",
    "phone": "+7 495 123-45-67",
    "email": "info@example.ru",
    "status": "ACTIVE",
}


class FakeDadataClient:
    """Заглушка клиента: те же методы, что у infra-клиента."""

    def __init__(self, *args, **kwargs):
        self.cleaned = CLEANED
        self.party = PARTY

    def clean_address(self, address):
        return self.cleaned

    def find_party_by_inn(self, inn):
        return self.party

    def suggest_parties(self, query, count=5):
        return [self.party]


@pytest.fixture
def fake_client(monkeypatch):
    """Подменяет DadataClient в модуле инфраструктуры (ленивый импорт)."""
    import infrastructure.api.dadata as dadata_module

    monkeypatch.setattr(dadata_module, "DadataClient", FakeDadataClient)
    return FakeDadataClient


@pytest.fixture
def quiet_messages(monkeypatch):
    """Модальные окна не должны останавливать тест."""
    from ui import address_book_dialog as dialog_module

    shown = []
    monkeypatch.setattr(
        dialog_module.QMessageBox, "information",
        staticmethod(lambda *args, **kwargs: shown.append(args)),
    )
    monkeypatch.setattr(
        dialog_module.QMessageBox, "warning",
        staticmethod(lambda *args, **kwargs: shown.append(args)),
    )
    return shown


# ─────────────────────────────────────────────────────────────
# Внешний вид карточки
# ─────────────────────────────────────────────────────────────

def test_details_block_collapsed_without_data(qt_app):
    dialog = EditAddressDialog(address="г Москва, ул Тестовая, 1")
    try:
        assert dialog.details_box.isChecked() is False
        assert dialog.postal_code_edit.text() == ""
    finally:
        dialog.deleteLater()


def test_details_block_expanded_when_record_has_data(qt_app):
    dialog = EditAddressDialog(
        address="г Москва, ул Земляной Вал, 9",
        details={"postal_code": "105064", "region_code": "77",
                 "salon_kpp": "770101001"},
    )
    try:
        assert dialog.details_box.isChecked() is True
        assert dialog.postal_code_edit.text() == "105064"
        assert dialog.region_code_edit.text() == "77"
        assert dialog.kpp_edit.text() == "770101001"
    finally:
        dialog.deleteLater()


def test_get_data_keeps_seven_contract_fields(qt_app):
    """Контракт с вкладками не менялся: в get_data те же семь ключей."""
    dialog = EditAddressDialog(
        address="г Уфа, ул Сельская, 65",
        date="05.12.2026",
        time_window="09:00–18:00",
        salon_name='ООО "КАР АЦ"',
        salon_code="JMR-A048",
        salon_inn="7701234567",
        salon_city="Уфа",
    )
    try:
        data = dialog.get_data()
    finally:
        dialog.deleteLater()

    assert set(data) == {
        "address", "date", "time_window",
        "salon_name", "salon_code", "salon_inn", "salon_city",
    }
    assert data["salon_code"] == "JMR-A048"


# ─────────────────────────────────────────────────────────────
# Кнопка «Заполнить из DaData»
# ─────────────────────────────────────────────────────────────

def test_fill_button_fills_address_and_party(qt_app, fake_client, quiet_messages):
    dialog = EditAddressDialog(
        address="Москва, Земляной Вал, 9",
        salon_inn="7701234567",
        salon_name='ООО "КАР АЦ"',
    )
    try:
        dialog._on_fill_dadata()

        assert dialog.postal_code_edit.text() == "105064"
        assert dialog.region_code_edit.text() == "77"
        assert dialog.region_edit.text() == "г Москва"
        assert dialog.street_edit.text() == "ул Земляной Вал"
        assert dialog.house_edit.text() == "9"
        assert dialog.timezone_edit.text() == "+03:00"
        assert dialog.kpp_edit.text() == "770101001"
        assert dialog.ogrn_edit.text() == "1027700132195"
        assert dialog.phone_edit.text() == "+7 495 123-45-67"
        assert dialog.status_detail_label.text() == "ACTIVE"

        # Блок раскрылся сам — оператор видит, что заполнилось.
        assert dialog.details_box.isChecked() is True
        # Отчёт показан (и в нём нет значений — только названия полей).
        assert quiet_messages
    finally:
        dialog.deleteLater()


def test_fill_button_returns_details_for_saving(qt_app, fake_client, quiet_messages):
    dialog = EditAddressDialog(address="Москва, Земляной Вал, 9")
    try:
        dialog._on_fill_dadata()
        details = dialog.get_details()
    finally:
        dialog.deleteLater()

    assert set(details) == set(DETAILS_COLUMNS)
    assert details["postal_code"] == "105064"
    assert details["region_code"] == "77"
    # Служебные поля в форме не показываются, но сохраняются.
    assert details["fias_id"].startswith("0c5b2444")
    assert details["geo_lat"] == "55.75"
    assert details["enriched_at"]


def test_fill_button_keeps_manual_values(qt_app, fake_client, quiet_messages):
    """Введённое вручную не затирается: правило «пустое заполняем»."""
    dialog = EditAddressDialog(
        address="Москва, Земляной Вал, 9",
        details={"salon_kpp": "770101999"},
    )
    try:
        dialog._on_fill_dadata()
        assert dialog.kpp_edit.text() == "770101999"
    finally:
        dialog.deleteLater()


def test_fill_without_key_shows_warning(qt_app, monkeypatch, quiet_messages):
    """Нет ключа DaData — предупреждение, а не падение."""
    import infrastructure.api.dadata as dadata_module

    def boom(*args, **kwargs):
        raise ValueError("DaData: ключ не найден")

    monkeypatch.setattr(dadata_module, "DadataClient", boom)

    dialog = EditAddressDialog(address="Москва")
    try:
        dialog._on_fill_dadata()
        assert dialog.postal_code_edit.text() == ""
        assert quiet_messages
    finally:
        dialog.deleteLater()
