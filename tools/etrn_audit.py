#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Автономный аудит формирования ЭТрН.

Зачем
-----
Ошибки в накладной всплывают по одной, уже у оператора: «не заполнен
телефон», «ИНН ноль», «схема не приняла файл». Этот инструмент проходит
по данным и по сценариям сразу, чтобы увидеть классы проблем, а не
отдельные случаи.

Два раздела
-----------
1. **Данные.** По рабочей базе считает, у скольких организаций нет
   телефона/ИНН, у скольких точек нет салона, сколько моделей машин нет в
   справочнике моделей. Это «где данных физически не хватает».
2. **Сборка.** Генерирует синтетические Т1 по матрице вариантов (ООО/ИП,
   адрес структурой/строкой, прицеп есть/нет, владение 1/3/4, габариты и
   масса есть/нет, роль экспедитор/грузоотправитель), проверяет
   `validate` и XSD-схему. Это «где ломается сам формат».

Запуск:
    python tools/etrn_audit.py            # полный аудит
    python tools/etrn_audit.py --data     # только данные
    python tools/etrn_audit.py --build    # только сборка

Код возврата 1, если синтетическая сборка дала файл с ошибкой схемы.
"""

import argparse
import itertools
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


# ─────────────────────────────────────────────────────────────
# Раздел 1: данные рабочей базы
# ─────────────────────────────────────────────────────────────

def audit_data() -> list:
    """Пробелы в данных: что помешает собрать накладную."""
    import db.database as database

    lines = []
    try:
        rows = database.get_all_organizations()
    except Exception as exc:  # noqa: BLE001
        return [f"база недоступна: {type(exc).__name__}"]
    carriers = []
    try:
        carriers = database.get_all_organizations(is_carrier=True)
    except Exception:  # noqa: BLE001
        carriers = []

    for label, items in (("заказчики", rows), ("перевозчики", carriers)):
        total = len(items or [])
        no_phone = sum(1 for r in items or [] if not str(r.get("phone") or "").strip())
        no_inn = sum(1 for r in items or [] if not str(r.get("inn") or "").strip())
        lines.append(
            f"{label}: {total}, без телефона {no_phone}, без ИНН {no_inn}"
        )

    try:
        points = database.get_addresses("unloading", limit=5000)
    except Exception:  # noqa: BLE001
        points = []
    total_points = len(points or [])
    no_salon = sum(1 for p in points or [] if not str(p.get("salon_name") or "").strip())
    no_salon_inn = sum(1 for p in points or [] if not str(p.get("salon_inn") or "").strip())
    no_salon_phone = sum(
        1 for p in points or [] if not str(p.get("salon_phone") or "").strip()
    )
    lines.append(
        f"точки выгрузки: {total_points}, без салона {no_salon}, "
        f"без ИНН салона {no_salon_inn}, без телефона салона {no_salon_phone}"
    )

    try:
        from services.etrn.model_specs import get_spec

        vehicles = database.search_drivers  # noqa: F841 — не используется, см. ниже
        conn = database.get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT TRIM(brand_model), COUNT(*) FROM vehicles "
                "WHERE COALESCE(TRIM(brand_model),'')<>'' GROUP BY TRIM(brand_model)"
            )
            models = cursor.fetchall()
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        lines.append(f"модели машин: не прочитаны ({type(exc).__name__})")
        models = []

    if models:
        def known(model: str) -> bool:
            """Модель может быть грузом, тягачом или прицепом."""
            return any(
                get_spec(kind, model) for kind in ("cargo", "truck", "trailer")
            )

        unknown = [(model, count) for model, count in models
                   if not known(model)]
        total = sum(count for _model, count in models)
        missing = sum(count for _model, count in unknown)
        lines.append(
            f"модели машин: {len(models)} названий, в справочнике нет "
            f"{len(unknown)} ({missing} из {total} перевозок)"
        )
        top = sorted(unknown, key=lambda item: -item[1])[:10]
        if top:
            lines.append("  нет в справочнике: "
                         + ", ".join(f"{model} ({count})" for model, count in top))

    try:
        from services.etrn.profile import all_profiles

        profiles = all_profiles()
        empty_phone = sum(
            1 for profile in profiles.values()
            if not str(profile.get("phone") or "").strip()
        )
        lines.append(f"свои организации: {len(profiles)}, без телефона {empty_phone}")
    except Exception as exc:  # noqa: BLE001
        lines.append(f"профили: не прочитаны ({type(exc).__name__})")

    return lines


# ─────────────────────────────────────────────────────────────
# Раздел 2: синтетическая сборка
# ─────────────────────────────────────────────────────────────

def _party(kind: str, with_phone: bool, with_email: bool) -> dict:
    is_ip = kind == "ip"
    party = {
        "name": "ИП Иванов Иван Иванович" if is_ip else 'ООО "Тест"',
        "inn": "770123456005" if is_ip else "7701234560",
        "kpp": "" if is_ip else "770101001",
        "ogrn": "304500116000016" if is_ip else "1027700132195",
        "entity_type": "ИП" if is_ip else "ООО",
        "address": {
            "postal_code": "105064", "region_code": "77", "city": "Москва",
            "street": "ул Тестовая", "house": "1",
        },
    }
    if with_phone:
        party["phone"] = "+79001234567"
    if with_email:
        party["email"] = "test@example.ru"
    return party


def _scenario(options: dict) -> dict:
    """Собирает данные Т1 из набора вариантов."""
    kind = options["kind"]
    address_text = options["address"] == "text"
    vehicle = {
        "plate": options["plate"],
        "brand": "Тестовая модель",
        "type": "Седельный тягач",
        "capacity": "18",
        "volume": "99",
        "owner_type": options["owner_type"],
    }
    if options["owner_type"] in ("3", "4"):
        vehicle["lease"] = {
            "doc_name": "Договор аренды транспортного средства",
            "number": "1", "date": "01.01.2026", "inn": "7701234560",
        }
    data = {
        "document": {
            "number": "ТЛ-1", "date": "01.12.2026",
            "order_number": "1", "order_date": "01.12.2026",
        },
        "sender": _party(kind, options["phone"], options["email"]),
        "customer": dict(
            _party("ooo", True, False),
            basis={"doc_name": "заявка", "number": "1", "date": "01.12.2026"},
        ),
        "consignee": _party("ooo", True, False),
        "carrier": _party("ip" if options["carrier_ip"] else "ooo", True, False),
        "driver": {
            "fio": "Иванов Иван Иванович", "birth_date": "01.01.1990",
            "license_series": "1234", "license_number": "567890",
            "license_issue_date": "01.01.2020", "phone": "+79001112233",
        },
        "vehicle": vehicle,
        "cargo": {"items": [{
            "name": "Тестовое авто", "places": 1,
            "mass": "1600" if options["mass"] else "",
        }]},
        "loading": {
            "datetime": "01.12.2026", "time": "10:00", "timezone": "+03:00",
            "arrive": "01.12.2026",
            "address": {
                "postal_code": "141870", "region_code": "50",
                "settlement": "с. Белый Раст", "house": "влд. 112",
            },
        },
        "signer": {"fio": "Иванов Иван Иванович", "position": "Директор"},
    }
    if options["trailer"]:
        data["trailer"] = {
            "plate": "АВ123477", "brand": "Тестовый прицеп",
            "type": "Специальный полуприцеп", "capacity": "20", "volume": "110",
            "owner_type": "1",
        }
    if address_text:
        for key in ("sender", "customer", "consignee", "carrier"):
            data[key]["address"] = {"text": "г Москва, ул Тестовая, д 1"}
    return data


def audit_build(count_limit: int = 0) -> tuple:
    """Прогоняет матрицу сценариев и возвращает (ошибки, всего)."""
    from core.etrn import build_xml, validate, validate_bytes

    variants = {
        "kind": ("ooo", "ip"),
        "address": ("structure", "text"),
        "phone": (True, False),
        "email": (False, True),
        "trailer": (True, False),
        "carrier_ip": (True, False),
        "owner_type": ("1", "3", "4"),
        "mass": (True, False),
        "plate": ("А123ВС77", "Н 658 РВ 790"),
    }
    keys = list(variants)
    problems = {}
    total = 0
    for values in itertools.product(*(variants[key] for key in keys)):
        options = dict(zip(keys, values))
        total += 1
        data = _scenario(options)
        # Сценарий без массы проверяет, что validate это ловит: ошибка
        # валидации здесь ожидаема, а не дефект формата.
        expect_mass_problem = not options["mass"]
        expect_phone_problem = not options["phone"]
        failure = None
        try:
            payload = build_xml(data)
        except Exception as exc:  # noqa: BLE001 — это и есть предмет аудита
            message = str(exc)
            if expect_mass_problem and "масса" in message:
                continue
            if expect_phone_problem and "телефон" in message:
                continue
            failure = f"сборка упала: {type(exc).__name__}: {message}"
        else:
            issues = validate(data)
            if issues:
                if expect_mass_problem and all("масса" in i for i in issues):
                    continue
                if expect_phone_problem and all("телефон" in i for i in issues):
                    continue
                for issue in issues:
                    problems.setdefault(issue, set()).add(str(options))
                failure = "; ".join(issues[:2])
            else:
                if expect_mass_problem:
                    problems.setdefault(
                        "ожидалась ошибка «нет массы», но файл собрался", set()
                    ).add(str(options))
                    continue
                schema = validate_bytes(payload)
                if schema:
                    failure = schema[0][:120]
                    for issue in schema:
                        problems.setdefault(f"XSD: {issue[:100]}", set()).add(
                            str(options)
                        )
        if failure and not problems:
            problems.setdefault(failure[:120], set()).add(str(options))
        if count_limit and total >= count_limit:
            break
    return problems, total


def _print_build(problems: dict, total: int) -> int:
    print(f"\n=== Синтетическая сборка: {total} сценариев ===")
    if not problems:
        print("ошибок нет: все варианты проходят validate и XSD")
        return 0
    print(f"классов ошибок: {len(problems)}")
    for message, options in sorted(problems.items(), key=lambda item: -len(item[1])):
        print(f"  [{len(options):3d}] {message}")
        example = sorted(options)[0]
        print(f"        пример: {example}")
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Аудит формирования ЭТрН")
    parser.add_argument("--data", action="store_true", help="только данные базы")
    parser.add_argument("--build", action="store_true", help="только сборка")
    parser.add_argument(
        "--report", default="", help="куда записать отчёт (по умолчанию stdout)",
    )
    args = parser.parse_args()
    run_data = args.data or not args.build
    run_build = args.build or not args.data

    # Отчёт пишем в файл: консоль Windows портит кириллицу, а читать
    # результат аудита должен человек.
    lines = []
    if run_data:
        lines.append("=== Данные рабочей базы ===")
        lines.extend(f"  {line}" for line in audit_data())
    code = 0
    if run_build:
        problems, total = audit_build()
        lines.append(f"\n=== Синтетическая сборка: {total} сценариев ===")
        if not problems:
            lines.append("ошибок нет: все варианты проходят validate и XSD")
        else:
            code = 1
            lines.append(f"классов ошибок: {len(problems)}")
            for message, options in sorted(
                problems.items(), key=lambda item: -len(item[1])
            ):
                lines.append(f"  [{len(options):3d}] {message}")
                lines.append(f"        пример: {sorted(options)[0]}")

    text = "\n".join(lines)
    if args.report:
        with open(args.report, "w", encoding="utf-8", errors="strict") as handle:
            handle.write(text + "\n")
        print(f"отчёт записан: {args.report}")
    else:
        print(text)
    return code


if __name__ == "__main__":
    sys.exit(main())
