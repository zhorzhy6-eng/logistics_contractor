#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты метаданных правовой базы (db/crud/legal_metadata.py) — PLAN-A S4.2.

Правовая база — отдельный SQLite-файл (`db/legal_metadata.db`): метаданные
документов, служебные ключи, поиск и сводка для интерфейса. В unit/
integration этот CRUD почти не проверялся (67 % — в основном его гоняли
UI-тесты парсера): здесь — запись/обновление без затирания, поиск по
номеру, списки с фильтрами, регистронезависимый поиск по кириллице,
удаление и статистика. База — временный файл (`LEGAL_DB_ENV`).

Все данные синтетические.
"""

from __future__ import annotations

import pytest

from db.crud import legal_metadata


@pytest.fixture
def legal_db(work_file, monkeypatch):
    """Временная правовая база: путь через LEGAL_DB_ENV, подмена сброшена."""
    path = work_file("legal_metadata.db")
    monkeypatch.setenv(legal_metadata.LEGAL_DB_ENV, str(path))
    legal_metadata.set_legal_db_path(None)
    try:
        yield path
    finally:
        legal_metadata.set_legal_db_path(None)


def _doc(doc_id: str = "eo:1", **overrides):
    data = {
        "id": doc_id,
        "title": "Гражданский кодекс Российской Федерации. Часть вторая",
        "short_title": "ГК РФ ч.2",
        "number": "14-ФЗ",
        "doc_date": "1996-01-26",
        "publish_date": "1996-02-03",
        "authority": "Государственная Дума",
        "doc_type": "Кодекс",
        "category": "codes",
        "source": "publication",
        "original_path": "legal/gk2.pdf",
        "text_chars": 12345,
        "ocr_used": True,
        "extra": {"tags": ["гражданский"], "note": "тест"},
    }
    data.update(overrides)
    return data


# ─────────────────────────────────────────────────────────────
# Запись и чтение
# ─────────────────────────────────────────────────────────────

def test_save_and_get_document(legal_db):
    saved = legal_metadata.save_document(_doc())

    assert saved["id"] == "eo:1"
    assert saved["title"].startswith("Гражданский кодекс")
    assert saved["number"] == "14-ФЗ"
    assert saved["extra"] == {"tags": ["гражданский"], "note": "тест"}
    assert saved["ocr_used"] is True
    assert saved["text_chars"] == 12345

    loaded = legal_metadata.get_document("eo:1")
    assert loaded == saved
    assert legal_metadata.get_document("нет-такого") is None


def test_save_document_bad_text_chars_becomes_zero(legal_db):
    saved = legal_metadata.save_document(_doc("eo:2", text_chars="не число"))

    assert saved["text_chars"] == 0


def test_get_document_tolerates_broken_extra(legal_db):
    legal_metadata.save_document(_doc())
    conn = legal_metadata.get_connection()
    try:
        conn.execute(
            "UPDATE legal_documents SET extra = 'не json' WHERE id = ?", ("eo:1",)
        )
        conn.commit()
    finally:
        conn.close()

    assert legal_metadata.get_document("eo:1")["extra"] == {}


def test_save_requires_id_and_upsert_keeps_known_fields(legal_db):
    with pytest.raises(ValueError, match="id"):
        legal_metadata.save_document({"title": "Без идентификатора"})

    legal_metadata.save_document(_doc())
    updated = legal_metadata.save_document({
        "id": "eo:1", "title": "Акт (уточнено)", "number": "5",
    })

    assert updated["title"] == "Акт (уточнено)"
    assert updated["number"] == "5"
    # Пустые поля не затирают уже известное: краткое название и путь к файлу целы.
    assert updated["short_title"] == "ГК РФ ч.2"
    assert updated["original_path"] == "legal/gk2.pdf"
    assert updated["ocr_used"] is True
    assert updated["text_chars"] == 12345


def test_save_documents_returns_count(legal_db):
    documents = [
        _doc("eo:1"),
        _doc("nd:2", title="Налоговый кодекс", short_title="НК РФ",
             number="146-ФЗ", doc_date="1998-07-31", publish_date="1998-08-06",
             category="codes", source="ips", original_path="", text_chars=500,
             ocr_used=False),
    ]

    assert legal_metadata.save_documents(documents) == 2
    assert legal_metadata.save_documents([]) == 0
    assert len(legal_metadata.list_documents()) == 2


# ─────────────────────────────────────────────────────────────
# Служебные ключи
# ─────────────────────────────────────────────────────────────

def test_set_and_get_meta(legal_db):
    legal_metadata.set_meta("last_update_check", "2026-10-15 10:00:00")
    assert legal_metadata.get_meta("last_update_check") == "2026-10-15 10:00:00"

    legal_metadata.set_meta("last_update_check", "2026-12-20 12:00:00")
    assert legal_metadata.get_meta("last_update_check") == "2026-12-20 12:00:00"

    assert legal_metadata.get_meta("нет-ключа") == ""
    assert legal_metadata.get_meta("нет-ключа", "по умолчанию") == "по умолчанию"

    legal_metadata.set_meta("пусто", None)
    assert legal_metadata.get_meta("пусто") == ""


# ─────────────────────────────────────────────────────────────
# Поиск и списки
# ─────────────────────────────────────────────────────────────

def test_find_by_number_and_date(legal_db):
    legal_metadata.save_documents([
        _doc("eo:1"),
        _doc("nd:2", number="146-ФЗ", doc_date="1998-07-31", title="НК РФ"),
    ])

    assert legal_metadata.find_by_number("14-ФЗ", "1996-01-26")["id"] == "eo:1"
    # Дата не совпала — запасной поиск только по номеру.
    assert legal_metadata.find_by_number("14-ФЗ", "2000-01-01")["id"] == "eo:1"
    assert legal_metadata.find_by_number("146-ФЗ")["id"] == "nd:2"
    assert legal_metadata.find_by_number("9999") is None


def test_list_documents_filters_and_order(legal_db):
    legal_metadata.save_documents([
        _doc("eo:1", publish_date="1996-02-03"),
        _doc("ips:2", title="Письмо Минтранса", number="01-01",
             publish_date="2020-05-01", source="ips", original_path="",
             category="letters"),
        _doc("eo:3", title="Акт правительства", number="2200",
             publish_date="2022-01-10", original_path="legal/act.pdf"),
    ])

    all_rows = legal_metadata.list_documents()
    assert [row["id"] for row in all_rows] == ["eo:3", "ips:2", "eo:1"]

    assert [row["id"] for row in legal_metadata.list_documents(category="codes")] == [
        "eo:3", "eo:1",
    ]
    assert [row["id"] for row in legal_metadata.list_documents(source="ips")] == ["ips:2"]
    assert [row["id"] for row in legal_metadata.list_documents(only_downloaded=True)] == [
        "eo:3", "eo:1",
    ]
    assert [row["id"] for row in legal_metadata.list_documents(limit=1)] == ["eo:3"]


def test_search_documents_is_case_insensitive_cyrillic(legal_db):
    legal_metadata.save_documents([
        _doc("eo:1"),
        _doc("nd:2", title="Налоговый кодекс", short_title="НК РФ",
             number="146-ФЗ", authority="Федеральное Собрание",
             publish_date="1998-08-06", doc_date="1998-07-31",
             extra={"tags": ["налоги"]}),
    ])

    assert [row["id"] for row in legal_metadata.search_documents("146")] == ["nd:2"]
    assert legal_metadata.search_documents("гражданский")[0]["id"] == "eo:1"
    assert legal_metadata.search_documents("ГРАЖДАНСКИЙ")[0]["id"] == "eo:1"
    assert [row["id"] for row in legal_metadata.search_documents("НК РФ")] == ["nd:2"]
    assert [row["id"] for row in legal_metadata.search_documents("Федеральное")] == ["nd:2"]
    assert [row["id"] for row in legal_metadata.search_documents("налоги")] == ["nd:2"]
    assert legal_metadata.search_documents("космос") == []

    # Пустой запрос — это список документов (по дате публикации, с limit).
    assert [row["id"] for row in legal_metadata.search_documents("")] == ["nd:2", "eo:1"]
    assert len(legal_metadata.search_documents("", limit=1)) == 1


# ─────────────────────────────────────────────────────────────
# Удаление и сводка
# ─────────────────────────────────────────────────────────────

def test_delete_document(legal_db):
    legal_metadata.save_document(_doc())

    assert legal_metadata.delete_document("eo:1") is True
    assert legal_metadata.delete_document("eo:1") is False
    assert legal_metadata.get_document("eo:1") is None


def test_stats_counts_and_db_path(legal_db):
    legal_metadata.save_documents([
        _doc("eo:1", text_chars=100),
        _doc("eo:2", text_chars=250, original_path="", category="",
             publish_date="2021-01-01"),
    ])

    data = legal_metadata.stats()

    assert data["documents"] == 2
    assert data["downloaded"] == 1
    assert data["text_chars"] == 350
    assert data["last_update"] == ""
    assert data["db_path"] == str(legal_db)
    assert data["by_category"]["codes"] == 1
    assert data["by_category"]["без категории"] == 1


# ─────────────────────────────────────────────────────────────
# Путь, соединение, init_db
# ─────────────────────────────────────────────────────────────

def test_legal_db_path_precedence(legal_db, monkeypatch):
    assert legal_metadata.legal_db_path() == str(legal_db)

    legal_metadata.set_legal_db_path("C:/явный/путь.db")
    assert legal_metadata.legal_db_path() == "C:/явный/путь.db"

    legal_metadata.set_legal_db_path(None)
    monkeypatch.delenv(legal_metadata.LEGAL_DB_ENV, raising=False)
    assert legal_metadata.legal_db_path() == legal_metadata.DEFAULT_LEGAL_DB_PATH


def test_get_connection_creates_parent_and_init_is_idempotent(work_file):
    path = work_file("nested") / "legal" / "meta.db"

    conn = legal_metadata.get_connection(str(path))
    try:
        legal_metadata.init_db(conn)
        legal_metadata.init_db(conn)
        tables = {row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )}
    finally:
        conn.close()

    assert path.is_file()
    assert "legal_documents" in tables
    assert "legal_meta" in tables

    # init_db() без соединения открывает/закрывает своё.
    legal_metadata.init_db()
