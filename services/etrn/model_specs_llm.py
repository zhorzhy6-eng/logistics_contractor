#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Подсказка характеристик модели через GigaChat.

Зачем
-----
Справочник моделей заполняется вручную, а моделей несколько десятков.
GigaChat знает заводские характеристики многих машин, поэтому может
предложить черновик: оператор проверяет и сохраняет.

Почему это НЕ источник данных
-----------------------------
Языковая модель не «смотрит» в ОТТС и может уверенно назвать неверные
цифры. Поэтому:
  * ответ ограничен жёстким промптом: не знаешь — `null`, неоднозначная
    модель — `null`, только снаряжённая масса (не полная);
  * любое значение проходит проверку диапазона (авто 500–4500 кг,
    3–7 м и т.д.), а не «разумность на глаз»;
  * в титул и в справочник значение попадает ТОЛЬКО после подтверждения
    оператора и сохраняется с пометкой `source="llm"`.

Ключ GigaChat — из хранилища секретов проекта; в тестах клиент
подменяется.
"""

import json
import logging
import re
from typing import Any, Dict, Optional

from services.etrn.model_specs import (
    KIND_CARGO,
    KIND_TRAILER,
    KIND_TRUCK,
    save_spec as save_model_spec,
)

logger = logging.getLogger("services.etrn.model_specs_llm")

#: Жёсткий промпт: задача — точные цифры или null, без догадок.
SPECS_PROMPT = """Ты — технический справочник автомобилей. По названию модели
верни её ЗАВОДСКИЕ характеристики. Правила обязательны:

1. Если точных цифр не знаешь — верни null во всех полях. Придумывать,
   округлять «примерно», брать данные соседней модели ЗАПРЕЩЕНО.
2. Если модель неоднозначна (несколько поколений, рестайлинг, разные
   версии для рынков с отличающимися габаритами) и ты не можешь выбрать
   одну — верни null во всех полях.
3. Масса — ТОЛЬКО снаряжённая (curb weight), не полная и не максимальная.
4. Единицы: масса — килограммы, габариты — миллиметры, грузоподъёмность —
   тонны, объём — кубические метры.
5. Ответ — ОДИН JSON без markdown и без пояснений вне JSON:

{"mass_kg": число|null, "length_mm": число|null, "width_mm": число|null,
 "height_mm": число|null, "capacity_t": число|null, "volume_m3": число|null,
 "confidence": число от 0 до 1, "reason": "кратко, откуда цифры"}

confidence — твоя уверенность: 1.0 — точные заводские данные конкретной
модели; ниже 0.8 — если есть сомнение в поколении или комплектации.
"""

#: Разумные пределы: за ними ответ модели считается браком, а не «странным».
LIMITS = {
    KIND_CARGO: {
        "mass_kg": (500, 4500),
        "length_mm": (3000, 7000),
        "width_mm": (1500, 2300),
        "height_mm": (1300, 2400),
    },
    KIND_TRUCK: {
        "capacity_t": (5, 40),
        "volume_m3": (40, 150),
    },
    KIND_TRAILER: {
        "capacity_t": (10, 40),
        "volume_m3": (60, 160),
    },
}

#: Ниже этой уверенности подсказка требует проверки (и в диалоге помечается).
CONFIDENCE_MIN = 0.8


class SpecsUnavailable(RuntimeError):
    """GigaChat недоступен или не настроен."""


def build_request(kind: str, model: str) -> str:
    """Текст запроса: вид записи и название модели (без ПДн)."""
    kinds = {KIND_CARGO: "перевозимый автомобиль", KIND_TRUCK: "седельный тягач",
             KIND_TRAILER: "прицеп-автовоз"}
    return (
        f"Вид: {kinds.get(kind, kind)}.\n"
        f"Модель: {model.strip()}.\n"
        "Верни характеристики строго по правилам из системного сообщения."
    )


def _number(value: Any) -> Optional[float]:
    """
    Число из ответа модели (или None).

    Модель может ответить «2 020», «4,980» или «0,9». Запятая — это либо
    десятичный разделитель, либо разделитель тысяч: «4,5» — это 4.5, а
    «4,980» в миллиметрах — 4980. Различаем по числу знаков после запятой.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(" ", "").replace("\u00a0", "")
    if not text:
        return None
    if "," in text and "." in text:
        text = text.replace(",", "")
    elif "," in text:
        head, _sep, tail = text.partition(",")
        if len(tail) == 3 and head.isdigit():
            text = head + tail
        else:
            text = head + "." + tail
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    if not match:
        return None
    try:
        return float(match.group(0))
    except ValueError:
        return None


def _in_limits(field: str, value: Optional[float], kind: str) -> Optional[float]:
    """Отбрасывает значения за пределами разумных для этого вида."""
    if value is None:
        return None
    bounds = LIMITS.get(kind, {}).get(field)
    if not bounds:
        return value
    low, high = bounds
    if not low <= value <= high:
        logger.info("GigaChat: %s вне диапазона, отброшено", field)
        return None
    return value


def parse_answer(raw: Dict[str, Any], kind: str, model: str = "") -> Optional[Dict[str, Any]]:
    """
    Разбирает ответ модели в значения справочника.

    Возвращает ``{"values": {...}, "confidence": float, "reason": str,
    "model": str}`` или None, если моделей ответа не хватает для записи.
    """
    if not isinstance(raw, dict):
        return None
    confidence = _number(raw.get("confidence"))
    confidence = 0.0 if confidence is None else max(0.0, min(1.0, confidence))

    if kind == KIND_CARGO:
        fields = {
            "mass_kg": _in_limits("mass_kg", _number(raw.get("mass_kg")), kind),
            "length_m": _mm_to_m(
                _in_limits("length_mm", _number(raw.get("length_mm")), kind)),
            "width_m": _mm_to_m(
                _in_limits("width_mm", _number(raw.get("width_mm")), kind)),
            "height_m": _mm_to_m(
                _in_limits("height_mm", _number(raw.get("height_mm")), kind)),
            "volume_m3": None,
        }
    else:
        fields = {
            "capacity_t": _in_limits("capacity_t", _number(raw.get("capacity_t")), kind),
            "volume_m3": _in_limits("volume_m3", _number(raw.get("volume_m3")), kind),
        }
    values = {
        key: f"{value:g}"
        for key, value in fields.items()
        if value is not None
    }
    if not values:
        return None
    return {
        "values": values,
        "confidence": confidence,
        "reason": str(raw.get("reason") or "").strip()[:200],
        "model": (model or "").strip(),
    }


def _mm_to_m(value: Optional[float]) -> Optional[float]:
    """Миллиметры ответа → метры справочника (4.98, а не 4980)."""
    if value is None:
        return None
    return round(value / 1000.0, 3)


def _extract_content(response: Any) -> str:
    """
    Текст ответа GigaChat.

    ``complete_chat`` отдаёт сообщение модели: словарь с ``content`` (или
    списком частей). Всё остальное считаем «модель промолчала».
    """
    if isinstance(response, str):
        return response
    if isinstance(response, dict):
        content = response.get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = [
                str(part.get("text", ""))
                for part in content
                if isinstance(part, dict)
            ]
            return "".join(parts)
    return ""


def _parse_json_object(text: str) -> Optional[Dict[str, Any]]:
    """
    Терпимо вытаскивает JSON-объект из ответа модели.

    Модель может ответить «null» (честное «не знаю»), обернуть JSON в
    markdown или добавить пояснение. Строгий парсер распознавания на таком
    ответе падал и превращал «нет данных» в «сервис недоступен».
    """
    clean = str(text or "").strip()
    if not clean or clean.lower() in ("null", "none", "нет данных"):
        return None
    match = re.search(r"\{.*\}", clean, re.S)
    if not match:
        return None
    try:
        parsed = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def ask_model_specs(
    kind: str,
    model: str,
    *,
    client: Any = None,
) -> Optional[Dict[str, Any]]:
    """
    Спрашивает GigaChat о характеристиках модели.

    Используется прямой чат (``complete_chat``), а не распознавание
    документа: там ответ обязан быть объектом с полями, и честное «null»
    от модели ломало разбор.

    :param kind: вид записи (cargo / truck / trailer);
    :param model: название модели, как в заявке;
    :param client: клиент GigaChat (в тестах — подставной объект с
                   ``complete_chat``);
    :return: разобранный ответ (см. ``parse_answer``) или None
    :raises SpecsUnavailable: клиент не создан или сервис ответил ошибкой
    """
    text = str(model or "").strip()
    if not text:
        return None
    if client is None:
        from infrastructure.api.gigachat import GigaChatClient

        try:
            client = GigaChatClient()
        except Exception as exc:  # noqa: BLE001 — ключ/конфиг
            raise SpecsUnavailable(type(exc).__name__) from exc
    messages = [
        {"role": "system", "content": SPECS_PROMPT},
        {"role": "user", "content": build_request(kind, text)},
    ]
    try:
        response = client.complete_chat(messages, temperature=0.0)
    except Exception as exc:  # noqa: BLE001 — сеть/API
        raise SpecsUnavailable(type(exc).__name__) from exc
    raw = _parse_json_object(_extract_content(response))
    if raw is None:
        logger.info("GigaChat: нет данных по модели (%s)", kind)
        return None
    result = parse_answer(raw, kind, text)
    logger.info(
        "GigaChat: характеристики модели %s (%s)",
        "получены" if result else "нет данных",
        kind,
    )
    return result


def apply_result(kind: str, model: str, result: Dict[str, Any]) -> bool:
    """Сохраняет подтверждённые оператором значения в справочник моделей."""
    if not result or not result.get("values"):
        return False
    return save_model_spec(kind, model, result["values"], source="llm")


def to_cargo_fields(values: Dict[str, str]) -> Dict[str, str]:
    """Значения справочника → колонки таблицы груза (mass, length, …)."""
    mapping = {
        "mass_kg": "mass",
        "length_m": "length",
        "width_m": "width",
        "height_m": "height",
        "volume_m3": "volume",
    }
    return {mapping[key]: value for key, value in values.items() if key in mapping}


__all__ = [
    "CONFIDENCE_MIN",
    "LIMITS",
    "SPECS_PROMPT",
    "SpecsUnavailable",
    "apply_result",
    "ask_model_specs",
    "build_request",
    "parse_answer",
    "to_cargo_fields",
]
