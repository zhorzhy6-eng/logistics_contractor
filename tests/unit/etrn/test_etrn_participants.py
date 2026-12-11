# -*- coding: utf-8 -*-
"""
Идентификаторы участников ЭДО для ``ИдФайл``.

Контур принимает файл, только если идентификаторы участников — его
собственные (``2BM-ИНН-КПП-…``). Заглушка Тензора (``2BE…``) приводила
к ответу «Доступ запрещён» (три файла Краева, 11.12.2026).
"""

from core.etrn.participants import (
    KONTUR_OPERATOR,
    KNOWN_PARTICIPANT_IDS,
    is_kontur_id,
    is_placeholder_id,
    known_participant_id,
    participant_problems,
    placeholder_participant_id,
)


def test_known_ids_are_kontur():
    """Известные идентификаторы — контурные и с ИНН внутри."""
    assert KNOWN_PARTICIPANT_IDS, "таблица известных участников пуста"
    for inn, value in KNOWN_PARTICIPANT_IDS.items():
        assert is_kontur_id(value), f"{inn}: {value}"
        assert inn in value, f"{inn} нет внутри {value}"


def test_known_id_by_inn_ignores_separators():
    """ИНН ищется по цифрам, без пробелов и дефисов."""
    assert known_participant_id("9709112631").startswith("2BM-9709112631")
    assert known_participant_id("970 911 26 31") == KNOWN_PARTICIPANT_IDS["9709112631"]
    assert known_participant_id("0000000000") == ""


def test_placeholder_has_order_form():
    """Заглушка собирается по форме приказа (2BM-ИНН-КПП-нули)."""
    value = placeholder_participant_id("6320033101", "632001001")

    assert value == "2BM-6320033101-632001001-000000000000000"
    assert is_placeholder_id(value)
    assert is_kontur_id(value)


def test_problems_empty_for_known_ids():
    """Три известных идентификатора — проблем нет."""
    problems = participant_problems(
        KNOWN_PARTICIPANT_IDS["9709112631"],
        KNOWN_PARTICIPANT_IDS["616610295207"],
        KNOWN_PARTICIPANT_IDS["7708607959"],
    )

    assert problems == []


def test_problems_report_placeholder_and_missing():
    """Заглушка и пустое значение — понятные предупреждения."""
    problems = participant_problems(
        placeholder_participant_id("6320033101", "632001001"),
        "",
        "2BE1f2e3d4c5b6a79887766554433221100",
    )

    text = " ".join(problems)
    assert "не подтверждён" in text
    assert "не задан" in text
    # Тензоровский идентификатор не считается ошибкой: участник мог быть
    # подключён к Тензору.
    assert "грузополучателя" not in text
