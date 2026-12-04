#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Проверки базы при старте приложения: ежедневная копия и целостность.

Зачем
-----
`core/security.backup_database()` вызывался ТОЛЬКО из миграции схемы
(`db/database.py` → `db/migrations.py`). Пока схема не менялась, копий не
было месяцами, и все данные оператора (договоры, справочники, водители,
перевозчики) держались на одном файле `contracts.db`.

Здесь два действия на запуск:

  * `ensure_daily_backup()` — не чаще раза в сутки делает копию через
    `VACUUM INTO` (копия консистентна даже при включённом WAL) и оставляет
    последние `keep` копий. Само копирование и ротация уже есть в
    `core/security.py` — второй реализации здесь быть не должно;
  * `check_integrity()` — `PRAGMA integrity_check` по базе: битый файл
    лучше увидеть на старте, а не в момент, когда дошли до договора.

Копия, которую сделала миграция в тот же день, второй не появляется:
признак — самая свежая копия в папке `backup/` моложе суток.

Модуль не решает, что показать оператору: окно показывает `main.py`. Все
пути в журнале — только имена файлов: в папке данных персональных данных
нет, но правило «логи без ПДн» (AGENTS.md § 3) одно на проект.
"""

import logging
import os
import sqlite3
from typing import Optional, Tuple

from core import security

logger = logging.getLogger("db.startup_checks")

#: Как часто делать копию. Сутки — компромисс: копия на каждый запуск
#: забивает папку `backup/` и диск, а реже суток теряется слишком много.
BACKUP_INTERVAL_HOURS = 24.0

#: Сколько копий хранить (столько же, сколько у миграции схемы).
DEFAULT_KEEP_BACKUPS = security.DEFAULT_KEEP_BACKUPS

#: Таймаут открытия базы для проверки целостности, секунды.
INTEGRITY_TIMEOUT_SECONDS = 10.0

#: Длина фрагмента ответа integrity_check в журнале: полный список ошибок
#: бывает длинным, а в журнале нужен только факт.
MAX_DETAIL_CHARS = 300


def _backup_files(db_path: str) -> list:
    """Файлы копий этой базы в папке `backup/` (новые первыми не нужны)."""
    directory = security.backup_dir(db_path)
    if not os.path.isdir(directory):
        return []

    base = os.path.splitext(os.path.basename(db_path))[0]
    try:
        names = os.listdir(directory)
    except OSError as error:
        logger.warning(f"Папка backup не читается: {error}")
        return []

    prefix = f"{base}_"
    return [
        os.path.join(directory, name)
        for name in names
        if name.startswith(prefix) and name.endswith(".db")
    ]


def _now() -> float:
    """Текущее время (отдельной функцией — тесты подменяют его, а не часы ОС)."""
    import time

    return time.time()


def newest_backup_age_hours(db_path: str) -> Optional[float]:
    """
    Возраст самой свежей копии базы в часах (None — копий нет).

    Возраст считается по времени изменения файла: отдельный маркер в базе
    не нужен, а копии и так лежат в одной папке `backup/`.
    """
    files = _backup_files(db_path)
    if not files:
        return None

    newest = max(os.path.getmtime(path) for path in files)
    return max(0.0, (_now() - newest) / 3600.0)


def is_backup_fresh(
    db_path: str,
    interval_hours: float = BACKUP_INTERVAL_HOURS,
) -> bool:
    """Есть ли копия базы не старше `interval_hours` часов."""
    age = newest_backup_age_hours(db_path)
    if age is None:
        return False
    return age < max(0.0, interval_hours)


def ensure_daily_backup(
    db_path: str,
    keep: int = DEFAULT_KEEP_BACKUPS,
    interval_hours: float = BACKUP_INTERVAL_HOURS,
) -> Optional[str]:
    """
    Делает копию базы, если свежей копии ещё нет.

    :return: путь созданной копии или None (копия не нужна / не удалась).
    """
    if not db_path or not os.path.isfile(db_path):
        logger.debug("Ежедневная копия пропущена: файла базы нет")
        return None

    if is_backup_fresh(db_path, interval_hours=interval_hours):
        logger.debug("Ежедневная копия не нужна: свежая копия уже есть")
        return None

    path = security.backup_database(db_path, keep=keep, reason="старт приложения")
    if path is None:
        logger.warning(
            "Ежедневная копия базы не создана: копирование не удалось "
            "(права на папку backup или занятый файл)"
        )
    return path


def check_integrity(
    db_path: str,
    timeout: float = INTEGRITY_TIMEOUT_SECONDS,
) -> Tuple[bool, str]:
    """
    Проверяет базу `PRAGMA integrity_check`.

    :return: (всё_в_порядке, пояснение). Пояснение — «ok», «базы ещё нет»
        или начало ответа SQLite с ошибками (без полного пути).

    Отсутствие файла — НЕ ошибка: первый запуск создаёт базу сам.
    """
    if not db_path or not os.path.isfile(db_path):
        return True, "базы ещё нет"

    connection = None
    try:
        connection = sqlite3.connect(str(db_path), timeout=timeout)
        rows = connection.execute("PRAGMA integrity_check").fetchall()
    except sqlite3.Error as error:
        # Битый файл часто даже не открывается — это тоже «не в порядке».
        return False, f"{type(error).__name__}: {error}"
    finally:
        if connection is not None:
            connection.close()

    if not rows:
        return False, "integrity_check вернул пустой ответ"

    detail = " | ".join(str(row[0]) for row in rows)
    if len(detail) > MAX_DETAIL_CHARS:
        detail = detail[:MAX_DETAIL_CHARS].rstrip() + "…"

    ok = len(rows) == 1 and str(rows[0][0]).strip().lower() == "ok"
    return ok, detail
