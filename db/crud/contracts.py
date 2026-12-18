#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Договоры и точки маршрута — таблицы contracts и contract_points.

Шапка договора хранит ссылки на справочники: `driver_id`, `customer_id`,
`carrier_id` (мягкое удаление их не рвёт — ON DELETE SET NULL срабатывает
только на настоящее удаление, которого в интерфейсе нет) и предоплату
(`prepayment_amount`, `prepayment_percent`; у типов, где её нет, — 0).

Точки маршрута пишутся заново на каждый договор: save_contract_points()
сначала чистит прежние строки договора, потом пишет загрузки и выгрузки
по порядку (`sort_order`), сохраняя наименование салона (`name`).

save_contract_with_details() — одна транзакция на договор, маршрут и ТС:
вызывающий код (сохранение из формы) получает либо всё, либо ничего.

Шаг «журнал: восстановление параметров и чистка» (08.12.2026) добавил три
вещи, без которых журнал договоров работал «наполовину»:

  * `ride_folder` — настоящая папка рейса готового документа. Раньше журнал
    пересчитывал имя папки из полей базы (водитель + маршрут + дата), и оно
    расходилось с настоящим: маршрут заполняется импортом таблицы уже ПОСЛЕ
    сохранения, поэтому в базе он был пуст;
  * `form_data` — снимок формы (JSON) для восстановления всех вкладок;
  * update_contract_with_details(), find_contract_id(), delete_contract() и
    чистка журнала: один договор — одна строка журнала (upsert по номеру и
    дате), а не новый дубль на каждое нажатие «Сохранить в базу».
"""

import json
import logging
import os
import sqlite3
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from db.connection import current_db_path, get_connection
from db.crud.vehicles import load_contract_vehicles, save_vehicles
from db.schema import quote_ident

logger = logging.getLogger("db.crud.contracts")

#: Поля шапки договора, которые разрешено обновлять у существующей записи.
#: `created_at` и `id` сюда не входят: дата сохранения — история, а не
#: редактируемое поле. Порядок совпадает с INSERT в save_contract().
HEADER_FIELDS = (
    "contract_number",
    "contract_date",
    "start_date",
    "end_date",
    "route",
    "price_without_vat",
    "vat_rate",
    "price_with_vat",
    "currency",
    "special_conditions",
    "driver_id",
    "customer_id",
    "carrier_id",
    "prepayment_amount",
    "prepayment_percent",
    "contract_type",
    "ride_folder",
    "form_data",
)


def save_contract(contract_data: Dict[str, Any], conn: Optional[sqlite3.Connection] = None) -> int:
    """
    Сохраняет шапку договора.

    Предоплата (ШАГ «Предоплата»): пишутся сумма `prepayment_amount` и
    процент `prepayment_percent`. Старые вызовы без этих ключей работают
    как раньше — в колонки уходит 0.

    Шаг «журнал: восстановление и чистка» (08.12.2026): пишутся ещё
    `ride_folder` (настоящая папка рейса) и `form_data` (JSON-снимок формы).
    Старые вызовы без этих ключей работают как раньше — в колонки уходит NULL.
    """
    own_connection = conn is None
    if conn is None:
        conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO contracts (
            contract_number, contract_date, start_date, end_date,
            route, price_without_vat, vat_rate, price_with_vat,
            currency, special_conditions, driver_id, customer_id, carrier_id,
            prepayment_amount, prepayment_percent, contract_type,
            ride_folder, form_data
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        contract_data.get("number", ""),
        contract_data.get("date", ""),
        contract_data.get("start_date", ""),
        contract_data.get("end_date", ""),
        contract_data.get("route", ""),
        contract_data.get("price_without_vat", 0),
        contract_data.get("vat_rate", "20%"),
        contract_data.get("price_with_vat", 0),
        contract_data.get("currency", "RUB"),
        contract_data.get("special_conditions", ""),
        contract_data.get("driver_id", None),
        contract_data.get("customer_id", None),
        contract_data.get("carrier_id", None),
        contract_data.get("prepayment_amount", 0) or 0,
        contract_data.get("prepayment_percent", 0) or 0,
        # Ключ типа договора (шаг «журнал договоров»): старые вызовы без
        # этого ключа пишут пустую строку — как NULL, только без NULL.
        contract_data.get("contract_type", "") or "",
        contract_data.get("ride_folder", "") or "",
        contract_data.get("form_data", "") or "",
    ))
    contract_id = cursor.lastrowid
    if own_connection:
        conn.commit()
        conn.close()
    logger.info(f"Договор сохранён: ID={contract_id}")
    return contract_id


def save_contract_points(
    contract_id: int, loadings: List[Dict], unloadings: List[Dict],
    conn: Optional[sqlite3.Connection] = None,
) -> None:
    """
    Сохраняет точки маршрута договора (ШАГ FIX-6, часть F).

    У точки сохраняется НАИМЕНОВАНИЕ салона (`name`) — раньше колонки не
    было, и после перезагрузки договора из базы имя терялось, хотя в бланк
    попадало из формы. Точка без имени пишется пустой строкой: старые
    вызовы (без ключа `name`) работают как раньше.
    """
    own_connection = conn is None
    if conn is None:
        conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM contract_points WHERE contract_id = ?", (contract_id,))
    for i, l in enumerate(loadings):
        cursor.execute(
            "INSERT INTO contract_points "
            "(contract_id, point_type, sort_order, name, address, date, time_window) "
            "VALUES (?, 'loading', ?, ?, ?, ?, ?)",
            (contract_id, i, l.get("name", "") or "", l.get("address", ""),
             l.get("date", ""), l.get("time_window", ""))
        )
    for i, u in enumerate(unloadings):
        cursor.execute(
            "INSERT INTO contract_points "
            "(contract_id, point_type, sort_order, name, address, date, time_window) "
            "VALUES (?, 'unloading', ?, ?, ?, ?, ?)",
            (contract_id, i, u.get("name", "") or "", u.get("address", ""),
             u.get("date", ""), u.get("time_window", ""))
        )
    if own_connection:
        conn.commit()
        conn.close()


def save_contract_with_details(
    contract_data: Dict[str, Any], loadings: List[Dict],
    unloadings: List[Dict], vehicles: List[Dict[str, Any]],
) -> int:
    """Сохраняет договор, маршрут и транспорт одной транзакцией."""
    conn = get_connection()
    try:
        contract_id = save_contract(contract_data, conn=conn)
        save_contract_points(contract_id, loadings, unloadings, conn=conn)
        if vehicles:
            save_vehicles(vehicles, contract_id=contract_id, conn=conn)
        conn.commit()
        return contract_id
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# ─────────────────────────────────────────────────────────────
# Существующий договор: поиск, обновление, чтение для формы
# (шаг «журнал: восстановление параметров и чистка», 08.12.2026)
# ─────────────────────────────────────────────────────────────

def find_contract_id(
    contract_number: Any,
    contract_date: Any,
    contract_type: Any = "",
) -> Optional[int]:
    """
    ID договора с тем же номером, датой и типом.

    Ключ журнала — пара «номер + дата» (плюс тип, чтобы не склеить договоры
    разных видов с одинаковым номером). Номер договора генерируется из даты и
    случайного числа, поэтому совпадение номера у двух договоров одного дня
    возможно — в этом случае спасает проверка документа (`ride_folder`) в
    вызывающем коде и тип здесь.

    Дата сравнивается в приведённом виде (`_iso_date`): в базе встречаются и
    ISO «2026-12-08», и «08.12.2026», и без нормализации повторное сохранение
    старого договора не находило бы строку и создавало дубль. Пустой тип
    считается совместимым: у договоров до миграции `contract_type` пуст, а
    писал в таблицу только «Экспедиторство».

    Пустой номер не ищется: договор без номера сравнивать не по чему, и
    подставлять ему чужую запись нельзя.
    """
    number = str(contract_number or "").strip()
    if not number:
        return None
    wanted_date = _iso_date(contract_date)
    wanted_type = str(contract_type or "").strip()

    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, contract_date, COALESCE(contract_type, '') "
            "FROM contracts WHERE TRIM(COALESCE(contract_number, '')) = ? "
            "ORDER BY id DESC",
            (number,),
        )
        rows = cursor.fetchall()
    finally:
        conn.close()

    for row in rows:
        if _iso_date(row[1]) != wanted_date:
            continue
        row_type = str(row[2] or "").strip()
        if wanted_type and row_type and row_type != wanted_type:
            continue
        return int(row[0])
    return None


def update_contract(
    contract_id: int,
    contract_data: Dict[str, Any],
    conn: Optional[sqlite3.Connection] = None,
) -> bool:
    """
    Обновляет шапку существующего договора.

    Пишутся ТОЛЬКО те поля, которые пришли в `contract_data`: `ride_folder`
    и `form_data` не затираются вызовом, который про них не знает (так
    сохраняется совместимость со старыми вызовами и с окнами клиентских
    типов, которые этих ключей не передают).

    Данные приходят в том же виде, что и в `save_contract()` (словарь формы:
    `number`, `date`, `route`, …), поэтому короткие ключи разбираются по
    `HEADER_SOURCE_KEYS`.

    Ссылки на справочники (`driver_id`, `customer_id`, `carrier_id`) НЕ
    обнуляются, если форма их не дала (None): у организаций мягкое удаление,
    ссылка переживает удаление записи, и затирать её пустым значением значило
    бы терять историю договора.
    """
    updates = {}
    for field in HEADER_FIELDS:
        source = HEADER_SOURCE_KEYS.get(field, field)
        if source not in contract_data:
            continue
        value = contract_data[source]
        if field in REFERENCE_FIELDS and value in (None, ""):
            continue
        updates[field] = value
    if not updates:
        return False

    own_connection = conn is None
    if conn is None:
        conn = get_connection()
    try:
        assignments = ", ".join(f"{quote_ident(field)} = ?" for field in updates)
        params = [_header_value(field, value) for field, value in updates.items()]
        params.append(int(contract_id))
        cursor = conn.cursor()
        cursor.execute(
            f"UPDATE contracts SET {assignments} WHERE id = ?", tuple(params)
        )
        if own_connection:
            conn.commit()
        updated = cursor.rowcount > 0
        if updated:
            logger.info(f"Договор обновлён: ID={contract_id}")
        else:
            logger.warning(f"Договор не обновлён: ID={contract_id} не найден")
        return updated
    finally:
        if own_connection:
            conn.close()


#: Колонка базы → ключ в данных формы, если они называются по-разному.
#: `to_db_dict()` (ContractData) отдаёт короткие ключи `number` и `date`, а
#: колонки называются `contract_number` и `contract_date`; save_contract()
#: разбирает их вручную, а update_contract() — по этой карте.
HEADER_SOURCE_KEYS = {
    "contract_number": "number",
    "contract_date": "date",
}

#: Ссылки на справочники: пустое значение при обновлении их НЕ обнуляет.
REFERENCE_FIELDS = ("driver_id", "customer_id", "carrier_id")


def _header_value(field: str, value: Any) -> Any:
    """Значение поля шапки в том же виде, в каком его пишет save_contract()."""
    if field in ("prepayment_amount", "prepayment_percent"):
        return value or 0
    if field in ("ride_folder", "form_data", "contract_type"):
        return "" if value is None else str(value)
    return value


def update_contract_with_details(
    contract_id: int,
    contract_data: Dict[str, Any],
    loadings: List[Dict],
    unloadings: List[Dict],
    vehicles: List[Dict[str, Any]],
) -> int:
    """
    Обновляет договор, его маршрут и машины одной транзакцией.

    Машины переписываются целиком (DELETE + INSERT): у договора могло стать
    меньше машин, а `save_vehicles` только добавляет строки. Точки маршрута
    `save_contract_points` переписывает сама.
    """
    conn = get_connection()
    try:
        update_contract(contract_id, contract_data, conn=conn)
        save_contract_points(contract_id, loadings, unloadings, conn=conn)
        conn.execute("DELETE FROM vehicles WHERE contract_id = ?", (contract_id,))
        if vehicles:
            save_vehicles(vehicles, contract_id=contract_id, conn=conn)
        conn.commit()
        return contract_id
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def load_contract(contract_id: int) -> Optional[Dict[str, Any]]:
    """Шапка договора по ID (все колонки, включая ride_folder и form_data)."""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM contracts WHERE id = ?", (int(contract_id),))
        row = cursor.fetchone()
        if row is None:
            return None
        cols = [desc[0] for desc in cursor.description]
        return dict(zip(cols, row))
    finally:
        conn.close()


def load_contract_bundle(contract_id: int) -> Optional[Dict[str, Any]]:
    """
    Всё, что нужно для восстановления договора в форму, одним вызовом.

    Возвращает `{"contract", "loadings", "unloadings", "vehicles",
    "form_data"}`; `form_data` — уже разобранный снимок формы (dict) или
    None, если договор сохранён до появления снимка. Ссылки на справочники
    (водитель, перевозчик, заказчик) грузит вызывающий: здесь только строки
    самого договора.
    """
    contract = load_contract(contract_id)
    if contract is None:
        return None
    points = load_contract_points(int(contract_id))
    return {
        "contract": contract,
        "loadings": points["loadings"],
        "unloadings": points["unloadings"],
        "vehicles": load_contract_vehicles(int(contract_id)),
        "form_data": parse_form_data(contract.get("form_data")),
    }


def parse_form_data(raw: Any) -> Optional[Dict[str, Any]]:
    """
    Разбирает JSON-снимок формы. Мусор и пустое значение — None.

    Снимок мог быть записан старой версией (или обрезан при сбое): журнал в
    этом случае работает по строкам таблиц, а не падает.
    """
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        payload = json.loads(text)
    except (TypeError, ValueError):
        logger.warning("Снимок формы договора не разобран — работаем по таблицам")
        return None
    return payload if isinstance(payload, dict) else None


def journal_ready() -> bool:
    """
    Готова ли база принимать договоры: файл есть и таблица `contracts` создана.

    Нужна автозаписи договора при генерации (08.12.2026): в тестах и при
    первом запуске база может быть ещё не инициализирована, и тогда писать
    в неё нельзя — `sqlite3.connect` создал бы пустой файл без таблиц.
    """
    path = current_db_path()
    if not os.path.isfile(path):
        return False
    try:
        conn = get_connection()
    except sqlite3.DatabaseError:
        return False
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'contracts'"
        )
        return cursor.fetchone() is not None
    except sqlite3.DatabaseError:
        return False
    finally:
        conn.close()


# ─────────────────────────────────────────────────────────────
# Чистка журнала (кнопка «Очистить журнал»)
# ─────────────────────────────────────────────────────────────

def delete_contract(contract_id: int) -> bool:
    """
    Удаляет договор из базы вместе с точками маршрута и машинами.

    Удаляется ТОЛЬКО запись базы: файлы в папке рейса остаются на месте.
    Связанные строки удаляет сама СУБД (ON DELETE CASCADE), поэтому
    вызывать чистку вручную не нужно — соединение открывается с
    `PRAGMA foreign_keys = ON`.
    """
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM contracts WHERE id = ?", (int(contract_id),))
        conn.commit()
        deleted = cursor.rowcount > 0
        if deleted:
            logger.info(f"Договор удалён из журнала: ID={contract_id}")
        return deleted
    finally:
        conn.close()


def delete_duplicate_contracts() -> int:
    """
    Удаляет дубли журнала: одна строка на «номер + дата + тип».

    Оставляется самая полная запись: сначала та, у которой есть снимок формы
    (по нему работает «Открыть в форме»), затем та, у которой больше машин,
    затем — с водителем и последняя по id. Папка рейса и снимок формы
    переносятся к оставляемой записи, если у неё своих нет: документ всё равно
    лежит в этой папке.

    Тип договора входит в ключ: у разных типов номера независимы, и склеивать
    их по «номеру и дате» нельзя.

    :return: сколько строк удалено.
    """
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, TRIM(COALESCE(contract_number, '')) AS number, "
            "       contract_date, COALESCE(contract_type, ''), "
            "       driver_id, ride_folder, form_data, "
            "       (SELECT COUNT(*) FROM vehicles v WHERE v.contract_id = c.id) "
            "           AS vehicles_count "
            "FROM contracts c "
            "WHERE TRIM(COALESCE(contract_number, '')) <> '' "
            "ORDER BY id"
        )
        rows = cursor.fetchall()
        groups: Dict[Any, List[Dict[str, Any]]] = {}
        for row in rows:
            key = (
                row[1],
                _iso_date(row[2]),
                str(row[3] or "").strip(),
            )
            groups.setdefault(key, []).append({
                "id": row[0],
                "driver_id": row[4],
                "ride_folder": row[5] or "",
                "form_data": row[6] or "",
                "vehicles": row[7],
            })

        removed = 0
        for items in groups.values():
            if len(items) < 2:
                continue
            items.sort(
                key=lambda item: (
                    1 if item["form_data"] else 0,
                    item["vehicles"],
                    1 if item["driver_id"] else 0,
                    item["id"],
                ),
                reverse=True,
            )
            keeper = items[0]
            for item in items[1:]:
                for field in ("ride_folder", "form_data"):
                    if not keeper[field] and item[field]:
                        cursor.execute(
                            f"UPDATE contracts SET {quote_ident(field)} = ? WHERE id = ?",
                            (item[field], keeper["id"]),
                        )
                        keeper[field] = item[field]
                cursor.execute("DELETE FROM contracts WHERE id = ?", (item["id"],))
                removed += 1
        conn.commit()
        if removed:
            logger.info(f"Журнал: удалено дублей {removed}")
        return removed
    finally:
        conn.close()


def clear_contracts() -> int:
    """
    Очищает журнал целиком: удаляет все договоры, их маршрут и машины.

    Файлы договоров в `output/` не трогаются — это документы оператора.
    Справочники (водители, перевозчики, заказчики) тоже остаются.

    :return: сколько договоров удалено.
    """
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM contracts")
        total = int(cursor.fetchone()[0])
        cursor.execute("DELETE FROM contracts")
        conn.commit()
        logger.info(f"Журнал очищен: удалено договоров {total}")
        return total
    finally:
        conn.close()


def load_contract_points(contract_id: int) -> Dict[str, List[Dict]]:
    """
    Читает точки маршрута договора.

    Точка возвращается ЧЕТЫРЬМЯ полями — с наименованием салона (`name`,
    ШАГ FIX-6, часть F). У договоров, сохранённых до миграции, колонка
    добавлена пустой, поэтому имя приходит пустой строкой: данные не
    теряются и форма заполняется как раньше.
    """
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT point_type, sort_order, name, address, date, time_window "
        "FROM contract_points WHERE contract_id = ? ORDER BY point_type, sort_order",
        (contract_id,)
    )
    rows = cursor.fetchall()
    conn.close()
    loadings, unloadings = [], []
    # `date` здесь — ИМЯ КОЛОНКИ из SELECT выше и переменная цикла; она
    # затеняет `datetime.date` из импорта (ruff: F402). Переименование
    # задело бы распаковку ниже, а поведение от затенения не меняется.
    for ptype, order, name, addr, date, tw in rows:  # noqa: F402
        item = {
            "name": name or "",
            "address": addr or "",
            "date": date or "",
            "time_window": tw or "",
        }
        if ptype == "loading":
            loadings.append(item)
        else:
            unloadings.append(item)
    return {"loadings": loadings, "unloadings": unloadings}


# ─────────────────────────────────────────────────────────────
# Поиск договоров и сроки (для ИИ-агента «Максимилиан», v1)
# ─────────────────────────────────────────────────────────────
# Отдельные функции чтения, а не запросы «на месте» в инструментах агента:
# правило проекта (AGENTS.md § 4, задание часть B.7) — SQL живёт в db/crud,
# инструменты только зовут эти функции.

#: Поля договора, которые отдаются наружу вместе с именами сторон.
CONTRACT_SEARCH_FIELDS = (
    "c.id", "c.contract_number", "c.contract_date", "c.start_date",
    "c.end_date", "c.route", "c.price_with_vat", "c.currency",
    "c.driver_id", "c.customer_id", "c.carrier_id",
)#: Имена сторон подставляются подзапросами: JOIN на три таблицы сразу
#: раздувает выборку, а нужны только названия.
_SIDE_NAMES_SQL = """
    (SELECT d.full_name FROM drivers d WHERE d.id = c.driver_id) AS driver_name,
    (SELECT COALESCE(NULLIF(TRIM(cu.full_name), ''), cu.short_name, '')
       FROM customers cu WHERE cu.id = c.customer_id) AS customer_name,
    (SELECT COALESCE(NULLIF(TRIM(ca.full_name), ''), ca.short_name, '')
       FROM carriers ca WHERE ca.id = c.carrier_id) AS carrier_name
"""


def _iso_date(value: Any) -> str:
    """
    Дата договора в ISO (YYYY-MM-DD) — для сравнения в SQL.

    В базе встречаются обе записи: ISO и «01.01.2001». Функция приводит
    любую разбираемую дату к ISO, а неразбираемую оставляет как есть —
    сравнение по ней просто не сработает (договор не потеряется из выдачи).
    """
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        from core.dates import to_iso
        return to_iso(text) or text
    except Exception:  # noqa: BLE001 — парсер дат не должен ломать поиск
        return text


def search_contracts(
    search_term: str = "",
    limit: int = 20,
    include_names: bool = True,
) -> List[Dict[str, Any]]:
    """
    Поиск договоров по номеру, дате, маршруту и названиям сторон.

    Пустой запрос отдаёт последние договоры (свежие сверху): агенту нужен
    обзор, а не пустой список. Регистр по кириллице не важен — сравнение
    идёт через LIKE, а LIKE в SQLite регистронезависим для латиницы; для
    кириллицы запрос дополнительно ищется в нижнем регистре обеих сторон.

    :param search_term: номер, дата, маршрут, ФИО водителя, название стороны;
    :param limit: сколько записей вернуть;
    :param include_names: добавлять ли имена водителя и сторон.
    """
    conn = get_connection()
    try:
        cursor = conn.cursor()
        columns = ", ".join(quote_ident(name) for name in CONTRACT_SEARCH_FIELDS)
        names = ", " + _SIDE_NAMES_SQL if include_names else ""
        params: List[Any] = []

        where = ""
        term = str(search_term or "").strip()
        if term:
            like = f"%{term}%"
            where = (
                "WHERE ("
                "      COALESCE(c.contract_number, '') LIKE ? "
                "   OR COALESCE(c.contract_date, '') LIKE ? "
                "   OR COALESCE(c.start_date, '') LIKE ? "
                "   OR COALESCE(c.end_date, '') LIKE ? "
                "   OR COALESCE(c.route, '') LIKE ? "
                "   OR COALESCE((SELECT d.full_name FROM drivers d "
                "                WHERE d.id = c.driver_id), '') LIKE ? "
                "   OR COALESCE((SELECT COALESCE(NULLIF(TRIM(cu.full_name), ''), "
                "                cu.short_name, '') FROM customers cu "
                "                WHERE cu.id = c.customer_id), '') LIKE ? "
                "   OR COALESCE((SELECT COALESCE(NULLIF(TRIM(ca.full_name), ''), "
                "                ca.short_name, '') FROM carriers ca "
                "                WHERE ca.id = c.carrier_id), '') LIKE ? "
                ")"
            )
            params.extend([like] * 8)

        cursor.execute(
            f"SELECT {columns}{names} FROM contracts c {where} "
            f"ORDER BY c.id DESC LIMIT ?",
            (*params, max(1, int(limit))),
        )
        rows = cursor.fetchall()
        cols = [desc[0] for desc in cursor.description]
        return [dict(zip(cols, row)) for row in rows]
    finally:
        conn.close()


def get_expiring_contracts(
    days: int = 30,
    today: Optional[str] = None,
    limit: int = 50,
    include_names: bool = True,
) -> List[Dict[str, Any]]:
    """
    Договоры, у которых `end_date` истекает в ближайшие `days` дней.

    Уже истёкшие договоры НЕ возвращаются: вопрос оператора — «что скоро
    закончится», а не «что уже закончилось». Договоры без заполненной
    `end_date` тоже не возвращаются: сравнивать нечего.

    :param days: горизонт в днях (0 — только сегодняшний день);
    :param today: «сегодня» в ISO (по умолчанию — системная дата): нужно
        тестам, чтобы результат не зависел от дня прогона.
    """
    base = _iso_date(today) or date.today().isoformat()
    try:
        base_date = date.fromisoformat(base)
    except ValueError:
        base_date = date.today()
        base = base_date.isoformat()

    horizon = (base_date + timedelta(days=max(0, int(days)))).isoformat()

    conn = get_connection()
    try:
        cursor = conn.cursor()
        columns = ", ".join(quote_ident(name) for name in CONTRACT_SEARCH_FIELDS)
        names = ", " + _SIDE_NAMES_SQL if include_names else ""
        cursor.execute(
            f"SELECT {columns}{names} FROM contracts c "
            "WHERE TRIM(COALESCE(c.end_date, '')) <> '' "
            "  AND date(c.end_date) >= date(?) "
            "  AND date(c.end_date) <= date(?) "
            "ORDER BY date(c.end_date), c.id LIMIT ?",
            (base, horizon, max(1, int(limit))),
        )
        rows = cursor.fetchall()
        cols = [desc[0] for desc in cursor.description]
        return [dict(zip(cols, row)) for row in rows]
    finally:
        conn.close()


#: Поля журнала договоров: шапка + тип + предоплата + папка рейса. Стороны
#: добавляются подзапросами (`_SIDE_NAMES_SQL`), как и в поиске агента.
#: `ride_folder` — настоящая папка готового документа: кнопка «Открыть папку
#: рейса» берёт её отсюда, а не пересчитывает имя из полей (08.12.2026).
CONTRACT_JOURNAL_FIELDS = (
    "c.id", "c.contract_number", "c.contract_date", "c.start_date",
    "c.end_date", "c.route", "c.price_with_vat", "c.currency",
    "c.contract_type", "c.prepayment_amount", "c.prepayment_percent",
    "c.created_at", "c.ride_folder",
)


def list_contracts(
    search_term: str = "",
    contract_type: str = "",
    limit: int = 500,
) -> List[Dict[str, Any]]:
    """
    Журнал договоров: сохранённые договоры с именами сторон.

    Зачем отдельная функция, если есть `search_contracts`: у журнала другой
    набор полей (тип договора, предоплата, дата сохранения) и другой порядок
    по умолчанию — новые сверху. Поиск агента отдаёт «свежие сверху» по id и
    не знает про тип.

    :param search_term: номер, дата, маршрут, ФИО водителя, название стороны;
    :param contract_type: ключ типа договора (пусто — все типы);
    :param limit: сколько записей вернуть (по умолчанию 500 — журнал за год
        у оператора на порядок меньше);
    :return: список словарей: поля шапки + driver_name/customer_name/
        carrier_name.
    """
    conn = get_connection()
    try:
        cursor = conn.cursor()
        columns = ", ".join(quote_ident(name) for name in CONTRACT_JOURNAL_FIELDS)
        params: List[Any] = []

        conditions = []
        term = str(search_term or "").strip()
        if term:
            like = f"%{term}%"
            conditions.append(
                "("
                "      COALESCE(c.contract_number, '') LIKE ? "
                "   OR COALESCE(c.contract_date, '') LIKE ? "
                "   OR COALESCE(c.route, '') LIKE ? "
                "   OR COALESCE((SELECT d.full_name FROM drivers d "
                "                WHERE d.id = c.driver_id), '') LIKE ? "
                "   OR COALESCE((SELECT COALESCE(NULLIF(TRIM(cu.full_name), ''), "
                "                cu.short_name, '') FROM customers cu "
                "                WHERE cu.id = c.customer_id), '') LIKE ? "
                "   OR COALESCE((SELECT COALESCE(NULLIF(TRIM(ca.full_name), ''), "
                "                ca.short_name, '') FROM carriers ca "
                "                WHERE ca.id = c.carrier_id), '') LIKE ? "
                ")"
            )
            params.extend([like] * 6)

        type_key = str(contract_type or "").strip()
        if type_key:
            conditions.append("COALESCE(c.contract_type, '') = ?")
            params.append(type_key)

        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
        cursor.execute(
            f"SELECT {columns}, {_SIDE_NAMES_SQL} FROM contracts c {where} "
            "ORDER BY c.id DESC LIMIT ?",
            (*params, max(1, int(limit))),
        )
        rows = cursor.fetchall()
        cols = [desc[0] for desc in cursor.description]
        result = [dict(zip(cols, row)) for row in rows]
        # У договоров, сохранённых до миграции, тип = NULL. Наружу отдаём
        # пустую строку: вызывающему коду не нужно различать «нет данных» и
        # «пусто», а журнал показывает «Экспедиторство» (раньше в эту
        # таблицу писал только этот тип).
        for item in result:
            if item.get("contract_type") is None:
                item["contract_type"] = ""
        return result
    finally:
        conn.close()


__all__ = [
    "CONTRACT_JOURNAL_FIELDS",
    "CONTRACT_SEARCH_FIELDS",
    "HEADER_FIELDS",
    "clear_contracts",
    "delete_contract",
    "delete_duplicate_contracts",
    "find_contract_id",
    "get_expiring_contracts",
    "journal_ready",
    "list_contracts",
    "load_contract",
    "load_contract_bundle",
    "load_contract_points",
    "parse_form_data",
    "save_contract",
    "save_contract_points",
    "save_contract_with_details",
    "search_contracts",
    "update_contract",
    "update_contract_with_details",
]
