#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Подписи точек маршрута для окна ЭТрН (PLAN-A, S1.4).

Вынесены из `ui/etrn_dialog.py`: чистые функции без Qt — их используют
блоки формы и окно; тесты импортируют их из `ui.etrn_dialog` (реэкспорт).
"""

import re
from typing import Any, Dict

#: Префикс «Погрузка 2 — » приходит из импорта заявок и дублирует заголовок.
_POINT_PREFIX = re.compile(
    r"^\s*(погрузка|выгрузка)\s*\d+\s*[—-]\s*", re.IGNORECASE,
)


def _clean_point_address(address: Any) -> str:
    """Адрес точки без служебного префикса «Погрузка N — »."""
    value = str(address or "").strip()
    if not value:
        return "—"
    return _POINT_PREFIX.sub("", value).strip() or value


def _short_city(point: Dict[str, Any]) -> str:
    """Короткая подпись точки: город (или начало адреса) для списка."""
    address = _clean_point_address(point.get("address") if point else "")
    if address == "—":
        return "адрес не указан"
    match = re.search(
        r"(?:^|,\s*)(?:г\.|город)\s+([^,]+)", address, re.IGNORECASE,
    )
    if match:
        return match.group(1).strip()[:30]
    parts = [part.strip() for part in address.split(",") if part.strip()]
    return parts[-1][:30] if parts else address[:30]


__all__ = ["_clean_point_address", "_short_city"]
