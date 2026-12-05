# -*- coding: utf-8 -*-
"""
Чтение файлов реквизитов: DOCX, XLSX, TXT, PDF/DOC через общий читатель.

Проверяется то, что ломается на настоящих файлах оператора: кириллица в
двух кодировках, реквизиты в таблице Word, реквизиты в ячейках Excel,
старый .xls (его не читаем и честно объясняем, что делать) и скан без
текстового слоя (для него есть «Загрузить документы»).
"""

import pytest

from services.requisites.text_source import (
    LEGACY_EXCEL_SUFFIX,
    SUPPORTED_SUFFIXES,
    RequisitesFileError,
    SourceText,
    read_requisites_text,
)

INN = "7707654321"


def _make_docx(path):
    import docx

    document = docx.Document()
    document.add_paragraph("ООО «Файл-Док»")
    table = document.add_table(rows=3, cols=2)
    table.cell(0, 0).text = "ИНН"
    table.cell(0, 1).text = INN
    table.cell(1, 0).text = "Телефон"
    table.cell(1, 1).text = "+7 (495) 987-65-43"
    table.cell(2, 0).text = "E-mail"
    table.cell(2, 1).text = "doc@example.ru"
    document.save(str(path))


def _make_xlsx(path):
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Полное наименование", "ООО «Файл-Таблица»"])
    sheet.append(["ИНН", INN])
    sheet.append(["", ""])
    sheet.append(["E-mail", "excel@example.ru"])
    workbook.save(str(path))


def test_supported_suffixes_cover_user_formats():
    assert {".docx", ".pdf", ".xlsx"} <= set(SUPPORTED_SUFFIXES)


def test_docx_paragraphs_and_tables(tmp_path):
    path = tmp_path / "requisites.docx"
    _make_docx(path)

    source = read_requisites_text(path)

    assert isinstance(source, SourceText)
    assert source.file_format == "DOCX"
    assert "ООО «Файл-Док»" in source.text
    assert INN in source.text
    assert "doc@example.ru" in source.text


def test_xlsx_cells_joined_with_tabs(tmp_path):
    path = tmp_path / "requisites.xlsx"
    _make_xlsx(path)

    source = read_requisites_text(path)

    assert source.file_format == "XLSX"
    assert f"ИНН\t{INN}" in source.text
    assert "excel@example.ru" in source.text
    # Пустая строка листа не попадает в текст.
    assert "\n\n\n" not in source.text


def test_txt_utf8(tmp_path):
    path = tmp_path / "requisites.txt"
    path.write_text(f"ИНН {INN}", encoding="utf-8")

    assert INN in read_requisites_text(path).text


def test_txt_cp1251(tmp_path):
    path = tmp_path / "requisites-cp1251.txt"
    path.write_bytes(f"ИНН {INN}".encode("cp1251"))

    assert INN in read_requisites_text(path).text


def test_legacy_xls_raises_with_hint(tmp_path):
    path = tmp_path / f"old{LEGACY_EXCEL_SUFFIX}"
    path.write_bytes(b"not really excel")

    with pytest.raises(RequisitesFileError) as error:
        read_requisites_text(path)

    assert ".xlsx" in str(error.value)


def test_unsupported_format_lists_allowed(tmp_path):
    path = tmp_path / "data.csv"
    path.write_text("ИНН;7707654321", encoding="utf-8")

    with pytest.raises(RequisitesFileError) as error:
        read_requisites_text(path)

    assert ".docx" in str(error.value)


def test_missing_file_raises(tmp_path):
    with pytest.raises(RequisitesFileError) as error:
        read_requisites_text(tmp_path / "нет-такого.docx")

    assert "не найден" in str(error.value).lower()


def test_pdf_uses_shared_document_reader(tmp_path, monkeypatch):
    """PDF/DOC/RTF читает общий читатель — своей копии правил нет."""
    from services.recognition import reader as reader_module
    from services.recognition.reader import DocumentPage

    calls = []

    def fake_read_document(path, cancel):
        calls.append(str(path))
        yield DocumentPage(1, text=f"ООО «ПДФ» ИНН {INN}")
        yield DocumentPage(2, text="Телефон +7 (495) 111-22-33")

    monkeypatch.setattr(reader_module, "read_document", fake_read_document)
    path = tmp_path / "requisites.pdf"
    path.write_bytes(b"%PDF-1.4 fake")

    source = read_requisites_text(path)

    assert calls == [str(path)]
    assert source.pages == 2
    assert INN in source.text


def test_scan_without_text_layer_raises_with_hint(tmp_path, monkeypatch):
    from services.recognition import reader as reader_module
    from services.recognition.reader import DocumentPage

    def fake_read_document(path, cancel):
        yield DocumentPage(1, text="", image=object())

    monkeypatch.setattr(reader_module, "read_document", fake_read_document)
    path = tmp_path / "scan.pdf"
    path.write_bytes(b"%PDF-1.4 fake")

    with pytest.raises(RequisitesFileError) as error:
        read_requisites_text(path)

    assert "Загрузить документы" in str(error.value)


def test_document_reader_error_is_wrapped(tmp_path, monkeypatch):
    from services.recognition import reader as reader_module

    def broken(path, cancel):
        raise RuntimeError("PDF содержит больше 100 страниц.")
        yield  # pragma: no cover

    monkeypatch.setattr(reader_module, "read_document", broken)
    path = tmp_path / "big.pdf"
    path.write_bytes(b"%PDF-1.4 fake")

    with pytest.raises(RequisitesFileError) as error:
        read_requisites_text(path)

    assert "100 страниц" in str(error.value)


def test_empty_docx_raises(tmp_path):
    import docx

    document = docx.Document()
    document.add_paragraph("")
    path = tmp_path / "empty.docx"
    document.save(str(path))

    with pytest.raises(RequisitesFileError):
        read_requisites_text(path)
