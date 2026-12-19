# -*- coding: utf-8 -*-
"""
Property-проверки «суммы прописью» (core/num_to_words.py).

S4.1 «Property-based»: склонения рублей и копеек, разряды до 999 трлн,
разложение по разрядам, отрицательные суммы, округление, предел и
нечисловые значения. Генераторы — числа и текст; ПДн нет.
"""
from __future__ import annotations

import math

import pytest
from hypothesis import given, strategies as st

from core.num_to_words import (
    BILLIONS_FORMS,
    KOPEKS_FORMS,
    RUBLES_FORMS,
    THOUSANDS_FORMS,
    TRILLIONS_FORMS,
    _integer_to_words,
    _plural_form,
    _triple_to_words,
    amount_to_words,
)

MILLIONS_FORMS = {"one": "миллион", "few": "миллиона", "many": "миллионов"}


def _ref_plural(n, forms):
    """Независимая формула склонения: 11–19 → many, 1 → one, 2–4 → few."""
    n = abs(n) % 100
    if 11 <= n <= 19:
        return forms["many"]
    n = n % 10
    if n == 1:
        return forms["one"]
    if 2 <= n <= 4:
        return forms["few"]
    return forms["many"]


def _cap(text):
    return text[:1].upper() + text[1:]


@given(n=st.integers(min_value=0, max_value=10**12))
def test_amount_plural_suffix(n):
    """Целая сумма: форма «рубль/рубля/рублей», «00 копеек», без двойных пробелов."""
    text = amount_to_words(n)
    assert text.endswith(f"{_ref_plural(n, RUBLES_FORMS)} 00 копеек")
    assert text[0].isupper()
    assert "  " not in text and text == text.strip()


@given(n=st.integers(min_value=0, max_value=10**12))
def test_amount_str_input(n):
    """Строка с целым числом даёт тот же результат, что и int."""
    assert amount_to_words(str(n)) == amount_to_words(n)


@given(n=st.integers(min_value=1, max_value=10**12))
def test_amount_negative(n):
    """Отрицательная сумма — «Минус » + та же пропись."""
    assert amount_to_words(-n) == "Минус " + amount_to_words(n)


@given(n=st.integers(min_value=0, max_value=10**12),
       k=st.integers(min_value=1, max_value=99))
def test_amount_kopeks(n, k):
    """Ненулевые копейки — прописью, с верным склонением и без цифр."""
    amount = n + k / 100
    if amount >= 10**15:
        return
    text = amount_to_words(amount)
    assert text.endswith(f" {_ref_plural(k, KOPEKS_FORMS)}")
    assert not any(ch.isdigit() for ch in text)


@given(n=st.integers(min_value=1, max_value=999_999_999_999_999))
def test_amount_limit_ok(n):
    """До 999 999 999 999 999 рублей включительно — всегда непустая пропись."""
    text = amount_to_words(n)
    assert "руб" in text and text.endswith("00 копеек")


@given(n=st.integers(min_value=10**15, max_value=10**18))
def test_amount_above_limit(n):
    """Выше 999 трлн — явный ValueError (не IndexError)."""
    with pytest.raises(ValueError):
        amount_to_words(n)


@given(n=st.integers(min_value=0, max_value=10**8))
def test_plural_reference(n):
    """_plural_form совпадает с независимой формулой для всех форм."""
    for forms in (RUBLES_FORMS, KOPEKS_FORMS, THOUSANDS_FORMS,
                  BILLIONS_FORMS, TRILLIONS_FORMS, MILLIONS_FORMS):
        assert _plural_form(n, forms) == _ref_plural(n, forms)


@given(n=st.integers(min_value=0, max_value=10**8), k=st.integers(min_value=1, max_value=100))
def test_plural_periodic(n, k):
    """Склонение зависит только от n % 100; знак не важен."""
    for forms in (RUBLES_FORMS, KOPEKS_FORMS):
        assert _plural_form(n, forms) == _plural_form(n % 100, forms)
        assert _plural_form(n, forms) == _plural_form(n + 100 * k, forms)
        assert _plural_form(-n, forms) == _plural_form(n, forms)


@given(n=st.integers(min_value=0, max_value=999))
def test_triple_contract(n):
    """Тройка: пустая для нуля, без цифр; женский род — только для 1/2."""
    male = _triple_to_words(n)
    female = _triple_to_words(n, female=True)
    if n == 0:
        assert male == female == ""
        return
    assert male and female
    assert not any(ch.isdigit() for ch in male)
    assert not any(ch.isdigit() for ch in female)
    special = (n % 10 in (1, 2)) and not (11 <= n % 100 <= 19)
    assert (male != female) == special


@given(n=st.integers(min_value=1, max_value=999))
def test_integer_words_capitalized_triple(n):
    """_integer_to_words(1..999) — та же тройка с заглавной буквы."""
    word = _integer_to_words(n)
    assert word == _cap(_triple_to_words(n))


@given(t=st.integers(min_value=1, max_value=999), u=st.integers(min_value=0, max_value=999))
def test_thousands_decomposition(t, u):
    """t тысяч + u: склонение тысяч (женский род) и остаток."""
    n = t * 1000 + u
    text = amount_to_words(n)
    prefix = f"{_triple_to_words(t, female=True)} {_ref_plural(t, THOUSANDS_FORMS)}"
    body = _cap(prefix) + (f" {_triple_to_words(u)}" if u else "")
    assert text == f"{body} {_ref_plural(n, RUBLES_FORMS)} 00 копеек"


@given(m=st.integers(min_value=1, max_value=999), u=st.integers(min_value=0, max_value=999))
def test_millions_decomposition(m, u):
    """m миллионов + u: мужской род, верное склонение."""
    n = m * 1_000_000 + u
    text = amount_to_words(n)
    prefix = _cap(f"{_triple_to_words(m)} {_ref_plural(m, MILLIONS_FORMS)}")
    body = prefix + (f" {_triple_to_words(u)}" if u else "")
    assert text == f"{body} {_ref_plural(n, RUBLES_FORMS)} 00 копеек"


@given(b=st.integers(min_value=1, max_value=999), u=st.integers(min_value=0, max_value=999))
def test_billions_decomposition(b, u):
    """b миллиардов + u: разряд миллиардов не «протекает» в миллионы."""
    n = b * 1_000_000_000 + u
    text = amount_to_words(n)
    prefix = _cap(f"{_triple_to_words(b)} {_ref_plural(b, BILLIONS_FORMS)}")
    body = prefix + (f" {_triple_to_words(u)}" if u else "")
    assert text == f"{body} {_ref_plural(n, RUBLES_FORMS)} 00 копеек"


@given(t=st.integers(min_value=1, max_value=999), u=st.integers(min_value=0, max_value=999))
def test_trillions_decomposition(t, u):
    """t триллионов + u: верхний разряд и остаток."""
    n = t * 1_000_000_000_000 + u
    text = amount_to_words(n)
    prefix = _cap(f"{_triple_to_words(t)} {_ref_plural(t, TRILLIONS_FORMS)}")
    body = prefix + (f" {_triple_to_words(u)}" if u else "")
    assert text == f"{body} {_ref_plural(n, RUBLES_FORMS)} 00 копеек"


@given(
    t=st.integers(min_value=1, max_value=999),
    b=st.integers(min_value=0, max_value=999),
    m=st.integers(min_value=0, max_value=999),
    th=st.integers(min_value=0, max_value=999),
    u=st.integers(min_value=0, max_value=999),
)
def test_all_scales_decomposition(t, b, m, th, u):
    """Все пять разрядов вместе: полная пропись собирается по частям."""
    n = t * 10**12 + b * 10**9 + m * 10**6 + th * 10**3 + u
    parts = [f"{_triple_to_words(t)} {_ref_plural(t, TRILLIONS_FORMS)}"]
    if b:
        parts.append(f"{_triple_to_words(b)} {_ref_plural(b, BILLIONS_FORMS)}")
    if m:
        parts.append(f"{_triple_to_words(m)} {_ref_plural(m, MILLIONS_FORMS)}")
    if th:
        parts.append(f"{_triple_to_words(th, female=True)} {_ref_plural(th, THOUSANDS_FORMS)}")
    if u:
        parts.append(_triple_to_words(u))
    expected = _cap(" ".join(parts))
    assert amount_to_words(n) == f"{expected} {_ref_plural(n, RUBLES_FORMS)} 00 копеек"


@given(n=st.integers(min_value=0, max_value=999))
def test_small_no_scale_words(n):
    """До тысячи в прописи нет названий старших разрядов."""
    text = amount_to_words(n)
    for scale in ("тысяч", "миллион", "миллиард", "триллион"):
        assert scale not in text


@given(n=st.integers(min_value=1, max_value=999_999_999))
def test_other_currency(n):
    """currency != «rub» — только число прописью, без «рублей»."""
    text = amount_to_words(n, currency="usd")
    assert text == _integer_to_words(n)
    assert "руб" not in text


@given(n=st.integers(min_value=1, max_value=999_999_999))
def test_other_currency_negative(n):
    """Отрицательное число в другой валюте — «Минус » + пропись."""
    assert amount_to_words(-n, currency="usd") == "Минус " + _integer_to_words(n)


@given(n=st.integers(min_value=0, max_value=10**8), k=st.integers(min_value=1, max_value=99))
def test_other_currency_ignores_kopeks(n, k):
    """В другой валюте копейки не печатаются — только целые единицы."""
    assert amount_to_words(n + k / 100, currency="usd") == _integer_to_words(n)


@given(k=st.integers(min_value=1, max_value=4))
def test_tiny_amount_rounds_to_zero(k):
    """Меньше половины копейки по модулю — «Ноль рублей», без минуса."""
    zero = amount_to_words(0)
    assert amount_to_words(k / 1000) == zero
    assert amount_to_words(-k / 1000) == zero


@given(n=st.integers(min_value=0, max_value=10**7))
def test_rounding_carry_to_next_ruble(n):
    """0,999 рубля округляется до следующего целого рубля."""
    assert amount_to_words(n + 0.999) == amount_to_words(n + 1)


@given(k=st.integers(min_value=1, max_value=99))
def test_zero_rubles_with_kopeks(k):
    """Ноль рублей с копейками: «Ноль рублей … копейка/копейки/копеек»."""
    text = amount_to_words(k / 100)
    assert text.startswith("Ноль рублей ")
    assert text.endswith(f" {_ref_plural(k, KOPEKS_FORMS)}")
    assert not any(ch.isdigit() for ch in text)


@given(n=st.integers(min_value=1, max_value=10**8), k=st.integers(min_value=0, max_value=99))
def test_negative_with_kopeks(n, k):
    """Отрицательная сумма с копейками — «Минус » + положительная пропись."""
    amount = n + k / 100
    assert amount_to_words(-amount) == "Минус " + amount_to_words(amount)


@given(n=st.integers(min_value=0, max_value=10**9), d=st.integers(min_value=0, max_value=99))
def test_rounding_idempotent(n, d):
    """Округление до копеек идемпотентно: round(x, 2) не меняет ответ."""
    x = n + d / 1000
    assert amount_to_words(x) == amount_to_words(round(x, 2))


@given(v=st.sampled_from([
    "nan", "NaN", "inf", "-inf", "Infinity", "1e309",
    float("nan"), float("inf"), float("-inf"), None, "", "abc", [], {},
]))
def test_invalid_amount_empty(v):
    """Нечисловые/нефинитные значения — пустая строка, без исключений."""
    assert amount_to_words(v) == ""


@given(text=st.text(alphabet="0123456789eE+-. абвгд", min_size=0, max_size=12))
def test_amount_text_contract(text):
    """Текст: не число/нефинит → ""; выше предела → ValueError; иначе пропись."""
    try:
        value = float(text)
    except ValueError:
        value = None
    if value is None or not math.isfinite(value):
        assert amount_to_words(text) == ""
    elif abs(value) >= 10**15:
        with pytest.raises(ValueError):
            amount_to_words(text)
    else:
        assert amount_to_words(text) != ""
