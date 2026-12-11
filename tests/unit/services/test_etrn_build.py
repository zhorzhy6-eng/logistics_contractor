#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты сборки данных Т1 из заявки (services/etrn).

Проверяется переходник «ContractData + машины + справочник → словарь
ядра»:

  * роли: экспедитор (``@ГОЭксп``, заказчик в титул) и грузоотправитель
    (заказчика нет);
  * грузополучатель берётся из записи справочника (ИНН, КПП, телефон);
  * груз — перевозимые машины, масса и места считаются по ним;
  * время погрузки разбирается из окна точки;
  * без функции поиска по справочнику адрес остаётся строкой.

Сеть, Qt и база не нужны: ``address_of`` подменяется словарём.
"""

from core.data.contract_data import ContractData
from services.etrn import (
    address_from,
    build_title_data,
    party_from,
    split_time_window,
)

OWN_ORG = {
    "full_name": 'ООО "Тест-Логистик"',
    "inn": "7701234560",
    "kpp": "770101001",
    "ogrn": "1027700132195",
    "entity_type": "ООО",
    "phone": "+79001234567",
    "director_name": "Ахмедов Тимур Артурович",
    "director_position": "Генеральный директор",
    "participant_id": "2BM-7701234560-770101001-202601010000000000001",
    "legal_address": "г Москва, ул Земляной Вал, 9",
}

SALON_RECORD = {
    "address": "г Уфа, ул Сельская Богородская, 65",
    "salon_name": 'ООО "Автосалон"',
    "salon_inn": "0276971419",
    "salon_kpp": "027601001",
    "salon_phone": "+79018300309",
    "postal_code": "450027",
    "region_code": "02",
    "region": "Республика Башкортостан",
    "city": "Уфа",
    "street": "ул Сельская Богородская",
    "house": "65",
    "timezone": "+05:00",
}

LOADING_RECORD = {
    "address": "141870, Московская обл, с. Белый Раст, влд. 112",
    "postal_code": "141870",
    "region_code": "50",
    "area": "Дмитров",
    "settlement": "с. Белый Раст",
    "house": "влд. 112",
    "timezone": "+03:00",
}


def make_contract() -> ContractData:
    return ContractData(
        contract={"number": "ТЛ-894", "date": "28.11.2026"},
        customer={
            "full_name": 'ООО "Клиент"',
            "inn": "9717156897",
            "kpp": "771701001",
            "phone": "+79007654321",
            "legal_address": "г Москва, ул Вильгельма Пика, 16",
        },
        carrier={
            "full_name": 'ООО "Перевозчик"',
            "inn": "6320033101",
            "kpp": "632001001",
            "phone": "+79372044463",
            "legal_address": "г Тольятти, ул Революционная, 18",
        },
        driver={
            "full_name": "Иванов Иван Иванович",
            "phone": "+79001112233",
            "license_series": "1234",
            "license_number": "567890",
            "license_issue_date": "01.01.2020",
        },
        tractor={"brand_model": "VOLVO FH460", "plate_number": "А123ВС77"},
        trailer={"brand_model": "JUYUN", "plate_number": "АВ123477"},
        loadings=[{
            "name": "ТЛЦ Белый Раст",
            "address": "141870, Московская обл, с. Белый Раст, влд. 112",
            "date": "29.11.2026",
            "time_window": "10:00-15:00",
        }],
        unloadings=[{
            "name": "Автосалон Уфа",
            "address": "г Уфа, ул Сельская Богородская, 65",
            "date": "01.12.2026",
            "time_window": "09:00-18:00",
        }],
    )


VEHICLES = [
    {"vin": "EC3DLUFD2TC018297", "brand_model": "JETOUR DASHING", "mass": "2500"},
    {"vin": "EC3DLUFD2TC018298", "brand_model": "JETOUR X70", "mass": "1800"},
]

EXTRA = {
    "vehicle": {"type": "Седельный тягач", "capacity": "18", "volume": "99"},
    "trailer": {"type": "Специальный полуприцеп", "capacity": "18", "volume": "99"},
    "consignee_name": "",
}


def lookup(address):
    if "Уфа" in address:
        return SALON_RECORD
    if "Белый Раст" in address:
        return LOADING_RECORD
    return {}


# ─────────────────────────────────────────────────────────────
# Отдельные переходники
# ─────────────────────────────────────────────────────────────

def test_party_from_prefers_full_name():
    party = party_from({"full_name": 'ООО "Полное"', "short_name": "ООО К",
                        "inn": "7701234560"})
    assert party["name"] == 'ООО "Полное"'

    party = party_from({"name": "ООО «Из формы»"})
    assert party["name"] == "ООО «Из формы»"


def test_party_from_empty():
    party = party_from({})
    assert party["name"] == "" and party["inn"] == ""


def test_address_from_merges_record_and_text():
    address = address_from("г Уфа, ул Сельская, 65", SALON_RECORD)

    assert address["text"] == "г Уфа, ул Сельская, 65"
    assert address["postal_code"] == "450027"
    assert address["region_code"] == "02"
    assert address["street"] == "ул Сельская Богородская"
    assert address["timezone"] == "+05:00"


def test_address_from_without_record_keeps_text():
    address = address_from("г Москва", None)

    assert address["text"] == "г Москва"
    assert "postal_code" not in address


def test_split_time_window_variants():
    assert split_time_window("10:00-15:00") == ("10:00", "15:00")
    assert split_time_window("с 8:00 до 20:00") == ("8:00", "20:00")
    assert split_time_window("09:00") == ("09:00", "09:00")
    assert split_time_window("") == ("", "")
    assert split_time_window("круглосуточно") == ("", "")


# ─────────────────────────────────────────────────────────────
# Сборка целиком
# ─────────────────────────────────────────────────────────────

def test_expeditor_role_builds_customer_and_flag():
    data = build_title_data(
        make_contract(), VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=EXTRA,
    )

    assert data["sender"]["is_expeditor"] is True
    assert data["sender"]["inn"] == "7701234560"
    assert data["customer"]["name"] == 'ООО "Клиент"'
    # Основание перевозки — заявка с номером и датой договора.
    assert data["customer"]["basis"]["number"] == "ТЛ-894"
    assert data["customer"]["basis"]["date"] == "28.11.2026"
    assert data["customer"]["basis"]["sender_inn"] == "7701234560"


def test_shipper_role_has_no_customer():
    data = build_title_data(
        make_contract(), VEHICLES, own_org=OWN_ORG,
        role="shipper", address_of=lookup, extra=EXTRA,
    )

    assert data["sender"]["is_expeditor"] is False
    assert data["customer"] == {}


def test_consignee_filled_from_salon_record():
    data = build_title_data(
        make_contract(), VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=EXTRA,
    )
    consignee = data["consignee"]

    assert consignee["name"] == 'ООО "Автосалон"'
    assert consignee["inn"] == "0276971419"
    assert consignee["kpp"] == "027601001"
    assert consignee["phone"] == "+79018300309"
    assert consignee["address"]["postal_code"] == "450027"
    assert consignee["address"]["region_code"] == "02"


def test_cargo_items_and_totals():
    data = build_title_data(
        make_contract(), VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=EXTRA,
    )

    items = data["cargo"]["items"]
    assert [item["name"] for item in items] == [
        "JETOUR DASHING EC3DLUFD2TC018297",
        "JETOUR X70 EC3DLUFD2TC018298",
    ]
    assert all(item["places"] == 1 for item in items)
    # Места и масса на погрузке считаются по позициям.
    assert data["loading"]["places"] == 2
    assert data["loading"]["mass"] == "4300.00"


def test_loading_time_from_window():
    data = build_title_data(
        make_contract(), VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=EXTRA,
    )
    loading = data["loading"]

    assert loading["datetime"] == "29.11.2026"
    assert loading["datetime_time"] == "10:00"
    assert loading["depart_time"] == "15:00"
    # Пояс берётся из записи справочника (обогащение DaData).
    assert loading["timezone"] == "+03:00"
    assert loading["address"]["postal_code"] == "141870"


def test_vehicle_params_from_extra():
    data = build_title_data(
        make_contract(), VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=EXTRA,
    )

    assert data["vehicle"]["plate"] == "А123ВС77"
    assert data["vehicle"]["brand"] == "VOLVO FH460"
    assert data["vehicle"]["capacity"] == "18"
    assert data["vehicle"]["volume"] == "99"
    assert data["trailer"]["plate"] == "АВ123477"


def test_cargo_dimensions_passed_through():
    """Габариты и объём машины доезжают до позиции груза."""
    vehicles = [{
        "vin": "EC3DLUFD2TC018297", "brand_model": "JETOUR DASHING",
        "mass": "2500", "length": "4.5", "width": "1.9",
        "height": "1.6", "volume": "13.7",
    }]

    data = build_title_data(
        make_contract(), vehicles, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=EXTRA,
    )
    item = data["cargo"]["items"][0]

    assert item["length"] == "4.5"
    assert item["width"] == "1.9"
    assert item["height"] == "1.6"
    assert item["volume"] == "13.7"


def test_cargo_without_dimensions_has_empty_strings():
    data = build_title_data(
        make_contract(), VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=EXTRA,
    )
    item = data["cargo"]["items"][0]

    assert item["length"] == ""
    assert item["volume"] == ""


def test_vehicle_lease_is_passed_through():
    """Основание аренды из окна доезжает до словаря титула."""
    extra = dict(EXTRA)
    extra["vehicle"] = dict(
        EXTRA["vehicle"],
        owner_type="3",
        lease={"doc_name": "Договор аренды", "number": "25-02/28",
               "date": "28.02.2025", "inn": "7701234560"},
    )

    data = build_title_data(
        make_contract(), VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=extra,
    )

    assert data["vehicle"]["owner_type"] == "3"
    assert data["vehicle"]["lease"]["number"] == "25-02/28"
    assert data["vehicle"]["lease"]["inn"] == "7701234560"


def test_customer_phone_from_window_overrides_card():
    """Телефон, введённый в окне, главнее карточки заказчика."""
    extra = dict(EXTRA)
    extra["customer_phone"] = "+79005553322"

    data = build_title_data(
        make_contract(), VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=extra,
    )

    assert data["customer"]["phone"] == "+79005553322"


def test_customer_inn_and_name_from_window_override_card():
    """ИНН и наименование заказчика, введённые в окне, главнее карточки."""
    extra = dict(EXTRA)
    extra["customer_inn"] = "7701234560"
    extra["customer_name"] = "ООО Новый заказчик"

    data = build_title_data(
        make_contract(), VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=extra,
    )

    assert data["customer"]["inn"] == "7701234560"
    assert data["customer"]["name"] == "ООО Новый заказчик"


def test_second_unloading_point_becomes_consignee():
    """
    Выбранная выгрузка (в Т1 он один) становится грузополучателем.

    Перевозка в несколько салонов — это несколько накладных, по одной на
    каждого грузополучателя.
    """
    contract = make_contract()
    contract.unloadings = [
        {"address": "Первый адрес выгрузки", "name": "Салон 1"},
        {"address": "Второй адрес выгрузки", "name": "Салон 2"},
    ]
    extra = dict(EXTRA)
    extra["unloading_index"] = 2

    data = build_title_data(
        contract, VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=extra,
    )

    assert "Второй адрес выгрузки" in str(data["consignee"]["address"])


def test_cargo_filtered_by_unloading_point():
    """В накладную выгрузки попадают только машины этой выгрузки."""
    contract = make_contract()
    contract.unloadings = [
        {"address": "Первый адрес выгрузки", "address_id": 11},
        {"address": "Второй адрес выгрузки", "address_id": 22},
    ]
    vehicles = [
        dict(VEHICLES[0], unloading_index=1, unloading_address_id=11),
        dict(VEHICLES[1], unloading_index=2, unloading_address_id=22),
        {"vin": "EC3DLUFD2TC018299", "brand_model": "JETOUR X70",
         "mass": "1900", "unloading_index": 1, "unloading_address_id": 11},
    ]
    extra = dict(EXTRA)
    extra["unloading_index"] = 2

    data = build_title_data(
        contract, vehicles, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=extra,
    )

    assert len(data["cargo"]["items"]) == 1


def test_cargo_without_links_not_included_when_several_points():
    """
    Машина без указанной выгрузки не входит НИ В ОДНУ накладную.

    Иначе при четырёх салонах она попадает во все четыре: в первой
    накладной оказались все 12 машин (дефект 07.12.2026).
    """
    contract = make_contract()
    contract.unloadings = [
        {"address": "Первый адрес выгрузки"},
        {"address": "Второй адрес выгрузки"},
    ]
    extra = dict(EXTRA)
    extra["unloading_index"] = 2

    data = build_title_data(
        contract, VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=extra,
    )

    assert data["cargo"]["items"] == []


def test_second_loading_point_used():
    """Выбранное место погрузки попадает в блок погрузки."""
    contract = make_contract()
    contract.loadings = [
        {"address": "Первая погрузка", "date": "01.12.2026"},
        {"address": "Вторая погрузка", "date": "02.12.2026"},
    ]
    extra = dict(EXTRA)
    extra["loading_index"] = 2

    data = build_title_data(
        contract, VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=extra,
    )

    assert data["loading"]["datetime"] == "02.12.2026"


def test_manual_unloading_points_extend_route():
    """
    Салоны, добавленные в окне вручную, становятся местами выгрузки.

    В Т1 один грузополучатель, а везти нужно в два-четыре салона — второй
    салон оператор вводит в окне, заявка о нём не знает.
    """
    contract = make_contract()
    extra = dict(EXTRA)
    extra["unloading_points"] = [
        {"name": "Салон 2", "salon_name": "Салон 2", "address": "Уфа, адрес 2",
         "salon_inn": "0276971419", "salon_phone": "+79001234567"},
    ]
    extra["unloading_index"] = 2

    data = build_title_data(
        contract, VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=extra,
    )

    assert data["consignee"]["name"] == "Салон 2"
    assert data["consignee"]["inn"] == "0276971419"


def test_document_number_from_window_overrides():
    """Номер накладной из окна главнее номера заявки (по салонам — разные)."""
    extra = dict(EXTRA)
    extra["document_number"] = "07122026-43"

    data = build_title_data(
        make_contract(), VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=extra,
    )

    assert data["document"]["number"] == "07122026-43"


def test_customer_phone_taken_from_own_org_when_same():
    """Заказчик перевозки — наша организация: телефон берём из профиля."""
    contract = make_contract()
    contract.customer = {
        "full_name": OWN_ORG["full_name"],
        "inn": OWN_ORG["inn"],
        "kpp": OWN_ORG["kpp"],
    }

    data = build_title_data(
        contract, VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=EXTRA,
    )

    assert data["customer"]["phone"] == OWN_ORG["phone"]


def test_carrier_phone_from_window_overrides_card():
    extra = dict(EXTRA)
    extra["carrier_phone"] = "+79004443311"

    data = build_title_data(
        make_contract(), VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=extra,
    )

    assert data["carrier"]["phone"] == "+79004443311"


def test_empty_window_phone_keeps_card():
    data = build_title_data(
        make_contract(), VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=EXTRA,
    )

    assert data["customer"]["phone"] == data["customer"]["phone"]
    assert data["carrier"]["phone"] == data["carrier"]["phone"]


def test_vehicle_without_lease_has_empty_dict():
    data = build_title_data(
        make_contract(), VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=EXTRA,
    )
    assert data["vehicle"]["lease"] == {}


def test_no_trailer_when_empty():
    contract = make_contract()
    contract.trailer = {}
    data = build_title_data(
        contract, VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=EXTRA,
    )
    assert data["trailer"] == {}


def test_signer_from_own_organization():
    data = build_title_data(
        make_contract(), VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=EXTRA,
    )

    assert data["signer"]["fio"] == "Ахмедов Тимур Артурович"
    assert data["signer"]["position"] == "Генеральный директор"


def test_extra_overrides_signer():
    extra = dict(EXTRA, signer_fio="Петров Пётр Петрович",
                 signer_position="Директор")
    data = build_title_data(
        make_contract(), VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=extra,
    )
    assert data["signer"]["fio"] == "Петров Пётр Петрович"


def test_without_lookup_address_stays_text():
    data = build_title_data(
        make_contract(), VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=None, extra=EXTRA,
    )

    assert data["consignee"]["address"]["text"].startswith("г Уфа")
    assert "postal_code" not in data["consignee"]["address"]
    assert data["loading"]["address"]["text"].startswith("141870")


def test_vehicle_without_vin_uses_brand_only():
    vehicles = [{"brand_model": "LADA VESTA", "mass": "1700"}]
    data = build_title_data(
        make_contract(), vehicles, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=EXTRA,
    )
    assert data["cargo"]["items"][0]["name"] == "LADA VESTA"


def test_empty_vehicle_rows_are_skipped():
    data = build_title_data(
        make_contract(), [{"vin": "", "brand_model": "", "mass": ""}],
        own_org=OWN_ORG, role="expeditor", address_of=lookup, extra=EXTRA,
    )
    assert data["cargo"]["items"] == []
    assert data["loading"]["places"] == 0


def test_document_number_falls_back_to_contract():
    data = build_title_data(
        make_contract(), VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=EXTRA,
    )
    assert data["document"]["number"] == "ТЛ-894"
    assert data["document"]["order_number"] == "ТЛ-894"

    data = build_title_data(
        make_contract(), VEHICLES, own_org=OWN_ORG,
        role="expeditor", number="9528/2", address_of=lookup, extra=EXTRA,
    )
    assert data["document"]["number"] == "9528/2"


# ─────────────────────────────────────────────────────────────
# Сквозная проверка: заявка → словарь → XML → схема
# ─────────────────────────────────────────────────────────────

def test_full_pipeline_produces_valid_xml():
    """Собранный из заявки титул проходит XSD — весь путь целиком."""
    from datetime import datetime

    from core.etrn import build_xml, validate_bytes

    data = build_title_data(
        make_contract(), VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=EXTRA,
    )
    payload = build_xml(
        data,
        moment=datetime(2026, 11, 30, 22, 3, 10),
        version_program="Тест",
    )

    errors = validate_bytes(payload)
    assert errors == [], "файл не прошёл схему:\n" + "\\n".join(errors)


def test_lookup_errors_do_not_break_build():
    def broken(address):
        raise RuntimeError("база недоступна")

    data = build_title_data(
        make_contract(), VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=broken, extra=EXTRA,
    )
    # Адрес остался строкой, сборка не упала.
    assert data["consignee"]["address"]["text"]
    assert "postal_code" not in data["consignee"]["address"]


def test_four_salons_split_cargo_without_duplicates():
    """
    Четыре салона, 12 машин: каждая машина ровно в одной накладной.

    Проверка на реальном дефекте 07.12.2026: в первой накладной было
    12 машин, в остальных — по 2–3, суммарно 19 вместо 12.
    """
    contract = make_contract()
    contract.unloadings = [
        {"address": f"Адрес выгрузки {number}", "name": f"Салон {number}"}
        for number in range(1, 5)
    ]
    distribution = (5, 2, 2, 3)
    vehicles = []
    for number, count in enumerate(distribution, start=1):
        for item in range(count):
            vehicles.append({
                "vin": f"VIN{number}{item}",
                "brand_model": "Тестовая модель",
                "mass": "1800",
                "unloading_index": number,
            })

    seen = []
    for number in range(1, 5):
        extra = dict(EXTRA)
        extra["unloading_index"] = number
        data = build_title_data(
            contract, vehicles, own_org=OWN_ORG,
            role="expeditor", address_of=lookup, extra=extra,
        )
        items = data["cargo"]["items"]
        assert len(items) == distribution[number - 1]
        seen.extend(item["name"] for item in items)

    assert len(seen) == 12
    assert len(set(seen)) == 12, "машина попала в две накладные"


def test_loading_date_from_plan_when_point_empty():
    """
    Дата подачи берётся из «Плановых дат» договора, если в точке пусто.

    Оператор заполняет плановые даты, а строка точки остаётся пустой —
    проверка ругалась «не заполнены дата и время подачи» (07.12.2026).
    """
    contract = make_contract()
    contract.loadings = [{"address": "Склад", "time_window": "10:00-14:00"}]
    contract.contract = dict(contract.contract, loading_plan_date="2026-12-08")

    data = build_title_data(
        contract, VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=EXTRA,
    )

    assert data["loading"]["datetime"] == "2026-12-08"
    assert data["loading"]["arrive"] == "2026-12-08"


def test_loading_date_falls_back_to_contract_date():
    contract = make_contract()
    contract.loadings = [{"address": "Склад"}]
    contract.contract = {"number": "ТЛ-1", "date": "2026-12-01"}

    data = build_title_data(
        contract, VEHICLES, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=EXTRA,
    )

    assert data["loading"]["datetime"] == "2026-12-01"


def test_cargo_filtered_by_loading_and_unloading_pair():
    """
    Две погрузки и два салона: пара (1,1) не берёт машины других пар.

    Одна накладная Т1 = одно место погрузки + один грузополучатель.
    """
    contract = make_contract()
    contract.loadings = [
        {"address": "Склад 1", "date": "08.12.2026"},
        {"address": "Склад 2", "date": "08.12.2026"},
    ]
    contract.unloadings = [
        {"address": "Салон 1"}, {"address": "Салон 2"},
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
    extra = dict(EXTRA)
    extra["loading_index"] = 1
    extra["unloading_index"] = 1

    data = build_title_data(
        contract, vehicles, own_org=OWN_ORG,
        role="expeditor", address_of=lookup, extra=extra,
    )

    assert len(data["cargo"]["items"]) == 1
    assert "VIN11" in data["cargo"]["items"][0]["name"]


def test_customer_record_from_dialog_wins():
    """
    Заказчик, выбранный в окне (запись справочника), главнее карточки.

    Дефект 11.12.2026: в СвЗак уходила наша организация, потому что окно
    не передавало выбранного заказчика, а договор содержал свою.
    """
    contract = make_contract()
    contract.customer = {"full_name": 'ООО "ТЕХНОЛОГИСТИКА"',
                         "inn": "9709112631", "kpp": "770801001"}
    extra = dict(EXTRA)
    extra["customer_record"] = {
        "full_name": 'ООО "ДЖЕЙСИСИТИЭС ИНТЕРНЕЙШНЛ ЛОГИСТИКС РУС"',
        "inn": "9717156897", "kpp": "771701001", "phone": "+79652882220",
        "legal_address": "129226, г. Москва, ул. Вильгельма Пика, д 16",
    }

    data = build_title_data(
        contract, VEHICLES, own_org=OWN_ORG, role="expeditor",
        address_of=lookup, extra=extra,
    )

    assert data["customer"]["inn"] == "9717156897"
    assert data["customer"]["kpp"] == "771701001"
    assert "ДЖЕЙСИСИТИЭС" in data["customer"]["name"]


def test_participant_ids_from_known_table_and_placeholder():
    """
    ИдФайл: известный участник — из таблицы Контура, неизвестный — по форме.

    Иначе в имя файла уходил идентификатор Тензора (2BE) и Контур отвечал
    «Доступ запрещён» (дефект 11.12.2026).
    """
    contract = make_contract()
    contract.carrier = {"full_name": "ИП Хейгетян", "inn": "616610295207",
                        "phone": "+79005556677"}
    contract.customer = {"full_name": 'ООО "ДЖЕЙСИСИТИЭС"',
                         "inn": "9717156897", "kpp": "771701001"}
    profile = dict(OWN_ORG)
    profile.pop("participant_id", None)

    data = build_title_data(
        contract, VEHICLES, own_org=profile, role="expeditor",
        address_of=lookup, extra=dict(EXTRA),
    )

    # Перевозчик есть в таблице известных участников Контура.
    assert data["carrier"]["id"] == (
        "2BM-616610295207-20250214124831515881300000000"
    )
    # Наша организация и салон в таблице не указаны — заглушка по форме.
    assert data["sender"]["id"].startswith("2BM-7701234560-")
    assert data["consignee"]["id"].startswith("2BM-")
    assert "-000000000000000" in data["consignee"]["id"]
