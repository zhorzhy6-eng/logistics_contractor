#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты сборки титула грузоотправителя (Т1) формата ЭТрН 5.01.

Главная проверка — файл проходит валидацию по XSD формата (схема лежит в
``data/etrn/xsd``). Она ловит и порядок элементов, и справочники, и длины
полей, поэтому остальные тесты проверяют не «правильный XML вообще», а
конкретные решения: кодировку, имя файла, обязательные блоки, ИП вместо
ООО, адрес строкой вместо структуры, отсутствие прицепа.

Данные синтетические, реальных ПДн нет. Сеть и Qt не используются.
"""

import re
import uuid
from datetime import datetime

import pytest

from core.etrn.format import EtrnDataError
from core.etrn.t1 import (
    build_title,
    build_xml,
    file_name_for,
    make_id_file,
    validate,
)
from core.etrn.validation import XSD_DIR, validate_bytes
from xml.etree import ElementTree as ET

#: Фиксированный момент — чтобы КНД/даты в файле были предсказуемы.
MOMENT = datetime(2026, 11, 30, 22, 3, 10)


def sample() -> dict:
    """Полный набор данных заявки (как в образце Контура, но вымышленный)."""
    return {
        "document": {
            "number": "9528/2",
            "date": "30.11.2026",
            "order_number": "893",
            "order_date": "28.11.2026",
            "created_at": "2026-11-30T22:03:10",
        },
        "sender": {
            "name": 'ООО "Тест-Логистик"',
            "inn": "7701234560",
            "kpp": "770101001",
            "entity_type": "ООО",
            "phone": "+79001234567",
            "is_expeditor": True,
            "address": {
                "postal_code": "105064", "region_code": "77",
                "city": "Москва", "street": "ул Земляной Вал", "house": "9",
            },
        },
        "customer": {
            "name": 'ООО "Клиент"',
            "inn": "9717156897",
            "kpp": "771701001",
            "phone": "+79007654321",
            "address": {
                "postal_code": "129226", "region_code": "77",
                "city": "Москва", "street": "ул Вильгельма Пика", "house": "16",
            },
            "basis": {
                "number": "893", "date": "28.11.2026",
                "extra": "к договору №ТЭ0909/01 от 09.09.2026",
                "sender_inn": "7701234560", "customer_inn": "9717156897",
            },
        },
        "consignee": {
            "name": 'ООО "Автосалон"',
            "inn": "0276971419",
            "kpp": "027601001",
            "phone": "+79018300309",
            "address": {
                "postal_code": "450027", "region_code": "02",
                "city": "Уфа", "street": "ул Сельская Богородская", "house": "65",
            },
        },
        "carrier": {
            "name": 'ООО "Перевозчик"',
            "inn": "6320033101",
            "kpp": "632001001",
            "phone": "+79372044463",
            "address": {
                "postal_code": "445032", "region_code": "63",
                "city": "Тольятти", "street": "ул Революционная", "house": "18",
            },
        },
        "driver": {
            "fio": "Иванов Иван Иванович",
            "phone": "+79001112233",
            "license_series": "1234",
            "license_number": "567890",
            "license_date": "01.01.2020",
        },
        "vehicle": {
            "plate": "А123ВС77", "brand": "VOLVO FH460",
            "type": "Седельный тягач", "capacity": "18", "volume": "99",
        },
        "trailer": {
            "plate": "АВ123477", "brand": "JUYUN LYZ9220TCL",
            "type": "Специальный полуприцеп", "capacity": "18", "volume": "99",
        },
        "cargo": {
            "items": [
                {
                    "name": "JETOUR DASHING EC3DLUFD2TC018297",
                    "places": 1, "mass": 3000,
                },
            ],
        },
        "loading": {
            "datetime": "29.11.2026 10:00",
            "arrive": "29.11.2026 10:00",
            "depart": "29.11.2026 15:00",
            "timezone": "+03:00",
            "address": {
                "postal_code": "141870", "region_code": "50", "area": "Дмитров",
                "settlement": "с. Белый Раст", "house": "влд. 112",
                "block": "стр. 1",
            },
        },
        "signer": {
            "fio": "Ахмедов Тимур Артурович",
            "position": "ГЕНЕРАЛЬНЫЙ ДИРЕКТОР",
        },
    }


def parse(payload: bytes) -> ET.Element:
    return ET.fromstring(payload)


# ─────────────────────────────────────────────────────────────
# Главное: файл проходит схему
# ─────────────────────────────────────────────────────────────

def test_xsd_file_is_present():
    """Схема Т1 лежит в проекте — иначе проверка файла невозможна."""
    from core.etrn.t1 import XSD_FILENAME

    path = XSD_DIR / XSD_FILENAME
    assert path.is_file(), f"нет схемы: {path}"


def test_full_file_passes_xsd_validation():
    payload = build_xml(sample(), moment=MOMENT, version_program="Тест 1.0")

    errors = validate_bytes(payload)

    assert errors == [], "файл не прошёл схему:\n" + "\n".join(errors)


def test_file_is_windows_1251():
    payload = build_xml(sample(), moment=MOMENT)

    assert payload.startswith(b'<?xml version="1.0" encoding="windows-1251"?>')
    # Всё содержимое декодируется именно этой кодировкой (UTF-8 бы упал).
    assert "СвГО" in payload.decode("windows-1251")


def test_file_is_deterministic_with_fixed_moment():
    first = build_xml(sample(), moment=MOMENT, id_file="ID-1")
    second = build_xml(sample(), moment=MOMENT, id_file="ID-1")

    assert first == second


# ─────────────────────────────────────────────────────────────
# Имя файла и ИдФайл
# ─────────────────────────────────────────────────────────────

def test_id_file_follows_order_rule():
    guid = "11111111-2222-3333-4444-555555555540"
    id_file = make_id_file(
        sender_id="2BM-7701234560-770101001-202601010000000000001",
        carrier_id="2BE0123456789abcdef0123456789abcde",
        consignee_id="2BM-0276971419-027601001-202601010000000000002",
        moment=MOMENT,
        guid=guid,
    )

    parts = id_file.split("_")
    # R_T, A (перевозчик), E (грузополучатель), O (грузоотправитель),
    # W (признак доп. получателей), дата, GUID. Префикс сам содержит
    # подчёркивание, поэтому частей восемь.
    assert len(parts) == 8
    assert parts[0] + "_" + parts[1] == "ON_TRNACLGROT"
    assert parts[2].startswith("2BE")          # перевозчик
    assert parts[3].startswith("2BM")          # грузополучатель
    assert parts[4].startswith("2BM")          # грузоотправитель
    assert parts[5] == "0"
    assert parts[6] == "20261130"
    assert parts[7] == guid


def test_id_file_marks_additional_recipients():
    id_file = make_id_file(
        sender_id="A", carrier_id="B", consignee_id="C",
        has_additional=True, moment=MOMENT, guid=str(uuid.uuid4()),
    )
    assert id_file.split("_")[5] == "1"


def test_id_file_parts_fit_46_chars():
    """Приказ ограничивает каждый идентификатор 46 символами."""
    long_id = "2BM-" + "9" * 80
    id_file = make_id_file(
        sender_id=long_id, carrier_id=long_id, consignee_id=long_id,
        moment=MOMENT,
    )
    for part in id_file.split("_")[2:5]:
        assert len(part) <= 46


def test_missing_participant_ids_get_placeholder():
    """Нет идентификатора — заглушка по форме с оператором Контура.

    Отправляем из Контура, поэтому и заглушка контурная: идентификатор
    Тензора в имени файла давал «Доступ запрещён» (дефект 11.12.2026).
    """
    id_file = make_id_file(sender_id="", carrier_id="", consignee_id="", moment=MOMENT)
    for part in id_file.split("_")[2:5]:
        assert part.startswith("2BM")
        assert len(part) > 3


def test_file_name_matches_id_file():
    """Schematron в схеме требует: имя файла = @ИдФайл."""
    payload = build_xml(sample(), moment=MOMENT)
    root = parse(payload)

    assert file_name_for(root.get("ИдФайл")) == root.get("ИдФайл") + ".xml"


# ─────────────────────────────────────────────────────────────
# Состав титула
# ─────────────────────────────────────────────────────────────

def test_required_blocks_present():
    root = parse(build_xml(sample(), moment=MOMENT))
    info = root.find("Документ/СодИнфГО")

    for tag in ("СвГО", "СвГП", "СвГруз", "УказГО", "СвПер",
                "СвВодит", "СвТС", "СвПогруз"):
        assert info.find(tag) is not None, f"нет обязательного блока {tag}"
    assert root.find("Документ/Подписант") is not None


def test_document_attributes():
    root = parse(build_xml(sample(), moment=MOMENT))
    document = root.find("Документ")

    assert document.get("КНД") == "1110339"
    assert document.get("ПоФактХЖ") == "Транспортная накладная, информация грузоотправителя"
    assert document.get("ДатИнфГО") == "30.11.2026"
    assert document.get("ВрИнфГО") == "22:03:10"

    info = document.find("СодИнфГО")
    assert info.get("НомерТрН") == "9528/2"
    assert info.get("НомЗак") == "893"


def test_expeditor_flag():
    data = sample()
    root = parse(build_xml(data, moment=MOMENT))
    assert root.find("Документ/СодИнфГО/СвГО").get("ГОЭксп") == "1"

    data["sender"]["is_expeditor"] = False
    root = parse(build_xml(data, moment=MOMENT))
    assert root.find("Документ/СодИнфГО/СвГО").get("ГОЭксп") == "0"


def test_ip_sender_uses_svip():
    data = sample()
    data["sender"].update({
        "name": "ИП Петров Пётр Петрович", "inn": "770123456005",
        "kpp": "", "ogrn": "304500116000016", "entity_type": "ИП",
    })
    root = parse(build_xml(data, moment=MOMENT))

    ip = root.find("Документ/СодИнфГО/СвГО/РекИдентГО/ИдСв/СвИП")
    assert ip is not None
    assert ip.get("ИННФЛ") == "770123456005"
    assert ip.get("ОГРНИП") == "304500116000016"
    assert ip.find("ФИО").get("Фамилия") == "Петров"


def test_carrier_block_has_no_requisites_wrapper():
    """У перевозчика ИдСв лежит прямо в СвПер — так требует схема."""
    root = parse(build_xml(sample(), moment=MOMENT))
    carrier = root.find("Документ/СодИнфГО/СвПер")

    assert carrier.find("ИдСв") is not None
    assert carrier.find("РекИдентПер") is None


def test_cargo_items_become_separate_operations():
    data = sample()
    data["cargo"]["items"] = [
        {"name": "Авто A VIN1", "places": 1, "mass": 2500},
        {"name": "Авто B VIN2", "places": 1, "mass": 1800},
    ]
    root = parse(build_xml(data, moment=MOMENT))
    operations = root.findall("Документ/СодИнфГО/СвГруз/ОпГруз")

    assert len(operations) == 2
    assert operations[0].get("НаимГруз") == "Авто A VIN1"
    assert operations[0].find("ПлМасГруз").get("МасБрутЗнач") == "2500.00"


def test_cargo_defaults_filled():
    root = parse(build_xml(sample(), moment=MOMENT))
    operation = root.find("Документ/СодИнфГО/СвГруз/ОпГруз")

    assert operation.get("СостГруз") == "новый"
    assert operation.get("СпУпак") == "без упаковки"
    assert operation.get("ВидТар") == "00"
    assert operation.find("Марк").text == "Отсутствует"


def test_loading_totals_calculated_from_cargo():
    """Масса и места на погрузке считаются по позициям, если не заданы."""
    root = parse(build_xml(sample(), moment=MOMENT))
    loading = root.find("Документ/СодИнфГО/СвПогруз")

    assert loading.get("МасБрутОтгр") == "3000.00"
    assert loading.get("КолМестПрием") == "1"
    assert loading.get("МетОпрМасс") == "03"


def test_loading_address_uses_user_address_tags():
    """В ФАдресПогр схема ждёт АдресРФ, а не АдрРФ."""
    root = parse(build_xml(sample(), moment=MOMENT))
    address = root.find("Документ/СодИнфГО/СвПогруз/ФАдресПогр")

    assert address.find("АдресРФ") is not None
    assert address.find("АдресРФ").get("НаселПункт") == "с. Белый Раст"


def test_no_trailer_block_when_absent():
    data = sample()
    data.pop("trailer")
    errors = validate(data)
    assert errors == []

    root = parse(build_xml(data, moment=MOMENT))
    assert root.find("Документ/СодИнфГО/СвТС/Прицеп") is None


def test_plain_address_falls_back_to_text():
    """Адрес строкой (без структуры) — АдрИнф, а не пустой АдрРФ."""
    data = sample()
    data["consignee"]["address"] = {"text": "450027, Уфа, ул Сельская, 65"}
    root = parse(build_xml(data, moment=MOMENT))

    address = root.find(
        "Документ/СодИнфГО/СвГП/РекИдентГП/Адрес"
    )
    assert address.find("АдрИнф") is not None
    assert address.find("АдрРФ") is None
    # Адрес доставки всё равно заполнен текстом.
    assert root.find(
        "Документ/СодИнфГО/СвГП/АдресДостГр/АдресИнф"
    ).get("АдрТекст")


def test_empty_customer_address_is_not_emitted():
    """Заказчик без адреса: элемента Адрес нет (пустой АдрИнф схема не берёт)."""
    data = sample()
    data["customer"].pop("address", None)

    payload = build_xml(data, moment=MOMENT)

    assert validate_bytes(payload) == []
    root = parse(payload)
    assert root.find("Документ/СодИнфГО/СвЗак/РекИдентЗак/Адрес") is None


def test_cargo_mass_problem_names_model():
    """В сообщении о массе — модель позиции, а не только номер строки."""
    data = sample()
    data["cargo"]["items"][0]["mass"] = ""

    problems = validate(data)

    assert any(
        "не заполнена масса брутто" in problem and "JETOUR" in problem
        for problem in problems
    )


def test_plate_with_spaces_is_normalized():
    """«Н 658 РВ 790» — 12 символов, схема принимает не больше 9."""
    data = sample()
    data["vehicle"]["plate"] = "Н 658 РВ 790"

    payload = build_xml(data, moment=MOMENT)

    assert validate_bytes(payload) == []
    truck = parse(payload).find("Документ/СодИнфГО/СвТС/ТС")
    assert truck.get("РегНомер") == "Н658РВ790"


def test_trailer_plate_with_spaces_is_normalized():
    data = sample()
    data["trailer"]["plate"] = "ЕР 3166 50"

    payload = build_xml(data, moment=MOMENT)

    assert validate_bytes(payload) == []
    wagon = parse(payload).find("Документ/СодИнфГО/СвТС/Прицеп")
    assert wagon.get("РегНомер") == "ЕР316650"


def test_too_long_plate_is_reported():
    """Номер, который не влезает в 9 символов, ловится до сборки."""
    data = sample()
    data["vehicle"]["plate"] = "А123ВС771234"

    problems = validate(data)

    assert any("длиннее 9 символов" in problem for problem in problems)


def test_customer_email_without_phone_is_reported():
    """
    Почта без телефона — схема падает: «ЭлПочта» идёт только после «Тлф».

    Заказчик перевозки раньше не проверялся вовсе, поэтому такая заявка
    доходила до сборки и ломалась на валидации XSD (баг 06.12.2026).
    """
    data = sample()
    data["customer"]["phone"] = ""
    data["customer"]["email"] = "client@example.ru"

    problems = validate(data)

    assert any(
        "заказчик перевозки" in problem and "телефон" in problem
        for problem in problems
    )


def test_email_emitted_next_to_phone():
    data = sample()
    data["customer"]["email"] = "client@example.ru"

    payload = build_xml(data, moment=MOMENT)

    assert validate_bytes(payload) == []
    zak = parse(payload).find("Документ/СодИнфГО/СвЗак")
    assert zak.find(".//ЭлПочта") is not None


def test_cargo_dimensions():
    """Габариты и объём груза: Габар и @Объем в позиции."""
    data = sample()
    data["cargo"]["items"][0].update({
        "length": "4.5", "width": "1.9", "height": "1.6", "volume": "13.7",
    })

    payload = build_xml(data, moment=MOMENT)

    assert validate_bytes(payload) == []
    operation = parse(payload).find("Документ/СодИнфГО/СвГруз/ОпГруз")
    assert operation.get("Объем") == "13.70"
    dimensions = operation.find("Габар")
    assert dimensions is not None
    assert dimensions.get("ДлЗнач") == "4.50"
    assert dimensions.get("ШирЗнач") == "1.90"
    assert dimensions.get("ВысЗнач") == "1.60"


def test_partial_dimensions_are_skipped():
    """Один размер без остальных — блок Габар не пишется (там всё обязательно)."""
    data = sample()
    data["cargo"]["items"][0].update({"length": "4.5"})

    payload = build_xml(data, moment=MOMENT)

    assert validate_bytes(payload) == []
    assert parse(payload).find("Документ/СодИнфГО/СвГруз/ОпГруз/Габар") is None


def test_no_dimensions_no_block():
    root = parse(build_xml(sample(), moment=MOMENT))
    operation = root.find("Документ/СодИнфГО/СвГруз/ОпГруз")

    assert operation.find("Габар") is None
    assert operation.get("Объем") is None


def test_vehicle_lease_document():
    """Аренда ТС: тип владения 3 и документ-основание в титуле."""
    data = sample()
    data["vehicle"].update({
        "owner_type": "3",
        "lease": {
            "doc_name": "Договор аренды транспортного средства",
            "number": "25-02/28",
            "date": "28.02.2025",
            "inn": "7701234560",
        },
    })

    payload = build_xml(data, moment=MOMENT)

    assert validate_bytes(payload) == []
    truck = parse(payload).find("Документ/СодИнфГО/СвТС/ТС")
    assert truck.get("ТипВлад") == "3"
    lease = truck.find("ОснАрЛиз")
    assert lease is not None
    assert lease.get("НаимДок") == "Договор аренды транспортного средства"
    assert lease.get("НомерДок") == "25-02/28"
    assert lease.get("ДатаДок") == "28.02.2025"
    assert lease.find("ИдРекСост/ИННЮЛ").text == "7701234560"


def test_trailer_lease_document():
    """У прицепа свой документ-основание — он тоже попадает в файл."""
    data = sample()
    data["trailer"].update({
        "owner_type": "4",
        "lease": {"number": "ЛЗ-7", "date": "01.03.2025", "inn": "770999888741"},
    })

    root = parse(build_xml(data, moment=MOMENT))
    wagon = root.find("Документ/СодИнфГО/СвТС/Прицеп")

    assert wagon.get("ТипВлад") == "4"
    assert wagon.find("ОснАрЛиз").get("НомерДок") == "ЛЗ-7"
    assert wagon.find("ОснАрЛиз").get("НаимДок") == (
        "Договор аренды транспортного средства"
    )


def test_ownership_without_lease_has_no_document():
    """Собственность (1): блока ОснАрЛиз нет вовсе."""
    root = parse(build_xml(sample(), moment=MOMENT))
    truck = root.find("Документ/СодИнфГО/СвТС/ТС")

    assert truck.get("ТипВлад") == "1"
    assert truck.find("ОснАрЛиз") is None


def test_terminal_requisites_when_loading_on_terminal():
    data = sample()
    data["loading"]["terminal"] = {
        "name": 'ООО "ТЛЦ"', "inn": "7703543814", "kpp": "500701001",
        "phone": "+79650000000",
        "address": {"postal_code": "141870", "region_code": "50",
                    "settlement": "с. Белый Раст"},
    }
    payload = build_xml(data, moment=MOMENT)

    assert validate_bytes(payload) == []
    owner = parse(payload).find("Документ/СодИнфГО/СвПогруз/ВладИнфр")
    assert owner.get("СовпГОВ") == "2"
    unit = owner.find("РекВладИнф/ИдСв/СвЮЛУч")
    assert unit.get("ИННЮЛ") == "7703543814"
    assert unit.get("КПП") == "500701001"


def test_terminal_without_inn_falls_back_to_shipper():
    """
    Наименование терминала без ИНН не делает его владельцем места погрузки:
    ``СвЮЛУч`` без ИНН схема не примет, а пустой блок ввёл бы в заблуждение.
    """
    data = sample()
    data["loading"]["terminal"] = {"name": "ТЛЦ Белый Раст"}

    payload = build_xml(data, moment=MOMENT)

    assert validate_bytes(payload) == []
    owner = parse(payload).find("Документ/СодИнфГО/СвПогруз/ВладИнфр")
    assert owner.get("СовпГОВ") == "1"
    assert owner.find("РекВладИнф") is None


def test_loader_is_driver_with_duties():
    """Погрузку выполняет водитель: основание полномочий обязательно."""
    root = parse(build_xml(sample(), moment=MOMENT))
    loader = root.find("Документ/СодИнфГО/СвПогруз/СвЛицПогрГр")

    assert loader.get("СовпГОП") == "1"
    worker = loader.find("РабЛицПогрГр")
    assert worker.get("Должность") == "водитель"
    assert worker.find("ОДолжОб") is not None
    assert worker.find("ФИО").get("Фамилия") == "Иванов"


def test_driver_and_vehicle_details():
    root = parse(build_xml(sample(), moment=MOMENT))
    driver = root.find("Документ/СодИнфГО/СвВодит")

    assert driver.get("НомВУ") == "567890"
    assert driver.get("СерВУ") == "1234"
    assert driver.get("ДатаВыдВУ") == "01.01.2020"
    assert driver.find("ФИО").get("Отчество") == "Иванович"

    truck = root.find("Документ/СодИнфГО/СвТС/ТС")
    assert truck.get("РегНомер") == "А123ВС77"
    assert truck.get("ТипВлад") == "1"
    params = truck.find("ПарТС")
    assert params.get("Грузопод") == "18"
    assert params.get("Вместим") == "99"


def test_signer_from_director():
    root = parse(build_xml(sample(), moment=MOMENT))
    signer = root.find("Документ/Подписант")

    assert signer.get("СтатПодп") == "1"
    assert signer.get("Должн") == "ГЕНЕРАЛЬНЫЙ ДИРЕКТОР"
    assert signer.find("ФИО").get("Фамилия") == "Ахмедов"


def test_additional_recipients():
    data = sample()
    data["additional_recipients"] = ["2BM-1111111117-111101001-202601010000000000001"]
    root = parse(build_xml(data, moment=MOMENT))

    assert len(root.findall("ИдПолИной")) == 1


# ─────────────────────────────────────────────────────────────
# Проверки данных
# ─────────────────────────────────────────────────────────────

def test_validate_reports_missing_phone():
    data = sample()
    data["sender"]["phone"] = ""

    problems = validate(data)

    assert any("грузоотправитель" in p and "телефон" in p for p in problems)


def test_validate_reports_missing_vehicle_capacity():
    data = sample()
    data["vehicle"]["capacity"] = ""

    problems = validate(data)

    assert any("грузоподъёмность" in p for p in problems)


def test_validate_reports_empty_cargo():
    data = sample()
    data["cargo"]["items"] = []

    problems = validate(data)

    assert any("груз" in p and "позиции" in p for p in problems)


def test_build_raises_with_all_problems():
    data = sample()
    data["sender"]["phone"] = ""
    data["document"]["number"] = ""

    with pytest.raises(EtrnDataError) as exc:
        build_xml(data, moment=MOMENT)

    text = str(exc.value)
    assert "телефон" in text and "номер транспортной накладной" in text


def test_validate_accepts_text_address():
    """Адрес строкой считается заполненным: старые записи справочника."""
    data = sample()
    data["carrier"]["address"] = {"text": "г Тольятти, ул Революционная, 18"}

    assert validate(data) == []


def test_empty_document_number_is_reported():
    data = sample()
    data["document"]["number"] = "  "

    assert any("номер транспортной накладной" in p for p in validate(data))


def test_lease_requires_document_number_and_date():
    """
    Аренда без номера и даты документа-основания — ошибка до сборки.

    Правило Schematron внутри схемы требует НомерДок и ДатаДок, если
    указано владение 3/4/5; наш XSD-валидатор его не исполняет, поэтому
    проверка повторена в validate.
    """
    data = sample()
    data["vehicle"]["owner_type"] = "3"
    data["vehicle"]["lease"] = {"doc_name": "Договор аренды"}

    problems = validate(data)

    assert any("номер документа-основания" in problem for problem in problems)
    assert any("дата документа-основания" in problem for problem in problems)


def test_owner_in_property_has_no_lease_problems():
    """Собственность не требует документа-основания."""
    data = sample()
    data["vehicle"]["owner_type"] = "1"
    data["vehicle"].pop("lease", None)

    problems = validate(data)

    assert not any("документа-основания" in problem for problem in problems)


def test_lease_requires_owner_inn():
    """
    ОснАрЛиз требует ИдРекСост — без ИНН владельца файл не пройдёт XSD.

    Найдено 11.12.2026 на импорте накладной JCS: аренда заполнена,
    а ИНН арендодателя не переносился.
    """
    data = sample()
    data["vehicle"]["owner_type"] = "3"
    data["vehicle"]["lease"] = {
        "doc_name": "Договор аренды", "number": "7", "date": "01.02.2026",
    }

    problems = validate(data)

    assert any("ИНН владельца" in problem for problem in problems)


def test_lease_with_owner_inn_is_valid():
    data = sample()
    data["vehicle"]["owner_type"] = "3"
    data["vehicle"]["lease"] = {
        "doc_name": "Договор аренды", "number": "7",
        "date": "01.02.2026", "inn": "7707083893",
    }

    problems = validate(data)

    assert not any("документа-основания" in problem for problem in problems)


def test_make_id_file_uses_given_participants():
    """ИдФайл собирается из переданных идентификаторов участников."""
    from core.etrn import make_id_file

    id_file = make_id_file(
        sender_id="2BM-9709112631-770901001-202407250455393944168",
        carrier_id="2BM-616610295207-20250214124831515881300000000",
        consignee_id="2BM-7708607959-2012052808352428302630000000000",
        moment=MOMENT,
    )

    assert id_file.startswith(
        "ON_TRNACLGROT_2BM-616610295207-20250214124831515881300000000"
        "_2BM-7708607959-2012052808352428302630000000000"
        "_2BM-9709112631-770901001-202407250455393944168_0_"
    )
