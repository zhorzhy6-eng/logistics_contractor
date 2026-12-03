#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
План импорта: что именно попадёт в форму из таблицы Excel.

Модуль сводит вместе три части — чтение (`reader.py`), роли колонок
(`columns.py`) и справочник адресов (`points.py`) — и отдаёт ОДИН объект
`ImportPlan`. Диалог предпросмотра показывает его, а перенос в форму делает
`ui/table_import_apply.py`: разбор и заполнение формы не знают друг о друге.

Что в плане
-----------
  * `vehicles` — строки таблицы ТС: VIN, марка/модель и НОМЕРА точек
    (1..N), а не адреса. Номера — потому что вкладка «Перевозимые авто»
    выбирает точку списком из вкладки «Договор»; так же работает
    распознавание, и так же данные переживают сохранение договора;
  * `loadings` / `unloadings` — УНИКАЛЬНЫЕ точки маршрута в порядке
    появления: 12 машин на одного дилера дают одну точку выгрузки, а не 12;
  * `route` — «Чехов, Клин - Краснодар, Тахтамукай» (см. `route.py`);
  * `problems` — что не получилось, человеческим языком, для диалога.

Почему «одна точка на адрес»
----------------------------
Бланк договора печатает таблицу точек маршрута, а машина ссылается на номер
пункта. Дубли точек в бланке — это дубли строк с одинаковым адресом, чего
оператор не делает. Поэтому точки схлопываются по найденному адресу.

Устойчивость к «грязным» файлам
-------------------------------
  * VIN ищется и не в своей колонке: в файле «Новая таблица (6).xlsx» первая
    строка сдвинута на колонку, и VIN там оказался в соседней графе;
  * если в колонке выгрузки стоит НЕ адрес (наименование салона), адрес
    ищется правее — в той же строке;
  * если марка «слиплась» с VIN, VIN из марки выбрасывается.
Каждый такой случай попадает в `problems` — оператор видит его в диалоге.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from services.table_import.columns import (
    ROLE_DATE,
    ROLE_LOADING,
    ROLE_MODEL,
    ROLE_TRIM,
    ROLE_UNLOADING,
    ROLE_VIN,
    is_date,
    is_model_like,
    is_place,
    is_vin,
)
from services.table_import.points import (
    HOW_NOT_FOUND,
    POINT_LOADING,
    POINT_UNLOADING,
    DirectoryRecord,
    ResolvedPoint,
    resolve_point,
)
from services.table_import.reader import Sheet
from services.table_import.route import build_route

logger = logging.getLogger("services.table_import.plan")

#: Порог, после которого «похожая» точка считается ненадёжной (для диалога).
POINT_CONFIDENT = 0.75

#: Ключи точки, которые ждёт вкладка «Договор» (fill_data).
POINT_KEYS = ("name", "address", "date", "time_window")


@dataclass(frozen=True)
class PointRow:
    """Точка маршрута плана: что кладём в таблицу погрузок или выгрузок."""

    raw: str
    address: str
    name: str = ""
    city: str = ""
    date: str = ""
    time_window: str = ""
    how: str = HOW_NOT_FOUND
    score: float = 0.0
    record_id: Any = None

    @property
    def found(self) -> bool:
        """Точка найдена в справочнике адресов."""
        return self.how != HOW_NOT_FOUND

    @property
    def confident(self) -> bool:
        """Совпадение надёжное — можно не перепроверять."""
        return self.found and self.score >= POINT_CONFIDENT

    def as_dict(self) -> Dict[str, str]:
        """Словарь для `ContractTab.fill_data` (name/address/date/time_window)."""
        return {
            "name": self.name,
            "address": self.address,
            "date": self.date,
            "time_window": self.time_window,
        }


@dataclass(frozen=True)
class VehicleRow:
    """Строка таблицы ТС плана."""

    vin: str
    brand_model: str = ""
    loading_index: int = 0
    unloading_index: int = 0
    warnings: Tuple[str, ...] = ()

    def as_dict(self) -> Dict[str, Any]:
        """Словарь для `VehiclesTab.fill_data` (ключи полей вкладки)."""
        return {
            "vin": self.vin,
            "brand_model": self.brand_model,
            "loading_index": self.loading_index,
            "unloading_index": self.unloading_index,
        }


@dataclass(frozen=True)
class ImportPlan:
    """Всё, что импорт собирается перенести в форму."""

    source: str
    signature: str = ""
    roles: Mapping[str, int] = field(default_factory=dict)
    layout_known: bool = False
    layout_title: str = ""
    vehicles: Tuple[VehicleRow, ...] = ()
    loadings: Tuple[PointRow, ...] = ()
    unloadings: Tuple[PointRow, ...] = ()
    route: str = ""
    problems: Tuple[str, ...] = ()
    rows_total: int = 0
    rows_skipped: int = 0

    @property
    def is_empty(self) -> bool:
        """В плане нет ни одной машины — переносить нечего."""
        return not self.vehicles

    def point_count(self) -> int:
        return len(self.loadings) + len(self.unloadings)

    def vehicle_count(self) -> int:
        return len(self.vehicles)

    def unresolved_points(self) -> Tuple[PointRow, ...]:
        """Точки, которых нет в справочнике (показываются с предупреждением)."""
        return tuple(point for point in (*self.loadings, *self.unloadings)
                     if not point.found)


class _PointCollector:
    """
    Копилка уникальных точек: адрес → точка, номер для ссылки из машины.

    Один и тот же склад может прийти в файле по-разному («Chekhov 1 …» и
    полный адрес) — после поиска в справочнике оба дают один адрес, значит и
    одна точка. Порядок — по первому появлению в файле.
    """

    def __init__(self) -> None:
        self.points: List[PointRow] = []
        self._index: Dict[str, int] = {}

    def add(self, resolved: ResolvedPoint, date: str = "") -> int:
        key = _point_key(resolved)
        if key in self._index:
            position = self._index[key]
            if date and not self.points[position].date:
                self.points[position] = _replace_date(self.points[position], date)
            return position + 1

        point = PointRow(
            raw=resolved.raw,
            address=resolved.address_or_raw,
            name=resolved.name,
            city=resolved.city,
            date=date,
            how=resolved.how,
            score=resolved.score,
            record_id=resolved.record_id,
        )
        self.points.append(point)
        self._index[key] = len(self.points) - 1
        return len(self.points)


def _replace_date(point: PointRow, date: str) -> PointRow:
    """Копия точки с датой (дата приходит из первой строки с этой точкой)."""
    return PointRow(
        raw=point.raw,
        address=point.address,
        name=point.name,
        city=point.city,
        date=date,
        time_window=point.time_window,
        how=point.how,
        score=point.score,
        record_id=point.record_id,
    )


def _point_key(resolved: ResolvedPoint) -> str:
    """Ключ уникальности точки: найденный адрес или исходное значение."""
    text = resolved.address_or_raw or resolved.raw
    return " ".join(str(text).casefold().split())


def _cell(row: Sequence[str], index: Optional[int]) -> str:
    """Значение ячейки строки по номеру колонки (пусто, если колонки нет)."""
    if index is None or index < 0 or index >= len(row):
        return ""
    return row[index]


def _find_in_row(row: Sequence[str], roles: Mapping[str, int],
                 wanted: str, start: int = 0,
                 exclude: Sequence[str] = ()) -> int:
    """
    Ищет в строке подходящую ячейку, начиная с колонки `start`.

    Нужно для «сдвинутых» строк: в файле «Новая таблица (6).xlsx» первая
    строка сдвинута, и в колонке выгрузки стоит наименование салона, а адрес
    лежит правее. Возвращает номер колонки или -1.
    """
    skipped = {str(value).strip() for value in exclude if value}
    for index in range(max(0, start), len(row)):
        value = str(row[index] or "").strip()
        if not value or value in skipped:
            continue
        if wanted == "vin" and is_vin(value):
            return index
        if wanted == "place" and is_place(value):
            return index
    return -1


def _brand_model(row: Sequence[str], roles: Mapping[str, int],
                 vin: str) -> str:
    """
    Марка/модель строкой: «GS8IIFL GX Premium».

    Так это поле уже заполняется в базе (`vehicles.brand_model` = «S9 SX
    Premium», «VOTOUR V5»), поэтому импорт повторяет практику: колонка модели
    плюс колонка комплектации через пробел.

    Мусор отбрасывается: значение, которое само является VIN, госномером,
    адресом, датой или юрлицом, в марку не попадает (в сдвинутой строке
    файла (6) на месте комплектации стоял VIN).
    """
    parts: List[str] = []
    for role in (ROLE_MODEL, ROLE_TRIM):
        value = _cell(row, roles.get(role)).strip()
        if not value or value == vin:
            continue
        if not is_model_like(value):
            continue
        parts.append(value)
    return " ".join(parts)


def _date_of(row: Sequence[str], roles: Mapping[str, int]) -> str:
    """Дата из колонки «Дата» (только если это действительно дата)."""
    value = _cell(row, roles.get(ROLE_DATE)).strip()
    return value if is_date(value) else ""


def build_plan(sheet: Sheet, roles: Mapping[str, int],
               directory: Sequence[DirectoryRecord],
               *, signature: str = "", layout_known: bool = False,
               layout_title: str = "",
               existing_vins: Iterable[str] = ()) -> ImportPlan:
    """
    Строит план импорта из прочитанного листа и ролей колонок.

    :param sheet: прочитанная таблица (см. `reader.read_xlsx`);
    :param roles: {роль: номер колонки} — из `columns.detect_roles` или из
        сохранённой раскладки (тогда `layout_known=True`);
    :param directory: записи справочника адресов;
    :param signature: подпись раскладки (для журнала и сохранения);
    :param layout_known: роли взяты из сохранённой раскладки, а не угаданы;
    :param existing_vins: VIN, которые уже есть в форме — попадут в замечания.
    """
    problems: List[str] = []
    roles = dict(roles or {})

    if ROLE_VIN not in roles:
        logger.warning("Импорт таблицы: колонка VIN не найдена — разбор остановлен")
        return ImportPlan(
            source=sheet.source,
            signature=signature,
            roles=roles,
            layout_known=layout_known,
            layout_title=layout_title,
            rows_total=sheet.height,
            problems=(
                "Не удалось найти колонку с VIN — в файле нет 17-символьных "
                "номеров. Проверьте, что выбран файл с перевозимыми машинами.",
            ),
        )

    loadings = _PointCollector()
    unloadings = _PointCollector()
    vehicles: List[VehicleRow] = []
    repeated_vins: Dict[str, int] = {}
    no_brand = 0
    shifted_vin = 0
    shifted_loading = 0
    shifted_unloading = 0

    loading_column = roles.get(ROLE_LOADING, -1)
    unloading_column = roles.get(ROLE_UNLOADING, -1)
    vin_column = roles[ROLE_VIN]

    for row in sheet.rows:
        vin = _cell(row, vin_column).strip().upper()
        if not is_vin(vin):
            found = _find_in_row(row, roles, "vin")
            vin = (row[found].strip().upper() if found >= 0 else "")
            if vin:
                shifted_vin += 1
        if not is_vin(vin):
            continue

        warnings: List[str] = []
        repeated_vins[vin] = repeated_vins.get(vin, 0) + 1

        brand_model = _brand_model(row, roles, vin)
        if not brand_model:
            no_brand += 1
            warnings.append("марка/модель не определена")

        date = _date_of(row, roles)

        # ── Погрузка ──
        loading_raw = _cell(row, loading_column).strip()
        if not is_place(loading_raw):
            found = _find_in_row(row, roles, "place", start=max(0, loading_column))
            if found >= 0 and found != loading_column:
                loading_raw = row[found].strip()
                shifted_loading += 1
                warnings.append("погрузка взята из соседней колонки")
            elif found < 0:
                loading_raw = ""

        # ── Выгрузка ──
        unloading_raw = _cell(row, unloading_column).strip()
        if not is_place(unloading_raw):
            start = max(0, unloading_column if unloading_column >= 0
                        else loading_column + 1)
            found = _find_in_row(row, roles, "place", start=start,
                                 exclude=[loading_raw])
            if found < 0:
                found = _find_in_row(row, roles, "place", start=0,
                                     exclude=[loading_raw])
            if found >= 0:
                unloading_raw = row[found].strip()
                shifted_unloading += 1
                warnings.append("выгрузка взята из соседней колонки")
            else:
                unloading_raw = ""

        loading_point = resolve_point(loading_raw, directory, POINT_LOADING)
        unloading_point = resolve_point(unloading_raw, directory, POINT_UNLOADING)
        if loading_point.raw and unloading_point.raw \
                and _point_key(loading_point) == _point_key(unloading_point):
            warnings.append("погрузка и выгрузка совпали")
        if loading_point.raw and not loading_point.found:
            warnings.append("погрузка не найдена в справочнике")
        if unloading_point.raw and not unloading_point.found:
            warnings.append("выгрузка не найдена в справочнике")

        loading_index = loadings.add(loading_point, date) if loading_point.raw else 0
        unloading_index = (unloadings.add(unloading_point)
                           if unloading_point.raw else 0)

        vehicles.append(VehicleRow(
            vin=vin,
            brand_model=brand_model,
            loading_index=loading_index,
            unloading_index=unloading_index,
            warnings=tuple(warnings),
        ))

    rows_skipped = sheet.height - len(vehicles)
    if rows_skipped:
        problems.append(
            f"Пропущено строк без VIN: {rows_skipped} (машина без VIN не "
            f"переносится)."
        )
    if shifted_vin:
        problems.append(
            f"VIN найден в другой колонке: {shifted_vin} строк — похоже, "
            f"в файле сдвинута раскладка. Проверьте эти строки."
        )
    if shifted_loading:
        problems.append(
            f"Погрузка взята из соседней колонки: {shifted_loading} строк."
        )
    if shifted_unloading:
        problems.append(
            f"Выгрузка взята из соседней колонки: {shifted_unloading} строк."
        )

    repeated = [vin for vin, count in repeated_vins.items() if count > 1]
    if repeated:
        problems.append(
            f"VIN повторяется в файле: {len(repeated)} — в таблицу попали все "
            f"строки, проверьте, нет ли лишних."
        )

    known = {str(vin).strip().upper() for vin in existing_vins if str(vin).strip()}
    already = [vehicle.vin for vehicle in vehicles if vehicle.vin in known]
    if already:
        problems.append(
            f"VIN уже есть в форме: {len(already)} — при добавлении получатся "
            f"дубли."
        )

    if no_brand:
        problems.append(f"Марка/модель не определена: {no_brand} строк.")

    unresolved_loading = [point for point in loadings.points if not point.found]
    unresolved_unloading = [point for point in unloadings.points if not point.found]
    if unresolved_loading:
        problems.append(
            "Погрузок нет в справочнике: "
            + _list_points(unresolved_loading)
        )
    if unresolved_unloading:
        problems.append(
            "Выгрузок нет в справочнике: "
            + _list_points(unresolved_unloading)
        )
    if not loadings.points:
        problems.append("Место погрузки в файле не найдено.")
    if not unloadings.points:
        problems.append("Место выгрузки в файле не найдено.")

    route = build_route(
        [point.city for point in loadings.points],
        [point.city for point in unloadings.points],
    )

    plan = ImportPlan(
        source=sheet.source,
        signature=signature,
        roles=roles,
        layout_known=layout_known,
        layout_title=layout_title,
        vehicles=tuple(vehicles),
        loadings=tuple(loadings.points),
        unloadings=tuple(unloadings.points),
        route=route,
        problems=tuple(problems),
        rows_total=sheet.height,
        rows_skipped=rows_skipped,
    )
    logger.info(
        "План импорта: машин=%s, погрузок=%s, выгрузок=%s, замечаний=%s, "
        "раскладка=%s",
        len(plan.vehicles), len(plan.loadings), len(plan.unloadings),
        len(plan.problems), "сохранённая" if layout_known else "определена",
    )
    return plan


def _list_points(points: Sequence[PointRow], limit: int = 5) -> str:
    """Перечень точек для замечания, без персональных данных."""
    shown = [f"«{point.raw[:60]}»" for point in points[:limit]]
    tail = f" и ещё {len(points) - limit}" if len(points) > limit else ""
    return ", ".join(shown) + tail


__all__ = [
    "ImportPlan",
    "POINT_CONFIDENT",
    "POINT_KEYS",
    "PointRow",
    "VehicleRow",
    "build_plan",
]
