# -*- coding: utf-8 -*-
"""
Блок «стоимость и НДС» для сборщиков данных всех типов.

Зачем отдельный модуль
----------------------
Правила НДС уже были в ядре (`core/data/vat.py`), но СБОРКА блока цен
дублировалась: у «Разовой аренды» свой `_build_price` на ~90 строк
(разбор ставки, «НДС в том числе», восстановление итога из старой базы,
срок оплаты), у «Экспедиторства» — своя арифметика в вкладке «Договор».
Из-за этого одно и то же правило проверялось по-разному: ставка «20%» из
старых данных, нулевой итог, число больше 100 в поле ставки.

Модуль — часть ядра: ни Qt, ни форм, ни шаблонов не знает. На вход —
значения с вкладки (сумма, ставка, срок), на выход — словарь contract
с едиными ключами (`vat_rate`, `vat_rate_num`, `price_with_vat`,
`price_without_vat`, `vat_amount`, исторические `sum_*`), которые читают
генераторы, валидаторы и база.

Правило сумм — «НДС В ТОМ ЧИСЛЕ»: главная величина — ИТОГ договора,
база без НДС и налог выводятся из него (`core/data/vat.py::compute_vat`).
Итога нет, а есть только старая база — итог восстанавливается умножением
на (1 + ставка/100), как считалось до перехода на «НДС в том числе».
"""

import math
import re
from typing import Any, Dict, Optional, Tuple

from core.data.vat import (
    DEFAULT_VAT_RATE,
    VAT_FREE,
    compute_vat,
    normalize_vat_rate,
    total_from_base,
    vat_rate_number,
)

__all__ = [
    "MAX_VAT_RATE",
    "build_price_block",
    "format_rate",
    "prepayment_values",
    "payment_days",
    "rate_number",
    "resolve_rate",
    "to_float",
]

#: Ставка больше 100 % ставкой быть не может: в поле «Ставка НДС» это
#: скорее сумма, случайно введённая не туда. Такое значение не разбираем.
MAX_VAT_RATE = 100.0


def _parse_float(value: Any) -> Optional[float]:
    """
    Разобрать значение в float, НЕ отбрасывая «nan»/«inf».

    Внутренний шаг `to_float`: нужен там, где важно отличить нефинитное
    число от неразобранной строки (например, в `payment_days`, чтобы
    регулярка не вытащила «1» из «1e309»).
    """
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)

    text = (
        str(value)
        .strip()
        .replace("%", "")
        .replace("\u00a0", "")
        .replace(" ", "")
    )
    if not text:
        return None

    text = text.replace(",", ".")
    if text.count(".") > 1:
        # Больше одной точки: «1.234.567» — разделители тысяч, последнюю
        # группу из трёх цифр тоже считаем тысячным разрядом. «1.234.56»
        # (последняя группа не из трёх) читается как десятичная дробь.
        head, _, tail = text.rpartition(".")
        if len(tail) == 3:
            text = text.replace(".", "")
        else:
            text = head.replace(".", "") + "." + tail

    try:
        return float(text)
    except ValueError:
        return None


def to_float(value: Any, default: Optional[float] = None) -> Optional[float]:
    """
    Число из значения любого вида: «221 099,18», «1 500», 300.0.

    Пробелы (в том числе неразрывные) и знак процента убираются; запятая —
    десятичный разделитель; точки как разделители тысяч («1.234.567»)
    склеиваются обратно. Не разобралось — `default`; «nan»/«inf» — не
    число, а мусор, поэтому тоже `default`.
    """
    number = _parse_float(value)
    if number is None or not math.isfinite(number):
        return default
    return number


def rate_number(value: Any) -> Optional[float]:
    """
    Ставка НДС числом 0…100 или None, если это не ставка.

    None — не «ноль»: ноль это законная ставка (0%), а мусор в поле ставки
    должен уступать место строке `vat_rate` или ставке по умолчанию.
    """
    number = to_float(value)
    if number is None or number < 0 or number > MAX_VAT_RATE:
        return None
    return number


def format_rate(number: float) -> str:
    """Ставка строкой, как в бланке: 22.0 → «22%», 7.5 → «7.5%»."""
    value = float(number)
    if value.is_integer():
        return f"{value:.0f}%"
    return f"{value:g}%"


def resolve_rate(
    vat_rate: Any = None,
    vat_rate_num: Any = None,
    default: str = DEFAULT_VAT_RATE,
) -> Tuple[str, float]:
    """
    Ставка НДС: (подпись для бланка, число для расчёта).

    Порядок источников — как у распознавания и формы: валидная строка
    `vat_rate` («22%», «Без НДС») важнее числа — число для расчёта берётся
    из неё же (`vat_rate_number`), даже если `vat_rate_num` противоречит.
    Число — запасной источник, когда строки нет или она вне списка ставок
    (`normalize_vat_rate` вернул «»); пусто — ставка по умолчанию.
    """
    label = normalize_vat_rate(vat_rate)
    if label:
        # Подпись и число для расчёта — из одной строки: иначе НДС и суммы
        # считались бы по чужой ставке, а в бланке печаталась бы эта.
        return label, vat_rate_number(label)

    number = rate_number(vat_rate_num)
    if number is None:
        number = vat_rate_number(default)
        # Ставка по умолчанию — тоже подпись: «Без НДС» нельзя печатать как
        # «0%» (это разные значения в бланке), поэтому известную метку
        # сохраняем, а из числа собираем подпись только для неизвестной.
        default_label = normalize_vat_rate(default)
        if default_label:
            return default_label, number
    return format_rate(number), number


def payment_days(value: Any) -> Optional[int]:
    """
    Срок оплаты целым числом банковских дней: 45, «45», «45 дн.» → 45.

    Ноль, отрицательное значение и мусор — None: в бланке печатается число
    банковских дней, и ноль там смысла не имеет; о незаполненном сроке
    скажет валидатор.
    """
    number = to_float(value)
    if number is None:
        # «nan», «inf», «1e309» — нефинитное число, а не «45 дн.»: to_float
        # его уже отбросил, и регулярка не должна вытаскивать оттуда цифры.
        raw = _parse_float(value)
        if raw is not None and not math.isfinite(raw):
            return None
        # «45 дн.», «45 дней», «оплата 45» — берём первое число из строки:
        # единицы измерения в поле срока не мешают.
        match = re.search(r"\d+(?:[.,]\d+)?", str(value or ""))
        if match is None:
            return None
        number = to_float(match.group(0))

    if number is None:
        return None
    days = int(number)
    return days if days > 0 else None


def prepayment_values(
    total: Any,
    amount: Any = None,
    percent: Any = None,
) -> Tuple[float, float]:
    """
    Предоплата: (сумма, процент) — что задано, то и главное.

    Оператор называет либо сумму, либо процент; второе значение считается
    от ИТОГА договора. Нет ни того ни другого — (0.0, 0.0).
    """
    prepay = max(to_float(amount) or 0.0, 0.0)
    share = max(to_float(percent) or 0.0, 0.0)
    total_number = to_float(total) or 0.0

    if prepay <= 0 and share > 0 and total_number > 0:
        prepay = round(total_number * share / 100.0, 2)
    if share <= 0 and prepay > 0 and total_number > 0:
        share = round(prepay / total_number * 100.0, 2)

    return round(prepay, 2), round(share, 2)


def build_price_block(
    *,
    total: Any = None,
    base: Any = None,
    vat_rate: Any = None,
    vat_rate_num: Any = None,
    single_sum: bool = False,
    zero_is_value: bool = False,
    days: Any = None,
    special_conditions: Any = "",
    prepayment_amount: Any = None,
    prepayment_percent: Any = None,
) -> Dict[str, Any]:
    """
    Блок contract: ставка, суммы и срок оплаты.

    :param total: итог договора (главная величина, «НДС в том числе»);
    :param base: база без НДС — для старых записей, где итога ещё нет;
    :param single_sum: True у варианта «без НДС» — в документе ОДНА сумма,
        ставка нулевая, исторические `sum_wo_vat`/`sum_vat` не печатаются;
    :param zero_is_value: True для формы: ноль в поле итога — значение
        (суммы 0.00), а не «не заполнено»; у сборщиков из старых записей
        ноль означает «нет данных»;
    :param days: срок оплаты в банковских днях (0/мусор — не пишется);
    :param special_conditions: особые условия (печатаются в договоре).
    """
    label, number = resolve_rate(vat_rate, vat_rate_num)
    total_number = to_float(total)
    base_number = to_float(base)

    contract: Dict[str, Any] = {}

    if single_sum:
        # НДС не облагается: одна сумма, ставки в бланке нет.
        amount = total_number if total_number is not None else base_number
        if amount is not None and (amount > 0 or zero_is_value):
            vat = compute_vat(amount, VAT_FREE)
            contract["price_without_vat"] = vat["sum_wo_nds"]
            contract["price_with_vat"] = vat["sum_total"]
            contract["vat_amount"] = vat["sum_nds"]
            contract["sum_total"] = vat["sum_total"]
        contract["vat_rate"] = format_rate(0.0)
        contract["vat_rate_num"] = 0.0
        _append_common(contract, days, special_conditions)
        _append_prepayment(
            contract,
            total=contract.get("price_with_vat"),
            amount=prepayment_amount,
            percent=prepayment_percent,
        )
        return contract

    if total_number is not None and (total_number > 0 or zero_is_value):
        amount = total_number
    elif base_number is not None and base_number > 0:
        amount = total_from_base(base_number, number)
    else:
        amount = None

    if amount is not None:
        vat = compute_vat(amount, number)
        contract["price_without_vat"] = vat["sum_wo_nds"]
        contract["price_with_vat"] = vat["sum_total"]
        contract["vat_amount"] = vat["sum_nds"]
        contract["sum_total"] = vat["sum_total"]
        contract["sum_wo_vat"] = vat["sum_wo_nds"]
        contract["sum_vat"] = vat["sum_nds"]

    contract["vat_rate"] = label
    contract["vat_rate_num"] = number

    _append_common(contract, days, special_conditions)
    _append_prepayment(
        contract,
        total=contract.get("price_with_vat"),
        amount=prepayment_amount,
        percent=prepayment_percent,
    )
    return contract


def _append_prepayment(contract: Dict[str, Any], *, total: Any,
                       amount: Any, percent: Any) -> None:
    """Сумма и процент предоплаты: пишутся, только если предоплата есть."""
    prepay, share = prepayment_values(total, amount, percent)
    if prepay <= 0 and share <= 0:
        return
    contract["prepayment_amount"] = prepay
    contract["prepayment_percent"] = share


def _append_common(contract: Dict[str, Any], days: Any,
                   special_conditions: Any) -> None:
    """Срок оплаты и особые условия — общие для обеих ветвей (с НДС/без)."""
    parsed_days = payment_days(days)
    if parsed_days is not None:
        contract["payment_days"] = parsed_days

    text = str(special_conditions or "").strip()
    if text:
        contract["special_conditions"] = text
