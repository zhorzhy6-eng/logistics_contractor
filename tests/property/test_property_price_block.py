# -*- coding: utf-8 -*-
"""
Property-проверки блока «стоимость и НДС» (core/data/price_block.py).

S4.1 «Property-based»: разбор чисел, ставки, «НДС в том числе», срок оплаты,
предоплата и сборка блока. Генераторы строят числа, ставки и конфликтующие
значения; проверяются формулы, границы и инварианты словаря contract.
"""
from __future__ import annotations

from hypothesis import given, strategies as st

from core.data.price_block import (
    build_price_block,
    format_rate,
    payment_days,
    prepayment_values,
    rate_number,
    resolve_rate,
    to_float,
)
from core.data.vat import VAT_RATES, normalize_vat_rate, vat_rate_number

CYR = "абвгдежзиклмнопрстуфхцчшщыьэюя"
NON_FINITE_STRINGS = [
    "nan", "NaN", "NAN", "inf", "+inf", "-inf", "Infinity", "-Infinity",
    "1e309", "-1e309",
]
NON_FINITE_FLOATS = [float("nan"), float("inf"), float("-inf")]


# ── to_float ───────────────────────────────────────────────────────────


@given(n=st.integers(min_value=-10**12, max_value=10**12))
def test_to_float_int(n):
    """Целое (не bool) разбирается в float без потерь."""
    assert to_float(n) == float(n)


@given(x=st.floats(allow_nan=False, allow_infinity=False, width=64))
def test_to_float_float(x):
    """Конечный float возвращается как есть."""
    assert to_float(x) == x


@given(n=st.integers(min_value=0, max_value=10**12))
def test_to_float_space_thousands(n):
    """Пробелы и неразрывные пробелы — разделители тысяч."""
    spaced = f"{n:,}".replace(",", " ")
    assert to_float(spaced) == float(n)
    assert to_float(f"{n:,}".replace(",", "\u00a0")) == float(n)


@given(n=st.integers(min_value=0, max_value=10**6), k=st.integers(min_value=0, max_value=99))
def test_to_float_comma(n, k):
    """Запятая — десятичный разделитель."""
    assert to_float(f"{n},{k:02d}") == float(f"{n}.{k:02d}")


@given(n=st.integers(min_value=1_000_000, max_value=10**12))
def test_to_float_dot_thousands(n):
    """Точки как разделители тысяч (две и больше) склеиваются обратно."""
    assert to_float(f"{n:,}".replace(",", ".")) == float(n)


@given(n=st.integers(min_value=1_000_000, max_value=10**9),
       k=st.integers(min_value=0, max_value=99))
def test_to_float_thousands_and_comma(n, k):
    """Тысячи (пробел или точка) вместе с десятичной запятой."""
    expected = float(f"{n}.{k:02d}")
    assert to_float(f"{n:,}".replace(",", " ") + f",{k:02d}") == expected
    assert to_float(f"{n:,}".replace(",", ".") + f",{k:02d}") == expected


@given(n=st.integers(min_value=1, max_value=10**12))
def test_to_float_negative_thousands(n):
    """Отрицательные суммы с пробельными тысячами."""
    assert to_float("-" + f"{n:,}".replace(",", " ")) == -float(n)
    assert to_float("-" + f"{n:,}".replace(",", "\u00a0")) == -float(n)


@given(n=st.integers(min_value=0, max_value=10000))
def test_to_float_percent(n):
    """Знак процента отбрасывается."""
    assert to_float(f"{n}%") == float(n)


@given(n=st.integers(min_value=0, max_value=1000))
def test_to_float_percent_with_spaces(n):
    """« 5 % » — тоже число 5."""
    assert to_float(f" {n} % ") == float(n)


@given(v=st.sampled_from(NON_FINITE_STRINGS))
def test_to_float_nonfinite_strings(v):
    """nan/±inf/переполнение — не число: default, не NaN/бесконечность."""
    assert to_float(v) is None
    assert to_float(v, default=-7.5) == -7.5
    assert rate_number(v) is None
    assert payment_days(v) is None


@given(v=st.sampled_from(NON_FINITE_FLOATS))
def test_to_float_nonfinite_floats(v):
    """Уже готовые float('nan')/float('inf') — тоже default."""
    assert to_float(v) is None
    assert to_float(v, default=-7.5) == -7.5
    assert rate_number(v) is None
    assert payment_days(v) is None


@given(text=st.text(alphabet=CYR, min_size=1, max_size=12))
def test_to_float_cyrillic_junk(text):
    """Кириллический мусор — default; не nan и не исключение."""
    assert to_float(text) is None
    assert to_float(text, default=3.5) == 3.5
    assert rate_number(text) is None
    assert payment_days(text) is None


@given(x=st.floats(allow_nan=False, allow_infinity=False, width=64))
def test_to_float_idempotent(x):
    """to_float(to_float(x)) == to_float(x) для конечного x."""
    once = to_float(x)
    assert once is not None
    assert to_float(once) == once


# ── ставки: rate_number / format_rate / resolve_rate ───────────────────


@given(n=st.integers(min_value=0, max_value=100))
def test_rate_number_int(n):
    """Целая ставка 0…100 возвращается float."""
    assert rate_number(n) == float(n)


@given(n=st.integers(min_value=-1000, max_value=1000))
def test_rate_number_range(n):
    """Вне 0…100 — None; внутри — число."""
    expected = float(n) if 0 <= n <= 100 else None
    assert rate_number(n) == expected


@given(k=st.integers(min_value=-1000, max_value=1000))
def test_rate_number_fractional(k):
    """Дробные ставки (шаг 0,1) — та же граница 0…100."""
    value = k / 10
    expected = value if 0 <= value <= 100 else None
    assert rate_number(value) == expected


@given(k=st.integers(min_value=0, max_value=1000))
def test_format_rate_decimal_roundtrip(k):
    """format_rate → rate_number возвращает ту же ставку (шаг 0,1)."""
    r = k / 10
    assert rate_number(format_rate(r)) == r
    assert format_rate(float(k // 10)) == f"{k // 10}%"
    if k % 10 == 0:
        assert format_rate(r) == f"{k // 10}%"
    else:
        assert format_rate(r) == f"{k // 10}.{k % 10}%"


@given(
    label=st.sampled_from(VAT_RATES),
    num=st.one_of(
        st.integers(-50, 200),
        st.sampled_from(["nan", "inf", "abc", "5%", None, 7.5]),
    ),
)
def test_resolve_valid_label_wins(label, num):
    """Валидная строка важнее конфликтующего числа (D1)."""
    assert resolve_rate(label, num) == (label, vat_rate_number(label))


@given(label=st.sampled_from(VAT_RATES))
def test_resolve_variant_label(label):
    """Регистр, пробелы и «%» не мешают узнать ту же ставку."""
    variants = {
        "Без НДС": ["без ндс", "БЕЗ НДС", " ндс не облагается ", "не облагается"],
        "0%": ["0", "0.0", " 0 % "],
        "5%": ["5", "5.0", " 5 % "],
        "7%": ["7", "7.0", " 7 % "],
        "10%": ["10", "10.0", " 10 % "],
        "22%": ["22", "22.0", " 22 % "],
    }[label]
    for variant in variants:
        assert resolve_rate(variant, 999) == (label, vat_rate_number(label))


@given(
    num=st.integers(min_value=0, max_value=100),
    bad=st.sampled_from(["20%", "18%", "101%", "abc", "", "   ", None, "мусор"]),
)
def test_resolve_invalid_falls_back_to_number(num, bad):
    """Невалидная строка число не перекрывает — оно запасной источник."""
    assert normalize_vat_rate(bad) == ""
    assert resolve_rate(bad, num) == (f"{num}%", float(num))


@given(
    bad=st.sampled_from(["20%", "abc", "", None]),
    badnum=st.sampled_from(["nan", "inf", "abc", -1, 101, None]),
    default=st.sampled_from(VAT_RATES),
)
def test_resolve_default(bad, badnum, default):
    """Оба источника негодны — ставка по умолчанию сохраняет свою метку."""
    assert resolve_rate(bad, badnum, default=default) == (
        default, vat_rate_number(default)
    )


@given(
    rate=st.one_of(
        st.sampled_from(VAT_RATES),
        st.text(alphabet="0123456789%., " + CYR, max_size=10),
    ),
    num=st.one_of(st.integers(-10, 200), st.sampled_from(["nan", "inf", "abc", None])),
)
def test_resolve_invariants(rate, num):
    """Результат resolve_rate — непустая подпись и число в пределах 0…100."""
    label, number = resolve_rate(rate, num)
    assert isinstance(label, str) and label
    assert 0 <= number <= 100


# ── payment_days ───────────────────────────────────────────────────────


@given(n=st.integers(min_value=1, max_value=100000))
def test_payment_days_positive_ints(n):
    """Положительное целое и его текстовые формы («45 дн.» и т. п.)."""
    assert payment_days(n) == n
    assert payment_days(str(n)) == n
    assert payment_days(f"{n} дн.") == n
    assert payment_days(f"{n} дней") == n
    assert payment_days(f"оплата {n}") == n


@given(n=st.integers(min_value=1, max_value=100000))
def test_payment_days_long_phrase(n):
    """Фраза «срок оплаты: N банковских дней» — первое число."""
    assert payment_days(f"срок оплаты: {n} банковских дней") == n


@given(n=st.integers(min_value=-1000, max_value=0))
def test_payment_days_nonpositive(n):
    """Ноль и отрицательные — None."""
    assert payment_days(n) is None


@given(k=st.integers(min_value=0, max_value=100000))
def test_payment_days_fraction(k):
    """Дробный срок усекается до целых; меньше рубля — None."""
    x = k / 100
    expected = k // 100 if k >= 100 else None
    assert payment_days(x) == expected


@given(amount=st.one_of(
    st.integers(-100000, 100000),
    st.integers(0, 10**6).map(lambda k: k / 100),
))
def test_payment_days_contract(amount):
    """Результат payment_days — None или положительный int."""
    result = payment_days(amount)
    assert result is None or (isinstance(result, int) and result > 0)


@given(text=st.text(alphabet="0123456789 абвгдеёжзийклмнопрстуфхцчшщъыьэюя.,-%",
                     min_size=0, max_size=25))
def test_payment_days_text_contract(text):
    """На любом тексте — None или положительный int, без исключений."""
    result = payment_days(text)
    assert result is None or (isinstance(result, int) and result > 0)


# ── prepayment_values ──────────────────────────────────────────────────


@given(total=st.integers(min_value=10_000, max_value=10**9).map(lambda k: k / 100),
       percent=st.integers(min_value=1, max_value=100))
def test_prepayment_percent(total, percent):
    """Предоплата процентом считается от итога."""
    amount, share = prepayment_values(total, None, percent)
    assert amount == round(total * percent / 100.0, 2)
    assert share == float(percent)
    assert amount > 0
    assert amount <= total


@given(total=st.integers(min_value=10_000, max_value=10**9).map(lambda k: k / 100),
       percent=st.integers(min_value=1, max_value=100))
def test_prepayment_amount(total, percent):
    """Предоплата суммой даёт процент от итога."""
    amount, _ = prepayment_values(total, None, percent)
    a2, p2 = prepayment_values(total, amount, None)
    assert a2 == amount
    assert p2 == round(amount / total * 100.0, 2)


@given(total=st.integers(min_value=10_000, max_value=10**9).map(lambda k: k / 100),
       percent=st.integers(min_value=1, max_value=100))
def test_prepayment_roundtrip(total, percent):
    """(сумма, процент) — неподвижная точка: повторный вызов не меняет."""
    first = prepayment_values(total, None, percent)
    assert prepayment_values(total, *first) == first


@given(
    a=st.integers(min_value=-1000, max_value=0),
    p=st.integers(min_value=-1000, max_value=0),
    total=st.integers(min_value=0, max_value=10**6),
)
def test_prepayment_negative_clamped(a, p, total):
    """Отрицательные предоплаты обнуляются."""
    assert prepayment_values(total, a, p) == (0.0, 0.0)


@given(percent=st.integers(min_value=1, max_value=100),
       amount=st.integers(min_value=1, max_value=10**6))
def test_prepayment_zero_total(percent, amount):
    """При нулевом итоге процент сохраняется, сумма — ноль."""
    assert prepayment_values(0, None, percent) == (0.0, float(percent))
    assert prepayment_values(0, amount, None) == (float(amount), 0.0)


@given(
    a=st.integers(min_value=0, max_value=10**7).map(lambda k: k / 100),
    p=st.integers(min_value=0, max_value=1000).map(lambda k: k / 10),
    total=st.integers(min_value=0, max_value=10**8).map(lambda k: k / 100),
)
def test_prepayment_invariants(a, p, total):
    """Сумма и процент предоплаты — неотрицательные, до копеек."""
    amount, share = prepayment_values(total, a, p)
    assert amount >= 0 and share >= 0
    assert round(amount, 2) == amount and round(share, 2) == share


# ── build_price_block ──────────────────────────────────────────────────


@given(total=st.integers(min_value=1, max_value=10**7).map(lambda k: k / 100),
       label=st.sampled_from(VAT_RATES),
       conflict=st.integers(min_value=0, max_value=100))
def test_build_block_total_formulas(total, label, conflict):
    """«НДС в том числе»: итог главный; база и налог сходятся до копейки."""
    block = build_price_block(total=total, vat_rate=label, vat_rate_num=conflict)
    rate = vat_rate_number(label)
    expected_total = round(total, 2)
    expected_base = round(expected_total / (1 + rate / 100), 2)
    expected_vat = round(expected_total - expected_base, 2)
    assert block["vat_rate"] == label
    assert block["vat_rate_num"] == rate
    assert block["price_with_vat"] == expected_total
    assert block["price_without_vat"] == expected_base
    assert block["vat_amount"] == expected_vat
    assert block["sum_total"] == expected_total
    assert block["sum_wo_vat"] == expected_base
    assert block["sum_vat"] == expected_vat
    assert round(expected_base + expected_vat, 2) == expected_total


@given(total=st.integers(min_value=100, max_value=10**7).map(lambda k: k / 100),
       label=st.sampled_from([x for x in VAT_RATES if vat_rate_number(x) == 0]))
def test_build_block_zero_rates(total, label):
    """«Без НДС» и «0%»: налог 0, база равна итогу."""
    block = build_price_block(total=total, vat_rate=label)
    assert block["vat_rate_num"] == 0.0
    assert block["vat_amount"] == 0.0
    assert block["price_without_vat"] == block["price_with_vat"] == round(total, 2)


@given(total=st.integers(min_value=100, max_value=10**7).map(lambda k: k / 100),
       label=st.sampled_from([x for x in VAT_RATES if vat_rate_number(x) > 0]))
def test_build_block_nonzero_rates(total, label):
    """При ненулевой ставке база меньше итога, налог положителен."""
    block = build_price_block(total=total, vat_rate=label)
    assert 0 < block["price_without_vat"] < block["price_with_vat"]
    assert block["vat_amount"] > 0


@given(base=st.integers(min_value=100, max_value=10**7).map(lambda k: k / 100),
       label=st.sampled_from(VAT_RATES))
def test_build_block_from_base(base, label):
    """Старая запись без итога: итог восстанавливается от базы."""
    block = build_price_block(base=base, vat_rate=label)
    rate = vat_rate_number(label)
    expected_total = round(base * (1 + rate / 100), 2)
    expected_base = round(expected_total / (1 + rate / 100), 2)
    assert block["price_with_vat"] == expected_total
    assert block["price_without_vat"] == expected_base
    assert block["vat_amount"] == round(expected_total - expected_base, 2)
    assert block["vat_rate"] == label


@given(total=st.integers(min_value=100, max_value=10**7).map(lambda k: k / 100),
       base=st.integers(min_value=100, max_value=10**7).map(lambda k: k / 100),
       label=st.sampled_from(VAT_RATES))
def test_build_block_total_beats_base(total, base, label):
    """Если итог есть — база из старой записи не используется."""
    block = build_price_block(total=total, base=base, vat_rate=label)
    assert block["price_with_vat"] == round(total, 2)


@given(total=st.integers(min_value=100, max_value=10**7).map(lambda k: k / 100),
       base=st.integers(min_value=100, max_value=10**7).map(lambda k: k / 100),
       label=st.sampled_from(VAT_RATES))
def test_build_block_single_sum(total, base, label):
    """single_sum: одна сумма, ставка «0%», полей НДС нет."""
    block = build_price_block(total=total, base=base, vat_rate=label, single_sum=True)
    assert block["vat_rate"] == "0%"
    assert block["vat_rate_num"] == 0.0
    assert block["price_with_vat"] == block["price_without_vat"] == round(total, 2)
    assert block["vat_amount"] == 0.0
    assert "sum_wo_vat" not in block and "sum_vat" not in block
    only_base = build_price_block(base=base, vat_rate=label, single_sum=True)
    assert only_base["price_with_vat"] == round(base, 2)


@given(label=st.sampled_from(VAT_RATES), days=st.integers(min_value=1, max_value=1000),
       text=st.text(alphabet=CYR + " ", min_size=0, max_size=20))
def test_build_block_days_special(label, days, text):
    """Срок оплаты и особые условия попадают в блок; пустые — нет."""
    block = build_price_block(total=1000, vat_rate=label, days=f"{days} дн.",
                              special_conditions=text)
    assert block["payment_days"] == days
    if text.strip():
        assert block["special_conditions"] == text.strip()
    else:
        assert "special_conditions" not in block


@given(total=st.integers(min_value=100, max_value=10**7).map(lambda k: k / 100),
       percent=st.integers(min_value=1, max_value=100))
def test_build_block_prepayment(total, percent):
    """Предоплата в блоке — та же пара (сумма, процент), что в prepayment_values."""
    block = build_price_block(total=total, vat_rate="22%", prepayment_percent=percent)
    expected = prepayment_values(round(total, 2), None, percent)
    assert (block["prepayment_amount"], block["prepayment_percent"]) == expected


@given(total=st.integers(min_value=100, max_value=10**7).map(lambda k: k / 100),
       label=st.sampled_from(VAT_RATES))
def test_build_block_no_prepayment_without_inputs(total, label):
    """Без суммы/процента предоплаты ключей предоплаты нет."""
    block = build_price_block(total=total, vat_rate=label)
    assert "prepayment_amount" not in block
    assert "prepayment_percent" not in block


@given(label=st.sampled_from(VAT_RATES))
def test_build_block_no_amount_zero_total(label):
    """Ноль без zero_is_value — «нет данных», с ним — суммы 0.00."""
    block = build_price_block(total=0, vat_rate=label)
    assert "price_with_vat" not in block
    assert "vat_amount" not in block
    assert block["vat_rate"] == label
    form = build_price_block(total=0, vat_rate=label, zero_is_value=True)
    assert form["price_with_vat"] == 0.0
    assert form["price_without_vat"] == 0.0
    assert form["vat_amount"] == 0.0


@given(label=st.sampled_from(VAT_RATES))
def test_build_block_single_sum_zero_total(label):
    """single_sum при нулевом итоге: без zero_is_value сумм нет."""
    block = build_price_block(total=0, vat_rate=label, single_sum=True)
    assert block["vat_rate"] == "0%" and block["vat_rate_num"] == 0.0
    assert "price_with_vat" not in block
    form = build_price_block(total=0, vat_rate=label, single_sum=True,
                             zero_is_value=True)
    assert form["price_with_vat"] == 0.0 and form["vat_amount"] == 0.0


@given(
    v=st.sampled_from(["nan", "inf", "-inf", float("nan"), float("inf"), None, "мусор"]),
    label=st.sampled_from(VAT_RATES),
)
def test_build_block_nonfinite_total(v, label):
    """Нефинитный итог — «нет данных»: суммы не выдумываются."""
    block = build_price_block(total=v, vat_rate=label)
    assert "price_with_vat" not in block and "vat_amount" not in block
    assert block["vat_rate"] == label


@given(total=st.integers(min_value=100, max_value=10**7).map(lambda k: k / 100),
       num=st.integers(min_value=0, max_value=100))
def test_build_block_invalid_string_number_fallback(total, num):
    """Невалидная строка («20%») уступает числу."""
    block = build_price_block(total=total, vat_rate="20%", vat_rate_num=num)
    assert block["vat_rate"] == f"{num}%"
    assert block["vat_rate_num"] == float(num)


@given(base=st.integers(min_value=100, max_value=10**7).map(lambda k: k / 100),
       label=st.sampled_from(VAT_RATES))
def test_build_block_zero_total_falls_back_to_base(base, label):
    """total=0 без zero_is_value — итог восстанавливается из старой базы."""
    block = build_price_block(total=0, base=base, vat_rate=label)
    expected = build_price_block(base=base, vat_rate=label)
    assert block["price_with_vat"] == expected["price_with_vat"]
    assert block["price_without_vat"] == expected["price_without_vat"]


@given(
    total=st.floats(min_value=0.01, max_value=10**9, allow_nan=False,
                    allow_infinity=False, width=64),
    label=st.sampled_from(VAT_RATES),
)
def test_build_block_rounding_and_identity(total, label):
    """Любой конечный итог: суммы до копеек, база + налог = итог."""
    block = build_price_block(total=total, vat_rate=label)
    expected_total = round(total, 2)
    assert block["price_with_vat"] == expected_total
    assert round(block["price_without_vat"] + block["vat_amount"], 2) == expected_total
    for key in ("price_with_vat", "price_without_vat", "vat_amount"):
        assert round(block[key], 2) == block[key]
