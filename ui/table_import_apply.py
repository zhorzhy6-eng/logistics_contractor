#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Перенос плана импорта таблицы в форму (вкладки «Договор» и «Перевозимые авто»).

Почему отдельный модуль
-----------------------
Разбор файла (`services/table_import`) не знает про Qt, а диалог не должен
знать, как устроены вкладки. Здесь — единственное место, где план встречается
с живой формой. Функция `apply_import_plan` проверяема на «окне-заглушке»:
достаточно двух объектов с методами вкладок.

Окна бывают разные (10.12.2026)
-------------------------------
Импорт один для всех типов: в Экспедиторстве он переносит план во вкладки
«Договор» и «Перевозимые авто», в «Разовой аренде» — в секцию маршрута
вкладки «Договор» и во вкладку «Груз». Отличаются только имена вкладок и
форма строки машины, поэтому модуль больше не знает их наперёд:

  * точки маршрута ищутся у объекта с `get_loadings`/`get_unloadings`
    (`contract_tab` Экспедиторства) или у объекта с `get_data`, который
    отдаёт `loadings`/`unloadings` (секция маршрута окон типов);
  * таблица машин — `vehicles_tab` (Экспедиторство) или `cargo_tab`
    (окна типов, вкладка «Груз»);
  * строки машины отдаются вкладке методом `fill_import`, если он есть:
    «Груз» получает номера точек и сам превращает их в адреса, а
    «Перевозимые авто» — готовые строки через `fill_data`.

Что важно и почему именно так
-----------------------------
  * **в базу не пишем.** Перенос идёт через обычные `fill_data` вкладок, как
    у распознавания: сохранить договор оператор решает сам кнопкой
    «Сохранить в базу»;
  * **порядок вызовов важен.** Сначала заполняются точки маршрута (вкладка
    «Договор»), затем окно пересчитывает СПИСКИ точек у вкладки
    «Перевозимые авто» (сигналы `loadings_changed`/`unloadings_changed`), и
    только потом заполняются машины: номер точки в строке машины — это номер
    пункта в списке, и он должен существовать к моменту заполнения;
  * **режим «добавить»** не переписывает заполненное: существующие точки
    остаются первыми, новые дописываются; номера точек в новых машинах
    сдвигаются на число старых точек; маршрут сливается с прежним;
  * **ошибка одной вкладки не роняет перенос**: вкладки может не быть
    (другой тип окна), тогда в отчёт попадает замечание, а остальное
    переносится.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List

from services.table_import.plan import ImportPlan
from services.table_import.route import merge_routes

logger = logging.getLogger("ui.table_import_apply")

#: Режимы переноса (их выбирает оператор, когда форма уже заполнена).
MODE_REPLACE = "replace"
MODE_APPEND = "append"
MODE_CANCEL = "cancel"

#: Заголовки режимов для отчёта.
MODE_TITLES = {
    MODE_REPLACE: "замена данных формы",
    MODE_APPEND: "добавление к заполненному",
}

#: Сколько замечаний показываем в отчёте (остальные — счётчиком).
MAX_REPORT_PROBLEMS = 3

#: Признак «вызова не было»: `fill_data` вкладок возвращает None и при
#: успехе, поэтому отличать успех от отсутствия метода надо отдельным
#: объектом (та же грабля, что в services/agent/tools/registry.py).
_MISSING = object()


#: Где в окне может лежать таблица машин: Экспедиторство и окна типов.
VEHICLES_ATTRS = ("vehicles_tab", "cargo_tab")

#: Где лежат точки маршрута: «Договор» Экспедиторства и секция маршрута
#: окон типов (окно держит её прокси-атрибутом `route_tab`).
POINTS_ATTRS = ("contract_tab", "route_tab")


def _tab(window: Any, name: str) -> Any:
    """Вкладка окна или None (в окне другого типа её может не быть)."""
    return getattr(window, name, None)


def _vehicles_tab(window: Any) -> Any:
    """Таблица машин окна: «Перевозимые авто» или «Груз»."""
    for name in VEHICLES_ATTRS:
        tab = getattr(window, name, None)
        if tab is not None:
            return tab
    return None


def _vehicles_title(window: Any) -> str:
    """Название таблицы машин для отчёта — как её видит оператор."""
    if getattr(window, "vehicles_tab", None) is not None:
        return "Перевозимые авто"
    if getattr(window, "cargo_tab", None) is not None:
        return "Груз"
    return "Перевозимые авто"


def _points_tab(window: Any) -> Any:
    """
    Объект, у которого живут точки маршрута.

    Годится любой, кто умеет отдать точки (`get_loadings`/`get_unloadings`
    или `get_data` с ключами ``loadings``/``unloadings``) и принять их
    (`fill_data`). В окнах типов это секция маршрута внутри «Договора».
    """
    for name in POINTS_ATTRS:
        tab = getattr(window, name, None)
        if tab is None or not callable(getattr(tab, "fill_data", None)):
            continue
        if callable(getattr(tab, "get_loadings", None)) or callable(
            getattr(tab, "get_data", None)
        ):
            return tab
    return None


def _call(tab: Any, method: str, *args, **kwargs) -> Any:
    """
    Вызов метода вкладки.

    Возвращает результат метода (даже None) или `_MISSING`, если метода нет
    или он упал. Пустой результат — не ошибка: `fill_data` вкладок ничего не
    возвращает.
    """
    if tab is None:
        return _MISSING
    func = getattr(tab, method, None)
    if not callable(func):
        return _MISSING
    try:
        return func(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001 — перенос не должен падать из-за одной вкладки
        logger.error(
            "Импорт таблицы: %s.%s не выполнен (%s)",
            type(tab).__name__, method, type(exc).__name__,
        )
        return _MISSING


def _emit(tab: Any, signal_name: str) -> None:
    """
    Испускает сигнал вкладки, если он есть.

    Сигналы `loadings_changed`/`unloadings_changed` — публичный способ
    сообщить окну «списки точек изменились»; окно пересобирает списки у
    вкладки «Перевозимые авто».
    """
    signal = getattr(tab, signal_name, None)
    emit = getattr(signal, "emit", None)
    if callable(emit):
        emit()


def _points_of(points_tab: Any, method: str) -> List[Dict[str, Any]]:
    """
    Точки маршрута: погрузки (`method="get_loadings"`) или выгрузки.

    Сначала спрашиваем отдельный метод (так устроена вкладка «Договор»
    Экспедиторства), затем — `get_data()` с ключами `loadings`/`unloadings`
    (так устроена секция маршрута в окнах типов). Пустой список — точек нет
    или объекта нет.
    """
    points = _call(points_tab, method)
    if not isinstance(points, (list, tuple)):
        data = _call(points_tab, "get_data")
        key = "loadings" if method.endswith("loadings") else "unloadings"
        points = data.get(key) if isinstance(data, dict) else None
    if not isinstance(points, (list, tuple)):
        return []
    return [
        {
            "name": str(point.get("name") or ""),
            "address": str(point.get("address") or ""),
            "date": str(point.get("date") or ""),
            "time_window": str(point.get("time_window") or ""),
        }
        for point in points
        if isinstance(point, dict) and str(point.get("address") or "").strip()
    ]


def _route_of(contract_tab: Any) -> str:
    """Текущий маршрут в форме ('' — не заполнен)."""
    data = _call(contract_tab, "get_data")
    if not isinstance(data, dict):
        return ""
    return str(data.get("route") or "").strip()


def existing_vins(window: Any) -> List[str]:
    """
    VIN, уже заполненные в таблице машин («Перевозимые авто» или «Груз»).

    «Перевозимые авто» отдаёт список строк, «Груз» — словарь
    `{"cargo_count": N, "vehicles": [...]}`: оба вида приводим к списку.
    """
    vehicles = _call(_vehicles_tab(window), "get_data")
    if isinstance(vehicles, dict):
        vehicles = vehicles.get("vehicles")
    if not isinstance(vehicles, (list, tuple)):
        return []
    return [
        str(vehicle.get("vin") or "").strip().upper()
        for vehicle in vehicles
        if isinstance(vehicle, dict) and str(vehicle.get("vin") or "").strip()
    ]


def form_is_filled(window: Any) -> bool:
    """
    В форме уже есть машины или точки маршрута.

    По этому признаку диалог спрашивает «заменить или добавить»: спрашивать
    на пустой форме незачем.
    """
    if existing_vins(window):
        return True
    points_tab = _points_tab(window)
    return bool(_points_of(points_tab, "get_loadings")
                or _points_of(points_tab, "get_unloadings"))


def _vehicle_rows(plan: ImportPlan, loading_offset: int,
                  unloading_offset: int) -> List[Dict[str, Any]]:
    """
    Строки таблицы ТС для `VehiclesTab.fill_data`.

    Номера точек — 1..N по списку точек формы; при добавлении к заполненной
    форме они сдвигаются на число уже существующих точек.
    """
    rows: List[Dict[str, Any]] = []
    for vehicle in plan.vehicles:
        row = vehicle.as_dict()
        row["loading_index"] = (
            vehicle.loading_index + loading_offset if vehicle.loading_index else 0
        )
        row["unloading_index"] = (
            vehicle.unloading_index + unloading_offset
            if vehicle.unloading_index else 0
        )
        rows.append(row)
    return rows


def apply_import_plan(window: Any, plan: ImportPlan, *,
                      replace: bool = True,
                      route: str = "") -> Dict[str, Any]:
    """
    Переносит план импорта в форму.

    :param window: окно с вкладками `contract_tab` и `vehicles_tab`;
    :param plan: план импорта (`services.table_import.plan.ImportPlan`);
    :param replace: True — заменить данные формы, False — добавить;
    :param route: маршрут из поля диалога (пусто — маршрут плана).
    :return: отчёт: режим, сколько перенесено, маршрут и замечания.
    """
    report: Dict[str, Any] = {
        "mode": MODE_REPLACE if replace else MODE_APPEND,
        "mode_title": MODE_TITLES[MODE_REPLACE if replace else MODE_APPEND],
        "vehicles": 0,
        "loadings": 0,
        "unloadings": 0,
        "route": "",
        "loading_date": plan.loading_date,
        "unloading_date": plan.unloading_date,
        "problems": [],
    }
    problems: List[str] = report["problems"]

    contract_tab = _points_tab(window)
    vehicles_tab = _vehicles_tab(window)
    vehicles_title = _vehicles_title(window)
    if contract_tab is None and vehicles_tab is None:
        problems.append(
            "В этом окне нет ни точек маршрута, ни таблицы машин."
        )
        return report

    # Пустой план ничего не трогает: иначе «замена» стёрла бы заполненную
    # форму пустыми списками (так бывает, если в файле не нашлось VIN).
    if not plan.vehicles:
        problems.append("В плане нет ни одной машины — форма не изменена.")
        return report

    new_route = str(route or plan.route or "").strip()

    # ── 1. Точки маршрута ──
    existing_loadings: List[Dict[str, Any]] = []
    existing_unloadings: List[Dict[str, Any]] = []
    if contract_tab is not None:
        if not replace:
            existing_loadings = _points_of(contract_tab, "get_loadings")
            existing_unloadings = _points_of(contract_tab, "get_unloadings")
            old_route = _route_of(contract_tab)
            if old_route and new_route:
                new_route = merge_routes(old_route, new_route)

        loadings = existing_loadings + [point.as_dict() for point in plan.loadings]
        unloadings = existing_unloadings + [point.as_dict() for point in plan.unloadings]

        payload: Dict[str, Any] = {"loadings": loadings, "unloadings": unloadings}
        if new_route:
            payload["route"] = new_route
        # Плановые даты договора из файла: подача — самая ранняя дата рейса,
        # завершение выгрузки — самая поздняя (см. plan.build_plan).
        if plan.loading_date:
            payload["loading_plan_date"] = plan.loading_date
        if plan.unloading_date:
            payload["unloading_plan_date"] = plan.unloading_date
        if not loadings and not unloadings:
            problems.append("В файле не найдено точек маршрута — таблицы не тронуты.")
        elif _call(contract_tab, "fill_data", payload) is _MISSING:
            problems.append("Вкладка «Договор» не приняла точки маршрута.")
        else:
            report["loadings"] = len(loadings)
            report["unloadings"] = len(unloadings)
        _emit(contract_tab, "loadings_changed")
        _emit(contract_tab, "unloadings_changed")
    else:
        problems.append("Точек маршрута в окне нет — они не перенесены.")

    report["route"] = new_route

    # ── 2. Машины ──
    if vehicles_tab is None:
        problems.append(
            "В окне нет таблицы машин — машины не перенесены."
        )
        return report

    loading_offset = len(existing_loadings) if not replace else 0
    unloading_offset = len(existing_unloadings) if not replace else 0
    rows = _vehicle_rows(plan, loading_offset, unloading_offset)
    if not rows:
        problems.append("В плане нет ни одной машины.")
        return report

    if contract_tab is None:
        problems.append("Точки не перенесены — номера точек у машин не заполнены.")
        rows = [dict(row, loading_index=0, unloading_index=0) for row in rows]

    # Вкладка «Груз» умеет `fill_import`: получает номера точек и сама
    # превращает их в адреса. «Перевозимые авто» принимает готовые строки
    # через `fill_data`. Оба пути — один и тот же план.
    if callable(getattr(vehicles_tab, "fill_import", None)):
        result = _call(vehicles_tab, "fill_import", rows, append=not replace)
    else:
        result = _call(vehicles_tab, "fill_data", rows, append=not replace)
    if result is _MISSING:
        problems.append(f"Таблица «{vehicles_title}» не приняла машины.")
    else:
        report["vehicles"] = len(rows)

    logger.info(
        "Импорт таблицы перенесён в форму: режим=%s, машин=%s, "
        "погрузок=%s, выгрузок=%s",
        report["mode"], report["vehicles"], report["loadings"],
        report["unloadings"],
    )
    return report


def report_lines(report: Dict[str, Any]) -> List[str]:
    """
    Строки отчёта для диалога: что перенесено и о чём предупредить.

    Значения (VIN, адреса) сюда не попадают — только количества.
    """
    lines = [
        f"Машин: {report.get('vehicles', 0)}.",
        f"Точек погрузки: {report.get('loadings', 0)}, "
        f"выгрузки: {report.get('unloadings', 0)}.",
    ]
    route = str(report.get("route") or "")
    if route:
        lines.append(f"Маршрут: {route}")
    loading_date = str(report.get("loading_date") or "")
    unloading_date = str(report.get("unloading_date") or "")
    if loading_date or unloading_date:
        lines.append(
            "Плановые даты: подача "
            f"{loading_date or '—'}, завершение выгрузки "
            f"{unloading_date or '—'}."
        )
    problems = [str(item) for item in report.get("problems") or ()]
    if problems:
        lines.append("")
        lines.extend(f"• {item}" for item in problems[:MAX_REPORT_PROBLEMS])
        if len(problems) > MAX_REPORT_PROBLEMS:
            lines.append(f"• и ещё {len(problems) - MAX_REPORT_PROBLEMS}")
    return lines


__all__ = [
    "MAX_REPORT_PROBLEMS",
    "MODE_APPEND",
    "MODE_CANCEL",
    "MODE_REPLACE",
    "MODE_TITLES",
    "apply_import_plan",
    "existing_vins",
    "form_is_filled",
    "report_lines",
]
