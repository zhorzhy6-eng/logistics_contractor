#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты подсказки характеристик через GigaChat (без сети).

Проверяется главное: значения из ответа модели принимаются только в
разумных пределах, «null» превращается в «нет данных», а уверенность и
основание сохраняются — оператор должен видеть, чему верить.
"""

import json

import pytest

from services.etrn.model_specs_llm import (
    KIND_CARGO,
    KIND_TRUCK,
    SPECS_PROMPT,
    SpecsUnavailable,
    ask_model_specs,
    build_request,
    parse_answer,
    to_cargo_fields,
)

GOOD = {
    "mass_kg": 2020,
    "length_mm": 4980,
    "width_mm": 1950,
    "height_mm": 1780,
    "capacity_t": None,
    "volume_m3": None,
    "confidence": 0.95,
    "reason": "gac.ru",
}


class FakeClient:
    """Подменяет клиент GigaChat: отдаёт заданное сообщение модели."""

    def __init__(self, answer=None, error=None):
        # answer — это СОДЕРЖИМОЕ сообщения (строка), как у complete_chat.
        self.answer = answer
        self.error = error
        self.calls = []

    def complete_chat(self, messages, temperature=None, **kwargs):
        self.calls.append((messages, temperature))
        if self.error is not None:
            raise self.error
        return {"role": "assistant", "content": self.answer, "tool_calls": []}


# ─────────────────────────────────────────────────────────────
# Промпт и запрос
# ─────────────────────────────────────────────────────────────

def test_prompt_forbids_guessing():
    text = SPECS_PROMPT.lower()

    assert "не знаешь" in text
    assert "запрещено" in text
    assert "снаряжённая" in text
    assert "json" in text


def test_build_request_contains_kind_and_model():
    request = build_request(KIND_CARGO, "GS8IIFL GX Premium")

    assert "перевозимый автомобиль" in request
    assert "GS8IIFL GX Premium" in request


def test_build_request_for_truck():
    assert "тягач" in build_request(KIND_TRUCK, "Volvo FH")


# ─────────────────────────────────────────────────────────────
# Разбор ответа
# ─────────────────────────────────────────────────────────────

def test_parse_cargo_answer():
    result = parse_answer(GOOD, KIND_CARGO, "GS8IIFL GX Premium")

    assert result["values"]["mass_kg"] == "2020"
    assert result["values"]["length_m"] == "4.98"
    assert result["values"]["width_m"] == "1.95"
    assert result["values"]["height_m"] == "1.78"
    assert result["confidence"] == 0.95
    assert result["reason"] == "gac.ru"


def test_parse_all_null_means_no_data():
    raw = {"mass_kg": None, "length_mm": None, "width_mm": None,
           "height_mm": None, "confidence": 0.0, "reason": "не знаю"}

    assert parse_answer(raw, KIND_CARGO) is None


def test_parse_drops_out_of_range():
    """Масса 12 000 кг для легкового авто — брак ответа, а не «странность»."""
    raw = dict(GOOD, mass_kg=12000)

    result = parse_answer(raw, KIND_CARGO)

    assert "mass_kg" not in result["values"]
    assert result["values"]["length_m"] == "4.98"


def test_parse_drops_absurd_dimensions():
    raw = dict(GOOD, length_mm=12000, height_mm=5000)

    result = parse_answer(raw, KIND_CARGO)

    assert "length_m" not in result["values"]
    assert "height_m" not in result["values"]


def test_parse_clamps_confidence():
    raw = dict(GOOD, confidence=1.7)
    assert parse_answer(raw, KIND_CARGO)["confidence"] == 1.0

    raw = dict(GOOD, confidence=-3)
    assert parse_answer(raw, KIND_CARGO)["confidence"] == 0.0


def test_parse_truck_answer():
    raw = {"capacity_t": 20, "volume_m3": 99, "confidence": 0.9}

    result = parse_answer(raw, KIND_TRUCK, "Volvo FH")

    assert result["values"] == {"capacity_t": "20", "volume_m3": "99"}


def test_parse_rejects_non_dict():
    assert parse_answer(None, KIND_CARGO) is None
    assert parse_answer("строка", KIND_CARGO) is None


def test_parse_number_with_spaces_and_comma():
    raw = {"mass_kg": "2 020", "length_mm": "4,980", "confidence": "0,9"}

    result = parse_answer(raw, KIND_CARGO)

    assert result["values"]["mass_kg"] == "2020"
    assert result["values"]["length_m"] == "4.98"


# ─────────────────────────────────────────────────────────────
# Запрос к клиенту
# ─────────────────────────────────────────────────────────────

def test_ask_uses_client_and_prompt():
    client = FakeClient(json.dumps(GOOD))

    result = ask_model_specs(KIND_CARGO, "GS8IIFL GX Premium", client=client)

    assert result["values"]["mass_kg"] == "2020"
    messages = client.calls[0][0]
    assert messages[0]["content"] is SPECS_PROMPT
    assert "GS8IIFL GX Premium" in messages[1]["content"]


def test_ask_empty_model_makes_no_request():
    client = FakeClient(json.dumps(GOOD))

    assert ask_model_specs(KIND_CARGO, "   ", client=client) is None
    assert client.calls == []


def test_ask_network_error_raises_unavailable():
    client = FakeClient(error=RuntimeError("нет сети"))

    with pytest.raises(SpecsUnavailable):
        ask_model_specs(KIND_CARGO, "GS8", client=client)


def test_ask_null_answer_means_no_data():
    """Честное «null» от модели — это «нет данных», а не сбой сервиса."""
    client = FakeClient("null")

    assert ask_model_specs(KIND_CARGO, "Неизвестная модель", client=client) is None


def test_ask_markdown_answer_is_parsed():
    client = FakeClient("```json\n" + json.dumps(GOOD) + "\n```")

    result = ask_model_specs(KIND_CARGO, "GS8", client=client)

    assert result["values"]["mass_kg"] == "2020"


def test_ask_garbage_answer_returns_none():
    client = FakeClient("Извините, не знаю характеристик этой модели.")

    assert ask_model_specs(KIND_CARGO, "GS8", client=client) is None


def test_to_cargo_fields_mapping():
    assert to_cargo_fields({"mass_kg": "2020", "length_m": "4.98"}) == {
        "mass": "2020", "length": "4.98",
    }
