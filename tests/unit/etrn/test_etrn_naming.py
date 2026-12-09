# -*- coding: utf-8 -*-
"""
Имя файла обмена ЭТрН: формат ``@ИдФайл`` и «человеческая» метка.

Правило приказа: имя файла совпадает с ``@ИдФайл``. Своя проверка нужна
для входящих файлов: имя на диске может не совпасть, и приёмная сторона
такой файл отклонит. Ловушка формата: сам префикс ``ON_TRNACLGROT``
содержит подчёркивание, поэтому частей при разборе восемь, а не семь.
"""

import hashlib

from core.etrn.naming import (
    file_name_matches,
    id_file_problems,
    participant_label,
    sha256_of,
)

#: Настоящий ИдФайл из нашего файла (собран make_id_file).
VALID_ID = ("ON_TRNACLGROT_2BE4a1d0e9a22e949a991d5c6f840785b54_"
            "2BE7f20f3a82ab745b7b82de058b90b887e_"
            "2BEa191319227ec4fdb814c3c79dba2d11e_0_20261208_"
            "174141cb-f502-428b-b716-c90c3ac7dcd2")


def test_valid_id_file_passes():
    """Настоящий ИдФайл: замечаний нет."""
    assert id_file_problems(VALID_ID) == []


def test_empty_id_file_is_reported():
    assert id_file_problems("") == ["ИдФайл пустой"]


def test_wrong_prefix_is_reported():
    """Префикс другого титула (Т2) — ошибка."""
    wrong = VALID_ID.replace("ON_TRNACLGROT", "ON_TRNACLPPRIN", 1)

    problems = id_file_problems(wrong)

    assert any("ON_TRNACLGROT" in problem for problem in problems)


def test_wrong_parts_count_is_reported():
    """Пропущена часть — ошибка с числом частей."""
    broken = VALID_ID.replace("_0_", "_", 1)

    problems = id_file_problems(broken)

    assert any("частей" in problem for problem in problems)


def test_wrong_date_is_reported():
    """Дата формирования не ГГГГММДД — ошибка."""
    broken = VALID_ID.replace("20261208", "2026-12-08", 1)

    problems = id_file_problems(broken)

    assert any("ГГГГММДД" in problem for problem in problems)


def test_impossible_date_is_reported():
    """Дата не существует (месяц 13) — ошибка."""
    broken = VALID_ID.replace("20261208", "20261308", 1)

    problems = id_file_problems(broken)

    assert any("некорректная дата" in problem for problem in problems)


def test_file_name_matches_with_and_without_extension():
    """Имя файла сравнивается без учёта регистра и расширения."""
    assert file_name_matches(VALID_ID, VALID_ID + ".xml")
    assert file_name_matches(VALID_ID, VALID_ID.upper() + ".XML")
    assert not file_name_matches(VALID_ID, "чужое-имя.xml")


def test_sha256_of_payload():
    """SHA-256 — отпечаток содержимого, одинаковый у одинаковых файлов."""
    payload = b"<F/>"

    assert sha256_of(payload) == hashlib.sha256(payload).hexdigest()
    assert sha256_of(payload) == sha256_of(b"<F/>")


def test_participant_label_is_readable_and_safe():
    """Метка для журнала: номер и стороны, без запрещённых символов Windows."""
    title = {
        "number": "ГАК-777/1",
        "sender": {"name": 'ООО "Отправитель"'},
        "carrier": {"name": "ООО Перевозчик: главный"},
    }

    label = participant_label(title)

    assert label.startswith("T_")
    assert "ГАК-777" in label
    assert not any(char in label for char in '/\\:*?"<>|')
