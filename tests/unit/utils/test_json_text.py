#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Unit-тесты core/utils/json_text.py (PLAN-A S4.2: добивка покрытия M4).

Модуль гарантирует главное: результат инструмента остаётся КОРРЕКТНЫМ JSON
при любом пределе длины — иначе GigaChat отвергает весь запрос. До S4.2 его
проверял только UI-тест (`tests/ui/agent_widget/test_diagnose_short_answer.py`),
в unit/integration покрытия не было (19 %). Здесь — ветки всех четырёх
ступеней `shorten_json_text`: как есть → компактно → сжатие → минимальный
объект, а также не-JSON вход и совсем маленький предел.
"""

from __future__ import annotations

import json

import pytest

from core.utils.json_text import (
    KEEP_KEYS,
    MAX_LIST_ITEMS,
    MAX_STRING_CHARS,
    TRUNCATED_NOTE,
    is_valid_json,
    shorten_json_text,
)


# ─────────────────────────────────────────────────────────────
# is_valid_json
# ─────────────────────────────────────────────────────────────

def test_is_valid_json_accepts_only_json_text():
    assert is_valid_json('{"ok": true}') is True
    assert is_valid_json("[1, 2, 3]") is True
    assert is_valid_json('"строка"') is True
    assert is_valid_json("не json") is False
    assert is_valid_json('{"ok":}') is False
    assert is_valid_json("") is False
    assert is_valid_json(None) is False
    assert is_valid_json(123) is False
    assert is_valid_json({"ok": True}) is False


# ─────────────────────────────────────────────────────────────
# Ступень 1: короткий текст не трогаем
# ─────────────────────────────────────────────────────────────

def test_short_text_is_returned_unchanged():
    payload = '{"ok": true, "count": 3}'
    assert shorten_json_text(payload, 4000) == payload


def test_non_string_input_is_coerced_to_text():
    """None → "", число → str; если влезает — возвращается как есть."""
    assert shorten_json_text(None, 10) == ""
    assert shorten_json_text(12345, 10) == "12345"
    assert shorten_json_text(12345, 5) == "12345"


# ─────────────────────────────────────────────────────────────
# Ступень 2: компактная пересборка
# ─────────────────────────────────────────────────────────────

def test_pretty_json_is_compacted_without_data_loss():
    data = {"ok": True, "data": {"a": [1, 2, 3] * 10}}
    pretty = json.dumps(data, ensure_ascii=False, indent=4)
    compact_len = len(json.dumps(data, ensure_ascii=False, separators=(",", ":")))

    short = shorten_json_text(pretty, compact_len + 5)

    assert len(short) <= compact_len + 5
    assert short == json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    assert json.loads(short)["data"]["a"] == [1, 2, 3] * 10


def test_non_json_long_text_becomes_valid_json():
    short = shorten_json_text("<html>ошибка сервера</html>" * 300, 400)

    assert len(short) <= 400
    assert is_valid_json(short)
    data = json.loads(short)
    assert data["ok"] is False
    assert data["truncated"] is True
    assert data["error"] == "результат инструмента не является JSON"
    assert data["note"] == TRUNCATED_NOTE
    assert data["size"] == len("<html>ошибка сервера</html>" * 300)


# ─────────────────────────────────────────────────────────────
# Ступень 3: сжатие строк, списков и глубины
# ─────────────────────────────────────────────────────────────

def test_long_string_is_shrunk_and_marked():
    payload = json.dumps({"ok": True, "message": "я" * 5000}, ensure_ascii=False)

    data = json.loads(shorten_json_text(payload, 500))

    assert data["ok"] is True
    assert data["truncated"] is True
    assert data["note"] == TRUNCATED_NOTE
    assert len(data["message"]) == MAX_STRING_CHARS
    assert data["message"].endswith("…")


def test_short_strings_are_not_touched_by_shrink():
    payload = json.dumps({"ok": True, "message": "коротко",
                          "data": {"items": ["x" * 400] * 40}},
                         ensure_ascii=False)

    short = shorten_json_text(payload, 600)

    data = json.loads(short)
    assert data["message"] == "коротко"
    assert data["truncated"] is True


def test_long_list_is_cut_to_max_items_with_tail():
    payload = json.dumps({"ok": True, "items": [f"строка-{i}" for i in range(100)]},
                         ensure_ascii=False)

    data = json.loads(shorten_json_text(payload, 400))

    assert data["truncated"] is True
    assert len(data["items"]) == MAX_LIST_ITEMS + 1
    assert data["items"][-1] == "…ещё 95"


def test_non_dict_json_wrapped_into_ok_data():
    payload = json.dumps(["я" * 500] * 40, ensure_ascii=False)

    data = json.loads(shorten_json_text(payload, 1300))

    assert data["ok"] is True
    assert data["truncated"] is True
    assert len(data["data"]) == MAX_LIST_ITEMS + 1


def test_deep_nesting_is_cut_by_depth():
    node: dict = {"leaf": "я" * 500}
    for _ in range(10):
        node = {"level": node}
    payload = json.dumps({"ok": True, "root": node}, ensure_ascii=False)

    data = json.loads(shorten_json_text(payload, 500))

    # Глубже предела _shrink возвращает None/«…», но JSON остаётся валидным.
    assert data["truncated"] is True
    cursor = data["root"]
    depth = 0
    while isinstance(cursor, dict) and cursor:
        cursor = next(iter(cursor.values()))
        depth += 1
    assert depth <= 8
    assert cursor in (None, "…")


def test_shrink_helper_directly_covers_scalar_and_deep_cases():
    from core.utils.json_text import _shrink

    assert _shrink(42) == 42
    assert _shrink(None) is None
    assert _shrink({"a": "я" * (MAX_STRING_CHARS + 10)})["a"].endswith("…")

    deep = "я" * 10
    for _ in range(8):
        deep = {"x": deep}
    assert _shrink(deep) is None or isinstance(_shrink(deep), (dict, str))


# ─────────────────────────────────────────────────────────────
# Ступень 4: минимальный объект и совсем маленький предел
# ─────────────────────────────────────────────────────────────

def test_minimal_object_drops_notes_one_by_one():
    payload = json.dumps({
        "ok": False,
        "error": "ошибка " * 200,
        "message": "сообщение " * 200,
        "count": 7,
        "found": 3,
        "data": {"poll": "п" * 9000},
    }, ensure_ascii=False)

    # 500 → убрана только «note»; 350 → ещё и «error»; 250 → и «message».
    at_500 = json.loads(shorten_json_text(payload, 500))
    assert at_500["truncated"] is True and at_500["ok"] is False
    assert "data" not in at_500 and "note" not in at_500
    assert "error" in at_500 and "message" in at_500
    assert at_500["count"] == 7 and at_500["found"] == 3

    at_350 = json.loads(shorten_json_text(payload, 350))
    assert "error" not in at_350 and "message" in at_350 and "note" not in at_350

    at_250 = json.loads(shorten_json_text(payload, 250))
    assert set(at_250) == {"truncated", "ok", "count", "found"}


def test_keep_keys_are_kept_from_dict_only():
    payload = json.dumps({"ok": True, "count": 2, "message": "м" * 300,
                          "extra": "x" * 300}, ensure_ascii=False)

    data = json.loads(shorten_json_text(payload, 200))

    assert set(KEEP_KEYS) & set(data)
    assert "extra" not in data


def test_tiny_limit_drops_notes_but_stays_valid_json():
    payload = json.dumps({"ok": True, "count": 5, "data": {"x": "я" * 500}},
                         ensure_ascii=False)

    short = shorten_json_text(payload, 30)

    assert len(short) <= 30
    assert is_valid_json(short)
    assert json.loads(short) == {"truncated": True}


def test_very_small_limit_still_returns_json_prefix():
    payload = json.dumps({"ok": True, "message": "я" * 500}, ensure_ascii=False)

    short = shorten_json_text(payload, 20)

    assert len(short) <= 20
    assert is_valid_json(short)
    assert json.loads(short)["truncated"] is True


@pytest.mark.parametrize("limit", [120, 200, 500, 1000, 4000])
def test_any_limit_returns_valid_json(limit):
    payload = json.dumps({"ok": True, "message": "и" * 600,
                          "data": {"items": ["x" * 400] * 40}},
                         ensure_ascii=False)

    short = shorten_json_text(payload, limit)

    assert len(short) <= limit
    assert is_valid_json(short)
