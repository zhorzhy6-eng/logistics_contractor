#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Разовая чистка справочника ЗАКАЗЧИКОВ (09.12.2026).

Повод: заказчик стал селектором на вкладке «Договор», и в списке оказалось
одиннадцать записей на две организации: семь копий ООО «ТЕХНОЛОГИСТИКА», две
копии ИП Хейгетян, четыре технические «МАРКЕРЗАКАЗЧИК» и две разовые
организации (ООО «ЛЕКСА», ООО «СТРИТРАНС»).

Правило чистки:
  * остаются ровно две действующие организации — ООО «ТЕХНОЛОГИСТИКА»
    (ИНН 9709112631) и ИП Хейгетян (ИНН 616610295207);
  * из дублей остаётся самая полная запись, а если на какую-то копию
    ссылается договор — она (ссылка договора не должна осиротеть);
  * всё остальное убирается МЯГКО (`is_deleted = 1`): записи остаются в
    базе, ссылки договоров целы, вернуть можно `restore_organization()`;
  * записи, на которые ссылаются договоры, не удаляются никогда.

По умолчанию — только показать план. Записать: `--apply`.

    python tools/cleanup_customers.py            # план
    python tools/cleanup_customers.py --apply    # почистить
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from db.database import (  # noqa: E402
    delete_organization,
    get_all_organizations,
    get_connection,
)
from ui.customer_selection import (  # noqa: E402
    customer_key, customer_title, digits, name_variants, normalize_name,
    unique_customers,
)

#: Действующие заказчики: ИНН → как называть в отчёте.
KEEP_INNS = {
    "9709112631": "ООО «ТЕХНОЛОГИСТИКА»",
    "616610295207": "ИП Хейгетян Е. В.",
}

#: Слова в наименовании, по которым запись считается технической.
TRASH_MARKERS = ("маркерзаказчик", "маркер заказчик", "тест", "test")


def referenced_customer_ids() -> set:
    """ID заказчиков, на которые ссылаются договоры (их удалять нельзя)."""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT DISTINCT customer_id FROM contracts "
            "WHERE customer_id IS NOT NULL"
        )
        return {int(row[0]) for row in cursor.fetchall() if row[0] is not None}
    finally:
        conn.close()


def is_trash(record) -> bool:
    """Техническая запись: маркер тестов или пустая карточка без реквизитов."""
    name = normalize_name(
        f"{record.get('full_name') or ''} {record.get('short_name') or ''}"
    )
    if any(marker in name for marker in TRASH_MARKERS):
        return True
    return not digits(record.get("inn")) and not name_variants(record)


def plan_cleanup(records, referenced_ids) -> list:
    """
    План чистки: [(запись, «оставить»/«удалить», причина)].

    Дубли одной организации схлопываются: остаётся та, на которую ссылается
    договор, иначе — самая полная (`unique_customers`).
    """
    referenced_ids = set(referenced_ids or ())
    plan = []
    kept_keys = set()

    # 1. Действующие заказчики: по одной записи на организацию.
    for inn, title in KEEP_INNS.items():
        same = [record for record in records if digits(record.get("inn")) == inn]
        if not same:
            continue
        chosen = None
        for record in same:
            if int(record.get("id") or 0) in referenced_ids:
                chosen = record
                break
        if chosen is None:
            chosen = unique_customers(same)[0]
        for record in same:
            if record is chosen:
                plan.append((record, "оставить", f"действующий заказчик: {title}"))
            elif int(record.get("id") or 0) in referenced_ids:
                plan.append((record, "оставить",
                             "на запись ссылается договор"))
            else:
                plan.append((record, "удалить", f"дубль: {title}"))
        kept_keys.add(customer_key(chosen))

    # 2. Остальное: ссылки договоров не трогаем, техническое и разовое — убираем.
    for record in records:
        key = customer_key(record)
        if key and key in kept_keys:
            continue
        if int(record.get("id") or 0) in referenced_ids:
            plan.append((record, "оставить", "на запись ссылается договор"))
            kept_keys.add(key)
            continue
        reason = "техническая запись" if is_trash(record) else "не действующий заказчик"
        plan.append((record, "удалить", reason))

    plan.sort(key=lambda item: (item[1] != "оставить", item[0].get("id") or 0))
    return plan


def _format(record) -> str:
    """Строка отчёта без лишних реквизитов: id, наименование, ИНН."""
    return (
        f"ID={record.get('id')!s:>4}  {customer_title(record)[:52]:<52}  "
        f"ИНН={digits(record.get('inn')) or '—':<12}"
    )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Мягкая чистка справочника заказчиков"
    )
    parser.add_argument("--apply", action="store_true",
                        help="записать изменения (без флага — только план)")
    args = parser.parse_args(argv)

    records = get_all_organizations(is_carrier=False)
    referenced = referenced_customer_ids()
    plan = plan_cleanup(records, referenced)

    to_delete = [record for record, action, _ in plan if action == "удалить"]
    to_keep = [record for record, action, _ in plan if action == "оставить"]

    print(f"Записей в справочнике заказчиков: {len(records)}")
    print(f"Оставить: {len(to_keep)}, убрать (мягко): {len(to_delete)}")
    print()
    for record, action, reason in plan:
        print(f"{action:<8} {_format(record)}  — {reason}")

    if not args.apply:
        print("\nПлан показан. Для записи запустите с --apply")
        return 0

    failed = 0
    for record in to_delete:
        if not delete_organization(int(record["id"]), is_carrier=False):
            failed += 1
            print(f"НЕ УДАЛОСЬ: ID={record.get('id')}")
    print(f"\nУбрано записей: {len(to_delete) - failed}, ошибок: {failed}")
    left = get_all_organizations(is_carrier=False)
    print("Осталось в справочнике:")
    for record in left:
        print(f"  {_format(record)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
