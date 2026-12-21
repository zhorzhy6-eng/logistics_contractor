#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Схема базы данных: таблицы, индексы, служебные проверки.

Модуль только СОЗДАЁТ объекты схемы (идемпотентно: IF NOT EXISTS).
Изменение схемы у существующей базы — в db/migrations.py: там же решается,
нужна ли перед этим резервная копия.

Порядок в init_database():
  1. schema.create_all()      — таблицы;
  2. migrations.run()         — колонки, индексы, FTS, city.
Поэтому индексы создаются ПОСЛЕ миграций: индекс по новой колонке
(`idx_drivers_default_carrier`) на старой базе иначе не создался бы.
"""

import logging
import sqlite3

logger = logging.getLogger("db.schema")


# ─────────────────────────────────────────────────────────────
# Безопасные SQL-идентификаторы
# ─────────────────────────────────────────────────────────────

#: Явный белый список таблиц: основная схема, FTS-таблицы и правовая база.
SQL_TABLES = frozenset({
    "address_book",
    "agent_feedback", "agent_history", "agent_memory", "api_usage",
    "app_meta",
    "carriers", "contract_points", "contracts", "counterparties",
    "customers", "driver_carriers", "driver_vehicles", "drivers",
    "etrn_incoming", "fts_addresses", "fts_carriers", "fts_customers",
    "fts_drivers", "knowledge_chunks", "knowledge_docs", "knowledge_fts",
    "legal_documents", "legal_meta", "model_specs", "terminals",
    "vehicle_sizes", "vehicle_tech", "vehicles",
})

#: Явный белый список колонок всех таблиц из SQL_TABLES.
SQL_COLUMNS = frozenset({
    "actual_address", "address", "area", "article", "authority", "bank_account",
    "bank_name", "basis", "bik", "birth_date", "birth_place", "block",
    "brand_model", "capacity", "capacity_t", "carrier_id", "carrier_inn",
    "carrier_name", "category", "char_end", "char_start", "chars", "checksum",
    "chunk_index", "chunks", "city", "color", "comment", "completion_tokens",
    "consignee_inn", "consignee_name", "content", "contract_date",
    "contract_id", "contract_number", "contract_type", "correspondent_account",
    "created_at", "currency", "customer_id", "date", "default_carrier_id",
    "dim", "director_name", "director_position", "doc_date", "doc_id",
    "doc_type", "document_country", "document_expiry_date", "document_type",
    "downloaded_at", "driver_id", "email", "embedded", "embedding",
    "end_date", "ended_at", "enriched_at", "entity_type", "eo_number", "extra",
    "fias_id", "file_name", "file_url", "flat", "form_data", "full_name",
    "geo_lat", "geo_lon", "height_m", "hits", "house", "id", "id_file",
    "indexed_at", "inn", "is_deleted", "key", "kind", "kpp", "legal_address",
    "length_m", "license_categories", "license_date", "license_expiry_date",
    "license_issue_date", "license_number", "license_series", "loading_address",
    "loading_address_id", "mass", "mass_kg", "message_id", "model",
    "model_key", "name", "nd", "number", "ocr_used", "ogrn", "operation",
    "original_path", "part", "passport_code", "passport_issue_date",
    "passport_issuer", "passport_number", "passport_series", "phone", "plate",
    "plate_number", "point_type", "postal_code", "prepayment_amount",
    "prepayment_percent", "price_with_vat", "price_without_vat", "processed_at",
    "prompt_tokens", "provider", "publish_date", "rating", "region",
    "region_code", "registration_address", "ride_folder", "role", "route",
    "salon_city", "salon_code", "salon_email", "salon_inn", "salon_kpp",
    "salon_name", "salon_ogrn", "salon_phone", "salon_status", "sender_inn",
    "sender_name", "session_id", "settlement", "sha256", "short_name",
    "short_title", "sort_order", "source", "special_conditions", "start_date",
    "started_at", "street", "text", "text_chars", "text_path", "time_window",
    "timezone", "title", "tool_name", "total_tokens", "tractor_brand",
    "tractor_color", "tractor_plate", "tractor_year", "trailer_brand",
    "trailer_color", "trailer_plate", "trailer_year", "unloading_address",
    "unloading_address_id", "updated_at", "url", "usage_count", "value",
    "vat_rate", "vehicle_type", "vin", "volume", "volume_m3", "width_m", "year",
})

#: Псевдонимы таблиц, которые используются в запросах с квалификацией колонок.
SQL_ALIASES = frozenset({"c", "d", "ca", "cu", "cp", "v", "dc"})

#: Индексы, имена которых встречаются в DDL (и могут проверяться хелпером).
SQL_INDEXES = frozenset({
    "idx_address_book_city", "idx_address_book_fias",
    "idx_address_book_point_address", "idx_address_book_sort_nocase",
    "idx_agent_feedback_message", "idx_agent_history_session",
    "idx_agent_memory_kind", "idx_api_usage_created", "idx_carriers_active",
    "idx_chunks_article", "idx_chunks_doc", "idx_chunks_doc_index",
    "idx_contract_points_contract", "idx_contracts_carrier",
    "idx_contracts_customer", "idx_contracts_driver",
    "idx_counterparties_active", "idx_counterparties_role",
    "idx_counterparties_type", "idx_customers_active",
    "idx_driver_carriers_active", "idx_driver_carriers_carrier",
    "idx_driver_carriers_driver", "idx_drivers_active",
    "idx_drivers_default_carrier", "idx_drivers_full_name",
    "idx_etrn_incoming_id_file", "idx_etrn_incoming_sha",
    "idx_legal_docs_category", "idx_legal_docs_number",
    "idx_legal_docs_publish", "idx_legal_docs_source",
    "idx_vehicles_carrier", "idx_vehicles_contract", "idx_vehicles_vin",
})

_SQL_IDENTIFIERS = SQL_TABLES | SQL_COLUMNS | SQL_ALIASES | SQL_INDEXES


def quote_ident(name: str) -> str:
    """
    Заключает разрешённый SQL-идентификатор в двойные кавычки.

    Имя проверяется по явному белому списку таблиц, колонок, индексов и
    псевдонимов (регистр учитывается). Допускается квалифицированное имя
    вида ``псевдоним.колонка``: каждая часть проверяется отдельно.

    :param name: имя таблицы, колонки, индекса или псевдонима;
    :return: имя в двойных кавычках (части квалифицированного имени — по
        отдельности);
    :raises ValueError: пустое/нестроковое имя или имя не из белого списка.
    """
    if not isinstance(name, str) or not name:
        raise ValueError("Недопустимый SQL-идентификатор: ожидается непустая строка")
    parts = name.split(".")
    if len(parts) > 2 or any(not part or part not in _SQL_IDENTIFIERS for part in parts):
        raise ValueError(
            f"Недопустимый SQL-идентификатор: {name!r}. "
            "Разрешены только имена из белого списка."
        )
    return ".".join(f'"{part}"' for part in parts)


def _legacy_ddl_ident(name: str) -> str:
    """
    Проверяет идентификатор белым списком и возвращает его без кавычек.

    Нужен только для DDL, текст которого хранится в sqlite_master: снимок
    схемы сверяет этот текст байт в байт, поэтому кавычки там изменили бы
    снимок. После проверки ``quote_ident`` имя безопасно и без кавычек.
    """
    quote_ident(name)
    return name


def _create_index_ddl(index_name: str, target: str) -> str:
    """
    Собирает прежний текст CREATE INDEX после проверки всех идентификаторов.

    ``target`` — ``таблица(колонка[, колонка COLLATE NOCASE])`` из INDEXES.
    Формат DDL не меняется намеренно: его текст входит в снимок схемы.
    """
    quote_ident(index_name)
    text = target.strip()
    left, sep, rest = text.partition("(")
    if not sep or not text.endswith(")") or not left.strip() or not rest[:-1].strip():
        raise ValueError(f"Недопустимая цель индекса: {target!r}")
    quote_ident(left.strip())
    for item in rest[:-1].split(","):
        tokens = item.strip().split()
        if not tokens:
            raise ValueError(f"Недопустимая цель индекса: {target!r}")
        quote_ident(tokens[0])
        if len(tokens) == 1:
            continue
        if len(tokens) == 3 and tokens[1].upper() == "COLLATE" and tokens[2].upper() == "NOCASE":
            continue
        raise ValueError(f"Недопустимая цель индекса: {target!r}")
    return f"CREATE INDEX IF NOT EXISTS {index_name} ON {target}"


# Индексы по часто используемым полям (Шаг 2 оптимизации производительности).
# Вынесены на уровень модуля, чтобы проверять их наличие до миграций.
INDEXES = (
    ("idx_contracts_driver",          "contracts(driver_id)"),
    ("idx_contracts_customer",        "contracts(customer_id)"),
    ("idx_contracts_carrier",         "contracts(carrier_id)"),
    ("idx_contract_points_contract",  "contract_points(contract_id)"),
    ("idx_vehicles_carrier",          "vehicles(carrier_id)"),
    ("idx_vehicles_contract",         "vehicles(contract_id)"),
    ("idx_vehicles_vin",              "vehicles(vin)"),
    ("idx_drivers_full_name",         "drivers(full_name)"),
    # Привязка водителей к перевозчикам (ШАГ «Привязка водителей
    # к перевозчикам»): основной перевозчик водителя и история работы.
    ("idx_drivers_default_carrier",   "drivers(default_carrier_id)"),
    ("idx_driver_carriers_driver",    "driver_carriers(driver_id)"),
    ("idx_driver_carriers_carrier",   "driver_carriers(carrier_id)"),
    ("idx_driver_carriers_active",    "driver_carriers(driver_id, ended_at)"),
    ("idx_address_book_point_address", "address_book(point_type, address)"),
    # Обогащение записей образами DaData (шаг «справочник + DaData»):
    # ГАР-идентификатор ищется при сверке адресов, чтобы не звать сервис
    # повторно для уже разобранного адреса.
    ("idx_address_book_fias",         "address_book(fias_id)"),
    # Шаг 4 оптимизации: индекс под сортировку справочника адресов.
    ("idx_address_book_sort_nocase",
     "address_book(point_type, city COLLATE NOCASE, address COLLATE NOCASE)"),
    # Вариант В (мягкое удаление): списки и поиск почти всегда идут
    # с условием is_deleted = 0, поэтому индексируем этот флаг.
    ("idx_drivers_active",            "drivers(is_deleted)"),
    ("idx_customers_active",          "customers(is_deleted)"),
    ("idx_carriers_active",           "carriers(is_deleted)"),
    # Шаг 3 инфраструктуры типов договоров: справочник контрагентов
    # (counterparties) фильтруется по типу договора и роли.
    ("idx_counterparties_type",       "counterparties(contract_type)"),
    ("idx_counterparties_role",       "counterparties(contract_type, role)"),
    ("idx_counterparties_active",     "counterparties(is_deleted)"),
    # История ИИ-агента «Максимилиан» (v1): выборка всегда по сессии.
    ("idx_agent_history_session",     "agent_history(session_id, id)"),
    # Память ИИ-агента (часть 5): алиасы, привычки и исправления ищутся
    # парой «вид + ключ», оценки — по сообщению истории.
    ("idx_agent_memory_kind",         "agent_memory(kind, key)"),
    ("idx_agent_feedback_message",    "agent_feedback(message_id)"),
    # Расход токенов GigaChat (04.12.2026): сводка за период и последние
    # записи выбираются по дате.
    ("idx_api_usage_created",         "api_usage(created_at)"),
)


# Таблицы справочников, где удаление «мягкое» (вариант В).
# Запись не стирается, а помечается is_deleted = 1: она исчезает из списков
# и поиска, но остаётся в базе, поэтому её можно восстановить, а ссылки из
# contracts (driver_id / customer_id / carrier_id) остаются целыми.
SOFT_DELETE_TABLES = ("drivers", "customers", "carriers")


# ─────────────────────────────────────────────────────────────
# Проверки схемы
# ─────────────────────────────────────────────────────────────

def _column_exists(cursor: sqlite3.Cursor, table: str, column: str) -> bool:
    """Проверяет, существует ли колонка в таблице."""
    cursor.execute(f"PRAGMA table_info({quote_ident(table)})")
    cols = [row[1] for row in cursor.fetchall()]
    return column in cols


def _index_exists(cursor: sqlite3.Cursor, index_name: str) -> bool:
    """Проверяет, существует ли индекс."""
    cursor.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'index' AND name = ?",
        (index_name,),
    )
    return cursor.fetchone() is not None


def _table_exists(cursor: sqlite3.Cursor, table_name: str) -> bool:
    """
    Проверяет, существует ли таблица.

    Нужна миграции: таблицу, добавленную в новой версии (agent_history),
    на старой базе надо создать, и перед этим делается резервная копия.
    """
    cursor.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    )
    return cursor.fetchone() is not None


# ─────────────────────────────────────────────────────────────
# Создание схемы
# ─────────────────────────────────────────────────────────────

def create_all(conn: sqlite3.Connection) -> None:
    """Создаёт таблицы базы (CREATE TABLE IF NOT EXISTS) и фиксирует их."""
    # Локальный импорт разрывает кольцо: crud-модули импортируют quote_ident
    # из этого модуля, а здесь нужны их CREATE TABLE SQL.
    from db.crud import agent_history, agent_memory, api_usage

    cursor = conn.cursor()

    # ── drivers ──
    # default_carrier_id — основной перевозчик водителя (ШАГ «Привязка
    # водителей к перевозчикам»): подставляется в договор по умолчанию.
    # У водителей, заведённых раньше, значение NULL — данные не теряются.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS drivers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL,
            birth_date TEXT,
            birth_place TEXT,
            passport_series TEXT,
            passport_number TEXT,
            passport_issue_date TEXT,
            passport_issuer TEXT,
            passport_code TEXT,
            document_type TEXT,
            document_country TEXT,
            document_expiry_date TEXT,
            registration_address TEXT,
            license_series TEXT,
            license_number TEXT,
            license_issue_date TEXT,
            license_expiry_date TEXT,
            license_categories TEXT,
            phone TEXT,
            inn TEXT,
            default_carrier_id INTEGER,
            is_deleted INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (default_carrier_id) REFERENCES carriers(id) ON DELETE SET NULL
        )
    """)

    # ── customers ──
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS customers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL,
            short_name TEXT,
            inn TEXT,
            kpp TEXT,
            ogrn TEXT,
            legal_address TEXT,
            actual_address TEXT,
            bank_account TEXT,
            bik TEXT,
            correspondent_account TEXT,
            bank_name TEXT,
            director_name TEXT,
            director_position TEXT,
            phone TEXT,
            email TEXT,
            entity_type TEXT,
            basis TEXT,
            is_deleted INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # ── carriers ──
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS carriers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL,
            short_name TEXT,
            inn TEXT,
            kpp TEXT,
            ogrn TEXT,
            legal_address TEXT,
            actual_address TEXT,
            bank_account TEXT,
            bik TEXT,
            correspondent_account TEXT,
            bank_name TEXT,
            director_name TEXT,
            director_position TEXT,
            phone TEXT,
            email TEXT,
            license_number TEXT,
            license_date TEXT,
            entity_type TEXT,
            basis TEXT,
            is_deleted INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # ── vehicles ──
    # mass, loading_address(_id), unloading_address(_id) — данные машины из
    # вкладки «Перевозимые авто» (шаг «ядро ЭТрН», 06.12.2026). Раньше они
    # жили только в форме: в базу не писались и при перезагрузке договора
    # терялись. Масса нужна титулу ЭТрН, адреса точек — чтобы окно
    # накладной понимало, откуда и куда едет конкретная машина.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS vehicles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            carrier_id INTEGER,
            contract_id INTEGER,
            vin TEXT,
            brand_model TEXT,
            plate_number TEXT,
            year INTEGER,
            color TEXT,
            vehicle_type TEXT,
            mass TEXT,
            loading_address TEXT,
            unloading_address TEXT,
            loading_address_id INTEGER,
            unloading_address_id INTEGER,
            FOREIGN KEY (carrier_id) REFERENCES carriers(id) ON DELETE SET NULL,
            FOREIGN KEY (contract_id) REFERENCES contracts(id) ON DELETE CASCADE
        )
    """)

    # ── driver_vehicles ──
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS driver_vehicles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            driver_id INTEGER UNIQUE,
            tractor_brand TEXT,
            tractor_plate TEXT,
            tractor_color TEXT,
            tractor_year TEXT,
            trailer_brand TEXT,
            trailer_plate TEXT,
            trailer_color TEXT,
            trailer_year TEXT,
            FOREIGN KEY (driver_id) REFERENCES drivers(id) ON DELETE CASCADE
        )
    """)

    # ── driver_carriers: история работы водителя у перевозчиков ──
    # ШАГ «Привязка водителей к перевозчикам»: связь «водитель ↔ перевозчик»
    # была видна только через договоры. Запись без ended_at — активная связь.
    # CREATE TABLE IF NOT EXISTS безопасен и на чистой, и на рабочей базе,
    # поэтому в _needs_migration таблица не вносится.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS driver_carriers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            driver_id INTEGER NOT NULL,
            carrier_id INTEGER NOT NULL,
            started_at TEXT,
            ended_at TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (driver_id) REFERENCES drivers(id) ON DELETE CASCADE,
            FOREIGN KEY (carrier_id) REFERENCES carriers(id) ON DELETE CASCADE
        )
    """)

    # ── contracts ──
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS contracts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            contract_number TEXT,
            contract_date TEXT,
            start_date TEXT,
            end_date TEXT,
            route TEXT,
            price_without_vat REAL,
            vat_rate TEXT,
            price_with_vat REAL,
            currency TEXT,
            special_conditions TEXT,
            driver_id INTEGER,
            customer_id INTEGER,
            carrier_id INTEGER,
            prepayment_amount REAL DEFAULT 0,
            prepayment_percent REAL DEFAULT 0,
            -- contract_type — ключ типа договора («perevozka», «formika», …):
            -- по нему журнал договоров показывает вид и фильтрует список.
            -- У договоров, сохранённых до миграции, значение NULL — журнал
            -- показывает «Экспедиторство» (раньше другие типы в эту таблицу
            -- не писали).
            contract_type TEXT,
            -- ride_folder — папка рейса, в которой лежит готовый документ
            -- (`output/<водитель_маршрут_дата>`). Журнал договоров открывает
            -- именно её: имя папки нельзя пересчитать из полей договора —
            -- маршрут и дата в форме могли измениться уже после генерации
            -- (08.12.2026, жалоба оператора «папка рейса не найдена»).
            ride_folder TEXT,
            -- form_data — снимок формы (JSON) на момент сохранения: вкладки
            -- «Договор», «Водитель», «Перевозчик», «Заказчик», «ТС», тягач и
            -- полуприцеп. По нему журнал восстанавливает все параметры
            -- договора в окна — справочники к этому времени могли измениться.
            -- Хранится локально; из логов снимок исключён (ПДн, AGENTS.md § 4).
            form_data TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (driver_id) REFERENCES drivers(id) ON DELETE SET NULL,
            FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE SET NULL,
            FOREIGN KEY (carrier_id) REFERENCES carriers(id) ON DELETE SET NULL
        )
    """)

    # ── contract_points ──
    # name — наименование салона точки (ШАГ FIX-6, часть F): в бланк оно
    # попадает из формы, и без колонки терялось при перезагрузке договора
    # из базы. У договоров, сохранённых раньше, значение пустое.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS contract_points (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            contract_id INTEGER,
            point_type TEXT,
            sort_order INTEGER,
            name TEXT,
            address TEXT,
            date TEXT,
            time_window TEXT,
            FOREIGN KEY (contract_id) REFERENCES contracts(id) ON DELETE CASCADE
        )
    """)

    # ── vehicle_sizes ──
    # Габариты перевозимых машин по VIN (шаг «габариты машин», 06.12.2026).
    # Формат ЭТрН ждёт длину/ширину/высоту и объём у позиции груза; вводить
    # их заново каждый рейс незачем — машина приходит тем же VIN.
    # VIN — ключ: у одной машины габариты не меняются. mass добавлена шагом
    # «память ТС» (06.12.2026): масса брутто позиции тоже неизменна.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS vehicle_sizes (
            vin TEXT PRIMARY KEY,
            length TEXT,
            width TEXT,
            height TEXT,
            volume TEXT,
            mass TEXT,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # ── etrn_incoming ──
    # Журнал разобранных входящих накладных (шаг ETRN-INCOMING-LEDGER,
    # 09.12.2026): защита от повторной загрузки одного и того же файла.
    # Ключ поиска — `@ИдФайл` + SHA-256: одно и то же имя файла может
    # прийти с другим содержимым (исправленная накладная), и это не дубль.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS etrn_incoming (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            id_file TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            number TEXT,
            doc_date TEXT,
            sender_inn TEXT,
            sender_name TEXT,
            consignee_inn TEXT,
            consignee_name TEXT,
            carrier_inn TEXT,
            carrier_name TEXT,
            file_name TEXT,
            processed_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_etrn_incoming_id_file
        ON etrn_incoming(id_file)
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_etrn_incoming_sha
        ON etrn_incoming(sha256)
    """)

    # ── model_specs ──
    # Справочник моделей (шаг «справочник моделей», 06.12.2026): масса и
    # габариты перевозимого авто, грузоподъёмность и вместимость тягача и
    # прицепа. В заявке этих данных нет, а схема ЭТрН их требует. Ключ —
    # нормализованное имя модели без комплектации: «GS8IIFL GX Premium» и
    # «GS8IIFL GT» — одна модель GAC GS8.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS model_specs (
            kind TEXT NOT NULL,
            model_key TEXT NOT NULL,
            title TEXT,
            mass_kg TEXT,
            length_m TEXT,
            width_m TEXT,
            height_m TEXT,
            volume_m3 TEXT,
            capacity_t TEXT,
            source TEXT,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (kind, model_key)
        )
    """)

    # ── vehicle_tech ──
    # Технические параметры тягача и прицепа по госномеру (шаг «память ТС»,
    # 06.12.2026). Грузоподъёмность и вместимость схема ЭТрН требует у обоих,
    # а в заявке их нет. Номер машины один и тот же из рейса в рейс —
    # запоминаем один раз.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS vehicle_tech (
            plate TEXT PRIMARY KEY,
            kind TEXT,
            capacity TEXT,
            volume TEXT,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # ── terminals ──
    # Справочник складов погрузки (шаг «справочник терминалов», 06.12.2026).
    # В образцах ЭТрН владелец места погрузки указан в 21 случае из 22, и
    # это разные склады: вводить ИНН/КПП/телефон каждый раз — ошибки.
    # Запись выбирается в окне ЭТрН и подставляется в блок ВладИнфр.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS terminals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            inn TEXT,
            kpp TEXT,
            phone TEXT,
            address TEXT,
            usage_count INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(name, inn)
        )
    """)

    # ── address_book ──
    # Колонки после time_window (postal_code … enriched_at) — «обогащение
    # записи» через DaData: структурированный адрес для ЭТрН (индекс, код
    # региона, район, населённый пункт, улица, дом, корпус, ГАР, часовой
    # пояс) и реквизиты организации (КПП, ОГРН, телефон, e-mail, статус).
    # Заполняются кнопкой «Заполнить из DaData»; договор их не использует,
    # поэтому таблицы формы и справочника остаются прежними.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS address_book (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            point_type TEXT NOT NULL,
            address TEXT NOT NULL,
            city TEXT,
            date TEXT,
            time_window TEXT,
            usage_count INTEGER DEFAULT 0,
            postal_code TEXT,
            region TEXT,
            region_code TEXT,
            area TEXT,
            settlement TEXT,
            street TEXT,
            house TEXT,
            block TEXT,
            flat TEXT,
            fias_id TEXT,
            timezone TEXT,
            geo_lat TEXT,
            geo_lon TEXT,
            salon_kpp TEXT,
            salon_ogrn TEXT,
            salon_phone TEXT,
            salon_email TEXT,
            salon_status TEXT,
            enriched_at TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(point_type, address)
        )
    """)

    # ── agent_history: история диалога с ИИ-агентом (Максимилиан v1) ──
    # Таблица агента независима от справочников: агент пишет только сюда и
    # только свои сообщения. CREATE TABLE IF NOT EXISTS безопасен и на
    # чистой, и на рабочей базе, поэтому в _needs_migration он не вносится.
    cursor.execute(agent_history.CREATE_TABLE_SQL)

    # ── agent_memory и agent_feedback: память ИИ-агента (часть 5) ──
    # Алиасы, привычки, исправления и оценки ответов. Тоже отдельные
    # таблицы агента: «Забыть всё» чистит только их.
    cursor.execute(agent_memory.CREATE_TABLE_SQL)
    cursor.execute(agent_memory.CREATE_FEEDBACK_SQL)

    # ── api_usage: расход токенов GigaChat (шаг «учёт токенов», 04.12.2026) ──
    # Одна строка на успешный запрос к GigaChat: операция, модель и три числа
    # токенов. Персональных данных нет. Пишет подписчик из main.py
    # (core/api_usage.set_listener → record_api_usage).
    cursor.execute(api_usage.CREATE_TABLE_SQL)

    # ── counterparties: справочник контрагентов (шаг 3 инфраструктуры) ──
    # Таблица независима от carriers/customers и привязана к типу договора
    # и роли стороны («Арендатор»/«Арендодатель» и т.д.). Колонки
    # существующих таблиц не меняются, поэтому в _needs_migration её нет:
    # CREATE TABLE IF NOT EXISTS безопасен и на чистой, и на рабочей базе.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS counterparties (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            contract_type TEXT NOT NULL,
            role TEXT NOT NULL,
            full_name TEXT NOT NULL,
            short_name TEXT,
            inn TEXT,
            kpp TEXT,
            ogrn TEXT,
            legal_address TEXT,
            actual_address TEXT,
            bank_account TEXT,
            bik TEXT,
            correspondent_account TEXT,
            bank_name TEXT,
            director_name TEXT,
            director_position TEXT,
            phone TEXT,
            email TEXT,
            is_deleted INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(contract_type, role, inn)
        )
    """)

    conn.commit()


def create_indexes(cursor: sqlite3.Cursor) -> None:
    """
    Создаёт индексы (CREATE INDEX IF NOT EXISTS).

    Вызывается ПОСЛЕ миграций: часть индексов ссылается на колонки, которых
    на старой базе ещё нет (idx_drivers_default_carrier и другие).
    """
    # ── Индекс для быстрой сортировки ──
    try:
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_address_book_city
            ON address_book(point_type, city, address)
        """)
    except Exception as e:
        logger.warning(f"Не удалось создать индекс: {e}")

    # ── Индексы по часто используемым полям (Шаг 2 оптимизации) ──
    # CREATE INDEX IF NOT EXISTS безопасен для существующих баз:
    # на уже проиндексированной базе запрос ничего не делает.
    created = 0
    for index_name, target in INDEXES:
        try:
            cursor.execute(_create_index_ddl(index_name, target))
            created += 1
        except sqlite3.DatabaseError as e:
            logger.warning(f"Не удалось создать индекс {index_name} ON {target}: {e}")

    logger.info(f"Индексы проверены/созданы: {created} из {len(INDEXES)}")


__all__ = [
    "INDEXES",
    "SQL_ALIASES",
    "SQL_COLUMNS",
    "SQL_INDEXES",
    "SQL_TABLES",
    "SOFT_DELETE_TABLES",
    "create_all",
    "create_indexes",
    "quote_ident",
]
