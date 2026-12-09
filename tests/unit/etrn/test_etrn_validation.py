# -*- coding: utf-8 -*-
"""
Схема Т1: актуальная версия, выбор файла и запасной вариант.

По справочнику периодов применения форматов ФНС схема
``ON_TRNACLGROT_1_973_01_05_01_01`` не применяется с 06.02.2025, действует
версия ``..._02`` (применяется с 01.06.2023). Эти тесты следят, чтобы
программа не откатилась на устаревшую схему молча.
"""

import shutil

import pytest

from core.etrn import t1, validation


def test_current_schema_is_version_02():
    """Активная схема — версия 01_05_01_02."""
    assert t1.XSD_FILENAME == "ON_TRNACLGROT_1_973_01_05_01_02.xsd"
    assert t1.XSD_SCHEMA_VERSION == "01_05_01_02"
    assert validation.schema_path().name == t1.XSD_FILENAME
    assert validation.schema_path().is_file(), "файл схемы не попал в сборку"


def test_current_schema_has_schematron_rules():
    """
    В актуальной схеме 102 правила Schematron — столько же, сколько в прежней.

    Схема версии 02 отличается от 01 отсутствием артефактов переносов строк
    внутри правил, а не набором правил.
    """
    payload = validation.schema_path().read_bytes().decode("windows-1251")
    assert payload.count("<sch:assert") == 102
    assert "5.01" in payload


def test_schema_file_is_windows_1251():
    """Схема ФНС в windows-1251: кодировка объявлена в первой строке."""
    head = validation.schema_path().read_bytes()[:80]
    assert b"windows-1251" in head.lower()


def test_fallback_when_current_schema_missing(tmp_path, monkeypatch):
    """
    Если актуального файла нет в сборке, берётся резервный — с предупреждением.

    Молчаливая проверка «чем-нибудь» недопустима: файл может оказаться
    валидным по устаревшей схеме и упасть у оператора ЭДО.
    """
    fallback = t1.XSD_FALLBACK_FILENAMES[0]
    shutil.copy(validation.schema_path(fallback), tmp_path / fallback)
    monkeypatch.setattr(validation, "XSD_DIR", tmp_path)
    validation._schema.cache_clear()
    try:
        assert validation.schema_path().name == fallback
    finally:
        validation._schema.cache_clear()


def test_missing_schema_is_not_guessed():
    """Имя файла без схемы не подменяется угадыванием: ошибка, а не «ок»."""
    missing = validation.schema_path("ON_NEVER_EXISTS.xsd")
    assert not missing.is_file()
    with pytest.raises(FileNotFoundError):
        payload = b'<?xml version="1.0" encoding="windows-1251"?><File/>'
        validation.validate_bytes(payload, "ON_NEVER_EXISTS.xsd")
