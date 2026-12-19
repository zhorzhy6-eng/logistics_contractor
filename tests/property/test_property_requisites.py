# -*- coding: utf-8 -*-
"""
Property-проверки контрольных сумм реквизитов (core/etrn/requisites.py).

S4.1 «Property-based»: ИНН (10/12), КПП, ОГРН (13) и ОГРНИП (15) строятся
из случайных цифр с независимо посчитанной контрольной цифрой; проверяются
приём, порча контрольной цифры, разделители, сообщения и устойчивость к
нецифровым символам (включая надстрочные «²»). ПДн нет — числа синтетические.
"""
from __future__ import annotations

from hypothesis import given, strategies as st

from core.etrn import requisites as R

CYR = "абвгдежзиклмнопрстуфхцчшщыьэюя"
W10 = (2, 4, 10, 3, 5, 9, 4, 6, 8)
W11 = (7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
W12 = (3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8)

DIGITISH = st.characters(whitelist_categories=("Nd", "No", "Nl")) | st.sampled_from(
    " 0123456789-абвгдеООО"
)


def _checksum(digits, weights):
    return sum(int(ch) * w for ch, w in zip(digits, weights)) % 11 % 10


def _make_inn10(prefix):
    return prefix + str(_checksum(prefix, W10))


def _make_inn12(prefix):
    first = _checksum(prefix, W11)
    second = _checksum(prefix + str(first), W12)
    return prefix + str(first) + str(second)


def _ref_inn_valid(digits):
    """Независимая проверка ИНН по тем же весам ФНС."""
    if len(digits) == 10:
        return digits == _make_inn10(digits[:9])
    if len(digits) == 12:
        return digits == _make_inn12(digits[:10])
    return False


@given(prefix=st.text(alphabet="0123456789", min_size=9, max_size=9))
def test_inn10_generated(prefix):
    """ИНН юрлица с верной контрольной цифрой принимается."""
    value = _make_inn10(prefix)
    assert R.inn_is_valid(value)
    assert R.inn_problems(value) == []
    bad = value[:-1] + str((int(value[-1]) + 1) % 10)
    assert not R.inn_is_valid(bad)


@given(prefix=st.text(alphabet="0123456789", min_size=10, max_size=10))
def test_inn12_generated(prefix):
    """ИНН ИП/физлица (12 цифр) с двумя верными контрольными цифрами принят."""
    value = _make_inn12(prefix)
    assert R.inn_is_valid(value)
    assert R.inn_problems(value) == []
    for pos in (10, 11):
        bad = value[:pos] + str((int(value[pos]) + 1) % 10) + value[pos + 1:]
        assert not R.inn_is_valid(bad)


@given(digits=st.text(alphabet="0123456789", min_size=10, max_size=10))
def test_inn10_reference(digits):
    """inn_is_valid(10 цифр) совпадает с независимой контрольной суммой."""
    assert R.inn_is_valid(digits) == _ref_inn_valid(digits)


@given(digits=st.text(alphabet="0123456789", min_size=12, max_size=12))
def test_inn12_reference(digits):
    """inn_is_valid(12 цифр) совпадает с независимой проверкой ФНС."""
    assert R.inn_is_valid(digits) == _ref_inn_valid(digits)


@given(digits=st.text(alphabet="0123456789", min_size=0, max_size=20).filter(
    lambda s: len(s) not in (10, 12)))
def test_inn_wrong_length(digits):
    """ИНН другой длины невалиден."""
    assert R.inn_is_valid(digits) is False


@given(
    prefix=st.text(alphabet="0123456789", min_size=9, max_size=9),
    sep=st.sampled_from([" ", "-", "  ", " - ", ""]),
)
def test_inn_separators(prefix, sep):
    """Пробелы и дефисы внутри ИНН не мешают."""
    value = _make_inn10(prefix)
    formatted = sep.join(value)
    assert R.inn_is_valid(formatted)
    assert R.inn_problems(formatted) == []


@given(
    prefix=st.text(alphabet="0123456789", min_size=10, max_size=10),
    sep=st.sampled_from([" ", "-", "  ", " - "]),
)
def test_inn12_separators(prefix, sep):
    """То же для 12-значного ИНН."""
    value = _make_inn12(prefix)
    formatted = sep.join(value)
    assert R.inn_is_valid(formatted)
    assert R.inn_problems(formatted) == []


@given(
    prefix=st.text(alphabet="0123456789", min_size=9, max_size=9),
    letter=st.sampled_from(["О", "O", "A", "Х"]),
)
def test_inn_letter(prefix, letter):
    """Буква внутри ИНН — «нецифровые символы»; digits_only её отбрасывает."""
    value = _make_inn10(prefix)
    bad = value[:4] + letter + value[4:]
    assert R.inn_is_valid(bad) == R.inn_is_valid(R.digits_only(bad))
    problems = R.inn_problems(bad)
    assert problems and "нецифровые" in problems[0]


@given(
    digits=st.text(alphabet="0123456789", min_size=1, max_size=9),
    label=st.sampled_from(["ИНН", "ИНН салона", "INN"]),
)
def test_inn_problems_short(digits, label):
    """Короткий ИНН получает сообщение с меткой и длиной."""
    problems = R.inn_problems(digits, label)
    assert len(problems) == 1 and problems[0].startswith(label + ":")
    assert "10 цифр" in problems[0]


@given(prefix=st.text(alphabet="0123456789", min_size=9, max_size=9))
def test_inn_problems_checksum(prefix):
    """Испорченная контрольная цифра — сообщение про контрольную сумму."""
    value = _make_inn10(prefix)
    bad = value[:-1] + str((int(value[-1]) + 1) % 10)
    problems = R.inn_problems(bad)
    assert len(problems) == 1 and "контрольная сумма" in problems[0]


@given(text=st.text(alphabet="0123456789 -", min_size=0, max_size=25))
def test_inn_problems_consistency(text):
    """Ветки inn_problems согласованы с длиной и контрольной суммой."""
    problems = R.inn_problems(text)
    value = R.digits_only(text)
    if not text.strip():
        assert problems == ["ИНН: не заполнен"]
    elif len(value) not in (10, 12):
        assert len(problems) == 1 and "10 цифр" in problems[0]
    elif R.inn_is_valid(value):
        assert problems == []
    else:
        assert len(problems) == 1 and "контрольная сумма" in problems[0]


@given(text=st.text(alphabet=CYR + "ABCabc.,/", min_size=1, max_size=20))
def test_inn_problems_non_digits(text):
    """Буквы и знаки — «нецифровые символы», а не контрольная сумма."""
    problems = R.inn_problems(text)
    assert len(problems) == 1 and "нецифровые" in problems[0]


@given(label=st.sampled_from(["ИНН", "ИНН салона"]),
       spaces=st.text(alphabet=" \t", max_size=6))
def test_inn_problems_empty_messages(label, spaces):
    """Пустой/пробельный ИНН — «не заполнен» с меткой."""
    assert R.inn_problems("", label) == [f"{label}: не заполнен"]
    assert R.inn_problems(spaces, label) == [f"{label}: не заполнен"]


@given(text=st.text(alphabet="0123456789" + CYR + " -.,", min_size=0, max_size=25))
def test_digits_only_properties(text):
    """digits_only идемпотентен и оставляет только десятичные цифры."""
    value = R.digits_only(text)
    assert R.digits_only(value) == value
    assert all(ch.isdecimal() for ch in value)
    assert value == "".join(ch for ch in text if ch.isdecimal())
    assert R.digits_only(" " + text + " x") == value


@given(text=st.text(alphabet=DIGITISH, min_size=0, max_size=16))
def test_digits_only_keeps_only_decimal_digits(text):
    """Надстрочные «²» и прочие No/Nl не попадают в digits_only."""
    value = R.digits_only(text)
    assert all(ch.isdecimal() for ch in value)
    assert value == "".join(ch for ch in text if ch.isdecimal())
    assert int(value or "0") >= 0


@given(text=st.text(alphabet=DIGITISH, min_size=0, max_size=16))
def test_validators_survive_unicode_digits(text):
    """Любой текст (включая «²», арабские цифры) — bool/список, не ValueError."""
    assert isinstance(R.inn_is_valid(text), bool)
    assert isinstance(R.kpp_is_valid(text), bool)
    assert isinstance(R.ogrn_is_valid(text), bool)
    assert isinstance(R.inn_problems(text), list)
    assert isinstance(R.ogrn_problems(text), list)


@given(char=st.sampled_from(["²", "³", "¹", "⁴", "⁰"]),
       count=st.integers(min_value=9, max_value=15))
def test_superscript_digits_are_not_valid_anywhere(char, count):
    """Строка из надстрочных цифр не ИНН/КПП/ОГРН и не роняет валидаторы."""
    text = char * count
    assert R.digits_only(text) == ""
    assert R.inn_is_valid(text) is False
    assert R.kpp_is_valid(text) is False
    assert R.ogrn_is_valid(text) is False
    assert R.inn_problems(text) and R.ogrn_problems(text)


@given(digits=st.text(alphabet="0123456789", min_size=9, max_size=9))
def test_kpp_reference(digits):
    """КПП валиден ⇔ 9 цифр и код причины не «00»."""
    expected = digits[4:6] != "00"
    assert R.kpp_is_valid(digits) == expected


@given(
    first=st.text(alphabet="0123456789", min_size=4, max_size=4),
    reason=st.integers(min_value=1, max_value=99).map(lambda n: f"{n:02d}"),
    last=st.text(alphabet="0123456789", min_size=3, max_size=3),
)
def test_kpp_generated(first, reason, last):
    """Сгенерированный КПП валиден; код причины «00» — невалиден."""
    value = first + reason + last
    assert R.kpp_is_valid(value)
    assert not R.kpp_is_valid(first + "00" + last)


@given(
    first=st.text(alphabet="0123456789", min_size=4, max_size=4),
    reason=st.integers(min_value=1, max_value=99).map(lambda n: f"{n:02d}"),
    last=st.text(alphabet="0123456789", min_size=3, max_size=3),
    sep=st.sampled_from([" ", "-", "  "]),
)
def test_kpp_separators(first, reason, last, sep):
    """Разделители внутри КПП не ломают проверку."""
    assert R.kpp_is_valid(sep.join(first + reason + last))


@given(digits=st.text(alphabet="0123456789", min_size=0, max_size=20).filter(
    lambda s: len(s) != 9))
def test_kpp_wrong_length(digits):
    """КПП другой длины невалиден."""
    assert R.kpp_is_valid(digits) is False


@given(prefix=st.text(alphabet="0123456789", min_size=12, max_size=12))
def test_ogrn13_generated(prefix):
    """ОГРН (13 цифр) с верной контрольной цифрой принят."""
    check = (int(prefix) % 11) % 10
    value = prefix + str(check)
    assert R.ogrn_is_valid(value)
    assert R.ogrn_problems(value) == []
    assert not R.ogrn_is_valid(prefix + str((check + 1) % 10))


@given(prefix=st.text(alphabet="0123456789", min_size=14, max_size=14))
def test_ogrn15_generated(prefix):
    """ОГРНИП (15 цифр) с верной контрольной цифрой принят."""
    check = (int(prefix) % 13) % 10
    value = prefix + str(check)
    assert R.ogrn_is_valid(value)
    assert R.ogrn_problems(value) == []
    assert not R.ogrn_is_valid(prefix + str((check + 1) % 10))


@given(digits=st.text(alphabet="0123456789", min_size=13, max_size=13))
def test_ogrn13_reference(digits):
    """ogrn_is_valid(13 цифр) совпадает с независимой формулой."""
    expected = (int(digits[:12]) % 11) % 10 == int(digits[12])
    assert R.ogrn_is_valid(digits) == expected


@given(digits=st.text(alphabet="0123456789", min_size=15, max_size=15))
def test_ogrn15_reference(digits):
    """ogrn_is_valid(15 цифр) совпадает с независимой формулой."""
    expected = (int(digits[:14]) % 13) % 10 == int(digits[14])
    assert R.ogrn_is_valid(digits) == expected


@given(digits=st.text(alphabet="0123456789", min_size=0, max_size=20).filter(
    lambda s: len(s) not in (13, 15)))
def test_ogrn_wrong_length(digits):
    """ОГРН другой длины невалиден."""
    assert R.ogrn_is_valid(digits) is False


@given(
    digits=st.text(alphabet="0123456789", min_size=1, max_size=9),
    label=st.sampled_from(["ОГРН", "ОГРНИП", "OGRN"]),
)
def test_ogrn_problems_short(digits, label):
    """Короткий ОГРН получает сообщение с меткой и длиной."""
    problems = R.ogrn_problems(digits, label)
    assert len(problems) == 1 and problems[0].startswith(label + ":")
    assert "13 цифр" in problems[0]


@given(digits=st.text(alphabet="0123456789", min_size=1, max_size=20))
def test_ogrn_problems_consistency(digits):
    """Ветки ogrn_problems согласованы с длиной и контрольной цифрой."""
    problems = R.ogrn_problems(digits)
    value = R.digits_only(digits)
    if len(value) not in (13, 15):
        assert len(problems) == 1 and "13 цифр" in problems[0]
    elif R.ogrn_is_valid(value):
        assert problems == []
    else:
        assert len(problems) == 1 and "контрольная цифра" in problems[0]


@given(label=st.sampled_from(["ОГРН", "ОГРНИП"]),
       spaces=st.text(alphabet=" \t", max_size=6))
def test_ogrn_problems_empty_messages(label, spaces):
    """Пустой/пробельный ОГРН — «не заполнен» с меткой."""
    assert R.ogrn_problems("", label) == [f"{label}: не заполнен"]
    assert R.ogrn_problems(spaces, label) == [f"{label}: не заполнен"]


@given(
    prefix=st.text(alphabet="0123456789", min_size=12, max_size=12),
    sep=st.sampled_from([" ", "-", "  ", " - "]),
)
def test_ogrn_separators(prefix, sep):
    """Разделители внутри ОГРН не ломают проверку."""
    check = (int(prefix) % 11) % 10
    formatted = sep.join(prefix + str(check))
    assert R.ogrn_is_valid(formatted)
    assert R.ogrn_problems(formatted) == []


@given(text=st.text(alphabet="0123456789" + CYR + " -.,", min_size=0, max_size=30))
def test_validators_match_digits_only(text):
    """ИНН/ОГРН зависят только от digits_only (буквы и знаки отбрасываются)."""
    digits = R.digits_only(text)
    assert R.inn_is_valid(text) == R.inn_is_valid(digits)
    assert R.ogrn_is_valid(text) == R.ogrn_is_valid(digits)
    assert R.ogrn_problems(text) == R.ogrn_problems(digits)
    assert isinstance(R.inn_problems(text), list)
    assert isinstance(R.kpp_is_valid(text), bool)
