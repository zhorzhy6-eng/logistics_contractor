# -*- coding: utf-8 -*-
"""Файл импорта сохраняется рядом с договором/ЭТрН (ETRN-61)."""

from __future__ import annotations

import pytest

from services.table_import.source_files import (
    IMPORT_SUBFOLDER,
    clear,
    copy_imports_for_document,
    copy_to_folder,
    imported_files,
    register_import,
)


@pytest.fixture(autouse=True)
def _clean_registry():
    clear()
    yield
    clear()


def test_imported_file_is_copied_next_to_document(tmp_path):
    source = tmp_path / "Новая таблица.xlsx"
    source.write_bytes(b"excel")
    register_import(source)
    document = tmp_path / "output" / "Рейс 1" / "Договор.docx"
    document.parent.mkdir(parents=True)

    copied = copy_imports_for_document(document)

    target = document.parent / IMPORT_SUBFOLDER / source.name
    assert copied == [target]
    assert target.read_bytes() == b"excel"


def test_repeated_copy_does_not_duplicate_or_overwrite(tmp_path):
    source = tmp_path / "Новая таблица.xlsx"
    source.write_bytes(b"v1")
    register_import(source)
    target_dir = tmp_path / "ride"

    assert len(copy_to_folder(target_dir)) == 1
    # Повторная генерация документа: тот же файл второй раз не копируется.
    assert len(copy_to_folder(target_dir)) == 1
    assert (target_dir / IMPORT_SUBFOLDER / source.name).read_bytes() == b"v1"

    # Файл с тем же именем, но другим содержимым — не перезаписываем.
    source.write_bytes(b"v2 content")
    copy_to_folder(target_dir)
    files = sorted(path.name for path in (target_dir / IMPORT_SUBFOLDER).iterdir())
    assert files == ["Новая таблица.xlsx", "Новая таблица_2.xlsx"]


def test_missing_file_is_not_remembered(tmp_path):
    assert register_import(tmp_path / "нет.xlsx") is None
    assert imported_files() == []
