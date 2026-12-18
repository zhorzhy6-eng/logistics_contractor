#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Карта обязательных полей Т1 (ON_TRNACLGROT) и проверка файла по ней.

Зачем
-----
XSD-валидатор отвечает «структура верна», но не объясняет, какие поля
обязательны и какие из них заполнены. Разбор ошибки «элемент не тот»
на 5000 файлов — ручная работа. Инструмент даёт машинную карту:
какие атрибуты и дочерние элементы обязательны у каждого узла, с учётом
ветвлений (``choice``: нужен один вариант из группы).

Что умеет
---------
* ``report`` — карта обязательных путей по разделам Т1 (для документации;
  ``docs/ETRN_FIELD_MAP.md`` генерируется отсюда).
* ``check`` — проверка готового XML: идёт по схеме и по файлу одновременно
  и возвращает пути, где обязательное поле не заполнено (включая учёт
  выбранной ветви: если файл выбрал ``СвЮЛУч``, то обязательные атрибуты
  проверяются у него, а не у ``СвИП``).
* ``--json`` — карта в JSON (для тестов и внешних проверок).

Ограничения
-----------
* Проверяется только XSD-структура. Правила Schematron (``sch:assert``)
  не исполняются — они проверяются отдельными проверками в коде.
* Не проверяется смысл значений (масса, даты) — только наличие.

Использование:
    python tools/etrn_fields_map.py report --out docs/ETRN_FIELD_MAP.md
    python tools/etrn_fields_map.py check --files папка/*.xml
"""

import argparse
import glob
import json
import os
import sys
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Tuple

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from core.etrn.t1 import XSD_FILENAME  # noqa: E402 — путь нужен после sys.path

XSD_PATH = os.path.join(PROJECT_ROOT, "data", "etrn", "xsd", XSD_FILENAME)
XS = "{http://www.w3.org/2001/XMLSchema}"

#: Разделы Т1 верхнего уровня: короткие подписи для карты.
SECTION_TITLES = {
    "Документ": "Документ (шапка титула)",
    "СодИнфГО": "Содержание: информация грузоотправителя",
    "СвГО": "Грузоотправитель",
    "СвЗак": "Заказчик перевозки",
    "СвГП": "Грузополучатель",
    "СвГруз": "Груз",
    "СвПогруз": "Место погрузки",
    "СвПер": "Перевозчик",
    "СвВодит": "Водитель",
    "СвТС": "Транспортные средства",
    "Подписант": "Подписант",
}


class FieldMapError(Exception):
    """Схема не разобрана — карту строить нельзя."""


class SchemaMap:
    """Разбор XSD-схемы Т1: обязательные атрибуты и дочерние элементы."""

    def __init__(self, path: str = XSD_PATH) -> None:
        self.path = path
        try:
            self.root = ET.parse(path).getroot()
        except (ET.ParseError, OSError) as exc:
            raise FieldMapError(f"схема не разобрана: {path}: {exc}") from exc
        self.types: Dict[str, ET.Element] = {}
        for kind in ("complexType", "simpleType", "group"):
            for node in self.root.findall(XS + kind):
                name = node.get("name")
                if name:
                    self.types[name] = node
        self.file_element = self._global("Файл")
        if self.file_element is None:
            raise FieldMapError("в схеме нет корневого элемента «Файл»")

    # ── низкий уровень ────────────────────────────────────────

    def _global(self, name: str) -> Optional[ET.Element]:
        for node in self.root.findall(XS + "element"):
            if node.get("name") == name:
                return node
        return None

    def _complex(self, element: ET.Element) -> Optional[ET.Element]:
        """Комплексный тип элемента: вложенный или по имени типа."""
        node = element.find(XS + "complexType")
        if node is not None:
            return node
        type_name = element.get("type")
        if type_name and type_name in self.types:
            return self.types[type_name]
        return None

    def attributes(self, element: ET.Element) -> List[Tuple[str, bool]]:
        """Атрибуты элемента: (имя, обязателен ли)."""
        result: List[Tuple[str, bool]] = []
        complex_type = self._complex(element)
        if complex_type is None:
            return result
        for attribute in complex_type.findall(XS + "attribute"):
            name = attribute.get("name")
            if name:
                result.append((name, attribute.get("use") == "required"))
        # Атрибуты в attributeGroup (если схема их использует).
        for group_ref in complex_type.findall(XS + "attributeGroup"):
            ref = (group_ref.get("ref") or "").split(":")[-1]
            group = self.types.get(ref)
            if group is None:
                continue
            for attribute in group.findall(XS + "attribute"):
                name = attribute.get("name")
                if name:
                    result.append((name, attribute.get("use") == "required"))
        return result

    def children(self, element: ET.Element) -> List[ET.Element]:
        """Дочерние элементы в порядке sequence (без элементов choice)."""
        complex_type = self._complex(element)
        if complex_type is None:
            return []
        result: List[ET.Element] = []
        for sequence in complex_type.findall(XS + "sequence"):
            result.extend(sequence.findall(XS + "element"))
        return result

    def choices(self, element: ET.Element) -> List[Tuple[List[ET.Element], bool]]:
        """
        Группы выбора: (варианты, обязательна ли группа).

        ``choice minOccurs="0"`` — необязательный выбор: если ни один вариант
        не указан, это не пробел (например, способ описания места доставки).
        """
        complex_type = self._complex(element)
        if complex_type is None:
            return []
        groups: List[Tuple[List[ET.Element], bool]] = []

        def add(choice: ET.Element) -> None:
            items = choice.findall(XS + "element")
            if not items:
                return
            # Группа обязательна, только если сама choice обязательна И хотя бы
            # один вариант обязателен: варианты с minOccurs="0" означают
            # «можно не указывать ни один» (например, способ описания
            # места доставки в СвПогруз).
            group_required = choice.get("minOccurs") != "0" and any(
                item.get("minOccurs") != "0" for item in items
            )
            groups.append((items, group_required))

        for sequence in complex_type.findall(XS + "sequence"):
            for choice in sequence.findall(XS + "choice"):
                add(choice)
        for choice in complex_type.findall(XS + "choice"):
            add(choice)
        return groups

    @staticmethod
    def is_required(element: ET.Element) -> bool:
        return element.get("minOccurs") != "0"

    # ── карта ─────────────────────────────────────────────────

    def map(self) -> Dict[str, Any]:
        """
        Карта обязательных путей: список записей с путём, видом и разделом.

        Учитываются обязательные атрибуты и обязательные элементы; варианты
        ``choice`` помечаются как «любой один». Условно обязательные ветви
        (например, ``СвИП`` вместо ``СвЮЛУч``) в карту попадают отдельными
        путями с пометкой группы.
        """
        entries: List[Dict[str, Any]] = []

        def walk(element: ET.Element, path: str, section: str,
                 in_choice: Optional[str] = None, depth: int = 0) -> None:
            if depth > 9:
                return
            name = element.get("name") or ""
            current = f"{path}/{name}" if path else name
            # Раздел — самый глубокий узнаваемый узел пути: СвГО, СвГП и т.д.
            # (последний выигрывает: Документ/СодИнфГО/СвГО → «СвГО»).
            for part in current.split("/"):
                if part in SECTION_TITLES:
                    section = part
            for attribute, required in self.attributes(element):
                if not required:
                    continue
                entries.append({
                    "path": f"{current}@{attribute}",
                    "kind": "attribute",
                    "section": section,
                    "choice": in_choice,
                })
            if self.is_required(element) and path and not in_choice:
                entries.append({
                    "path": current,
                    "kind": "element",
                    "section": section,
                    "choice": None,
                })
            for child in self.children(element):
                walk(child, current, section, None, depth + 1)
            for group, required_group in self.choices(element):
                names = [item.get("name") for item in group]
                label = ("нужен один: " if required_group else "по желанию: ") + " | ".join(names)
                for item in group:
                    walk(item, current, section, label, depth + 1)

        walk(self.file_element, "", "")
        unique: List[Dict[str, Any]] = []
        seen = set()
        for entry in entries:
            if entry["path"] in seen:
                continue
            seen.add(entry["path"])
            unique.append(entry)
        return {"schema": os.path.basename(self.path), "paths": unique}

    # ── проверка файла ────────────────────────────────────────

    def check(self, document: ET.Element) -> List[str]:
        """Пробелы файла относительно схемы: пути, где обязательное не заполнено."""
        problems: List[str] = []

        def walk(xml_node: ET.Element, element: ET.Element, new_path: str,
                 depth: int = 0) -> None:
            if depth > 9:
                return
            for attribute, required in self.attributes(element):
                if required and attribute not in xml_node.attrib:
                    problems.append(f"{new_path}@{attribute}: обязательный атрибут не заполнен")
            xml_children = {child.tag: child for child in xml_node}
            for child in self.children(element):
                name = child.get("name") or ""
                if name and self.is_required(child) and name not in xml_children:
                    problems.append(f"{new_path}/{name}: обязательный элемент отсутствует")
            for group, required_group in self.choices(element):
                names = [item.get("name") for item in group]
                if required_group and not any(name in xml_children for name in names):
                    problems.append(
                        f"{new_path}: не выбран ни один вариант: {', '.join(names)}"
                    )
                for item in group:
                    name = item.get("name") or ""
                    if name in xml_children:
                        walk(xml_children[name], item, f"{new_path}/{name}", depth + 1)
            for child in self.children(element):
                name = child.get("name") or ""
                if name in xml_children:
                    walk(xml_children[name], child, f"{new_path}/{name}", depth + 1)

        walk(document, self.file_element, "", 0)
        return problems


# ─────────────────────────────────────────────────────────────
# Отчёты
# ─────────────────────────────────────────────────────────────

def render_report(schema_map: SchemaMap) -> str:
    """Карта в markdown для docs/ETRN_FIELD_MAP.md."""
    data = schema_map.map()
    entries = data["paths"]
    lines = [
        "# Карта обязательных полей Т1 (ON_TRNACLGROT)",
        "",
        "> Файл создан автоматически: `python tools/etrn_fields_map.py report`.",
        "> Схема: `" + data["schema"] + "`. Вручную не править.",
        ">",
        "> «Условный» — обязателен только при выборе этой ветви",
        "> (например, ИП вместо юрлица: `СвИП`), проверяется по факту.",
        "",
        f"Всего обязательных путей: **{len(entries)}** "
        f"(из них условных ветвей: "
        f"{sum(1 for item in entries if item['choice'])}).",
        "",
    ]
    sections: Dict[str, List[Dict[str, Any]]] = {}
    for entry in entries:
        sections.setdefault(entry["section"] or "Файл", []).append(entry)
    for section, items in sections.items():
        lines.append(f"## {SECTION_TITLES.get(section, section)}")
        lines.append("")
        lines.append("| Путь в XML | Вид | Условие |")
        lines.append("|---|---|---|")
        for item in items:
            condition = item["choice"] or "—"
            lines.append(f"| `{item['path']}` | {item['kind']} | {condition} |")
        lines.append("")
    return "\n".join(lines) + "\n"


def check_files(schema_map: SchemaMap, files: List[str],
                limit: int = 0) -> Dict[str, Any]:
    """Проверка готовых XML: сколько файлов с пробелами и какие пути."""
    checked = 0
    bad_files = 0
    problems: Dict[str, int] = {}
    examples: List[str] = []
    for path in files:
        if limit and checked >= limit:
            break
        try:
            document = ET.fromstring(open(path, "rb").read())
        except (ET.ParseError, OSError) as exc:
            problems[f"файл не разобран: {type(exc).__name__}"] = (
                problems.get(f"файл не разобран: {type(exc).__name__}", 0) + 1
            )
            continue
        checked += 1
        found = schema_map.check(document)
        if found:
            bad_files += 1
            if len(examples) < 5:
                examples.append(f"{os.path.basename(path)}: {found[0]}")
            for item in dict.fromkeys(found):
                problems[item] = problems.get(item, 0) + 1
    return {
        "checked": checked,
        "bad": bad_files,
        "problems": dict(sorted(problems.items(), key=lambda pair: -pair[1])),
        "examples": examples,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Карта обязательных полей Т1")
    sub = parser.add_subparsers(dest="command", required=True)

    report = sub.add_parser("report", help="карта в markdown/JSON")
    report.add_argument("--out", default=os.path.join(PROJECT_ROOT,
                                                      "docs", "ETRN_FIELD_MAP.md"))
    report.add_argument("--json", action="store_true", help="только JSON в stdout")

    check = sub.add_parser("check", help="проверить готовые XML")
    check.add_argument("--files", nargs="+", default=[])
    check.add_argument("--dir", default="")
    check.add_argument("--limit", type=int, default=0)

    args = parser.parse_args(argv)
    try:
        schema_map = SchemaMap()
    except FieldMapError as exc:
        print(f"ошибка схемы: {exc}")
        return 2

    if args.command == "report":
        if args.json:
            print(json.dumps(schema_map.map(), ensure_ascii=False, indent=1))
            return 0
        text = render_report(schema_map)
        out_path = args.out
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        with open(out_path, "w", encoding="utf-8", errors="strict") as handle:
            handle.write(text)
        data = schema_map.map()
        print(f"карта: {out_path}")
        print(f"обязательных путей: {len(data['paths'])}, "
              f"условных: {sum(1 for item in data['paths'] if item['choice'])}")
        return 0

    files: List[str] = list(args.files)
    if args.dir:
        files.extend(sorted(glob.glob(os.path.join(args.dir, "*.xml"))))
    if not files:
        print("не указаны файлы: --files или --dir")
        return 2
    result = check_files(schema_map, files, limit=args.limit)
    print(f"проверено файлов: {result['checked']}, с пробелами: {result['bad']}")
    for message, count in list(result["problems"].items())[:20]:
        print(f"[{count:5d}] {message}")
    for example in result["examples"]:
        print("  например: " + example)
    return 0 if result["bad"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
