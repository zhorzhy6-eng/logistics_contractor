#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Массовое обогащение справочника мест погрузки/выгрузки данными DaData.

Что делает
----------
Берёт записи `address_book` и для каждой спрашивает DaData:

  * адрес → индекс, регион с кодом, район, населённый пункт, улица, дом,
    корпус, ГАР, часовой пояс, координаты;
  * организацию (по ИНН, иначе по наименованию) → КПП, ОГРН, телефон,
    e-mail, статус.

Данные пишутся в колонки «обогащения» (db/crud/addresses.py::ENRICH_COLUMNS).
Графы договора — наименование, город, адрес — НЕ меняются: составитель
договора не заметит, что справочник обогащён.

Запуск
------
    python tools/enrich_address_book.py                  # только отчёт (dry-run)
    python tools/enrich_address_book.py --limit 5        # проба на пяти записях
    python tools/enrich_address_book.py --apply          # запись в базу (с бэкапом)

Перед записью делается резервная копия базы (VACUUM INTO). Лимит DaData —
10 000 запросов в день; на запись уходит 1–2 запроса (адрес + организация),
поэтому полный справочник (~600 записей) расходует около 1200 запросов.

В отчёт на экран попадают адреса и наименования — это данные оператора,
но в журнал (logs/) ничего не пишется: правило «логи без ПДн».
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from typing import Dict, List

#: Корень проекта в sys.path: скрипт запускают как `python tools/enrich_address_book.py`,
#: и без этого `import core`/`import db` не находятся (как в tools/normalize_organizations.py).
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from core.security import backup_database  # noqa: E402
from db import database as db_facade  # noqa: E402
from infrastructure.api.dadata import DadataClient  # noqa: E402
from services.enrich_address import enrich_record  # noqa: E402

logger = logging.getLogger("tools.enrich_address_book")

#: Виды точек справочника.
POINT_TYPES = ("loading", "unloading")

#: Подписи видов точек для отчёта.
POINT_LABELS = {"loading": "погрузки", "unloading": "выгрузки"}

#: Размер страницы при чтении справочника.
PAGE_SIZE = 200


def all_records(point_type: str, limit: int = 0) -> List[Dict]:
    """Все записи вида точки (или первые ``limit``)."""
    total = db_facade.count_addresses(point_type)
    if limit:
        total = min(total, limit)
    records: List[Dict] = []
    offset = 0
    while len(records) < total:
        chunk = db_facade.get_addresses(point_type, limit=PAGE_SIZE, offset=offset)
        if not chunk:
            break
        records.extend(chunk)
        offset += len(chunk)
    return records[:total]


def _print_progress(done: int, total: int, written: int) -> None:
    percent = (done * 100 // total) if total else 100
    print(f"  {done}/{total} ({percent}%), заполнено полей: {written}",
          flush=True)


def run(args: argparse.Namespace) -> int:
    """Основной сценарий. Возвращает код выхода."""
    if args.db:
        db_facade.DB_PATH = args.db

    try:
        client = DadataClient()
    except ValueError as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 2

    db_path = args.db or db_facade.DB_PATH
    print(f"База: {db_path}")
    print(f"Режим: {'ЗАПИСЬ' if args.apply else 'только отчёт (dry-run)'}")
    print(f"Перезапись заполненного: {'да' if args.overwrite else 'нет'}")
    print()

    if args.apply:
        backup = backup_database(db_path, reason="enrich_address_book")
        print(f"Резервная копия: {backup or 'не создана (проверьте права)'}")
        print()

    point_types = POINT_TYPES if args.point_type == "both" else (args.point_type,)

    totals = {
        "records": 0, "with_address": 0, "with_party": 0,
        "written": 0, "skipped": 0, "failed": 0,
    }
    misses: List[str] = []

    for point_type in point_types:
        records = all_records(point_type, args.limit)
        if not records:
            continue
        label = POINT_LABELS.get(point_type, point_type)
        print(f"Места {label}: записей {len(records)}")
        for index, record in enumerate(records, start=1):
            totals["records"] += 1
            try:
                result = enrich_record(
                    client, record, overwrite=args.overwrite
                )
            except Exception as exc:  # noqa: BLE001 — скрипт не должен падать
                totals["failed"] += 1
                logger.warning("Запись %s: ошибка %s", record.get("id"),
                               type(exc).__name__)
                misses.append(f"[{record.get('id')}] ошибка: {type(exc).__name__}")
                continue

            values = result["values"]
            if "postal_code" in values or "region_code" in values:
                totals["with_address"] += 1
            if "salon_kpp" in values or "salon_ogrn" in values:
                totals["with_party"] += 1
            totals["skipped"] += len(result["skipped"])

            if result["notes"]:
                misses.append(
                    f"[{record.get('id')}] {record.get('address', '')}: "
                    + "; ".join(result["notes"])
                )

            if args.apply and values:
                if db_facade.set_address_details(record["id"], values):
                    totals["written"] += len(values)
                else:
                    totals["failed"] += 1

            if index % 50 == 0 or index == len(records):
                _print_progress(index, len(records), totals["written"])
            if args.pause:
                import time

                time.sleep(args.pause)
        print()

    print("-" * 60)
    print(f"Записей обработано:      {totals['records']}")
    print(f"Найден адрес:            {totals['with_address']}")
    print(f"Найдена организация:     {totals['with_party']}")
    print(f"Полей записано:          {totals['written']}")
    print(f"Оставлено прежними:      {totals['skipped']}")
    print(f"Ошибок:                  {totals['failed']}")
    if not args.apply:
        print("Это dry-run: база НЕ изменена. Для записи добавьте --apply.")

    if misses:
        print()
        print(f"Не обогащено / замечания ({len(misses)}):")
        for line in misses[:args.show_misses]:
            print("  " + line)
        if len(misses) > args.show_misses:
            print(f"  ... еще {len(misses) - args.show_misses}")

    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Обогащение справочника адресов данными DaData (ЭТрН)."
    )
    parser.add_argument(
        "--apply", action="store_true",
        help="записать найденное в базу (без флага — только отчёт)",
    )
    parser.add_argument(
        "--overwrite", action="store_true",
        help="перезаписывать уже заполненные поля (по умолчанию — не трогать)",
    )
    parser.add_argument(
        "--point-type", choices=POINT_TYPES + ("both",), default="both",
        help="какие точки обрабатывать (по умолчанию оба вида)",
    )
    parser.add_argument(
        "--limit", type=int, default=0,
        help="обработать не больше N записей каждого вида (0 — все)",
    )
    parser.add_argument(
        "--db", default="", help="путь к базе (по умолчанию рабочая)",
    )
    parser.add_argument(
        "--pause", type=float, default=0.0,
        help="пауза между записями, секунды",
    )
    parser.add_argument(
        "--show-misses", type=int, default=25,
        help="сколько замечаний показать (по умолчанию 25)",
    )
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
