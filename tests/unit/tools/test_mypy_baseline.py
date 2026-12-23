#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Страж типизации (PLAN-A S5.1): mypy не растёт, core/main — по нулям.

Проверяется только логика сверки `tools/mypy_baseline.py`: сам mypy в
unit-тесте не запускается (это долго и не нужно для проверки правила).
Запуск mypy по слоям — `python tools/mypy_baseline.py`.
"""

from __future__ import annotations

import json

from tools import mypy_baseline


def test_parse_errors_counts_only_errors_by_layer():
    output = "\n".join([
        json.dumps({"file": "services\\x.py", "severity": "error", "message": "a"}),
        json.dumps({"file": "services\\x.py", "severity": "note", "message": "b"}),
        json.dumps({"file": "ui\\main_window\\window.py", "severity": "error",
                    "message": "c"}),
        json.dumps({"file": "main.py", "severity": "error", "message": "d"}),
        "не JSON — игнорируется",
    ])
    counts = mypy_baseline.parse_errors(output)
    assert counts["services"] == 1
    assert counts["ui"] == 1
    assert counts["main"] == 1
    assert counts["core"] == 0


def test_layer_of_maps_windows_and_posix_paths():
    assert mypy_baseline.layer_of("core\\etrn\\parser.py") == "core"
    assert mypy_baseline.layer_of("ui/main_window/window.py") == "ui"
    assert mypy_baseline.layer_of("main.py") == "main"


def test_compare_counts_allows_baseline_and_decrease():
    baseline = {"core": 0, "main": 0, "services": 16, "db": 45,
                "infrastructure": 12, "ui": 587}
    actual = dict(baseline, services=15)
    problems, improvements = mypy_baseline.compare_counts(actual, baseline)
    assert problems == []
    assert len(improvements) == 1 and "services" in improvements[0]


def test_compare_counts_fails_on_growth():
    baseline = {"core": 0, "main": 0, "services": 16, "db": 45,
                "infrastructure": 12, "ui": 587}
    actual = dict(baseline, services=17)
    problems, _ = mypy_baseline.compare_counts(actual, baseline)
    assert any("services" in problem and "+1" in problem for problem in problems)


def test_compare_counts_fails_on_any_core_or_main_error():
    baseline = {"core": 0, "main": 0}
    actual = {"core": 1, "main": 1}
    problems, _ = mypy_baseline.compare_counts(actual, baseline)
    assert len(problems) == 2
    assert any(problem.startswith("core:") for problem in problems)
    assert any(problem.startswith("main:") for problem in problems)


def test_baseline_file_keeps_core_and_main_at_zero():
    baseline = json.loads(
        mypy_baseline.BASELINE_PATH.read_text(encoding="utf-8", errors="strict")
    )
    assert baseline["core"] == 0
    assert baseline["main"] == 0
    assert set(baseline) == set(mypy_baseline.LAYERS)
