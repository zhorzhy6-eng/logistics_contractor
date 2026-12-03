#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Интеграционные тесты импорта таблицы: чтение справочника из БАЗЫ.

Проверяется стык «ядро импорта ↔ справочник адресов»: записи читаются из
реальной SQLite (изолированная база), коды складов заказчика находят их, а
недоступная база не роняет импорт.

Рабочая база оператора здесь не используется: фикстура `isolated_db`
подменяет путь на временный файл.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from services.table_import import prepare_import
from services.table_import.directory import load_directory
from services.table_import.points import POINT_LOADING, POINT_UNLOADING

CHEKHOV_ADDRESS = ("Московская область, г Чехов, д Люторецкое, "
                   "тер. Промзона Люторецкое, влд. 4, стр. 1")
KUCHINO_ADDRESS = "Кучино"
STAVROPOL_ADDRESS = "г. Ставрополь, ул. Октябрьская д.204"


@pytest.fixture
def filled_address_book(isolated_db):
    """Справочник с теми же записями, что в рабочей базе оператора."""
    isolated_db.save_address(POINT_LOADING, CHEKHOV_ADDRESS)
    isolated_db.save_address(POINT_LOADING, KUCHINO_ADDRESS)
    isolated_db.save_address(
        POINT_UNLOADING, STAVROPOL_ADDRESS,
        salon_name='ООО "Автоюг Ставрополь"', salon_code="JMR-A061",
        salon_city="Ставрополь",
    )
    return isolated_db


def _write_table(path: Path) -> Path:
    """Синтетическая таблица заказчика без шапки (раскладка файла (3))."""
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["30.11.2026", "LMGJF3S8XT1001446", "S9", "SX Premium",
                  "Chekhov 1 Osnovnoy sklad (avto)", 'ООО "Автоюг Ставрополь"',
                  STAVROPOL_ADDRESS, "Иванов Иван Иванович", "volvo",
                  "04KG667ARJ", "02.12.2026"])
    sheet.append(["30.11.2026", "LMGJU3G85T1067580", "GS8IIFL", "GX Premium",
                  "Kuchino Osnovnoy sklad (avto)", 'ООО "Автоюг Ставрополь"',
                  STAVROPOL_ADDRESS, "Иванов Иван Иванович", "volvo",
                  "04KG667ARJ", "02.12.2026"])
    workbook.save(str(path))
    workbook.close()
    return path


# ── load_directory ──────────────────────────────────────────────────────────

def test_load_directory_reads_both_point_types(filled_address_book):
    records = load_directory()
    types = {record.point_type for record in records}
    assert types == {POINT_LOADING, POINT_UNLOADING}
    chekhov = [record for record in records if record.address == CHEKHOV_ADDRESS]
    assert len(chekhov) == 1
    assert chekhov[0].city == "чехов", "город из адреса при сохранении"
    salon = [record for record in records if record.salon_code == "JMR-A061"]
    assert len(salon) == 1
    assert salon[0].name == 'ООО "Автоюг Ставрополь"'


def test_load_directory_survives_broken_database(isolated_db, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("база занята")

    monkeypatch.setattr(isolated_db, "get_addresses", boom)
    assert load_directory() == []


# ── prepare_import: файл → план на настоящей базе ──────────────────────────

def test_prepare_import_resolves_points_and_route(filled_address_book, work_file):
    path = _write_table(work_file("table.xlsx"))
    plan = prepare_import(path, storage_path=work_file("layouts.json"))

    assert plan.vehicle_count() == 2
    assert [point.raw for point in plan.loadings] == [
        "Chekhov 1 Osnovnoy sklad (avto)",
        "Kuchino Osnovnoy sklad (avto)",
    ]
    assert [point.address for point in plan.loadings] == [
        CHEKHOV_ADDRESS, KUCHINO_ADDRESS,
    ]
    assert len(plan.unloadings) == 1
    assert plan.unloadings[0].name == 'ООО "Автоюг Ставрополь"'
    assert plan.route == "Чехов, Кучино - Ставрополь"
    assert not plan.unresolved_points()


def test_prepare_import_remembers_layout(filled_address_book, work_file):
    """Сохранённая раскладка подхватывается со второго файла."""
    from services.table_import.layout_store import remember_layout
    from services.table_import.reader import read_xlsx

    storage = work_file("layouts.json")
    first_path = _write_table(work_file("one.xlsx"))
    first = prepare_import(first_path, storage_path=storage)
    assert first.layout_known is False

    width = read_xlsx(first_path).width
    roles = dict(first.roles)
    assert remember_layout(first.signature, width, roles,
                           title="Тестовый заказчик", path=storage)

    second = prepare_import(_write_table(work_file("two.xlsx")),
                            storage_path=storage)
    assert second.layout_known is True
    assert second.layout_title == "Тестовый заказчик"
    assert second.roles == roles


def test_prepare_import_without_address_book(work_file):
    """Пустой справочник: точки не найдены, но машины и маршрут есть."""
    path = _write_table(work_file("table.xlsx"))
    plan = prepare_import(path, directory=[], storage_path=work_file("layouts.json"))
    assert plan.vehicle_count() == 2
    assert len(plan.unresolved_points()) == 3
    assert plan.route, "город берётся из значения, маршрут не пустой"
