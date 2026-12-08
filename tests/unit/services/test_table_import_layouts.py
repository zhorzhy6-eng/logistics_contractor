#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты сохранённых раскладок (services/table_import/layout_store.py).

«Запомнить раскладку» — часть задачи «А+В»: файлы одного заказчика приходят
одинаково, и после первой правки колонок импорт не должен угадывать заново.
Проверяется: запись, поиск по подписи и ширине, удаление, испорченный файл.
"""

from __future__ import annotations

import json

from services.table_import.columns import ROLE_LOADING, ROLE_VIN
from services.table_import.layout_store import (
    LAYOUT_VERSION,
    MAX_LAYOUTS,
    STORAGE_VERSION,
    find_layout,
    forget_layout,
    load_layouts,
    remember_layout,
)


def test_missing_file_means_no_layouts(work_file):
    path = work_file("layouts.json")
    assert load_layouts(path) == {}
    assert find_layout("DVT", 3, path) is None


def test_remember_and_find(work_file):
    path = work_file("layouts.json")
    assert remember_layout("DVTT", 4, {ROLE_VIN: 1, ROLE_LOADING: 3},
                           title="Заказчик 1", path=path)
    found = find_layout("DVTT", 4, path)
    assert found is not None
    assert found["roles"] == {ROLE_VIN: 1, ROLE_LOADING: 3}
    assert found["title"] == "Заказчик 1"
    assert found["saved_at"], "время сохранения пишется"


def test_width_must_match(work_file):
    """Та же подпись, но другая ширина — раскладку не применяем."""
    path = work_file("layouts.json")
    remember_layout("DVTT", 4, {ROLE_VIN: 1}, path=path)
    assert find_layout("DVTT", 4, path) is not None
    assert find_layout("DVTT", 5, path) is None


def test_unknown_signature(work_file):
    path = work_file("layouts.json")
    remember_layout("DVTT", 4, {ROLE_VIN: 1}, path=path)
    assert find_layout("XXXX", 4, path) is None
    assert find_layout("", 4, path) is None


def test_second_save_updates_same_layout(work_file):
    path = work_file("layouts.json")
    remember_layout("DVTT", 4, {ROLE_VIN: 0}, path=path)
    remember_layout("DVTT", 4, {ROLE_VIN: 2}, title="Новое", path=path)
    layouts = load_layouts(path)
    assert len(layouts) == 1
    assert layouts["DVTT"]["roles"] == {ROLE_VIN: 2}
    assert layouts["DVTT"]["title"] == "Новое"


def test_forget_layout(work_file):
    path = work_file("layouts.json")
    remember_layout("DVTT", 4, {ROLE_VIN: 1}, path=path)
    assert forget_layout("DVTT", path)
    assert find_layout("DVTT", 4, path) is None
    assert not forget_layout("DVTT", path), "повторное удаление — False"


def test_broken_file_is_ignored(work_file):
    path = work_file("layouts.json")
    path.write_text("{ это не json", encoding="utf-8")
    assert load_layouts(path) == {}
    assert remember_layout("DVTT", 4, {ROLE_VIN: 1}, path=path)
    assert find_layout("DVTT", 4, path) is not None


def test_file_with_wrong_shape_is_cleaned(work_file):
    path = work_file("layouts.json")
    path.write_text(json.dumps({
        "version": STORAGE_VERSION,
        "layouts": {
            "GOOD": {"roles": {"vin": 1}, "width": 3},
            "BAD_ROLES": {"roles": "нет", "width": 3},
            "BAD_WIDTH": {"roles": {"vin": 1}, "width": "3"},
            "BAD_ROLE_NAME": {"roles": {"вин": 1}, "width": 3},
            "NOT_A_DICT": 42,
        },
    }, ensure_ascii=False), encoding="utf-8")
    layouts = load_layouts(path)
    assert "GOOD" in layouts
    assert "BAD_ROLES" not in layouts
    assert "BAD_WIDTH" not in layouts
    assert "NOT_A_DICT" not in layouts


def test_layouts_are_capped(work_file):
    """Файл не растёт бесконечно: старые раскладки вытесняются."""
    path = work_file("layouts.json")
    for number in range(MAX_LAYOUTS + 5):
        remember_layout(f"SIG{number:03d}", 4, {ROLE_VIN: 1}, path=path)
    layouts = load_layouts(path)
    assert len(layouts) == MAX_LAYOUTS


def test_saved_file_has_no_personal_data(work_file):
    """В файле раскладок только типы колонок — ни VIN, ни адресов, ни ФИО."""
    path = work_file("layouts.json")
    remember_layout("DVTT", 4, {ROLE_VIN: 1}, title="Файл заказчика", path=path)
    text = path.read_text(encoding="utf-8")
    assert "LMGJF3S8XT1001446" not in text
    assert "Иванов" not in text
    payload = json.loads(text)
    assert payload["version"] == STORAGE_VERSION


def test_layout_remembers_rules_version(work_file):
    """Новая раскладка помечается версией правил: старые можно отличить."""
    path = work_file("layouts.json")
    remember_layout("DVTT", 4, {ROLE_VIN: 1}, path=path)

    saved = load_layouts(path)["DVTT"]
    assert saved["version"] == LAYOUT_VERSION
    assert saved["roles"][ROLE_VIN] == 1


def test_old_layout_without_version_is_marked_zero(work_file):
    """Записи до исправления (без «version») читаются как версия 0."""
    path = work_file("layouts.json")
    path.write_text(json.dumps({
        "version": STORAGE_VERSION,
        "layouts": {"DVTT": {"roles": {"vin": 1}, "width": 4,
                             "title": "", "saved_at": ""}},
    }), encoding="utf-8")

    assert load_layouts(path)["DVTT"]["version"] == 0
