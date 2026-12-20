#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Страж CI (PLAN-A S4.2): все файлы tests/ui запускаются частями workflow.

До S4.2 `.github/workflows/tests.yml` перечислял UI-части руками, и 20 файлов
(436 тест-функций, включая окно ЭТрН) в CI не запускались — при зелёном CI.
Здесь закреплено:

  * части покрывают ВСЕ `tests/ui/**/test_*.py` и не дублируют файлы;
  * имена частей совпадают с `.ci/publish_failures.ps1 -Parts`;
  * у каждой части свой basetemp/junit, общий `--cov-append` и `coverage xml`;
  * порог `--cov-fail-under=80` считается по объединённому покрытию
    unit+integration (unit отдаёт данные артефактом, integration дописывает);
  * в unit-job идёт корневой страж раскладки `tests/test_tests_layout.py`,
    а ruff в lint-job закреплён по версии.

Запуск: pytest tests/unit/tools/test_ci_ui_parts.py -o addopts="" -q
"""

from __future__ import annotations

import re
from pathlib import Path

PROJECT_ROOT = next(
    _path for _path in Path(__file__).resolve().parents
    if (_path / "pytest.ini").is_file()
)
WORKFLOW = PROJECT_ROOT / ".github" / "workflows" / "tests.yml"
UI_DIR = PROJECT_ROOT / "tests" / "ui"


def _workflow() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def _ui_parts(text: str | None = None) -> list[tuple[str, list[str]]]:
    """Части UI-job: [(имя, [цели...]), ...] из `$parts = [ordered]@{...}`."""
    source = _workflow() if text is None else text
    block = re.search(r"\$parts\s*=\s*\[ordered\]@\{(.*?)\n\s*\}", source, flags=re.S)
    assert block is not None, "в workflow не найден блок $parts"
    return [
        (match.group(1), re.findall(r"'([^']+)'", match.group(2)))
        for match in re.finditer(r"'([a-z_0-9]+)'\s*=\s*@\((.*?)\)",
                                 block.group(1), flags=re.S)
    ]


def _part_files(targets: list[str]) -> list[str]:
    """Файлы tests/ui, которые покрывает часть (каталог разворачивается)."""
    found: list[str] = []
    for target in targets:
        if target.startswith("--ignore="):
            continue
        path = PROJECT_ROOT / target
        if path.is_dir():
            found.extend(p.relative_to(PROJECT_ROOT).as_posix()
                         for p in path.rglob("test_*.py"))
        elif path.is_file():
            found.append(target)
    return sorted(found)


def _command_text(block: str) -> str:
    """Строки блока без комментариев (`# ...`) — чтобы не ловить флаги в тексте."""
    return "\n".join(line for line in block.splitlines()
                     if not line.lstrip().startswith("#"))


def test_ci_ui_parts_cover_all_ui_test_files():
    """Каждый test_*.py из tests/ui попадает ровно в одну часть UI-job."""
    covered: dict[str, str] = {}
    duplicates: list[str] = []
    unknown: list[str] = []
    for name, targets in _ui_parts():
        for target in targets:
            if target.startswith("--ignore="):
                continue
            if not (PROJECT_ROOT / target).exists():
                unknown.append(target)
                continue
            for rel in _part_files([target]):
                if rel in covered:
                    duplicates.append(f"{rel}: {covered[rel]} и {name}")
                covered[rel] = name

    actual = sorted(p.relative_to(PROJECT_ROOT).as_posix()
                    for p in UI_DIR.rglob("test_*.py"))
    missing = [rel for rel in actual if rel not in covered]
    assert unknown == [], f"в частях несуществующие пути: {unknown}"
    assert duplicates == [], f"файл запускается дважды: {duplicates}"
    assert missing == [], f"вне CI остались файлы tests/ui ({len(missing)}): {missing}"


def test_ci_ui_parts_match_publish_failures():
    """`-Parts` в publish_failures — ровно `ui-<часть>` для каждой части UI."""
    text = _workflow()
    calls = re.findall(r"publish_failures\.ps1\s+-Parts\s+([^\s]+)", text)
    ui_lists = [call.split(",") for call in calls if call.startswith("ui-")]
    assert len(ui_lists) == 1, f"ожидался один вызов -Parts для UI: {calls}"
    assert ui_lists[0] == [f"ui-{name}" for name, _ in _ui_parts(text)]


def test_ci_ui_run_gives_each_part_own_basetemp_and_junit():
    """У части свои basetemp/junit, общий --cov-append и coverage xml в конце."""
    text = _workflow()
    ui_run = text.split("name: Run UI tests", 1)[1].split("- name: Publish failures", 1)[0]
    assert '--basetemp="tests/_tmp/_ci_$part"' in ui_run
    assert '--junitxml="tests/_tmp/junit-ui-$part.xml"' in ui_run
    assert "--cov-append" in ui_run
    assert "python -m coverage xml -o tests/_tmp/coverage-ui.xml" in ui_run
    assert "$failed = 0" in ui_run and "exit $failed" in ui_run


def test_ci_coverage_gate_uses_combined_unit_and_integration():
    """Порог 80 % — для объединённого покрытия unit+integration (M4)."""
    text = _workflow()
    unit_job = text.split("\n  test-unit:", 1)[1].split("\n  test-integration:", 1)[0]
    integ_job = text.split("\n  test-integration:", 1)[1].split("\n  test-ui:", 1)[0]
    unit_run = unit_job.split("name: Run unit tests", 1)[1].split("- name: Publish failures", 1)[0]

    assert "--cov-fail-under=80" in integ_job, "в integration нет порога 80 %"
    assert "--cov-fail-under" not in _command_text(unit_run), (
        "unit сам по себе порог 80 % не тянет — порог только после --cov-append"
    )
    assert "coverage-unit-data" in unit_job and "coverage-unit-data" in integ_job
    assert "coverage-unit.data" in unit_job and "coverage-unit.data" in integ_job
    assert "--cov-append" in integ_job
    for package in ("core", "db", "services", "infrastructure"):
        assert f"--cov={package}" in unit_job
        assert f"--cov={package}" in integ_job
    for package in ("ui", "main"):
        assert f"--cov={package}" not in unit_job
        assert f"--cov={package}" not in integ_job


def test_ci_unit_job_runs_layout_guard():
    """Корневой страж раскладки tests/test_tests_layout.py теперь идёт в CI."""
    text = _workflow()
    unit_job = text.split("\n  test-unit:", 1)[1].split("\n  test-integration:", 1)[0]
    unit_run = unit_job.split("name: Run unit tests", 1)[1].split("- name: Publish failures", 1)[0]
    assert "tests/test_tests_layout.py" in unit_run


def test_ci_ruff_version_is_pinned():
    """ruff в lint-job закреплён: плавающий pip install ruff ломал CI (F402)."""
    text = _workflow()
    lint_job = text.split("\n  lint:", 1)[1].split("\n  build:", 1)[0]
    assert re.search(r"pip install ruff==\d+\.\d+\.\d+", lint_job), (
        "ruff в CI должен быть закреплён точной версией"
    )
