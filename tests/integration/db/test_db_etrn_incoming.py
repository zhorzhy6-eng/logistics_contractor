# -*- coding: utf-8 -*-
"""
Журнал входящих ЭТрН: повторная загрузка одного файла.

Смысл журнала — не пустить одну и ту же накладную дважды. Ключ поиска:
``@ИдФайл`` + SHA-256 содержимого. Файл с тем же именем, но другим
содержимым — исправленная накладная, и его пускать нужно.
"""

from db.crud.etrn_incoming import count_incoming, find_incoming, save_incoming


def _title(**overrides):
    title = {
        "number": "ГАК-777/1",
        "date": "02.11.2026",
        "sender": {"name": "ООО Отправитель", "inn": "9709112631"},
        "consignee": {"name": "АО Получатель", "inn": "7701234567"},
        "carrier": {"name": "ООО Перевозчик", "inn": "6320033101"},
    }
    title.update(overrides)
    return title


def test_save_and_find_exact_duplicate(isolated_db):
    """Точный дубль (ИдФайл + SHA) находится."""
    save_incoming(
        id_file="ON_TRNACLGROT_A_B_C_0_20261208_N",
        sha256="a" * 64,
        title=_title(),
        file_name="file.xml",
    )

    found = find_incoming("ON_TRNACLGROT_A_B_C_0_20261208_N", "a" * 64)

    assert found is not None
    assert found["number"] == "ГАК-777/1"
    assert found["sender_inn"] == "9709112631"
    assert found["carrier_inn"] == "6320033101"


def test_same_name_other_content_is_not_duplicate(isolated_db):
    """То же имя, другой хеш — исправленная накладная, не дубль."""
    save_incoming(
        id_file="ON_TRNACLGROT_A_B_C_0_20261208_N",
        sha256="a" * 64,
        title=_title(),
    )

    assert find_incoming("ON_TRNACLGROT_A_B_C_0_20261208_N", "b" * 64) is None


def test_unknown_file_is_not_found(isolated_db):
    """Накладной нет в журнале — None, без исключения."""
    assert find_incoming("ON_TRNACLGROT_X_Y_Z_0_20261208_N", "c" * 64) is None


def test_ledger_counts_rows(isolated_db):
    """Счётчик показывает число разобранных файлов."""
    assert count_incoming() == 0

    save_incoming(id_file="ID1", sha256="d" * 64, title=_title(number="1"))
    save_incoming(id_file="ID2", sha256="e" * 64, title=_title(number="2"))

    assert count_incoming() == 2
