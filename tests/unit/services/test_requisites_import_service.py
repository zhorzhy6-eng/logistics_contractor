# -*- coding: utf-8 -*-
"""
Импорт реквизитов одним вызовом: файл + DaData, отчёт для оператора.

Сеть подменяется двойником клиента, чтение файла — функцией из
text_source (настоящей, по временному файлу). Проверяется главное
обещание сценария: файл читается всегда, а DaData только улучшает
результат и никогда не роняет импорт.
"""

import pytest

from services.requisites import import_service
from services.requisites.import_service import (
    REQUISITE_FIELDS,
    RequisitesImportResult,
    import_requisites,
)
from services.requisites.text_source import RequisitesFileError, SourceText

INN = "7707654321"
BIC = "044525225"

FILE_TEXT = (
    "ООО «Транс-Логистик»\n"
    f"ИНН {INN}\n"
    "КПП 770701001\n"
    "Юридический адрес: 127015, г. Москва, ул. Большая Новодмитровская, д. 36\n"
    "Телефон: +7 (495) 987-65-43\n"
    "E-mail: info@trans-logistik.ru\n"
    f"Р/с 40702810000000000007\n"
    f"БИК {BIC}\n"
)

EGRUL = {
    "full_name": "ООО «ТРАНС-ЛОГИСТИК»",
    "short_name": "ООО «ТРАНС-ЛОГИСТИК»",
    "inn": INN,
    "kpp": "770701001",
    "ogrn": "1027700132195",
    "legal_address": "127015, г Москва, ул Большая Новодмитровская, д 36",
    "director_name": "Иванов Иван Иванович",
    "director_position": "Генеральный директор",
    "status": "ACTIVE",
}

BANK = {
    "bic": BIC,
    "bank_name": "ПАО СБЕРБАНК",
    "correspondent_account": "30101810400000000225",
    "state": "ACTIVE",
}


class FakeClient:
    """Двойник DadataClient: запоминает запросы, отвечает заданным."""

    def __init__(self, party=None, bank=None, error=None):
        self.party = party
        self.bank = bank
        self.error = error
        self.inn_queries = []
        self.bic_queries = []

    def find_party_by_inn(self, inn):
        self.inn_queries.append(inn)
        if self.error:
            raise self.error
        return self.party

    def find_bank_by_bic(self, bic):
        self.bic_queries.append(bic)
        if self.error:
            raise self.error
        return self.bank


@pytest.fixture
def read_text(monkeypatch):
    """Подменяет чтение файла текстом FILE_TEXT (без файлов на диске)."""
    def fake_read(path, cancel=None):
        return SourceText(text=FILE_TEXT, pages=1, file_format="DOCX")

    monkeypatch.setattr(import_service, "read_requisites_text", fake_read)
    return fake_read


def test_dadata_enriches_file_requisites(read_text):
    client = FakeClient(party=EGRUL, bank=BANK)

    result = import_requisites("requisites.docx", client=client)

    assert client.inn_queries == [INN]
    assert client.bic_queries == [BIC]
    assert result.fields["full_name"] == "ООО «ТРАНС-ЛОГИСТИК»"  # ЕГРЮЛ
    assert result.fields["ogrn"] == "1027700132195"
    assert result.fields["director_name"] == "Иванов Иван Иванович"
    assert result.fields["phone"] == "+7 (495) 987-65-43"        # файл
    assert result.fields["email"] == "info@trans-logistik.ru"
    assert result.fields["bank_account"] == "40702810000000000007"
    assert result.fields["bank_name"] == "ПАО СБЕРБАНК"          # банк
    assert result.sources["full_name"] == "egrul"
    assert result.sources["phone"] == "file"
    assert result.sources["bank_name"] == "bank"


def test_result_reports_file_meta(read_text):
    result = import_requisites("Реквизиты.docx", client=FakeClient(EGRUL, BANK))

    assert result.file_name == "Реквизиты.docx"
    assert result.file_format == "DOCX"
    assert result.pages == 1
    assert result.text == FILE_TEXT


def test_filled_and_missing_fields(read_text):
    result = import_requisites("f.docx", client=FakeClient(EGRUL, BANK))

    assert len(result.filled()) + len(result.missing()) == len(REQUISITE_FIELDS)
    assert "ИНН" in result.filled()
    assert "Корр. счёт" in result.filled()
    # Счёт и банк в файле есть, к/с даёт DaData; фактического адреса нет
    # ни в файле, ни в ЕГРЮЛ — он и остаётся единственным незаполненным.
    assert result.missing() == ["Фактический адрес"]


def test_groups_by_source(read_text):
    result = import_requisites("f.docx", client=FakeClient(EGRUL, BANK))
    groups = result.groups()

    assert "из файла" in groups
    assert "из ЕГРЮЛ" in groups
    assert "из банка" in groups


def test_summary_lines_are_human_readable(read_text):
    result = import_requisites("Реквизиты.docx", client=FakeClient(EGRUL, BANK))
    lines = "\n".join(result.summary_lines())

    assert "Файл: Реквизиты.docx" in lines
    assert "Заполнено полей:" in lines
    # Аббревиатура не должна пострадать от «красивой» капитализации.
    assert "Из егрюл" not in lines
    assert "Из файла:" in lines


def test_missing_key_keeps_file_data(read_text, monkeypatch):
    monkeypatch.setattr(import_service, "_default_client", lambda: None)

    result = import_requisites("f.docx")

    assert result.fields["inn"] == INN
    assert result.fields["phone"] == "+7 (495) 987-65-43"
    assert any("Ключ DaData не найден" in note for note in result.notes)


def test_network_error_keeps_file_data(read_text):
    client = FakeClient(error=RuntimeError("DaData: нет соединения с dadata.ru."))

    result = import_requisites("f.docx", client=client)

    assert result.fields["inn"] == INN
    assert result.fields["bank_account"] == "40702810000000000007"
    assert any("не проверен" in note for note in result.notes)


def test_not_found_in_egrul_is_explained(read_text):
    client = FakeClient(party=None, bank=None)

    result = import_requisites("f.docx", client=client)

    assert any("в ЕГРЮЛ не найдена" in note for note in result.notes)
    assert any("БИК не найден" in note for note in result.notes)
    assert result.fields["full_name"] == "ООО «Транс-Логистик»"


def test_client_is_not_called_without_inn_and_bic(monkeypatch):
    def fake_read(path, cancel=None):
        return SourceText(text="Телефон +7 (495) 987-65-43", pages=1,
                          file_format="TXT")

    monkeypatch.setattr(import_service, "read_requisites_text", fake_read)
    client = FakeClient(party=EGRUL, bank=BANK)

    result = import_requisites("phone.txt", client=client)

    assert client.inn_queries == []
    assert client.bic_queries == []
    assert result.fields["phone"] == "+7 (495) 987-65-43"


def test_file_error_is_propagated(monkeypatch):
    def broken_read(path, cancel=None):
        raise RequisitesFileError("Старый формат Excel (.xls) не поддерживается.")

    monkeypatch.setattr(import_service, "read_requisites_text", broken_read)

    with pytest.raises(RequisitesFileError):
        import_requisites("old.xls", client=FakeClient())


def test_end_to_end_with_real_docx(tmp_path):
    """Настоящий файл Word, настоящий разбор, только DaData — двойник."""
    import docx

    document = docx.Document()
    for line in FILE_TEXT.split("\n"):
        if line:
            document.add_paragraph(line)
    path = tmp_path / "Реквизиты.docx"
    document.save(str(path))

    result = import_requisites(path, client=FakeClient(EGRUL, BANK))

    assert result.fields["inn"] == INN
    assert result.fields["full_name"] == "ООО «ТРАНС-ЛОГИСТИК»"
    assert result.fields["phone"] == "+7 (495) 987-65-43"
    assert result.fields["bank_account"] == "40702810000000000007"
    assert isinstance(result, RequisitesImportResult)
