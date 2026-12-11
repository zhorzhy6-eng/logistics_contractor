# -*- coding: utf-8 -*-
"""
Наблюдатели Jetour/Votour в накладной.

Требование оператора (11.12.2026): по автомобилям марок Jetour и Votour
в каждую ЭТрН добавляются три наблюдателя — копия файла направляется:

1. ООО «ДЖЕЙСИСИТИЭС ИНТЕРНЕЙШНЛ ЛОГИСТИКС РУС» (ИНН 9717156897);
2. ООО «ВОТУР МОТОР РУС» (ИНН 9705235030);
3. ООО «ВОТУР РУС» (ИНН 9705256551).

В формате Т1 это элементы ``Файл/ИдПолИной``: идентификатор участника
ЭДО (``2BM-ИНН-КПП-…``), а не просто ИНН.
"""

import importlib.util
from pathlib import Path

import pytest

from core.etrn import validate_bytes
from core.etrn.format import WATCHER_MARKS, WATCHER_PARTIES, watchers_for_cargo


def _helpers():
    """sample()/build_xml() из соседнего теста: tests не пакет."""
    path = Path(__file__).with_name("test_etrn_t1.py")
    spec = importlib.util.spec_from_file_location("etrn_t1_helpers", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def helpers():
    return _helpers()


def _ids(payload):
    import xml.etree.ElementTree as ET

    return [(node.text or "") for node in ET.fromstring(payload).findall("ИдПолИной")]


def test_three_watchers_are_defined():
    """Список наблюдателей — три организации с ИНН и идентификатором ЭДО."""
    assert len(WATCHER_PARTIES) == 3
    inns = [party[1] for party in WATCHER_PARTIES]
    assert inns == ["9717156897", "9705235030", "9705256551"]
    assert all(party[3].startswith("2BM-") for party in WATCHER_PARTIES)
    assert set(WATCHER_MARKS) == {"JETOUR", "VOTOUR", "SOUEAST"}


def test_jetour_title_has_three_watchers(helpers):
    """Накладная с Jetour: три ИдПолИной и валидный файл."""
    payload = helpers.build_xml(helpers.sample(), moment=helpers.MOMENT)

    identifiers = _ids(payload)

    assert identifiers == [party[3] for party in WATCHER_PARTIES]
    assert validate_bytes(payload) == []


def test_votour_title_has_three_watchers(helpers):
    """Накладная с Votour: те же три наблюдателя."""
    data = helpers.sample()
    data["cargo"]["items"] = [
        {"name": "VOTOUR V5 EFEDB21B5T4102993", "places": 1, "mass": 1588},
    ]

    payload = helpers.build_xml(data, moment=helpers.MOMENT)

    assert len(_ids(payload)) == 3
    assert validate_bytes(payload) == []


def test_other_brand_has_no_watchers(helpers):
    """Накладная без Jetour/Votour — наблюдателей нет."""
    data = helpers.sample()
    data["cargo"]["items"] = [
        {"name": "KIA RIO KNADE21B1R0123456", "places": 1, "mass": 1500},
    ]

    payload = helpers.build_xml(data, moment=helpers.MOMENT)

    assert _ids(payload) == []
    assert validate_bytes(payload) == []


def test_watchers_for_cargo_ignores_case():
    """Марка распознаётся в любом регистре, в том числе в середине строки."""
    assert watchers_for_cargo([{"name": "jetour dashing EC3DLUFD2TC018297"}])
    assert watchers_for_cargo([{"name": "VOTOUR V5 EFEDB21B5T4102993"}])
    assert watchers_for_cargo([{"name": "HAVAL JOLION XZGFE04A5TA501089"}]) == ()


def test_watchers_can_be_overridden(helpers):
    """Список наблюдателей переопределяется явно (на случай ручной поставки)."""
    data = helpers.sample()
    data["watchers"] = ["TEST-WATCHER-1"]

    payload = helpers.build_xml(data, moment=helpers.MOMENT)

    assert _ids(payload) == ["TEST-WATCHER-1"]


def test_soueast_title_has_three_watchers(helpers):
    """
    Soueast — та же группа, что Jetour: наблюдатели добавляются.

    Требование оператора 11.12.2026: «это соуисты, те же джитуры».
    """
    data = helpers.sample()
    data["cargo"]["items"] = [
        {"name": "SOUEAST S07 EC37CUSA1TC201571", "places": 1, "mass": 1681},
    ]

    payload = helpers.build_xml(data, moment=helpers.MOMENT)

    assert len(_ids(payload)) == 3
    assert validate_bytes(payload) == []
