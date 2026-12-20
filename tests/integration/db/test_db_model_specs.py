#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты справочника моделей в базе.

Справочник закрывает поля, которых нет в заявке: масса и габариты
перевозимого авто, грузоподъёмность и вместимость тягача и прицепа.
Проверяется: запись, поиск по точному ключу, без бренда, по префиксу
(только если кандидат один), дополнение без затирания, импорт CSV-строк.

Данные синтетические.
"""

from services.etrn.model_specs import (
    KIND_CARGO,
    KIND_TRAILER,
    KIND_TRUCK,
    get_spec,
    import_rows,
    list_specs,
    save_spec,
)

GS8 = {
    "mass_kg": "1680",
    "length_m": "4.73",
    "width_m": "1.91",
    "height_m": "1.77",
    "volume_m3": "16.0",
}


def test_save_and_get_exact(isolated_db):
    assert save_spec(KIND_CARGO, "GS8IIFL GX Premium", GS8) is True

    spec = get_spec(KIND_CARGO, "GS8IIFL GT")
    assert spec is not None
    assert spec["mass_kg"] == "1680"


def test_get_without_brand(isolated_db):
    """В справочнике «GAC GS8», в заявке «GS8IIFL GX Premium» — ключи разные."""
    save_spec(KIND_CARGO, "GAC GS8", GS8)

    assert get_spec(KIND_CARGO, "GAC GS8")["mass_kg"] == "1680"
    # Без бренда ключ «gs8» не совпадает с «gs8iifl» — и это правильно:
    # подставлять массу GS8 модели GS4 нельзя.
    assert get_spec(KIND_CARGO, "GS8IIFL GX Premium") is None


def test_get_by_prefix_when_single(isolated_db):
    save_spec(KIND_CARGO, "GS8", GS8)

    spec = get_spec(KIND_CARGO, "GS8IIFL GX Premium")

    assert spec is not None
    assert spec["mass_kg"] == "1680"


def test_get_by_prefix_ambiguous_returns_none(isolated_db):
    """Две записи подходят по префиксу — неоднозначно, лучше пусто."""
    save_spec(KIND_CARGO, "GS8", GS8)
    save_spec(KIND_CARGO, "GS8IIFL", dict(GS8, mass_kg="1800"))

    # «gs8iiflx» не совпадает ни с одной точно, а по префиксу подходят обе.
    assert get_spec(KIND_CARGO, "GS8IIFLX") is None


def test_kinds_are_separate(isolated_db):
    save_spec(KIND_CARGO, "GS8", GS8)
    save_spec(KIND_TRUCK, "VOLVO FH", {"capacity_t": "20", "volume_m3": "99"})

    assert get_spec(KIND_TRUCK, "VOLVO FH")["capacity_t"] == "20"
    assert get_spec(KIND_CARGO, "VOLVO FH") is None
    assert get_spec(KIND_TRAILER, "VOLVO FH") is None


def test_update_does_not_erase(isolated_db):
    save_spec(KIND_CARGO, "GS8", GS8)
    save_spec(KIND_CARGO, "GS8", {"mass_kg": "1700"})

    spec = get_spec(KIND_CARGO, "GS8")
    assert spec["mass_kg"] == "1700"
    assert spec["length_m"] == "4.73"


def test_empty_values_not_saved(isolated_db):
    assert save_spec(KIND_CARGO, "GS8", {}) is False
    assert save_spec(KIND_CARGO, "", GS8) is False
    assert save_spec("", "GS8", GS8) is False


def test_values_cleaned(isolated_db):
    save_spec(KIND_CARGO, "GS8", {"mass_kg": "1 680 кг", "length_m": "4,73"})

    spec = get_spec(KIND_CARGO, "GS8")
    assert spec["mass_kg"] == "1680"
    assert spec["length_m"] == "4.73"


def test_list_specs(isolated_db):
    save_spec(KIND_CARGO, "GS8", GS8)
    save_spec(KIND_TRUCK, "VOLVO FH", {"capacity_t": "20"})

    assert len(list_specs()) == 2
    assert len(list_specs(KIND_CARGO)) == 1


def test_import_rows(isolated_db):
    rows = [
        {"kind": "cargo", "model": "GS8", "mass_kg": "1680", "length_m": "4.73"},
        {"kind": "truck", "model": "VOLVO FH", "capacity_t": "20"},
        {"kind": "", "model": "мусор", "mass_kg": "1"},
    ]

    saved, skipped = import_rows(rows)

    assert (saved, skipped) == (2, 1)
    assert get_spec(KIND_CARGO, "GS8")["mass_kg"] == "1680"
    assert get_spec(KIND_TRUCK, "VOLVO FH")["capacity_t"] == "20"


def test_import_rows_empty(isolated_db):
    assert import_rows([]) == (0, 0)


def test_list_vehicle_models_by_frequency(isolated_db):
    """Модели из договоров: частые сверху, дубли схлопнуты."""
    from db.crud.vehicles import list_vehicle_models, save_vehicles

    save_vehicles([
        {"brand_model": "GS8IIFL GX Premium", "vin": "A1"},
        {"brand_model": "JETOUR X70PLUS", "vin": "A2"},
        {"brand_model": "GS8IIFL GX Premium", "vin": "A3"},
        {"brand_model": "  ", "vin": "A4"},
    ])

    models = list_vehicle_models()

    assert models == ["GS8IIFL GX Premium", "JETOUR X70PLUS"]


def test_apply_result_saves_with_llm_source(isolated_db):
    """Подтверждённая подсказка GigaChat помечается источником llm."""
    from services.etrn.model_specs_llm import apply_result

    ok = apply_result("cargo", "GS8", {
        "values": {"mass_kg": "2020", "length_m": "4.98"},
        "confidence": 0.95,
    })

    assert ok is True
    spec = get_spec("cargo", "GS8")
    assert spec["mass_kg"] == "2020"
    assert spec["source"] == "llm"


def test_apply_result_empty_is_false(isolated_db):
    from services.etrn.model_specs_llm import apply_result

    assert apply_result("cargo", "GS8", {}) is False
    assert apply_result("cargo", "GS8", {"values": {}}) is False


# ─────────────────────────────────────────────────────────────
# Встроенный справочник моделей (data/etrn/model_specs.csv)
# ─────────────────────────────────────────────────────────────

def test_builtin_specs_are_loaded(isolated_db):
    """Встроенный справочник заполняет пустую базу моделями."""
    import os

    from services.etrn.model_specs import builtin_specs_path, load_builtin_specs

    assert os.path.exists(builtin_specs_path()), "встроенный CSV отсутствует"

    added = load_builtin_specs()

    assert added > 10
    assert get_spec("cargo", "S9 SX Premium")["mass_kg"] == "2440"
    assert get_spec("truck", "VOLVO")["capacity_t"] == "18"


def test_builtin_specs_find_s7_and_jolion(isolated_db):
    """
    Поиск по встроенному справочнику находит S7 и Jolion и отдаёт массу.

    Перенесено из unit (S4.2): там тест ходил в общую базу по умолчанию —
    локально проходил, а в CI падал «no such table: model_specs» (таблицы в
    пустой базе ещё нет). Здесь база изолированная, справочник грузится
    явно — результат не зависит от порядка тестов.
    """
    from services.etrn.model_specs import load_builtin_specs

    assert load_builtin_specs() > 0

    s7 = get_spec(KIND_CARGO, "S7 SX Premium")
    jolion = get_spec(KIND_CARGO, "HAVAL JOLION")

    assert s7 and s7.get("mass_kg") == "2310"
    assert s7.get("length_m") == "4.9"
    assert jolion and jolion.get("mass_kg") == "1420"
    assert jolion.get("width_m") == "1.874"


def test_builtin_specs_do_not_overwrite_manual(isolated_db):
    """Ручные и подтверждённые значения встроенный справочник не трогает."""
    from services.etrn.model_specs import load_builtin_specs

    save_spec("cargo", "S9 SX Premium", {"mass_kg": "2500"})
    load_builtin_specs()

    assert get_spec("cargo", "S9 SX Premium")["mass_kg"] == "2500"


def test_builtin_specs_second_run_adds_nothing(isolated_db):
    from services.etrn.model_specs import load_builtin_specs

    first = load_builtin_specs()
    second = load_builtin_specs()

    assert first > 10
    assert second == 0


def test_builtin_specs_overwrite_llm_drafts(isolated_db):
    """
    Черновик GigaChat уступает встроенным (проверенным) данным.

    На реальной базе GigaChat записал GS4 1430 кг, и встроенный справочник
    (1745 кг) не мог это исправить — оператор видел неверную массу.
    """
    from services.etrn.model_specs import load_builtin_specs

    save_spec("cargo", "GS4 GL 4WD", {"mass_kg": "1430"}, source="llm")

    load_builtin_specs()

    spec = get_spec("cargo", "GS4 GL 4WD")
    assert spec["mass_kg"] == "1745"
    assert spec["source"] == "builtin"


def test_builtin_specs_overwrite_all(isolated_db):
    """Кнопка «Вернуть проверенные данные» меняет и «ручные» записи."""
    from services.etrn.model_specs import load_builtin_specs

    save_spec("cargo", "GS4 GL 4WD", {"mass_kg": "1430"})

    changed = load_builtin_specs(overwrite_all=True)

    assert changed > 10
    assert get_spec("cargo", "GS4 GL 4WD")["mass_kg"] == "1745"
