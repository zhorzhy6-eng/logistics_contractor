#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты сервиса входящей ЭТрН (services/etrn/incoming.py, PLAN-A S1.3).

Сервис отвечает за середину импорта: чтение файла, замечания (формат
``ИдФайл``, чужое имя, повтор), запись в журнал, разбор дат JCS, склейку
нескольких VIN в позиции груза и маппинг «титул → значения формы».
Окно применяет значения к виджетам и решает, что затирать (заказчик и
заявка — только в пустые поля).

Qt, сети и рабочей базы нет: журнал и парсер подменяются.
"""

from __future__ import annotations

import pytest

from core.etrn.parser import IncomingTitleError
from services.etrn import incoming
from services.etrn.incoming import (
    IncomingFileError,
    IncomingForm,
    incoming_form,
    incoming_vehicles,
    load_incoming_file,
    remember_incoming,
    split_incoming_datetime,
)


def make_title() -> dict:
    """Разобранный титул: как будто пришёл от контрагента (синтетика)."""
    return {
        "id_file": "ON_TRNACLGROT_2BE_test",
        "number": "ГАК-777/1", "date": "02.11.2026",
        "order_number": "З-55", "order_date": "01.11.2026",
        "customer": {"name": "ООО Заказчик", "inn": "7717156893",
                     "kpp": "771701001", "phone": "+79007654321"},
        "vehicle": {
            "plate": "Х456УК99", "type": "Автовоз",
            "capacity": "20", "volume": "120", "owner_type": "3",
            "lease": {"number": "А-7", "date": "01.02.2026",
                      "inn": "7701234560"},
        },
        "trailer": {
            "plate": "ЕВ777799", "type": "Полуприцеп",
            "capacity": "21", "volume": "125", "owner_type": "3",
            "lease": {"number": "Т-9", "date": "02.02.2026",
                      "inn": "7705555558"},
        },
        "cargo": [
            {"name": "JETOUR DASHING EC3DLUFD2TC018297", "mass": "1963",
             "length": "4.5", "width": "1.9", "height": "1.6"},
            {"name": ("LMGMU1G89T1331711 M8MC LMGMU1G88T1331764 M8MC "
                      "LMGJU3G82T1066452 GS8IIFL LMGJU3G83T1066945 GS8IIFL"),
             "mass": "10000", "length": "5", "width": "2", "height": "2"},
        ],
        "loading": {
            "address": "Погрузка 1 — Московская обл, склад 5",
            "datetime": "02.11.2026T12:00:00+03:00",
            "arrive": "02.11.2026T10:00:00+03:00",
        },
    }


# ─────────────────────────────────────────────────────────────
# load_incoming_file: чтение, разбор, замечания
# ─────────────────────────────────────────────────────────────

def test_load_incoming_file_collects_notes(tmp_path, monkeypatch):
    """Чтение + разбор + замечания: формат, имя, повтор — по порядку."""
    source = tmp_path / "чужое.xml"
    source.write_bytes(b"<xml/>")
    monkeypatch.setattr(incoming, "parse_title", lambda payload: make_title())
    monkeypatch.setattr(incoming, "sha256_of", lambda payload: "abc123")
    monkeypatch.setattr(incoming, "id_file_problems", lambda value: ["формат"])
    monkeypatch.setattr(
        incoming, "file_name_matches", lambda id_file, name: False,
    )
    monkeypatch.setattr(
        incoming, "find_incoming",
        lambda id_file, sha256: {"processed_at": "09.12.2026 10:00"},
    )

    loaded = load_incoming_file(str(source))

    assert loaded.path == str(source)
    assert loaded.payload == b"<xml/>"
    assert loaded.checksum == "abc123"
    assert loaded.title["number"] == "ГАК-777/1"
    assert len(loaded.notes) == 3
    assert loaded.notes[0] == "формат"
    assert "не совпадает с @ИдФайл" in loaded.notes[1]
    assert "уже разбирали 09.12.2026 10:00" in loaded.notes[2]


def test_load_incoming_file_new_file_has_no_duplicate_note(
        tmp_path, monkeypatch):
    """Новый файл с правильным именем — замечаний нет."""
    source = tmp_path / "ON_TRNACLGROT_ok.xml"
    source.write_bytes(b"<xml/>")
    monkeypatch.setattr(incoming, "parse_title", lambda payload: make_title())
    monkeypatch.setattr(incoming, "sha256_of", lambda payload: "abc")
    monkeypatch.setattr(incoming, "id_file_problems", lambda value: [])
    monkeypatch.setattr(
        incoming, "file_name_matches", lambda id_file, name: True,
    )
    monkeypatch.setattr(incoming, "find_incoming", lambda id_file, sha: None)

    loaded = load_incoming_file(str(source))

    assert loaded.notes == ()


def test_load_incoming_file_read_error(tmp_path, monkeypatch):
    """Файла нет / не читается → IncomingFileError(kind='read')."""
    with pytest.raises(IncomingFileError) as excinfo:
        load_incoming_file(str(tmp_path / "нет.xml"))

    assert excinfo.value.kind == "read"
    assert "Файл не прочитан:" in excinfo.value.message


def test_load_incoming_file_parse_error(tmp_path, monkeypatch):
    """Не титул Т1 → IncomingFileError(kind='parse') с текстом парсера."""
    source = tmp_path / "bad.xml"
    source.write_bytes(b"<xml/>")

    def broken(payload):
        raise IncomingTitleError("Это не титул грузоотправителя")

    monkeypatch.setattr(incoming, "parse_title", broken)

    with pytest.raises(IncomingFileError) as excinfo:
        load_incoming_file(str(source))

    assert excinfo.value.kind == "parse"
    assert excinfo.value.message == "Это не титул грузоотправителя"


def test_load_incoming_file_journal_failure_is_swallowed(
        tmp_path, monkeypatch, caplog):
    """Сбой чтения журнала не мешает импорту — только предупреждение."""
    source = tmp_path / "ON_TRNACLGROT_ok.xml"
    source.write_bytes(b"<xml/>")
    monkeypatch.setattr(incoming, "parse_title", lambda payload: make_title())
    monkeypatch.setattr(incoming, "sha256_of", lambda payload: "abc")
    monkeypatch.setattr(incoming, "id_file_problems", lambda value: [])
    monkeypatch.setattr(
        incoming, "file_name_matches", lambda id_file, name: True,
    )

    def broken(id_file, sha256):
        raise RuntimeError("база недоступна")

    monkeypatch.setattr(incoming, "find_incoming", broken)

    with caplog.at_level("WARNING", logger="services.etrn.incoming"):
        loaded = load_incoming_file(str(source))

    assert loaded.notes == ()
    assert "Журнал входящих: RuntimeError" in caplog.text


# ─────────────────────────────────────────────────────────────
# Разбор даты-времени и VIN
# ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw,expected", [
    ("02.11.2026T12:00:00+03:00",
     {"date": "02.11.2026", "time": "12:00", "timezone": "+03:00"}),
    ("02.11.2026 09:00",
     {"date": "02.11.2026", "time": "09:00", "timezone": ""}),
    ("02.11.2026",
     {"date": "02.11.2026", "time": "", "timezone": ""}),
    ("", {"date": "", "time": "", "timezone": ""}),
    ("не дата", {"date": "не дата", "time": "", "timezone": ""}),
])
def test_split_incoming_datetime(raw, expected):
    """ISO-дата JCS и обычные варианты разбираются одинаково."""
    assert split_incoming_datetime(raw) == expected


def test_incoming_vehicles_split_multiple_vins():
    """Четыре VIN в одной позиции → четыре машины, масса делится."""
    title = {"cargo": [{
        "name": ("LMGMU1G89T1331711 M8MC LMGMU1G88T1331764 M8MC "
                 "LMGJU3G82T1066452 GS8IIFL LMGJU3G83T1066945 GS8IIFL"),
        "mass": "10001", "length": "5", "width": "2", "height": "2",
    }]}

    vehicles = incoming_vehicles(title)

    assert len(vehicles) == 4
    assert [v["vin"] for v in vehicles] == [
        "LMGMU1G89T1331711", "LMGMU1G88T1331764",
        "LMGJU3G82T1066452", "LMGJU3G83T1066945",
    ]
    assert sum(int(v["mass"]) for v in vehicles) == 10001
    assert vehicles[0]["mass"] == "2501"   # остаток — первой машине
    assert all(v["brand_model"] for v in vehicles)
    assert all(v["places"] == "1" for v in vehicles)
    assert all(v["length"] == "5" for v in vehicles)


def test_incoming_vehicles_single_vin_and_no_vin():
    """Обычный формат (марка + VIN) и позиция без VIN не ломаются."""
    title = {"cargo": [
        {"name": "JETOUR DASHING EC3DLUFD2TC018297", "mass": "1963"},
        {"name": "Тестовое авто", "mass": "1600", "length": "4.2"},
    ]}

    vehicles = incoming_vehicles(title)

    assert vehicles[0]["vin"] == "EC3DLUFD2TC018297"
    assert vehicles[0]["brand_model"] == "JETOUR DASHING"
    assert vehicles[0]["mass"] == "1963"
    assert vehicles[1]["vin"] == ""
    assert vehicles[1]["brand_model"] == "Тестовое авто"
    assert vehicles[1]["mass"] == "1600"
    assert vehicles[1]["length"] == "4.2"


# ─────────────────────────────────────────────────────────────
# incoming_form: титул → значения формы
# ─────────────────────────────────────────────────────────────

def test_incoming_form_maps_all_fields():
    """Титул раскладывается по полям формы, включая даты JCS и груз."""
    form = incoming_form(make_title())

    assert isinstance(form, IncomingForm)
    assert form.number == "ГАК-777/1"
    assert form.date == "02.11.2026"
    assert form.order_number == "З-55"
    assert form.order_date == "01.11.2026"
    assert form.customer_name == "ООО Заказчик"
    assert form.customer_inn == "7717156893"
    assert form.customer_phone == "+79007654321"
    assert form.vehicle_type == "Автовоз"
    assert form.vehicle_capacity == "20"
    assert form.vehicle_volume == "120"
    assert form.vehicle_owner_type == "3"
    assert form.lease_number == "А-7"
    assert form.lease_date == "01.02.2026"
    assert form.lease_inn == "7701234560"
    assert form.trailer_type == "Полуприцеп"
    assert form.trailer_capacity == "21"
    assert form.trailer_volume == "125"
    assert form.trailer_owner_type == "3"
    assert form.trailer_lease_number == "Т-9"
    assert form.trailer_lease_date == "02.02.2026"
    assert form.trailer_lease_inn == "7705555558"
    assert form.loading_address == "Погрузка 1 — Московская обл, склад 5"
    assert form.loading_date == "02.11.2026"
    assert form.loading_time == "10:00"
    assert form.loading_depart_time == "12:00"
    assert form.loading_timezone == "+03:00"
    assert len(form.vehicles) == 5
    assert form.vehicles[0]["vin"] == "EC3DLUFD2TC018297"


def test_incoming_form_trailer_without_plate_keeps_only_lease():
    """Без номера прицепа тип/параметры не берутся, аренда — берётся."""
    title = make_title()
    title["trailer"] = {
        "lease": {"number": "Т-9", "date": "02.02.2026",
                  "inn": "7705555558"},
    }

    form = incoming_form(title)

    assert form.trailer_type == ""
    assert form.trailer_capacity == ""
    assert form.trailer_volume == ""
    assert form.trailer_owner_type == ""
    assert form.trailer_lease_number == "Т-9"
    assert form.trailer_lease_inn == "7705555558"


def test_incoming_form_empty_title_gives_empty_form():
    """Пустой титул не падает: все поля пустые, машин нет."""
    form = incoming_form({})

    assert form == IncomingForm()
    assert form.vehicles == ()


def test_incoming_form_depart_only_fills_time_and_date():
    """Есть только время убытия → дата и время убытия заполняются."""
    title = make_title()
    title["loading"] = {"datetime": "03.11.2026T08:15:00+05:00"}

    form = incoming_form(title)

    assert form.loading_date == "03.11.2026"
    assert form.loading_time == "08:15"
    assert form.loading_depart_time == "08:15"
    assert form.loading_timezone == "+05:00"


# ─────────────────────────────────────────────────────────────
# remember_incoming: журнал
# ─────────────────────────────────────────────────────────────

def test_remember_incoming_writes_ledger(monkeypatch):
    """В журнал уходят ИдФайл, sha256, титул и имя файла."""
    saved = []
    monkeypatch.setattr(
        incoming, "save_incoming",
        lambda **kwargs: saved.append(kwargs) or 1,
    )
    title = make_title()

    ok = remember_incoming(title, r"C:\files\чужое.xml", "abc123")

    assert ok is True
    assert saved and saved[0]["id_file"] == "ON_TRNACLGROT_2BE_test"
    assert saved[0]["sha256"] == "abc123"
    assert saved[0]["title"] is title
    assert saved[0]["file_name"] == "чужое.xml"


def test_remember_incoming_ledger_failure_is_swallowed(monkeypatch, caplog):
    """Сбой журнала не роняет импорт: False и предупреждение в лог."""
    def broken(**kwargs):
        raise RuntimeError("диск занят")

    monkeypatch.setattr(incoming, "save_incoming", broken)

    with caplog.at_level("WARNING", logger="services.etrn.incoming"):
        ok = remember_incoming(make_title(), "on.xml", "abc")

    assert ok is False
    assert "Журнал входящих: RuntimeError" in caplog.text
