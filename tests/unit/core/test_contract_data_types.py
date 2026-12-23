#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты типизированных словарей договора (PLAN-A, S5.2).

`core/data/types.py` описывает фактический состав блоков словаря договора
(TypedDict), а `ContractData.to_generator_dict()` возвращает `ContractDict`.
Здесь проверяется контракт типов (ключи, обязательность, покрытие реальных
данных), сохранность поведения `coerce`/`to_generator_dict` и живая проверка,
что mypy действительно ловит опечатку `data["carrier"]["innn"]`.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import get_type_hints, is_typeddict

import pytest

from core.data import types as data_types
from core.data.contract_data import ContractData
from core.data.types import (
    ContractDict,
    ContractTermsDict,
    DriverDict,
    PartyDict,
    PointDict,
    PriceDict,
    VehicleDict,
)

PROJECT_ROOT = next(
    _path for _path in Path(__file__).resolve().parents
    if (_path / "pytest.ini").is_file()
)

TOP_LEVEL_KEYS = (
    "driver", "carrier", "customer", "vehicles", "tractor", "trailer",
    "contract", "city",
)


@pytest.mark.parametrize(
    "name",
    [
        "ContractDict", "ContractTermsDict", "DriverDict", "PartyDict",
        "PointDict", "PriceDict", "VehicleDict",
    ],
)
def test_typed_dicts_are_exported(name):
    """Все типы объявлены в `__all__` и являются настоящими TypedDict."""
    assert name in data_types.__all__
    assert is_typeddict(getattr(data_types, name))


def test_point_dict_has_exactly_four_required_string_keys():
    """Точка маршрута: ровно четыре обязательных строковых ключа."""
    assert set(PointDict.__annotations__) == {
        "name", "address", "date", "time_window",
    }
    assert PointDict.__required_keys__ == frozenset(PointDict.__annotations__)
    assert set(get_type_hints(PointDict).values()) == {str}


def test_contract_dict_covers_all_top_level_blocks():
    """`ContractDict` описывает все блоки, которые отдаёт `to_generator_dict`."""
    # Кроме блоков генератора — точки верхним уровнем (их принимает `coerce`
    # из плоского формата) и ссылки на записи справочника (`to_db_dict`).
    expected = set(TOP_LEVEL_KEYS) | {
        "loadings", "unloadings", "driver_id", "customer_id", "carrier_id",
    }
    assert ContractDict.__optional_keys__ == frozenset(expected)
    assert ContractDict.__required_keys__ == frozenset()
    for key in TOP_LEVEL_KEYS:
        assert key in ContractDict.__annotations__


def test_payload_blocks_fit_their_typed_dicts(contract_payload):
    """Ключи реального payload (фикстура) укладываются в объявленные типы."""
    data = ContractData.coerce(contract_payload).to_generator_dict()

    assert set(data) == set(TOP_LEVEL_KEYS)
    assert set(data["driver"]) <= set(DriverDict.__annotations__)
    assert set(data["carrier"]) <= set(PartyDict.__annotations__)
    assert set(data["customer"]) <= set(PartyDict.__annotations__)
    assert set(data["tractor"]) <= set(VehicleDict.__annotations__)
    assert set(data["trailer"]) <= set(VehicleDict.__annotations__)
    for vehicle in data["vehicles"]:
        assert set(vehicle) <= set(VehicleDict.__annotations__)
    for point in data["contract"]["loadings"] + data["contract"]["unloadings"]:
        assert set(point) == set(PointDict.__annotations__)
    assert set(data["contract"]) <= set(ContractTermsDict.__optional_keys__)


def test_price_dict_covers_price_fields_of_contract():
    """`PriceDict` — ценовые ключи блока `contract`; условий договора нет."""
    price_keys = set(PriceDict.__annotations__)
    assert {
        "vat_rate", "vat_rate_num", "price_with_vat", "price_without_vat",
        "vat_amount", "payment_days", "prepayment_amount",
        "prepayment_percent", "sum_total", "sum_wo_vat", "sum_vat",
    } <= price_keys
    assert "number" not in price_keys and "date" not in price_keys
    # ContractTermsDict наследует PriceDict — его ценовые ключи необязательны.
    assert PriceDict.__optional_keys__ <= ContractTermsDict.__optional_keys__
    assert PriceDict.__optional_keys__ <= frozenset(
        ContractTermsDict.__annotations__
    )


def test_coerce_does_not_lose_keys_or_change_values(contract_payload):
    """Страховка от известной грабли: `coerce` не теряет ключи блоков."""
    data = ContractData.coerce(contract_payload)
    for field_name in (
        "driver", "carrier", "customer", "vehicles", "tractor", "trailer",
        "contract",
    ):
        assert getattr(data, field_name) == contract_payload[field_name]


def test_to_generator_dict_key_order_unchanged(contract_payload):
    """Порядок ключей результата — прежний (поведение не изменилось)."""
    payload = ContractData.coerce(contract_payload).to_generator_dict()
    assert list(payload) == list(TOP_LEVEL_KEYS)
    assert list(payload["contract"]) == [
        *contract_payload["contract"], "loadings", "unloadings",
    ]


def test_mypy_catches_typo_in_carrier_key(tmp_path):
    """
    Проверка S5.2: mypy ловит `data["carrier"]["innn"]` на `ContractDict`.

    Пробник пишется во временную папку и проверяется mypy с конфигом
    проекта: опечатка — ровно одна ошибка `typeddict-item`, верный ключ
    `inn` ошибки не даёт. Новых зависимостей нет — mypy уже в проекте.
    """
    probe = tmp_path / "probe_contract_dict_s52.py"
    probe.write_text(
        "from core.data.contract_data import ContractData\n"
        "from core.data.types import ContractDict\n"
        "\n"
        'raw = {"carrier": {"inn": "7701234592"}, "contract": {"number": "1"}}\n'
        "data: ContractDict = ContractData.coerce(raw).to_generator_dict()\n"
        'ok = data["carrier"]["inn"]\n'
        'bad = data["carrier"]["innn"]\n',
        encoding="utf-8",
        errors="strict",
    )
    env = dict(os.environ)
    env["MYPYPATH"] = str(PROJECT_ROOT)
    env["PYTHONUTF8"] = "1"
    completed = subprocess.run(
        [
            sys.executable, "-m", "mypy",
            "--config-file", str(PROJECT_ROOT / "pyproject.toml"),
            "--cache-dir", str(tmp_path / "mypy_cache"),
            "--no-error-summary",
            str(probe),
        ],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    output = completed.stdout + completed.stderr
    errors = [line for line in output.splitlines() if ": error:" in line]

    assert completed.returncode == 1, output
    assert len(errors) == 1, output
    assert 'TypedDict "PartyDict" has no key "innn"' in errors[0], output
    assert "[typeddict-item]" in errors[0], output
    # Верный ключ `inn` ошибки не дал: сообщения про него в выводе нет.
    assert 'has no key "inn"' not in output
