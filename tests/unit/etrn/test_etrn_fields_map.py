# -*- coding: utf-8 -*-
"""
Карта обязательных полей Т1: построение, проверка файла и связь с данными.

Инструмент `tools/etrn_fields_map.py` разбирает XSD и отвечает на вопрос
«какие обязательные поля есть у Т1 и что из них не заполнено в файле».
Тесты фиксируют три вещи:

1. Карта строится и покрывает все разделы, которые программа заполняет.
2. Готовый файл проходит проверку по карте без пробелов.
3. Проверка действительно замечает пропуск обязательного поля (иначе
   «зелёный» результат ничего не значит).
"""

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.etrn.field_map import OUR_DATA_SOURCES  # noqa: E402
from core.etrn.t1 import XSD_FILENAME  # noqa: E402
from tools.etrn_fields_map import (  # noqa: E402
    SchemaMap,
    check_files,
    render_report,
)


def _t1_helpers():
    """Помощники сборки из соседнего теста: tests не пакет, грузим по пути."""
    import importlib.util

    path = Path(__file__).with_name("test_etrn_t1.py")
    spec = importlib.util.spec_from_file_location("etrn_t1_helpers", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

FIELD_MAP_DOC = PROJECT_ROOT / "docs" / "ETRN_FIELD_MAP.md"


@pytest.fixture(scope="module")
def schema_map() -> SchemaMap:
    return SchemaMap()


@pytest.fixture(scope="module")
def map_data(schema_map: SchemaMap) -> dict:
    return schema_map.map()


def test_map_built_from_current_schema(map_data):
    """Карта строится из актуальной схемы и содержит все разделы Т1."""
    assert map_data["schema"] == XSD_FILENAME
    paths = {item["path"] for item in map_data["paths"]}
    assert len(paths) > 300, f"путей мало: {len(paths)}"

    for section in OUR_DATA_SOURCES:
        # Раздел присутствует в карте, если есть хотя бы один путь через него
        # либо он сам обязателен (Документ/СодИнфГО — через атрибуты).
        assert any(f"/{section}/" in f"{path}/" for path in paths), (
            f"раздел {section} не найден в карте XSD"
        )


def test_map_has_key_required_attributes(map_data):
    """Ключевые обязательные атрибуты попали в карту."""
    paths = {item["path"] for item in map_data["paths"]}
    required = {
        "Файл@ИдФайл",
        "Файл@ВерсФорм",
        "Файл/Документ@КНД",
        "Файл/Документ@ДатИнфГО",
        "Файл/Документ/СодИнфГО@СодОпер",
        "Файл/Документ/СодИнфГО/СвГО/РекИдентГО/ИдСв/СвЮЛУч@ИННЮЛ",
        "Файл/Документ/СодИнфГО/СвПер/ИдСв/СвЮЛУч@ИННЮЛ",
        "Файл/Документ/СодИнфГО/СвГП/РекИдентГП/ИдСв/СвЮЛУч@ИННЮЛ",
        "Файл/Документ/СодИнфГО/СвТС/ТС@РегНомер",
        "Файл/Документ/СодИнфГО/СвТС/ТС@ТипВлад",
        "Файл/Документ/Подписант/ФИО@Фамилия",
        "Файл/Документ/Подписант/ФИО@Имя",
    }
    missing = required - paths
    assert not missing, f"в карте нет путей: {sorted(missing)}"


def test_generated_file_has_no_gaps(schema_map, tmp_path):
    """Наш готовый файл не имеет ни одного незаполненного обязательного поля."""
    helpers = _t1_helpers()
    path = tmp_path / "ON_TRNACLGROT_TEST.xml"
    path.write_bytes(
        helpers.build_xml(helpers.sample(), moment=helpers.MOMENT,
                          version_program="Тест 1.0")
    )

    result = check_files(schema_map, [str(path)])

    assert result["checked"] == 1
    assert result["bad"] == 0, result["problems"]
    assert result["examples"] == []


def test_check_notices_missing_required_attribute(schema_map, tmp_path):
    """Проверка замечает пропавший обязательный атрибут — иначе она бесполезна."""
    helpers = _t1_helpers()
    payload = helpers.build_xml(helpers.sample(), moment=helpers.MOMENT)
    knd_attribute = ' КНД="1110339"'.encode("windows-1251")
    payload = payload.replace(knd_attribute, b"", 1)
    path = tmp_path / "ON_TRNACLGROT_NO_KND.xml"
    path.write_bytes(payload)

    result = check_files(schema_map, [str(path)])

    assert result["bad"] == 1
    assert any("@КНД" in message for message in result["problems"])


def test_check_notices_missing_required_element(schema_map, tmp_path):
    """Пропавший обязательный элемент (грузополучатель) тоже замечается."""
    import xml.etree.ElementTree as ET

    helpers = _t1_helpers()
    payload = helpers.build_xml(helpers.sample(), moment=helpers.MOMENT)
    document = ET.fromstring(payload)
    cargo = document.find(".//СвГП")
    assert cargo is not None
    document.find(".//СодИнфГО").remove(cargo)
    broken = ET.tostring(document, encoding="windows-1251",
                         xml_declaration=True)
    path = tmp_path / "ON_TRNACLGROT_NO_GP.xml"
    path.write_bytes(broken)

    result = check_files(schema_map, [str(path)])

    assert result["bad"] == 1
    assert any("СвГП" in message for message in result["problems"])


def test_docs_map_is_up_to_date(schema_map):
    """
    `docs/ETRN_FIELD_MAP.md` соответствует схеме.

    Если схема обновилась, карту нужно перегенерировать:
    `python tools/etrn_fields_map.py report`.
    """
    expected = render_report(schema_map)
    actual = FIELD_MAP_DOC.read_text(encoding="utf-8")

    assert actual == expected, (
        "docs/ETRN_FIELD_MAP.md устарел: перегенерируйте "
        "`python tools/etrn_fields_map.py report`"
    )
