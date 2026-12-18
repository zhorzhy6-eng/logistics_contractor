#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты нормализации моделей (services/etrn/model_specs.py, без БД).

Ключ модели — то, по чему справочник находит запись. Ошибка здесь дороже
всего: «GS8IIFL GX Premium» и «GS8IIFL GT» должны сходиться к одной модели,
иначе масса не подставится.
"""

from services.etrn.model_specs import key_variants, normalize_model


def test_normalize_strips_trim():
    assert normalize_model("GS8IIFL GX Premium") == "gs8iifl"
    assert normalize_model("GS8IIFL GT") == "gs8iifl"


def test_normalize_strips_engine_and_gearbox():
    assert normalize_model("JETOUR X70PLUS 1.6T 7DCT") == "jetourx70plus"
    assert normalize_model("S9 SX Premium") == "s9"


def test_normalize_strips_russian_trims():
    """В справочнике комплектации пишут по-русски: «Комфорт», «Премиум»."""
    assert normalize_model("JETOUR X70PLUS 1.6Т 7DCT Комфорт") == "jetourx70plus"
    assert normalize_model("JETOUR T2 2.0Т 8AT Премиум") == "jetourt2"


def test_normalize_strips_hybrid_marks():
    """«i-DM», «1.5TD», «1DHT», «PHEV» в названии — не модель."""
    assert normalize_model("JETOUR T1 i-DM 1.5TD 1DHT Премиум PHEV") == "jetourt1dm1dht"


def test_normalize_keeps_brand_when_present():
    assert normalize_model("GAC GS8") == "gacgs8"
    assert normalize_model("VOLVO FH") == "volvofh"


def test_normalize_handles_cyrillic():
    assert normalize_model("ЛАДА Веста") == "ладавеста"


def test_normalize_empty():
    assert normalize_model(None) == ""
    assert normalize_model("   ") == ""


def test_normalize_removes_bare_engine():
    assert normalize_model("4.5") == ""


def test_key_variants_adds_tail_without_brand():
    """Бренд в базе то есть, то нет: «GAC GS8» → ['gacgs8', 'gs8']."""
    assert key_variants("GAC GS8") == ["gacgs8", "gs8"]


def test_key_variants_single_word():
    assert key_variants("GS8IIFL GX Premium") == ["gs8iifl"]


def test_key_variants_empty():
    assert key_variants("") == []
    assert key_variants(None) == []


# ─────────────────────────────────────────────────────────────
# Встроенный справочник: частые модели из рабочей базы
# ─────────────────────────────────────────────────────────────

def test_builtin_csv_contains_popular_models():
    """
    В CSV есть модели, которые встречаются в заявках, но раньше не находились.

    S7 SX Premium — GAC S7 (gac.ru: 4900x1950x1780, 2310 кг);
    Haval Jolion — 4472x1874x1581, 1420 кг; GS8 GT — как GS8.
    """
    import csv
    from pathlib import Path

    path = Path(__file__).resolve().parents[3] / "data" / "etrn" / "model_specs.csv"
    rows = list(csv.DictReader(path.open(encoding="utf-8-sig", errors="strict")))
    models = {row["model"].strip().lower() for row in rows}

    assert "s7 sx premium" in models
    assert "haval jolion" in models
    assert "gs8 gt" in models


def test_builtin_specs_find_s7_and_jolion():
    """Поиск по справочнику находит S7 и Jolion и отдаёт массу и габариты."""
    from services.etrn.model_specs import KIND_CARGO, get_spec

    s7 = get_spec(KIND_CARGO, "S7 SX Premium")
    jolion = get_spec(KIND_CARGO, "HAVAL JOLION")

    assert s7 and s7.get("mass_kg") == "2310"
    assert s7.get("length_m") == "4.9"
    assert jolion and jolion.get("mass_kg") == "1420"
    assert jolion.get("width_m") == "1.874"


def test_builtin_csv_has_soueast_s07():
    """
    В CSV есть SOUEAST S07 (дефект 11.12.2026: «не находит характеристики»).

    Данные — официальный прайс soueast.ru: 4724x1900x1740 мм, 1681 кг.
    Поиск по CSV проверяется ниже через normalize_model без записи в базу.
    """
    import csv
    from pathlib import Path

    from services.etrn.model_specs import KIND_CARGO, normalize_model

    path = Path(__file__).resolve().parents[3] / "data" / "etrn" / "model_specs.csv"
    rows = list(csv.DictReader(path.open(encoding="utf-8-sig", errors="strict")))
    record = next(
        (row for row in rows
         if row["kind"] == KIND_CARGO
         and normalize_model(row["model"]) == normalize_model("SOUEAST S07")),
        None,
    )

    assert record is not None
    assert record["mass_kg"] == "1681"
    assert record["length_m"] == "4.724"
    assert record["width_m"] == "1.9"
    assert record["height_m"] == "1.74"
    assert normalize_model("SOUEAST S07 1.5T") == normalize_model("SOUEAST S07")
