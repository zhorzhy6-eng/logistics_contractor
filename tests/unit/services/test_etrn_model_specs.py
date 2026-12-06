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
