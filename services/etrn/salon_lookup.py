#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Поиск салона (грузополучателя) в справочнике DaData.

Зачем
-----
Грузополучатель в титуле — юридическое лицо салона, и у него обязателен
ИНН. В справочнике адресов салон заполнен у части точек, а там, где есть
только название, ИНН приходится искать вручную. DaData отдаёт ЕГРЮЛ,
поэтому номер можно найти по названию, которое оператор и так видит.

Телефона в DaData нет
---------------------
Поле есть в ответе, но значение пустое: телефоны организаций DaData
закрыла (проверено 06.12.2026 на реальных салонах). Телефон вводится
вручную и сохраняется в справочник — это осознанная граница, а не
недоделка.

Как выбирается организация
--------------------------
Подсказки DaData идут по близости, но «Авто-5» и «АвтоТрейд» — разные
салоны. Поэтому:
  * название нормализуется (кавычки, ООО/ИП, лишние пробелы) и
    сравнивается с кандидатом;
  * при известном городе кандидат с другим городом отсекается;
  * ликвидированные не берутся (status ACTIVE).
Если уверенного совпадения нет — возвращается None: подставить чужой
ИНН хуже, чем оставить поле пустым.
"""

import logging
import re
from typing import Any, Dict, List, Optional

logger = logging.getLogger("services.etrn.salon_lookup")

#: Юридические формы, которые не различают организации: «ООО Ромашка» и
#: «Ромашка» — одна и та же салонная запись.
_LEGAL_FORMS = (
    "общество с ограниченной ответственностью",
    "общество с дополнительной ответственностью",
    "акционерное общество",
    "публичное акционерное общество",
    "непубличное акционерное общество",
    "закрытое акционерное общество",
    "открытое акционерное общество",
    "индивидуальный предприниматель",
    "ооо", "оао", "зао", "пао", "нао", "ао", "ип",
)


#: Латинские буквы, неотличимые от русских: в справочнике встречается
#: «Aвтоцентр» с латинской «A», и без замены название не совпадёт.
_HOMOGLYPHS = str.maketrans({
    "a": "а", "b": "в", "c": "с", "e": "е", "h": "н", "k": "к",
    "m": "м", "o": "о", "p": "р", "t": "т", "x": "х", "y": "у",
})


def normalize_company_name(value: Any) -> str:
    """
    Название без юридической формы, кавычек и лишних символов.

    «ООО "Авто-5"» → «авто5»; «ИП Иванов» → «иванов». Латинские буквы,
    похожие на русские, заменяются: «Aвтоцентр» и «Автоцентр» — одно имя.
    """
    text = str(value or "").casefold()
    text = text.replace("ё", "е").translate(_HOMOGLYPHS)
    for form in _LEGAL_FORMS:
        text = text.replace(form, " ")
    text = re.sub(r"[«»\"'`.,;:()\[\]–—-]", " ", text)
    text = re.sub(r"\s+", "", text)
    return text


#: Город в юридическом адресе: «г Ижевск», «г. Москва», «город Казань».
_CITY_IN_ADDRESS = re.compile(
    r"(?:^|[,\s])(?:г\.?|город)\s*([А-ЯЁа-яё][А-ЯЁа-яё\-\s]*?)(?:,|$)",
    re.UNICODE,
)


def _address_city(address: str) -> str:
    """Город из юридического адреса: «г Ижевск, ул ...» → «Ижевск»."""
    match = _CITY_IN_ADDRESS.search(str(address or ""))
    return match.group(1).strip() if match else ""


def _city_matches(candidate: Dict[str, Any], city: str) -> bool:
    """Совпадает ли город кандидата с городом точки выгрузки."""
    city_key = normalize_company_name(city)
    if not city_key:
        return True
    haystack = normalize_company_name(candidate.get("legal_address"))
    return city_key in haystack


def pick_salon(
    candidates: List[Dict[str, Any]],
    name: str,
    city: str = "",
) -> Optional[Dict[str, Any]]:
    """
    Выбирает организацию салона из подсказок DaData.

    Возвращает нормализованную карточку или None, если уверенного
    совпадения нет. Правила простые: название должно совпасть (равенство
    или вхождение одного в другое), город — совпасть, если он известен.
    """
    target = normalize_company_name(name)
    if not target:
        return None

    best: Optional[Dict[str, Any]] = None
    best_score = 0
    for candidate in candidates or []:
        inn = str(candidate.get("inn") or "").strip()
        if len(inn) not in (10, 12):
            continue
        status = str(candidate.get("status") or "").strip()
        if status and status != "ACTIVE":
            continue

        # Сравниваем и полное, и краткое наименование: в ЕГРЮЛ полное —
        # «АКЦИОНЕРНОЕ ОБЩЕСТВО "АВИЛОН АВТОМОБИЛЬНАЯ ГРУППА"», а оператор
        # помнит «АО "Авилон АГ"» из краткого.
        names = [
            normalize_company_name(candidate.get(key))
            for key in ("full_name", "short_name")
        ]
        names = [name for name in names if name]
        if not names:
            continue
        score = 0
        for candidate_name in names:
            if target == candidate_name:
                score = max(score, 3)
            elif target in candidate_name or candidate_name in target:
                score = max(score, 2)
        if not score:
            continue
        if not _city_matches(candidate, city):
            continue
        if score > best_score:
            best, best_score = candidate, score

    if best is None:
        return None
    return {
        "name": str(best.get("full_name") or best.get("short_name") or "").strip(),
        "inn": str(best.get("inn") or "").strip(),
        "kpp": str(best.get("kpp") or "").strip(),
        "ogrn": str(best.get("ogrn") or "").strip(),
        "phone": str(best.get("phone") or "").strip(),
        "email": str(best.get("email") or "").strip(),
        "status": str(best.get("status") or "").strip(),
    }


def _search_candidates(
    client: Any,
    name: str,
    city: str,
    count: int,
) -> List[Dict[str, Any]]:
    """
    Собирает кандидатов DaData по названию и по названию с городом.

    DaData-подсказка организаций НЕ фильтрует по городу: параметр
    `locations` игнорируется, и без города в пятёрку попадают фирмы из
    других регионов (проверено на «Прайм»/Владимир 07.12.2026). Поэтому
    делаем два запроса: «Прайм Владимир» и «Прайм», затем отбираем по
    городу сами. Ошибки сети не пробрасываются: подсказка не должна
    ронять окно.
    """
    queries = [f"{name} {city}".strip(), name] if city else [name]
    seen: set = set()
    result: List[Dict[str, Any]] = []
    for query in queries:
        try:
            batch = client.suggest_parties(query, count=count)
        except Exception as exc:  # noqa: BLE001 — сеть и ключ
            logger.warning("DaData: поиск по названию не удался (%s)",
                           type(exc).__name__)
            continue
        for candidate in batch or []:
            if not isinstance(candidate, dict):
                continue
            key = str(candidate.get("inn") or "").strip()
            if not key or key in seen:
                continue
            seen.add(key)
            result.append(candidate)
    return result


def find_salon(
    name: str,
    city: str = "",
    *,
    client: Any = None,
    count: int = 5,
) -> Optional[Dict[str, Any]]:
    """
    Ищет салон в DaData по названию; None — если не нашлось или API упал.

    Сетевые ошибки не пробрасываются: окно накладной не должно падать
    из-за недоступной подсказки. Причина пишется в лог без названия.
    """
    text = str(name or "").strip()
    if not text:
        return None
    if client is None:
        from infrastructure.api.dadata import DadataClient

        client = DadataClient()
    candidates = _search_candidates(client, text, str(city or "").strip(), count)
    found = pick_salon(candidates, text, city)
    logger.info(
        "DaData: салон %s (кандидатов %s)",
        "найден" if found else "не найден",
        len(candidates or []),
    )
    return found


def salon_candidates(
    name: str,
    city: str = "",
    *,
    client: Any = None,
    count: int = 5,
) -> List[Dict[str, Any]]:
    """
    Кандидаты DaData для выбора оператором: ИНН, КПП, название, город.

    Зачем отдельно от `find_salon`: точного совпадения может не быть, но
    среди кандидатов бывает нужный салон (или переименованный). Тогда
    оператор выбирает сам, а программа не подставляет чужой ИНН молча.
    Сначала идут совпавшие по городу.

    :return: список словарей; пустой — если API не ответил или ничего нет
    """
    text = str(name or "").strip()
    if not text:
        return []
    if client is None:
        from infrastructure.api.dadata import DadataClient

        client = DadataClient()
    raw = _search_candidates(client, text, str(city or "").strip(), count)
    result: List[Dict[str, Any]] = []
    for candidate in raw or []:
        if not isinstance(candidate, dict):
            continue
        # DaData возвращает плоские поля (short_name, inn, legal_address);
        # вложенный вариант оставлен на случай смены формата API.
        data = candidate.get("data")
        if not isinstance(data, dict):
            data = candidate
        inn = str(data.get("inn") or "").strip()
        if not inn:
            continue
        address = str(data.get("legal_address") or "").strip()
        result.append({
            "name": (str(data.get("short_name") or data.get("full_name")
                          or candidate.get("value") or "").strip()),
            "inn": inn,
            "kpp": str(data.get("kpp") or "").strip(),
            "city": _address_city(address),
            "address": address,
            "city_matches": _city_matches(candidate, city) if city else False,
        })
    result.sort(key=lambda item: not item["city_matches"])
    return result


__all__ = [
    "find_salon", "normalize_company_name", "pick_salon", "salon_candidates",
]
