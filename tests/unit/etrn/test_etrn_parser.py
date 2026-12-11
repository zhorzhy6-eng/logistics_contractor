# -*- coding: utf-8 -*-
"""
Парсер входящей ЭТрН: разбор Т1 в данные программы.

Тесты проверяют три вещи:

1. Реальный файл Контура (эталонный комплект в ``ЭТРН/_unpacked``)
   разбирается: номер, стороны с ИНН, перевозчик, водитель, ТС, груз.
2. Round-trip: наш сгенерированный файл читается обратно теми же
   значениями (номер, ИНН сторон, водитель, VIN груза).
3. Чужой файл (Т2) и битый XML дают понятную ошибку, а не падение
   или «пустую накладную».
"""

import glob
import importlib.util
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[3]

from core.etrn.parser import (  # noqa: E402
    IncomingTitleError,
    incoming_summary,
    parse_title,
)


def _helpers():
    """sample()/build_xml() из соседнего теста: tests не пакет."""
    path = Path(__file__).with_name("test_etrn_t1.py")
    spec = importlib.util.spec_from_file_location("etrn_t1_helpers", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _reference_files():
    """Эталонные файлы Контура: только титулы грузоотправителя."""
    pattern = str(PROJECT_ROOT / "ЭТРН" / "_unpacked" / "**" / "1*.xml")
    return sorted(glob.glob(pattern, recursive=True))


@pytest.fixture(scope="module")
def helpers():
    return _helpers()


# ─────────────────────────────────────────────────────────────
# Эталон Контура
# ─────────────────────────────────────────────────────────────

def test_parses_reference_title():
    """Титул грузоотправителя из эталонного комплекта читается."""
    files = _reference_files()
    title_file = next(
        (path for path in files
         if "ON_TRNACLGROT" in Path(path).name.upper()),
        None,
    )
    if title_file is None:
        pytest.skip("в проекте нет эталонных титулов Контура")

    title = parse_title(Path(title_file).read_bytes())

    assert title["number"], "номер накладной не разобран"
    assert title["date"], "дата накладной не разобрана"
    assert title["sender"]["inn"], "ИНН грузоотправителя не разобран"
    assert title["carrier"]["inn"], "ИНН перевозчика не разобран"
    assert title["consignee"]["inn"], "ИНН грузополучателя не разобран"
    assert title["driver"]["fio"], "ФИО водителя не разобрано"
    assert title["vehicle"]["plate"], "госномер тягача не разобран"
    assert title["cargo"], "позиции груза не разобраны"
    # В эталонах Контура адрес погрузки — `АдресИнф/@АдрТекст`.
    assert title["loading"]["address"], "адрес погрузки не разобран"


def test_summary_is_short_line():
    """Сводка — одна строка с номером и числом машин."""
    files = _reference_files()
    title_file = next(
        (path for path in files
         if "ON_TRNACLGROT" in Path(path).name.upper()),
        None,
    )
    if title_file is None:
        pytest.skip("в проекте нет эталонных титулов Контура")

    summary = incoming_summary(parse_title(Path(title_file).read_bytes()))

    assert "№" in summary and "машин" in summary
    assert "\n" not in summary


# ─────────────────────────────────────────────────────────────
# Round-trip на нашем файле
# ─────────────────────────────────────────────────────────────

def test_round_trip_of_generated_file(helpers):
    """Наш файл читается обратно теми же значениями."""
    payload = helpers.build_xml(helpers.sample(), moment=helpers.MOMENT)

    title = parse_title(payload)

    assert title["order_number"] is not None
    assert title["sender"]["inn"] == "7701234560"
    assert title["carrier"]["inn"] == "6320033101"
    assert title["consignee"]["inn"] == "0276971419"
    assert title["driver"]["fio"].startswith("Иванов")
    assert title["driver"]["license_number"] == "567890"
    assert title["vehicle"]["plate"] == "А123ВС77"
    assert "EC3DLUFD2TC018297" in title["cargo"][0]["name"]
    assert title["loading"]["address"], "адрес погрузки не разобран"


def test_round_trip_multiple_cargo(helpers):
    """Несколько позиций груза разбираются все, по порядку (проверяем модель)."""
    data = helpers.sample()
    first = dict(data["cargo"]["items"][0])
    second = dict(first, name="Второй автомобиль")
    data["cargo"]["items"] = [first, second]

    title = parse_title(helpers.build_xml(data, moment=helpers.MOMENT))

    assert len(title["cargo"]) == 2
    assert title["cargo"][1]["name"] == "Второй автомобиль"


# ─────────────────────────────────────────────────────────────
# Ошибки: чужой титул и битый файл
# ─────────────────────────────────────────────────────────────

def test_rejects_other_title(helpers):
    """Титул перевозчика (Т2) — не наша накладная, понятная ошибка."""
    payload = helpers.build_xml(helpers.sample(), moment=helpers.MOMENT)
    foreign = payload.replace(
        b"ON_TRNACLGROT_", b"ON_TRNACLPPRIN_", 1,
    )

    with pytest.raises(IncomingTitleError) as error:
        parse_title(foreign)

    assert "не титул грузоотправителя" in str(error.value)


def test_rejects_broken_xml():
    """Мусор вместо XML — ошибка разбора, не исключение парсера."""
    with pytest.raises(IncomingTitleError):
        parse_title(b"not an xml at all")


def test_rejects_file_not_passing_schema(helpers):
    """Титул есть, но обязательный атрибут схемы пропал — ошибка про схему."""
    payload = helpers.build_xml(helpers.sample(), moment=helpers.MOMENT)
    # XML остаётся синтаксически валидным: убираем обязательный атрибут КНД.
    broken = payload.replace(' КНД="1110339"'.encode("windows-1251"), b"", 1)

    with pytest.raises(IncomingTitleError) as error:
        parse_title(broken)

    assert "схем" in str(error.value)


# ─────────────────────────────────────────────────────────────
# Накладные JCS: несколько VIN в позиции, масса в ПлМасГруз
# ─────────────────────────────────────────────────────────────

def _jcs_title_file():
    """Реальный файл JCS из папки проекта (если папка на месте)."""
    pattern = str(PROJECT_ROOT / "ЭТРН" / "_unpacked" / "16 от 26.11.2026"
                  / "1. ON_TRNACLGROT.xml")
    from pathlib import Path

    path = Path(pattern)
    return path if path.is_file() else None


def test_jcs_loading_cargo_mass_and_lease_inn():
    """
    В накладных JCS масса — в `ПлМасГруз`, ИНН владельца ТС — в `ИдРекСост`.

    Без этого импорт давал машину без массы, и файл не формировался
    (дефект 11.12.2026).
    """
    path = _jcs_title_file()
    if path is None:
        pytest.skip("нет накладной JCS в папке проекта")

    title = parse_title(path.read_bytes())

    assert title["cargo"], "позиции груза не разобраны"
    assert title["cargo"][0]["mass"] == "10000", "масса не взята из ПлМасГруз"
    assert title["cargo"][0]["length"] == "5", "длина не взята из Габар@ДлЗнач"
    assert title["vehicle"]["lease"]["inn"] == "616610295207"


def test_jcs_loading_has_no_address_but_has_datetime():
    """Адрес в JCS задан кодом ГАР — парсер не выдумывает текст, но время читает."""
    path = _jcs_title_file()
    if path is None:
        pytest.skip("нет накладной JCS в папке проекта")

    title = parse_title(path.read_bytes())

    assert title["loading"]["address"] == ""
    assert "T" in title["loading"]["datetime"]
