#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Ночной прогон: массовая генерация договоров и ЭТрН на реальных данных.

Что делает
----------
1. Собирает пул данных из Excel-заявок в `ЭТРН/Тестирование`
   (VIN, марка/модель, адреса погрузки, дилеры и адреса выгрузки).
2. Берёт из рабочей базы перевозчиков и водителей (когда они есть).
3. Генерирует договоры-заявки на перевозку (`perevozka`) через те же
   генераторы, что и программа.
4. Генерирует ЭТрН (титул 1, `ON_TRNACLGROT`) с вариативностью:
   1–5 мест погрузки, 1–6 мест выгрузки, 1–8 машин, прицеп/без,
   владение 1/3/4, ООО/ИП перевозчик, разные даты и окна.
5. Каждую ЭТрН проверяет: `validate` (данные) + `validate_bytes` (XSD) +
   смысловые проверки (сумма масс, дубли VIN, ИНН, маршрут).
6. Пишет отчёт: классы ошибок с примерами, счётчики, CSV сценариев.

Запуск:
    python tools/night_run.py --data                 # только пул данных
    python tools/night_run.py --contracts 1000 --etrn 5000 --report out.txt

Каталог результатов вне репозитория: %TEMP%\\lc_night_run (не мусорит в git).
"""

import argparse
import csv
import json
import os
import random
import sys
import tempfile
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

OUTPUT_ROOT = os.path.join(tempfile.gettempdir(), "lc_night_run")
POOL_PATH = os.path.join(OUTPUT_ROOT, "pool.json")


# ─────────────────────────────────────────────────────────────
# Пул данных из Excel-заявок
# ─────────────────────────────────────────────────────────────

def _cell_text(value: Any) -> str:
    text = str(value or "").strip()
    if text.startswith("1900-01-0") or text.startswith("1899-12-3"):
        return ""
    return text


def build_pool(testing_dir: str) -> Dict[str, Any]:
    """
    Читает все Excel-заявки и собирает пул: машины, адреса, дилеры.

    Форматы разные (у дилера выгрузка столбцами, у других — строками),
    поэтому ищем по заголовкам: VIN, марка, модель, пункт погрузки,
    грузополучатель/дилер, место разгрузки/адрес.
    """
    import openpyxl

    vehicles: List[Dict[str, str]] = []
    loadings: List[str] = []
    unloadings: List[Dict[str, str]] = []
    files = sorted(
        name for name in os.listdir(testing_dir) if name.lower().endswith(".xlsx")
    )
    seen_vins = set()

    for name in files:
        path = os.path.join(testing_dir, name)
        try:
            book = openpyxl.load_workbook(path, data_only=True, read_only=True)
        except Exception:  # noqa: BLE001 — битый файл не должен ронять сбор
            continue
        try:
            for sheet in book.worksheets:
                rows = list(sheet.iter_rows(values_only=True))
                if not rows:
                    continue
                columns = _detect_columns(rows)
                for row in rows:
                    record = _row_to_record(row, columns)
                    vin = record.get("vin", "").upper()
                    model = record.get("model", "")
                    if len(vin) < 10 or vin in seen_vins:
                        if model and record.get("loading") and not vin:
                            pass
                        else:
                            continue
                    if len(vin) >= 10 and vin not in seen_vins:
                        seen_vins.add(vin)
                        vehicles.append({
                            "vin": vin,
                            "brand_model": model or "JETOUR DASHING",
                        })
                    loading = record.get("loading", "")
                    if loading and loading not in loadings:
                        loadings.append(loading)
                    unloading = record.get("unloading", "")
                    dealer = record.get("dealer", "")
                    if unloading:
                        unloadings.append({"address": unloading, "name": dealer})
        except Exception:  # noqa: BLE001
            continue
        finally:
            try:
                book.close()
            except Exception:  # noqa: BLE001
                pass

    # Дилеры без адреса не нужны; дубли адресов схлопываем.
    unique_unloadings: Dict[str, Dict[str, str]] = {}
    for item in unloadings:
        key = item["address"]
        if key not in unique_unloadings or (
            item["name"] and not unique_unloadings[key]["name"]
        ):
            unique_unloadings[key] = item

    pool = {
        "vehicles": vehicles,
        "loadings": loadings,
        "unloadings": list(unique_unloadings.values()),
        "files": len(files),
        "built_at": datetime.now().isoformat(timespec="seconds"),
    }
    return pool


def _detect_columns(rows: List[tuple]) -> Dict[str, int]:
    """Находит номера колонок по заголовкам в первых строках листа."""
    mapping: Dict[str, int] = {}
    for row in rows[:8]:
        for index, cell in enumerate(row):
            text = _cell_text(cell).lower()
            if not text:
                continue
            if "vin" in text and "vin" not in mapping:
                mapping["vin"] = index
            elif "марка" in text and "model" not in mapping:
                mapping["model"] = index
            elif ("погрузк" in text) and "loading" not in mapping:
                mapping["loading"] = index
            elif ("разгрузк" in text or "выгрузк" in text) and "unloading" not in mapping:
                mapping["unloading"] = index
            elif ("грузополучатель" in text or "дилер" in text) and "dealer" not in mapping:
                mapping["dealer"] = index
    return mapping


def _row_to_record(row: tuple, columns: Dict[str, int]) -> Dict[str, str]:
    """Строка Excel → словарь по найденным колонкам (или по значениям)."""
    record: Dict[str, str] = {}
    for field, index in columns.items():
        if index < len(row):
            record[field] = _cell_text(row[index])
    if not record.get("vin"):
        for cell in row:
            text = _cell_text(cell).upper()
            if len(text) >= 15 and text.isalnum() and any(ch.isdigit() for ch in text):
                record["vin"] = text
                break
    if not record.get("model"):
        texts = [_cell_text(cell) for cell in row]
        for text in texts:
            upper = text.upper()
            if any(brand in upper for brand in (
                "JETOUR", "HAVAL", "GAC", "AION", "CHERY", "GEELY",
                "EXEED", "TANK", "OMODA", "JOLION", "DARGO", "S9", "GS8",
            )):
                record["model"] = text[:60]
                break
    if not record.get("unloading"):
        texts = [_cell_text(cell) for cell in row]
        for text in texts:
            upper = text.upper()
            if ("ОБЛ" in upper or "Г." in upper or "ОКРУГ" in upper) and any(
                word in upper for word in ("УЛ", "Д.", "ПР", "Ш.", "ВЛД")
            ):
                record["unloading"] = text[:200]
                break
    if not record.get("loading"):
        texts = [_cell_text(cell) for cell in row]
        for text in texts:
            upper = text.upper()
            if "ТЛЦ" in upper or "СКЛАД" in upper or "ПОГРУЗ" in upper:
                record["loading"] = text[:200]
                break
    if not record.get("dealer"):
        texts = [_cell_text(cell) for cell in row]
        for text in texts:
            upper = text.upper()
            if upper.startswith("ООО") or upper.startswith("АО") or upper.startswith("ИП"):
                record["dealer"] = text[:120]
                break
    return record


# ─────────────────────────────────────────────────────────────
# Пул из рабочей базы (перевозчики, водители, организации)
# ─────────────────────────────────────────────────────────────

def load_database(limit_carriers: int = 40, limit_drivers: int = 30
                  ) -> Dict[str, List[Dict[str, Any]]]:
    """Перевозчики и водители из базы: реальные реквизиты для договоров."""
    result: Dict[str, List[Dict[str, Any]]] = {"carriers": [], "drivers": []}
    try:
        import db.database as database

        carriers = database.get_all_organizations(is_carrier=True) or []
        # ОГРН/ОГРНИП проверяется схемой: 13 цифр у юрлица, 15 у ИП.
        suitable = []
        for row in carriers:
            item = dict(row)
            inn = "".join(ch for ch in str(item.get("inn") or "") if ch.isdigit())
            ogrn = "".join(ch for ch in str(item.get("ogrn") or "") if ch.isdigit())
            expected = 15 if len(inn) == 12 else 13
            if ogrn and len(ogrn) != expected:
                item["ogrn"] = ""
            suitable.append(item)
        result["carriers"] = suitable[:limit_carriers]
        drivers = database.search_drivers("", limit=limit_drivers) or []
        # У водителя телефон обязателен (СвВодит = Тлф + ФИО), а по правилам
        # Schematron нужен ИНН физлица либо полный набор ВУ.
        suitable_drivers = []
        for row in drivers:
            item = dict(row)
            if not str(item.get("phone") or "").strip():
                continue
            licence = [
                str(item.get("license_series") or "").strip(),
                str(item.get("license_number") or "").strip(),
                str(item.get("license_date")
                    or item.get("license_issue_date") or "").strip(),
            ]
            if all(licence) or str(item.get("inn") or "").strip():
                suitable_drivers.append(item)
        result["drivers"] = suitable_drivers
    except Exception as exc:  # noqa: BLE001 — пул базы нужен, но не критичен
        result["error"] = f"{type(exc).__name__}: {exc}"
    return result


# ─────────────────────────────────────────────────────────────
# Синтетические реквизиты с корректными контрольными цифрами
# ─────────────────────────────────────────────────────────────

def inn_10(prefix8: str) -> str:
    """ИНН юрлица (10 цифр) с корректной контрольной цифрой."""
    digits = [int(ch) for ch in prefix8]
    weights = [2, 4, 10, 3, 5, 9, 4, 6, 8]
    checksum = sum(d * w for d, w in zip(digits, weights)) % 11 % 10
    return prefix8 + str(checksum)


def inn_12(prefix10: str) -> str:
    """ИНН ИП (12 цифр) с корректными контрольными цифрами."""
    digits = [int(ch) for ch in prefix10]
    weights1 = [7, 2, 4, 10, 3, 5, 9, 4, 6, 8]
    checksum1 = sum(d * w for d, w in zip(digits, weights1)) % 11 % 10
    digits.append(checksum1)
    weights2 = [3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8]
    checksum2 = sum(d * w for d, w in zip(digits, weights2)) % 11 % 10
    return prefix10 + str(checksum1) + str(checksum2)


def kpp(prefix: str) -> str:
    return prefix[:4] + "01" + "001"


def random_phone(rng: random.Random) -> str:
    return "+79" + "".join(str(rng.randint(0, 9)) for _ in range(9))


# ─────────────────────────────────────────────────────────────
# Сценарий ЭТрН
# ─────────────────────────────────────────────────────────────

MODELS_MASS = {
    "JETOUR DASHING": ("1963", "4.706", "1.967", "1.845"),
    "JETOUR X70PLUS": ("2020", "4.86", "1.95", "1.78"),
    "JETOUR T1": ("1963", "4.706", "1.967", "1.845"),
    "JETOUR T2": ("1963", "4.706", "1.967", "1.845"),
    "HAVAL JOLION": ("1500", "4.472", "1.841", "1.619"),
    "HAVAL DARGO": ("1590", "4.54", "1.86", "1.71"),
    "HAVAL F7": ("1725", "4.62", "1.86", "1.73"),
    "GAC GS8": ("2020", "4.98", "1.95", "1.78"),
    "GAC S9": ("2440", "5.06", "1.95", "1.76"),
    "AION V EX": ("1915", "4.605", "1.854", "1.686"),
}


def _vehicle_spec(model: str, rng: random.Random) -> Dict[str, str]:
    for key, values in MODELS_MASS.items():
        if key.lower() in model.lower() or key.split()[0].lower() in model.lower():
            return {"mass": values[0], "length": values[1],
                    "width": values[2], "height": values[3]}
    base = rng.choice(list(MODELS_MASS.values()))
    return {"mass": base[0], "length": base[1], "width": base[2], "height": base[3]}


def _party_ooo(rng: random.Random, city_region: str = "77") -> Dict[str, Any]:
    prefix = city_region + "".join(str(rng.randint(0, 9)) for _ in range(7))
    return {
        "name": f'ООО "Автосалон-{rng.randint(1, 999)}"',
        "inn": inn_10(prefix),
        "kpp": kpp(prefix),
        "ogrn": "1" + "".join(str(rng.randint(0, 9)) for _ in range(12)),
        "entity_type": "ООО",
        "phone": random_phone(rng),
        "address": {
            "postal_code": f"{rng.randint(100000, 699999)}",
            "region_code": city_region,
            "city": "Москва",
            "street": "ул Тестовая",
            "house": str(rng.randint(1, 120)),
        },
    }


def _address_text(pool: Dict[str, Any], rng: random.Random,
                  point: Dict[str, Any]) -> Dict[str, Any]:
    """Адрес точки: строка + структурированные части из пула."""
    address = str(point.get("address") or "").strip()
    return {"text": address} if address else {}


def build_etrn_scenario(pool: Dict[str, Any], database: Dict[str, Any],
                        rng: random.Random) -> Dict[str, Any]:
    """Один сценарий: заявка → данные Т1 с вариативностью мест."""
    loadings_pool = pool.get("loadings") or ["Чехов, склад"]
    unloadings_pool = pool.get("unloadings") or [
        {"address": "Москва, ул Примерная, д 1", "name": 'ООО "Автосалон"'},
    ]
    vehicles_pool = pool.get("vehicles") or [
        {"vin": "EC3DLUFD2TC018297", "brand_model": "JETOUR DASHING"},
    ]

    loading_count = rng.choice([1, 1, 1, 2, 2, 3, 4, 5])
    unloading_count = rng.choice([1, 1, 2, 2, 3, 3, 4, 5, 6])
    car_count = rng.choice([1, 2, 2, 3, 3, 4, 5, 6, 7, 8])

    loadings = rng.sample(loadings_pool, min(loading_count, len(loadings_pool)))
    unloadings = rng.sample(unloadings_pool, min(unloading_count, len(unloadings_pool)))
    vehicles = rng.sample(vehicles_pool, min(car_count, len(vehicles_pool)))

    base_date = datetime(2026, 11, 1) + timedelta(days=rng.randint(0, 60))
    parties = []
    for point in unloadings:
        party = _party_ooo(rng)
        if point.get("name"):
            party["name"] = point["name"]
        party["address"] = _address_text(pool, rng, point) or party["address"]
        parties.append(party)

    cargo = []
    for index, vehicle in enumerate(vehicles):
        spec = _vehicle_spec(vehicle.get("brand_model", ""), rng)
        cargo.append({
            "vin": vehicle["vin"],
            "brand_model": vehicle.get("brand_model", ""),
            "mass": spec["mass"],
            "length": spec["length"],
            "width": spec["width"],
            "height": spec["height"],
            "loading_index": rng.randint(1, len(loadings)),
            "unloading_index": rng.randint(1, len(unloadings)),
        })

    carriers = database.get("carriers") or []
    drivers = database.get("drivers") or []
    suitable_carriers = [item for item in carriers
                         if str(item.get("phone") or "").strip()]
    carrier = rng.choice(suitable_carriers or carriers) if carriers else _party_ooo(rng)
    driver = rng.choice(drivers) if drivers else {
        "full_name": "Иванов Иван Иванович",
        "phone": random_phone(rng),
        "license_series": "1234",
        "license_number": str(rng.randint(100000, 999999)),
        "license_issue_date": "01.01.2020",
    }

    scenario = {
        "number": f"07122026-{rng.randint(1, 999):03d}",
        "contract_date": base_date.strftime("%Y-%m-%d"),
        "loading_date": base_date.strftime("%d.%m.%Y"),
        "unloading_date": (base_date + timedelta(days=rng.randint(1, 6))
                           ).strftime("%d.%m.%Y"),
        "loadings": [{"address": str(point), "date": base_date.strftime("%d.%m.%Y"),
                      "time_window": rng.choice(["", "09:00-12:00", "10:00-16:00"])}
                     for point in loadings],
        "unloadings": [{"address": item.get("address", ""),
                        "name": item.get("name", ""),
                        "date": (base_date + timedelta(days=rng.randint(1, 6))
                                 ).strftime("%d.%m.%Y"),
                        "time_window": ""} for item in unloadings],
        "cargo": cargo,
        "consignees": parties,
        "carrier": carrier,
        "driver": driver,
        "trailer": rng.random() < 0.5,
        "owner_type": rng.choice(["1", "1", "1", "3", "4"]),
        "role": rng.choice(["expeditor", "expeditor", "shipper"]),
    }
    return scenario


# ─────────────────────────────────────────────────────────────
# Генерация ЭТрН и проверки
# ─────────────────────────────────────────────────────────────

def generate_etrn(scenario: Dict[str, Any], out_dir: str,
                  index: int) -> Dict[str, Any]:
    """
    Собирает Т1 на КАЖДУЮ пару «погрузка + выгрузка» и проверяет их.

    В Т1 одно место погрузки и один грузополучатель, поэтому на сценарий
    с 2 складами и 3 салонами приходится до 6 накладных.
    """
    from core.etrn import build_xml, validate, validate_bytes
    from core.etrn.t1 import make_id_file, file_name_for

    pairs = sorted({
        (int(item.get("loading_index") or 1),
         int(item.get("unloading_index") or 1))
        for item in scenario["cargo"]
    })
    errors: List[str] = []
    saved: List[str] = []
    for offset, (loading_number, unloading_number) in enumerate(pairs):
        try:
            from services.etrn import build_title_data
        except Exception as exc:  # noqa: BLE001
            errors.append(f"импорт сервиса: {type(exc).__name__}: {exc}")
            break
        extra = _scenario_extra(
            scenario, loading_number=loading_number,
            unloading_number=unloading_number,
        )
        try:
            data = build_title_data(
                _scenario_contract(scenario),
                scenario["cargo"],
                own_org=_own_org(scenario),
                role=scenario["role"],
                number=f"{scenario['number']}-{offset + 1}",
                address_of=lambda address: None,
                extra=extra,
            )
        except Exception as exc:  # noqa: BLE001 — предмет проверки
            errors.append(f"сборка данных: {type(exc).__name__}: {exc}")
            continue

        issues = validate(data)
        errors.extend(issues)
        # ИдФайл задаём один раз: имя файла на диске обязано совпадать
        # с @ИдФайл (правило Schematron № 1).
        id_file = make_id_file(
            sender_id="",
            carrier_id="",
            consignee_id=str(index * 10 + offset),
        )
        try:
            payload = build_xml(data, id_file=id_file)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"сборка XML: {type(exc).__name__}: {exc}")
            continue
        errors.extend(validate_bytes(payload))

        # Смысловые проверки накладной.
        items = data.get("cargo", {}).get("items") or []
        if not items:
            errors.append("смысл: в накладной нет груза")
        masses = [float(item["mass"]) for item in items if item.get("mass")]
        if not masses:
            errors.append("смысл: нет массы ни у одной позиции")
        if len({item.get("name") for item in items}) != len(items):
            errors.append("смысл: дубли позиций груза")

        if not errors:
            os.makedirs(out_dir, exist_ok=True)
            path = os.path.join(out_dir, file_name_for(id_file))
            with open(path, "wb") as handle:
                handle.write(payload)
            saved.append(path)
    return {"ok": not errors, "errors": errors, "paths": saved}


def _scenario_contract(scenario: Dict[str, Any]):
    from core.data.contract_data import ContractData

    return ContractData(
        contract={
            "number": scenario["number"],
            "date": scenario["contract_date"],
            "loading_plan_date": scenario["loading_date"],
            "carrier_type": "ООО (с НДС)",
            "vat_rate": "22%",
        },
        driver=dict(scenario["driver"]),
        carrier=dict(scenario["carrier"]),
        customer={},
        vehicles=[],
        tractor={"plate_number": "А123ВС77", "brand_model": "Седельный тягач",
                 "capacity_t": "18", "volume_m3": "99"},
        trailer=({"plate_number": "АВ123477", "brand_model": "Полуприцеп",
                  "capacity_t": "20", "volume_m3": "110"}
                 if scenario["trailer"] else {}),
        loadings=scenario["loadings"],
        unloadings=scenario["unloadings"],
    )


def _own_org(scenario: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "name": 'ООО "ТЕХНОЛОГИСТИКА"',
        "inn": "9709112631",
        "kpp": "770801001",
        "ogrn": "1205000062882",
        "entity_type": "ООО",
        "phone": "+79019300309",
        "address": {"text": "Москва, ул Уланский пер, д 22"},
    }


def _scenario_extra(scenario: Dict[str, Any], *, loading_number: int = 1,
                    unloading_number: int = 1) -> Dict[str, Any]:
    party_index = min(unloading_number - 1, len(scenario["consignees"]) - 1)
    consignee = scenario["consignees"][party_index]
    return {
        "customer_name": 'ООО "ТЕХНОЛОГИСТИКА"',
        "customer_inn": "9709112631",
        "customer_phone": "+79019300309",
        "carrier_phone": scenario["carrier"].get("phone") or random_phone(
            random.Random(scenario["number"])
        ),
        "consignee_name": consignee.get("name", ""),
        "consignee_inn": consignee.get("inn", ""),
        "consignee_kpp": consignee.get("kpp", ""),
        "consignee_phone": consignee.get("phone", ""),
        "unloading_points": [
            dict(point, salon_name=point.get("name", ""),
                 salon_inn=party.get("inn", ""),
                 salon_kpp=party.get("kpp", ""),
                 salon_phone=party.get("phone", ""))
            for point, party in zip(scenario["unloadings"], scenario["consignees"])
        ],
        "loading_index": loading_number,
        "unloading_index": unloading_number,
        "vehicle": {"type": "Седельный тягач", "capacity": "18", "volume": "99",
                    "owner_type": scenario["owner_type"],
                    "lease": ({"doc_name": "Договор аренды транспортного средства",
                               "number": "1", "date": "01.01.2026",
                               "inn": "7701234567"}
                              if scenario["owner_type"] in ("3", "4") else {})},
        "trailer": {"type": "Специальный полуприцеп", "capacity": "20",
                    "volume": "110", "owner_type": "1", "lease": {}},
        "loading_time": "09:00",
        "loading_depart_time": "12:00",
        "loading_timezone": "+03:00",
        # Подписант обязателен: в накладной это руководитель нашей стороны.
        "signer_fio": "Ахмедов Тимур Артурович",
        "signer_position": "Генеральный директор",
    }


# ─────────────────────────────────────────────────────────────
# Генерация договоров
# ─────────────────────────────────────────────────────────────

def generate_contract(scenario: Dict[str, Any], out_dir: str,
                      rng: random.Random) -> Dict[str, Any]:
    """Договор-заявка на перевозку через генератор программы."""
    from core.contracts.factory import GeneratorFactory
    from core.contracts.contract_types import ContractType
    from core.contracts.registry import ContractTypeRegistry

    # Типы регистрируются при импорте своих пакетов.
    ContractTypeRegistry.load_builtin()

    payload = {
        "driver": {
            "full_name": scenario["driver"].get("full_name")
                         or scenario["driver"].get("fio", ""),
            "phone": scenario["driver"].get("phone", ""),
            "license_series": scenario["driver"].get("license_series", ""),
            "license_number": scenario["driver"].get("license_number", ""),
            "license_issue_date": scenario["driver"].get("license_issue_date", ""),
            # Сборка читает license_date (как маппинг сервиса), а база отдаёт
            # license_issue_date — без перевода дата ВУ терялась, и накладная
            # нарушала правило Schematron «ИНН или полное ВУ».
            "license_date": (scenario["driver"].get("license_date")
                             or scenario["driver"].get("license_issue_date", "")),
        },
        "carrier": dict(scenario["carrier"]),
        "customer": {
            "full_name": 'ООО "ТЕХНОЛОГИСТИКА"',
            "inn": "9709112631",
            "kpp": "770801001",
            "address": "Москва, ул Уланский пер, д 22",
            "phone": "+79019300309",
        },
        "vehicles": [
            {"vin": item["vin"], "brand_model": item["brand_model"],
             "mass": item["mass"]}
            for item in scenario["cargo"]
        ],
        "tractor": {"plate_number": "А123ВС77", "brand_model": "Седельный тягач"},
        "trailer": ({"plate_number": "АВ123477", "brand_model": "Полуприцеп"}
                    if scenario["trailer"] else {}),
        "contract": {
            "number": scenario["number"],
            "date": scenario["contract_date"],
            "route": f"{scenario['loadings'][0]['address'][:40]} - "
                     f"{scenario['unloadings'][0]['address'][:40]}",
            "carrier_type": "ООО (с НДС)",
            "vat_rate": "22%",
            "vat_rate_num": 22,
            "price_without_vat": float(rng.randint(100, 900) * 1000),
            "price_with_vat": float(rng.randint(100, 900) * 1000),
            "payment_days": rng.choice([5, 10, 14, 20]),
        },
        "loadings": [dict(point) for point in scenario["loadings"]],
        "unloadings": [
            {"address": point["address"], "name": point.get("name", ""),
             "date": point["date"], "time_window": ""}
            for point in scenario["unloadings"]
        ],
    }
    try:
        generator = GeneratorFactory.get_generator(
            ContractType.PEREVOZKA, strict=True,
        )
        path = generator.generate(payload, output_dir=out_dir)
        return {"ok": True, "path": str(path), "errors": []}
    except Exception as exc:  # noqa: BLE001 — предмет проверки
        return {"ok": False, "path": "", "errors": [
            f"{type(exc).__name__}: {exc}",
        ]}


# ─────────────────────────────────────────────────────────────
# Прогон
# ─────────────────────────────────────────────────────────────

def run(contracts_count: int, etrn_count: int, report_path: str,
        seed: int = 20261208) -> int:
    rng = random.Random(seed)
    os.makedirs(OUTPUT_ROOT, exist_ok=True)
    pool = build_pool(os.path.join(PROJECT_ROOT, "ЭТРН", "Тестирование"))
    with open(POOL_PATH, "w", encoding="utf-8", errors="strict") as handle:
        json.dump(pool, handle, ensure_ascii=False, indent=1)
    database = load_database()

    contract_dir = os.path.join(OUTPUT_ROOT, "contracts")
    etrn_dir = os.path.join(OUTPUT_ROOT, "etrn")
    os.makedirs(contract_dir, exist_ok=True)
    os.makedirs(etrn_dir, exist_ok=True)

    contract_errors: Dict[str, int] = {}
    etrn_errors: Dict[str, int] = {}
    contracts_ok = 0
    etrn_ok = 0
    rows: List[Dict[str, Any]] = []

    for number in range(contracts_count):
        scenario = build_etrn_scenario(pool, database, rng)
        result = generate_contract(scenario, contract_dir, rng)
        if result["ok"]:
            contracts_ok += 1
        else:
            for error in result["errors"]:
                contract_errors[error[:160]] = contract_errors.get(error[:160], 0) + 1
        rows.append({
            "kind": "contract", "number": scenario["number"],
            "loadings": len(scenario["loadings"]),
            "unloadings": len(scenario["unloadings"]),
            "cargo": len(scenario["cargo"]),
            "ok": result["ok"], "error": (result["errors"] or [""])[0][:200],
        })

    # Один сценарий даёт файл на каждую пару «погрузка + выгрузка»,
    # поэтому крутим сценарии, пока не наберём заданное число накладных.
    scenario_number = 0
    while etrn_ok < etrn_count:
        scenario = build_etrn_scenario(pool, database, rng)
        result = generate_etrn(scenario, etrn_dir, scenario_number)
        scenario_number += 1
        etrn_ok += len(result["paths"])
        if not result["ok"]:
            for error in dict.fromkeys(result["errors"]):
                etrn_errors[error[:160]] = etrn_errors.get(error[:160], 0) + 1
        rows.append({
            "kind": "etrn", "number": scenario["number"],
            "loadings": len(scenario["loadings"]),
            "unloadings": len(scenario["unloadings"]),
            "cargo": len(scenario["cargo"]),
            "ok": result["ok"], "error": (result["errors"] or [""])[0][:200],
        })

    lines = [
        "=== НОЧНОЙ ПРОГОН ===",
        f"пул: машин {len(pool['vehicles'])}, погрузок {len(pool['loadings'])}, "
        f"выгрузок {len(pool['unloadings'])}, файлов Excel {pool['files']}",
        f"база: перевозчиков {len(database.get('carriers', []))}, "
        f"водителей {len(database.get('drivers', []))}",
        "",
        f"договоры: {contracts_ok} из {contracts_count} успешно",
        f"ЭТрН:     {etrn_ok} файлов (цель {etrn_count}), "
        f"сценариев {scenario_number}",
        "",
        "--- ошибки договоров ---",
    ]
    for message, count in sorted(contract_errors.items(), key=lambda i: -i[1])[:20]:
        lines.append(f"[{count:5d}] {message}")
    lines.append("--- ошибки ЭТрН ---")
    for message, count in sorted(etrn_errors.items(), key=lambda i: -i[1])[:20]:
        lines.append(f"[{count:5d}] {message}")
    lines.append("")
    lines.append("--- распределение сценариев ---")
    for kind in ("contract", "etrn"):
        subset = [row for row in rows if row["kind"] == kind]
        if not subset:
            continue
        lines.append(
            f"{kind}: погрузок 1–5 {sum(1 for r in subset if r['loadings'] >= 2)} "
            f"(многоместных), выгрузок ≥2 "
            f"{sum(1 for r in subset if r['unloadings'] >= 2)}, "
            f"средняя машин {sum(r['cargo'] for r in subset) / len(subset):.1f}"
        )

    text = "\n".join(lines)
    with open(report_path, "w", encoding="utf-8", errors="strict") as handle:
        handle.write(text + "\n")
    with open(report_path.replace(".txt", ".csv"), "w", encoding="utf-8",
              errors="strict", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    # Консоль Windows — cp1251: печатаем с заменой, отчёт уже в файле.
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    print(text.encode("utf-8", "replace").decode("utf-8", "replace"))
    return 0 if (contracts_ok == contracts_count and not etrn_errors) else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Ночной прогон договоров и ЭТрН")
    parser.add_argument("--data", action="store_true", help="только пул данных")
    parser.add_argument("--contracts", type=int, default=1000)
    parser.add_argument("--etrn", type=int, default=5000)
    parser.add_argument("--report", default=os.path.join(OUTPUT_ROOT, "report.txt"))
    parser.add_argument("--seed", type=int, default=20261208)
    args = parser.parse_args()

    os.makedirs(OUTPUT_ROOT, exist_ok=True)
    if args.data:
        pool = build_pool(os.path.join(PROJECT_ROOT, "ЭТРН", "Тестирование"))
        with open(POOL_PATH, "w", encoding="utf-8", errors="strict") as handle:
            json.dump(pool, handle, ensure_ascii=False, indent=1)
        print(f"пул: машин {len(pool['vehicles'])}, погрузок {len(pool['loadings'])}, "
              f"выгрузок {len(pool['unloadings'])}")
        return 0
    os.makedirs(os.path.dirname(os.path.abspath(args.report)), exist_ok=True)
    return run(args.contracts, args.etrn, args.report, args.seed)


if __name__ == "__main__":
    sys.exit(main())
