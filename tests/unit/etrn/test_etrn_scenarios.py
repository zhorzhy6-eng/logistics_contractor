# -*- coding: utf-8 -*-
"""
Матрица сценариев Т1: формат должен собираться в любых сочетаниях данных.

Зачем: дефекты формата (обязательный атрибут, недостающий вложенный
элемент) всплывали по одному у оператора. Аудит `tools/etrn_audit.py`
находит их сразу, этот тест не даёт им вернуться.

Проверяется подмножество матрицы (96 сочетаний из 768): полный прогон
живёт в инструменте, здесь — чтобы каждый обычный прогон тестов ловил
регресс формата.
"""

import importlib.util
import os

import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))
)))


def _load_audit():
    """Загружает tools/etrn_audit.py как модуль (он не входит в пакет)."""
    path = os.path.join(PROJECT_ROOT, "tools", "etrn_audit.py")
    assert os.path.exists(path), "инструмент аудита не найден"
    spec = importlib.util.spec_from_file_location("etrn_audit", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_scenario_matrix_builds_valid_files():
    """Сценарии без ожидаемых ошибок дают файл, проходящий XSD."""
    audit = _load_audit()

    problems, total = audit.audit_build(count_limit=96)

    assert total >= 96
    assert problems == {}, f"дефекты формата: {list(problems)[:3]}"


def test_scenario_with_trailer_uses_trailer_block():
    """Сценарий с прицепом содержит узел Прицеп, без прицепа — нет."""
    audit = _load_audit()
    from xml.etree import ElementTree as ET

    from core.etrn import build_xml

    with_trailer = audit._scenario({
        "kind": "ooo", "address": "structure", "phone": True, "email": False,
        "trailer": True, "carrier_ip": False, "owner_type": "1",
        "mass": True, "plate": "А123ВС77",
    })
    without = audit._scenario({
        "kind": "ooo", "address": "structure", "phone": True, "email": False,
        "trailer": False, "carrier_ip": False, "owner_type": "1",
        "mass": True, "plate": "А123ВС77",
    })

    assert ET.fromstring(build_xml(with_trailer)).find(".//Прицеп") is not None
    assert ET.fromstring(build_xml(without)).find(".//Прицеп") is None


def test_lease_scenario_has_lease_block():
    """Владение по аренде требует блока основания аренды."""
    audit = _load_audit()
    from xml.etree import ElementTree as ET

    from core.etrn import build_xml, validate

    data = audit._scenario({
        "kind": "ooo", "address": "structure", "phone": True, "email": False,
        "trailer": False, "carrier_ip": False, "owner_type": "3",
        "mass": True, "plate": "А123ВС77",
    })

    assert validate(data) == []
    root = ET.fromstring(build_xml(data))
    assert root.find(".//ОснАрЛиз") is not None


@pytest.mark.parametrize("depart_expected", [True])
def test_depart_defaults_to_loading_time(depart_expected):
    """
    Без времени убытия атрибут `ФДатВрУбыт` не пропадает.

    Схема требует его всегда: «attribute is required but missing» —
    реальный дефект, найденный аудитом 07.12.2026.
    """
    audit = _load_audit()
    from xml.etree import ElementTree as ET

    from core.etrn import build_xml

    data = audit._scenario({
        "kind": "ooo", "address": "structure", "phone": True, "email": False,
        "trailer": False, "carrier_ip": False, "owner_type": "1",
        "mass": True, "plate": "А123ВС77",
    })
    data["loading"].pop("depart", None)

    loading = ET.fromstring(build_xml(data)).find(".//СвПогруз")

    assert depart_expected
    assert loading.get("ФДатВрУбыт")


def test_basis_identity_falls_back_to_customer_inn():
    """
    `ИдРекСост` внутри `ДогУслПер` пишется даже без ИНН в основании.

    Схема: «Missing child element ИдРекСост» — второй дефект аудита.
    """
    audit = _load_audit()
    from xml.etree import ElementTree as ET

    from core.etrn import build_xml

    data = audit._scenario({
        "kind": "ooo", "address": "structure", "phone": True, "email": False,
        "trailer": False, "carrier_ip": False, "owner_type": "1",
        "mass": True, "plate": "А123ВС77",
    })
    data["customer"]["basis"].pop("sender_inn", None)
    data["customer"]["basis"].pop("customer_inn", None)

    deal = ET.fromstring(build_xml(data)).find(".//ДогУслПер")

    assert deal is not None
    assert deal.find("ИдРекСост/ИННЮЛ") is not None
