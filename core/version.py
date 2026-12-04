#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Единый источник версии программы.

Зачем
-----
До шага 04.12.2026 «версия» жила в четырёх местах и расходилась: в
`core/diagnostics.py` (`APP_VERSION`), в `pyproject.toml`, в `installer.iss`
(AppVersion / AppVerName / OutputBaseFilename) и в `CHANGELOG.md`. Версия
оставалась 1.4.1 с 18.10.2026, хотя с тех пор вышло два месяца изменений
(импорт таблиц, журнал договоров, автосохранение…): установщик отдавал
более старую программу, а диагностика — номер, которого никто не проверял.

Здесь номер задаётся ОДИН раз. Остальные места обязаны ему соответствовать,
и это проверяет тест `tests/unit/core/test_version.py`:

* `core/diagnostics.py` — берёт `APP_VERSION`/`APP_NAME` отсюда;
* `pyproject.toml` — `version = "…"`;
* `installer.iss` — `AppVersion`, `AppVerName`, `OutputBaseFilename`;
* `CHANGELOG.md` — раздел `## [1.5.0] — <дата>`.

Порядок выпуска: поднять `APP_VERSION` и `VERSION_DATE` здесь → дописать
раздел в CHANGELOG → обновить строки в `installer.iss` → прогнать тест
версии → собрать exe и установщик.

Схема нумерации — SemVer: MAJOR.MINOR.PATCH.
"""

#: Название программы для отчётов и окон (в папках данных — другое имя,
#: `core/data_paths.APP_NAME` = «LogisticsContractor», без пробела).
APP_NAME = "Logistics Contractor"

#: Версия программы. Поднимается вручную при выпуске (см. docstring).
APP_VERSION = "1.5.0"

#: Дата выпуска версии (YYYY-MM-DD) — для CHANGELOG и отчёта диагностики.
VERSION_DATE = "2026-12-04"


def version_tuple() -> tuple:
    """
    Версия числом: «1.5.0» → (1, 5, 0).

    :raises ValueError: строка не вида «X.Y.Z» — тогда сравнивать версии
        нельзя, и лучше упасть на тесте, чем показывать мусор оператору.
    """
    parts = APP_VERSION.split(".")
    if len(parts) != 3:
        raise ValueError(f"APP_VERSION должен быть X.Y.Z, а не {APP_VERSION!r}")
    return tuple(int(part) for part in parts)


def version_label() -> str:
    """«Logistics Contractor 1.5.0» — для заголовков отчёта и письма."""
    return f"{APP_NAME} {APP_VERSION}"


__all__ = [
    "APP_NAME",
    "APP_VERSION",
    "VERSION_DATE",
    "version_label",
    "version_tuple",
]
