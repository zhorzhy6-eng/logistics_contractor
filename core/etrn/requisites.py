# -*- coding: utf-8 -*-
"""
Проверка реквизитов контрагента: ИНН, КПП, ОГРН/ОГРНИП.

Зачем
-----
В накладной ИНН — идентификатор стороны. Опечатка в одной цифре делает
документ недействительным, а иногда «валидным» для чужой организации.
Контрольная сумма ловит такие ошибки до отправки: у 10-значного ИНН
(юрлицо) и 12-значного (ИП, физлицо) она считается по методике ФНС.

Что проверяется
---------------
* ИНН: длина 10 или 12, только цифры, контрольная сумма;
* КПП: 9 цифр, код причины постановки на учёт не «00»;
* ОГРН: 13 цифр, контрольная цифра; ОГРНИП — 15 цифр.

Границы
-------
Проверка не отвечает на вопрос «существует ли такая организация»: это
делает ЕГРЮЛ/DaData. Здесь — только арифметика и формат, без сети.
"""

import re
from typing import Any, List

__all__ = [
    "inn_is_valid",
    "inn_problems",
    "kpp_is_valid",
    "ogrn_is_valid",
    "ogrn_problems",
    "digits_only",
]


def digits_only(value: Any) -> str:
    """
    Только десятичные цифры значения (пробелы, дефисы и прочее отбрасываются).

    Именно isdecimal(), а не isdigit(): надстрочные «²»/«³» — тоже isdigit(),
    но int() их не разбирает, и контрольные суммы падали бы с ValueError.
    """
    return "".join(ch for ch in str(value or "") if ch.isdecimal())


def _inn_checksum(digits: str, weights: tuple[int, ...]) -> int:
    total = sum(int(digit) * weight for digit, weight in zip(digits, weights))
    return total % 11 % 10


#: Веса для первой контрольной цифры 12-значного ИНН.
_WEIGHTS_11 = (7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
#: Веса для второй контрольной цифры 12-значного ИНН.
_WEIGHTS_12 = (3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
#: Веса для 10-значного ИНН (одна контрольная цифра).
_WEIGHTS_10 = (2, 4, 10, 3, 5, 9, 4, 6, 8)


def inn_is_valid(inn: Any) -> bool:
    """
    Верна ли контрольная сумма ИНН (методика ФНС).

    10 цифр — юрлицо, 12 — ИП или физлицо. Иностранная организация в
    накладной может иметь иной ИНН — такие значения не проверяются
    (функция вернёт False, но `inn_problems` это учитывает).
    """
    value = digits_only(inn)
    if len(value) == 10:
        return _inn_checksum(value, _WEIGHTS_10) == int(value[9])
    if len(value) == 12:
        first = _inn_checksum(value[:10], _WEIGHTS_11)
        second = _inn_checksum(value[:11], _WEIGHTS_12)
        return first == int(value[10]) and second == int(value[11])
    return False


def inn_problems(inn: Any, label: str = "ИНН") -> List[str]:
    """
    Замечания по ИНН: пусто, длина, нецифровые символы, контрольная сумма.

    Для ИНН длиной 10 или 12 проверяется контрольная сумма. Иные длины —
    это либо иностранная организация, либо опечатка: сообщение говорит и
    то и другое, без ложной уверенности.
    """
    raw = str(inn or "").strip()
    if not raw:
        return [f"{label}: не заполнен"]
    value = digits_only(raw)
    if value != re.sub(r"[\s-]", "", raw):
        return [f"{label}: содержит нецифровые символы"]
    if len(value) not in (10, 12):
        return [
            f"{label}: должен быть 10 цифр (юрлицо) или 12 (ИП, физлицо), "
            f"сейчас {len(value)}"
        ]
    if not inn_is_valid(value):
        return [f"{label}: контрольная сумма не сходится — проверьте цифры"]
    return []


def kpp_is_valid(kpp: Any) -> bool:
    """КПП: 9 цифр, код причины постановки на учёт не «00»."""
    value = digits_only(kpp)
    if len(value) != 9:
        return False
    reason = value[4:6]
    return reason != "00"


def ogrn_is_valid(ogrn: Any) -> bool:
    """
    Контрольная цифра ОГРН (13) и ОГРНИП (15).

    ОГРН: первые 12 цифр как число mod 11, остаток mod 10 — последняя
    цифра. ОГРНИП: первые 14 цифр mod 13, остаток mod 10.
    """
    value = digits_only(ogrn)
    if len(value) == 13:
        base = int(value[:12])
        return (base % 11) % 10 == int(value[12])
    if len(value) == 15:
        base = int(value[:14])
        return (base % 13) % 10 == int(value[14])
    return False


def ogrn_problems(ogrn: Any, label: str = "ОГРН") -> List[str]:
    """Замечания по ОГРН/ОГРНИП: длина и контрольная цифра."""
    value = digits_only(ogrn)
    if not value:
        return [f"{label}: не заполнен"]
    if len(value) not in (13, 15):
        return [
            f"{label}: должен быть 13 цифр (юрлицо) или 15 (ИП), "
            f"сейчас {len(value)}"
        ]
    if not ogrn_is_valid(value):
        return [f"{label}: контрольная цифра не сходится — проверьте номер"]
    return []
