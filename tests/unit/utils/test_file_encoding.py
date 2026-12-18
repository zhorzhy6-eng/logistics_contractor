# -*- coding: utf-8 -*-
"""
Кодировки файлов (PLAN-A S3.3).

Текстовые файлы читаются и пишутся только как UTF-8 с явной политикой ошибок.
Бинарные режимы encoding не получают. Внешние текстовые файлы оператора
по-прежнему читаются с учётом BOM и резервной кодировки cp1251.
"""

from __future__ import annotations

import ast
import codecs
import re
from pathlib import Path

import pytest

from core.settings_service import SettingsService
from services.requisites.text_source import RequisitesFileError, read_requisites_text

PROJECT_ROOT = next(
    path for path in Path(__file__).resolve().parents
    if (path / "pytest.ini").is_file()
)

RUNTIME_DIRS = ("core", "services", "ui", "db", "infrastructure", "config")
RUNTIME_FILES = ("main.py", "set_key.py", "set_dadata_key.py", "set_dadata_secret.py")
CODE_DIRS = RUNTIME_DIRS + ("tools", "design", "tests")
SKIP_PARTS = {"_tmp", "__pycache__"}
_MODE = re.compile(r"[rwxabt+]+")


def _dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    return ""


def _literal_text(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _open_call(call: ast.Call) -> tuple[str, str] | None:
    """Вернуть (режим, имя вызова) для файлового open(), иначе None."""
    name = _dotted(call.func)
    mode_kw = next((kw.value for kw in call.keywords if kw.arg == "mode"), None)
    if name in {"open", "io.open", "os.fdopen"}:
        position = 1
    elif isinstance(call.func, ast.Attribute) and call.func.attr == "open":
        receiver = _dotted(call.func.value)
        first_literal = _literal_text(call.args[0]) if call.args else None
        first_is_mode = bool(first_literal and _MODE.fullmatch(first_literal))
        receiver_is_path = (
            "path" in receiver.casefold()
            or receiver.endswith("Path")
            or (
                isinstance(call.func.value, ast.Call)
                and _dotted(call.func.value.func).endswith("Path")
            )
        )
        # Image.open, archive.open, HTTP opener.open — не файловые open().
        if not (receiver_is_path or first_is_mode):
            return None
        position = 0
    else:
        return None

    if mode_kw is not None:
        mode = _literal_text(mode_kw)
        return (mode if mode is not None else "<dynamic>", name)
    if len(call.args) > position:
        mode = _literal_text(call.args[position])
        return (mode if mode is not None else "<dynamic>", name)
    return "r", name


def _scan_source(source: str, filename: str, *, require_errors: bool):
    """Найти нарушения кодировок; вернуть (нарушения, текст, бинарные)."""
    tree = ast.parse(source, filename=filename)
    violations: list[str] = []
    text_count = binary_count = 0
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        found = _open_call(node)
        if found is None:
            continue
        mode, name = found
        if mode.startswith("<"):
            violations.append(f"{filename}:{node.lineno}: {name}: режим не литерал")
            continue
        has_encoding = any(kw.arg == "encoding" for kw in node.keywords)
        has_errors = any(kw.arg == "errors" for kw in node.keywords)
        if "b" in mode:
            binary_count += 1
            if has_encoding or has_errors:
                violations.append(
                    f"{filename}:{node.lineno}: {name}: бинарный режим {mode!r} "
                    "не должен иметь encoding/errors"
                )
            continue
        text_count += 1
        if not has_encoding:
            violations.append(
                f"{filename}:{node.lineno}: {name}: текст без явного encoding"
            )
        if require_errors and not has_errors:
            violations.append(
                f"{filename}:{node.lineno}: {name}: текст без явной политики errors"
            )
    return violations, text_count, binary_count


def _python_files(paths: tuple[str, ...]):
    for relative in paths:
        entry = PROJECT_ROOT / relative
        candidates = [entry] if entry.is_file() else sorted(entry.rglob("*.py"))
        for path in candidates:
            rel_parts = path.relative_to(PROJECT_ROOT).parts
            if SKIP_PARTS & set(rel_parts):
                continue
            yield path


def _scan_files(paths: tuple[str, ...], *, require_errors: bool):
    violations: list[str] = []
    text_count = binary_count = 0
    for path in _python_files(paths):
        source = path.read_text(encoding="utf-8")
        found, text, binary = _scan_source(
            source, path.relative_to(PROJECT_ROOT).as_posix(),
            require_errors=require_errors,
        )
        violations.extend(found)
        text_count += text
        binary_count += binary
    return violations, text_count, binary_count


def test_runtime_text_opens_have_explicit_encoding_and_errors():
    violations, text_count, binary_count = _scan_files(
        RUNTIME_DIRS + RUNTIME_FILES, require_errors=True
    )

    assert violations == []
    # Страж не пустой: в рабочем коде есть и текстовые, и бинарные open().
    assert text_count >= 25
    assert binary_count >= 7


def test_all_project_text_opens_have_explicit_encoding_and_errors():
    violations, text_count, binary_count = _scan_files(
        CODE_DIRS + RUNTIME_FILES, require_errors=True
    )

    assert violations == []
    assert text_count >= 65
    assert binary_count >= 7


def test_guard_flags_missing_encoding_and_errors():
    source = "\n".join([
        'open("без-кодировки")',
        'open("без-errors", encoding="utf-8")',
        'open("ок", "r", encoding="utf-8", errors="strict")',
        'open("бинарник", "rb")',
        'open("бинарник-с-кодировкой", "rb", encoding="utf-8")',
        'Path("x").open()',
        'Path("x").open("w", encoding="utf-8")',
    ])

    violations, text_count, binary_count = _scan_source(
        source, "пример.py", require_errors=True
    )

    assert text_count == 5
    assert binary_count == 2
    assert {int(item.split(":")[1]) for item in violations} == {1, 2, 5, 6, 7}


def test_settings_roundtrip_russian_text_as_utf8(tmp_path):
    path = tmp_path / "settings.json"
    value = "ООО «Ромашка» — Москва"
    service = SettingsService(str(path))

    assert service.update({"provider": value}) is True
    assert value.encode("utf-8") in path.read_bytes()
    assert SettingsService(str(path)).get_str("provider") == value


def test_settings_reject_cp1251_instead_of_guessing(tmp_path):
    path = tmp_path / "settings.json"
    path.write_bytes('{"provider": "Ромашка"}'.encode("cp1251"))

    with pytest.raises(UnicodeDecodeError):
        SettingsService(str(path))


def test_external_txt_cp1251_is_still_read(tmp_path):
    path = tmp_path / "реквизиты-cp1251.txt"
    text = "ООО «Ромашка»\nИНН 7707654321"
    path.write_bytes(text.encode("cp1251"))

    assert read_requisites_text(path).text == text


def test_external_txt_utf8_bom_is_read_without_bom(tmp_path):
    path = tmp_path / "реквизиты-utf8-bom.txt"
    text = "ООО «Ёлка»\nИНН 7707654321"
    path.write_bytes(codecs.BOM_UTF8 + text.encode("utf-8"))

    actual = read_requisites_text(path).text

    assert actual == text
    assert not actual.startswith("\ufeff")


def test_external_txt_unknown_encoding_raises_explicit_error(tmp_path):
    path = tmp_path / "реквизиты-неизвестно.txt"
    # Байт 0x98 не определён в cp1251 и не образует корректный UTF-8.
    path.write_bytes(b"\x98\x98")

    with pytest.raises(RequisitesFileError) as error:
        read_requisites_text(path)

    assert "кодировк" in str(error.value).lower()
