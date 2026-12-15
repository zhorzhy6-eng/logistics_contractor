#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты сервиса генерации файла ЭТрН (services/etrn/generation.py, PLAN-A S1.2).

Сервис — середина между формой (окно) и ядром: проверки, ``ИдФайл``, XML,
XSD, путь в папке рейса, запись, копия импорта, уборка прежних XML. Без Qt
и без диалогов; окно по типу исключения показывает свой диалог.

Что закреплено:

* XML при фиксированных ``moment``/``guid`` и известных идентификаторах
  участников — **байт в байт** совпадает с эталоном до выноса (SHA-256 и
  длина в константах ниже; данные синтетические, из ``tools.etrn_audit``);
* идентификаторы участников запоминаются ДО проверки данных (как в окне);
* ошибки различаются по типу: неполные данные, ``ИдФайл``, сборка, XSD,
  существующий файл, запись;
* файл пишется, копия импорта ложится рядом, прежние XML рейса убираются,
  кроме новых.
"""

from __future__ import annotations

import hashlib
import os
from datetime import datetime

import pytest

from core.data.contract_data import ContractData
from core.etrn import EtrnDataError
from services.etrn import generation
from services.etrn.generation import (
    PreparedTitle,
    TitleBuildError,
    TitleExistsError,
    TitleIdentifierError,
    TitleSchemaError,
    TitleValidationError,
    TitleWriteError,
    long_path,
    prepare_title,
    remove_previous_titles,
    title_path,
    write_title,
)
from services.table_import import source_files
from tools.etrn_audit import _scenario

MOMENT = datetime(2026, 12, 15, 12, 0, 0)
GUID = "12345678-1234-1234-1234-123456789abc"

#: Эталон, снятый с прежней логики окна до выноса в сервис (15.12.2026):
#: те же данные, момент и GUID; синтетика из ``tools.etrn_audit``.
GOLDEN_SHA256 = "7008f3c3118e09288ea57e4c8b00b64594a1d21e14b138e7748abdcc810d77fc"
GOLDEN_BYTES = 4474

SENDER_ID = "2BM-9709112631-770901001-000000000000000"
CARRIER_ID = "2BM-6320033101-632001001-000000000000000"
CONSIGNEE_ID = "2BM-0276971419-027601001-000000000000000"


def make_title_data() -> dict:
    """Валидные данные Т1 с известными идентификаторами участников."""
    data = _scenario({
        "kind": "ooo", "address": "structure", "phone": True, "email": False,
        "trailer": True, "carrier_ip": False, "owner_type": "1",
        "mass": True, "plate": "А123ВС77",
    })
    data["sender"]["id"] = SENDER_ID
    data["carrier"]["id"] = CARRIER_ID
    data["consignee"]["id"] = CONSIGNEE_ID
    return data


@pytest.fixture(autouse=True)
def saved_participants(monkeypatch):
    """Запоминание id участников — без записи в рабочий конфиг."""
    saved: list[tuple[str, str]] = []
    monkeypatch.setattr(
        generation, "save_participant_id",
        lambda inn, value: saved.append((inn, value)),
    )
    return saved


# ─────────────────────────────────────────────────────────────
# Подготовка: XML и проверки
# ─────────────────────────────────────────────────────────────

def test_prepare_title_golden_bytes():
    """XML байт в байт совпадает с эталоном до выноса сервиса."""
    prepared = prepare_title(make_title_data(), moment=MOMENT, guid=GUID)

    assert isinstance(prepared, PreparedTitle)
    assert len(prepared.payload) == GOLDEN_BYTES
    assert hashlib.sha256(prepared.payload).hexdigest() == GOLDEN_SHA256
    assert prepared.id_file.startswith("ON_TRNACLGROT_")
    assert prepared.id_file.endswith("_" + GUID)
    assert prepared.file_name == prepared.id_file + ".xml"
    assert prepared.payload.startswith(
        b'<?xml version="1.0" encoding="windows-1251"?>'
    )


def test_prepare_title_payload_passes_schema():
    """Собранный XML проходит проверку по XSD тем же сервисом."""
    from core.etrn import validate_bytes

    prepared = prepare_title(make_title_data(), moment=MOMENT, guid=GUID)

    assert validate_bytes(prepared.payload) == []


def test_prepare_title_remembers_participant_ids(saved_participants):
    """id перевозчика и грузополучателя запоминаются по ИНН (до проверки)."""
    data = make_title_data()

    prepare_title(data, moment=MOMENT, guid=GUID)

    assert saved_participants == [
        (data["carrier"]["inn"], data["carrier"]["id"]),
        (data["consignee"]["inn"], data["consignee"]["id"]),
    ]


def test_prepare_title_remembers_ids_before_validation_error(saved_participants):
    """Даже если данные неполные, введённые id участников не теряются."""
    data = make_title_data()
    data["cargo"]["items"][0]["mass"] = ""

    with pytest.raises(TitleValidationError) as excinfo:
        prepare_title(data, moment=MOMENT, guid=GUID)

    assert any("масса" in problem for problem in excinfo.value.problems)
    assert len(saved_participants) == 2


def test_prepare_title_reports_validation_problems():
    """Неполные данные → TitleValidationError со списком замечаний."""
    data = make_title_data()
    data["document"]["number"] = ""

    with pytest.raises(TitleValidationError) as excinfo:
        prepare_title(data, moment=MOMENT, guid=GUID)

    error = excinfo.value
    assert error.kind == "validation"
    assert any("номер" in problem for problem in error.problems)


def test_prepare_title_wraps_identifier_error(monkeypatch):
    """Сбой сборки ИдФайл → TitleIdentifierError с текстом ядра."""
    def broken(**kwargs):
        raise EtrnDataError(["ИдФайл: нет участника"])

    monkeypatch.setattr(generation, "make_id_file", broken)

    with pytest.raises(TitleIdentifierError) as excinfo:
        prepare_title(make_title_data(), moment=MOMENT, guid=GUID)

    assert excinfo.value.kind == "identifier"
    assert "ИдФайл: нет участника" in excinfo.value.message


def test_prepare_title_wraps_build_error(monkeypatch):
    """Сбой сборки XML → TitleBuildError с текстом ядра."""
    def broken(*args, **kwargs):
        raise EtrnDataError(["нет обязательного блока"])

    monkeypatch.setattr(generation, "build_xml", broken)

    with pytest.raises(TitleBuildError) as excinfo:
        prepare_title(make_title_data(), moment=MOMENT, guid=GUID)

    assert excinfo.value.kind == "build"
    assert "нет обязательного блока" in excinfo.value.message


def test_prepare_title_reports_schema_errors(monkeypatch):
    """XML не прошёл XSD → TitleSchemaError со списком ошибок."""
    monkeypatch.setattr(
        generation, "validate_bytes",
        lambda payload: ["XSD: строка 1: тестовая ошибка"],
    )

    with pytest.raises(TitleSchemaError) as excinfo:
        prepare_title(make_title_data(), moment=MOMENT, guid=GUID)

    assert excinfo.value.kind == "schema"
    assert excinfo.value.problems == ("XSD: строка 1: тестовая ошибка",)


# ─────────────────────────────────────────────────────────────
# Путь и запись
# ─────────────────────────────────────────────────────────────

def test_title_path_in_ride_folder_or_explicit_folder(tmp_path):
    """Без папки — папка рейса от output_dir; с папкой — ровно она."""
    prepared = PreparedTitle("ID", "file.xml", b"<xml/>")
    contract = ContractData(
        contract={"number": "ТЛ-1", "date": "01.12.2026"},
        driver={"full_name": "Иванов Иван Иванович"},
    )

    in_ride = title_path(prepared, output_dir=str(tmp_path), contract=contract)
    assert in_ride.endswith("file.xml")
    assert os.path.dirname(in_ride) != str(tmp_path)
    assert os.path.isdir(os.path.dirname(in_ride))

    explicit = title_path(
        prepared, output_dir=str(tmp_path), contract=contract,
        folder=str(tmp_path / "рейс"),
    )
    assert explicit == os.path.join(str(tmp_path / "рейс"), "file.xml")


def test_write_title_writes_and_copies_imports(tmp_path):
    """Файл записан; файл импорта скопирован в «импорт/» рядом."""
    source = tmp_path / "исходная_таблица.xlsx"
    source.write_bytes(b"xlsx")
    source_files.register_import(source)
    prepared = PreparedTitle("ID", "doc.xml", b"<xml>ok</xml>")
    target = tmp_path / "ride" / "doc.xml"
    target.parent.mkdir()
    try:
        result = write_title(prepared, str(target))

        assert result == str(target)
        assert os.path.isfile(long_path(str(target)))
        with open(long_path(str(target)), "rb") as handle:
            assert handle.read() == b"<xml>ok</xml>"
        copied = tmp_path / "ride" / "импорт" / source.name
        assert copied.is_file()
    finally:
        source_files.clear()


def test_write_title_refuses_existing_file_until_overwrite(tmp_path):
    """Существующий файл не трогаем без overwrite; с overwrite — заменяем."""
    target = tmp_path / "doc.xml"
    target.write_bytes(b"old")
    prepared = PreparedTitle("ID", "doc.xml", b"new")

    with pytest.raises(TitleExistsError) as excinfo:
        write_title(prepared, str(target))

    assert excinfo.value.kind == "exists"
    assert excinfo.value.path == str(target)
    assert target.read_bytes() == b"old"

    write_title(prepared, str(target), overwrite=True)
    assert target.read_bytes() == b"new"


def test_write_title_wraps_os_error(tmp_path):
    """Запись в несуществующую папку → TitleWriteError с типом ошибки ОС."""
    prepared = PreparedTitle("ID", "doc.xml", b"x")
    target = tmp_path / "нет_папки" / "doc.xml"

    with pytest.raises(TitleWriteError) as excinfo:
        write_title(prepared, str(target))

    error = excinfo.value
    assert error.kind == "write"
    assert error.error_type == "FileNotFoundError"
    assert isinstance(error.__cause__, OSError)


def test_remove_previous_titles_keeps_new_files(tmp_path):
    """Прежние XML рейса удаляются; новые и не-XML остаются."""
    folder = tmp_path / "ride"
    folder.mkdir()
    old_one = folder / "ON_TRNACLGROT_old_one.xml"
    old_two = folder / "ON_TRNACLGROT_old_two.xml"
    new_one = folder / "ON_TRNACLGROT_new_one.xml"
    new_two = folder / "ON_TRNACLGROT_new_two.xml"
    foreign = folder / "договор.docx"
    wrong_ext = folder / "ON_TRNACLGROT_note.txt"
    for path in (old_one, old_two, new_one, new_two, foreign, wrong_ext):
        path.write_text("x", encoding="utf-8")

    remove_previous_titles(str(new_one), keep=[str(new_one), str(new_two)])

    assert not old_one.exists() and not old_two.exists()
    assert new_one.exists() and new_two.exists()
    assert foreign.exists() and wrong_ext.exists()

    # Без keep остаётся только keep_path.
    another = folder / "ON_TRNACLGROT_another.xml"
    another.write_text("x", encoding="utf-8")
    remove_previous_titles(str(new_one))
    assert new_one.exists()
    assert not new_two.exists() and not another.exists()


def test_remove_previous_titles_missing_folder_is_safe(tmp_path):
    """Папки нет — уборка молча ничего не делает."""
    remove_previous_titles(str(tmp_path / "нет_папки" / "ON_TRNACLGROT_x.xml"))


def test_long_path_is_absolute_and_keeps_prefix():
    """Windows: путь с префиксом ``\\\\?\\``; повторный вызов идемпотентен."""
    path = long_path("ride/doc.xml")
    if os.name == "nt":
        assert path.startswith("\\\\?\\")
        assert long_path(path) == path
    else:
        assert path == "ride/doc.xml"
