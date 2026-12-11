# -*- coding: utf-8 -*-
"""
Заказчик по умолчанию: ООО «ДЖЕЙСИСИТИЭС ИНТЕРНЕЙШНЛ ЛОГИСТИКС РУС».

Зачем
-----
Заказчик у нас всегда один — JCS International Logistics Rus (ИНН
9717156897). Раньше селектор заказчика при отсутствии выбора брал первую
запись справочника, и заказчиком оказывалась наша собственная организация
(дефект 11.12.2026, скриншот оператора). Теперь есть:

* ``DEFAULT_CUSTOMER`` — реквизиты из реальных накладных папки «ЭТРН»:
  наименование, ИНН, КПП, адрес, телефон;
* ``ensure_default_customer()`` — гарантирует запись в справочнике
  (при инициализации базы), не создавая дублей;
* ``default_customer_inn()`` — ИНН для приоритетного выбора в селекторе.

Данные сверены по накладным (СвЗак): «129226, вн.тер.г. муниципальный
округ Останкинский, ул. Вильгельма Пика, д 16», телефон +79652882220.
"""

import logging
from typing import Any, Dict, Optional

from db.connection import get_connection
from db.crud.organizations import (
    find_organization_id,
    get_all_organizations,
    save_organization,
)

logger = logging.getLogger("db.crud.default_parties")

#: ИНН заказчика по умолчанию (JCS International Logistics Rus).
DEFAULT_CUSTOMER_INN = "9717156897"

#: Реквизиты заказчика по умолчанию — из накладных СвЗак.
DEFAULT_CUSTOMER: Dict[str, Any] = {
    "full_name": "ООО \"ДЖЕЙСИСИТИЭС ИНТЕРНЕЙШНЛ ЛОГИСТИКС РУС\"",
    "short_name": "ООО \"ДЖЕЙСИСИТИЭС ИНТЕРНЕЙШНЛ ЛОГИСТИКС РУС\"",
    "entity_type": "ООО",
    "inn": DEFAULT_CUSTOMER_INN,
    "kpp": "771701001",
    "legal_address": ("129226, г. Москва, вн.тер.г. муниципальный округ "
                      "Останкинский, ул. Вильгельма Пика, д 16"),
    "phone": "+79652882220",
    "email": "",
}


def default_customer_inn() -> str:
    """ИНН заказчика по умолчанию (для приоритетного выбора в селекторе)."""
    return DEFAULT_CUSTOMER_INN


def find_default_customer() -> Optional[Dict[str, Any]]:
    """Запись заказчика по умолчанию из справочника или None."""
    for record in get_all_organizations(is_carrier=False):
        inn = "".join(ch for ch in str(record.get("inn") or "") if ch.isdigit())
        if inn == DEFAULT_CUSTOMER_INN:
            return dict(record)
    return None


def ensure_default_customer() -> int:
    """
    Гарантирует наличие заказчика по умолчанию в справочнике.

    Если запись с таким ИНН уже есть — возвращает её id и ничего не
    меняет (данные оператора не перезаписываются). Возвращает 0, если
    создать не удалось: инициализация базы не должна падать из-за этого.
    """
    try:
        found = find_default_customer()
        if found and found.get("id"):
            return int(found["id"])
        existing = find_organization_id(DEFAULT_CUSTOMER, is_carrier=False)
        if existing:
            return int(existing)
        return int(save_organization(dict(DEFAULT_CUSTOMER), is_carrier=False))
    except Exception as exc:  # noqa: BLE001 — запуск важнее сида
        logger.warning("Заказчик по умолчанию: %s", type(exc).__name__)
        return 0


def count_organizations(is_carrier: bool = False) -> int:
    """Сколько организаций в справочнике (для диагностики)."""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT COUNT(*) FROM organizations WHERE is_carrier = ?",
            (1 if is_carrier else 0,),
        )
        return int(cursor.fetchone()[0])
    finally:
        conn.close()


__all__ = [
    "DEFAULT_CUSTOMER",
    "DEFAULT_CUSTOMER_INN",
    "count_organizations",
    "default_customer_inn",
    "ensure_default_customer",
    "find_default_customer",
]
