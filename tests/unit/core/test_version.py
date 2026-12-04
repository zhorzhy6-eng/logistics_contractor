#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Единый источник версии (core/version.py).

Зачем
-----
До 04.12.2026 номер версии жил в четырёх местах и разошёлся: `APP_VERSION`
в `core/diagnostics.py`, `version` в `pyproject.toml`, строки в
`installer.iss` и раздел в `CHANGELOG.md`. Диагностика и установщик
показывали 1.4.1, хотя с 18.10 вышло два месяца изменений.

Теперь номер задаётся один раз в `core/version.py`, а этот файл проверяет,
что остальные места ему соответствуют. Тест специально читает файлы как
текст: в `pyproject.toml` и `installer.iss` версию нельзя импортировать.
"""

import re
from pathlib import Path

import pytest

from core import version
from core import diagnostics


PROJECT_ROOT = next(
    _path for _path in Path(__file__).resolve().parents
    if (_path / "pytest.ini").is_file()
)


def test_version_has_semver_shape():
    """Версия — три числа через точку."""
    parts = version.APP_VERSION.split(".")
    assert len(parts) == 3
    assert [part.isdigit() for part in parts] == [True, True, True]


def test_version_tuple_matches_text():
    """`version_tuple()` — те же числа, что в строке."""
    assert version.version_tuple() == tuple(int(p) for p in version.APP_VERSION.split("."))


def test_version_date_is_iso():
    """Дата выпуска — ГГГГ-ММ-ДД (её видит отчёт диагностики)."""
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", version.VERSION_DATE)


def test_version_label_contains_name_and_number():
    """Подпись для отчёта: название и номер."""
    assert version.version_label() == f"Logistics Contractor {version.APP_VERSION}"


def test_bad_version_fails_loudly(monkeypatch):
    """Кривая версия — ValueError, а не мусор в отчёте."""
    monkeypatch.setattr(version, "APP_VERSION", "1.5")

    with pytest.raises(ValueError):
        version.version_tuple()


def test_diagnostics_uses_the_same_numbers():
    """`core.diagnostics` реэкспортирует версию, а не держит свою копию."""
    assert diagnostics.APP_VERSION == version.APP_VERSION
    assert diagnostics.APP_NAME == version.APP_NAME


def test_pyproject_version_matches():
    """`pyproject.toml` — та же версия (метаданные пакета)."""
    text = (PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    found = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)

    assert found is not None, "в pyproject.toml нет version"
    assert found.group(1) == version.APP_VERSION


def test_installer_version_matches():
    """`installer.iss` — те же версия и имя файла установщика."""
    text = (PROJECT_ROOT / "installer.iss").read_text(encoding="utf-8")
    number = version.APP_VERSION

    assert f"AppVersion={number}" in text
    assert f"AppVerName=Logistics Contractor {number}" in text
    assert f"OutputBaseFilename=LogisticsContractor_Setup_v{number}" in text
    assert f"Setup_v{number}.exe" in text


def test_changelog_has_release_section():
    """В CHANGELOG есть раздел этой версии с датой выпуска."""
    text = (PROJECT_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")

    assert f"## [{version.APP_VERSION}] — {version.VERSION_DATE}" in text
