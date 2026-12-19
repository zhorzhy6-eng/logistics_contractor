# -*- coding: utf-8 -*-
"""
Настройки Hypothesis для property-слоя (PLAN-A S4.1).

Профиль общий для всех файлов tests/property: deadline отключён (на медленной
машине проверка адресов/дат не должна падать по таймингу), база примеров
лежит в tests/_tmp (gitignored), чтобы не плодить .hypothesis в корне.
"""
from pathlib import Path

from hypothesis import settings
from hypothesis.database import DirectoryBasedExampleDatabase

_TESTS_DIR = Path(__file__).resolve().parents[1]
_EXAMPLES_DIR = _TESTS_DIR / "_tmp" / "_hypothesis_property"
_EXAMPLES_DIR.mkdir(parents=True, exist_ok=True)

settings.register_profile(
    "property_s41",
    max_examples=200,
    deadline=None,
    database=DirectoryBasedExampleDatabase(str(_EXAMPLES_DIR)),
    print_blob=True,
)
settings.load_profile("property_s41")
