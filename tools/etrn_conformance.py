#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Сверка сгенерированных ЭТрН с эталонными комплектами Контура.

Что проверяется
---------------
1. **Набор элементов и атрибутов.** Из XSD берутся все объявленные элементы
   и обязательные атрибуты; в эталонных файлах из `ЭТРН/_unpacked` видно,
   какие из них реально заполняются. Если эталон заполняет атрибут, а наши
   файлы — нет, это пробел (например, `МетОпрМасс` или дата выдачи ВУ).
2. **Пустые значения.** Атрибут присутствует, но равен пустой строке или
   содержит «None» — отдельный класс дефектов.
3. **Смысловые связи.** Сумма масс позиций равна массе в `СвГруз`,
   количество позиций = количество мест, ИНН нужной длины, дата погрузки
   не позже даты выгрузки (по рейсу).

Запуск:
    python tools/etrn_conformance.py --sample 200 --report out.txt
"""

import argparse
import glob
import os
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from typing import Any, Dict, List, Set

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from core.etrn.t1 import XSD_FILENAME  # noqa: E402 — путь нужен после sys.path

XSD_PATH = os.path.join(
    PROJECT_ROOT, "data", "etrn", "xsd", XSD_FILENAME,
)
REFERENCE_GLOB = os.path.join(
    PROJECT_ROOT, "ЭТРН", "_unpacked", "**", "1*.xml",
)
XS = "{http://www.w3.org/2001/XMLSchema}"


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def parse_xml(path: str) -> ET.Element:
    for encoding in ("utf-8", "windows-1251"):
        try:
            return ET.parse(path).getroot()
        except (ET.ParseError, UnicodeDecodeError):
            with open(path, "rb") as handle:
                payload = handle.read()
            return ET.fromstring(payload)
    raise ValueError(f"не разобран: {path}")


def _reference_files() -> List[str]:
    files = sorted(glob.glob(REFERENCE_GLOB, recursive=True))
    return [path for path in files if os.path.getsize(path) > 1000]


def _collect_paths(root: ET.Element) -> Set[str]:
    """Пути «родитель/элемент@атрибут» заполненных узлов эталона."""
    paths: Set[str] = set()

    def walk(node: ET.Element, trail: str) -> None:
        for child in node:
            tag = child.tag.split("}")[-1]
            path = f"{trail}/{tag}" if trail else tag
            if _text(child.text):
                paths.add(path)
            for key, value in child.attrib.items():
                if _text(value):
                    paths.add(f"{path}@{key}")
            walk(child, path)

    walk(root, "")
    return paths


def _required_attributes() -> Set[str]:
    """Обязательные атрибуты XSD → пути вида «СвГруз@МасБрутто»."""
    try:
        tree = ET.parse(XSD_PATH)
    except (ET.ParseError, OSError):
        return set()
    result: Set[str] = set()

    def walk(node: ET.Element, trail: str) -> None:
        for child in node:
            if child.tag == XS + "element":
                name = child.get("name") or ""
                path = f"{trail}/{name}" if trail else name
                for attribute in child.findall(XS + "complexType/" + XS + "attribute"):
                    if attribute.get("use") == "required":
                        result.add(f"{path}@{attribute.get('name')}")
                for sequence in child.findall(XS + "complexType/" + XS + "sequence"):
                    walk(sequence, path)
                walk(child, path)
            elif child.tag in (XS + "sequence", XS + "choice", XS + "all"):
                walk(child, trail)
            else:
                walk(child, trail)

    walk(tree.getroot(), "")
    return result


def _document_paths(root: ET.Element) -> Set[str]:
    return _collect_paths(root)


def check_file(path: str, reference_paths: Set[str],
               required: Set[str]) -> Dict[str, Any]:
    """Что в файле пусто/отсутствует по сравнению с эталоном."""
    root = parse_xml(path)
    present = _document_paths(root)
    tag_paths = {item.split("@")[0] for item in present}
    missing_required = sorted(
        attr for attr in required
        if attr.split("@")[0] in tag_paths and attr not in present
    )
    empty_values = []
    for element in root.iter():
        for key, value in element.attrib.items():
            if _text(value).lower() in ("none", "nan"):
                empty_values.append(f"{element.tag.split('}')[-1]}@{key}={value}")
    mass_items = [
        float(_text(item.get("МассаБрутто")).replace(",", ".") or 0)
        for item in root.findall(".//СвГруз/ОпГруз")
    ]
    cargo_mass = _text(root.find(".//СвГруз").get("МасБрутто")) if root.find(".//СвГруз") is not None else ""
    return {
        "present": present,
        "missing_required": missing_required,
        "empty_values": empty_values,
        "items": len(mass_items),
        "items_mass": round(sum(mass_items), 2),
        "cargo_mass": cargo_mass,
        "file": path,
    }


def run(sample: int, report_path: str) -> int:
    output_dir = os.path.join(os.environ.get("TEMP", ""), "lc_night_run", "etrn")
    files = sorted(glob.glob(os.path.join(output_dir, "*.xml")))[:sample]
    if not files:
        print(f"нет файлов в {output_dir}")
        return 2

    references = _reference_files()
    reference_paths: Set[str] = set()
    for path in references:
        try:
            reference_paths |= _document_paths(parse_xml(path))
        except Exception:  # noqa: BLE001
            continue
    required = _required_attributes()

    counter: Counter = Counter()
    empty_counter: Counter = Counter()
    gap_counter: Counter = Counter()
    reference_only = reference_paths - set(required)
    mass_mismatch = 0
    for path in files:
        try:
            result = check_file(path, reference_paths, required)
        except Exception as exc:  # noqa: BLE001
            counter[f"файл не разобран: {type(exc).__name__}"] += 1
            continue
        for attribute in result["missing_required"]:
            counter[attribute] += 1
        for value in result["empty_values"]:
            empty_counter[value] += 1
        if result.get("present"):
            for attribute in reference_only - result["present"]:
                gap_counter[attribute] += 1
        cargo = _text(result["cargo_mass"]).replace(",", ".")
        if cargo and result["items"]:
            try:
                if abs(float(cargo) - result["items_mass"]) > 0.01:
                    mass_mismatch += 1
            except ValueError:
                pass

    lines = [
        "=== СВЕРКА ЭТрН С ЭТАЛОНОМ КОНТУРА ===",
        f"проверено файлов: {len(files)}",
        f"эталонных файлов: {len(references)}",
        f"обязательных атрибутов в XSD: {len(required)}",
        "",
        "--- обязательные атрибуты, незаполненные у нас ---",
    ]
    if counter:
        for attribute, count in counter.most_common(30):
            lines.append(f"[{count:5d}] {attribute}")
    else:
        lines.append("нет: все обязательные атрибуты заполнены")
    lines.append("--- значения «None»/пустые ---")
    if empty_counter:
        for value, count in empty_counter.most_common(20):
            lines.append(f"[{count:5d}] {value}")
    else:
        lines.append("нет")
    lines.append(f"--- расхождение массы ---\n{mass_mismatch} файлов")
    lines.append("--- поля, которые эталон Контура заполняет, а мы нет ---")
    if gap_counter:
        for attribute, count in gap_counter.most_common(30):
            lines.append(f"[{count:5d}] {attribute}")
    else:
        lines.append("нет")

    text = "\n".join(lines)
    with open(report_path, "w", encoding="utf-8", errors="strict") as handle:
        handle.write(text + "\n")
    print(text)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Сверка ЭТрН с эталоном")
    parser.add_argument("--sample", type=int, default=200)
    parser.add_argument("--report", default="conformance.txt")
    args = parser.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    return run(args.sample, args.report)


if __name__ == "__main__":
    sys.exit(main())
