#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Проверки базы при старте: ежедневная копия и целостность (db/startup_checks.py).

Зачем
-----
До шага 04.12.2026 `core/security.backup_database()` вызывался только из
миграции схемы. Пока схема не менялась, копий не было месяцами, и данные
оператора держались на одном файле. Здесь проверяется новое поведение:

  * первая копия создаётся при старте, повторная — не раньше чем через сутки;
  * старая копия считается устаревшей, новая создаётся;
  * хранится не больше `keep`;
  * `PRAGMA integrity_check` ловит битый файл и НЕ путает его с отсутствием
    базы (отсутствие — норма: первый запуск).

Сеть и Qt не нужны: проверки работают только с файлом SQLite.
"""

import os
import sqlite3
from datetime import datetime, timedelta

import pytest

from core import security
from db.startup_checks import (
    check_integrity,
    ensure_daily_backup,
    is_backup_fresh,
    newest_backup_age_hours,
)


def make_database(path) -> None:
    """Маленькая настоящая база: таблица, строка, WAL как у приложения."""
    connection = sqlite3.connect(str(path))
    try:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("CREATE TABLE contracts (id INTEGER PRIMARY KEY, number TEXT)")
        connection.execute("INSERT INTO contracts (number) VALUES ('TEST-1')")
        connection.commit()
    finally:
        connection.close()


def backup_files(db_path):
    """Копии этой базы в папке backup/ (для проверки состава)."""
    directory = security.backup_dir(str(db_path))
    if not os.path.isdir(directory):
        return []
    base = os.path.splitext(os.path.basename(str(db_path)))[0]
    return sorted(
        name for name in os.listdir(directory)
        if name.startswith(f"{base}_") and name.endswith(".db")
    )


def age_file(path, hours: float) -> None:
    """Сдвинуть время изменения файла в прошлое (без ожидания суток)."""
    moment = (datetime.now() - timedelta(hours=hours)).timestamp()
    os.utime(path, (moment, moment))


# ─────────────────────────────────────────────────────────────
# 1. Ежедневная копия
# ─────────────────────────────────────────────────────────────

def test_missing_database_does_not_create_backup(tmp_path):
    """Файла базы нет — копировать нечего, ошибки тоже нет."""
    db_path = tmp_path / "contracts.db"

    assert ensure_daily_backup(str(db_path)) is None
    assert backup_files(db_path) == []


def test_first_start_creates_valid_backup(tmp_path):
    """Первый запуск: копия создана и содержит данные базы."""
    db_path = tmp_path / "contracts.db"
    make_database(db_path)

    created = ensure_daily_backup(str(db_path))

    assert created is not None and os.path.isfile(created)
    assert backup_files(db_path) == [os.path.basename(created)]

    copy = sqlite3.connect(created)
    try:
        rows = copy.execute("SELECT number FROM contracts").fetchall()
    finally:
        copy.close()
    assert rows == [("TEST-1",)]


def test_second_call_within_a_day_is_skipped(tmp_path):
    """Свежая копия есть — второй не появляется (иначе папка распухнет)."""
    db_path = tmp_path / "contracts.db"
    make_database(db_path)

    first = ensure_daily_backup(str(db_path))
    second = ensure_daily_backup(str(db_path))

    assert first is not None
    assert second is None
    assert len(backup_files(db_path)) == 1


def test_stale_backup_is_replaced(tmp_path, monkeypatch):
    """Копия старше суток — делается новая, старая остаётся в пределах keep."""
    db_path = tmp_path / "contracts.db"
    make_database(db_path)

    first = ensure_daily_backup(str(db_path))
    age_file(first, hours=30)

    # Имя копии в core/security.py содержит время с точностью до СЕКУНДЫ:
    # два вызова в одну секунду дали бы одно и то же имя, и «новой» копии
    # не появилось бы. В жизни между копиями проходит больше секунды, в
    # тесте это изображает сдвинутые часы внутри core.security.
    class NextDay(datetime):
        """datetime.now() на сутки вперёд — для имени новой копии."""

        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(days=1)

    monkeypatch.setattr(security, "datetime", NextDay)

    assert is_backup_fresh(str(db_path)) is False
    second = ensure_daily_backup(str(db_path))

    assert second is not None and second != first
    assert len(backup_files(db_path)) == 2


def test_interval_can_be_changed(tmp_path):
    """Интервал задаётся параметром: часовая копия не свежая через два часа."""
    db_path = tmp_path / "contracts.db"
    make_database(db_path)

    first = ensure_daily_backup(str(db_path), interval_hours=1)
    age_file(first, hours=2)

    assert is_backup_fresh(str(db_path), interval_hours=1) is False
    assert is_backup_fresh(str(db_path), interval_hours=24) is True


def test_keep_limit_prunes_old_copies(tmp_path):
    """Хранится не больше `keep` копий: старое удаляется."""
    db_path = tmp_path / "contracts.db"
    make_database(db_path)

    directory = security.backup_dir(str(db_path))
    os.makedirs(directory, exist_ok=True)
    for index in range(5):
        old = os.path.join(directory, f"contracts_2026010{index + 1}_030000.db")
        sqlite3.connect(old).close()
        age_file(old, hours=48 + index)

    created = ensure_daily_backup(str(db_path), keep=3)

    assert created is not None
    names = backup_files(db_path)
    assert len(names) == 3, names
    assert os.path.basename(created) in names


def test_backup_does_not_change_source_database(tmp_path):
    """Копирование не трогает рабочую базу: строка на месте, размер тот же."""
    db_path = tmp_path / "contracts.db"
    make_database(db_path)
    before = db_path.read_bytes()

    ensure_daily_backup(str(db_path))

    assert db_path.read_bytes() == before


def test_wal_database_is_backed_up(tmp_path):
    """База в режиме WAL (как у приложения) копируется консистентно."""
    db_path = tmp_path / "contracts.db"
    make_database(db_path)

    created = ensure_daily_backup(str(db_path))

    assert created is not None
    copy = sqlite3.connect(created)
    try:
        assert copy.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        copy.close()


def test_newest_backup_age_is_none_without_copies(tmp_path):
    """Копий нет — возраст не определён (None), а не «свежая»."""
    db_path = tmp_path / "contracts.db"
    make_database(db_path)

    assert newest_backup_age_hours(str(db_path)) is None
    assert is_backup_fresh(str(db_path)) is False


# ─────────────────────────────────────────────────────────────
# 2. Целостность
# ─────────────────────────────────────────────────────────────

def test_integrity_ok_for_working_database(tmp_path):
    """Рабочая база проходит проверку, в ответе — «ok»."""
    db_path = tmp_path / "contracts.db"
    make_database(db_path)

    ok, detail = check_integrity(str(db_path))

    assert ok is True
    assert detail == "ok"


def test_integrity_of_missing_database_is_not_an_error(tmp_path):
    """Базы ещё нет — это не ошибка: первый запуск её создаёт."""
    ok, detail = check_integrity(str(tmp_path / "contracts.db"))

    assert ok is True
    assert "нет" in detail


def test_integrity_detects_corrupt_file(tmp_path):
    """Мусор вместо базы — проверка не пройдена, понятная причина без пути."""
    db_path = tmp_path / "contracts.db"
    db_path.write_bytes(b"this is not a sqlite database at all" * 10)

    ok, detail = check_integrity(str(db_path))

    assert ok is False
    assert detail
    assert str(db_path) not in detail


def test_integrity_check_does_not_leave_connection(tmp_path):
    """После проверки файл можно удалить: соединение закрыто (Windows)."""
    db_path = tmp_path / "contracts.db"
    make_database(db_path)

    assert check_integrity(str(db_path))[0] is True
    os.remove(db_path)

    assert not db_path.exists()
