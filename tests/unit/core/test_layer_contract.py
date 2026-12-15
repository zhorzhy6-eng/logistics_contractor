#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Границы слоёв: страж против новых зависимостей ядра и UI на БД.

Зачем
-----
Ядро (`core/`) не должно знать про края: БД, UI, прикладные сервисы,
внешние API и PyQt5. UI не должен ходить в БД в обход сервисов. На
15.12.2026 (шаг PLAN-A 0.1) нарушения уже есть — они перечислены в
WHITELIST явно, чтобы:

  * новое нарушение сразу краснило тест (список «можно» не растёт сам);
  * исправленное нарушение требовало убрать строку из WHITELIST — иначе
    тест скажет, что запись устарела;
  * цель этапа 6 плана А была видна числом: `core` → края 7 файлов → 1
    (`selftest`), `ui` → `db` 19 файлов → 6 (CRUD-экраны справочников).

Сканер — общий с `tools/plan_a_metrics.py` (M3): те же правила и тот же
обход AST, поэтому цифры в `PLAN_A_BASELINE.md` и страж не разъедутся.
Импорты ищутся на всех уровнях (включая ленивые внутри функций) — иначе
`core/mirror.py` с импортом `ui` внутри функции прошёл бы незамеченным.

Запуск:
    pytest tests/unit/core/test_layer_contract.py -o addopts="" -v
"""

from __future__ import annotations

import pytest

from tools.plan_a_metrics import ROOT, load_layers

#: Правило → человекочитаемое название для сообщения об ошибке.
RULE_TITLES = {
    "core_to_db": "`core` → `db`",
    "core_to_ui": "`core` → `ui`",
    "core_to_services": "`core` → `services`",
    "core_to_infrastructure": "`core` → `infrastructure`",
    "core_qt": "`core` → PyQt5",
    "ui_to_db": "`ui` → `db`",
}

#: Известные нарушения на 15.12.2026 (PLAN-A 0.1). Список только УМЕНЬШАЕТСЯ.
#:
#: * `core → db`: diagnostics, legal_indexer, legal_parser — прикладные
#:   вещи, в S6.1 уезжают в services; selftest — точка входа сборки.
#: * `core → ui`: mirror — импорт окна внутри функции; в S6.1 заменяется
#:   передачей резолвера окон.
#: * `core → services`/`infrastructure`: `core/__init__.py` и
#:   `core/agent/__init__.py` держат алиасы старых путей (совместимость),
#:   selftest — проверка сборки.
#: * `core → PyQt5`: diagnostics (уедет в services) и qt_crash_handler
#:   (Qt-диагностика; кандидат на перенос — решить в S6.1).
#: * `ui → db`: 19 файлов; в S6.2–S6.3 остаются 6 CRUD-экранов справочников.
WHITELIST = {
    "core_to_db": frozenset({
        "core/diagnostics.py",
        "core/legal_indexer.py",
        "core/legal_parser.py",
        "core/selftest.py",
    }),
    "core_to_ui": frozenset({
        "core/mirror.py",
    }),
    "core_to_services": frozenset({
        "core/__init__.py",
        "core/agent/__init__.py",
        "core/selftest.py",
    }),
    "core_to_infrastructure": frozenset({
        "core/__init__.py",
        "core/selftest.py",
    }),
    "core_qt": frozenset({
        "core/diagnostics.py",
        "core/qt_crash_handler.py",
    }),
    "ui_to_db": frozenset({
        "ui/address_book_audit_dialog.py",
        "ui/address_book_dialog.py",
        "ui/carrier_drivers_dialog.py",
        "ui/contracts_journal_dialog.py",
        "ui/db_manager_dialog.py",
        "ui/db_manager_editors.py",
        "ui/db_manager_tree.py",
        "ui/driver_carrier_dialog.py",
        "ui/etrn_dialog.py",
        "ui/legal_settings.py",
        "ui/main_window/__init__.py",
        "ui/main_window/contract.py",
        "ui/main_window/driver_match.py",
        "ui/main_window/layout.py",
        "ui/main_window/load.py",
        "ui/main_window/save.py",
        "ui/model_specs_dialog.py",
        "ui/tabs/contract_tab.py",
        "ui/tabs/driver_tab.py",
    }),
}


@pytest.fixture(scope="module")
def scan() -> dict:
    """Один обход проекта на модуль тестов (AST-скан ~1 с)."""
    return load_layers()


@pytest.fixture(scope="module")
def actual_edges(scan: dict) -> dict[str, set[str]]:
    """Фактические нарушения: правило → множество файлов."""
    return {rule: set(paths) for rule, paths in scan["edges"].items()}


def test_scan_sees_all_layers_and_rules(scan: dict) -> None:
    """Сканер действительно обошёл проект, а не вернул пустоту."""
    layers = scan["layers"]
    assert layers["core"]["files"] >= 70, layers["core"]
    assert layers["ui"]["files"] >= 70, layers["ui"]
    assert scan["files_total"] >= 200, scan["files_total"]
    assert set(WHITELIST) <= set(scan["edges"]), (
        f"в скане нет правил: {sorted(set(WHITELIST) - set(scan['edges']))}"
    )


def test_whitelist_files_exist() -> None:
    """Каждый файл из WHITELIST существует — иначе запись протухла."""
    missing = sorted(
        path for paths in WHITELIST.values() for path in paths
        if not (ROOT / path).is_file()
    )
    assert missing == [], f"в WHITELIST несуществующие файлы: {missing}"


@pytest.mark.parametrize("rule", sorted(WHITELIST))
def test_no_new_layer_violations(rule: str, actual_edges: dict[str, set[str]]) -> None:
    """
    Новых нарушений нет: всё, что нашёл скан, должно быть в WHITELIST.

    Сообщение показывает ровно новые файлы — их и надо чинить, а не
    расширять список «можно».
    """
    new = sorted(actual_edges.get(rule, set()) - WHITELIST[rule])
    assert new == [], (
        f"новое нарушение границ слоёв ({RULE_TITLES[rule]}): {new}. "
        "Импорт надо убрать (или заменить зависимость через сервис/интерфейс), "
        "а не добавлять файл в WHITELIST."
    )


@pytest.mark.parametrize("rule", sorted(WHITELIST))
def test_whitelist_has_no_stale_entries(rule: str, actual_edges: dict[str, set[str]]) -> None:
    """
    В WHITELIST нет исправленных нарушений.

    Нарушение починили — уберите файл из WHITELIST: список показывает
    реальный долг, а не историю. Это же условие закрывает цель этапа 6
    (7 → 1 и 19 → 6).
    """
    stale = sorted(WHITELIST[rule] - actual_edges.get(rule, set()))
    assert stale == [], (
        f"в WHITELIST устаревшие записи ({RULE_TITLES[rule]}): {stale}. "
        "Нарушение исправлено — уберите эти файлы из WHITELIST."
    )
