# -*- coding: utf-8 -*-
"""
Таблицы групп полей договора-заявки на перевозку (PLAN-A, шаги S2.2–S2.3).

Зачем модуль
------------
`PerevozkaGenerator._build_replacements_map` — 691 строка и сложность 78:
в одном методе перемешаны данные договора, сторон, водителя, машин, маршрута
и цены. Здесь та же карта замен разложена на **7 таблиц групп полей**:

    договор, перевозчик, заказчик, водитель, машины, маршрут, цена.

Каждая таблица — кортеж пар ``(ключ, функция)``. Функция получает один
аргумент — неизменяемый :class:`FieldContext` — и возвращает значение
плейсхолдера. Вычисления чистые: без Qt, БД, логгера и без изменения входа.

Единственное исключение из «одна пара — один плейсхолдер» — динамическое
семейство машин ``car_1_brand`` … ``car_N_*``: в таблице машин есть пара
``("cars", _car_replacements)``, функция возвращает словарь всех ключей
этого семейства (сколько машин в договоре — заранее неизвестно). Сборщик
:func:`evaluate_table` такие словари разворачивает.

Как пользоваться
----------------
    context = build_context(data)           # ContractData.coerce + факты
    replacements = collect_replacements(context)

:func:`collect_replacements` повторяет карту замен старого метода (включая
финальное схлопывание пробелов и переносов строк). С S2.3
`PerevozkaGenerator._build_replacements_map` — тонкий сборщик: коэрция
входа, нормализация дат, вызов `build_context` → `collect_replacements`,
затем логи и `_log_split_payment` в генераторе. Старый inline-код карты
удалён; единственный источник правил значений — этот модуль.

Границы S2.3
------------
* `core/contracts/perevozka/generator.py` импортирует этот модуль; карта
  замен собирается только по таблицам `FIELD_GROUPS`.
* Логирование (`logger.info` о типе, суммах, предоплате; `logger.warning`
  о нечисловом итоге и о предоплате больше стоимости) и
  `_log_split_payment` в чистые функции не входят — они остаются в
  генераторе.
* `build_context` нормализует даты в КОПИИ `contract` и не мутирует входные
  данные. Генератор перед ним нормализует `contract_data.contract` на
  месте — как старый метод (для ContractData-входа это видно вызывающему).
* `split_payment` пишет WARNING, если предоплата больше стоимости. Чтобы
  таблицы оставались чистыми, `_build_price_facts` в этом случае получает
  ту же пустую разбивку без ветки с логом; WARNING печатает генератор — в
  прежнем месте и с прежним текстом.
* Все 7 групп вынесены без изменения документа (S2.2), стоп-правило не
  сработало.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from core.contracts.base.dates import (
    day_of_month,
    format_date_dot,
    format_date_full,
    month_name,
)
from core.contracts.base.payments import days_to_words_genitive, split_payment
from core.contracts.party_names import (
    company_city,
    company_short_name,
    is_ip_party,
    normalize_legal_form,
)
from core.contracts.ru_morphology import (
    acting_by_gender,
    detect_gender,
    genitive_fio,
    genitive_position,
    nominative_position,
    pronoun_by_gender,
)
from core.data.contract_data import ContractData
from core.dates import to_iso
from core.num_to_words import amount_to_words
from core.vat import (
    VAT_FREE,
    compute_carrier_type,
    compute_vat,
    is_vat_free,
    total_from_base,
    vat_rate_label,
    vat_rate_number,
)

# ─────────────────────────────────────────────────────────────
# Константы, совпадающие с константами PerevozkaGenerator
# ─────────────────────────────────────────────────────────────

#: Ключи дат в условиях договора (те же, что в DATE_KEYS генератора).
DATE_KEYS = ("date", "loading_plan_date", "unloading_plan_date")

#: Типы ТС, которые в таблицу груза (3.1) не попадают.
NON_CARGO_VEHICLE_TYPES = ("Тягач", "Полуприцеп", "Прицеп")

#: Сколько строк под машины в бланке (шапка + 12 строк данных).
TEMPLATE_VEHICLE_ROWS = 12

#: Метки таблиц погрузок/выгрузок (и ключ, и значение — одна строка).
LOADING_TABLE_PLACEHOLDER = "LOADING_TABLE_HERE"
UNLOADING_TABLE_PLACEHOLDER = "UNLOADING_TABLE_HERE"

#: Многострочные значения: их не схлопывает `_flatten_replacements`.
MULTILINE_PLACEHOLDERS = ("loading_block", "unloading_block")

#: Неизменный штрафной тариф из бланка (историческое значение).
PENALTY_RATE = "5000"

#: Вид лица и его сокращение — для `_legal_form_prefix`.
_LEGAL_FORM_SHORT = {
    "общество с ограниченной ответственностью": "ООО",
    "индивидуальный предприниматель": "ИП",
}

#: Приставки вида лица, которые снимаются с ФИО индивидуального
#: предпринимателя (как в прежнем `PerevozkaGenerator._clean_ip_name`).
_IP_NAME_PREFIXES = ("Индивидуальный предприниматель ", "ИП ", "ООО ")

# ─────────────────────────────────────────────────────────────
# Производные факты контекста (только чтение)
# ─────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class CarrierFacts:
    """Производные признаки перевозчика, общие для нескольких полей."""

    type_ui: str
    is_ip: bool
    is_ooo: bool
    is_ip_with_vat: bool
    is_ip_without_vat: bool
    full_name: str
    gender: str
    signer_gender: str
    director_name: str
    position: str
    basis: str
    legal_form: str
    pronoun: str
    acting: str
    acting_genitive: str
    director_position_full: str
    director_position_short: str
    kpp: str
    ogrn_label: str


@dataclass(frozen=True)
class CustomerFacts:
    """Производные признаки заказчика, общие для нескольких полей."""

    is_ip: bool
    full_name: str
    gender: str
    director_name: str
    position: str
    basis: str
    legal_form: str
    legal_form_prefix: str
    pronoun: str
    acting: str
    acting_genitive: str
    director_position_short: str
    director: str
    director_short: str
    director_position_genitive: str
    director_genitive: str
    ogrn_label: str


@dataclass(frozen=True)
class VatFacts:
    """Ставка НДС и оговорка о налоге (п. 4.1 и 4.2 бланка)."""

    raw_rate: Any
    rate_num: float
    is_free_rate: bool
    is_free: bool
    usn_special_rate: bool
    nds_status_text: str


@dataclass(frozen=True)
class PriceFacts:
    """Итоговые суммы, НДС, предоплата и срок оплаты."""

    total_amount: float
    sum_wo_nds: float
    nds_amount: float
    sum_wo_nds_text: str
    sum_wo_nds_words: str
    sum_total_text: str
    sum_total_words: str
    sum_nds_text: str
    sum_nds_words: str
    nds_text: str
    split: Mapping[str, Any]
    payment_days: str
    payment_days_words: str
    vat_rate_label: str


@dataclass(frozen=True)
class FieldContext:
    """
    Всё, что нужно таблицам полей: нормализованные данные и производные факты.

    Создаётся функцией :func:`build_context`; поля только для чтения.
    `loadings` / `unloadings` — точки ПОСЛЕ подстановки исторических полей
    contract (`loading_address`, `unloading_address_1..2`). Для подписей
    «Погрузка N» у машин используются исходные `raw_loadings` /
    `raw_unloadings` — как в старом методе.
    """

    contract: Mapping[str, Any]
    carrier: Mapping[str, Any]
    customer: Mapping[str, Any]
    driver: Mapping[str, Any]
    tractor: Mapping[str, Any]
    trailer: Mapping[str, Any]
    vehicles: tuple[Mapping[str, Any], ...]
    table_vehicles: tuple[Mapping[str, Any], ...]
    raw_loadings: tuple[Mapping[str, Any], ...]
    raw_unloadings: tuple[Mapping[str, Any], ...]
    loadings: tuple[Mapping[str, Any], ...]
    unloadings: tuple[Mapping[str, Any], ...]
    city_fallback: str
    current_year: str
    carrier_facts: CarrierFacts
    customer_facts: CustomerFacts
    vat_facts: VatFacts
    price_facts: PriceFacts


#: Функция одного поля: контекст → значение плейсхолдера (или словарь
#: значений для динамического семейства `cars`).
FieldFn = Callable[[FieldContext], Any]

#: Группа полей — кортеж пар ``(ключ, функция)``.
FieldTable = tuple[tuple[str, FieldFn], ...]

#: Названия 7 групп в порядке FIELD_GROUPS (для отчётов и тестов).
GROUP_TITLES = (
    "договор",
    "перевозчик",
    "заказчик",
    "водитель",
    "машины",
    "маршрут",
    "цена",
)

# ─────────────────────────────────────────────────────────────
# Маленькие чистые помощники (повторяют правила генератора)
# ─────────────────────────────────────────────────────────────


def _single_line(value: Any) -> str:
    """Значение одной строкой: переносы, табуляции и лишние пробелы — в один."""
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()


def _digits_only(value: Any) -> str:
    """Только цифры из значения — для ИНН, КПП, ОГРН, БИК и счетов."""
    return re.sub(r"\D", "", "" if value is None else str(value))


def _filled(value: Any) -> bool:
    """True для непустого значения; «0» и «0.0» считаются пустыми."""
    text = str(value if value is not None else "").strip()
    return bool(text) and text not in ("0", "0.0")


def _clean_ip_name(full_name: Any) -> str:
    """ФИО индивидуального предпринимателя без приставки вида лица."""
    text = str(full_name or "").strip()
    for prefix in _IP_NAME_PREFIXES:
        if text.lower().startswith(prefix.lower()):
            return text[len(prefix):].strip()
    return text


def _legal_form_prefix(legal_form: Any, full_name: Any) -> str:
    """«Общество с ограниченной ответственностью » перед наименованием ООО."""
    form = str(legal_form or "").strip()
    if form.lower() == "индивидуальный предприниматель":
        return ""

    name = str(full_name or "").strip()
    if not form or not name:
        return form + " " if form else ""

    if name.lower().startswith(form.lower()):
        return ""

    short_form = _LEGAL_FORM_SHORT.get(form.lower(), "")
    if short_form and name.upper().startswith(short_form.upper()):
        return ""

    return form + " "


def _paren_suffix(full_name: Any, short_name: Any) -> str:
    """« (сокращённое наименование)» — только если оно отличается от полного."""
    full = str(full_name or "").strip()
    short = str(short_name or "").strip()
    if short and short != full:
        return f" ({short})"
    return ""


def _short_fio(full_name: str) -> str:
    """«П.П. Петров» из «Петров Пётр Петрович» (как `_short_fio` генератора)."""
    if not full_name:
        return ""
    parts = full_name.strip().split()
    if len(parts) >= 3:
        return f"{parts[1][0]}.{parts[2][0]}. {parts[0]}"
    if len(parts) == 2:
        return f"{parts[1][0]}. {parts[0]}"
    return full_name


def _has_ip_attributes(party: Mapping[str, Any]) -> bool:
    """Признак ИП по entity_type или приставке в полном наименовании."""
    full = str(party.get("full_name", "") or "").strip().lower()
    return (
        str(party.get("entity_type") or "").strip().upper().startswith("ИП")
        or full.startswith("индивидуальный предприниматель")
        or full.startswith("ип ")
    )


def _carrier_type_from_party(
    contract: Mapping[str, Any], carrier: Mapping[str, Any]
) -> str:
    """Вид перевозчика из формы стороны и ставки НДС — или пустая строка."""
    entity_type = contract.get("entity_type") or carrier.get("entity_type")
    vat_rate = contract.get("vat_rate")
    if not entity_type and not vat_rate:
        return ""
    carrier_type: str = compute_carrier_type(entity_type, vat_rate)
    return carrier_type


def _resolve_carrier_type(carrier_type: Any, is_ip_hint: bool) -> str:
    """Вид перевозчика: «ООО (с НДС)» / «ИП с НДС» / «ИП без НДС»."""
    text = str(carrier_type or "").strip()
    if not is_ip_hint:
        return text or "ООО (с НДС)"
    return "ИП без НДС" if "без НДС" in text else "ИП с НДС"


def _contract_year_from(date_iso: Any, now: datetime) -> str:
    """Год договора из его даты; даты нет/не разбирается — текущий год."""
    if date_iso:
        try:
            return str(datetime.strptime(str(date_iso)[:10], "%Y-%m-%d").year)
        except (ValueError, TypeError):
            pass
    return str(now.year)


def _normalize_dates(contract: Mapping[str, Any]) -> dict[str, Any]:
    """
    Копия contract с датами в ISO (тем же правилом `to_iso`, что в генераторе).

    Старый метод нормализует даты на месте; контекст — в копии, чтобы входные
    данные не менялись. Для текста документа результат одинаковый.
    """
    normalized = dict(contract)
    for key in DATE_KEYS:
        value = normalized.get(key)
        if not value:
            continue
        iso = to_iso(value)
        if iso:
            normalized[key] = iso
    return normalized


def _table_vehicles(
    vehicles: tuple[Mapping[str, Any], ...] | list[Mapping[str, Any]],
) -> tuple[Mapping[str, Any], ...]:
    """Машины таблицы 3.1 «Груз»: все, кроме тягача и прицепа."""
    return tuple(
        vehicle for vehicle in vehicles
        if vehicle.get("vehicle_type") not in NON_CARGO_VEHICLE_TYPES
    )


def _point_label(index: Any, points: Any, title: str) -> str:
    """Краткая метка точки: «Погрузка» / «Погрузка 2» / «—»."""
    try:
        idx = int(index or 0)
    except (ValueError, TypeError):
        idx = 0
    if idx == 0:
        return "—"
    if 1 <= idx <= len(points):
        return title if len(points) == 1 else f"{title} {idx}"
    return "—"


def _point_address(point: Mapping[str, Any]) -> str:
    """Адрес точки одной строкой."""
    return _single_line(point.get("address", "") or "")


def _point_name(point: Mapping[str, Any]) -> str:
    """Наименование салона точки одной строкой (name или salon_name)."""
    name = point.get("name")
    if not name:
        name = point.get("salon_name")
    return _single_line(name or "")


def _point_title(prefix: str, number: int | None, point: Mapping[str, Any]) -> str:
    """Заголовок блока точки: «Выгрузка 1: ООО «Салон» адрес»."""
    address = _point_address(point)
    name = _point_name(point)
    body = f"{name} {address}".strip() if name else address
    if number is None:
        return f"{prefix}: {body}".strip()
    return f"{prefix} {number}: {body}".strip()


def _resolve_route_points(
    contract: Mapping[str, Any],
    loadings: tuple[Mapping[str, Any], ...],
    unloadings: tuple[Mapping[str, Any], ...],
) -> tuple[tuple[Mapping[str, Any], ...], tuple[Mapping[str, Any], ...]]:
    """Точки маршрута с учётом исторических полей contract (как в генераторе)."""
    result_loadings: list[Mapping[str, Any]] = list(loadings)
    result_unloadings: list[Mapping[str, Any]] = list(unloadings)

    if not result_loadings and contract.get("loading_address"):
        result_loadings = [{
            "name": contract.get("loading_name", ""),
            "address": contract.get("loading_address", ""),
            "date": contract.get("loading_date", ""),
            "time_window": contract.get("loading_time_window", ""),
        }]

    if not result_unloadings:
        legacy: list[Mapping[str, Any]] = []
        if contract.get("unloading_address_1"):
            legacy.append({
                "name": contract.get("unloading_name_1", ""),
                "address": contract.get("unloading_address_1", ""),
                "date": contract.get("unloading_date", ""),
                "time_window": contract.get("unloading_time_window", ""),
            })
        if contract.get("unloading_address_2"):
            legacy.append({
                "name": contract.get("unloading_name_2", ""),
                "address": contract.get("unloading_address_2", ""),
                "date": contract.get("unloading_date", ""),
                "time_window": contract.get("unloading_time_window", ""),
            })
        result_unloadings = legacy

    return tuple(result_loadings), tuple(result_unloadings)


def _build_points_block(
    points: tuple[Mapping[str, Any], ...] | list[Mapping[str, Any]],
    title: str,
    vehicles: tuple[Mapping[str, Any], ...] | list[Mapping[str, Any]],
    index_field: str,
) -> str:
    """Плоский legacy-блок точек с VIN-ами машин ({{loading_block}})."""
    if not points:
        return ""

    point_vehicles: dict[int, list[str]] = {i: [] for i in range(1, len(points) + 1)}

    for vehicle in vehicles:
        vtype = vehicle.get("vehicle_type", "")
        if vtype in ("Тягач", "Полуприцеп", "Прицеп"):
            continue

        vin = (vehicle.get("vin") or "").strip()
        if not vin:
            continue

        try:
            idx = int(vehicle.get(index_field, 0) or 0)
        except (ValueError, TypeError):
            idx = 0

        if idx == 0:
            for p_idx in point_vehicles:
                point_vehicles[p_idx].append(vin)
        elif 1 <= idx <= len(points):
            point_vehicles[idx].append(vin)
        else:
            for p_idx in point_vehicles:
                point_vehicles[p_idx].append(vin)

    lines: list[str] = []
    numbered = 0
    show_numbers = len(points) > 1
    for i, point in enumerate(points, 1):
        parts = [_point_title(title, i if show_numbers else None, point)]
        date_str = format_date_full(point.get("date", ""))
        if date_str:
            parts.append(date_str)
        time_str = (point.get("time_window", "") or "").strip()
        if time_str:
            parts.append(time_str)
        lines.append(" — ".join(parts))

        vins_here = point_vehicles.get(i, [])
        if vins_here:
            marked = [
                f"{numbered + offset}. {vin}"
                for offset, vin in enumerate(vins_here, 1)
            ]
            numbered += len(vins_here)
            lines.append(f"  Машины ({len(vins_here)} шт.): {', '.join(marked)}")
        else:
            lines.append("  Машины: —")

    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────
# Сборка контекста: нормализация и производные факты
# ─────────────────────────────────────────────────────────────


def _initial_vat_rate(contract: Mapping[str, Any]) -> tuple[Any, float, bool]:
    """Ставка НДС: сырое значение, первое числовое прочтение, признак «Без НДС»."""
    raw = contract.get("vat_rate")
    rate_is_free = is_vat_free(raw)
    rate_num = contract.get("vat_rate_num")
    if rate_num is None or rate_is_free:
        rate_num = vat_rate_number(raw)
    else:
        try:
            rate_num = float(rate_num)
        except (TypeError, ValueError):
            rate_num = vat_rate_number(raw)
    return raw, rate_num, rate_is_free


def _build_vat_facts(raw: Any, rate_num: float, rate_is_free: bool,
                     is_free: bool) -> VatFacts:
    """Оговорка о налоге и итоговая ставка (для «Без НДС» она ноль)."""
    usn_special_rate = not is_free and rate_num in (5.0, 7.0)
    if is_free:
        final_rate = 0.0
        nds_status_text = (
            "Перевозчик подтверждает, что применяет упрощённую "
            "систему налогообложения и не является плательщиком НДС."
        )
    elif usn_special_rate:
        final_rate = rate_num
        nds_status_text = (
            "Перевозчик подтверждает, что применяет упрощённую систему "
            "налогообложения и уплачивает НДС по специальной ставке "
            f"{rate_num:g}% без применения налоговых вычетов."
        )
    else:
        final_rate = rate_num
        nds_status_text = (
            "Перевозчик подтверждает, что применяет общую систему "
            "налогообложения и является плательщиком НДС."
        )
    return VatFacts(
        raw_rate=raw,
        rate_num=final_rate,
        is_free_rate=rate_is_free,
        is_free=is_free,
        usn_special_rate=usn_special_rate,
        nds_status_text=nds_status_text,
    )


def _build_carrier_facts(
    contract: Mapping[str, Any],
    carrier: Mapping[str, Any],
    is_ip_hint: bool,
) -> CarrierFacts:
    """Вид перевозчика, форма, подписант и падежи — одним чистым расчётом."""
    full_raw = str(carrier.get("full_name", "") or "").strip()
    carrier_type_ui = _resolve_carrier_type(
        contract.get("carrier_type")
        or _carrier_type_from_party(contract, carrier)
        or carrier.get("carrier_type")
        or ("ИП с НДС" if is_ip_hint else "ООО (с НДС)"),
        is_ip_hint,
    )

    is_ip = is_ip_hint or "ИП" in carrier_type_ui
    is_ooo = not is_ip
    is_ip_with_vat = is_ip and "без НДС" not in carrier_type_ui
    is_ip_without_vat = is_ip and "без НДС" in carrier_type_ui

    gender = detect_gender(full_raw)
    full_name = _clean_ip_name(full_raw) if is_ip else normalize_legal_form(full_raw)
    director_name = str(carrier.get("director_name", "") or "").strip()
    signer_gender = detect_gender(director_name or full_raw)
    position = str(carrier.get("director_position", "") or "").strip() or "Директор"
    basis = str(carrier.get("basis", "") or "").strip() or (
        "Устава" if not is_ip else "свидетельства о государственной регистрации"
    )

    if is_ooo:
        legal_form = "Общество с ограниченной ответственностью"
        pronoun = "именуемое"
        position_full = genitive_position(position)
        position_short = nominative_position(position)
        kpp = _digits_only(carrier.get("kpp"))
        ogrn_label = "ОГРН"
    else:
        legal_form = "Индивидуальный предприниматель"
        pronoun = pronoun_by_gender(gender)
        position_full = "Индивидуального предпринимателя"
        position_short = "Индивидуальный предприниматель"
        kpp = ""
        ogrn_label = "ОГРНИП"

    return CarrierFacts(
        type_ui=carrier_type_ui,
        is_ip=is_ip,
        is_ooo=is_ooo,
        is_ip_with_vat=is_ip_with_vat,
        is_ip_without_vat=is_ip_without_vat,
        full_name=full_name,
        gender=gender,
        signer_gender=signer_gender,
        director_name=director_name,
        position=position,
        basis=basis,
        legal_form=legal_form,
        pronoun=pronoun,
        acting="действующего" if is_ooo else acting_by_gender(gender),
        acting_genitive=(
            "действующей" if signer_gender == "female" else "действующего"
        ),
        director_position_full=position_full,
        director_position_short=position_short,
        kpp=kpp,
        ogrn_label=ogrn_label,
    )


def _build_customer_facts(customer: Mapping[str, Any]) -> CustomerFacts:
    """Ветвь заказчика (ООО/ИП), подписант и падежи — одним чистым расчётом."""
    full_raw = str(customer.get("full_name", "") or "").strip()
    is_ip = _has_ip_attributes(customer)
    full_name = normalize_legal_form(
        _clean_ip_name(full_raw) if is_ip else full_raw
    )
    director_name = str(customer.get("director_name", "") or "").strip()
    gender = detect_gender(director_name or full_raw)
    position = (
        str(customer.get("director_position", "") or "").strip()
        or "Генеральный директор"
    )
    basis = str(customer.get("basis", "") or "").strip() or (
        "свидетельства о государственной регистрации" if is_ip else "Устава"
    )

    if is_ip:
        legal_form = "Индивидуальный предприниматель"
        pronoun = pronoun_by_gender(gender)
        acting = acting_by_gender(gender)
        position_short = "Индивидуальный предприниматель"
        director = full_name
        director_short = full_name
        position_genitive = "Индивидуального предпринимателя"
        director_genitive = full_name
        ogrn_label = "ОГРНИП"
    else:
        legal_form = "Общество с ограниченной ответственностью"
        pronoun = "именуемое"
        acting = "действующее"
        position_short = nominative_position(position)
        director = director_name
        director_short = _short_fio(director_name)
        position_genitive = genitive_position(position)
        director_genitive = genitive_fio(director_name, gender)
        ogrn_label = "ОГРН"

    return CustomerFacts(
        is_ip=is_ip,
        full_name=full_name,
        gender=gender,
        director_name=director_name,
        position=position,
        basis=basis,
        legal_form=legal_form,
        legal_form_prefix=_legal_form_prefix(legal_form, full_name),
        pronoun=pronoun,
        acting=acting,
        acting_genitive="действующей" if gender == "female" else "действующего",
        director_position_short=position_short,
        director=director,
        director_short=director_short,
        director_position_genitive=position_genitive,
        director_genitive=director_genitive,
        ogrn_label=ogrn_label,
    )


def _build_price_facts(
    contract: Mapping[str, Any], vat: VatFacts
) -> PriceFacts:
    """Суммы «НДС в том числе», предоплата и срок оплаты."""
    price_with_vat = contract.get("price_with_vat")
    price_without_vat = contract.get("price_without_vat", 0)

    if price_with_vat in (None, ""):
        total_amount = total_from_base(price_without_vat or 0, vat.rate_num)
    else:
        try:
            total_amount = round(float(price_with_vat), 2)
        except (TypeError, ValueError):
            total_amount = total_from_base(price_without_vat or 0, vat.rate_num)

    if vat.is_free and price_without_vat not in (None, ""):
        try:
            total_amount = round(float(price_without_vat), 2)
        except (TypeError, ValueError):
            pass

    amounts = compute_vat(
        total_amount, VAT_FREE if vat.is_free else vat.raw_rate
    )
    total_amount = amounts["sum_total"]
    sum_wo_nds = amounts["sum_wo_nds"]
    nds_amount = amounts["sum_nds"]

    if vat.is_free:
        sum_nds_text = ""
        sum_nds_words = ""
        nds_text = "НДС не облагается"
    else:
        sum_nds_text = f"{nds_amount:.2f}"
        sum_nds_words = amount_to_words(nds_amount)
        nds_text = (
            "НДС по ставке, действующей на дату оказания услуг "
            f"(в настоящее время {vat.rate_num:.0f}%) — "
            f"{nds_amount:.2f} руб."
        )

    prepayment = float(contract.get("prepayment_amount", 0) or 0)
    # `split_payment` пишет WARNING, если предоплата больше стоимости.
    # Таблицы полей — чистые и не логируют: в этом случае просим у
    # `split_payment` ту же пустую разбивку без ветки с логом (0 вместо
    # завышенной предоплаты), а WARNING печатает генератор (S2.3).
    if total_amount > 0 and prepayment > total_amount:
        split = split_payment(total_amount, 0.0)
    else:
        split = split_payment(total_amount, prepayment)
    raw_payment_days = contract.get("payment_days", 10)

    return PriceFacts(
        total_amount=total_amount,
        sum_wo_nds=sum_wo_nds,
        nds_amount=nds_amount,
        sum_wo_nds_text=f"{sum_wo_nds:.2f}",
        sum_wo_nds_words=amount_to_words(sum_wo_nds),
        sum_total_text=f"{total_amount:.2f}",
        sum_total_words=amount_to_words(total_amount),
        sum_nds_text=sum_nds_text,
        sum_nds_words=sum_nds_words,
        nds_text=nds_text,
        split=split,
        payment_days=str(raw_payment_days),
        payment_days_words=days_to_words_genitive(raw_payment_days),
        vat_rate_label=vat_rate_label(vat.raw_rate),
    )


def build_context(data: Any, *, now: datetime | None = None) -> FieldContext:
    """
    Собирает неизменяемый контекст полей из любых данных генератора.

    `data` — dict, ContractData или None (как в `_build_replacements_map`).
    `now` — момент для запасного «текущего года» (в тестах — фиксированный,
    чтобы результат не зависел от календаря).
    """
    moment = now or datetime.now()
    contract_data = ContractData.coerce(data)
    contract = _normalize_dates(contract_data.contract)

    carrier = dict(contract_data.carrier)
    customer = dict(contract_data.customer)
    driver = dict(contract_data.driver)
    tractor = dict(contract_data.tractor)
    trailer = dict(contract_data.trailer)
    vehicles = tuple(dict(v) for v in contract_data.vehicles)
    raw_loadings = tuple(dict(p) for p in contract_data.loadings)
    raw_unloadings = tuple(dict(p) for p in contract_data.unloadings)

    is_ip_hint = _has_ip_attributes(carrier)
    carrier_facts = _build_carrier_facts(contract, carrier, is_ip_hint)
    customer_facts = _build_customer_facts(customer)

    raw_rate, rate_num, rate_is_free = _initial_vat_rate(contract)
    is_free_flag = rate_is_free or carrier_facts.is_ip_without_vat
    vat_facts = _build_vat_facts(raw_rate, rate_num, rate_is_free, is_free_flag)
    price_facts = _build_price_facts(contract, vat_facts)

    loadings, unloadings = _resolve_route_points(
        contract, raw_loadings, raw_unloadings
    )

    return FieldContext(
        contract=contract,
        carrier=carrier,
        customer=customer,
        driver=driver,
        tractor=tractor,
        trailer=trailer,
        vehicles=vehicles,
        table_vehicles=_table_vehicles(vehicles),
        raw_loadings=raw_loadings,
        raw_unloadings=raw_unloadings,
        loadings=loadings,
        unloadings=unloadings,
        city_fallback=contract_data.resolved_city(),
        current_year=_contract_year_from(contract.get("date", ""), moment),
        carrier_facts=carrier_facts,
        customer_facts=customer_facts,
        vat_facts=vat_facts,
        price_facts=price_facts,
    )


# ─────────────────────────────────────────────────────────────
# Группа 1. Договор (5 полей)
# ─────────────────────────────────────────────────────────────


def _contract_number(ctx: FieldContext) -> Any:
    return ctx.contract.get("number", "")


def _contract_date(ctx: FieldContext) -> str:
    date_iso = ctx.contract.get("date", "")
    return day_of_month(date_iso) if date_iso else ""


def _contract_month(ctx: FieldContext) -> str:
    return month_name(ctx.contract.get("date", ""))


def _contract_year(ctx: FieldContext) -> str:
    return ctx.current_year


def _city(ctx: FieldContext) -> str:
    if str(ctx.customer.get("full_name") or "").strip():
        return company_city(is_ip_party(ctx.customer))
    return ctx.city_fallback.replace("г. ", "").replace("г.", "").strip()


CONTRACT_FIELDS: FieldTable = (
    ("contract_number", _contract_number),
    ("contract_date", _contract_date),
    ("contract_month", _contract_month),
    ("contract_year", _contract_year),
    ("city", _city),
)


# ─────────────────────────────────────────────────────────────
# Группа 2. Перевозчик (38 полей)
# ─────────────────────────────────────────────────────────────


def _is_carrier_ip(ctx: FieldContext) -> bool:
    return ctx.carrier_facts.is_ip


def _carrier_legal_form(ctx: FieldContext) -> str:
    return ctx.carrier_facts.legal_form


def _carrier_legal_form_prefix(ctx: FieldContext) -> str:
    return _legal_form_prefix(
        ctx.carrier_facts.legal_form, ctx.carrier_facts.full_name
    )


def _carrier_acting(ctx: FieldContext) -> str:
    return ctx.carrier_facts.acting


def _carrier_acting_genitive(ctx: FieldContext) -> str:
    return ctx.carrier_facts.acting_genitive


def _carrier_pronoun(ctx: FieldContext) -> str:
    return ctx.carrier_facts.pronoun


def _carrier_basis(ctx: FieldContext) -> str:
    return ctx.carrier_facts.basis


def _carrier_full_name(ctx: FieldContext) -> str:
    return ctx.carrier_facts.full_name


def _carrier_name(ctx: FieldContext) -> str:
    return company_short_name(
        ctx.carrier.get("full_name", ""), ctx.carrier.get("short_name", "")
    )


def _carrier_name_in_parens(ctx: FieldContext) -> str:
    short_name = (
        _clean_ip_name(ctx.carrier.get("short_name", ""))
        if ctx.carrier_facts.is_ip
        else ctx.carrier.get("short_name", "")
    )
    return _paren_suffix(ctx.carrier.get("full_name", ""), short_name)


def _carrier_inn(ctx: FieldContext) -> str:
    return _digits_only(ctx.carrier.get("inn"))


def _carrier_kpp(ctx: FieldContext) -> str:
    return ctx.carrier_facts.kpp


def _carrier_kpp_line(ctx: FieldContext) -> str:
    kpp = ctx.carrier_facts.kpp
    return f"КПП {kpp}" if kpp else ""


def _carrier_ogrn_label(ctx: FieldContext) -> str:
    return ctx.carrier_facts.ogrn_label


def _carrier_ogrn(ctx: FieldContext) -> str:
    return _digits_only(ctx.carrier.get("ogrn"))


def _carrier_address(ctx: FieldContext) -> Any:
    return ctx.carrier.get("legal_address", "")


def _carrier_actual_address(ctx: FieldContext) -> Any:
    return ctx.carrier.get("actual_address", "")


def _carrier_account(ctx: FieldContext) -> str:
    return _digits_only(ctx.carrier.get("bank_account"))


def _carrier_bik(ctx: FieldContext) -> str:
    return _digits_only(ctx.carrier.get("bik"))


def _carrier_bank(ctx: FieldContext) -> Any:
    return ctx.carrier.get("bank_name", "")


def _carrier_corr_account(ctx: FieldContext) -> str:
    return _digits_only(ctx.carrier.get("correspondent_account"))


def _carrier_director(ctx: FieldContext) -> str:
    facts = ctx.carrier_facts
    if facts.is_ip and facts.full_name:
        return facts.full_name
    return facts.director_name


def _carrier_director_position(ctx: FieldContext) -> str:
    return ctx.carrier_facts.director_position_full


def _carrier_director_position_short(ctx: FieldContext) -> str:
    return ctx.carrier_facts.director_position_short


def _carrier_director_position_genitive(ctx: FieldContext) -> str:
    return ctx.carrier_facts.director_position_full


def _carrier_director_genitive(ctx: FieldContext) -> str:
    facts = ctx.carrier_facts
    if facts.is_ip:
        return facts.full_name
    return genitive_fio(facts.director_name, facts.signer_gender)


def _carrier_phone(ctx: FieldContext) -> Any:
    return ctx.carrier.get("phone", "")


def _carrier_email(ctx: FieldContext) -> Any:
    return ctx.carrier.get("email", "")


def _has_carrier_kpp(ctx: FieldContext) -> bool:
    return _filled(ctx.carrier_facts.kpp)


def _has_carrier_actual_address(ctx: FieldContext) -> bool:
    return _filled(ctx.carrier.get("actual_address"))


def _has_carrier_email(ctx: FieldContext) -> bool:
    return _filled(ctx.carrier.get("email"))


def _has_carrier_phone(ctx: FieldContext) -> bool:
    return _filled(ctx.carrier.get("phone"))


def _has_carrier_license_number(ctx: FieldContext) -> bool:
    return _filled(ctx.carrier.get("license_number"))


def _has_carrier_license_date(ctx: FieldContext) -> bool:
    return _filled(ctx.carrier.get("license_date"))


def _has_carrier_account(ctx: FieldContext) -> bool:
    return _filled(_digits_only(ctx.carrier.get("bank_account")))


def _has_carrier_bik(ctx: FieldContext) -> bool:
    return _filled(_digits_only(ctx.carrier.get("bik")))


def _has_carrier_corr_account(ctx: FieldContext) -> bool:
    return _filled(_digits_only(ctx.carrier.get("correspondent_account")))


def _has_carrier_bank(ctx: FieldContext) -> bool:
    return _filled(ctx.carrier.get("bank_name"))


CARRIER_FIELDS: FieldTable = (
    ("is_carrier_ip", _is_carrier_ip),
    ("carrier_legal_form", _carrier_legal_form),
    ("carrier_legal_form_prefix", _carrier_legal_form_prefix),
    ("carrier_acting", _carrier_acting),
    ("carrier_acting_genitive", _carrier_acting_genitive),
    ("carrier_pronoun", _carrier_pronoun),
    ("carrier_basis", _carrier_basis),
    ("carrier_full_name", _carrier_full_name),
    ("carrier_name", _carrier_name),
    ("carrier_name_in_parens", _carrier_name_in_parens),
    ("carrier_inn", _carrier_inn),
    ("carrier_kpp", _carrier_kpp),
    ("carrier_kpp_line", _carrier_kpp_line),
    ("carrier_ogrn_label", _carrier_ogrn_label),
    ("carrier_ogrn", _carrier_ogrn),
    ("carrier_address", _carrier_address),
    ("carrier_actual_address", _carrier_actual_address),
    ("carrier_account", _carrier_account),
    ("carrier_bik", _carrier_bik),
    ("carrier_bank", _carrier_bank),
    ("carrier_corr_account", _carrier_corr_account),
    ("carrier_director", _carrier_director),
    ("carrier_director_position", _carrier_director_position),
    ("carrier_director_position_short", _carrier_director_position_short),
    ("carrier_director_position_genitive", _carrier_director_position_genitive),
    ("carrier_director_genitive", _carrier_director_genitive),
    ("carrier_phone", _carrier_phone),
    ("carrier_email", _carrier_email),
    ("has_carrier_kpp", _has_carrier_kpp),
    ("has_carrier_actual_address", _has_carrier_actual_address),
    ("has_carrier_email", _has_carrier_email),
    ("has_carrier_phone", _has_carrier_phone),
    ("has_carrier_license_number", _has_carrier_license_number),
    ("has_carrier_license_date", _has_carrier_license_date),
    ("has_carrier_account", _has_carrier_account),
    ("has_carrier_bik", _has_carrier_bik),
    ("has_carrier_corr_account", _has_carrier_corr_account),
    ("has_carrier_bank", _has_carrier_bank),
)


# ─────────────────────────────────────────────────────────────
# Группа 3. Заказчик (36 полей)
# ─────────────────────────────────────────────────────────────


def _is_client_ip(ctx: FieldContext) -> bool:
    return ctx.customer_facts.is_ip


def _client_legal_form_prefix(ctx: FieldContext) -> str:
    return ctx.customer_facts.legal_form_prefix


def _client_full_name(ctx: FieldContext) -> str:
    return ctx.customer_facts.full_name


def _client_name(ctx: FieldContext) -> str:
    return company_short_name(
        ctx.customer.get("full_name", ""), ctx.customer.get("short_name", "")
    )


def _client_name_in_parens(ctx: FieldContext) -> str:
    short_name = (
        _clean_ip_name(ctx.customer.get("short_name", ""))
        if ctx.customer_facts.is_ip
        else ctx.customer.get("short_name", "")
    )
    return _paren_suffix(ctx.customer.get("full_name", ""), short_name)


def _client_ogrn_label(ctx: FieldContext) -> str:
    return ctx.customer_facts.ogrn_label


def _client_legal_form(ctx: FieldContext) -> str:
    return ctx.customer_facts.legal_form


def _client_pronoun(ctx: FieldContext) -> str:
    return ctx.customer_facts.pronoun


def _client_acting(ctx: FieldContext) -> str:
    return ctx.customer_facts.acting


def _client_acting_genitive(ctx: FieldContext) -> str:
    return ctx.customer_facts.acting_genitive


def _client_director_position_short(ctx: FieldContext) -> str:
    return ctx.customer_facts.director_position_short


def _client_director(ctx: FieldContext) -> str:
    return ctx.customer_facts.director


def _client_director_short(ctx: FieldContext) -> str:
    return ctx.customer_facts.director_short


def _client_basis(ctx: FieldContext) -> str:
    return ctx.customer_facts.basis


def _client_director_position_genitive(ctx: FieldContext) -> str:
    return ctx.customer_facts.director_position_genitive


def _client_director_genitive(ctx: FieldContext) -> str:
    return ctx.customer_facts.director_genitive


def _client_inn(ctx: FieldContext) -> str:
    return _digits_only(ctx.customer.get("inn"))


def _client_kpp(ctx: FieldContext) -> str:
    return _digits_only(ctx.customer.get("kpp"))


def _client_kpp_line(ctx: FieldContext) -> str:
    kpp = _digits_only(ctx.customer.get("kpp"))
    return f"КПП {kpp}" if _filled(kpp) else ""


def _client_ogrn(ctx: FieldContext) -> str:
    return _digits_only(ctx.customer.get("ogrn"))


def _client_address(ctx: FieldContext) -> Any:
    return ctx.customer.get("legal_address", "")


def _client_account(ctx: FieldContext) -> str:
    return _digits_only(ctx.customer.get("bank_account"))


def _client_bik(ctx: FieldContext) -> str:
    return _digits_only(ctx.customer.get("bik"))


def _client_bank(ctx: FieldContext) -> Any:
    return ctx.customer.get("bank_name", "")


def _client_corr_account(ctx: FieldContext) -> str:
    return _digits_only(ctx.customer.get("correspondent_account"))


def _client_director_position(ctx: FieldContext) -> Any:
    return ctx.customer.get("director_position", "")


def _client_phone(ctx: FieldContext) -> Any:
    return ctx.customer.get("phone", "")


def _client_email(ctx: FieldContext) -> Any:
    return ctx.customer.get("email", "")


def _has_client_kpp(ctx: FieldContext) -> bool:
    return _filled(_digits_only(ctx.customer.get("kpp")))


def _has_client_actual_address(ctx: FieldContext) -> bool:
    return _filled(ctx.customer.get("actual_address"))


def _has_client_phone(ctx: FieldContext) -> bool:
    return _filled(ctx.customer.get("phone"))


def _has_client_email(ctx: FieldContext) -> bool:
    return _filled(ctx.customer.get("email"))


def _has_client_account(ctx: FieldContext) -> bool:
    return _filled(_digits_only(ctx.customer.get("bank_account")))


def _has_client_bik(ctx: FieldContext) -> bool:
    return _filled(_digits_only(ctx.customer.get("bik")))


def _has_client_corr_account(ctx: FieldContext) -> bool:
    return _filled(_digits_only(ctx.customer.get("correspondent_account")))


def _has_client_bank(ctx: FieldContext) -> bool:
    return _filled(ctx.customer.get("bank_name"))


CUSTOMER_FIELDS: FieldTable = (
    ("is_client_ip", _is_client_ip),
    ("client_legal_form_prefix", _client_legal_form_prefix),
    ("client_full_name", _client_full_name),
    ("client_name", _client_name),
    ("client_name_in_parens", _client_name_in_parens),
    ("client_ogrn_label", _client_ogrn_label),
    ("client_legal_form", _client_legal_form),
    ("client_pronoun", _client_pronoun),
    ("client_acting", _client_acting),
    ("client_acting_genitive", _client_acting_genitive),
    ("client_director_position_short", _client_director_position_short),
    ("client_director", _client_director),
    ("client_director_short", _client_director_short),
    ("client_basis", _client_basis),
    ("client_director_position_genitive", _client_director_position_genitive),
    ("client_director_genitive", _client_director_genitive),
    ("client_inn", _client_inn),
    ("client_kpp", _client_kpp),
    ("client_kpp_line", _client_kpp_line),
    ("client_ogrn", _client_ogrn),
    ("client_address", _client_address),
    ("client_account", _client_account),
    ("client_bik", _client_bik),
    ("client_bank", _client_bank),
    ("client_corr_account", _client_corr_account),
    ("client_director_position", _client_director_position),
    ("client_phone", _client_phone),
    ("client_email", _client_email),
    ("has_client_kpp", _has_client_kpp),
    ("has_client_actual_address", _has_client_actual_address),
    ("has_client_phone", _has_client_phone),
    ("has_client_email", _has_client_email),
    ("has_client_account", _has_client_account),
    ("has_client_bik", _has_client_bik),
    ("has_client_corr_account", _has_client_corr_account),
    ("has_client_bank", _has_client_bank),
)


# ─────────────────────────────────────────────────────────────
# Группа 4. Водитель (17 полей)
# ─────────────────────────────────────────────────────────────


def _driver_name(ctx: FieldContext) -> Any:
    return ctx.driver.get("full_name", "")


def _driver_birth_date(ctx: FieldContext) -> str:
    return format_date_full(ctx.driver.get("birth_date", ""))


def _driver_birth_place(ctx: FieldContext) -> Any:
    return ctx.driver.get("birth_place", "")


def _driver_passport(ctx: FieldContext) -> str:
    """
    Документ, удостоверяющий личность, одной строкой.

    Старые данные и паспорт РФ (вид и страна пусты) — как раньше:
    «18 22 926830». Для иностранного документа добавляем вид и страну,
    которые вернуло распознавание: «удостоверение личности Республики
    Казахстан № 000000000». Без вида/страны модель не выдумывает.
    """
    series = str(ctx.driver.get("passport_series") or "").strip()
    number = str(ctx.driver.get("passport_number") or "").strip()
    base = f"{series} {number}".strip()
    doc_type = str(ctx.driver.get("document_type") or "").strip()
    country = str(ctx.driver.get("document_country") or "").strip()
    if not _filled(doc_type):
        doc_type = ""
    if not _filled(country):
        country = ""
    if not doc_type and not country:
        return base
    # Паспорт РФ (в том числе если распознавание заполнило вид/страну)
    # печатаем по-прежнему: «18 22 926830», без «Российская Федерация».
    country_l = country.lower()
    type_l = doc_type.lower()
    if (
        (not country_l or "росси" in country_l or "рф" in country_l
         or "russia" in country_l)
        and (not type_l or ("паспорт" in type_l and "загран" not in type_l))
    ):
        return base
    head = f"{doc_type} {country}".strip()
    if series and number:
        return f"{head} серия {series} № {number}"
    if number:
        return f"{head} № {number}"
    if series:
        return f"{head} серия {series}"
    return head


def _driver_passport_date(ctx: FieldContext) -> str:
    return format_date_full(ctx.driver.get("passport_issue_date", ""))


def _driver_passport_issuer(ctx: FieldContext) -> Any:
    return ctx.driver.get("passport_issuer", "")


def _driver_passport_issue(ctx: FieldContext) -> str:
    """Дата выдачи и орган одной строкой; хвостовая запятая не печатается."""
    date = _driver_passport_date(ctx)
    issuer = str(_driver_passport_issuer(ctx) or "").strip()
    if not _filled(issuer):
        issuer = ""
    return ", ".join(part for part in (date, issuer) if _filled(part))


def _driver_document_expiry(ctx: FieldContext) -> str:
    return format_date_full(ctx.driver.get("document_expiry_date", ""))


def _driver_address(ctx: FieldContext) -> Any:
    return ctx.driver.get("registration_address", "")


def _driver_license(ctx: FieldContext) -> str:
    series = ctx.driver.get("license_series", "")
    number = ctx.driver.get("license_number", "")
    return f"{series} {number}".strip()


def _driver_license_date(ctx: FieldContext) -> str:
    return format_date_full(ctx.driver.get("license_issue_date", ""))


def _driver_license_expiry(ctx: FieldContext) -> str:
    return format_date_full(ctx.driver.get("license_expiry_date", ""))


def _driver_license_categories(ctx: FieldContext) -> Any:
    return ctx.driver.get("license_categories", "")


def _driver_phone(ctx: FieldContext) -> Any:
    return ctx.driver.get("phone", "")


def _has_driver_birth_place(ctx: FieldContext) -> bool:
    return _filled(ctx.driver.get("birth_place"))


def _has_driver_passport_code(ctx: FieldContext) -> bool:
    return _filled(ctx.driver.get("passport_code"))


def _has_driver_passport_issue(ctx: FieldContext) -> bool:
    return bool(_driver_passport_issue(ctx))


def _has_driver_document_expiry(ctx: FieldContext) -> bool:
    return _filled(ctx.driver.get("document_expiry_date"))


def _has_driver_license_categories(ctx: FieldContext) -> bool:
    return _filled(ctx.driver.get("license_categories"))


def _has_driver_license_expiry(ctx: FieldContext) -> bool:
    return _filled(ctx.driver.get("license_expiry_date"))


def _has_driver_phone(ctx: FieldContext) -> bool:
    return _filled(ctx.driver.get("phone"))


DRIVER_FIELDS: FieldTable = (
    ("driver_name", _driver_name),
    ("driver_birth_date", _driver_birth_date),
    ("driver_birth_place", _driver_birth_place),
    ("driver_passport", _driver_passport),
    ("driver_passport_date", _driver_passport_date),
    ("driver_passport_issuer", _driver_passport_issuer),
    ("driver_passport_issue", _driver_passport_issue),
    ("driver_document_expiry", _driver_document_expiry),
    ("driver_address", _driver_address),
    ("driver_license", _driver_license),
    ("driver_license_date", _driver_license_date),
    ("driver_license_expiry", _driver_license_expiry),
    ("driver_license_categories", _driver_license_categories),
    ("driver_phone", _driver_phone),
    ("has_driver_birth_place", _has_driver_birth_place),
    ("has_driver_passport_code", _has_driver_passport_code),
    ("has_driver_passport_issue", _has_driver_passport_issue),
    ("has_driver_document_expiry", _has_driver_document_expiry),
    ("has_driver_license_categories", _has_driver_license_categories),
    ("has_driver_license_expiry", _has_driver_license_expiry),
    ("has_driver_phone", _has_driver_phone),
)


# ─────────────────────────────────────────────────────────────
# Группа 5. Машины (13 скалярных полей + семейство car_N_*)
# ─────────────────────────────────────────────────────────────


def _tractor_brand(ctx: FieldContext) -> Any:
    return ctx.tractor.get("brand_model", "")


def _tractor_plate(ctx: FieldContext) -> Any:
    return ctx.tractor.get("plate_number", "")


def _tractor_color(ctx: FieldContext) -> Any:
    return ctx.tractor.get("color", "")


def _tractor_year(ctx: FieldContext) -> str:
    return str(ctx.tractor.get("year", ""))


def _trailer_brand(ctx: FieldContext) -> Any:
    return ctx.trailer.get("brand_model", "")


def _trailer_plate(ctx: FieldContext) -> Any:
    return ctx.trailer.get("plate_number", "")


def _trailer_color(ctx: FieldContext) -> Any:
    return ctx.trailer.get("color", "")


def _trailer_year(ctx: FieldContext) -> str:
    return str(ctx.trailer.get("year", ""))


def _has_tractor_color(ctx: FieldContext) -> bool:
    return _filled(ctx.tractor.get("color"))


def _has_tractor_year(ctx: FieldContext) -> bool:
    return _filled(ctx.tractor.get("year"))


def _has_trailer_color(ctx: FieldContext) -> bool:
    return _filled(ctx.trailer.get("color"))


def _has_trailer_year(ctx: FieldContext) -> bool:
    return _filled(ctx.trailer.get("year"))


def _cargo_count(ctx: FieldContext) -> str:
    return str(len(ctx.table_vehicles))


def _car_replacements(ctx: FieldContext) -> dict[str, str]:
    """
    Семейство ``car_N_brand / _vin / _loading / _unloading``.

    Строк — max(12, число машин таблицы 3.1): лишние пустые строки бланка
    получают пустые значения, а машины сверх 12 — свои ключи (их строки
    дописывает постобработка). Подписи точек — по ИСХОДНЫМ точкам
    (`raw_loadings`/`raw_unloadings`), как в старом методе.
    """
    vehicles = ctx.table_vehicles
    rows = max(TEMPLATE_VEHICLE_ROWS, len(vehicles))
    values: dict[str, str] = {}

    for i in range(1, rows + 1):
        if i <= len(vehicles):
            vehicle = vehicles[i - 1]
            values[f"car_{i}_brand"] = vehicle.get("brand_model", "")
            values[f"car_{i}_vin"] = vehicle.get("vin", "")
            values[f"car_{i}_loading"] = _point_label(
                vehicle.get("loading_index", 0), ctx.raw_loadings, "Погрузка"
            )
            values[f"car_{i}_unloading"] = _point_label(
                vehicle.get("unloading_index", 0), ctx.raw_unloadings, "Выгрузка"
            )
        else:
            values[f"car_{i}_brand"] = ""
            values[f"car_{i}_vin"] = ""
            values[f"car_{i}_loading"] = ""
            values[f"car_{i}_unloading"] = ""

    return values


VEHICLE_FIELDS: FieldTable = (
    ("tractor_brand", _tractor_brand),
    ("tractor_plate", _tractor_plate),
    ("tractor_color", _tractor_color),
    ("tractor_year", _tractor_year),
    ("trailer_brand", _trailer_brand),
    ("trailer_plate", _trailer_plate),
    ("trailer_color", _trailer_color),
    ("trailer_year", _trailer_year),
    ("has_tractor_color", _has_tractor_color),
    ("has_tractor_year", _has_tractor_year),
    ("has_trailer_color", _has_trailer_color),
    ("has_trailer_year", _has_trailer_year),
    ("cargo_count", _cargo_count),
    # Динамическое семейство car_1_brand … car_N_* — возвращает словарь.
    ("cars", _car_replacements),
)


# ─────────────────────────────────────────────────────────────
# Группа 6. Маршрут (17 полей)
# ─────────────────────────────────────────────────────────────


def _loading_block(ctx: FieldContext) -> str:
    return _build_points_block(
        ctx.loadings, "Погрузка", ctx.vehicles, "loading_index"
    )


def _unloading_block(ctx: FieldContext) -> str:
    return _build_points_block(
        ctx.unloadings, "Выгрузка", ctx.vehicles, "unloading_index"
    )


def _loading_table_marker(ctx: FieldContext) -> str:
    return LOADING_TABLE_PLACEHOLDER


def _unloading_table_marker(ctx: FieldContext) -> str:
    return UNLOADING_TABLE_PLACEHOLDER


def _loading_address(ctx: FieldContext) -> Any:
    if ctx.loadings:
        return ctx.loadings[0].get("address", "")
    return ""


def _loading_date(ctx: FieldContext) -> str:
    if ctx.loadings:
        return format_date_dot(ctx.loadings[0].get("date", ""))
    return ""


def _loading_time_window(ctx: FieldContext) -> Any:
    if ctx.loadings:
        return ctx.loadings[0].get("time_window", "")
    return ""


def _unloading_address_1(ctx: FieldContext) -> Any:
    return ctx.unloadings[0].get("address", "") if len(ctx.unloadings) > 0 else ""


def _unloading_address_2(ctx: FieldContext) -> Any:
    return ctx.unloadings[1].get("address", "") if len(ctx.unloadings) > 1 else ""


def _unloading_date(ctx: FieldContext) -> str:
    if ctx.unloadings:
        return format_date_dot(ctx.unloadings[-1].get("date", ""))
    return ""


def _unloading_time_window(ctx: FieldContext) -> Any:
    if ctx.unloadings:
        return ctx.unloadings[-1].get("time_window", "")
    return ""


def _route(ctx: FieldContext) -> Any:
    return ctx.contract.get("route", "")


def _loading_plan_date(ctx: FieldContext) -> str:
    return format_date_full(ctx.contract.get("loading_plan_date", ""))


def _unloading_plan_date(ctx: FieldContext) -> str:
    return format_date_full(ctx.contract.get("unloading_plan_date", ""))


def _loading_plan_time_from(ctx: FieldContext) -> Any:
    return ctx.contract.get("loading_plan_time_from", "")


def _loading_plan_time_to(ctx: FieldContext) -> Any:
    return ctx.contract.get("loading_plan_time_to", "")


def _loading_plan_time_full(ctx: FieldContext) -> str:
    time_from = ctx.contract.get("loading_plan_time_from", "")
    time_to = ctx.contract.get("loading_plan_time_to", "")
    if time_from and time_to:
        return f"с {time_from} по {time_to}"
    return ""


ROUTE_FIELDS: FieldTable = (
    ("loading_block", _loading_block),
    ("unloading_block", _unloading_block),
    ("LOADING_TABLE_HERE", _loading_table_marker),
    ("UNLOADING_TABLE_HERE", _unloading_table_marker),
    ("loading_address", _loading_address),
    ("loading_date", _loading_date),
    ("loading_time_window", _loading_time_window),
    ("unloading_address_1", _unloading_address_1),
    ("unloading_address_2", _unloading_address_2),
    ("unloading_date", _unloading_date),
    ("unloading_time_window", _unloading_time_window),
    ("route", _route),
    ("loading_plan_date", _loading_plan_date),
    ("unloading_plan_date", _unloading_plan_date),
    ("loading_plan_time_from", _loading_plan_time_from),
    ("loading_plan_time_to", _loading_plan_time_to),
    ("loading_plan_time_full", _loading_plan_time_full),
)


# ─────────────────────────────────────────────────────────────
# Группа 7. Цена (26 полей)
# ─────────────────────────────────────────────────────────────


def _sum_wo_nds(ctx: FieldContext) -> str:
    return ctx.price_facts.sum_wo_nds_text


def _sum_wo_nds_words(ctx: FieldContext) -> str:
    return ctx.price_facts.sum_wo_nds_words


def _sum_total(ctx: FieldContext) -> str:
    return ctx.price_facts.sum_total_text


def _sum_total_words(ctx: FieldContext) -> str:
    return ctx.price_facts.sum_total_words


def _sum_nds(ctx: FieldContext) -> str:
    return ctx.price_facts.sum_nds_text


def _sum_nds_words(ctx: FieldContext) -> str:
    return ctx.price_facts.sum_nds_words


def _nds_text(ctx: FieldContext) -> str:
    return ctx.price_facts.nds_text


def _sum_wo_vat(ctx: FieldContext) -> str:
    return ctx.price_facts.sum_wo_nds_text


def _sum_wo_vat_words(ctx: FieldContext) -> str:
    return ctx.price_facts.sum_wo_nds_words


def _sum_vat(ctx: FieldContext) -> str:
    return ctx.price_facts.sum_nds_text


def _sum_vat_words(ctx: FieldContext) -> str:
    return ctx.price_facts.sum_nds_words


def _price_without_vat_words(ctx: FieldContext) -> str:
    return ctx.price_facts.sum_wo_nds_words


def _price_with_vat_words(ctx: FieldContext) -> str:
    return ctx.price_facts.sum_total_words


def _nds_status_text(ctx: FieldContext) -> str:
    return ctx.vat_facts.nds_status_text


def _vat_rate(ctx: FieldContext) -> str:
    return ctx.price_facts.vat_rate_label


def _is_vat_free(ctx: FieldContext) -> bool:
    return bool(ctx.vat_facts.is_free)


def _split_value(ctx: FieldContext, key: str) -> Any:
    return ctx.price_facts.split[key]


def _has_prepayment(ctx: FieldContext) -> Any:
    return _split_value(ctx, "has_prepayment")


def _prepayment_amount(ctx: FieldContext) -> Any:
    return _split_value(ctx, "prepayment_amount")


def _prepayment_amount_words(ctx: FieldContext) -> Any:
    return _split_value(ctx, "prepayment_amount_words")


def _prepayment_percent(ctx: FieldContext) -> Any:
    return _split_value(ctx, "prepayment_percent")


def _balance_amount(ctx: FieldContext) -> Any:
    return _split_value(ctx, "balance_amount")


def _balance_amount_words(ctx: FieldContext) -> Any:
    return _split_value(ctx, "balance_amount_words")


def _balance_percent(ctx: FieldContext) -> Any:
    return _split_value(ctx, "balance_percent")


def _payment_days(ctx: FieldContext) -> str:
    return ctx.price_facts.payment_days


def _payment_days_words(ctx: FieldContext) -> str:
    return ctx.price_facts.payment_days_words


def _penalty_rate(ctx: FieldContext) -> str:
    return PENALTY_RATE


PRICE_FIELDS: FieldTable = (
    ("sum_wo_nds", _sum_wo_nds),
    ("sum_wo_nds_words", _sum_wo_nds_words),
    ("sum_total", _sum_total),
    ("sum_total_words", _sum_total_words),
    ("sum_nds", _sum_nds),
    ("sum_nds_words", _sum_nds_words),
    ("nds_text", _nds_text),
    ("sum_wo_vat", _sum_wo_vat),
    ("sum_wo_vat_words", _sum_wo_vat_words),
    ("sum_vat", _sum_vat),
    ("sum_vat_words", _sum_vat_words),
    ("price_without_vat_words", _price_without_vat_words),
    ("price_with_vat_words", _price_with_vat_words),
    ("nds_status_text", _nds_status_text),
    ("vat_rate", _vat_rate),
    ("is_vat_free", _is_vat_free),
    ("has_prepayment", _has_prepayment),
    ("prepayment_amount", _prepayment_amount),
    ("prepayment_amount_words", _prepayment_amount_words),
    ("prepayment_percent", _prepayment_percent),
    ("balance_amount", _balance_amount),
    ("balance_amount_words", _balance_amount_words),
    ("balance_percent", _balance_percent),
    ("payment_days", _payment_days),
    ("payment_days_words", _payment_days_words),
    ("penalty_rate", _penalty_rate),
)


# ─────────────────────────────────────────────────────────────
# 7 групп и сборка карты замен
# ─────────────────────────────────────────────────────────────

FIELD_GROUPS: tuple[FieldTable, ...] = (
    CONTRACT_FIELDS,
    CARRIER_FIELDS,
    CUSTOMER_FIELDS,
    DRIVER_FIELDS,
    VEHICLE_FIELDS,
    ROUTE_FIELDS,
    PRICE_FIELDS,
)


def _flatten_replacements(replacements: dict[str, Any]) -> None:
    """Схлопывает переносы/табуляции/двойные пробелы (кроме multi-line блоков)."""
    for name, value in replacements.items():
        if name in MULTILINE_PLACEHOLDERS:
            continue
        if not isinstance(value, str) or not value:
            continue
        if re.search(r"[\r\n\t]|\s{2,}", value):
            replacements[name] = _single_line(value)


def evaluate_table(table: FieldTable, context: FieldContext) -> dict[str, Any]:
    """Значения одной группы: пара (ключ, функция) → ключ → результат."""
    values: dict[str, Any] = {}
    for key, function in table:
        value = function(context)
        if isinstance(value, Mapping):
            values.update(value)
        else:
            values[key] = value
    return values


def collect_replacements(
    context: FieldContext, *, flatten: bool = True
) -> dict[str, Any]:
    """
    Полная карта замен по 7 таблицам (эквивалент старой `_build_replacements_map`).

    `flatten=False` — сырые значения групп (удобно для точечных проверок).
    """
    replacements: dict[str, Any] = {}
    for table in FIELD_GROUPS:
        replacements.update(evaluate_table(table, context))
    if flatten:
        _flatten_replacements(replacements)
    return replacements


__all__ = [
    "CARRIER_FIELDS",
    "CONTRACT_FIELDS",
    "CUSTOMER_FIELDS",
    "DRIVER_FIELDS",
    "FIELD_GROUPS",
    "GROUP_TITLES",
    "MULTILINE_PLACEHOLDERS",
    "NON_CARGO_VEHICLE_TYPES",
    "PRICE_FIELDS",
    "ROUTE_FIELDS",
    "TEMPLATE_VEHICLE_ROWS",
    "VEHICLE_FIELDS",
    "FieldContext",
    "FieldFn",
    "FieldTable",
    "build_context",
    "collect_replacements",
    "evaluate_table",
]
