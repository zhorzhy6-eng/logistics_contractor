#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Метрики плана А (шаг 0.1): замер «до» и повторный замер после каждого шага.

Считает по исходникам приложения (core, services, ui, db, infrastructure,
main.py) то, что зафиксировано в docs/PLAN_A_BASELINE.md:

  * M1 — размер горячих модулей (строки файлов/классов, число методов);
  * M2 — функции со сложностью > 25 и длиной > 80 строк;
  * M3 — импорты между слоями (ядро → края, UI → БД);
  * M6 — доля аннотированных аргументов, число Any, старый стиль typing;
  * тесты — число файлов/тест-функций, parametrize, property-based.

Сложность приблизительная (как в ручном AST-скане 15.12.2026): каждое
ветвление (if/for/while/try/except/comprehension-if/IfExp) и каждый
дополнительный операнд BoolOp дают +1. Это не эталон McCabe, а сравнимая
между шагами величина.

Запуск:
    python tools/plan_a_metrics.py
    python tools/plan_a_metrics.py --json _artifacts/plan_a_baseline/metrics.json

Только чтение: файлы проекта не изменяются.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

ROOT = Path(__file__).resolve().parent.parent
LAYERS = ("core", "services", "ui", "db", "infrastructure")
EXTRA_FILES = ("main.py",)
HOT_FILES = (
    "ui/etrn_dialog.py",
    "core/contracts/perevozka/generator.py",
    "ui/tabs/contract_tab.py",
)
HOT_FUNCTIONS = ("_build_replacements_map", "_apply_incoming")
SKIP_DIRS = {"__pycache__", ".pytest_cache", ".ruff_cache", "build", "dist"}
TEST_DIR = ROOT / "tests"


def iter_py(path: Path) -> Iterable[Path]:
    """Все .py под путём; служебные и сборочные папки пропускаются."""
    if path.is_file():
        yield path
        return
    for child in sorted(path.iterdir()):
        if child.is_dir():
            if child.name in SKIP_DIRS or child.name.startswith("."):
                continue
            yield from iter_py(child)
        elif child.suffix == ".py":
            yield child


def app_files() -> List[Path]:
    files: List[Path] = []
    for layer in LAYERS:
        files.extend(iter_py(ROOT / layer))
    for extra in EXTRA_FILES:
        candidate = ROOT / extra
        if candidate.is_file():
            files.append(candidate)
    return files


def span(node: ast.AST) -> int:
    return (getattr(node, "end_lineno", None) or node.lineno) - node.lineno + 1


def complexity(node: ast.AST) -> int:
    score = 0
    for child in ast.walk(node):
        if isinstance(child, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.ExceptHandler)):
            score += 1
        elif isinstance(child, ast.BoolOp):
            score += len(child.values) - 1
        elif isinstance(child, ast.IfExp):
            score += 1
        elif isinstance(child, ast.comprehension):
            score += len(child.ifs)
    return score


def walk_defs(node: ast.AST, path: str, prefix: str,
              classes: List[Dict[str, Any]], functions: List[Dict[str, Any]]) -> None:
    """Собирает классы и функции (включая методы и вложенные) рекурсивно."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.ClassDef):
            methods = [c for c in child.body
                       if isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef))]
            classes.append({
                "path": path,
                "name": prefix + child.name,
                "lineno": child.lineno,
                "lines": span(child),
                "methods": len(methods),
            })
            walk_defs(child, path, prefix + child.name + ".", classes, functions)
        elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            funcs = [a for a in child.args.posonlyargs + child.args.args + child.args.kwonlyargs]
            functions.append({
                "path": path,
                "name": prefix + child.name,
                "lineno": child.lineno,
                "lines": span(child),
                "cx": complexity(child),
                "args": len(funcs),
                "annotated": sum(1 for a in funcs if a.annotation is not None),
            })
            walk_defs(child, path, prefix, classes, functions)
        else:
            walk_defs(child, path, prefix, classes, functions)


def module_imports(tree: ast.AST) -> List[Tuple[str, bool]]:
    """(корень модуля, PyQt5 ли это) по всем import/from в файле."""
    found: List[Tuple[str, bool]] = []
    for node in ast.walk(tree):
        names: List[str] = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module]
        for name in names:
            root = name.split(".")[0]
            found.append((root, root == "PyQt5"))
    return found


def load_layers() -> Dict[str, Any]:
    layer_stats = {layer: {"files": 0, "lines": 0} for layer in LAYERS}
    layer_stats["main"] = {"files": 0, "lines": 0}
    classes: List[Dict[str, Any]] = []
    functions: List[Dict[str, Any]] = []
    file_lines: Dict[str, int] = {}
    annotations = {"args": 0, "annotated": 0}
    edge = {"core_to_db": [], "core_to_ui": [], "core_to_services": [],
            "core_to_infrastructure": [], "core_qt": [], "ui_to_db": []}
    any_count = 0
    old_typing = {"Optional": 0, "Dict": 0, "List": 0, "Tuple": 0}

    for path in app_files():
        rel = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        try:
            tree = ast.parse(text)
        except SyntaxError as exc:  # не должно случаться; фиксируем, не падаем
            print(f"SYNTAX ERROR {rel}: {exc}", file=sys.stderr)
            continue
        lines = len(text.splitlines())
        file_lines[rel] = lines
        layer = rel.split("/")[0] if "/" in rel else "main"
        layer_stats.setdefault(layer, {"files": 0, "lines": 0})
        layer_stats[layer]["files"] += 1
        layer_stats[layer]["lines"] += lines

        walk_defs(tree, rel, "", classes, functions)

        any_count += len(re.findall(r"\bAny\b", text))
        for key in old_typing:
            old_typing[key] += len(re.findall(rf"\b{key}\[", text))

        imported = module_imports(tree)
        roots = {name for name, _ in imported}
        if layer == "core":
            for target, bucket in (("db", "core_to_db"), ("ui", "core_to_ui"),
                                   ("services", "core_to_services"),
                                   ("infrastructure", "core_to_infrastructure")):
                if target in roots:
                    edge[bucket].append(rel)
            if any(is_qt for _, is_qt in imported):
                edge["core_qt"].append(rel)
        if layer == "ui" and "db" in roots:
            edge["ui_to_db"].append(rel)

    for func in functions:
        annotations["args"] += func["args"]
        annotations["annotated"] += func["annotated"]

    # Для сравнения между шагами: номера строк не нужны, но они помогают искать.
    hot = []
    for rel in HOT_FILES:
        hot.append({"path": rel, "lines": file_lines.get(rel, 0)})
    return {
        "layers": layer_stats,
        "files_total": sum(v["files"] for v in layer_stats.values()),
        "lines_total": sum(v["lines"] for v in layer_stats.values()),
        "classes": classes,
        "functions": functions,
        "hot_files": hot,
        "hot_functions": [
            {"name": f["name"], "path": f["path"], "lines": f["lines"],
             "cx": f["cx"], "lineno": f["lineno"]}
            for f in functions if f["name"].rsplit(".", 1)[-1] in HOT_FUNCTIONS
        ],
        "annotations": annotations,
        "any_count": any_count,
        "old_typing": old_typing,
        "edges": edge,
    }


def load_tests() -> Dict[str, Any]:
    files = [p for p in sorted(TEST_DIR.rglob("test_*.py"))
             if "_tmp" not in p.parts and "__pycache__" not in p.parts]
    test_funcs = 0
    parametrize = 0
    given = 0
    hypothesis_imports = 0
    for path in files:
        text = path.read_text(encoding="utf-8", errors="replace")
        test_funcs += len(re.findall(r"^\s*def test_", text, flags=re.M))
        parametrize += len(re.findall(r"@pytest\.mark\.parametrize", text))
        given += len(re.findall(r"@given\b", text))
        hypothesis_imports += len(re.findall(r"\b(?:from|import)\s+hypothesis\b", text))
    by_layer: Dict[str, int] = {}
    for path in files:
        rel = path.relative_to(TEST_DIR).as_posix()
        part = rel.split("/")[0] if "/" in rel else "root"
        by_layer[part] = by_layer.get(part, 0) + 1
    return {
        "files": len(files),
        "files_by_layer": by_layer,
        "test_functions": test_funcs,
        "parametrize": parametrize,
        "given": given,
        "hypothesis_imports": hypothesis_imports,
    }


def build_report() -> Dict[str, Any]:
    data = load_layers()
    data["tests"] = load_tests()

    functions = data["functions"]
    classes = data["classes"]
    data["summary"] = {
        "m1_etrn_dialog_lines": next((h["lines"] for h in data["hot_files"]
                                      if h["path"] == "ui/etrn_dialog.py"), 0),
        "m1_perevozka_generator_lines": next(
            (h["lines"] for h in data["hot_files"]
             if h["path"] == "core/contracts/perevozka/generator.py"), 0),
        "m2_functions_cx_gt_25": sum(1 for f in functions if f["cx"] > 25),
        "m2_functions_gt_80_lines": sum(1 for f in functions if f["lines"] > 80),
        "m3_core_to_edges_files": len(set(data["edges"]["core_to_db"] + data["edges"]["core_to_ui"]
                                          + data["edges"]["core_to_services"]
                                          + data["edges"]["core_to_infrastructure"])),
        "m3_ui_to_db_files": len(data["edges"]["ui_to_db"]),
        "m5_property_cases": data["tests"]["given"],
        "m6_args_annotated_pct": round(
            100.0 * data["annotations"]["annotated"] / max(data["annotations"]["args"], 1), 1),
    }
    return data


def render_markdown(data: Dict[str, Any]) -> str:
    s = data["summary"]
    lines: List[str] = []
    add = lines.append
    add("## Сводка")
    add("")
    add("| Метрика | Значение |")
    add("|---|---:|")
    add(f"| M1. `ui/etrn_dialog.py`, строк | {s['m1_etrn_dialog_lines']} |")
    add(f"| M1. `core/contracts/perevozka/generator.py`, строк | {s['m1_perevozka_generator_lines']} |")
    add(f"| M2. Функций со сложностью > 25 | {s['m2_functions_cx_gt_25']} |")
    add(f"| M2. Функций длиной > 80 строк | {s['m2_functions_gt_80_lines']} |")
    add(f"| M3. Файлов `core` → края (db/ui/services/infrastructure) | {s['m3_core_to_edges_files']} |")
    add(f"| M3. Файлов `ui` → `db` | {s['m3_ui_to_db_files']} |")
    add(f"| M5. Property-кейсов (`@given`) | {s['m5_property_cases']} |")
    add(f"| M6. Аннотировано аргументов, % | {s['m6_args_annotated_pct']} |")
    add("")
    add("## Размер кода")
    add("")
    add("| Слой | Файлов | Строк |")
    add("|---|---:|---:|")
    for layer in (*LAYERS, "main"):
        stat = data["layers"].get(layer, {"files": 0, "lines": 0})
        add(f"| `{layer}` | {stat['files']} | {stat['lines']} |")
    add(f"| **Итого** | **{data['files_total']}** | **{data['lines_total']}** |")
    add("")
    add("## Горячие модули")
    add("")
    add("| Файл | Строк |")
    add("|---|---:|")
    for item in data["hot_files"]:
        add(f"| `{item['path']}` | {item['lines']} |")
    for item in data["hot_functions"]:
        add(f"| `{item['name']}` (`{item['path']}:{item['lineno']}`) | "
            f"строк: {item['lines']}, cx: {item['cx']} |")
    add("")
    add("## Топ-15 классов по размеру")
    add("")
    add("| Класс | Строк | Методов | Файл |")
    add("|---|---:|---:|---|")
    for item in sorted(data["classes"], key=lambda c: -c["lines"])[:15]:
        add(f"| `{item['name']}` | {item['lines']} | {item['methods']} | `{item['path']}` |")
    add("")
    add("## Топ-15 функций по сложности")
    add("")
    add("| Функция | cx | Строк | Файл |")
    add("|---|---:|---:|---|")
    for item in sorted(data["functions"], key=lambda f: -f["cx"])[:15]:
        add(f"| `{item['name']}` | {item['cx']} | {item['lines']} | "
            f"`{item['path']}:{item['lineno']}` |")
    add("")
    add("## Границы слоёв")
    add("")
    edges = data["edges"]
    add("| Нарушение | Файлов | Файлы |")
    add("|---|---:|---|")
    for title, key in (("`core` → `db`", "core_to_db"),
                       ("`core` → `ui`", "core_to_ui"),
                       ("`core` → `services`", "core_to_services"),
                       ("`core` → `infrastructure`", "core_to_infrastructure"),
                       ("`core` → PyQt5", "core_qt"),
                       ("`ui` → `db`", "ui_to_db")):
        items = edges.get(key, [])
        shown = ", ".join(f"`{p}`" for p in items[:8])
        if len(items) > 8:
            shown += f" … ещё {len(items) - 8}"
        add(f"| {title} | {len(items)} | {shown} |")
    add("")
    add("## Типизация и стиль")
    add("")
    annotations = data["annotations"]
    add(f"- Аргументов функций: {annotations['args']}, с аннотацией: "
        f"{annotations['annotated']} ({s['m6_args_annotated_pct']} %)")
    add(f"- Вхождений `Any` (regex): {data['any_count']}")
    add("- Старый стиль typing (вхождения `X[`): " + ", ".join(
        f"`{k}` — {v}" for k, v in data["old_typing"].items()))
    add("")
    add("## Тесты")
    add("")
    tests = data["tests"]
    add(f"- Файлов: {tests['files']} ({', '.join(f'{k}: {v}' for k, v in sorted(tests['files_by_layer'].items()))})")
    add(f"- Тест-функций (`def test_`): {tests['test_functions']}")
    add(f"- `parametrize`: {tests['parametrize']}")
    add(f"- `@given` / импортов hypothesis: {tests['given']} / {tests['hypothesis_imports']}")
    return "\n".join(lines)


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Метрики плана А")
    parser.add_argument("--json", default="", help="куда сохранить JSON (необязательно)")
    parser.add_argument("--markdown", default="", help="куда сохранить Markdown (необязательно)")
    args = parser.parse_args(argv)

    data = build_report()
    if args.json:
        target = Path(args.json)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    markdown = render_markdown(data)
    if args.markdown:
        target = Path(args.markdown)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(markdown, encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
