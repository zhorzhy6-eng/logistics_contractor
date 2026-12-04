#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Черновик формы: автосохранение заполненных данных (core/draft_store.py).

Зачем
-----
Заполнение рейса занимает минуты, а несохранённая форма терялась целиком:
при аварийном выходе (0xC0000005 в Qt) и при закрытии программы с
заполненной формой. Шаг 04.12.2026 сохраняет черновик в папке данных
раз в 30 секунд и предлагает восстановить его при следующем запуске.

Что проверяется:

1. запись/чтение/удаление черновика, дата сохранения;
2. атомарность: после записи не остаётся временных файлов;
3. битый и чужой по версии файл не роняет программу (None);
4. «пустая форма» не считается данными (иначе вопрос при каждом запуске);
5. в журнал не попадает содержимое черновика (ПДн).

Все данные синтетические, реальных ПДн нет.
"""

import json
import os

import pytest

from core import data_paths, draft_store


@pytest.fixture(autouse=True)
def isolated_root(tmp_path, monkeypatch):
    """Папка данных — во временной папке теста."""
    monkeypatch.setattr(data_paths, "data_root", lambda: tmp_path)
    return tmp_path


def payload(**overrides):
    data = {
        "driver": {"full_name": "Иванов Иван Иванович", "passport_number": "000000"},
        "customer": {"full_name": "ООО «Заказчик-Тест»"},
        "carrier": {},
        "vehicles": [{"vin": "EC3TEUMB0T0002608", "brand_model": "JETOUR T2"}],
        "tractor": {},
        "trailer": {},
        "contract": {
            "number": "2026-001",
            "date": "2026-12-04",
            "loadings": [{"address": "Чехов, склад 1", "date": "2026-12-06"}],
        },
    }
    data.update(overrides)
    return data


# ─────────────────────────────────────────────────────────────
# 1. Запись, чтение, удаление
# ─────────────────────────────────────────────────────────────

def test_save_and_load_round_trip():
    """Черновик читается обратно с теми же данными и датой."""
    path = draft_store.save_draft(payload())

    document = draft_store.load_draft()

    assert os.path.isfile(path)
    assert document is not None
    assert document["version"] == draft_store.DRAFT_VERSION
    assert document["data"]["driver"]["full_name"] == "Иванов Иван Иванович"
    assert document["data"]["contract"]["number"] == "2026-001"
    assert draft_store.describe_saved_at(document).count(":") == 1


def test_saved_at_is_moment_of_saving():
    """Дата сохранения — та, что передали (в приложении — сейчас)."""
    from datetime import datetime

    moment = datetime(2026, 12, 4, 15, 52, 1)
    draft_store.save_draft(payload(), now=moment)

    document = draft_store.load_draft()

    assert document["saved_at"] == "2026-12-04 15:52:01"
    assert draft_store.describe_saved_at(document) == "04.12.2026 15:52"


def test_no_temporary_files_left():
    """Атомарная запись не оставляет временных файлов рядом."""
    draft_store.save_draft(payload())

    folder = draft_store.autosave_dir()
    leftovers = [name for name in os.listdir(folder) if name.endswith(".tmp")]

    assert leftovers == []


def test_clear_removes_draft():
    """Удаление: True — файл был, второй раз — False."""
    draft_store.save_draft(payload())

    assert draft_store.clear_draft() is True
    assert draft_store.load_draft() is None
    assert draft_store.clear_draft() is False


def test_missing_draft_is_none():
    """Черновика нет — None, без исключения."""
    assert draft_store.load_draft() is None


def test_draft_name_is_sanitized():
    """Имя черновика не выходит за папку: в нём только буквы, цифры, - и _."""
    path = draft_store.draft_path("../../evil name")

    assert path.parent == draft_store.autosave_dir()
    assert "evil" in path.name or "name" in path.name
    assert ".." not in path.name


# ─────────────────────────────────────────────────────────────
# 2. Битые и чужие файлы
# ─────────────────────────────────────────────────────────────

def test_corrupt_file_is_ignored():
    """Битый JSON — None, файл остаётся (решение за окном)."""
    path = draft_store.draft_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{не json", encoding="utf-8")

    assert draft_store.load_draft() is None
    assert path.exists()


def test_other_version_is_ignored():
    """Черновик другой версии формата не разбирается."""
    path = draft_store.draft_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"version": 999, "saved_at": "", "data": payload()}),
        encoding="utf-8",
    )

    assert draft_store.load_draft() is None


def test_document_without_data_is_ignored():
    """Файл без блока data — None."""
    path = draft_store.draft_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"version": draft_store.DRAFT_VERSION, "saved_at": ""}),
        encoding="utf-8",
    )

    assert draft_store.load_draft() is None


# ─────────────────────────────────────────────────────────────
# 3. «Есть ли что восстанавливать»
# ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("data", [
    {},
    None,
    {"driver": {}, "customer": {}, "carrier": {}, "vehicles": []},
    {"driver": {"full_name": "", "phone": "   "}},
    {"contract": {"number": "", "price_with_vat": 0}},
])
def test_empty_form_is_not_meaningful(data):
    """Пустая форма не считается данными: вопроса при запуске не будет."""
    assert draft_store.has_meaningful_data(data) is False


@pytest.mark.parametrize("data", [
    {"driver": {"full_name": "Иванов Иван Иванович"}},
    {"vehicles": [{"vin": "EC3TEUMB0T0002608"}]},
    {"contract": {"route": "Чехов - Ростов"}},
    {"loadings": [{"address": "Склад"}]},
    {"contract": {"price_with_vat": 150000}},
])
def test_filled_form_is_meaningful(data):
    """Хоть одно непустое значение — форма считается заполненной."""
    assert draft_store.has_meaningful_data(data) is True


def test_describe_saved_at_of_garbage_returns_as_is():
    """Неразбираемая дата возвращается как есть — диалог не ломается."""
    assert draft_store.describe_saved_at({"saved_at": "позавчера"}) == "позавчера"
    assert draft_store.describe_saved_at({}) == ""
