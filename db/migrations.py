#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Миграции схемы базы данных.

Модуль доводит существующую базу до текущей схемы: добавляет недостающие
колонки, индексы, догоняет FTS-индексы и заполняет city у адресов.
Перед изменениями делается резервная копия (VACUUM INTO — см.
core/security.py::backup_database), поэтому бэкап делается ТОЛЬКО когда
миграция действительно нужна (_needs_migration).

Резервное копирование и права на файлы приходят ПАРАМЕТРАМИ из фасада
db/database.py: тесты подменяют их на уровне этого модуля
(tests/conftest.py::isolated_db), и подмена должна действовать.
"""

import logging
import os
import sqlite3
import time
from typing import Callable, Optional

from core import audit
from core.address_utils import extract_city as _extract_city
from core.security import backup_database as _default_backup
from core.security import backup_size_kb
from core.security import restrict_to_current_user as _default_restrict

from db import connection, fts, schema
from db.crud import agent_history, agent_memory
from db.schema import (
    INDEXES,
    SOFT_DELETE_TABLES,
    _column_exists,
    _index_exists,
    _legacy_ddl_ident,
    quote_ident,
)
from db.schema import _table_exists

logger = logging.getLogger("db.migrations")

def _needs_migration(cursor: sqlite3.Cursor) -> bool:
    """
    Нужны ли миграции схемы (Шаг 5 задания по безопасности).

    Перед такими изменениями делается резервная копия базы.
    """
    required_columns = (
        ("drivers", "birth_place"),
        ("drivers", "passport_issuer"),
        ("drivers", "phone"),
        # Привязка водителей к перевозчикам (ШАГ «Привязка водителей
        # к перевозчикам»): основной перевозчик водителя. Перед этой
        # миграцией тоже делается резервная копия базы.
        ("drivers", "default_carrier_id"),
        ("address_book", "city"),
        ("address_book", "salon_name"),
        ("address_book", "salon_code"),
        ("address_book", "salon_inn"),
        ("address_book", "salon_city"),
        # Обогащение записи из DaData (шаг «справочник + DaData»):
        # структурированный адрес и реквизиты организации. Перед этой
        # миграцией тоже делается резервная копия базы.
        ("address_book", "postal_code"),
        ("vehicles", "contract_id"),
        # Данные машины для ЭТрН (шаг «ядро ЭТрН», 06.12.2026): масса и
        # адреса точек. Перед этой миграцией тоже делается резервная копия.
        ("vehicles", "mass"),
        # Справочник складов погрузки и габариты машин по VIN
        # (шаги 06.12.2026). Таблицы новые, но бэкап перед ними нужен:
        # миграция выполняется на живой базе оператора.
        ("terminals", "name"),
        ("vehicle_sizes", "vin"),
        # ИНН водителя (шаг «ИНН водителя из ФНС», 06.12.2026).
        ("drivers", "inn"),
        # Технические параметры ТС по госномеру (шаг «память ТС», 06.12.2026).
        ("vehicle_tech", "plate"),
        # Справочник моделей (шаг «справочник моделей», 06.12.2026).
        ("model_specs", "model_key"),
        # Наименование салона в точке маршрута (ШАГ FIX-6, часть F):
        # перед этой миграцией тоже делается резервная копия базы.
        ("contract_points", "name"),
        # Предоплата (ШАГ «Предоплата»): сумма и процент по договору.
        # Колонки общие для таблицы contracts, но заполняет их только
        # Экспедиторство — остальные типы пишут 0 по умолчанию.
        ("contracts", "prepayment_amount"),
        ("contracts", "prepayment_percent"),
        # Ключ типа договора (шаг «журнал договоров», 04.12.2026): без него
        # журнал не мог показать вид договора и отфильтровать список.
        ("contracts", "contract_type"),
        # Папка рейса и снимок формы (шаг «журнал: восстановление и чистка»,
        # 08.12.2026): журнал открывал папку по пересчитанному имени, а оно
        # расходилось с настоящим — маршрут в базу попадал позже генерации.
        ("contracts", "ride_folder"),
        ("contracts", "form_data"),
        # Вид лица и основание полномочий стороны (ШАГ «Полные стороны +
        # склонение с учётом рода»). В форме редактирования заказчика и
        # перевозчика поля были, а в базе их не было: после сохранения вид
        # («ООО» / «ИП с НДС» / «ИП без НДС») и основание («Устава» /
        # «свидетельства о государственной регистрации») терялись, и в
        # договоре сторона печаталась с чужой формулировкой.
        ("carriers", "entity_type"),
        ("carriers", "basis"),
        ("customers", "entity_type"),
        ("customers", "basis"),
    )
    for table, column in required_columns:
        if not _column_exists(cursor, table, column):
            return True

    # Мягкое удаление (вариант В): флаг есть во всех таблицах справочника
    for table in SOFT_DELETE_TABLES:
        if not _column_exists(cursor, table, "is_deleted"):
            return True

    # FTS5-индексы: их отсутствие тоже миграция (перед ней делается бэкап).
    # Если FTS5 в сборке нет, проверять нечего — поиск работает через LIKE.
    try:
        conn = cursor.connection
        if fts.fts5_available(conn):
            for fts_name in fts.FTS_TABLES:
                if not fts.table_exists(conn, fts_name):
                    return True
    except Exception:  # noqa: BLE001 — проверка не должна ломать инициализацию
        pass

    # Таблица истории ИИ-агента (Максимилиан v1): её отсутствие — тоже
    # миграция, поэтому перед первым запуском новой версии делается бэкап.
    if not _table_exists(cursor, "agent_history"):
        return True

    # Таблицы памяти ИИ-агента (Максимилиан v2, часть 5): алиасы, привычки,
    # исправления и оценки ответов. Как и история, это отдельные таблицы
    # агента, и их отсутствие — тоже миграция со своей резервной копией.
    if not _table_exists(cursor, "agent_memory"):
        return True
    if not _table_exists(cursor, "agent_feedback"):
        return True

    for index_name, _ in INDEXES:
        if not _index_exists(cursor, index_name):
            return True

    return False

def run(
    conn: sqlite3.Connection,
    backup: Optional[Callable] = None,
    db_path: Optional[str] = None,
) -> None:
    """
    Выполняет миграции схемы на открытом соединении.

    :param conn: открытое соединение с базой (закрывает его вызывающий);
    :param backup: функция резервного копирования (по умолчанию —
        core.security.backup_database). Фасад передаёт имя из СВОЕГО модуля,
        чтобы подмена `db.database.backup_database` в тестах действовала;
    :param db_path: путь к файлу базы (по умолчанию — текущий путь соединения).
    """
    if backup is None:
        backup = _default_backup
    if not db_path:
        db_path = connection.current_db_path()

    cursor = conn.cursor()

    # ── Резервная копия перед миграциями (Шаг 5 задания) ──
    # VACUUM INTO делает консистентную копию даже при включённом WAL.
    if _needs_migration(cursor):
        backup_path = backup(db_path, reason="before_migration")
        if backup_path:
            audit.log_event(
                "database_backup",
                file=os.path.basename(backup_path),
                size_kb=backup_size_kb(backup_path),
            )
        else:
            logger.warning("Миграции выполняются без резервной копии")

    # ── Миграция: drivers ──
    needed_columns = [
        ("birth_place", "TEXT"),
        ("passport_issuer", "TEXT"),
        ("phone", "TEXT"),
    ]
    for col_name, col_type in needed_columns:
        if not _column_exists(cursor, "drivers", col_name):
            try:
                cursor.execute(
                    f"ALTER TABLE drivers ADD COLUMN {_legacy_ddl_ident(col_name)} {col_type}"
                )
                logger.info(f"Добавлена колонка drivers.{col_name}")
            except Exception as e:
                logger.warning(f"Не удалось добавить колонку {col_name}: {e}")

    # ── Миграция: drivers.default_carrier_id (ШАГ «Привязка водителей
    # к перевозчикам») ──
    # Основной перевозчик водителя: ALTER TABLE ADD COLUMN добавляет колонку
    # к существующей таблице и НЕ трогает строки — у уже заведённых водителей
    # значение NULL (привязки нет, поведение прежнее).
    if not _column_exists(cursor, "drivers", "default_carrier_id"):
        try:
            cursor.execute(
                "ALTER TABLE drivers ADD COLUMN default_carrier_id INTEGER "
                "REFERENCES carriers(id) ON DELETE SET NULL"
            )
            logger.info("Добавлена колонка drivers.default_carrier_id")
        except Exception as e:
            logger.warning(
                f"Не удалось добавить drivers.default_carrier_id: {e}"
            )

    if not _column_exists(cursor, "vehicles", "contract_id"):
        cursor.execute(
            "ALTER TABLE vehicles ADD COLUMN contract_id INTEGER "
            "REFERENCES contracts(id) ON DELETE CASCADE"
        )
        logger.info("Добавлена колонка vehicles.contract_id")

    # ── Миграция: vehicles — данные машины для ЭТрН (06.12.2026) ──
    # Масса и адреса точек были только в форме: сохранялись в данные, но в
    # базу не попадали, поэтому после перезагрузки договора терялись.
    # Колонки добавляются к существующей таблице, старые строки не трогаются.
    for column, sql_type in (
        ("mass", "TEXT"),
        ("loading_address", "TEXT"),
        ("unloading_address", "TEXT"),
        ("loading_address_id", "INTEGER"),
        ("unloading_address_id", "INTEGER"),
    ):
        if not _column_exists(cursor, "vehicles", column):
            try:
                cursor.execute(
                    f"ALTER TABLE vehicles ADD COLUMN {_legacy_ddl_ident(column)} {sql_type}"
                )
                logger.info(f"Добавлена колонка vehicles.{column}")
            except Exception as e:
                logger.warning(f"Не удалось добавить vehicles.{column}: {e}")

    # ── Миграция: address_book.city ──
    if not _column_exists(cursor, "address_book", "city"):
        try:
            cursor.execute("ALTER TABLE address_book ADD COLUMN city TEXT")
            logger.info("Добавлена колонка address_book.city")
        except Exception as e:
            logger.warning(f"Не удалось добавить city: {e}")

    # ── Миграция: contract_points.name (ШАГ FIX-6, часть F) ──
    # В таблице точек маршрута не было колонки с наименованием салона, хотя
    # в бланк оно попадает из формы: после перезагрузки сохранённого
    # договора имя терялось. ALTER TABLE ADD COLUMN добавляет колонку к
    # существующей таблице и НЕ трогает строки: у уже сохранённых договоров
    # name = NULL, а `load_contract_points` отдаёт его пустой строкой.
    if not _column_exists(cursor, "contract_points", "name"):
        try:
            cursor.execute("ALTER TABLE contract_points ADD COLUMN name TEXT")
            logger.info("Добавлена колонка contract_points.name")
        except Exception as e:
            logger.warning(f"Не удалось добавить contract_points.name: {e}")

    # ── Миграция: contracts — предоплата (ШАГ «Предоплата») ──
    # Сумма и процент предоплаты по договору. Процент хранится рядом с
    # суммой, хотя его можно пересчитать: он показывает, каким оператор
    # видел договор на момент сохранения (стоимость могли потом изменить).
    # ALTER TABLE ADD COLUMN добавляет колонки к существующей таблице и НЕ
    # трогает строки: у уже сохранённых договоров предоплата = 0.
    for column, sql_type in (
        ("prepayment_amount", "REAL DEFAULT 0"),
        ("prepayment_percent", "REAL DEFAULT 0"),
    ):
        if not _column_exists(cursor, "contracts", column):
            try:
                cursor.execute(
                    f"ALTER TABLE contracts ADD COLUMN {_legacy_ddl_ident(column)} {sql_type}"
                )
                logger.info(f"Добавлена колонка contracts.{column}")
            except Exception as e:
                logger.warning(f"Не удалось добавить contracts.{column}: {e}")

    # ── Миграция: contracts.contract_type (шаг «журнал договоров», 04.12.2026) ──
    # Ключ типа договора: журнал показывает по нему вид и фильтрует список.
    # У уже сохранённых договоров тип неизвестен (раньше в таблицу писал
    # только «Экспедиторство»), поэтому значение пустое, а не выдуманное.
    if not _column_exists(cursor, "contracts", "contract_type"):
        try:
            cursor.execute("ALTER TABLE contracts ADD COLUMN contract_type TEXT")
            logger.info("Добавлена колонка contracts.contract_type")
        except Exception as e:
            logger.warning(f"Не удалось добавить contracts.contract_type: {e}")

    # ── Миграция: contracts.ride_folder и contracts.form_data (шаг «журнал:
    # восстановление и чистка», 08.12.2026) ──
    # ride_folder — настоящая папка рейса готового документа. До неё журнал
    # пересчитывал имя папки из полей базы, и кнопка «Открыть папку рейса»
    # не находила почти ни один договор: маршрут заполняется импортом таблицы
    # УЖЕ ПОСЛЕ сохранения, поэтому в contracts.route было пусто.
    # form_data — JSON-снимок формы: по нему журнал восстанавливает вкладки.
    # ALTER TABLE ADD COLUMN не трогает строки: у старых договоров обе колонки
    # пустые, журнал работает по прежнему правилу и ищет папку по номеру.
    for column in ("ride_folder", "form_data"):
        if _column_exists(cursor, "contracts", column):
            continue
        for attempt in (1, 2):
            try:
                cursor.execute(
                    f"ALTER TABLE contracts ADD COLUMN {_legacy_ddl_ident(column)} TEXT"
                )
                logger.info(f"Добавлена колонка contracts.{column}")
                break
            except Exception as e:
                if attempt == 2:
                    # Без колонки сохранение договора падает на каждой записи,
                    # поэтому молчать нельзя: причина уходит в журнал как
                    # ERROR, и окно диагностики её покажет.
                    logger.error(
                        f"Не удалось добавить contracts.{column}: {e}. "
                        f"Сохранение договоров будет падать до починки базы."
                    )
                else:
                    logger.warning(
                        f"Добавление contracts.{column} не удалось ({e}), "
                        f"повтор после паузы"
                    )
                    time.sleep(0.2)

    # ── Миграция: организации — вид лица и основание (ШАГ «Полные стороны
    # + склонение с учётом рода») ──
    # В форме редактирования заказчика и перевозчика поля «Тип» и
    # «Основание» были, а в базе — нет: после сохранения они терялись, и
    # при загрузке записи в форму вид стороны сбрасывался, а в договоре
    # ИП печатался как ООО. ALTER TABLE ADD COLUMN добавляет колонки к
    # существующей таблице и НЕ трогает строки: у уже заведённых сторон
    # entity_type = NULL, и вид стороны выводится из ИНН и наименования.
    for table in ("customers", "carriers"):
        for column, sql_type in (("entity_type", "TEXT"), ("basis", "TEXT")):
            if not _column_exists(cursor, table, column):
                try:
                    cursor.execute(
                        f"ALTER TABLE {_legacy_ddl_ident(table)} "
                        f"ADD COLUMN {_legacy_ddl_ident(column)} {sql_type}"
                    )
                    logger.info(f"Добавлена колонка {table}.{column}")
                except Exception as e:
                    logger.warning(f"Не удалось добавить {table}.{column}: {e}")

    # ── Миграция: address_book — справочник салонов (ШАГ FIX-2.2) ──
    # Справочник адресов стал справочником МЕСТ ВЫГРУЗКИ: у записи появились
    # код салона (JMR-Axxx), наименование юр. лица, ИНН и город салона.
    # Колонки добавляются к существующей таблице: старые записи не трогаются,
    # их данные остаются на месте.
    for column, sql_type in (
        ("salon_name", "TEXT"),
        ("salon_code", "TEXT"),
        ("salon_inn", "TEXT"),
        ("salon_city", "TEXT"),
    ):
        if not _column_exists(cursor, "address_book", column):
            try:
                cursor.execute(
                    f"ALTER TABLE address_book ADD COLUMN {_legacy_ddl_ident(column)} {sql_type}"
                )
                logger.info(f"Добавлена колонка address_book.{column}")
            except Exception as e:
                logger.warning(f"Не удалось добавить {column}: {e}")

    # ── Миграция: address_book — обогащение через DaData ──
    # Структурированный адрес (индекс, регион с кодом, район, населённый
    # пункт, улица, дом, корпус, ГАР, часовой пояс, координаты) и реквизиты
    # организации (КПП, ОГРН, телефон, e-mail, статус). Нужны для ЭТрН;
    # составление договоров эти колонки не использует. ALTER TABLE
    # ADD COLUMN не переписывает существующие записи — данные целы.
    for column, sql_type in (
        ("postal_code", "TEXT"),
        ("region", "TEXT"),
        ("region_code", "TEXT"),
        ("area", "TEXT"),
        ("settlement", "TEXT"),
        ("street", "TEXT"),
        ("house", "TEXT"),
        ("block", "TEXT"),
        ("flat", "TEXT"),
        ("fias_id", "TEXT"),
        ("timezone", "TEXT"),
        ("geo_lat", "TEXT"),
        ("geo_lon", "TEXT"),
        ("salon_kpp", "TEXT"),
        ("salon_ogrn", "TEXT"),
        ("salon_phone", "TEXT"),
        ("salon_email", "TEXT"),
        ("salon_status", "TEXT"),
        ("enriched_at", "TEXT"),
    ):
        if not _column_exists(cursor, "address_book", column):
            try:
                cursor.execute(
                    f"ALTER TABLE address_book ADD COLUMN {_legacy_ddl_ident(column)} {sql_type}"
                )
                logger.info(f"Добавлена колонка address_book.{column}")
            except Exception as e:
                logger.warning(f"Не удалось добавить {column}: {e}")

    # ── Миграция: история ИИ-агента (Максимилиан v1) ──
    # Таблица агента отдельная: диалог с Максимилианом не должен попадать
    # ни в справочники, ни в договоры. Создание идемпотентно (IF NOT EXISTS),
    # существующие записи не трогаются.
    if agent_history.ensure_table(conn):
        logger.info("Таблица agent_history готова (история ИИ-агента)")

    # ── Миграция: память ИИ-агента (Максимилиан, часть 5) ──
    # Таблицы agent_memory и agent_feedback: алиасы, привычки, исправления
    # и оценки ответов. Создание идемпотентно (IF NOT EXISTS), справочники
    # и договоры не трогаются.
    if agent_memory.ensure_tables(conn):
        logger.info("Таблицы памяти агента готовы (agent_memory, agent_feedback)")

    # ── Миграция: мягкое удаление (вариант В) ──
    # Существующие записи получают is_deleted = 0, то есть остаются видимыми:
    # поведение пользователя не меняется, меняется только способ удаления.
    for table in SOFT_DELETE_TABLES:
        if not _column_exists(cursor, table, "is_deleted"):
            try:
                cursor.execute(
                    f"ALTER TABLE {_legacy_ddl_ident(table)} "
                    f"ADD COLUMN {_legacy_ddl_ident('is_deleted')} INTEGER DEFAULT 0"
                )
                logger.info(
                    f"Добавлена колонка {table}.is_deleted (мягкое удаление)"
                )
            except Exception as e:
                logger.warning(f"Не удалось добавить {table}.is_deleted: {e}")

    for table in SOFT_DELETE_TABLES:
        try:
            cursor.execute(
                f"UPDATE {quote_ident(table)} SET {quote_ident('is_deleted')} = 0 "
                f"WHERE {quote_ident('is_deleted')} IS NULL"
            )
        except sqlite3.DatabaseError as e:
            logger.warning(f"Не удалось проставить is_deleted = 0 в {table}: {e}")

    schema.create_indexes(cursor)

    # ── Колонки, добавленные шагами 06.12.2026 ──
    # CREATE TABLE IF NOT EXISTS не трогает уже существующую таблицу, поэтому
    # новые колонки появляются только через ALTER. Без этого у оператора
    # ИНН водителя и масса позиции просто не сохранялись бы.
    if not _column_exists(cursor, "drivers", "inn"):
        try:
            cursor.execute("ALTER TABLE drivers ADD COLUMN inn TEXT")
            logger.info("Добавлена колонка drivers.inn")
        except Exception as e:
            logger.warning(f"Не удалось добавить drivers.inn: {e}")

    if not _column_exists(cursor, "vehicle_sizes", "mass"):
        try:
            cursor.execute("ALTER TABLE vehicle_sizes ADD COLUMN mass TEXT")
            logger.info("Добавлена колонка vehicle_sizes.mass")
        except Exception as e:
            logger.warning(f"Не удалось добавить vehicle_sizes.mass: {e}")

    # ── Документ, удостоверяющий личность: паспорта и ID-карты СНГ ──
    # Вид, страна и срок действия — только у новых водителей; у старых
    # колонки пустые (поведение прежнее: паспорт РФ, вид не печатается).
    for column in ("document_type", "document_country", "document_expiry_date"):
        if not _column_exists(cursor, "drivers", column):
            try:
                cursor.execute(f"ALTER TABLE drivers ADD COLUMN {column} TEXT")
                logger.info(f"Добавлена колонка drivers.{column}")
            except Exception as e:
                logger.warning(f"Не удалось добавить drivers.{column}: {e}")

    conn.commit()

    # ── Миграция: заполняем city для существующих записей ──
    try:
        cursor.execute(
            "SELECT id, address FROM address_book "
            "WHERE city IS NULL OR city = ''"
        )
        rows = cursor.fetchall()
        if rows:
            logger.info(f"Извлекаем city для {len(rows)} адресов...")
            # Пакетное обновление вместо UPDATE на каждый адрес:
            # на больших справочниках это в разы быстрее.
            cursor.executemany(
                "UPDATE address_book SET city = ? WHERE id = ?",
                ((_extract_city(addr), addr_id) for addr_id, addr in rows),
            )
            conn.commit()
            logger.info(f"city заполнен для {len(rows)} адресов")
    except Exception as e:
        logger.warning(f"Не удалось заполнить city: {e}")

    # ── FTS5: индексы для регистронезависимого поиска по кириллице ──
    # Создаются один раз; при первом создании индекс наполняется
    # существующими данными. Триггеров нет — синхронизация из кода.
    try:
        if fts.ensure_schema(conn):
            logger.info(
                "Поиск: FTS5 включён (unicode61), резервный путь LIKE сохранён"
            )
        else:
            logger.info("Поиск: FTS5 недоступен, используется LIKE")
    except Exception as e:  # noqa: BLE001 — поиск не должен ломать запуск
        logger.warning(f"Не удалось подготовить FTS5-поиск: {e}")

def secure_files(db_path: str, restrict: Optional[Callable] = None) -> None:
    """
    Оставляет доступ к файлам базы только текущему пользователю.

    contracts.db содержит персональные данные водителей, поэтому права
    ограничиваются (файл + WAL/SHM при наличии). Функция ограничения прав
    приходит параметром: фасад передаёт имя из своего модуля, чтобы подмена
    `db.database.restrict_to_current_user` в тестах действовала.
    """
    if restrict is None:
        restrict = _default_restrict

    restrict(db_path)
    for suffix in ("-wal", "-shm"):
        sidecar = db_path + suffix
        if os.path.exists(sidecar):
            restrict(sidecar)

__all__ = ["run", "secure_files"]
