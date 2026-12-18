#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SQL-идентификаторы: quote_ident() пропускает только имена из белого списка.

Проверяются допустимые таблицы, колонки, индексы и квалифицированные имена,
а также явный отказ для пустых/нестроковых/неизвестных имён, другого
регистра и типовых попыток SQL-инъекции.
"""

import pytest

from db.schema import (
    SQL_ALIASES,
    SQL_COLUMNS,
    SQL_INDEXES,
    SQL_TABLES,
    quote_ident,
)


@pytest.mark.parametrize(
    "name, expected",
    [
        ("address_book", '"address_book"'),
        ("drivers", '"drivers"'),
        ("fts_addresses", '"fts_addresses"'),
        ("knowledge_chunks", '"knowledge_chunks"'),
        ("full_name", '"full_name"'),
        ("is_deleted", '"is_deleted"'),
        ("key", '"key"'),
        ("idx_contracts_driver", '"idx_contracts_driver"'),
        ("c.id", '"c"."id"'),
        ("d.full_name", '"d"."full_name"'),
        ("dc.ended_at", '"dc"."ended_at"'),
    ],
)
def test_quote_ident_quotes_whitelisted_names(name, expected):
    assert quote_ident(name) == expected


@pytest.mark.parametrize(
    "name",
    ["", " ", " address_book", "address_book ", "address_book\n"],
)
def test_quote_ident_rejects_empty_and_whitespace_names(name):
    with pytest.raises(ValueError, match="Недопустимый SQL-идентификатор"):
        quote_ident(name)


@pytest.mark.parametrize("name", [None, 1, b"drivers", ["drivers"], object()])
def test_quote_ident_rejects_non_string_names(name):
    with pytest.raises(ValueError, match="Недопустимый SQL-идентификатор"):
        quote_ident(name)


@pytest.mark.parametrize(
    "name",
    [
        "unknown_table",
        "password",
        "select",
        "sqlite_master",
        "sqlite_sequence",
        "idx_unknown",
        "x",
    ],
)
def test_quote_ident_rejects_unknown_names(name):
    with pytest.raises(ValueError, match="Недопустимый SQL-идентификатор"):
        quote_ident(name)


@pytest.mark.parametrize(
    "name",
    ["DRIVERS", "Drivers", "FULL_NAME", "Full_Name", "IDX_CONTRACTS_DRIVER"],
)
def test_quote_ident_is_case_sensitive(name):
    with pytest.raises(ValueError, match="Недопустимый SQL-идентификатор"):
        quote_ident(name)


@pytest.mark.parametrize(
    "name",
    [
        "drivers; DROP TABLE contracts",
        'drivers"',
        '"drivers"',
        "drivers'",
        "drivers -- comment",
        "drivers/* comment */",
        "drivers OR 1=1",
        "drivers\n--",
        "full_name = 'x'",
        "drivers\x00",
    ],
)
def test_quote_ident_rejects_injection_attempts(name):
    with pytest.raises(ValueError) as exc_info:
        quote_ident(name)
    message = str(exc_info.value)
    assert "Недопустимый SQL-идентификатор" in message
    assert "\x00" not in message


@pytest.mark.parametrize(
    "name",
    [
        "d.unknown_column",
        "x.full_name",
        "d.full_name.extra",
        ".full_name",
        "d.",
        "d..full_name",
        "d.full_name; DROP TABLE drivers",
        "d. full_name",
        "d .full_name",
        'd."full_name"',
    ],
)
def test_quote_ident_rejects_bad_qualified_names(name):
    with pytest.raises(ValueError, match="Недопустимый SQL-идентификатор"):
        quote_ident(name)


def test_quote_ident_accepts_all_whitelisted_identifiers():
    for name in SQL_TABLES | SQL_COLUMNS | SQL_INDEXES | SQL_ALIASES:
        quoted = quote_ident(name)
        assert quoted == f'"{name}"'


def test_quote_ident_whitelist_is_explicit_and_nonempty():
    assert isinstance(SQL_TABLES, frozenset) and "drivers" in SQL_TABLES
    assert isinstance(SQL_COLUMNS, frozenset) and "full_name" in SQL_COLUMNS
    assert isinstance(SQL_INDEXES, frozenset) and "idx_contracts_driver" in SQL_INDEXES
    assert isinstance(SQL_ALIASES, frozenset) and "d" in SQL_ALIASES
