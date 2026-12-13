#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Снимок рабочей базы для установщика — передача программы коллеге.

Зачем
-----
По умолчанию установщик несёт только программу: база `contracts.db`
создаётся пустой при первом запуске. Когда оператор передаёт программу
коллеге, он хочет отдать её ВМЕСТЕ с базой — справочниками и договорами, —
чтобы на новой машине не заполнять всё заново.

Почему не `copy`
----------------
База работает в режиме WAL: последние записи лежат в `contracts.db-wal`,
и обычное копирование файла их теряет. Поэтому снимок делается штатным API
SQLite (`Connection.backup`): он читает базу целиком, вместе с журналом, и
отдаёт согласованный файл.

Что делает
----------
1. открывает рабочую базу (по умолчанию `%APPDATA%\\LogisticsContractor\\contracts.db`);
2. снимает копию через SQLite backup во временный файл рядом с целевым;
3. переводит снимок в `journal_mode=DELETE` — он должен быть ОДНИМ файлом,
   без `-wal`/`-shm`;
4. проверяет `PRAGMA integrity_check` и сверяет число записей по ключевым
   таблицам с источником (снимок — копия базы, а не пустышка);
5. кладёт снимок в `installer/seed/contracts.db` (по умолчанию) и печатает
   размер и SHA-256.

Источник НЕ изменяется: backup только читает.

Персональные данные
-------------------
Снимок содержит справочники и договоры, в том числе персональные данные
водителей. Хранить его можно только рядом с установщиком, а передавать —
только доверенному коллеге (см. `installer.iss` и
`docs/INSTALL_AND_USAGE.md`, раздел «Безопасность и персональные данные»).

Запуск
------
    python tools/export_seed_db.py
    python tools/export_seed_db.py --source <путь> --output <путь>

Код возврата: 0 — снимок готов; 1 — ошибка (файл не найден, база не
читается, `integrity_check` не прошёл, снимок не совпал с источником).
Сообщения — на русском.
"""

import argparse
import hashlib
import os
import sqlite3
import sys
import tempfile
from pathlib import Path
from typing import Dict, Optional

#: Корень проекта: инструмент должен работать и без установки пакета.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core import data_paths  # noqa: E402 — импорт после правки sys.path

#: Таблицы, по которым видно, что снимок — рабочая база, а не пустой файл.
#: Список намеренно короткий и стабильный: остальные таблицы тоже попадут
#: в снимок, здесь — только отчёт и сверка «источник == снимок».
KEY_TABLES = (
    "contracts",
    "drivers",
    "vehicles",
    "carriers",
    "customers",
    "address_book",
    "model_specs",
    "vehicle_sizes",
)

#: Снимок по умолчанию: рядом с установщиком (папка `installer/` в git не идёт).
DEFAULT_OUTPUT = PROJECT_ROOT / "installer" / "seed" / "contracts.db"

#: Резервный буфер блокировок SQLite: приложение может писать в момент снимка.
LOCK_TIMEOUT_SECONDS = 30.0


def _connect(path: Path) -> sqlite3.Connection:
    """Открывает базу с терпеливым ожиданием блокировки."""
    return sqlite3.connect(str(path), timeout=LOCK_TIMEOUT_SECONDS)


def _existing_counts(conn: sqlite3.Connection) -> Dict[str, int]:
    """Число записей по ключевым таблицам, которые реально есть в базе."""
    names = {
        str(row[0])
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    counts: Dict[str, int] = {}
    for table in KEY_TABLES:
        if table in names:
            # Имена — константы модуля, подстановка безопасна.
            counts[table] = int(
                conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            )
    return counts


def _table_total(conn: sqlite3.Connection) -> int:
    """Всего таблиц в базе (без служебных `sqlite_*`)."""
    return int(
        conn.execute(
            "SELECT COUNT(*) FROM sqlite_master "
            "WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchone()[0]
    )


def _sha256(path: Path) -> str:
    """SHA-256 файла — чтобы снимок можно было сверить с установщиком."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def make_snapshot(source: Path, output: Path) -> Dict[str, object]:
    """
    Делает согласованный снимок базы `source` в файл `output`.

    :raises FileNotFoundError: нет исходной базы.
    :raises RuntimeError: снимок не прошёл `integrity_check` или разошёлся
        с источником по числу записей.
    :raises sqlite3.Error: база не читается.
    """
    source = Path(source)
    output = Path(output)

    if not source.is_file():
        raise FileNotFoundError(f"нет файла базы: {source}")
    if source.resolve() == output.resolve():
        raise RuntimeError("источник и снимок — один и тот же файл")

    output.parent.mkdir(parents=True, exist_ok=True)

    # Пишем во временный файл рядом с целевым и заменяем его только после
    # успешной проверки: оборванный снимок не должен попасть в установщик.
    handle, temp_name = tempfile.mkstemp(
        prefix=".seed_", suffix=".db", dir=str(output.parent)
    )
    os.close(handle)
    temp_path = Path(temp_name)

    try:
        src = _connect(source)
        try:
            dst = _connect(temp_path)
            try:
                src.backup(dst)

                # Снимок должен быть одним файлом: WAL-режим в установщике
                # не нужен, а `-wal`/`-shm` рядом с ним только мешают.
                dst.execute("PRAGMA journal_mode=DELETE").fetchone()

                integrity = str(
                    dst.execute("PRAGMA integrity_check").fetchone()[0]
                )
                if integrity != "ok":
                    raise RuntimeError(
                        f"снимок не прошёл integrity_check: {integrity}"
                    )

                counts = _existing_counts(dst)
                tables = _table_total(dst)
            finally:
                dst.close()

            source_counts = _existing_counts(src)
        finally:
            src.close()

        if counts != source_counts:
            raise RuntimeError(
                "снимок разошёлся с источником: "
                f"источник {source_counts}, снимок {counts}"
            )

        os.replace(temp_path, output)
        temp_path = None  # заменён — убирать нечего
    finally:
        if temp_path is not None:
            for suffix in ("", "-wal", "-shm"):
                Path(str(temp_path) + suffix).unlink(missing_ok=True)

    # У снимка не должно остаться журналов: иначе при упаковке он выглядит
    # как два файла, а установщик копирует только `contracts.db`.
    for suffix in ("-wal", "-shm"):
        Path(str(output) + suffix).unlink(missing_ok=True)

    return {
        "source": str(source),
        "output": str(output),
        "size": output.stat().st_size,
        "sha256": _sha256(output),
        "integrity": "ok",
        "tables": tables,
        "counts": counts,
    }


def _format_size(size: int) -> str:
    """Размер по-человечески: байты и мегабайты."""
    return f"{size} байт ({size / (1024 * 1024):.2f} МБ)"


def main(argv: Optional[list] = None) -> int:
    """Точка входа командной строки. Возвращает код выхода."""
    parser = argparse.ArgumentParser(
        description=(
            "Снимок рабочей базы для установщика: передача программы "
            "коллеге вместе со справочниками и договорами."
        )
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=None,
        help=(
            "рабочая база; по умолчанию "
            "%%APPDATA%%\\LogisticsContractor\\contracts.db"
        ),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"куда положить снимок (по умолчанию {DEFAULT_OUTPUT})",
    )
    args = parser.parse_args(argv)

    source = args.source
    if source is None:
        source = data_paths.data_root() / data_paths.DB_FILENAME

    try:
        info = make_snapshot(source, args.output)
    except FileNotFoundError as error:
        print(f"ОШИБКА: {error}", file=sys.stderr)
        print(
            "Сначала запустите программу хотя бы раз — база создаётся при старте.",
            file=sys.stderr,
        )
        return 1
    except (RuntimeError, sqlite3.Error, OSError) as error:
        print(f"ОШИБКА: снимок не создан: {error}", file=sys.stderr)
        return 1

    counts = info["counts"]
    print("Снимок рабочей базы готов")
    print(f"  источник : {info['source']}")
    print(f"  снимок   : {info['output']}")
    print(f"  размер   : {_format_size(int(info['size']))}")
    print(f"  SHA-256  : {info['sha256']}")
    print(f"  таблиц   : {info['tables']}")
    if counts:
        parts = ", ".join(f"{name}={count}" for name, count in counts.items())
        print(f"  записи   : {parts}")
    print("  проверка : integrity_check — ok, снимок совпал с источником")
    print(
        "ВНИМАНИЕ: в снимке персональные данные водителей. Передавайте "
        "установщик только доверенному коллеге."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
