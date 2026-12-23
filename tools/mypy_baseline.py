#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Страж «mypy не растёт» (PLAN-A, S5.1).

Зачем
-----
В S5.1 `core` и `main.py` доведены до нуля ошибок mypy. Остальные слои
(services, db, infrastructure, ui) пока проверяются только по счётчику:
их ошибки не чиним массово, но и новые добавлять нельзя. Скрипт запускает
mypy по всем слоям сразу, раскладывает ошибки по верхнему каталогу и
сверяет с `mypy-baseline.json` в корне проекта.

Правила
-------
  * core и main.py — всегда 0 ошибок;
  * остальные слои — не больше числа из baseline;
  * если ошибок стало меньше — это OK, baseline можно понизить `--update`.

Запуск
------
    python tools/mypy_baseline.py            # проверка (0 — OK, 1 — рост)
    python tools/mypy_baseline.py --update   # переписать baseline по факту

`--update` — только осознанное изменение baseline (например, после шага,
который честно уменьшил число ошибок или добавил новый слой).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Mapping, Optional, Sequence

#: Корень проекта — от этого файла (tools/mypy_baseline.py).
ROOT = Path(__file__).resolve().parent.parent
BASELINE_PATH = ROOT / "mypy-baseline.json"

#: Слои, которые меряет страж. main.py — точка входа, отдельный ключ.
LAYERS: tuple[str, ...] = (
    "core", "main", "services", "db", "infrastructure", "ui",
)

#: Цели вызова mypy (порядок — как в отчётах).
TARGETS: tuple[str, ...] = (
    "core", "main.py", "services", "db", "infrastructure", "ui",
)

#: Слои, где ошибок быть не должно вовсе.
ZERO_LAYERS: tuple[str, ...] = ("core", "main")


def layer_of(filename: str) -> str:
    """Имя слоя по пути файла из вывода mypy (``core\\x.py`` → ``core``)."""
    normalized = str(filename or "").replace("\\", "/")
    head = normalized.split("/", 1)[0]
    if head == "main.py":
        return "main"
    return head


def parse_errors(output: str) -> dict[str, int]:
    """Строки JSON-вывода mypy (``--output json``) → счётчик ошибок по слоям.

    Считаются только записи с ``severity == "error"``; примечания (`note`)
    не считаются. Строки, не являющиеся JSON (если mypy их всё же напечатал),
    молча пропускаются — их наличие ловит проверка кода возврата в `run_mypy`.
    """
    counts: dict[str, int] = {name: 0 for name in LAYERS}
    for line in output.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(record, dict) or record.get("severity") != "error":
            continue
        layer = layer_of(str(record.get("file", "")))
        counts[layer] = counts.get(layer, 0) + 1
    return counts


def compare_counts(
    actual: Mapping[str, int], baseline: Mapping[str, int]
) -> tuple[list[str], list[str]]:
    """Сверка фактических счётчиков с baseline.

    :return: (проблемы, улучшения). Проблема — рост сверх baseline или
        ненулевые ошибки в core/main; улучшение — ошибок стало меньше
        (не ошибка, но повод понизить baseline).
    """
    problems: list[str] = []
    improvements: list[str] = []

    for name in ZERO_LAYERS:
        got = int(actual.get(name, 0))
        if got > 0:
            problems.append(f"{name}: {got} ошибок — должно быть 0")

    for name in LAYERS:
        if name in ZERO_LAYERS:
            continue
        limit = int(baseline.get(name, 0))
        got = int(actual.get(name, 0))
        if got > limit:
            problems.append(
                f"{name}: {got} ошибок > baseline {limit} (+{got - limit})"
            )
        elif got < limit:
            improvements.append(
                f"{name}: {got} ошибок < baseline {limit} "
                f"(-{limit - got}) — можно обновить baseline"
            )

    return problems, improvements


def run_mypy(targets: Sequence[str] = TARGETS) -> tuple[dict[str, int], int, str]:
    """Запуск mypy по слоям. → (счётчики, код возврата, stderr)."""
    command = [
        sys.executable, "-m", "mypy", *targets,
        "--output", "json", "--no-error-summary",
    ]
    completed = subprocess.run(
        command, cwd=str(ROOT), capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    return parse_errors(completed.stdout), completed.returncode, completed.stderr.strip()


def _format_report(
    actual: Mapping[str, int],
    baseline: Mapping[str, int],
    problems: Sequence[str],
    improvements: Sequence[str],
) -> list[str]:
    lines = ["mypy baseline: слой — факт / baseline"]
    for name in LAYERS:
        limit = 0 if name in ZERO_LAYERS else int(baseline.get(name, 0))
        lines.append(f"  {name}: {int(actual.get(name, 0))} / {limit}")
    lines.extend(f"  ПРОБЛЕМА: {text}" for text in problems)
    lines.extend(f"  запас: {text}" for text in improvements)
    lines.append("ИТОГ: " + ("OK — роста нет" if not problems else "FAIL — mypy вырос"))
    return lines


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Проверка «mypy не растёт» по mypy-baseline.json (PLAN-A S5.1)",
    )
    parser.add_argument(
        "--update", action="store_true",
        help="перезаписать mypy-baseline.json текущими счётчиками",
    )
    args = parser.parse_args(argv)

    actual, code, stderr = run_mypy()
    total = sum(actual.values())
    if code not in (0, 1) or (code == 1 and total == 0):
        print("mypy не дал пригодного результата "
              f"(код возврата {code}, ошибок в JSON {total})")
        if stderr:
            print(stderr)
        return 2

    if args.update:
        zero_problems = [
            f"{name}: {int(actual.get(name, 0))} ошибок — должно быть 0"
            for name in ZERO_LAYERS if int(actual.get(name, 0)) > 0
        ]
        if zero_problems:
            print("baseline не обновлён: " + "; ".join(zero_problems))
            return 1
        baseline = {name: int(actual.get(name, 0)) for name in LAYERS}
        BASELINE_PATH.write_text(
            json.dumps(baseline, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8", errors="strict",
        )
        print(f"mypy-baseline.json обновлён: {baseline}")
        return 0

    if not BASELINE_PATH.is_file():
        print(f"нет файла baseline: {BASELINE_PATH}")
        return 2
    try:
        baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8", errors="strict"))
    except (OSError, ValueError) as error:
        print(f"baseline не прочитан: {type(error).__name__}: {error}")
        return 2
    if not isinstance(baseline, dict):
        print("baseline не является объектом JSON")
        return 2

    problems, improvements = compare_counts(actual, baseline)
    print("\n".join(_format_report(actual, baseline, problems, improvements)))
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
