#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты окна «Данные для ЭТрН» (ui/etrn_dialog.py).

Проверяется то, что нельзя проверить в ядре:

  * окно собирает те же данные, что уходят в титул (роль, стороны,
    водитель, машины, погрузка, подписант);
  * «Проверить» показывает проблемы, а не молчит;
  * «Сформировать XML» кладёт ВАЛИДНЫЙ файл в папку рейса и помечает
    ``last_path``;
  * профиль своей организации подхватывается и сохраняется.

Qt — в offscreen-режиме, модальные окна подменяются. Сети и рабочей базы
нет: адреса берутся из словаря-заглушки, вывод — во временную папку.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from xml.etree import ElementTree as ET  # noqa: E402
from PyQt5.QtWidgets import QMessageBox  # noqa: E402

from core.data.contract_data import ContractData  # noqa: E402
from core.etrn import validate_bytes  # noqa: E402

PROFILE = {
    "full_name": 'ООО "Технологистика"',
    "inn": "9709112631",
    "kpp": "770801001",
    "phone": "+79019300309",
    "director_name": "Ахмедов Тимур Артурович",
    "director_position": "Генеральный директор",
    "organization_inn": "9709112631",
    "address": {
        "postal_code": "105064", "region_code": "77",
        "city": "Москва", "street": "ул Земляной Вал", "house": "9",
    },
}

IP_PROFILE = {
    "full_name": "ИП Хейгетян Елена Валентиновна",
    "inn": "616610295207",
    "phone": "+79001112233",
    "director_name": "Хейгетян Елена Валентиновна",
    "director_position": "Индивидуальный предприниматель",
    "organization_inn": "616610295207",
}

#: Склад из справочника терминалов (подменяет базу в тестах).
TERMINAL_ROW = {
    "id": 1,
    "name": 'ООО "ТЛЦ Белый Раст"',
    "inn": "7703543814",
    "kpp": "500701001",
    "phone": "+79650000000",
    "usage_count": 3,
}

SALON = {
    "address": "г Уфа, ул Сельская Богородская, 65",
    "salon_name": 'ООО "Автосалон"',
    "salon_inn": "0276971419",
    "salon_kpp": "027601001",
    "salon_phone": "+79018300309",
    "postal_code": "450027", "region_code": "02", "city": "Уфа",
    "street": "ул Сельская Богородская", "house": "65",
    "timezone": "+05:00",
}

LOADING = {
    "address": "141870, Московская обл, с. Белый Раст, влд. 112",
    "postal_code": "141870", "region_code": "50", "area": "Дмитров",
    "settlement": "с. Белый Раст", "house": "влд. 112",
    "timezone": "+03:00",
}


def make_contract() -> ContractData:
    return ContractData(
        contract={"number": "ТЛ-894", "date": "28.11.2026"},
        customer={"full_name": 'ООО "Клиент"', "inn": "9717156897",
                  "kpp": "771701001", "phone": "+79007654321"},
        carrier={"full_name": 'ООО "Перевозчик"', "inn": "6320033101",
                 "kpp": "632001001", "phone": "+79372044463",
                 "legal_address": "г Тольятти, ул Революционная, 18"},
        driver={"full_name": "Иванов Иван Иванович", "phone": "+79001112233",
                "license_series": "1234", "license_number": "567890",
                "license_issue_date": "01.01.2020"},
        tractor={"brand_model": "VOLVO FH460", "plate_number": "А123ВС77"},
        trailer={"brand_model": "JUYUN", "plate_number": "АВ123477"},
        loadings=[{
            "name": "ТЛЦ", "address": "141870, Московская обл, с. Белый Раст, влд. 112",
            "date": "29.11.2026", "time_window": "10:00-15:00",
        }],
        unloadings=[{
            "name": "Автосалон Уфа", "address": "г Уфа, ул Сельская Богородская, 65",
            "date": "01.12.2026", "time_window": "09:00-18:00",
        }],
    )


VEHICLES = [{"vin": "EC3DLUFD2TC018297", "brand_model": "JETOUR DASHING",
             "mass": "2500"}]

#: Наши организации в справочнике — их выбирают в окне, а не вводят.
OOO_ROW = {
    "full_name": 'ООО "Технологистика"',
    "inn": "9709112631",
    "kpp": "770801001",
    "phone": "+79019300309",
    "director_name": "Ахмедов Тимур Артурович",
    "director_position": "Генеральный директор",
    "legal_address": "105064, г Москва, ул Земляной Вал, д 9",
}
IP_ROW = {
    "full_name": "ИП Хейгетян Артур Ашотович",
    "inn": "770123456005",
    "phone": "+79001112233",
    "director_name": "Хейгетян Артур Ашотович",
    "director_position": "Индивидуальный предприниматель",
    "legal_address": "г Москва, ул Тестовая, д 1",
}


def lookup(address):
    if "Уфа" in address:
        return SALON
    if "Белый Раст" in address:
        return LOADING
    return {}


@pytest.fixture
def dialog(monkeypatch, qt_app, tmp_path):
    """Окно с подменённым справочником организаций и временной папкой."""
    from ui import etrn_dialog as module

    monkeypatch.setattr(module, "load_profile", lambda: dict(PROFILE))
    # Профиль при генерации сохраняется на диск — в тестах это заглушка,
    # иначе тест писал бы в общий файл профиля.
    monkeypatch.setattr(module, "save_profile", lambda data: True)
    # В списке — только НАШИ организации (сохранённые профили): в
    # справочнике лежат все контрагенты, и показывать их целиком нельзя.
    # Справочник подменяем отдельно — он нужен лишь для добавления новой.
    monkeypatch.setattr(module, "all_profiles", lambda: {
        "9709112631": dict(PROFILE),
        "616610295207": dict(IP_PROFILE),
    })
    monkeypatch.setattr(module, "organizations", lambda: [OOO_ROW, IP_ROW])
    # Справочник заказчиков: пуст, иначе окно подставляет JCS из рабочей базы.
    monkeypatch.setattr(
        "db.crud.organizations.get_all_organizations",
        lambda **kwargs: [],
    )
    # Справочник складов тоже подменяем: тест не должен читать рабочую базу.
    monkeypatch.setattr(module, "get_terminals", lambda: [dict(TERMINAL_ROW)])
    monkeypatch.setattr(module, "save_terminal", lambda data: 1)
    monkeypatch.setattr(module, "get_vehicle_sizes", lambda vins: {})
    monkeypatch.setattr(module, "save_vehicle_sizes", lambda vehicles: 0)
    monkeypatch.setattr(module, "get_vehicle_tech", lambda plates: {})
    monkeypatch.setattr(module, "save_vehicle_tech", lambda items: 0)
    # Справочник моделей: пусто и заглушка записи — тест не должен лезть в базу.
    # Справочник заказчиков: в тестах пуст, иначе окно читает рабочую базу
    # и подставляет JCS — тесты полей заказчика ждут свои данные.
    monkeypatch.setattr(
        "db.crud.organizations.get_all_organizations",
        lambda **kwargs: [],
    )
    monkeypatch.setattr(module, "get_spec", lambda kind, model: {})
    monkeypatch.setattr(module, "save_spec", lambda *a, **k: True)

    window = module.EtrnDialog(
        make_contract(), VEHICLES,
        address_of=lookup,
        output_dir=str(tmp_path),
    )
    yield window
    window.deleteLater()


@pytest.fixture
def quiet(monkeypatch):
    """Модальные окна не должны останавливать тест."""
    from ui import etrn_dialog as module

    shown = []
    for name in ("information", "warning"):
        monkeypatch.setattr(
            module.QMessageBox, name,
            staticmethod(lambda *args, **kwargs: shown.append(args)),
        )
    monkeypatch.setattr(
        module.QMessageBox, "question",
        staticmethod(lambda *args, **kwargs: module.QMessageBox.Yes),
    )
    # Окно «Файл готов» — это QMessageBox с кнопкой «Открыть папку» и
    # собственным exec_(); в offscreen-тесте его нужно заменить заглушкой,
    # иначе прогон падает при закрытии модального окна.
    monkeypatch.setattr(
        module.EtrnDialog, "_show_file_ready",
        lambda self, path: shown.append(("file", path)),
    )
    monkeypatch.setattr(
        module.EtrnDialog, "_show_files_created",
        lambda self, paths: shown.append(("files", list(paths))),
    )
    return shown


# ─────────────────────────────────────────────────────────────
# Сбор данных
# ─────────────────────────────────────────────────────────────

def test_dialog_builds_title_data(dialog):
    data = dialog.collect_data()

    assert data["sender"]["inn"] == "9709112631"
    assert data["consignee"]["name"] == 'ООО "Автосалон"'
    assert data["consignee"]["phone"] == "+79018300309"
    assert data["cargo"]["items"][0]["mass"] == "2500"
    assert data["signer"]["fio"] == "Ахмедов Тимур Артурович"
    assert data["document"]["number"] == "ТЛ-894"


def test_mass_edit_is_used(dialog):
    dialog.cargo_table.item(0, 2).setText("2650")

    data = dialog.collect_data()
    assert data["cargo"]["items"][0]["mass"] == "2650"


# ─────────────────────────────────────────────────────────────
# Справочник моделей
# ─────────────────────────────────────────────────────────────

GS8_SPEC = {
    "mass_kg": "1680", "length_m": "4.73", "width_m": "1.91",
    "height_m": "1.77", "volume_m3": "16.0",
}


def _dialog_with_specs(monkeypatch, qt_app, tmp_path, spec):
    from ui import etrn_dialog as module

    monkeypatch.setattr(module, "load_profile", lambda: dict(PROFILE))
    monkeypatch.setattr(module, "all_profiles", lambda: {"9709112631": dict(PROFILE)})
    monkeypatch.setattr(module, "organizations", lambda: [OOO_ROW])
    monkeypatch.setattr(module, "get_terminals", lambda: [])
    monkeypatch.setattr(module, "save_terminal", lambda data: 1)
    monkeypatch.setattr(module, "get_vehicle_sizes", lambda vins: {})
    monkeypatch.setattr(module, "save_vehicle_sizes", lambda vehicles: 0)
    monkeypatch.setattr(module, "get_vehicle_tech", lambda plates: {})
    monkeypatch.setattr(module, "save_vehicle_tech", lambda items: 0)
    monkeypatch.setattr(module, "get_spec", lambda kind, model: dict(spec))
    monkeypatch.setattr(module, "save_spec", lambda *a, **k: True)
    return module.EtrnDialog(
        make_contract(), VEHICLES, address_of=lookup, output_dir=str(tmp_path),
    )


def test_cargo_spec_fills_table(monkeypatch, qt_app, tmp_path):
    """Модель из справочника подставляет габариты и объём груза."""
    window = _dialog_with_specs(monkeypatch, qt_app, tmp_path, GS8_SPEC)
    try:
        assert window.cargo_table.item(0, 3).text() == "4.73"
        assert window.cargo_table.item(0, 4).text() == "1.91"
        assert window.cargo_table.item(0, 5).text() == "1.77"
        assert window.cargo_table.item(0, 6).text() == "16.0"
    finally:
        window.deleteLater()


def test_cargo_spec_fills_mass_when_vehicle_has_none(monkeypatch, qt_app, tmp_path):
    """Масса из справочника — когда в заявке её нет."""
    from ui import etrn_dialog as module

    vehicles = [{"vin": "EC3DLUFD2TC018297", "brand_model": "GS8IIFL GX Premium"}]
    monkeypatch.setattr(module, "load_profile", lambda: dict(PROFILE))
    monkeypatch.setattr(module, "all_profiles", lambda: {"9709112631": dict(PROFILE)})
    monkeypatch.setattr(module, "organizations", lambda: [OOO_ROW])
    monkeypatch.setattr(module, "get_terminals", lambda: [])
    monkeypatch.setattr(module, "save_terminal", lambda data: 1)
    monkeypatch.setattr(module, "get_vehicle_sizes", lambda vins: {})
    monkeypatch.setattr(module, "save_vehicle_sizes", lambda vehicles: 0)
    monkeypatch.setattr(module, "get_vehicle_tech", lambda plates: {})
    monkeypatch.setattr(module, "save_vehicle_tech", lambda items: 0)
    monkeypatch.setattr(module, "get_spec", lambda kind, model: dict(GS8_SPEC))
    monkeypatch.setattr(module, "save_spec", lambda *a, **k: True)

    window = module.EtrnDialog(
        make_contract(), vehicles, address_of=lookup, output_dir=str(tmp_path),
    )
    try:
        assert window.cargo_table.item(0, 2).text() == "1680"
    finally:
        window.deleteLater()


def test_truck_spec_fills_fields(monkeypatch, qt_app, tmp_path):
    """Модель ТС из справочника подставляет грузоподъёмность и вместимость."""
    window = _dialog_with_specs(
        monkeypatch, qt_app, tmp_path, {"capacity_t": "20", "volume_m3": "99"}
    )
    try:
        assert window.vehicle_capacity.text() == "20"
        assert window.vehicle_volume.text() == "99"
    finally:
        window.deleteLater()


def test_save_cargo_models_button(dialog, quiet, monkeypatch):
    from ui import etrn_dialog as module

    saved = []
    monkeypatch.setattr(
        module, "save_spec",
        lambda kind, model, values, source="manual":
            saved.append((kind, model, values)) or True,
    )
    dialog.cargo_table.item(0, 2).setText("1680")
    dialog.cargo_table.item(0, 3).setText("4.5")

    dialog._on_save_cargo_models()

    assert saved and saved[0][0] == "cargo"
    assert saved[0][2]["mass_kg"] == "1680"
    assert saved[0][2]["length_m"] == "4.5"


def test_save_truck_models_button(dialog, quiet, monkeypatch):
    from ui import etrn_dialog as module

    saved = []
    monkeypatch.setattr(
        module, "save_spec",
        lambda kind, model, values, source="manual":
            saved.append((kind, model, values)) or True,
    )
    dialog.vehicle_capacity.setText("18")
    dialog.vehicle_volume.setText("99")

    dialog._on_save_truck_models()

    assert saved and saved[0][0] == "truck"
    assert saved[0][2]["capacity_t"] == "18"


def test_save_cargo_models_needs_values(dialog, quiet):
    dialog.cargo_table.item(0, 2).setText("")

    dialog._on_save_cargo_models()

    assert quiet, "пустые значения не сохраняются"


# ─────────────────────────────────────────────────────────────
# Подсказка характеристик (GigaChat) в окне ЭТрН
# ─────────────────────────────────────────────────────────────

LLM_VALUES = {"mass_kg": "2020", "length_m": "4.98", "width_m": "1.95",
              "height_m": "1.78"}


def test_suggest_specs_fills_from_llm(dialog, quiet, monkeypatch):
    from services.etrn import model_specs_llm
    from ui import etrn_dialog as module

    monkeypatch.setattr(
        module.QMessageBox, "question",
        staticmethod(lambda *args, **kwargs: QMessageBox.Yes),
    )
    monkeypatch.setattr(
        model_specs_llm, "ask_model_specs",
        lambda kind, model, client=None: {
            "values": dict(LLM_VALUES), "confidence": 0.95, "reason": "gac.ru",
        },
    )
    monkeypatch.setattr(model_specs_llm, "apply_result", lambda *a, **k: True)
    dialog.cargo_table.item(0, 2).setText("")
    dialog.cargo_table.item(0, 3).setText("")

    dialog._on_suggest_specs()

    assert dialog.cargo_table.item(0, 2).text() == "2020"
    assert dialog.cargo_table.item(0, 3).text() == "4.98"


def test_suggest_specs_rejected_by_operator(dialog, quiet, monkeypatch):
    from services.etrn import model_specs_llm
    from ui import etrn_dialog as module

    monkeypatch.setattr(
        module.QMessageBox, "question",
        staticmethod(lambda *args, **kwargs: QMessageBox.No),
    )
    monkeypatch.setattr(
        model_specs_llm, "ask_model_specs",
        lambda kind, model, client=None: {
            "values": dict(LLM_VALUES), "confidence": 0.5,
        },
    )
    dialog.cargo_table.item(0, 2).setText("")

    dialog._on_suggest_specs()

    assert dialog.cargo_table.item(0, 2).text() == ""


def test_suggest_specs_unavailable_warns(dialog, quiet, monkeypatch):
    from services.etrn import model_specs_llm

    def boom(kind, model, client=None):
        raise model_specs_llm.SpecsUnavailable("нет ключа")

    monkeypatch.setattr(model_specs_llm, "ask_model_specs", boom)
    dialog.cargo_table.item(0, 2).setText("")

    dialog._on_suggest_specs()

    assert quiet, "недоступность GigaChat — предупреждение"


def test_suggest_specs_same_model_gets_same_numbers(monkeypatch, qt_app, tmp_path):
    """
    Две машины одной модели получают ОДНИ цифры.

    Раньше GigaChat спрашивали для каждой строки отдельно, и ответы
    расходились (баг 06.12.2026: у трёх Aion V EX — три разных массы).
    """
    from services.etrn import model_specs_llm
    from ui import etrn_dialog as module

    vehicles = [
        {"vin": "A1", "brand_model": "Aion V EX"},
        {"vin": "A2", "brand_model": "Aion V EX"},
    ]
    monkeypatch.setattr(module, "load_profile", lambda: dict(PROFILE))
    monkeypatch.setattr(module, "all_profiles", lambda: {"9709112631": dict(PROFILE)})
    monkeypatch.setattr(module, "organizations", lambda: [OOO_ROW])
    monkeypatch.setattr(module, "get_terminals", lambda: [])
    monkeypatch.setattr(module, "save_terminal", lambda data: 1)
    monkeypatch.setattr(module, "get_vehicle_sizes", lambda vins: {})
    monkeypatch.setattr(module, "save_vehicle_sizes", lambda vehicles: 0)
    monkeypatch.setattr(module, "get_vehicle_tech", lambda plates: {})
    monkeypatch.setattr(module, "save_vehicle_tech", lambda items: 0)
    monkeypatch.setattr(module, "get_spec", lambda kind, model: {})
    monkeypatch.setattr(module, "save_spec", lambda *a, **k: True)
    monkeypatch.setattr(
        module.QMessageBox, "question",
        staticmethod(lambda *args, **kwargs: QMessageBox.Yes),
    )
    monkeypatch.setattr(
        module.QMessageBox, "information",
        staticmethod(lambda *args, **kwargs: None),
    )
    monkeypatch.setattr(
        module.QMessageBox, "warning",
        staticmethod(lambda *args, **kwargs: None),
    )
    calls = []

    def fake_ask(kind, model, client=None):
        calls.append(model)
        return {"values": {"mass_kg": "1915", "length_m": "4.605"},
                "confidence": 0.95}

    monkeypatch.setattr(model_specs_llm, "ask_model_specs", fake_ask)
    monkeypatch.setattr(model_specs_llm, "apply_result", lambda *a, **k: True)

    window = module.EtrnDialog(
        make_contract(), vehicles, address_of=lookup, output_dir=str(tmp_path),
    )
    try:
        window._on_suggest_specs()
        assert calls == ["Aion V EX"], "одна модель — один запрос"
        assert window.cargo_table.item(0, 2).text() == "1915"
        assert window.cargo_table.item(1, 2).text() == "1915"
    finally:
        window.deleteLater()


def test_suggest_specs_marks_draft(dialog, quiet, monkeypatch):
    """Значение из GigaChat помечается как черновик."""
    from services.etrn import model_specs_llm
    from ui import etrn_dialog as module

    monkeypatch.setattr(
        module.QMessageBox, "question",
        staticmethod(lambda *args, **kwargs: QMessageBox.Yes),
    )
    monkeypatch.setattr(
        model_specs_llm, "ask_model_specs",
        lambda kind, model, client=None: {
            "values": {"mass_kg": "2020"}, "confidence": 0.9,
        },
    )
    monkeypatch.setattr(model_specs_llm, "apply_result", lambda *a, **k: True)
    dialog.cargo_table.item(0, 2).setText("")

    dialog._on_suggest_specs()

    item = dialog.cargo_table.item(0, 2)
    assert "gigachat" in item.toolTip().lower()


# ─────────────────────────────────────────────────────────────
# Габариты машин
# ─────────────────────────────────────────────────────────────

def test_cargo_table_has_dimension_columns(dialog):
    from ui.etrn_dialog import CARGO_COLUMNS

    assert len(CARGO_COLUMNS) == 9
    assert CARGO_COLUMNS[-2:] == ("Погрузка", "Выгрузка")
    headers = [dialog.cargo_table.horizontalHeaderItem(i).text()
               for i in range(dialog.cargo_table.columnCount())]
    assert "Длина, м" in headers and "Объём, м³" in headers


def test_dimensions_from_table_reach_data(dialog):
    dialog.cargo_table.item(0, 3).setText("4.5")
    dialog.cargo_table.item(0, 4).setText("1.9")
    dialog.cargo_table.item(0, 5).setText("1.6")
    dialog.cargo_table.item(0, 6).setText("13.7")

    item = dialog.collect_data()["cargo"]["items"][0]

    assert item["length"] == "4.5"
    assert item["width"] == "1.9"
    assert item["height"] == "1.6"
    assert item["volume"] == "13.7"


def test_known_dimensions_prefill_table(monkeypatch, qt_app, tmp_path):
    """Габариты, запомненные по VIN, подставляются в новую накладную."""
    from ui import etrn_dialog as module

    monkeypatch.setattr(module, "load_profile", lambda: dict(PROFILE))
    monkeypatch.setattr(module, "all_profiles", lambda: {"9709112631": dict(PROFILE)})
    monkeypatch.setattr(module, "organizations", lambda: [OOO_ROW])
    monkeypatch.setattr(module, "get_terminals", lambda: [])
    monkeypatch.setattr(module, "save_terminal", lambda data: 1)
    monkeypatch.setattr(
        module, "get_vehicle_sizes",
        lambda vins: {"EC3DLUFD2TC018297": {
            "length": "4.5", "width": "1.9", "height": "1.6", "volume": "13.7",
        }},
    )
    monkeypatch.setattr(module, "save_vehicle_sizes", lambda vehicles: 0)

    window = module.EtrnDialog(
        make_contract(), VEHICLES, address_of=lookup, output_dir=str(tmp_path),
    )
    try:
        assert window.cargo_table.item(0, 3).text() == "4.5"
        assert window.cargo_table.item(0, 6).text() == "13.7"
    finally:
        window.deleteLater()


def test_dimensions_saved_on_generate(dialog, quiet, monkeypatch):
    from ui import etrn_dialog as module

    saved = []
    monkeypatch.setattr(
        module, "save_vehicle_sizes", lambda vehicles: saved.append(vehicles) or 1
    )
    dialog.vehicle_capacity.setText("18")
    dialog.vehicle_volume.setText("99")
    dialog.trailer_capacity.setText("18")
    dialog.trailer_volume.setText("99")
    dialog.cargo_table.item(0, 3).setText("4.5")
    dialog.cargo_table.item(0, 4).setText("1.9")
    dialog.cargo_table.item(0, 5).setText("1.6")

    dialog._on_generate()

    assert dialog.last_path
    assert saved and saved[0][0]["vin"] == "EC3DLUFD2TC018297"
    assert saved[0][0]["length"] == "4.5"


def test_dimensions_in_generated_xml(dialog, quiet):
    """Габариты из таблицы попадают в файл (проверка по схеме внутри)."""
    dialog.vehicle_capacity.setText("18")
    dialog.vehicle_volume.setText("99")
    dialog.trailer_capacity.setText("18")
    dialog.trailer_volume.setText("99")
    dialog.cargo_table.item(0, 3).setText("4.5")
    dialog.cargo_table.item(0, 4).setText("1.9")
    dialog.cargo_table.item(0, 5).setText("1.6")

    dialog._on_generate()

    from ui.etrn_dialog import long_path

    payload = open(long_path(dialog.last_path), "rb").read()
    root = ET.fromstring(payload)
    operation = root.find("Документ/СодИнфГО/СвГруз/ОпГруз")
    gabar = operation.find("Габар")
    assert gabar is not None
    assert gabar.get("ДлЗнач") == "4.50"


# ─────────────────────────────────────────────────────────────
# Папка файла: рядом с договором и кнопка «Открыть папку»
# ─────────────────────────────────────────────────────────────

def _make_window(monkeypatch, qt_app, tmp_path, contract=None, vehicles=None,
                 spec_lookup=None, **kwargs):
    from ui import etrn_dialog as module

    # Справочник моделей: по умолчанию заглушка, чтобы тест не лез в базу;
    # тест про заполнение из справочника передаёт свой поиск.

    monkeypatch.setattr(module, "load_profile", lambda: dict(PROFILE))
    monkeypatch.setattr(module, "all_profiles", lambda: {"9709112631": dict(PROFILE)})
    monkeypatch.setattr(module, "organizations", lambda: [OOO_ROW])
    monkeypatch.setattr(module, "get_terminals", lambda: [])
    monkeypatch.setattr(module, "save_terminal", lambda data: 1)
    monkeypatch.setattr(module, "get_vehicle_sizes", lambda vins: {})
    monkeypatch.setattr(module, "save_vehicle_sizes", lambda vehicles: 0)
    monkeypatch.setattr(module, "get_vehicle_tech", lambda plates: {})
    monkeypatch.setattr(module, "save_vehicle_tech", lambda items: 0)
    if spec_lookup is None:
        monkeypatch.setattr(module, "get_spec", lambda kind, model: {})
    else:
        monkeypatch.setattr(module, "get_spec", spec_lookup)
    monkeypatch.setattr(module, "save_spec", lambda *a, **k: True)
    return module.EtrnDialog(
        contract or make_contract(), vehicles or VEHICLES, address_of=lookup,
        output_dir=str(tmp_path), **kwargs,
    )


def test_file_goes_to_contract_folder(monkeypatch, qt_app, tmp_path, quiet):
    """XML ложится в папку созданного договора, а не в подпапку."""
    folder = tmp_path / "рейс"
    folder.mkdir()
    window = _make_window(monkeypatch, qt_app, tmp_path, folder=str(folder))
    try:
        window._on_generate()

        assert window.last_path
        assert os.path.dirname(window.last_path) == str(folder)
        from ui.etrn_dialog import long_path

        assert os.path.exists(long_path(window.last_path))
    finally:
        window.deleteLater()


def test_second_generation_replaces_previous(monkeypatch, qt_app, tmp_path, quiet):
    """
    Повторное формирование оставляет в папке рейса ОДИН XML.

    Имя содержит случайный GUID участника, и раньше в папке копились файлы:
    какой грузить в Контур — непонятно.
    """
    folder = tmp_path / "рейс"
    folder.mkdir()
    window = _make_window(monkeypatch, qt_app, tmp_path, folder=str(folder))
    try:
        window._on_generate()
        first = window.last_path
        window._on_generate()
        second = window.last_path

        names = [
            name for name in os.listdir(folder)
            if name.upper().startswith("ON_TRNACLGROT")
        ]
        assert names == [os.path.basename(second)]
        assert second != first, "GUID в имени разный — файл новый"
    finally:
        window.deleteLater()


def test_ready_window_has_open_folder_button(monkeypatch, qt_app, tmp_path):
    """В окне «Файл готов» есть кнопка «Открыть папку»."""
    from ui import etrn_dialog as module

    window = _make_window(monkeypatch, qt_app, tmp_path)
    captured = {}

    class FakeBox:
        # Класс подменяет QMessageBox целиком, поэтому константы нужны свои.
        Information = 1
        ActionRole = 2
        Ok = "OK"

        def __init__(self, parent=None):
            self.buttons = []

        def setWindowTitle(self, *args):
            pass

        def setIcon(self, *args):
            pass

        def setText(self, text):
            captured["text"] = text

        def addButton(self, *args):
            self.buttons.append(str(args[0]))
            return str(args[0])

        def exec_(self):
            captured["buttons"] = list(self.buttons)
            return 0

        def clickedButton(self):
            return None

    monkeypatch.setattr(module, "QMessageBox", FakeBox)
    try:
        window._show_file_ready(str(tmp_path / "файл.xml"))
    finally:
        window.deleteLater()

    assert "Открыть папку" in captured.get("buttons", [])


def test_role_switch_changes_sender_flag(dialog):
    assert dialog.collect_data()["sender"]["is_expeditor"] is True

    dialog.role_combo.setCurrentIndex(1)          # «Грузоотправитель»
    data = dialog.collect_data()
    assert data["sender"]["is_expeditor"] is False
    assert data["customer"] == {}


def test_vehicle_capacity_from_fields(dialog):
    dialog.vehicle_capacity.setText("18")
    dialog.vehicle_volume.setText("99")

    data = dialog.collect_data()
    assert data["vehicle"]["capacity"] == "18"
    assert data["vehicle"]["volume"] == "99"


# ─────────────────────────────────────────────────────────────
# Типовые параметры автовоза
# ─────────────────────────────────────────────────────────────

def test_tech_defaults_applied(dialog):
    """
    Без справочника и памяти по номеру поля не пустые.

    Автовозы по грузоподъёмности почти не различаются, а схема требует
    оба поля у тягача и прицепа.
    """
    assert dialog.vehicle_capacity.text() == "18"
    assert dialog.vehicle_volume.text() == "99"
    assert dialog.trailer_capacity.text() == "20"
    assert dialog.trailer_volume.text() == "110"


def test_tech_defaults_do_not_overwrite_manual(dialog):
    dialog.vehicle_capacity.setText("25")
    dialog.vehicle_volume.setText("120")

    dialog._apply_known_tech()

    assert dialog.vehicle_capacity.text() == "25"
    assert dialog.vehicle_volume.text() == "120"


def test_tech_defaults_allow_generation(dialog, quiet, monkeypatch):
    """С типовыми значениями проверка проходит без предупреждений."""
    from ui import etrn_dialog as module

    warnings = []
    monkeypatch.setattr(
        module.QMessageBox, "warning",
        staticmethod(lambda *args, **kwargs: warnings.append(args)),
    )

    dialog._on_check()

    assert warnings == [], "ошибок быть не должно"


# ─────────────────────────────────────────────────────────────
# Память параметров тягача и прицепа
# ─────────────────────────────────────────────────────────────

def test_tech_prefilled_from_memory(monkeypatch, qt_app, tmp_path):
    """Грузоподъёмность и вместимость подставляются по госномеру."""
    from ui import etrn_dialog as module

    monkeypatch.setattr(module, "load_profile", lambda: dict(PROFILE))
    monkeypatch.setattr(module, "all_profiles", lambda: {"9709112631": dict(PROFILE)})
    monkeypatch.setattr(module, "organizations", lambda: [OOO_ROW])
    monkeypatch.setattr(module, "get_terminals", lambda: [])
    monkeypatch.setattr(module, "save_terminal", lambda data: 1)
    monkeypatch.setattr(module, "get_vehicle_sizes", lambda vins: {})
    monkeypatch.setattr(module, "save_vehicle_sizes", lambda vehicles: 0)
    monkeypatch.setattr(
        module, "get_vehicle_tech",
        lambda plates: {
            "А123ВС77": {"capacity": "18", "volume": "99", "kind": "truck"},
            "АВ123477": {"capacity": "20", "volume": "110", "kind": "trailer"},
        },
    )
    monkeypatch.setattr(module, "save_vehicle_tech", lambda items: 0)

    window = module.EtrnDialog(
        make_contract(), VEHICLES, address_of=lookup, output_dir=str(tmp_path),
    )
    try:
        assert window.vehicle_capacity.text() == "18"
        assert window.vehicle_volume.text() == "99"
        assert window.trailer_capacity.text() == "20"
        assert window.trailer_volume.text() == "110"
    finally:
        window.deleteLater()


def test_tech_saved_on_generate(dialog, quiet, monkeypatch):
    from ui import etrn_dialog as module

    saved = []
    monkeypatch.setattr(
        module, "save_vehicle_tech", lambda items: saved.append(items) or 1
    )
    dialog.vehicle_capacity.setText("18")
    dialog.vehicle_volume.setText("99")
    dialog.trailer_capacity.setText("20")
    dialog.trailer_volume.setText("110")

    dialog._on_generate()

    assert dialog.last_path
    assert len(saved[0]) == 2
    plates = {item["plate"] for item in saved[0]}
    assert plates == {"А123ВС77", "АВ123477"}
    truck = next(item for item in saved[0] if item["plate"] == "А123ВС77")
    assert truck["capacity"] == "18"
    assert truck["kind"] == "truck"


def test_mass_from_memory_in_cargo_table(monkeypatch, qt_app, tmp_path):
    """Масса брутто позиции тоже подставляется из памяти по VIN."""
    from ui import etrn_dialog as module

    monkeypatch.setattr(module, "load_profile", lambda: dict(PROFILE))
    monkeypatch.setattr(module, "all_profiles", lambda: {"9709112631": dict(PROFILE)})
    monkeypatch.setattr(module, "organizations", lambda: [OOO_ROW])
    monkeypatch.setattr(module, "get_terminals", lambda: [])
    monkeypatch.setattr(module, "save_terminal", lambda data: 1)
    monkeypatch.setattr(
        module, "get_vehicle_sizes",
        lambda vins: {"EC3DLUFD2TC018297": {"mass": "2500"}},
    )
    monkeypatch.setattr(module, "save_vehicle_sizes", lambda vehicles: 0)
    monkeypatch.setattr(module, "get_vehicle_tech", lambda plates: {})
    monkeypatch.setattr(module, "save_vehicle_tech", lambda items: 0)

    window = module.EtrnDialog(
        make_contract(), VEHICLES, address_of=lookup, output_dir=str(tmp_path),
    )
    try:
        assert window.cargo_table.item(0, 2).text() == "2500"
    finally:
        window.deleteLater()


# ─────────────────────────────────────────────────────────────
# Владение ТС и основание аренды/лизинга
# ─────────────────────────────────────────────────────────────

def test_ownership_combo_has_five_types(dialog):
    codes = [
        dialog.owner_type.itemData(index)
        for index in range(dialog.owner_type.count())
    ]
    assert codes == ["1", "2", "3", "4", "5"]


def test_lease_fields_enabled_only_for_arenda(dialog):
    dialog.owner_type.setCurrentIndex(0)          # собственность
    assert dialog.lease_number.isEnabled() is False

    dialog.owner_type.setCurrentIndex(2)          # аренда (код 3)
    assert dialog.lease_number.isEnabled() is True
    assert dialog.lease_inn.isEnabled() is True

    dialog.owner_type.setCurrentIndex(1)          # совместная собственность
    assert dialog.lease_number.isEnabled() is False


def test_collect_extra_passes_lease(dialog):
    dialog.owner_type.setCurrentIndex(2)          # аренда
    dialog.lease_number.setText("25-02/28")
    dialog.lease_date.setText("28.02.2025")
    dialog.lease_inn.setText("7701234560")

    extra = dialog.collect_extra()

    assert extra["vehicle"]["owner_type"] == "3"
    assert extra["vehicle"]["lease"]["number"] == "25-02/28"
    assert extra["vehicle"]["lease"]["date"] == "28.02.2025"
    assert extra["vehicle"]["lease"]["inn"] == "7701234560"


def test_trailer_lease_separate_from_vehicle(dialog):
    """У прицепа своё владение и свой документ — они не смешиваются."""
    dialog.owner_type.setCurrentIndex(0)          # тягач — собственность
    dialog.trailer_owner_type.setCurrentIndex(3)  # прицеп — лизинг (код 4)
    dialog.trailer_lease_number.setText("ЛЗ-7")
    dialog.lease_number.setText("")

    extra = dialog.collect_extra()

    assert extra["vehicle"]["owner_type"] == "1"
    assert extra["vehicle"]["lease"] == {}
    assert extra["trailer"]["owner_type"] == "4"
    assert extra["trailer"]["lease"]["number"] == "ЛЗ-7"


def test_lease_payload_empty_when_nothing_filled(dialog):
    dialog.owner_type.setCurrentIndex(2)          # аренда, но документ пуст
    assert dialog._lease_payload("vehicle") == {}


def test_loading_time_from_window(dialog):
    data = dialog.collect_data()

    assert data["loading"]["datetime"] == "29.11.2026"
    assert data["loading"]["datetime_time"] == "10:00"
    assert data["loading"]["timezone"] == "+03:00"


# ─────────────────────────────────────────────────────────────
# Телефоны заказчика и перевозчика
# ─────────────────────────────────────────────────────────────

def test_party_phones_prefilled(dialog):
    assert dialog.customer_phone.text() == "+79007654321"
    assert dialog.carrier_phone.text() == "+79372044463"


def test_party_phone_has_no_fake_placeholder(dialog):
    """
    В поле телефона нет подсказки-примера.

    Серый «+7 900 000-00-00» выглядел как введённый номер, и оператор
    считал, что телефон уже есть (баг 07.12.2026).
    """
    assert dialog.customer_phone.placeholderText() == ""
    assert dialog.carrier_phone.placeholderText() == ""


def test_customer_phone_taken_from_profile_for_own_org(monkeypatch, qt_app, tmp_path):
    """Заказчик перевозки — наша организация: телефон берётся из профиля."""
    from ui import etrn_dialog as module

    monkeypatch.setattr(
        "db.crud.organizations.get_all_organizations",
        lambda **kwargs: [],
    )

    monkeypatch.setattr(module, "load_profile", lambda: dict(PROFILE))
    monkeypatch.setattr(module, "all_profiles", lambda: {"9709112631": dict(PROFILE)})
    monkeypatch.setattr(module, "organizations", lambda: [OOO_ROW])
    monkeypatch.setattr(module, "get_terminals", lambda: [])
    monkeypatch.setattr(module, "save_terminal", lambda data: 1)
    monkeypatch.setattr(module, "get_vehicle_sizes", lambda vins: {})
    monkeypatch.setattr(module, "save_vehicle_sizes", lambda vehicles: 0)
    monkeypatch.setattr(module, "get_vehicle_tech", lambda plates: {})
    monkeypatch.setattr(module, "save_vehicle_tech", lambda items: 0)
    monkeypatch.setattr(module, "get_spec", lambda kind, model: {})
    monkeypatch.setattr(module, "save_spec", lambda *a, **k: True)
    contract = make_contract()
    contract.customer = {
        "full_name": PROFILE["full_name"], "inn": PROFILE["inn"], "phone": "",
    }

    window = module.EtrnDialog(
        contract, VEHICLES, address_of=lookup, output_dir=str(tmp_path),
    )
    try:
        assert window.customer_phone.text() == PROFILE["phone"]
    finally:
        window.deleteLater()


# ─────────────────────────────────────────────────────────────
# Реквизиты заказчика перевозки
# ─────────────────────────────────────────────────────────────

def test_customer_fields_exist(dialog):
    assert dialog.customer_name.text() == 'ООО "Клиент"'
    assert dialog.customer_inn.text() == "9717156897"


def test_customer_fields_reach_title(dialog):
    dialog.customer_inn.setText("7701234560")
    dialog.customer_name.setText("ООО Новый заказчик")

    data = dialog.collect_data()

    assert data["customer"]["inn"] == "7701234560"
    assert data["customer"]["name"] == "ООО Новый заказчик"


def test_customer_inn_taken_from_profile_when_same_org(monkeypatch, qt_app, tmp_path):
    """Заказчик без ИНН, но это наша организация — ИНН из профиля."""
    from ui import etrn_dialog as module

    monkeypatch.setattr(
        "db.crud.organizations.get_all_organizations",
        lambda **kwargs: [],
    )

    monkeypatch.setattr(module, "load_profile", lambda: dict(PROFILE))
    monkeypatch.setattr(module, "all_profiles", lambda: {"9709112631": dict(PROFILE)})
    monkeypatch.setattr(module, "organizations", lambda: [OOO_ROW])
    monkeypatch.setattr(module, "get_terminals", lambda: [])
    monkeypatch.setattr(module, "save_terminal", lambda data: 1)
    monkeypatch.setattr(module, "get_vehicle_sizes", lambda vins: {})
    monkeypatch.setattr(module, "save_vehicle_sizes", lambda vehicles: 0)
    monkeypatch.setattr(module, "get_vehicle_tech", lambda plates: {})
    monkeypatch.setattr(module, "save_vehicle_tech", lambda items: 0)
    monkeypatch.setattr(module, "get_spec", lambda kind, model: {})
    monkeypatch.setattr(module, "save_spec", lambda *a, **k: True)
    contract = make_contract()
    contract.customer = {"full_name": PROFILE["full_name"], "phone": "+79001234567"}

    window = module.EtrnDialog(
        contract, VEHICLES, address_of=lookup, output_dir=str(tmp_path),
    )
    try:
        assert window.customer_inn.text() == PROFILE["inn"]
    finally:
        window.deleteLater()


def test_find_customer_inn_fills_field(dialog, quiet, monkeypatch):
    from services.etrn import salon_lookup

    monkeypatch.setattr(
        salon_lookup, "find_salon",
        lambda name, city="": {"name": 'ООО "Клиент"', "inn": "9717156897"},
    )
    dialog.customer_inn.setText("")

    dialog._on_find_customer_inn()

    assert dialog.customer_inn.text() == "9717156897"


def test_find_customer_inn_requires_name(dialog, quiet):
    dialog.customer_name.setText("")

    dialog._on_find_customer_inn()

    assert quiet, "без наименования искать нечего"


# ─────────────────────────────────────────────────────────────
# Грузополучатель по ссылке на запись справочника
# ─────────────────────────────────────────────────────────────

def test_problems_hint_points_to_block():
    """
    Подсказка в окне «Данные неполные» называет блок, где исправить.

    Оператор видел «заказчик перевозки: не заполнен телефон» и не знал,
    что поле — в «Сторонах» (жалоба 07.12.2026).
    """
    from ui.etrn_dialog import EtrnDialog

    hint = EtrnDialog._problems_hint(
        ["заказчик перевозки: не заполнен телефон (в Т1 он обязателен)"]
    )
    assert "Стороны" in hint

    cargo_hint = EtrnDialog._problems_hint(
        ["груз, S9 SX Premium: не заполнена масса брутто"]
    )
    assert "Груз" in cargo_hint


def test_problems_hint_empty_for_unknown():
    from ui.etrn_dialog import EtrnDialog

    assert EtrnDialog._problems_hint(["неизвестная проблема"]) == ""


def test_point_record_prefers_address_id(monkeypatch, qt_app, isolated_db, tmp_path):
    """
    Точка со ссылкой на справочник: салон берётся по id, а не по тексту.

    Адрес в заявке часто записан иначе, чем в справочнике, и поиск по
    строке терял салон с ИНН и телефоном.
    """
    from db.crud.addresses import save_address, set_address_details
    from ui import etrn_dialog as module

    addr_id = save_address(
        "unloading", "141870, Московская обл, с. Белый Раст, влд. 112",
        salon_name="ООО Салон", salon_inn="7701234560",
    )
    set_address_details(addr_id, {"salon_phone": "+79001234567"})
    contract = make_contract()
    contract.unloadings = [{
        "address": "другой текст адреса", "address_id": addr_id, "name": "",
    }]
    monkeypatch.setattr(module, "load_profile", lambda: dict(PROFILE))
    monkeypatch.setattr(module, "all_profiles", lambda: {"9709112631": dict(PROFILE)})
    monkeypatch.setattr(module, "organizations", lambda: [OOO_ROW])
    monkeypatch.setattr(module, "get_terminals", lambda: [])
    monkeypatch.setattr(module, "save_terminal", lambda data: 1)
    monkeypatch.setattr(module, "get_vehicle_sizes", lambda vins: {})
    monkeypatch.setattr(module, "save_vehicle_sizes", lambda vehicles: 0)
    monkeypatch.setattr(module, "get_vehicle_tech", lambda plates: {})
    monkeypatch.setattr(module, "save_vehicle_tech", lambda items: 0)
    monkeypatch.setattr(module, "get_spec", lambda kind, model: {})
    monkeypatch.setattr(module, "save_spec", lambda *a, **k: True)

    window = module.EtrnDialog(
        contract, VEHICLES, address_of=lambda address: None,
        output_dir=str(tmp_path),
    )
    try:
        assert window.consignee_name.text() == "ООО Салон"
        assert window.consignee_inn.text() == "7701234560"
        assert window.consignee_phone.text() == "+79001234567"
    finally:
        window.deleteLater()


def test_party_phones_reach_title(dialog):
    dialog.customer_phone.setText("+7 900 111-22-33")

    data = dialog.collect_data()

    assert data["customer"]["phone"] == "+7 900 111-22-33"


def test_party_phone_saved_to_card(dialog, quiet, monkeypatch):
    from db import database

    saved = []
    monkeypatch.setattr(
        database, "load_organization",
        lambda org_id, is_carrier=False: {"id": org_id, "phone": ""},
    )
    monkeypatch.setattr(
        database, "update_organization",
        lambda org_id, org, is_carrier=False:
            saved.append((org_id, org.get("phone"), is_carrier)) or True,
    )
    dialog.contract.customer = dict(dialog.contract.customer, id=42)
    dialog.customer_phone.setText("+7 900 111-22-33")

    dialog._on_save_customer_phone()

    assert saved and saved[0][0] == 42
    assert saved[0][1] == "+7 900 111-22-33"
    assert saved[0][2] is False


def test_party_phone_without_card_warns(dialog, quiet):
    dialog.contract.customer = dict(dialog.contract.customer)
    dialog.contract.customer.pop("id", None)
    dialog.customer_phone.setText("+7 900 111-22-33")

    dialog._on_save_customer_phone()

    assert quiet, "без карточки сохранять некуда"


# ─────────────────────────────────────────────────────────────
# Грузополучатель: ИНН из DaData, телефон и сохранение
# ─────────────────────────────────────────────────────────────

SALON_FOUND = {
    "name": 'ООО "АВТО-5"',
    "inn": "1215104114",
    "kpp": "121501001",
    "ogrn": "1215100000001",
    "phone": "",
    "email": "salon@example.ru",
    "status": "ACTIVE",
}


def test_find_salon_inn_fills_requisites(dialog, quiet, monkeypatch):
    from services.etrn import salon_lookup

    monkeypatch.setattr(
        salon_lookup, "find_salon", lambda name, city="", street="", **kwargs: dict(SALON_FOUND)
    )
    dialog.consignee_name.setText('ООО "АВТО-5"')
    dialog.consignee_inn.setText("")
    dialog.consignee_kpp.setText("")

    dialog._on_find_salon_inn()

    assert dialog.consignee_inn.text() == "1215104114"
    assert dialog.consignee_kpp.text() == "121501001"


def test_find_salon_inn_not_found_warns(dialog, quiet, monkeypatch):
    from infrastructure.api import dadata as dadata_module
    from services.etrn import salon_lookup

    class EmptyDadata:
        """Клиент без ключа/сети: подсказки по названию пусты."""

        def __init__(self, *args, **kwargs):
            pass

        def suggest_parties(self, query, count=5):
            return []

    # В CI ключа DaData нет — подменяем клиент целиком (а не только метод),
    # иначе DadataClient() упадёт с ValueError ещё до вызова.
    monkeypatch.setattr(dadata_module, "DadataClient", EmptyDadata)
    monkeypatch.setattr(salon_lookup, "find_salon",
                        lambda name, city="", street="", **kwargs: None)
    dialog.consignee_name.setText("Неизвестный салон")
    dialog.consignee_inn.setText("")

    dialog._on_find_salon_inn()

    assert dialog.consignee_inn.text() == ""
    assert quiet, "оператор должен узнать, что совпадения нет"


def test_find_salon_inn_requires_name(dialog, quiet):
    dialog.consignee_name.setText("")

    dialog._on_find_salon_inn()

    assert quiet, "без названия искать нечего"


def test_salon_inn_autofilled_on_show(dialog, quiet, monkeypatch):
    """При открытии окна ИНН салона подбирается сам, без нажатий."""
    from PyQt5.QtWidgets import QApplication

    from services.etrn import salon_lookup

    monkeypatch.setattr(
        salon_lookup, "find_salon", lambda name, city="", street="", **kwargs: dict(SALON_FOUND)
    )
    dialog.consignee_inn.setText("")
    dialog.consignee_kpp.setText("")

    dialog.show()
    QApplication.processEvents()

    assert dialog.consignee_inn.text() == "1215104114"
    assert dialog.consignee_kpp.text() == "121501001"


def test_salon_inn_not_overwritten_on_show(dialog, quiet, monkeypatch):
    """Заполненный ИНН не трогается: сеть не нужна."""
    from PyQt5.QtWidgets import QApplication

    from services.etrn import salon_lookup

    calls = []
    monkeypatch.setattr(
        salon_lookup, "find_salon",
        lambda name, city="": calls.append(name) or dict(SALON_FOUND),
    )
    dialog.consignee_inn.setText("1215104114")

    dialog.show()
    QApplication.processEvents()

    assert calls == []
    assert dialog.consignee_inn.text() == "1215104114"


def test_salon_inn_autofill_silent_when_not_found(dialog, quiet, monkeypatch):
    """Не нашлось — окно не ругается и поле остаётся пустым."""
    from PyQt5.QtWidgets import QApplication

    from services.etrn import salon_lookup

    monkeypatch.setattr(salon_lookup, "find_salon",
                        lambda name, city="", street="", **kwargs: None)
    dialog.consignee_inn.setText("")

    dialog.show()
    QApplication.processEvents()

    assert dialog.consignee_inn.text() == ""
    assert not quiet, "при открытии диалогов быть не должно"


def test_salon_inn_pick_from_candidates(dialog, quiet, monkeypatch):
    """
    Точного совпадения нет — окно предлагает кандидатов и ставит ИНН.

    DaData по «Капитан» в Ижевске не находит ничего, а без города нашёл бы
    московскую фирму: подставлять её молча нельзя (жалоба 07.12.2026).
    """
    from PyQt5.QtWidgets import QInputDialog

    from services.etrn import salon_lookup

    monkeypatch.setattr(salon_lookup, "find_salon",
                        lambda name, city="", street="", **kwargs: None)
    monkeypatch.setattr(
        salon_lookup, "salon_candidates",
        lambda name, city="", street="", **kwargs: [
            {"name": 'ООО "КАПИТАН"', "inn": "9722031815", "kpp": "781401001",
             "city": "Санкт-Петербург", "city_matches": False},
        ],
    )
    monkeypatch.setattr(
        QInputDialog, "getItem",
        staticmethod(lambda *args, **kwargs: (args[3][0], True)),
    )
    dialog.consignee_inn.setText("")

    dialog._on_find_salon_inn()

    assert dialog.consignee_inn.text() == "9722031815"


def test_salon_inn_cancelled_keeps_empty(dialog, quiet, monkeypatch):
    from PyQt5.QtWidgets import QInputDialog

    from services.etrn import salon_lookup

    monkeypatch.setattr(salon_lookup, "find_salon",
                        lambda name, city="", street="", **kwargs: None)
    monkeypatch.setattr(
        salon_lookup, "salon_candidates",
        lambda name, city="", street="", **kwargs: [
            {"name": 'ООО "КАПИТАН"', "inn": "9722031815", "kpp": "",
             "city": "", "city_matches": False},
        ],
    )
    monkeypatch.setattr(
        QInputDialog, "getItem",
        staticmethod(lambda *args, **kwargs: ("", False)),
    )
    dialog.consignee_inn.setText("")

    dialog._on_find_salon_inn()

    assert dialog.consignee_inn.text() == ""


def test_save_salon_writes_to_directory(dialog, quiet, monkeypatch):
    from db.crud import addresses as addresses_module

    saved = []
    monkeypatch.setattr(
        addresses_module, "set_address_salon",
        lambda addr_id, values: saved.append((addr_id, values)) or True,
    )
    monkeypatch.setattr(
        dialog, "_point_record", lambda point, point_type="unloading": {"id": 7}
    )
    dialog.consignee_inn.setText("1215104114")
    dialog.consignee_phone.setText("+78362000000")

    dialog._on_save_salon()

    assert saved and saved[0][0] == 7
    assert saved[0][1]["salon_inn"] == "1215104114"
    assert saved[0][1]["salon_phone"] == "+78362000000"


def test_save_salon_without_record_warns(dialog, quiet, monkeypatch):
    monkeypatch.setattr(
        dialog, "_point_record", lambda point, point_type="unloading": {}
    )

    dialog._on_save_salon()

    assert quiet, "точки нет в справочнике — сохранять некуда"


def test_find_salon_phone_opens_browser(dialog, quiet, monkeypatch):
    import webbrowser

    opened = []
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url) or True)
    dialog.consignee_name.setText('ООО "АВТО-5"')

    dialog._on_find_salon_phone()

    assert opened and "yandex" in opened[0]
    assert quiet, "оператору подсказывают, что делать дальше"


# ─────────────────────────────────────────────────────────────
# Терминал погрузки
# ─────────────────────────────────────────────────────────────

def test_terminal_prefilled_from_point_name(dialog):
    """Наименование точки погрузки подсказывает терминал."""
    assert dialog.terminal_name.text() == "ТЛЦ"


def test_terminal_passed_with_kpp(dialog):
    dialog.terminal_inn.setText("7703543814")
    dialog.terminal_kpp.setText("500701001")
    dialog.terminal_phone.setText("+79650000000")

    terminal = dialog.collect_extra().get("terminal") or {}

    assert terminal["name"] == "ТЛЦ"
    assert terminal["inn"] == "7703543814"
    assert terminal["kpp"] == "500701001"
    assert terminal["phone"] == "+79650000000"


def test_terminal_absent_when_name_cleared(dialog):
    dialog.terminal_name.setText("")

    assert "terminal" not in dialog.collect_extra()


def test_terminal_combo_lists_directory(dialog):
    """Склад выбирается из справочника, а не вводится каждый раз."""
    assert dialog.terminal_combo.count() == 2
    assert dialog.terminal_combo.itemData(0) == ""
    assert isinstance(dialog.terminal_combo.itemData(1), dict)


def test_terminal_selected_fills_requisites(dialog):
    dialog.terminal_combo.setCurrentIndex(1)
    dialog._on_terminal_selected()

    assert dialog.terminal_name.text() == 'ООО "ТЛЦ Белый Раст"'
    assert dialog.terminal_inn.text() == "7703543814"
    assert dialog.terminal_kpp.text() == "500701001"
    assert dialog.terminal_phone.text() == "+79650000000"


def test_save_terminal_to_directory(dialog, quiet, monkeypatch):
    from ui import etrn_dialog as module

    saved = []
    monkeypatch.setattr(
        module, "save_terminal", lambda data: saved.append(data) or 1
    )
    dialog.terminal_name.setText("Новый склад")
    dialog.terminal_inn.setText("7701234560")

    dialog._on_save_terminal()

    assert saved and saved[0]["name"] == "Новый склад"
    assert saved[0]["inn"] == "7701234560"


def test_save_terminal_without_name_warns(dialog, quiet):
    dialog.terminal_name.setText("")

    dialog._on_save_terminal()

    assert quiet, "должно появиться предупреждение"


def test_terminal_reaches_xml(dialog, quiet, tmp_path):
    """Терминал с ИНН попадает в титул как владелец места погрузки."""
    dialog.vehicle_capacity.setText("18")
    dialog.vehicle_volume.setText("99")
    dialog.trailer_capacity.setText("18")
    dialog.trailer_volume.setText("99")
    dialog.terminal_inn.setText("7703543814")
    dialog.terminal_kpp.setText("500701001")
    dialog.terminal_phone.setText("+79650000000")

    dialog._on_generate()

    assert dialog.last_path
    from ui.etrn_dialog import long_path

    payload = open(long_path(dialog.last_path), "rb").read()
    root = ET.fromstring(payload)
    owner = root.find("Документ/СодИнфГО/СвПогруз/ВладИнфр")
    assert owner.get("СовпГОВ") == "2"
    assert owner.find("РекВладИнф/ИдСв/СвЮЛУч").get("ИННЮЛ") == "7703543814"


# ─────────────────────────────────────────────────────────────
# Своя организация — только наши две, из сохранённых профилей
# ─────────────────────────────────────────────────────────────

def _combo_index(window, inn: str) -> int:
    """Индекс пункта по ИНН (порядок зависит от названий — не полагаемся)."""
    for index in range(window.org_combo.count()):
        if str(window.org_combo.itemData(index) or "") == inn:
            return index
    return -1


def test_only_our_organizations_are_listed(dialog):
    """В списке ровно наши юрлица, а не весь справочник контрагентов."""
    listed = [
        str(dialog.org_combo.itemData(index) or "")
        for index in range(dialog.org_combo.count())
    ]

    assert "9709112631" in listed
    assert "616610295207" in listed
    assert "6320033101" not in listed          # перевозчик из заявки — не наш
    # Плюс «выберите», «добавить» и ни одной лишней организации.
    assert len([item for item in listed if item.isdigit()]) == 2


def test_organization_picked_from_saved(dialog):
    dialog.org_combo.setCurrentIndex(_combo_index(dialog, "9709112631"))

    data = dialog.collect_data()
    assert data["sender"]["inn"] == "9709112631"
    assert data["sender"]["name"] == 'ООО "Технологистика"'
    assert data["sender"]["phone"] == "+79019300309"


# ─────────────────────────────────────────────────────────────
# Телефон своей организации
# ─────────────────────────────────────────────────────────────

def test_org_phone_prefilled_from_profile(dialog):
    assert dialog.org_phone.text() == "+79019300309"


def test_org_phone_used_in_title(dialog):
    dialog.org_phone.setText("+7 901 111-22-33")

    data = dialog.collect_data()

    assert data["sender"]["phone"] == "+7 901 111-22-33"


def test_org_phone_switched_with_organization(dialog):
    """У ИП свой номер — при переключении поле меняется."""
    dialog.org_phone.setText("+79001112233")
    dialog.org_combo.setCurrentIndex(_combo_index(dialog, "616610295207"))
    dialog._on_organization_selected()

    assert dialog.org_phone.text() == "+79001112233"


def test_org_phone_saved_on_generate(dialog, quiet, monkeypatch):
    from ui import etrn_dialog as module

    saved = []
    monkeypatch.setattr(module, "save_profile", lambda data: saved.append(data) or True)
    dialog.vehicle_capacity.setText("18")
    dialog.vehicle_volume.setText("99")
    dialog.trailer_capacity.setText("18")
    dialog.trailer_volume.setText("99")
    dialog.org_phone.setText("+7 901 111-22-33")

    dialog._on_generate()

    assert dialog.last_path
    assert saved and saved[0]["phone"] == "+7 901 111-22-33"


def test_save_phone_button_saves_profile(dialog, quiet, monkeypatch):
    from ui import etrn_dialog as module

    saved = []
    monkeypatch.setattr(module, "save_profile", lambda data: saved.append(data) or True)
    dialog.org_phone.setText("+7 901 111-22-33")

    dialog._on_save_phone()

    assert saved and saved[0]["phone"] == "+7 901 111-22-33"
    assert quiet, "оператор должен увидеть подтверждение"


def test_save_phone_button_requires_number(dialog, quiet):
    dialog.org_phone.setText("")

    dialog._on_save_phone()

    assert quiet, "пустой номер не сохраняется"


def test_save_phone_button_requires_organization(dialog, quiet):
    dialog.profile = dict(dialog.profile)
    dialog.profile.pop("organization_inn", None)
    dialog.org_phone.setText("+7 901 111-22-33")

    dialog._on_save_phone()

    assert quiet, "без выбранной организации сохранять некуда"


def test_switch_between_two_organizations(dialog):
    """У нас два юрлица: переключение меняет реквизиты и подписанта."""
    dialog.org_combo.setCurrentIndex(_combo_index(dialog, "9709112631"))
    first = dialog.collect_data()["sender"]

    dialog.org_combo.setCurrentIndex(_combo_index(dialog, "616610295207"))
    second = dialog.collect_data()["sender"]

    assert first["inn"] != second["inn"]
    assert second["inn"] == "616610295207"
    assert second["name"].startswith("ИП Хейгетян")


def test_switch_updates_signer(dialog):
    """
    Смена организации меняет подписанта (баг 06.12.2026).

    Было: выбрали ИП, а в поле остался директор ООО — подписант
    обновлялся только когда поле пустое.
    """
    dialog.org_combo.setCurrentIndex(_combo_index(dialog, "9709112631"))
    dialog._on_organization_selected()
    assert dialog.signer_fio.text() == "Ахмедов Тимур Артурович"
    assert dialog.signer_position.text() == "Генеральный директор"

    dialog.org_combo.setCurrentIndex(_combo_index(dialog, "616610295207"))
    dialog._on_organization_selected()

    assert dialog.signer_fio.text() == "Хейгетян Елена Валентиновна"
    assert dialog.signer_position.text() == "Индивидуальный предприниматель"


def test_organization_choice_fills_signer(dialog):
    dialog.org_combo.setCurrentIndex(_combo_index(dialog, "616610295207"))
    dialog._on_organization_selected()

    assert dialog.signer_fio.text() == "Хейгетян Елена Валентиновна"
    assert dialog.signer_position.text() == "Индивидуальный предприниматель"


def test_switching_back_restores_ooo_signer(dialog):
    """Обратное переключение тоже ставит своего подписанта."""
    dialog.org_combo.setCurrentIndex(_combo_index(dialog, "616610295207"))
    dialog._on_organization_selected()

    dialog.org_combo.setCurrentIndex(_combo_index(dialog, "9709112631"))
    dialog._on_organization_selected()

    assert dialog.signer_fio.text() == "Ахмедов Тимур Артурович"
    assert dialog.signer_position.text() == "Генеральный директор"


def test_add_organization_item_opens_profile(dialog, monkeypatch):
    """Пункт «Добавить организацию…» открывает поиск по справочнику."""
    from ui import etrn_dialog as module

    opened = []
    monkeypatch.setattr(
        dialog, "_on_edit_profile", lambda: opened.append(True)
    )

    add_index = dialog.org_combo.count() - 1
    assert dialog.org_combo.itemData(add_index) == module.ADD_ORGANIZATION

    dialog.org_combo.setCurrentIndex(add_index)
    assert opened == [True]


def test_profile_dialog_search_filters_directory(qt_app):
    """В диалоге профиля — поиск: справочник большой, листать его нельзя."""
    from ui.etrn_dialog import OrganizationProfileDialog

    dialog = OrganizationProfileDialog({}, [OOO_ROW, IP_ROW])
    try:
        assert dialog.org_combo.count() <= 51       # начало списка, не всё
        dialog.search_edit.setText("техноло")
        found = -1
        for index in range(dialog.org_combo.count()):
            if isinstance(dialog.org_combo.itemData(index), dict):
                found = index
                break
        assert found >= 0, "поиск не нашёл организацию"
        dialog.org_combo.setCurrentIndex(found)
        profile = dialog.get_profile()
    finally:
        dialog.deleteLater()

    assert profile is not None
    assert profile["inn"] == "9709112631"
    assert profile["full_name"] == 'ООО "Технологистика"'


# ─────────────────────────────────────────────────────────────
# Первый запуск: организаций ещё нет
# ─────────────────────────────────────────────────────────────

@pytest.fixture
def empty_dialog(monkeypatch, qt_app, tmp_path):
    """Окно без сохранённых профилей — состояние первого запуска."""
    from ui import etrn_dialog as module

    monkeypatch.setattr(module, "load_profile", lambda: {})
    monkeypatch.setattr(module, "save_profile", lambda data: True)
    monkeypatch.setattr(module, "all_profiles", lambda: {})
    monkeypatch.setattr(module, "organizations", lambda: [OOO_ROW, IP_ROW])
    monkeypatch.setattr(module, "get_terminals", lambda: [dict(TERMINAL_ROW)])
    monkeypatch.setattr(module, "save_terminal", lambda data: 1)
    monkeypatch.setattr(module, "get_vehicle_sizes", lambda vins: {})
    monkeypatch.setattr(module, "save_vehicle_sizes", lambda vehicles: 0)
    monkeypatch.setattr(module, "get_vehicle_tech", lambda plates: {})
    monkeypatch.setattr(module, "save_vehicle_tech", lambda items: 0)
    # Справочник моделей: пусто и заглушка записи — тест не должен лезть в базу.
    monkeypatch.setattr(module, "get_spec", lambda kind, model: {})
    monkeypatch.setattr(module, "save_spec", lambda *a, **k: True)

    window = module.EtrnDialog(
        make_contract(), VEHICLES, address_of=lookup, output_dir=str(tmp_path),
    )
    yield window
    window.deleteLater()


def test_empty_list_has_only_service_items(empty_dialog):
    """Нет профилей — в списке только «выберите» и «добавить», без чужих."""
    from ui.etrn_dialog import ADD_ORGANIZATION

    data = [
        empty_dialog.org_combo.itemData(index)
        for index in range(empty_dialog.org_combo.count())
    ]
    assert data == ["", ADD_ORGANIZATION]


def test_empty_list_explains_what_to_do(empty_dialog):
    """Пустой список не оставляет оператора без объяснения."""
    text = empty_dialog.org_label.text().lower()

    assert "не добавлены" in text
    assert "добавление организации" in text


def test_first_show_opens_profile_dialog(empty_dialog, monkeypatch):
    """При первом показе без организаций сразу предлагаем добавить."""
    opened = []
    monkeypatch.setattr(
        empty_dialog, "_on_edit_profile", lambda: opened.append(True)
    )

    empty_dialog.show()
    empty_dialog.show()          # второй показ диалог не повторяет

    assert opened == [True]


def test_show_does_not_open_dialog_when_organizations_exist(dialog, monkeypatch):
    """Если организации уже добавлены — ничего не навязываем."""
    opened = []
    monkeypatch.setattr(dialog, "_on_edit_profile", lambda: opened.append(True))

    dialog.show()

    assert opened == []


# ─────────────────────────────────────────────────────────────
# Проверка и генерация
# ─────────────────────────────────────────────────────────────

def test_check_reports_missing_capacity(dialog, quiet):
    dialog.vehicle_capacity.setText("")

    dialog._on_check()

    assert quiet, "должно появиться окно с проблемами"


def test_check_passes_with_full_data(dialog, quiet):
    dialog.vehicle_capacity.setText("18")
    dialog.vehicle_volume.setText("99")
    dialog.trailer_capacity.setText("18")
    dialog.trailer_volume.setText("99")

    dialog._on_check()

    assert quiet, "должно появиться окно проверки"


def test_generate_writes_valid_file(dialog, quiet, tmp_path):
    dialog.vehicle_capacity.setText("18")
    dialog.vehicle_volume.setText("99")
    dialog.trailer_capacity.setText("18")
    dialog.trailer_volume.setText("99")

    dialog._on_generate()

    assert dialog.last_path, "файл должен быть сформирован"
    path = dialog.last_path
    # Имя файла ЭТрН (~160 символов) вместе с путём выходит за 260
    # символов Windows, поэтому существование проверяем через префикс
    # длинного пути — так же, как проверяет сам диалог.
    from ui.etrn_dialog import long_path

    assert os.path.isfile(long_path(path))
    assert path.endswith(".xml")
    payload = open(long_path(path), "rb").read()
    assert validate_bytes(payload) == []
    assert payload.startswith(b'<?xml version="1.0" encoding="windows-1251"?>')
    # Файл лёг в папку рейса (подпапку выходной папки).
    assert os.path.dirname(path) != str(tmp_path)
    assert "ТЛ-894" in os.path.dirname(path) or "2026" in os.path.dirname(path)


def test_generate_does_not_write_when_data_incomplete(dialog, quiet, tmp_path):
    dialog.vehicle_capacity.setText("")

    dialog._on_generate()

    assert dialog.last_path == ""
    everything = []
    for root, _dirs, files in os.walk(str(tmp_path)):
        everything.extend(files)
    assert everything == []


# ─────────────────────────────────────────────────────────────
# Профиль
# ─────────────────────────────────────────────────────────────

def test_profile_dialog_collects_requisites(qt_app):
    from ui.etrn_dialog import OrganizationProfileDialog

    dialog = OrganizationProfileDialog(dict(PROFILE))
    try:
        profile = dialog.get_profile()
    finally:
        dialog.deleteLater()

    assert profile["inn"] == "9709112631"
    assert profile["address"]["region_code"] == "77"
    assert profile["director_position"] == "Генеральный директор"


def test_profile_requires_name_and_inn(qt_app, quiet):
    from ui import etrn_dialog as module

    dialog = module.OrganizationProfileDialog({})
    try:
        dialog._on_save()
        assert quiet                     # предупреждение, окно не закрылось
    finally:
        dialog.deleteLater()


# ─────────────────────────────────────────────────────────────
# Несколько мест погрузки/выгрузки (Т1: по одному на накладную)
# ─────────────────────────────────────────────────────────────

def _two_unloadings():
    """Заявка с двумя местами выгрузки (два разных салона)."""
    contract = make_contract()
    # Адреса с «Уфа»: справочник-заглушка `lookup` возвращает для них
    # запись салона с ИНН и телефоном, и обе накладные проходят проверку.
    contract.unloadings = [
        {"address": "Уфа, первый адрес выгрузки", "name": "Салон 1"},
        {"address": "Уфа, второй адрес выгрузки", "name": "Салон 2"},
    ]
    return contract


def _two_vehicles_for_two_salons():
    """Две машины, каждой назначен свой салон (колонка «Выгрузка»)."""
    return [
        dict(VEHICLES[0], unloading_index=1),
        {"vin": "EC3DLUFD2TC018298", "brand_model": "JETOUR X70",
         "mass": "1800", "unloading_index": 2},
    ]


def test_unloading_blocks_visible_for_two_points(monkeypatch, qt_app, tmp_path):
    """Два места выгрузки — два блока полей сразу, без выпадающего списка."""
    window = _make_window(monkeypatch, qt_app, tmp_path, contract=_two_unloadings())
    try:
        assert len(window.unloading_rows) == 2
        assert window.unloading_rows[0]["box"].isVisibleTo(window)
        assert window.unloading_rows[1]["box"].isVisibleTo(window)
        assert window.btn_generate_all.isEnabled()
    finally:
        window.deleteLater()


def test_unloading_blocks_single_point(monkeypatch, qt_app, tmp_path):
    """Одно место выгрузки — один блок, «по всем» недоступно."""
    window = _make_window(monkeypatch, qt_app, tmp_path)
    try:
        assert len(window.unloading_rows) == 1
        assert not window.btn_generate_all.isEnabled()
    finally:
        window.deleteLater()


def test_each_block_has_its_own_salon(monkeypatch, qt_app, tmp_path):
    """У каждого блока свои реквизиты: второй салон не перетирает первый."""
    window = _make_window(monkeypatch, qt_app, tmp_path, contract=_two_unloadings())
    try:
        window.unloading_rows[1]["name"].setText('ООО "Алькор"')
        window.unloading_rows[1]["inn"].setText("5904200002")
        window.unloading_rows[1]["phone"].setText("+73422000000")

        payload = window.collect_extra()["unloading_points"]
        assert payload[0]["salon_name"] == 'ООО "Автосалон"'
        assert payload[1]["salon_name"] == 'ООО "Алькор"'
        assert payload[1]["salon_inn"] == "5904200002"
    finally:
        window.deleteLater()


def test_generate_all_writes_file_per_unloading(monkeypatch, qt_app, tmp_path, quiet):
    folder = tmp_path / "рейс"
    folder.mkdir()
    window = _make_window(
        monkeypatch, qt_app, tmp_path,
        contract=_two_unloadings(),
        vehicles=_two_vehicles_for_two_salons(), folder=str(folder),
    )
    try:
        window._on_generate_all()

        files = [item for item in quiet if item[0] == "files"]
        assert files, "итоговое окно не показано"
        paths = files[0][1]
        assert len(paths) == 2
        from ui.etrn_dialog import long_path

        assert all(os.path.exists(long_path(path)) for path in paths)
        remaining = [
            name for name in os.listdir(folder)
            if name.upper().startswith("ON_TRNACLGROT")
        ]
        assert len(remaining) == 2
    finally:
        window.deleteLater()


# ─────────────────────────────────────────────────────────────
# Салоны, добавленные вручную (в заявке одна выгрузка, а салонов два)
# ─────────────────────────────────────────────────────────────

def test_add_unloading_creates_second_point(monkeypatch, qt_app, tmp_path):
    from PyQt5.QtWidgets import QInputDialog

    monkeypatch.setattr(
        QInputDialog, "getText",
        staticmethod(lambda *args, **kwargs: ("Салон 2", True)),
    )
    window = _make_window(monkeypatch, qt_app, tmp_path)
    try:
        window.consignee_inn.setText("7701234560")
        window.consignee_phone.setText("+79001234567")

        window._on_add_unloading()

        assert len(window._all_unloadings()) == 2
        assert len(window.unloading_rows) == 2
        assert window.btn_generate_all.isEnabled()
        payload = window.collect_extra()["unloading_points"]
        assert payload[1]["salon_name"] == "Салон 2"
    finally:
        window.deleteLater()


def test_add_unloading_cancelled_keeps_one(monkeypatch, qt_app, tmp_path):
    from PyQt5.QtWidgets import QInputDialog

    monkeypatch.setattr(
        QInputDialog, "getText",
        staticmethod(lambda *args, **kwargs: ("", False)),
    )
    window = _make_window(monkeypatch, qt_app, tmp_path)
    try:
        window._on_add_unloading()

        assert len(window._all_unloadings()) == 1
        assert len(window.unloading_rows) == 1
        assert not window.btn_generate_all.isEnabled()
    finally:
        window.deleteLater()


def test_generate_all_with_manual_salon(monkeypatch, qt_app, tmp_path, quiet):
    """Одна выгрузка в заявке + салон, добавленный кнопкой → два файла."""
    from PyQt5.QtWidgets import QInputDialog

    folder = tmp_path / "рейс"
    folder.mkdir()
    monkeypatch.setattr(
        QInputDialog, "getText",
        staticmethod(lambda *args, **kwargs: ("Салон 2", True)),
    )
    window = _make_window(
        monkeypatch, qt_app, tmp_path, folder=str(folder),
        vehicles=_two_vehicles_for_two_salons(),
    )
    try:
        window.consignee_inn.setText("7701234560")
        window.consignee_phone.setText("+79001234567")
        window.consignee_kpp.setText("")
        window._on_add_unloading()
        # Оператор назначает второй машине добавленный салон: в таблице
        # «Груз» есть колонка «Выгрузка».
        from ui.etrn_dialog import CARGO_FIELD_COLUMNS

        second = window.cargo_table.cellWidget(
            1, CARGO_FIELD_COLUMNS["unloading"],
        )
        second.setCurrentIndex(second.findData(2))

        window._on_generate_all()

        files = [item for item in quiet if item[0] == "files"]
        assert files, "итоговое окно не показано"
        assert len(files[0][1]) == 2
    finally:
        window.deleteLater()


# ─────────────────────────────────────────────────────────────
# Автосверка с вкладкой «Перевозимые авто»
# ─────────────────────────────────────────────────────────────

def test_unloadings_come_from_vehicles(monkeypatch, qt_app, isolated_db, tmp_path):
    """
    Выгрузки берутся ещё и у машин: в таблице договора их может не быть.

    Оператор видит у машин «Выгрузка 1 — ТЕРРА АВТО» и «Выгрузка 2 —
    Алькор», а в точках договора одна выгрузка — окно должно собрать обе
    накладные (жалоба 07.12.2026).
    """
    from db.crud.addresses import save_address, set_address_details

    first = save_address("unloading", "Адрес 1", salon_name='ООО "ТЕРРА АВТО"',
                         salon_inn="5904205635")
    set_address_details(first, {"salon_phone": "+73422921309"})
    second = save_address("unloading", "Адрес 2", salon_name='ООО "Алькор"',
                          salon_inn="5904200002")
    set_address_details(second, {"salon_phone": "+73422000000"})

    contract = make_contract()
    contract.unloadings = []
    vehicles = [
        dict(VEHICLES[0], unloading_index=1, unloading_address_id=first),
        {"vin": "EC3DLUFD2TC018298", "brand_model": "JETOUR X70",
         "mass": "1800", "unloading_index": 2,
         "unloading_address_id": second},
    ]

    window = _make_window(
        monkeypatch, qt_app, tmp_path, contract=contract, vehicles=vehicles,
    )
    try:
        points = window._all_unloadings()
        assert len(points) == 2

        assert len(window.unloading_rows) == 2
        second = window.unloading_rows[1]
        assert second["name"].text() == 'ООО "Алькор"'
        assert second["inn"].text() == "5904200002"
        assert second["phone"].text() == "+73422000000"
    finally:
        window.deleteLater()


def test_unloadings_from_vehicles_do_not_duplicate(monkeypatch, qt_app,
                                                   isolated_db, tmp_path):
    """Точка, которая уже есть в заявке, второй раз не добавляется."""
    from db.crud.addresses import save_address

    first = save_address("unloading", "Адрес 1", salon_name='ООО "ТЕРРА АВТО"',
                         salon_inn="5904205635")
    contract = make_contract()
    contract.unloadings = [
        {"address": "Адрес 1", "address_id": first, "name": 'ООО "ТЕРРА АВТО"'},
    ]
    vehicles = [
        dict(VEHICLES[0], unloading_index=1, unloading_address_id=first),
    ]

    window = _make_window(
        monkeypatch, qt_app, tmp_path, contract=contract, vehicles=vehicles,
    )
    try:
        assert len(window._all_unloadings()) == 1
    finally:
        window.deleteLater()


# ─────────────────────────────────────────────────────────────
# Номер ЭТрН у каждой накладной свой
# ─────────────────────────────────────────────────────────────

def test_document_number_increment():
    """
    Номер растёт: 07122026-42 → 07122026-43, 07122026-44.

    На несколько салонов оформляются разные накладные — одинаковый номер
    в Контуре не примут.
    """
    from ui.etrn_dialog import EtrnDialog

    assert EtrnDialog.next_document_number("07122026-42", 0) == "07122026-42"
    assert EtrnDialog.next_document_number("07122026-42", 1) == "07122026-43"
    assert EtrnDialog.next_document_number("07122026-42", 2) == "07122026-44"
    assert EtrnDialog.next_document_number("42", 1) == "43"
    assert EtrnDialog.next_document_number("ТЛ-894", 1) == "ТЛ-895"
    assert EtrnDialog.next_document_number("ТЛ", 1) == "ТЛ/2"
    assert EtrnDialog.next_document_number("", 1) == ""


def test_generate_all_uses_distinct_numbers(monkeypatch, qt_app, tmp_path, quiet):
    """
    Файлы по салонам получают РАЗНЫЕ номера накладной.

    Номер берётся из поля «Номер ЭТрН» и увеличивается для каждого салона.
    """
    from xml.etree import ElementTree as ET

    folder = tmp_path / "рейс"
    folder.mkdir()
    window = _make_window(
        monkeypatch, qt_app, tmp_path,
        contract=_two_unloadings(),
        vehicles=_two_vehicles_for_two_salons(), folder=str(folder),
    )
    try:
        window.number_edit.setText("07122026-42")

        window._on_generate_all()

        files = [item for item in quiet if item[0] == "files"]
        assert files, "итоговое окно не показано"
        from ui.etrn_dialog import long_path

        numbers = []
        for path in files[0][1]:
            root = ET.parse(long_path(path)).getroot()
            info = root.find(".//СодИнфГО")
            numbers.append(info.get("НомерТрН"))
        assert sorted(numbers) == ["07122026-42", "07122026-43"]
        # Поле номера готово к следующей генерации.
        assert window.number_edit.text() == "07122026-44"
    finally:
        window.deleteLater()


# ─────────────────────────────────────────────────────────────
# Несколько салонов: «Сформировать XML» переспрашивает
# ─────────────────────────────────────────────────────────────

class _ChoiceBox:
    #: Заглушка модальных окон: `_confirm_participants` спрашивает про
    #: идентификаторы ЭДО — отвечаем «Да», чтобы тест шёл дальше.
    Yes = 0x4000
    No = 0x10000
    Question = 4
    question = staticmethod(lambda *args, **kwargs: 0x4000)

    """QMessageBox, у которого можно выбрать нажатую кнопку."""

    Information = 1
    Question = 2
    ActionRole = 3
    Cancel = 4

    choice_index = 0
    last_text = ""

    def __init__(self, parent=None):
        self.button_objects = []

    def setWindowTitle(self, title):
        pass

    def setIcon(self, icon):
        pass

    def setText(self, text):
        type(self).last_text = text

    def setInformativeText(self, text):
        pass

    def addButton(self, label, role=None):
        # Настоящий QMessageBox возвращает объект кнопки: код сравнивает
        # clickedButton() с ним по идентичности.
        button = object()
        self.button_objects.append(button)
        type(self).last_buttons = self.button_objects
        return button

    def exec_(self):
        return 0

    def clickedButton(self):
        buttons = getattr(type(self), "last_buttons", [])
        index = type(self).choice_index
        if 0 <= index < len(buttons):
            return buttons[index]
        return None


def test_generate_with_several_salons_offers_all(monkeypatch, qt_app, tmp_path, quiet):
    """
    «Сформировать XML» при нескольких салонах спрашивает, как формировать,
    и по выбору «Сформировать по всем» делает файл на каждый салон.
    """
    from ui import etrn_dialog as module

    folder = tmp_path / "рейс"
    folder.mkdir()
    window = _make_window(
        monkeypatch, qt_app, tmp_path,
        contract=_two_unloadings(),
        vehicles=_two_vehicles_for_two_salons(), folder=str(folder),
    )
    created = []
    monkeypatch.setattr(
        window, "_on_generate_all", lambda: created.append(True),
    )
    _ChoiceBox.choice_index = 0
    _ChoiceBox.last_text = ""
    monkeypatch.setattr(module, "QMessageBox", _ChoiceBox)
    try:
        window._on_generate()

        assert created, "должна запуститься генерация по всем салонам"
        assert "2" in _ChoiceBox.last_text
    finally:
        window.deleteLater()


def test_generate_with_several_salons_cancel(monkeypatch, qt_app, tmp_path, quiet):
    """Отказ в диалоге — файлы не формируются."""
    from ui import etrn_dialog as module

    window = _make_window(monkeypatch, qt_app, tmp_path, contract=_two_unloadings())
    created = []
    monkeypatch.setattr(window, "_on_generate_all", lambda: created.append(True))
    monkeypatch.setattr(window, "_generate_one", lambda *a, **k: created.append("one"))
    _ChoiceBox.choice_index = 2
    _ChoiceBox.last_text = ""
    monkeypatch.setattr(module, "QMessageBox", _ChoiceBox)
    try:
        window._on_generate()

        assert not created
    finally:
        window.deleteLater()


def test_file_summary_counts_cargo(monkeypatch, qt_app, tmp_path):
    """Сводка в окне «Файл готов»: салон, число машин и масса."""
    window = _make_window(monkeypatch, qt_app, tmp_path)
    try:
        window.consignee_name.setText('ООО "Ринг С"')
        summary = window._file_summary()

        assert "Ринг С" in summary
        assert "Машин:" in summary
    finally:
        window.deleteLater()


def test_generate_all_blocked_without_distribution(monkeypatch, qt_app, tmp_path,
                                                   quiet):
    """Без указания выгрузки у машин «по всем салонам» не формируется."""
    window = _make_window(
        monkeypatch, qt_app, tmp_path, contract=_two_unloadings(),
    )
    try:
        # Машины без выгрузки: по умолчанию в колонке «не указано».
        window._on_generate_all()

        assert quiet, "должно быть предупреждение о нераспределённом грузе"
    finally:
        window.deleteLater()


# ─────────────────────────────────────────────────────────────
# Погрузка: дата из «Плановых дат», время из окна
# ─────────────────────────────────────────────────────────────

def test_loading_date_prefilled_from_plan(monkeypatch, qt_app, tmp_path):
    """
    Пустая строка точки — дата берётся из плановой даты договора.

    Оператор заполняет «Плановые даты», а проверка ругалась на пустую
    дату подачи (жалоба 07.12.2026).
    """
    contract = make_contract()
    contract.contract = dict(
        contract.contract, loading_plan_date="2026-12-08",
    )
    contract.loadings = [{"address": "Склад", "date": "", "time_window": "09:00-12:00"}]

    window = _make_window(monkeypatch, qt_app, tmp_path, contract=contract)
    try:
        assert window.loading_date.text() == "2026-12-08"
        assert window.loading_time.text() == "09:00"
    finally:
        window.deleteLater()


def test_loading_timezone_has_no_none(monkeypatch, qt_app, tmp_path):
    """Часовой пояс без значения — пустое поле, а не слово «None»."""
    contract = make_contract()
    contract.loadings = [{"address": "Склад", "date": "08.12.2026"}]

    window = _make_window(monkeypatch, qt_app, tmp_path, contract=contract)
    try:
        assert window.loading_timezone.text() == ""
    finally:
        window.deleteLater()


def test_generate_all_by_pairs(monkeypatch, qt_app, tmp_path, quiet):
    """
    Две погрузки и два салона — четыре накладные, по паре на файл.

    Каждая машина попадает ровно в одну накладную.
    """
    from ui.etrn_dialog import CARGO_FIELD_COLUMNS, long_path
    import xml.etree.ElementTree as ET

    contract = make_contract()
    contract.loadings = [
        {"address": "Склад 1", "date": "08.12.2026"},
        {"address": "Склад 2", "date": "08.12.2026"},
    ]
    contract.unloadings = [
        {"address": "Уфа, салон 1", "name": "Салон 1"},
        {"address": "Уфа, салон 2", "name": "Салон 2"},
    ]
    vehicles = [
        {"vin": "VIN11", "brand_model": "Модель", "mass": "1800",
         "loading_index": 1, "unloading_index": 1},
        {"vin": "VIN12", "brand_model": "Модель", "mass": "1800",
         "loading_index": 1, "unloading_index": 2},
        {"vin": "VIN21", "brand_model": "Модель", "mass": "1800",
         "loading_index": 2, "unloading_index": 1},
        {"vin": "VIN22", "brand_model": "Модель", "mass": "1800",
         "loading_index": 2, "unloading_index": 2},
    ]
    folder = tmp_path / "рейс"
    folder.mkdir()
    window = _make_window(
        monkeypatch, qt_app, tmp_path, contract=contract, vehicles=vehicles,
        folder=str(folder),
    )
    try:
        window._on_generate_all()

        files = [item for item in quiet if item[0] == "files"]
        assert files, "итоговое окно не показано"
        paths = files[0][1]
        assert len(paths) == 4
        total = 0
        for path in paths:
            root = ET.parse(long_path(path)).getroot()
            total += len(root.findall(".//СвГруз/ОпГруз"))
        assert total == 4, "машина попала в две накладные или потерялась"
    finally:
        window.deleteLater()


# ─────────────────────────────────────────────────────────────
# Наглядное отображение мест погрузки
# ─────────────────────────────────────────────────────────────

def test_loading_address_without_prefix(monkeypatch, qt_app, tmp_path):
    """
    «Погрузка 2 — 197730, ...» → «197730, ...» в метке адреса.

    Префикс приходит из импорта заявок и дублировал заголовок поля
    (жалоба 08.12.2026).
    """
    from ui.etrn_dialog import _clean_point_address

    assert _clean_point_address(
        "Погрузка 2 — 197730, Город Санкт-Петербург, п Белоостров"
    ) == "197730, Город Санкт-Петербург, п Белоостров"
    assert _clean_point_address("Выгрузка 3 - Уфа, ул Ленина") == "Уфа, ул Ленина"
    assert _clean_point_address("") == "—"
    assert _clean_point_address("Москва, склад") == "Москва, склад"


def test_loading_city_label_is_short(monkeypatch, qt_app, tmp_path):
    """В выпадающем списке — короткая подпись с городом, а не весь адрес."""
    from ui.etrn_dialog import _short_city

    assert _short_city({"address": "197730, Город Санкт-Петербург, п Белоостров"}) == (
        "Санкт-Петербург"
    )
    assert _short_city({"address": ""}) == "адрес не указан"


def test_loading_block_shows_full_address(monkeypatch, qt_app, tmp_path):
    """Полный адрес выбранного места погрузки виден целиком."""
    contract = make_contract()
    long_address = ("Погрузка 1 — 197730, Город Санкт-Петербург, внутригородская "
                    "территория, поселок Белоостров, шоссе Новое, дом 15")
    contract.loadings = [{"address": long_address, "date": "08.12.2026"}]

    window = _make_window(monkeypatch, qt_app, tmp_path, contract=contract)
    try:
        label = window.loading_address_label.text()
        assert label.startswith("197730")
        assert "Погрузка 1" not in label
        assert "Новое" in label
    finally:
        window.deleteLater()


# ─────────────────────────────────────────────────────────────
# Импорт входящей ЭТрН
# ─────────────────────────────────────────────────────────────

def _incoming_title():
    """Разобранный титул: как будто пришёл от контрагента."""
    return {
        "id_file": "ON_TRNACLGROT_2BE_test",
        "number": "ГАК-777/1", "date": "02.11.2026",
        "order_number": "З-55", "order_date": "01.11.2026",
        "sender": {"name": "ООО Отправитель", "inn": "9709112631",
                   "kpp": "770801001", "phone": "+79011112233",
                   "address": "Москва, ул Погрузочная, 1"},
        "consignee": {"name": "АО Получатель", "inn": "7701234560"},
        "carrier": {"name": "ООО Перевозчик", "inn": "6320033101"},
        "customer": {"name": "ООО Заказчик", "inn": "7717156893",
                     "kpp": "771701001", "phone": "+79007654321"},
        "driver": {"fio": "Петров Пётр Петрович", "phone": "+79005556677",
                   "license_series": "6312", "license_number": "998877",
                   "license_date": "12.03.2021"},
        "vehicle": {"plate": "Х456УК99", "type": "Автовоз",
                    "capacity": "20", "volume": "120", "owner_type": "3",
                    "lease": {"number": "А-7", "date": "01.02.2026"}},
        "trailer": {"plate": "ЕВ777799", "type": "Полуприцеп",
                    "capacity": "21", "volume": "125", "owner_type": "1"},
        "cargo": [
            {"name": "JETOUR DASHING EC3DLUFD2TC018297", "mass": "1963",
             "places": "1"},
            {"name": "HAVAL JOLION XZGFE04A5TA501089", "mass": "1500",
             "places": "1"},
        ],
        "loading": {"address": "Погрузка 1 — Московская обл, склад 5",
                    "datetime": "02.11.2026 09:00"},
        "signer": {"fio": "Сидоров Сидор Сидорович",
                   "position": "Генеральный директор", "status": "1"},
        "is_expeditor": True,
    }


def test_incoming_button_exists_and_connected(monkeypatch, qt_app, tmp_path):
    """Кнопка импорта стоит рядом с номером ЭТрН и подключена."""
    window = _make_window(monkeypatch, qt_app, tmp_path)
    try:
        button = window.btn_incoming
        assert "XML контрагента" in button.text()
        assert button.receivers(button.clicked) >= 1
    finally:
        window.deleteLater()


def test_known_models_fill_from_catalog(monkeypatch, qt_app, tmp_path):
    """
    Модель из справочника заполняет массу и габариты в таблице.

    Сам поиск по CSV проверяется в `test_etrn_model_specs`; здесь —
    что окно берёт найденное значение и ставит его в строку.
    """
    from services.etrn.model_specs import normalize_model
    from ui.etrn_dialog import CARGO_FIELD_COLUMNS

    specs = {
        "s7": {"mass_kg": "2310", "length_m": "4.9",
               "width_m": "1.95", "height_m": "1.78"},
        "havaljolion": {"mass_kg": "1420", "length_m": "4.472",
                        "width_m": "1.874", "height_m": "1.581"},
    }
    vehicles = [
        {"vin": "LMGNC3S84T1002361", "brand_model": "S7 SX Premium"},
        {"vin": "XZGFE04A5TA501089", "brand_model": "HAVAL JOLION"},
    ]
    window = _make_window(
        monkeypatch, qt_app, tmp_path, vehicles=vehicles,
        spec_lookup=lambda kind, model: specs.get(normalize_model(model), {}),
    )
    try:
        table = window.cargo_table
        for row in range(table.rowCount()):
            mass = table.item(row, CARGO_FIELD_COLUMNS["mass"]).text()
            length = table.item(row, CARGO_FIELD_COLUMNS["length"]).text()
            assert mass, f"строка {row}: масса не заполнена"
            assert length, f"строка {row}: длина не заполнена"
    finally:
        window.deleteLater()


def test_apply_incoming_fills_document_and_cargo(monkeypatch, qt_app, tmp_path,
                                                 quiet):
    """Импорт заполняет номер, дату, транспорт и таблицу груза."""
    from ui.etrn_dialog import CARGO_FIELD_COLUMNS

    window = _make_window(monkeypatch, qt_app, tmp_path)
    try:
        window._apply_incoming(_incoming_title())

        assert window.number_edit.text() == "ГАК-777/1"
        assert window.date_edit.text() == "02.11.2026"
        assert window.vehicle_type.text() == "Автовоз"
        assert window.vehicle_capacity.text() == "20"
        assert window.owner_type.currentData() == "3"
        assert window.lease_number.text() == "А-7"
        assert window.cargo_table.rowCount() == 2
        assert window.cargo_table.item(
            0, CARGO_FIELD_COLUMNS["vin"],
        ).text() == "EC3DLUFD2TC018297"
        assert "JETOUR" in window.cargo_table.item(
            0, CARGO_FIELD_COLUMNS["brand_model"],
        ).text()
        assert "склад 5" in window.loading_address_label.text()
    finally:
        window.deleteLater()


def test_apply_incoming_keeps_own_customer(monkeypatch, qt_app, tmp_path,
                                           quiet):
    """Заказчик заполняется только если пусто: чужой документ не затирает наш."""
    window = _make_window(monkeypatch, qt_app, tmp_path)
    try:
        window.customer_name.setText("Наш заказчик")
        window._apply_incoming(_incoming_title())

        assert window.customer_name.text() == "Наш заказчик"
    finally:
        window.deleteLater()


def test_incoming_vehicle_vin_extraction(qt_app):
    """VIN вынимается из наименования груза, марка остаётся отдельно."""
    from ui.etrn_dialog import EtrnDialog

    vehicles = EtrnDialog._incoming_vehicles(_incoming_title())

    assert vehicles[0]["vin"] == "EC3DLUFD2TC018297"
    assert vehicles[0]["brand_model"] == "JETOUR DASHING"
    assert vehicles[0]["mass"] == "1963"


def test_incoming_dialog_shows_rows_and_applies(monkeypatch, qt_app):
    """Окно просмотра показывает данные и по кнопке вызывает перенос."""
    from ui.etrn_incoming_dialog import IncomingTitleDialog

    applied = []
    dialog = IncomingTitleDialog(None, _incoming_title(), applied.append)
    try:
        assert dialog.table.rowCount() > 10
        dialog.btn_apply.click()
        assert applied and applied[0]["number"] == "ГАК-777/1"
    finally:
        dialog.deleteLater()


def test_incoming_applied_writes_ledger(monkeypatch, qt_app, tmp_path, quiet):
    """После переноса файл попадает в журнал входящих."""
    from services.etrn import incoming as incoming_module

    saved = []
    monkeypatch.setattr(
        incoming_module, "save_incoming",
        lambda **kwargs: saved.append(kwargs) or 1,
    )
    window = _make_window(monkeypatch, qt_app, tmp_path)
    try:
        title = _incoming_title()
        window._incoming_applied(title, "C:/files/on.xml", "abc123", title)

        assert saved, "журнал не пополнен"
        assert saved[0]["sha256"] == "abc123"
        assert saved[0]["id_file"] == "ON_TRNACLGROT_2BE_test"
        assert saved[0]["file_name"] == "on.xml"
    finally:
        window.deleteLater()


def test_incoming_warns_about_duplicate(monkeypatch, qt_app, tmp_path, quiet):
    """
    Повторная загрузка и чужое имя файла видны в окне просмотра.

    Импорт не блокируется: исправленную накладную с тем же именем
    загружать нужно, а решение принимает оператор.
    """
    from ui import etrn_dialog as module
    from services.etrn import incoming as incoming_module

    window = _make_window(monkeypatch, qt_app, tmp_path)
    payload = b"xml"
    captured = {}

    class FakeDialog:
        def __init__(self, parent, title, on_apply, notes=None):
            captured["notes"] = list(notes or [])
            captured["title"] = title

        def exec_(self):
            return 0

    monkeypatch.setattr(module, "IncomingTitleDialog", FakeDialog)
    monkeypatch.setattr(
        module.QFileDialog, "getOpenFileName",
        staticmethod(lambda *args, **kwargs: (str(tmp_path / "чужое.xml"), "")),
    )
    monkeypatch.setattr(
        incoming_module, "parse_title",
        lambda payload: _incoming_title(),
    )
    monkeypatch.setattr(incoming_module, "sha256_of", lambda payload: "abc")
    monkeypatch.setattr(
        incoming_module, "find_incoming",
        lambda id_file, sha256: {"processed_at": "09.12.2026 10:00"},
    )
    monkeypatch.setattr(
        incoming_module, "file_name_matches", lambda id_file, name: False,
    )
    (tmp_path / "чужое.xml").write_bytes(payload)
    try:
        window._on_load_incoming()

        notes = " ".join(captured["notes"])
        assert "не совпадает с @ИдФайл" in notes
        assert "уже разбирали" in notes
    finally:
        window.deleteLater()


# ─────────────────────────────────────────────────────────────
# Размер окна и высота таблицы груза
# ─────────────────────────────────────────────────────────────

def test_window_is_wide(monkeypatch, qt_app, tmp_path):
    """Окно открывается шире прежнего 1280: колонки таблицы помещаются."""
    window = _make_window(monkeypatch, qt_app, tmp_path)
    try:
        assert window.width() >= 1200
    finally:
        window.deleteLater()


def test_cargo_table_height_matches_rows(monkeypatch, qt_app, tmp_path):
    """
    Высота таблицы — по числу машин: при 5 строках прокрутки нет.

    «Сколько машин — такая таблица»: внутренний скролл появляется только
    у очень длинных списков.
    """
    vehicles = [
        {"vin": f"VIN{i:014d}", "brand_model": "Модель"} for i in range(5)
    ]
    window = _make_window(monkeypatch, qt_app, tmp_path, vehicles=vehicles)
    try:
        table = window.cargo_table
        row_height = table.verticalHeader().defaultSectionSize()
        header_height = table.horizontalHeader().sizeHint().height()
        assert table.rowCount() == 5
        assert table.height() >= header_height + row_height * 5
        assert table.verticalScrollBar().maximum() == 0
    finally:
        window.deleteLater()


def test_cargo_table_stretches_columns(monkeypatch, qt_app, tmp_path):
    """Колонки тянутся по ширине: горизонтального скролла нет."""
    from PyQt5.QtWidgets import QHeaderView

    window = _make_window(monkeypatch, qt_app, tmp_path)
    try:
        mode = window.cargo_table.horizontalHeader().sectionResizeMode(0)
        assert mode == QHeaderView.Stretch
    finally:
        window.deleteLater()


# ─────────────────────────────────────────────────────────────
# ИНН салона: контрольная сумма и сверка с названием
# ─────────────────────────────────────────────────────────────

def _salon_row(window):
    """Блок грузополучателя (первый салон)."""
    return window.unloading_rows[0]


def test_bad_inn_warns_and_falls_back_to_name(monkeypatch, qt_app, tmp_path,
                                              quiet):
    """ИНН с неверной контрольной суммой: предупреждение, поиск по названию."""
    from services.etrn import salon_lookup

    called = []
    monkeypatch.setattr(
        salon_lookup, "find_salon",
        lambda *args, **kwargs: called.append(args) or None,
    )
    window = _make_window(monkeypatch, qt_app, tmp_path)
    try:
        row = _salon_row(window)
        row["name"].setText("ООО Салон")
        row["inn"].setText("7707083892")       # битая контрольная сумма
        monkeypatch.setattr(
            window, "_pick_salon_candidate", lambda *a, **k: None,
        )

        window._on_find_salon_inn()

        assert called, "по названию не искали"
        warnings = [args for args in quiet if args]
        assert any("контрольная сумма" in str(args) for args in warnings)
    finally:
        window.deleteLater()


def test_inn_points_to_other_company_asks_before_substitute(
        monkeypatch, qt_app, tmp_path, quiet):
    """
    ИНН принадлежит другой организации — сначала вопрос оператору.

    «Нет» означает: название в поле оставляем как есть, чужой ИНН не
    подставляем.
    """
    from infrastructure.api import dadata as dadata_module
    from ui import etrn_dialog as module

    class FakeDadata:
        """Клиент без ключа: find_party_by_inn отдаёт «чужую» организацию."""

        def __init__(self, *args, **kwargs):
            pass

        def find_party_by_inn(self, inn):
            return {"name": 'ООО "ЧУЖОЙ САЛОН"', "inn": inn, "kpp": "770701001"}

    # В CI ключа DaData нет — подменяем клиент целиком (конструктор тоже).
    monkeypatch.setattr(dadata_module, "DadataClient", FakeDadata)
    monkeypatch.setattr(
        module.QMessageBox, "question",
        staticmethod(lambda *args, **kwargs: module.QMessageBox.No),
    )
    window = _make_window(monkeypatch, qt_app, tmp_path)
    try:
        row = _salon_row(window)
        row["name"].setText("ООО Наш Салон")
        row["inn"].setText("7707083893")       # валидный ИНН

        window._on_find_salon_inn()

        assert row["name"].text() == "ООО Наш Салон"
    finally:
        window.deleteLater()


def test_inn_points_to_other_company_yes_substitutes(
        monkeypatch, qt_app, tmp_path, quiet):
    """Ответ «Да» — название и реквизиты заменяются данными найденной фирмы."""
    from infrastructure.api import dadata as dadata_module
    from ui import etrn_dialog as module

    class FakeDadata:
        """Клиент без ключа: find_party_by_inn отдаёт найденную организацию."""

        def __init__(self, *args, **kwargs):
            pass

        def find_party_by_inn(self, inn):
            return {"name": 'ООО "НАЙДЕННЫЙ САЛОН"', "inn": "7707083893",
                    "kpp": "770701001"}

    # В CI ключа DaData нет — подменяем клиент целиком (конструктор тоже).
    monkeypatch.setattr(dadata_module, "DadataClient", FakeDadata)
    monkeypatch.setattr(
        module.QMessageBox, "question",
        staticmethod(lambda *args, **kwargs: module.QMessageBox.Yes),
    )
    window = _make_window(monkeypatch, qt_app, tmp_path)
    try:
        row = _salon_row(window)
        row["name"].setText("ООО Наш Салон")
        row["inn"].setText("7707083893")

        window._on_find_salon_inn()

        assert row["name"].text() == 'ООО "НАЙДЕННЫЙ САЛОН"'
        assert row["kpp"].text() == "770701001"
    finally:
        window.deleteLater()


# ─────────────────────────────────────────────────────────────
# Импорт накладной JCS: несколько VIN в позиции, ISO-даты, аренда
# ─────────────────────────────────────────────────────────────

def test_incoming_vehicles_split_multiple_vins():
    """
    Четыре VIN в одном наименовании → четыре машины, масса делится.

    Так оформлены накладные JCS: «LMGMU1G89T1331711 M8MC LMGMU1G88T1331764 …».
    Одна строка на четыре машины ломала импорт (дефект 11.12.2026).
    """
    from ui.etrn_dialog import EtrnDialog

    title = {"cargo": [{
        "name": ("LMGMU1G89T1331711 M8MC LMGMU1G88T1331764 M8MC "
                 "LMGJU3G82T1066452 GS8IIFL LMGJU3G83T1066945 GS8IIFL"),
        "mass": "10000", "length": "5", "width": "2", "height": "2",
    }]}

    vehicles = EtrnDialog._incoming_vehicles(title)

    assert len(vehicles) == 4
    assert [v["vin"] for v in vehicles] == [
        "LMGMU1G89T1331711", "LMGMU1G88T1331764",
        "LMGJU3G82T1066452", "LMGJU3G83T1066945",
    ]
    assert sum(int(v["mass"]) for v in vehicles) == 10000
    assert all(v["brand_model"] for v in vehicles)


def test_single_vin_keeps_brand_before_it():
    """Обычный формат (марка + VIN в конце) не сломался."""
    from ui.etrn_dialog import EtrnDialog

    title = {"cargo": [{"name": "JETOUR DASHING EC3DLUFD2TC018297",
                        "mass": "1963"}]}

    vehicles = EtrnDialog._incoming_vehicles(title)

    assert len(vehicles) == 1
    assert vehicles[0]["vin"] == "EC3DLUFD2TC018297"
    assert vehicles[0]["brand_model"] == "JETOUR DASHING"
    assert vehicles[0]["mass"] == "1963"


def test_split_datetime_from_iso_string():
    """«02.11.2026T12:00:00+03:00» → дата, время, часовой пояс."""
    from ui.etrn_dialog import EtrnDialog

    parsed = EtrnDialog._split_datetime("02.11.2026T12:00:00+03:00")

    assert parsed == {"date": "02.11.2026", "time": "12:00",
                      "timezone": "+03:00"}
    assert EtrnDialog._split_datetime("")["date"] == ""


def test_apply_incoming_handles_jcs_fields(monkeypatch, qt_app, tmp_path,
                                           quiet):
    """Импорт JCS: дата без «T…», ИНН арендодателя и время убытия."""
    window = _make_window(monkeypatch, qt_app, tmp_path)
    try:
        title = _incoming_title()
        title["loading"] = {
            "address": "", "datetime": "02.11.2026T12:00:00+03:00",
            "arrive": "02.11.2026T10:00:00+03:00",
        }
        title["vehicle"]["owner_type"] = "3"
        title["vehicle"]["lease"] = {"number": "ЖВ-403",
                                     "date": "01.11.2026",
                                     "inn": "616610295207"}
        window._apply_incoming(title)

        assert window.loading_date.text() == "02.11.2026"
        assert window.loading_time.text() == "10:00"
        assert window.loading_depart_time.text() == "12:00"
        assert window.loading_timezone.text() == "+03:00"
        assert window.lease_inn.text() == "616610295207"
    finally:
        window.deleteLater()


def test_watchers_label_for_jetour(monkeypatch, qt_app, tmp_path):
    """Jetour/Votour в грузе — метка показывает трёх наблюдателей."""
    window = _make_window(monkeypatch, qt_app, tmp_path)
    try:
        label = window.watchers_label.text()
        assert "Наблюдатели" in label
        assert "9717156897" not in label      # в метке названия, не ИНН
        assert "ВОТУР РУС" in label
    finally:
        window.deleteLater()


def test_watchers_label_empty_for_other_brand(monkeypatch, qt_app, tmp_path):
    """Другие марки — наблюдателей нет, метка пустая."""
    vehicles = [{"vin": "KNADE21B1R0123456", "brand_model": "KIA RIO",
                 "mass": "1500"}]
    window = _make_window(monkeypatch, qt_app, tmp_path, vehicles=vehicles)
    try:
        assert window.watchers_label.text() == ""
    finally:
        window.deleteLater()


def test_watchers_label_for_soueast(monkeypatch, qt_app, tmp_path):
    """Soueast — та же группа, что Jetour: метка наблюдателей появляется."""
    vehicles = [{"vin": "EC37CUSA1TC201571", "brand_model": "SOUEAST S07",
                 "mass": "1681"}]
    window = _make_window(monkeypatch, qt_app, tmp_path, vehicles=vehicles)
    try:
        assert "Наблюдатели" in window.watchers_label.text()
    finally:
        window.deleteLater()


# ─────────────────────────────────────────────────────────────
# Выбор заказчика из справочника
# ─────────────────────────────────────────────────────────────

def _customer_records():
    """Заказчики для списка: JCS, наша организация и ИП."""
    return [
        {"id": 14, "full_name": 'ООО "ДЖЕЙСИСИТИЭС ИНТЕРНЕЙШНЛ ЛОГИСТИКС РУС"',
         "short_name": 'ООО "JCS"', "inn": "9717156897",
         "kpp": "771701001", "phone": "+79652882220",
         "legal_address": "129226, г. Москва, ул. Вильгельма Пика, д 16"},
        {"id": 2, "full_name": 'ООО "ТЕХНОЛОГИСТИКА"', "inn": "9709112631",
         "kpp": "770801001", "phone": "+79018300309"},
        {"id": 5, "full_name": "ИП Хейгетян", "inn": "616610295207",
         "phone": "+79005556677"},
    ]


def test_customer_combo_selects_default_jcs(monkeypatch, qt_app, tmp_path):
    """Список заказчиков: по умолчанию выбран JCS, а не наша организация."""
    from ui import etrn_dialog as module

    monkeypatch.setattr(
        "db.crud.organizations.get_all_organizations",
        lambda **kwargs: _customer_records(),
    )
    window = _make_window(monkeypatch, qt_app, tmp_path)
    try:
        assert window.customer_combo.count() == 4      # «вручную» + 3 записи
        assert window.customer_inn.text() == "9717156897"
        assert window.customer_phone.text() == "+79652882220"
        assert window._customer_record["id"] == 14
    finally:
        window.deleteLater()


def test_customer_combo_switches_requisites(monkeypatch, qt_app, tmp_path):
    """Выбор другой записи переносит её реквизиты в поля."""
    from ui import etrn_dialog as module

    monkeypatch.setattr(
        "db.crud.organizations.get_all_organizations",
        lambda **kwargs: _customer_records(),
    )
    window = _make_window(monkeypatch, qt_app, tmp_path)
    try:
        position = next(
            index for index in range(window.customer_combo.count())
            if window.customer_combo.itemData(index) == 5
        )
        window.customer_combo.setCurrentIndex(position)  # ИП Хейгетян
        assert window.customer_inn.text() == "616610295207"
        assert window._customer_record["id"] == 5
    finally:
        window.deleteLater()


def test_customer_manual_entry_is_sent_as_text(monkeypatch, qt_app, tmp_path):
    """Ручной ввод: запись справочника не выбрана, поля идут в extra."""
    from ui.etrn_dialog import CARGO_FIELD_COLUMNS  # noqa: F401 — структура окна

    window = _make_window(monkeypatch, qt_app, tmp_path)
    try:
        window.customer_combo.setCurrentIndex(0)      # «ввести вручную»
        window.customer_name.setText("ООО Ручной заказчик")
        window.customer_inn.setText("9709112631")

        extra = window.collect_extra()

        assert extra["customer_name"] == "ООО Ручной заказчик"
        assert extra["customer_inn"] == "9709112631"
        assert extra["customer_record"] is None
    finally:
        window.deleteLater()


# ─────────────────────────────────────────────────────────────
# Характеризация перед PLAN-A (15.12.2026, S1.1)
#
# Эти тесты фиксируют поведение участков, которые до шага S1.1 почти не
# покрывались (по замеру UI-прогона 0.1: `_on_edit_profile` — 6 %,
# `_on_open_model_specs` — 14 %, `_refresh_cargo_from_specs` — 10 %,
# `_point_geo` — 33 %) и которые первыми затрагивает разбиение окна
# (S1.2–S1.5). Поведение не меняется — только закрепляется тестом.
# ─────────────────────────────────────────────────────────────

def test_edit_profile_saves_and_applies_new_organization(dialog, monkeypatch):
    """Диалог реквизитов вернул профиль → он сохранён, выбран и применён."""
    from ui import etrn_dialog as module

    new_profile = {
        "full_name": 'ООО "Новая логистика"',
        "inn": "7705555558",
        "kpp": "770501001",
        "phone": "+79001234567",
        "director_name": "Новиков Николай Николаевич",
        "director_position": "Генеральный директор",
        "organization_inn": "7705555558",
    }
    saved = []

    class FakeProfileDialog:
        def __init__(self, profile, organizations, parent=None):
            self.profile = profile
            self.organizations = organizations
            self.parent = parent

        def exec_(self):
            return 1

        def get_profile(self):
            return dict(new_profile)

    monkeypatch.setattr(module, "OrganizationProfileDialog", FakeProfileDialog)
    monkeypatch.setattr(
        module, "save_profile",
        lambda data: saved.append(dict(data)) or True,
    )

    dialog._on_edit_profile()

    assert saved and saved[0]["inn"] == "7705555558"
    assert dialog.profile["inn"] == "7705555558"
    assert dialog.org_combo.currentData() == "7705555558"
    assert dialog.signer_fio.text() == "Новиков Николай Николаевич"
    assert dialog.signer_position.text() == "Генеральный директор"
    assert dialog.org_phone.text() == "+79001234567"


def test_open_model_specs_refreshes_empty_cargo_fields(monkeypatch, qt_app,
                                                       tmp_path):
    """После закрытия справочника моделей пустые габариты подставляются."""
    from ui import etrn_dialog as module
    import ui.model_specs_dialog as specs_module

    # Окно создаётся с пустым справочником: таблица груза без габаритов.
    window = _dialog_with_specs(monkeypatch, qt_app, tmp_path, {})
    opened = []

    class FakeSpecsDialog:
        def __init__(self, parent=None):
            opened.append(True)

        def exec_(self):
            return 0

    monkeypatch.setattr(specs_module, "ModelSpecsDialog", FakeSpecsDialog)
    monkeypatch.setattr(module, "get_spec", lambda kind, model: dict(GS8_SPEC))
    try:
        window._on_open_model_specs()

        assert opened == [True]
        assert window.cargo_table.item(0, 3).text() == "4.73"
        assert window.cargo_table.item(0, 4).text() == "1.91"
        assert window.cargo_table.item(0, 5).text() == "1.77"
        assert window.cargo_table.item(0, 6).text() == "16.0"
    finally:
        window.deleteLater()


def test_apply_incoming_fills_order_customer_and_trailer(
        monkeypatch, qt_app, tmp_path, quiet):
    """
    Импорт заполняет заявку, заказчика (если пусто) и прицеп с арендой.

    КПП заказчика в окне нет (он берётся из записи справочника или
    договора), поэтому импорт с КПП в накладной не должен падать — раньше
    здесь был AttributeError на несуществующем поле `customer_kpp`
    (найдено характеризацией S1.1, исправлено).
    """
    window = _make_window(monkeypatch, qt_app, tmp_path)
    try:
        title = _incoming_title()
        title["trailer"] = {
            "plate": "ЕВ777799", "type": "Полуприцеп", "capacity": "21",
            "volume": "125", "owner_type": "3",
            "lease": {"number": "Т-9", "date": "02.02.2026",
                      "inn": "7705555558"},
        }
        title["loading"] = {
            "address": "Московская обл, склад 5",
            "datetime": "02.11.2026T09:00:00+03:00",
            "arrive": "02.11.2026T10:00:00+03:00",
        }
        # Поля заявки и заказчика из договора очищаем: импорт заполняет их,
        # только когда в форме пусто.
        window.order_number.setText("")
        window.order_date.setText("")
        window.customer_name.setText("")
        window.customer_inn.setText("")
        window.customer_phone.setText("")
        window.loading_timezone.setText("")
        window.trailer_lease_number.setText("")

        window._apply_incoming(title)

        assert window.order_number.text() == "З-55"
        assert window.order_date.text() == "01.11.2026"
        assert window.customer_name.text() == "ООО Заказчик"
        assert window.customer_inn.text() == "7717156893"
        assert window.customer_phone.text() == "+79007654321"
        assert window.trailer_owner_type.currentData() == "3"
        assert window.trailer_lease_number.text() == "Т-9"
        assert window.trailer_lease_date.text() == "02.02.2026"
        assert window.trailer_lease_inn.text() == "7705555558"
        assert window.loading_timezone.text() == "+03:00"
    finally:
        window.deleteLater()


def test_point_geo_uses_dadata_when_directory_has_no_street(dialog, monkeypatch):
    """Город и улица для поиска салона: справочник → DaData → пусто."""
    from infrastructure.api import dadata as dadata_module

    monkeypatch.setattr("db.crud.addresses.get_addresses", lambda *a, **k: [])
    point = {"point": {"address": "Ижевск, Молодежная"}}

    class FakeDadata:
        def suggest_addresses(self, address, count=1):
            return [{"city": "Ижевск", "street": "ул Молодежная"}]

    monkeypatch.setattr(dadata_module, "DadataClient", FakeDadata)
    assert dialog._point_geo(point) == ("Ижевск", "ул Молодежная")

    class BrokenDadata:
        def __init__(self):
            raise RuntimeError("DaData недоступен")

    monkeypatch.setattr(dadata_module, "DadataClient", BrokenDadata)
    assert dialog._point_geo(point) == ("", "")


def test_generate_refuses_to_overwrite_when_operator_declines(
        dialog, quiet, monkeypatch):
    """Повторная генерация в тот же путь: отказ оператора — файл не тронут."""
    from ui import etrn_dialog as module
    from services.etrn import generation as generation_module

    # GUID в имени файла случайный, поэтому для проверки ветки «файл уже
    # есть» имя фиксируем: иначе второй вызов создаёт другой файл.
    monkeypatch.setattr(
        generation_module, "file_name_for", lambda id_file: "same_name.xml",
    )
    dialog.vehicle_capacity.setText("18")
    dialog.vehicle_volume.setText("99")
    dialog.trailer_capacity.setText("18")
    dialog.trailer_volume.setText("99")

    # show_ready=True обязателен: проверка «файл уже есть» работает только
    # в обычном режиме генерации (при show_ready=False она пропускается).
    first = dialog._generate_one()
    assert first and os.path.isfile(module.long_path(first))
    with open(module.long_path(first), "rb") as handle:
        before = handle.read()

    monkeypatch.setattr(
        module.QMessageBox, "question",
        staticmethod(lambda *a, **k: module.QMessageBox.No),
    )
    second = dialog._generate_one()

    assert second is None
    assert dialog.last_path == first
    with open(module.long_path(first), "rb") as handle:
        assert handle.read() == before


# ─────────────────────────────────────────────────────────────
# S1.4: диалоги живут в пакете ui/etrn (старые пути — алиасы)
# ─────────────────────────────────────────────────────────────

def test_dialogs_live_in_etrn_package():
    """Окна профиля и входящей — в ui/etrn; старые импорты ведут к тем же классам."""
    from ui.etrn.incoming_dialog import IncomingTitleDialog as NewIncoming
    from ui.etrn.profile_dialog import OrganizationProfileDialog as NewProfile
    from ui.etrn_dialog import OrganizationProfileDialog as OldProfile
    from ui.etrn_incoming_dialog import IncomingTitleDialog as OldIncoming

    assert OldProfile is NewProfile
    assert OldIncoming is NewIncoming
    assert NewProfile.__module__ == "ui.etrn.profile_dialog"
    assert NewIncoming.__module__ == "ui.etrn.incoming_dialog"
