#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты массового обогащения справочника (tools/enrich_address_book.py).

Проверяется:

  * разбор аргументов: по умолчанию — dry-run, перезапись выключена;
  * чтение записей обоих видов точек (и ограничение --limit);
  * dry-run НЕ пишет в базу;
  * --apply пишет данные обогащения и делает резервную копию.

Сеть не используется: клиент DaData подменяется заглушкой.
Все данные синтетические.
"""

import pytest

from db.database import delete_address, get_address, save_address
from tools.enrich_address_book import all_records, build_parser, main

CLEANED = {
    "value": "г Уфа, ул Сельская Богородская, д 65",
    "city": "Уфа",
    "street": "ул Сельская Богородская",
    "house": "65",
    "region": "Республика Башкортостан",
    "postal_code": "450027",
    "fias_id": "b1a1c1d1-1111-2222-3333-444455556666",
    "geo_lat": "54.73",
    "geo_lon": "55.96",
    "region_code": "02",
    "settlement": "",
    "area": "",
    "block": "",
    "timezone": "UTC+5",
    "timezone_offset": "+05:00",
}

PARTY = {
    "inn": "0276971419",
    "kpp": "027601001",
    "ogrn": "1020200000001",
    "phone": "+7 347 000-00-00",
    "email": "",
    "status": "ACTIVE",
}


class FakeClient:
    def clean_address(self, address):
        return CLEANED

    def find_party_by_inn(self, inn):
        return PARTY

    def suggest_parties(self, query, count=5):
        return [PARTY]


@pytest.fixture
def clean_book(isolated_db):
    """
    Пустой справочник: новая база заполняется прайс-листом салонов
    (db.salons._load_salons_if_empty), а тесту нужны только свои записи.
    """
    for point_type in ("loading", "unloading"):
        for record in all_records(point_type):
            delete_address(record["id"])
    return isolated_db


@pytest.fixture
def fake_tool(monkeypatch):
    """Подменяет клиента и бэкап в модуле инструмента."""
    import tools.enrich_address_book as tool

    monkeypatch.setattr(tool, "DadataClient", FakeClient)
    backups = []
    monkeypatch.setattr(
        tool, "backup_database",
        lambda path, reason="manual": backups.append(reason) or "backup.db",
    )
    return backups


# ─────────────────────────────────────────────────────────────
# Аргументы
# ─────────────────────────────────────────────────────────────

def test_parser_defaults_are_safe():
    args = build_parser().parse_args([])

    assert args.apply is False          # по умолчанию только отчёт
    assert args.overwrite is False      # чужую правку не затираем
    assert args.point_type == "both"
    assert args.limit == 0


# ─────────────────────────────────────────────────────────────
# Чтение справочника
# ─────────────────────────────────────────────────────────────

def test_all_records_reads_both_point_types(clean_book):
    save_address("loading", "г Москва, ул Тестовая, 1")
    save_address("loading", "г Москва, ул Тестовая, 2")
    save_address("unloading", "г Уфа, ул Сельская, 65")

    assert len(all_records("loading")) == 2
    assert len(all_records("unloading")) == 1
    assert len(all_records("loading", limit=1)) == 1


# ─────────────────────────────────────────────────────────────
# Прогон
# ─────────────────────────────────────────────────────────────

def test_dry_run_does_not_write(clean_book, fake_tool, capsys):
    addr_id = save_address("unloading", "г Уфа, ул Сельская, 65")

    code = main(["--limit", "1", "--point-type", "unloading"])

    assert code == 0
    out = capsys.readouterr().out
    assert "dry-run" in out
    assert "Найден адрес:            1" in out or "Найден адрес" in out
    # В базу ничего не записано, бэкап не делался.
    assert get_address(addr_id)["postal_code"] is None
    assert fake_tool == []


def test_apply_writes_details_and_makes_backup(clean_book, fake_tool):
    addr_id = save_address(
        "unloading", "г Уфа, ул Сельская, 65", salon_inn="0276971419"
    )

    code = main(["--limit", "1", "--point-type", "unloading", "--apply"])

    assert code == 0
    assert fake_tool == ["enrich_address_book"]

    row = get_address(addr_id)
    assert row["postal_code"] == "450027"
    assert row["region_code"] == "02"
    assert row["timezone"] == "+05:00"
    assert row["salon_kpp"] == "027601001"
    # Графы договора не тронуты.
    assert row["address"] == "г Уфа, ул Сельская, 65"


def test_apply_keeps_manual_values(clean_book, fake_tool):
    addr_id = save_address(
        "unloading", "г Уфа, ул Сельская, 65",
        salon_inn="0276971419",
    )
    from db.database import set_address_details

    assert set_address_details(addr_id, {"salon_kpp": "027601999"})

    main(["--limit", "1", "--point-type", "unloading", "--apply"])

    assert get_address(addr_id)["salon_kpp"] == "027601999"


def test_missing_key_returns_code_2(clean_book, monkeypatch):
    import tools.enrich_address_book as tool

    def no_key(*args, **kwargs):
        raise ValueError("DaData: ключ не найден")

    monkeypatch.setattr(tool, "DadataClient", no_key)

    assert main(["--limit", "1"]) == 2
