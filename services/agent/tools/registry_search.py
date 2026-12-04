#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Инструменты Максимилиана: поиск и чтение справочников (водители,
перевозчики, заказчики, машины, договоры, сроки).

Перенесено из services/agent/tools/registry.py (шаг «разбиение огромных
файлов», 04.12.2026). Прежние имена ре-экспортируются из registry.py,
поэтому импорты агента и тестов не менялись.
"""

import logging
import re
from typing import Any, Dict, List

from core.agent.words import NON_NAME_WORDS

from services.agent.tools.registry import (
    MAX_SEARCH_RESULTS,
    _error,
    _ok,
    _short,
)

logger = logging.getLogger("core.agent.tools")


def _search_driver(query: str = "", limit: int = MAX_SEARCH_RESULTS, **_) -> Dict[str, Any]:
    """
    Ищет водителей по ФИО, телефону или паспорту.

    Пустой запрос — не ошибка ввода, а вопрос «сколько их всего»: модель
    часто зовёт поиск с пустой строкой на «сколько водителей в базе».
    Поэтому в ответе есть количество записей, а не только текст ошибки.
    """
    term = _clean_term(query).strip()
    if not term:
        return _empty_term_error(
            query,
            "пустой запрос: укажите ФИО, телефон или паспорт водителя",
        )
    if not str(query or "").strip():
        #: Пустая строка — не ошибка ввода, а вопрос «сколько их всего»:
        #: модель часто зовёт поиск с пустой строкой на «сколько водителей
        #: в базе». Поэтому в ответе есть количество записей.
        return _error(
            "пустой запрос: укажите ФИО, телефон или паспорт водителя",
            total=_count_drivers(),
            hint="для количества записей вызови count_records "
                 "с entity_type='driver'",
        )

    noise = looks_like_command_or_noise(term)
    if noise:
        return _error(noise, looks_like_command=True)

    found = _driver_rows(term, limit)
    return _ok(found, count=len(found), query=term)


def _driver_rows(term: str, limit: int) -> List[Dict[str, Any]]:
    """Краткие карточки водителей по запросу (общие для поиска и «найти всё»)."""
    from db.crud.drivers import search_drivers

    rows = search_drivers(term, limit=max(1, int(limit)), with_carrier_name=True)
    return [{
        "id": row.get("id"),
        "full_name": _short(row.get("full_name")),
        "phone": _short(row.get("phone")),
        "birth_date": _short(row.get("birth_date")),
        "carrier": _short(row.get("carrier_name")),
        "license": _short(
            f"{row.get('license_series') or ''} {row.get('license_number') or ''}".strip()
        ),
    } for row in rows]


def _count_drivers() -> int:
    """Сколько всего водителей в справочнике (для подсказки при пустом запросе)."""
    from db.crud.drivers import get_all_drivers

    try:
        return len(get_all_drivers())
    except Exception:  # noqa: BLE001 — подсказка не должна ронять инструмент
        return 0


def _search_carrier(query: str = "", limit: int = MAX_SEARCH_RESULTS, **_) -> Dict[str, Any]:
    """Ищет перевозчиков по названию, ИНН или ОГРН."""
    term = _clean_term(query)
    if not term:
        return _empty_term_error(
            query, "пустой запрос: укажите название, ИНН или ОГРН перевозчика"
        )

    noise = looks_like_command_or_noise(term)
    if noise:
        return _error(noise, looks_like_command=True)

    found = _carrier_rows(term, limit)
    return _ok(found, count=len(found), query=term)


def _carrier_rows(term: str, limit: int) -> List[Dict[str, Any]]:
    """Краткие карточки перевозчиков по запросу."""
    from db.crud.organizations import search_organizations

    rows = search_organizations(term, is_carrier=True, limit=max(1, int(limit)))
    return [{
        "id": row.get("id"),
        "name": _short(row.get("full_name") or row.get("short_name")),
        "inn": _short(row.get("inn")),
        "ogrn": _short(row.get("ogrn")),
        "phone": _short(row.get("phone")),
    } for row in rows]


def _customer_rows(term: str, limit: int) -> List[Dict[str, Any]]:
    """Краткие карточки заказчиков по запросу."""
    from db.crud.organizations import search_organizations

    rows = search_organizations(term, is_carrier=False, limit=max(1, int(limit)))
    return [{
        "id": row.get("id"),
        "name": _short(row.get("full_name") or row.get("short_name")),
        "inn": _short(row.get("inn")),
        "ogrn": _short(row.get("ogrn")),
        "director": _short(row.get("director_name")),
    } for row in rows]


def _search_customer(query: str = "", limit: int = MAX_SEARCH_RESULTS, **_) -> Dict[str, Any]:
    """Ищет заказчиков по названию, ИНН или ФИО руководителя."""
    term = _clean_term(query)
    if not term:
        return _empty_term_error(
            query, "пустой запрос: укажите название, ИНН или руководителя "
                   "заказчика"
        )

    noise = looks_like_command_or_noise(term)
    if noise:
        return _error(noise, looks_like_command=True)

    found = _customer_rows(term, limit)
    return _ok(found, count=len(found), query=term)


#: Сколько записей на каждый вид отдаёт поиск «сразу везде».
ALL_SEARCH_PER_KIND = 5

#: Слова, которые НЕ являются ни именем, ни названием: команды, вопросы,
#: вежливость и ругательства. Список живёт в core/agent/words.py и тот же
#: текст подставляется в промпт — иначе модель и код разошлись бы.
#:
#: Запрет стоит в КОДЕ, а не только в промпте: модель — не единственный
#: вызывающий, и правило должно работать всегда.
_NON_NAME_QUERIES = NON_NAME_WORDS

#: Минимальная длина слова, которое считается названием или фамилией.
#: Короче — это предлог, союз или инициал, а не имя: «и», «в», «на», «от».
_NAME_MIN_LENGTH = 4

#: Сколько подряд идущих БУКВ должно быть в слове, чтобы считать его
#: названием. Отсекает «и», «ну», «ок» (они не названия) и пропускает
#: «12345»: это может быть ИНН или номер договора, и такой запрос
#: разбирает промпт («похоже на ИНН — что искать?»), а не запрет.
_NAME_MIN_LETTERS_RE = re.compile(r"[^\W\d_]{3,}", re.UNICODE)


def _query_words(term: str) -> List[str]:
    """Слова запроса без пунктуации, в нижнем регистре."""
    words = [word.strip(".,!?;:()\"'«»—-").casefold() for word in str(term or "").split()]
    return [word for word in words if word]


def _clean_term(term: str) -> str:
    """
    Убирает из запроса слова-команды: «Заполни Ромашку» → «Ромашка».

    Модель часто передаёт в поиск фразу оператора целиком, и поиск ищет
    подстроку «заполни ромашку» — не находит ничего. Разбор фразы живёт в
    core/agent/words.py::search_terms (там же правило «что считать
    названием»), здесь только выбор первого варианта. Пустая строка — если
    от запроса остались одни служебные слова: тогда искать нечего.
    """
    from core.agent.words import search_terms

    variants = search_terms(term)
    return variants[0] if variants else ""


def _empty_term_error(term: str, message: str) -> Dict[str, Any]:
    """
    Ошибка «искать нечего»: различает пустой запрос и одни служебные слова.

    Различие важно для модели: на пустой запрос она должна спросить, кого
    искать, а на «Отмени» — понять, что это команда, а не имя, и НЕ искать
    служебное слово в базе (проблема #12: модель искала «Заполни»).
    """
    noise = looks_like_command_or_noise(term)
    if noise:
        return _error(noise, looks_like_command=True)
    return _error(message)


def looks_like_command_or_noise(term: str) -> str:
    """
    Похож ли запрос на команду, вопрос или ругательство, а не на название.

    Правило простое: если в запросе есть ХОТЬ ОДНО слово, похожее на имя
    или название (достаточно длинное и не служебное) — искать можно.
    Запрет срабатывает, только когда ВСЕ слова служебные: «Заполни»,
    «Найди», «блядь, заебал», «Сможешь заполнить договор?».

    Так «Ромашка, покажи» остаётся запросом (в нём есть название), а
    «Отмени» — нет (кроме команды в нём ничего нет).

    :return: короткое пояснение для модели или пустая строка, если запрос
        похож на имя или название и его можно искать.
    """
    words = _query_words(term)
    if not words:
        return ""

    blocked = [word for word in words if word in _NON_NAME_QUERIES]
    if not blocked:
        return ""

    # Есть ли в запросе настоящее название? Тогда служебное слово — просто
    # обрамление («Ромашка, покажи»), и искать нужно.
    meaningful = [
        word for word in words
        if len(word) >= _NAME_MIN_LENGTH
        and word not in _NON_NAME_QUERIES
        and _NAME_MIN_LETTERS_RE.search(word)
    ]
    if meaningful:
        return ""

    return (
        f"«{' '.join(blocked)}» — это команда или вопрос, а не имя и не "
        f"название. Такое в базе не ищут: спроси оператора, кого или что "
        f"нужно найти."
    )


def _search_anything(query: str = "", limit: int = ALL_SEARCH_PER_KIND, **_) -> Dict[str, Any]:
    """
    Ищет запись СРАЗУ ВО ВСЕХ справочниках: водители, перевозчики,
    заказчики, транспорт, договоры.

    Зачем отдельный инструмент (Часть 0, E). Живой диалог показал главную
    трудность: по одному слову («Фасстранс», «королёв») модель не знает,
    КТО это, и вместо поиска начинает уточнять. Правильный вопрос тут не
    «что уточнить», а «где искать» — и ответ на него даёт программа, а не
    модель: этот инструмент сам обходит все справочники и возвращает то,
    что нашлось, с указанием вида записи.

    Модели остаётся выбрать запись из готового списка — это она делает
    хорошо. Поэтому «найди X» без уточнений нужно начинать отсюда.
    """
    term = _clean_term(query)
    if not term:
        return _empty_term_error(
            query, "пустой запрос: укажите что искать (название, ФИО, номер)"
        )

    # Служебное слово вместо названия (команда, вопрос, ругательство) —
    # это не поиск, а ошибка вызова. Возврат понятного текста учит модель
    # правильному поведению лучше, чем «не нашёл Заполни».
    noise = looks_like_command_or_noise(term)
    if noise:
        logger.info("Поиск отклонён: запрос похож на команду (длина=%s)", len(term))
        return _error(noise, looks_like_command=True)

    per_kind = max(1, int(limit))
    sections: Dict[str, List[Dict[str, Any]]] = {}

    # Порядок обхода — от самых частых записей к редким. Исключение
    # внутри каждого вида не роняет поиск: остальные всё равно нужны.
    lookups = (
        ("carrier", lambda: _carrier_rows(term, per_kind)),
        ("customer", lambda: _customer_rows(term, per_kind)),
        ("driver", lambda: _driver_rows(term, per_kind)),
        ("vehicle", lambda: _search_vehicle(query=term, limit=per_kind).get("data") or []),
        ("contract", lambda: _search_contract(query=term, limit=per_kind).get("data") or []),
    )
    for kind, lookup in lookups:
        try:
            rows = lookup()
        except Exception as e:  # noqa: BLE001 — один вид не должен ломать поиск
            logger.warning("Поиск «%s» по виду %s не удался: %s", term, kind, e)
            continue
        if rows:
            sections[kind] = rows

    if not sections:
        return _ok({}, count=0, query=term,
                   message="ничего не найдено ни в одном справочнике")

    total = sum(len(rows) for rows in sections.values())
    return _ok(
        sections,
        count=total,
        query=term,
        found_in=sorted(sections),
        message=f"найдено записей: {total} — по видам: "
                + ", ".join(f"{kind}={len(rows)}" for kind, rows in sorted(sections.items())),
    )


def _search_vehicle(query: str = "", limit: int = MAX_SEARCH_RESULTS, **_) -> Dict[str, Any]:
    """
    Ищет транспорт по VIN, госномеру или марке.

    Два источника: ``vehicles`` (машины договоров) и ``driver_vehicles``
    (тягач и прицеп водителя). Ищем в обоих — иначе «найди машину по
    номеру» не нашло бы тягач, который в договор ещё не попадал.
    """
    import sqlite3

    from db.connection import get_connection

    term = _clean_term(query)
    if not term:
        return _empty_term_error(
            query, "пустой запрос: укажите VIN, госномер или марку ТС"
        )

    noise = looks_like_command_or_noise(term)
    if noise:
        return _error(noise, looks_like_command=True)

    like = f"%{term}%"
    found: List[Dict[str, Any]] = []

    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, carrier_id, contract_id, vin, brand_model, plate_number, "
            "year, color, vehicle_type FROM vehicles "
            "WHERE COALESCE(vin, '') LIKE ? OR COALESCE(plate_number, '') LIKE ? "
            "   OR COALESCE(brand_model, '') LIKE ? "
            "ORDER BY id DESC LIMIT ?",
            (like, like, like, max(1, int(limit))),
        )
        for row in cursor.fetchall():
            found.append({
                "source": "vehicles",
                "id": row[0],
                "brand_model": _short(row[4]),
                "plate_number": _short(row[5]),
                "vin": _short(row[3]),
                "vehicle_type": _short(row[8]),
                "carrier_id": row[1],
                "contract_id": row[2],
            })

        cursor.execute(
            "SELECT dv.driver_id, d.full_name, dv.tractor_brand, dv.tractor_plate, "
            "       dv.trailer_brand, dv.trailer_plate "
            "FROM driver_vehicles dv LEFT JOIN drivers d ON d.id = dv.driver_id "
            "WHERE COALESCE(dv.tractor_plate, '') LIKE ? "
            "   OR COALESCE(dv.trailer_plate, '') LIKE ? "
            "   OR COALESCE(dv.tractor_brand, '') LIKE ? "
            "   OR COALESCE(dv.trailer_brand, '') LIKE ? "
            "LIMIT ?",
            (like, like, like, like, max(1, int(limit))),
        )
        for row in cursor.fetchall():
            found.append({
                "source": "driver_vehicles",
                "driver_id": row[0],
                "driver": _short(row[1]),
                "tractor": _short(f"{row[2] or ''} {row[3] or ''}".strip()),
                "trailer": _short(f"{row[4] or ''} {row[5] or ''}".strip()),
            })
    except sqlite3.DatabaseError as e:
        logger.warning("Поиск ТС не удался: %s", e)
        return _error(f"поиск по транспорту не удался: {e}")
    finally:
        conn.close()

    return _ok(found[:max(1, int(limit))], count=len(found), query=term)


def _search_contract(query: str = "", limit: int = MAX_SEARCH_RESULTS, **_) -> Dict[str, Any]:
    """Ищет договоры по номеру, дате, маршруту и сторонам."""
    from db import agent_queries

    term = _clean_term(query)

    # Служебное слово вместо названия (команда, вопрос, ругательство):
    # «Отмени» — это не «найти договор», а команда. Проверка идёт ДО
    # «пустого запроса»: иначе модель получила бы подсказку про номер
    # договора и искала служебное слово (проблема #12).
    noise = looks_like_command_or_noise(query)
    if noise:
        return _error(noise, looks_like_command=True)

    # Пустой запрос больше НЕ отдаёт «последние договоры» (проблема #15).
    # Десять случайных строк на непонятный запрос выглядят как выдумка:
    # оператор не понимает, почему ему показали именно эти договоры.
    if not term:
        return _error(
            "не указано, какой договор искать: назовите номер, дату, "
            "маршрут или сторону договора",
            hint="например: «договор 23092026-74» или "
                 "«договоры с Ромашкой»",
        )

    rows = agent_queries.search_contracts(term, limit=max(1, int(limit)))
    found = [{
        "id": row.get("id"),
        "number": _short(row.get("contract_number")),
        "date": _short(row.get("contract_date")),
        "start_date": _short(row.get("start_date")),
        "end_date": _short(row.get("end_date")),
        "route": _short(row.get("route")),
        "driver": _short(row.get("driver_name")),
        "carrier": _short(row.get("carrier_name")),
        "customer": _short(row.get("customer_name")),
    } for row in rows]
    return _ok(found, count=len(found), query=term)


def _list_expiring_contracts(days: int = 30, limit: int = MAX_SEARCH_RESULTS, **_) -> Dict[str, Any]:
    """Договоры, у которых срок истекает в ближайшие N дней."""
    from db import agent_queries

    try:
        horizon = int(days)
    except (TypeError, ValueError):
        return _error("параметр days должен быть числом дней (например, 30)")
    if horizon < 0:
        return _error("параметр days не может быть отрицательным")

    rows = agent_queries.get_expiring_contracts(days=horizon, limit=max(1, int(limit)))
    found = [{
        "id": row.get("id"),
        "number": _short(row.get("contract_number")),
        "end_date": _short(row.get("end_date")),
        "route": _short(row.get("route")),
        "carrier": _short(row.get("carrier_name")),
        "driver": _short(row.get("driver_name")),
    } for row in rows]
    return _ok(found, count=len(found), days=horizon)


# ─────────────────────────────────────────────────────────────
# B.2. Чтение формы (без подтверждения)
# ─────────────────────────────────────────────────────────────

