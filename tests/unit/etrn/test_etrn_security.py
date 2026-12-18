# -*- coding: utf-8 -*-
"""
Безопасность разбора входящих XML ЭТрН (PLAN-A S3.1).

Оба входа — ``parse_title`` (defusedxml) и ``validate_bytes`` (lxml с
безопасным XMLParser) — обязаны отклонять DTD/сущности, «billion laughs»,
XXE и слишком большие файлы понятной ошибкой, не разворачивая сущности и
не читая внешние ресурсы. Обычные файлы при этом проходят.
"""

from __future__ import annotations

import importlib.util
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from core.etrn import parser as etrn_parser
from core.etrn import validation
from core.etrn.parser import IncomingTitleError
from core.etrn.validation import MAX_XML_SIZE_BYTES, validate_bytes

parse_title = etrn_parser.parse_title

PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _helpers():
    """sample()/build_xml() из соседнего теста: tests не пакет."""
    path = Path(__file__).with_name("test_etrn_t1.py")
    spec = importlib.util.spec_from_file_location(
        "etrn_t1_security_helpers", path,
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def helpers():
    return _helpers()


@pytest.fixture(scope="module")
def generated_payload(helpers):
    """Наш обычный сгенерированный титул (windows-1251)."""
    return helpers.build_xml(helpers.sample(), moment=helpers.MOMENT)


def _operator_title_path(name: str) -> Path:
    return PROJECT_ROOT / "ЭТРН" / "_unpacked" / name / "1. ON_TRNACLGROT.xml"


def _reference_title_path() -> Path | None:
    root = PROJECT_ROOT / "ЭТРН" / "_unpacked"
    for path in sorted(root.rglob("1*.xml")):
        if "ON_TRNACLGROT" in path.name.upper():
            return path
    return None


def _xxe_payload(system_id: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<!DOCTYPE foo [<!ENTITY xxe SYSTEM "{system_id}">]>'
        "<foo>&xxe;</foo>"
    ).encode("utf-8")


def _billion_laughs_payload() -> bytes:
    """Классическая «XML-бомба»: 10^10 «lol» при разворачивании."""
    entities = ['<!ENTITY lol "lol">']
    previous = "lol"
    for level in range(1, 10):
        name = f"lol{level}"
        value = f"&{previous};" * 10
        entities.append(f'<!ENTITY {name} "{value}">')
        previous = name
    text = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<!DOCTYPE bomb ["
        + "".join(entities)
        + "]>"
        + f"<bomb>&{previous};</bomb>"
    )
    return text.encode("utf-8")


def _assert_rejected_clearly(payload: bytes) -> tuple[str, list[str]]:
    """Оба входа отклоняют payload понятной ошибкой про DTD/сущности."""
    with pytest.raises(IncomingTitleError) as excinfo:
        parse_title(payload)
    errors = validate_bytes(payload)
    message = str(excinfo.value)
    assert errors, "validate_bytes должен вернуть непустой список ошибок"
    assert all(isinstance(error, str) and error for error in errors)
    assert "запрещён" in message and "запрещён" in errors[0]
    assert ("DTD" in message or "сущност" in message)
    assert ("DTD" in errors[0] or "сущност" in errors[0])
    return message, errors


# ─────────────────────────────────────────────────────────────
# Лимит размера: константа, граница и проверка до разбора
# ─────────────────────────────────────────────────────────────

def test_size_limit_is_20_mb():
    """Именованная константа лимита — 20 МБ (в байтах)."""
    assert MAX_XML_SIZE_BYTES == 20 * 1024 * 1024
    assert validation.MAX_XML_SIZE_BYTES == MAX_XML_SIZE_BYTES


def test_size_limit_boundary_allows_exact_size(helpers, generated_payload, monkeypatch):
    """Файл ровно в лимит — ещё не «слишком большой»: оба входа его берут."""
    monkeypatch.setattr(validation, "MAX_XML_SIZE_BYTES", len(generated_payload))

    assert parse_title(generated_payload)["number"]
    assert validate_bytes(generated_payload) == []


def test_size_limit_boundary_rejects_one_byte_over(
        generated_payload, monkeypatch):
    """Лимит + 1 байт — отказ обоих входов с размером и лимитом в тексте."""
    limit = len(generated_payload) - 1
    monkeypatch.setattr(validation, "MAX_XML_SIZE_BYTES", limit)
    size = len(generated_payload)

    with pytest.raises(IncomingTitleError) as excinfo:
        parse_title(generated_payload)
    message = str(excinfo.value)
    assert "слишком большой" in message
    assert str(size) in message and str(limit) in message

    errors = validate_bytes(generated_payload)
    assert len(errors) == 1
    assert "слишком большой" in errors[0]
    assert str(size) in errors[0] and str(limit) in errors[0]


def test_oversize_rejected_before_parsing(generated_payload, monkeypatch):
    """Сверх лимита парсеры не вызываются вовсе — ни defusedxml, ни lxml."""
    monkeypatch.setattr(
        validation, "MAX_XML_SIZE_BYTES", len(generated_payload) - 1,
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("XML-парсер вызван для файла сверх лимита")

    monkeypatch.setattr(etrn_parser, "defused_fromstring", forbidden)
    monkeypatch.setattr(validation.etree, "fromstring", forbidden)

    with pytest.raises(IncomingTitleError) as excinfo:
        parse_title(generated_payload)
    assert "слишком большой" in str(excinfo.value)

    errors = validate_bytes(generated_payload)
    assert errors and "слишком большой" in errors[0]


def test_service_rejects_oversize_before_parse(tmp_path, monkeypatch):
    """Сервис входящей проверяет размер файла до чтения и до parse_title."""
    from services.etrn import incoming

    source = tmp_path / "too_big.xml"
    source.write_bytes(b"<x/>")
    monkeypatch.setattr(validation, "MAX_XML_SIZE_BYTES", 3)

    def no_parse(payload):
        raise AssertionError("parse_title вызван для файла сверх лимита")

    monkeypatch.setattr(incoming, "parse_title", no_parse)
    with pytest.raises(incoming.IncomingFileError) as excinfo:
        incoming.load_incoming_file(str(source))

    error = excinfo.value
    assert error.kind == "parse"
    assert "слишком большой" in error.message
    assert "4 байт" in error.message and "3 байт" in error.message


# ─────────────────────────────────────────────────────────────
# DTD / сущности / «billion laughs»
# ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    "payload",
    [
        b'<?xml version="1.0"?><!DOCTYPE foo><foo/>',
        (b'<?xml version="1.0"?><!DOCTYPE foo ['
         b'<!ENTITY x "secret">]><foo>&x;</foo>'),
    ],
    ids=["dtd-only", "entity-declaration"],
)
def test_dtd_and_entity_declarations_rejected(payload):
    """Любой DTD и объявление сущности — отказ в обоих входах."""
    _assert_rejected_clearly(payload)


def test_billion_laughs_rejected_quickly_by_both_entrypoints():
    """«Billion laughs» отклоняется быстро и без разворачивания."""
    payload = _billion_laughs_payload()

    started = time.perf_counter()
    with pytest.raises(IncomingTitleError) as excinfo:
        parse_title(payload)
    parse_elapsed = time.perf_counter() - started
    errors = validate_bytes(payload)
    total_elapsed = time.perf_counter() - started

    assert "DTD" in str(excinfo.value) or "сущност" in str(excinfo.value)
    assert errors and ("DTD" in errors[0] or "сущност" in errors[0])
    assert parse_elapsed < 1.0, f"parse_title думал {parse_elapsed:.3f} с"
    assert total_elapsed < 1.0, f"оба входа думали {total_elapsed:.3f} с"


# ─────────────────────────────────────────────────────────────
# XXE: локальный файл и URL
# ─────────────────────────────────────────────────────────────

def test_xxe_local_file_rejected_without_leak(tmp_path):
    """Внешняя сущность file:// отклоняется, содержимое файла не утекает."""
    marker = "TOP_SECRET_S31_XXE_MARKER"
    secret = tmp_path / "secret.txt"
    secret.write_text(marker, encoding="utf-8")
    payload = _xxe_payload(secret.as_uri())

    message, errors = _assert_rejected_clearly(payload)
    joined = message + "\n" + "\n".join(errors)
    assert "XXE" in joined
    assert marker not in joined


class _ProbeHandler(BaseHTTPRequestHandler):
    """Локальный HTTP-сервер: считает запросы и отдаёт маркер-приманку."""

    body = b"<root>URL_SECRET_S31_XXE_MARKER</root>"

    def do_GET(self):  # noqa: N802 — имя метода HTTP-сервера
        self.server.seen.append(self.path)  # type: ignore[attr-defined]
        self.send_response(200)
        self.send_header("Content-Type", "application/xml")
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, format, *args):  # noqa: A002 — сигнатура базового класса
        return


def test_xxe_http_url_is_not_requested():
    """Внешняя сущность http:// отклоняется, запрос на сервер не уходит."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _ProbeHandler)
    server.seen = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/xxe"
        payload = _xxe_payload(url)

        message, errors = _assert_rejected_clearly(payload)
        # Если бы парсер пошёл в сеть, сервер успел бы обработать запрос.
        time.sleep(0.05)

        assert "XXE" in message + "\n" + "\n".join(errors)
        assert "URL_SECRET_S31_XXE_MARKER" not in message
        assert "URL_SECRET_S31_XXE_MARKER" not in "\n".join(errors)
        assert server.seen == []
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


# ─────────────────────────────────────────────────────────────
# Положительные: обычные файлы и комплекты оператора 16, 21, 25
# ─────────────────────────────────────────────────────────────

def test_generated_title_passes_both_entrypoints(generated_payload):
    """Наш сгенерированный Т1 проходит parse_title и validate_bytes."""
    title = parse_title(generated_payload)
    assert title["number"]
    assert title["cargo"]
    assert validate_bytes(generated_payload) == []


def test_reference_title_passes_both_entrypoints():
    """Эталонный титул Контура (если папка ЭТРН на месте) проходит оба входа."""
    path = _reference_title_path()
    if path is None:
        pytest.skip("в проекте нет эталонных титулов Контура")
    payload = path.read_bytes()

    title = parse_title(payload)
    assert title["number"]
    assert title["cargo"]
    assert validate_bytes(payload) == []


@pytest.mark.parametrize("name", [
    "16 от 26.11.2026",
    "21 от 26.11.2026",
    "25 от 26.11.2026",
])
def test_operator_title_passes_both_entrypoints(name):
    """Комплекты оператора 16, 21, 25 разбираются и проходят схему."""
    path = _operator_title_path(name)
    if not path.is_file():
        pytest.skip(f"в проекте нет комплекта оператора {name}")
    payload = path.read_bytes()

    title = parse_title(payload)
    assert title["id_file"].upper().startswith("ON_TRNACLGROT")
    assert title["number"]
    assert title["cargo"]
    assert validate_bytes(payload) == []
