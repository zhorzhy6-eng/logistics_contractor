# -*- coding: utf-8 -*-
"""
Property-проверки разбора и форматирования дат (core/utils/dates.py).

S4.1 «Property-based»: инварианты вместо примеров. Hypothesis строит даты,
время и текст; проверяются семь форматов, round-trip, обрезка времени,
единые форматтеры и устойчивость к мусору. ПДн нет.
"""
from __future__ import annotations

from datetime import date, datetime, time

from hypothesis import given, strategies as st

from core.utils import dates as D

DATES = st.dates(min_value=date(1900, 1, 1), max_value=date(2100, 12, 31))
TIMES = st.times(min_value=time(0, 0), max_value=time(23, 59, 59))
DATETIMES = st.datetimes(
    min_value=datetime(1900, 1, 1), max_value=datetime(2100, 12, 31)
)
CYR = "абвгдежзиклмнопрстуфхцчшщыьэюя"


@given(d=DATES)
def test_all_formats_roundtrip(d):
    """Все семь поддерживаемых форматов дают одну и ту же дату."""
    expected = datetime(d.year, d.month, d.day)
    for fmt in D.DATE_FORMATS:
        text = d.strftime(fmt)
        assert D.parse_date(text, warn=False) == expected, (fmt, text)


@given(d=DATES)
def test_dates_formatters(d):
    """to_iso / to_display / to_day_month / day_of_month / month_name — от d."""
    assert D.to_iso(d) == d.isoformat()
    assert D.to_display(d) == d.strftime("%d.%m.%Y")
    assert D.to_day_month(d) == d.strftime("%d.%m")
    assert D.day_of_month(d) == f"{d.day:02d}"
    assert D.month_name(d) == D._MONTHS_GENITIVE[d.month - 1]


@given(d=DATES)
def test_unpadded_day_month(d):
    """«5.1.2023» без ведущих нулей — та же дата."""
    text = f"{d.day}.{d.month}.{d.year}"
    assert D.parse_date(text, warn=False) == datetime(d.year, d.month, d.day)


@given(d=DATES, t=TIMES)
def test_time_suffixes(d, t):
    """Время после T или пробела отбрасывается."""
    expected = datetime(d.year, d.month, d.day)
    iso = d.isoformat()
    assert D.parse_date(f"{iso}T{t.strftime('%H:%M:%S')}", warn=False) == expected
    assert D.parse_date(f"{iso} {t.strftime('%H:%M:%S')}", warn=False) == expected


@given(d=DATES, fmt=st.sampled_from(D.DATE_FORMATS))
def test_quotes_and_whitespace(d, fmt):
    """Кавычки и пробелы по краям не мешают разбору любого формата."""
    text = d.strftime(fmt)
    assert D.parse_date(f'  "{text}"\t', warn=False) == datetime(d.year, d.month, d.day)


@given(dt=DATETIMES)
def test_datetime_roundtrip(dt):
    """Объект datetime возвращается как есть (включая время)."""
    assert D.parse_date(dt) == dt
    assert D.to_iso(dt) == dt.strftime("%Y-%m-%d")


@given(d=DATES)
def test_date_object(d):
    """date превращается в datetime на полночь."""
    assert D.parse_date(d) == datetime(d.year, d.month, d.day)


@given(
    v=st.sampled_from(sorted(D._EMPTY_VALUES)),
    mod=st.sampled_from([str.lower, str.upper, str.title]),
)
def test_empty_markers(v, mod):
    """Пустые sentinel-значения («null», «none», «nan» …) — это None."""
    assert D.parse_date(f"  {mod(v)}  ", warn=False) is None


@given(text=st.text(alphabet=CYR + " ", min_size=1, max_size=30))
def test_cyrillic_junk(text):
    """Текст без даты — None, форматтеры отдают default."""
    assert D.parse_date(text, warn=False) is None
    assert D.to_iso(text, "—") == "—"
    assert D.to_display(text, "—") == "—"
    assert D.to_day_month(text, "—") == "—"
    assert D.day_of_month(text, "—") == "—"
    assert D.month_name(text, "—") == "—"


@given(text=st.from_regex(r"[0-9]{1,4}[./\- ][0-9]{1,2}[./\- ][0-9]{2,4}", fullmatch=True))
def test_formatter_consistency(text):
    """Форматтеры согласованы с parse_date на датоподобном тексте."""
    dt = D.parse_date(text, warn=False)
    if dt is None:
        assert D.to_iso(text, "D") == "D"
        assert D.to_display(text, "D") == "D"
    else:
        assert dt.time() == time(0, 0)
        assert D.to_iso(text) == dt.strftime("%Y-%m-%d")
        assert D.to_display(text) == dt.strftime("%d.%m.%Y")


@given(
    year=st.integers(min_value=1900, max_value=2100),
    month=st.integers(min_value=13, max_value=24),
    day=st.integers(min_value=1, max_value=28),
)
def test_invalid_months(year, month, day):
    """Несуществующий месяц — не дата."""
    assert D.parse_date(f"{day:02d}.{month:02d}.{year}", warn=False) is None


@given(d=DATES, fmt=st.sampled_from(D.DATE_FORMATS))
def test_to_iso_idempotent(d, fmt):
    """Повторный to_iso по уже ISO-строке ничего не меняет."""
    text = d.strftime(fmt)
    iso = D.to_iso(text)
    assert D.to_iso(iso) == iso


@given(text=st.text(alphabet=" \t\n\r", min_size=0, max_size=6))
def test_whitespace_only_is_not_a_date(text):
    """Пробельный текст — пустое значение, а не дата."""
    assert D.parse_date(text, warn=False) is None
    assert D.to_iso(text, "—") == "—"


@given(default=st.text(max_size=10))
def test_none_and_empty_use_default(default):
    """None и пустая строка дают default во всех форматтерах."""
    for value in (None, ""):
        assert D.to_iso(value, default) == default
        assert D.to_display(value, default) == default
        assert D.to_day_month(value, default) == default
        assert D.day_of_month(value, default) == default
        assert D.month_name(value, default) == default


@given(d=DATES)
def test_to_display_roundtrip(d):
    """to_display / to_iso — обратимы через parse_date."""
    expected = datetime(d.year, d.month, d.day)
    assert D.parse_date(D.to_display(d), warn=False) == expected
    assert D.parse_date(D.to_iso(d), warn=False) == expected


@given(year=st.integers(min_value=1900, max_value=2100), month=st.integers(min_value=1, max_value=12))
def test_month_name_all_months(year, month):
    """Название месяца в родительном падеже — из _MONTHS_GENITIVE."""
    assert D.month_name(date(year, month, 15)) == D._MONTHS_GENITIVE[month - 1]


@given(d=DATES)
def test_day_of_month_is_zero_padded(d):
    """День месяца — ровно две цифры с ведущим нулём."""
    value = D.day_of_month(d)
    assert len(value) == 2 and int(value) == d.day
    assert value.startswith("0") == (d.day < 10)


@given(dt=DATETIMES)
def test_date_formatters_accept_datetime(dt):
    """Форматтеры работают с datetime (время отбрасывается)."""
    assert D.to_iso(dt) == dt.date().isoformat()
    assert D.to_display(dt) == dt.strftime("%d.%m.%Y")
    assert D.to_day_month(dt) == dt.strftime("%d.%m")
    assert D.day_of_month(dt) == f"{dt.day:02d}"
    assert D.month_name(dt) == D._MONTHS_GENITIVE[dt.month - 1]


@given(d=DATES, sep=st.sampled_from(["-", ".", "/", " "]))
def test_separator_variants(d, sep):
    """Четыре разделителя ДД<sep>ММ<sep>ГГГГ дают одну дату."""
    text = f"{d.day:02d}{sep}{d.month:02d}{sep}{d.year}"
    assert D.parse_date(text, warn=False) == datetime(d.year, d.month, d.day)


@given(d=DATES)
def test_invalid_day(d):
    """День 32+ в том же месяце — не дата."""
    assert D.parse_date(f"{d.day + 31:02d}.{d.month:02d}.{d.year}", warn=False) is None
