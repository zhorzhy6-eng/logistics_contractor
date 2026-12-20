#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Unit-тесты core/security.py (PLAN-A S4.2: добивка покрытия M4).

Модуль ограничивает права на файлы (icacls на Windows, chmod на POSIX) и
делает резервные копии базы через VACUUM INTO. До S4.2 собственных тестов
не было (58 %): проверялись только косвенно через моки. Здесь — ветки
выбора ОС, команды icacls, разбор ошибок, chmod/обход папки, ротация копий
и настоящая резервная копия SQLite (файл — во временной папке тестов).
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import security


def _make_db(path: Path) -> None:
    """Маленькая настоящая SQLite-база для проверки резервной копии."""
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("CREATE TABLE t (x TEXT)")
        conn.execute("INSERT INTO t VALUES ('строка')")
        conn.commit()
    finally:
        conn.close()


class _FixedDateTime(datetime):
    """Фиксированное «сейчас» — имя копии не зависит от секунды запуска."""

    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 1, 2, 3, 4, 5)


# ─────────────────────────────────────────────────────────────
# Пользователь и выбор ОС
# ─────────────────────────────────────────────────────────────

def test_is_windows_matches_os_name():
    assert security.is_windows() is (os.name == "nt")


def test_current_user_prefers_domain_and_falls_back(monkeypatch):
    monkeypatch.setenv("USERNAME", "sergey")
    monkeypatch.setenv("USERDOMAIN", "HOME")
    monkeypatch.setenv("USER", "fallback")
    assert security.current_user() == "HOME\\sergey"

    monkeypatch.delenv("USERDOMAIN")
    assert security.current_user() == "sergey"

    monkeypatch.delenv("USERNAME")
    assert security.current_user() == "fallback"

    monkeypatch.delenv("USER")
    assert security.current_user() == ""


def test_restrict_missing_path_returns_false(work_file):
    assert security.restrict_to_current_user("") is False
    assert security.restrict_to_current_user(str(work_file("nope.tmp"))) is False


# ─────────────────────────────────────────────────────────────
# Windows: icacls
# ─────────────────────────────────────────────────────────────

@pytest.fixture
def fake_windows(monkeypatch):
    """Ветка Windows без настоящего icacls: команды только записываются."""
    calls: list[list[str]] = []

    def fake_run(command):
        calls.append(list(command))
        return 0

    monkeypatch.setattr(security, "is_windows", lambda: True)
    monkeypatch.setattr(security, "current_user", lambda: "DOM\\user")
    monkeypatch.setattr(security, "_run_quiet", fake_run)
    return calls


def test_restrict_windows_calls_icacls_for_file(monkeypatch, work_file, fake_windows):
    path = work_file("acl.txt")
    path.write_text("x", encoding="utf-8")

    assert security.restrict_to_current_user(str(path)) is True
    assert fake_windows == [
        ["icacls", str(path), "/inheritance:r"],
        ["icacls", str(path), "/grant:r", "DOM\\user:(F)"],
    ]


def test_restrict_windows_recursive_adds_tree_command(work_file, fake_windows):
    folder = work_file("acl_dir")
    folder.mkdir()

    assert security.restrict_to_current_user(str(folder), recursive=True) is True
    assert fake_windows[-1] == [
        "icacls", str(folder), "/T", "/grant:r", "DOM\\user:(F)",
    ]


def test_restrict_windows_without_user_does_nothing(monkeypatch, work_file, fake_windows):
    path = work_file("acl.txt")
    path.write_text("x", encoding="utf-8")
    monkeypatch.setattr(security, "current_user", lambda: "")

    assert security.restrict_to_current_user(str(path)) is False
    assert fake_windows == []


def test_restrict_windows_nonzero_code_returns_false(monkeypatch, work_file):
    path = work_file("acl.txt")
    path.write_text("x", encoding="utf-8")
    monkeypatch.setattr(security, "is_windows", lambda: True)
    monkeypatch.setattr(security, "current_user", lambda: "DOM\\user")
    monkeypatch.setattr(security, "_run_quiet", lambda command: 5)

    assert security.restrict_to_current_user(str(path)) is False


@pytest.mark.parametrize("error", [
    FileNotFoundError("нет icacls"),
    subprocess.TimeoutExpired("icacls", 30),
    RuntimeError("неожиданная ошибка"),
])
def test_restrict_windows_handles_icacls_errors(monkeypatch, work_file, error):
    path = work_file("acl.txt")
    path.write_text("x", encoding="utf-8")
    monkeypatch.setattr(security, "is_windows", lambda: True)
    monkeypatch.setattr(security, "current_user", lambda: "DOM\\user")

    def raise_error(command):
        raise error

    monkeypatch.setattr(security, "_run_quiet", raise_error)

    assert security.restrict_to_current_user(str(path)) is False


# ─────────────────────────────────────────────────────────────
# _run_quiet: перехват вывода и запасной путь без каналов
# ─────────────────────────────────────────────────────────────

def test_run_quiet_returns_code_and_logs_stderr(monkeypatch):
    seen = {}

    def fake_run(command, **kwargs):
        seen["command"] = command
        seen["kwargs"] = kwargs
        return SimpleNamespace(returncode=1, stdout="", stderr="ошибка icacls")

    monkeypatch.setattr(security.subprocess, "run", fake_run)

    assert security._run_quiet(["icacls", "x"]) == 1
    assert seen["command"] == ["icacls", "x"]
    assert seen["kwargs"]["capture_output"] is True
    assert seen["kwargs"]["timeout"] == security.ICACLS_TIMEOUT
    assert seen["kwargs"]["check"] is False


def test_run_quiet_success_returns_zero(monkeypatch):
    monkeypatch.setattr(
        security.subprocess, "run",
        lambda command, **kwargs: SimpleNamespace(returncode=0, stdout="", stderr=""),
    )
    assert security._run_quiet(["icacls", "x"]) == 0


def test_run_quiet_falls_back_without_capture(monkeypatch):
    calls = []

    def fake_run(command, **kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise OSError("каналы недоступны")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(security.subprocess, "run", fake_run)

    assert security._run_quiet(["icacls", "x"]) == 0
    assert len(calls) == 2
    assert calls[1]["stdout"] is subprocess.DEVNULL
    assert calls[1]["stderr"] is subprocess.DEVNULL


# ─────────────────────────────────────────────────────────────
# POSIX: chmod и обход папки
# ─────────────────────────────────────────────────────────────

def test_restrict_posix_sets_file_and_dir_modes(monkeypatch, work_file):
    folder = work_file("acl_dir")
    folder.mkdir()
    sub = folder / "sub"
    sub.mkdir()
    nested = sub / "f.txt"
    nested.write_text("x", encoding="utf-8")
    chmods: list[tuple[Path, int]] = []

    monkeypatch.setattr(security, "is_windows", lambda: False)
    monkeypatch.setattr(security.os, "chmod", lambda p, m: chmods.append((Path(p), m)))

    assert security.restrict_to_current_user(str(folder), recursive=True) is True
    assert (folder, 0o700) in chmods
    assert (sub, 0o700) in chmods
    assert (nested, 0o600) in chmods

    chmods.clear()
    assert security.restrict_to_current_user(str(nested)) is True
    assert chmods == [(nested, 0o600)]


def test_restrict_posix_error_returns_false(monkeypatch, work_file):
    path = work_file("acl.txt")
    path.write_text("x", encoding="utf-8")
    monkeypatch.setattr(security, "is_windows", lambda: False)

    def bad_chmod(p, mode):
        raise OSError("нет прав")

    monkeypatch.setattr(security.os, "chmod", bad_chmod)

    assert security.restrict_to_current_user(str(path)) is False


# ─────────────────────────────────────────────────────────────
# backup_dir, ротация и размер копии
# ─────────────────────────────────────────────────────────────

def test_backup_dir_and_size_kb(work_file):
    path = work_file("contracts.db")
    assert security.backup_dir(str(path)) == str(path.parent / "backup")
    assert security.backup_size_kb(None) == 0
    assert security.backup_size_kb(str(path)) == 0

    path.write_bytes(b"x" * 2048)
    assert security.backup_size_kb(str(path)) == 2


def test_prune_backups_keeps_newest(work_file):
    folder = work_file("backup")
    folder.mkdir()
    for i in range(4):
        (folder / f"contracts_2026010{i}.db").write_text("x", encoding="utf-8")

    security._prune_backups(str(folder), "contracts_*.db", 2)

    assert sorted(p.name for p in folder.iterdir()) == [
        "contracts_20260102.db", "contracts_20260103.db",
    ]


def test_prune_backups_keep_zero_does_nothing(work_file):
    folder = work_file("backup")
    folder.mkdir()
    (folder / "contracts_1.db").write_text("x", encoding="utf-8")

    security._prune_backups(str(folder), "contracts_*.db", 0)

    assert [p.name for p in folder.iterdir()] == ["contracts_1.db"]


def test_prune_backups_survives_remove_error(monkeypatch, work_file):
    folder = work_file("backup")
    folder.mkdir()
    for i in range(2):
        (folder / f"contracts_{i}.db").write_text("x", encoding="utf-8")

    def busy_remove(path):
        raise OSError("файл занят")

    monkeypatch.setattr(security.os, "remove", busy_remove)

    security._prune_backups(str(folder), "contracts_*.db", 1)
    assert len(list(folder.iterdir())) == 2


# ─────────────────────────────────────────────────────────────
# backup_database: настоящий VACUUM INTO
# ─────────────────────────────────────────────────────────────

def test_backup_database_vacuum_into(monkeypatch, work_file):
    monkeypatch.setattr(security, "datetime", _FixedDateTime)
    folder = work_file("sec_backup_db")
    folder.mkdir()
    db_path = folder / "contracts.db"
    _make_db(db_path)

    target = security.backup_database(str(db_path), keep=3, reason="test")

    assert target is not None
    assert Path(target).is_file()
    assert Path(target).name == "contracts_20260102_030405.db"
    conn = sqlite3.connect(target)
    try:
        assert conn.execute("SELECT x FROM t").fetchall() == [("строка",)]
    finally:
        conn.close()

    # Повтор в ту же секунду: копия с такой меткой уже есть — возвращаем её.
    assert security.backup_database(str(db_path), keep=3) == target


def test_backup_database_skips_missing_file(work_file):
    assert security.backup_database(str(work_file("missing.db"))) is None


def test_backup_database_returns_none_when_backup_dir_is_file(work_file):
    folder = work_file("sec_backup_blocked")
    folder.mkdir()
    db_path = folder / "contracts.db"
    _make_db(db_path)
    backup_path = Path(security.backup_dir(str(db_path)))
    backup_path.write_text("не папка", encoding="utf-8")

    assert security.backup_database(str(db_path)) is None


def test_backup_database_returns_none_on_sqlite_error(work_file):
    db_path = work_file("broken.db")
    db_path.write_text("это не база SQLite", encoding="utf-8")

    assert security.backup_database(str(db_path)) is None
