#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Описание колонок таблиц «Перевозимые авто» (ШАГ FIX-6, часть B3).

Одно место, где сказано, какие колонки есть у таблиц машин и какие из них
обязательные. Таблиц пять, и состав у них разный:

  * Экспедиторство (`ui/tabs/vehicles_tab.py`) — девять колонок: шесть
    рабочих (включая массу для зеркала) и три необязательные (госномер,
    год, цвет). Необязательные скрыты по умолчанию: в бланк договора
    перевозки они не печатаются;
  * клиентские типы (приватная часть проекта) — свои небольшие наборы
    (марка, VIN, тип ТС и т.п.), у каждого типа обязательные колонки свои.
    Их описания живут в модулях соответствующих вкладок.

Обязательные колонки скрыть нельзя: без VIN и марки строка машины теряет
смысл. Остальные оператор включает и выключает сам — правый клик по шапке
таблицы («Какие колонки показывать»), выбор сохраняется в QSettings
(см. `ui/widgets/column_settings.py`).

Здесь только ОПИСАНИЕ. Номера колонок в таблицах заданы отдельно и не
меняются при настройке состава: колонки прячутся, а не удаляются —
иначе сдвинулись бы делегаты, выпадающие списки и сохранённая раскладка.
"""

from typing import Tuple

from ui.widgets.column_settings import ColumnSpec

# ─────────────────────────────────────────────────────────────
# Ключи полей машины
# ─────────────────────────────────────────────────────────────

FIELD_VIN = "vin"
FIELD_BRAND = "brand_model"
FIELD_TYPE = "vehicle_type"
FIELD_LOADING = "loading_index"
FIELD_UNLOADING = "unloading_index"
#: Госномер: в Экспедиторстве — колонка таблицы, в других типах — номер
#: тягача/прицепа на вкладке «ТС».
FIELD_PLATE = "plate_number"
FIELD_YEAR = "year"
FIELD_COLOR = "color"
#: Масса машины — поле СТРОКИ, а не отдельный справочник: оператор вводит её
#: один раз, и она переносится зеркалом вместе с остальными полями строки.
#: В бланк договора перевозки масса не печатается.
FIELD_MASS = "mass"

# ── Точки маршрута в строке машины ──
# В таблице это не колонки, а ВЫБОР из списка точек вкладки «Условия
# договора» (индексы FIELD_LOADING/FIELD_UNLOADING выше). Но зеркалу нужен
# сам адрес и ссылка на запись справочника — иначе цель не узнает, какая
# именно точка выбрана для этой машины.
FIELD_LOADING_ADDRESS = "loading_address"
FIELD_UNLOADING_ADDRESS = "unloading_address"
#: id записи справочника адресов (число; пусто — точка введена вручную).
FIELD_LOADING_ADDRESS_ID = "loading_address_id"
FIELD_UNLOADING_ADDRESS_ID = "unloading_address_id"

# ─────────────────────────────────────────────────────────────
# Экспедиторство: полный набор
# ─────────────────────────────────────────────────────────────

#: Колонки «Перевозимых авто» Экспедиторства.
#:
#: Первые пять — рабочие: VIN и марка обязательны, тип ТС и точки маршрута
#: нужны для таблиц погрузок/выгрузок договора. «Масса» — поле строки для
#: зеркала в клиентские типы (в бланк перевозки не печатается). Три
#: последние — карточка машины: по умолчанию СКРЫТЫ, потому что в бланк
#: перевозки они не попадают, и оператор их не заполнял (ШАГ FIX-6, часть B1/B2).
VEHICLE_COLUMNS: Tuple[ColumnSpec, ...] = (
    ColumnSpec(FIELD_VIN, "VIN-код", required=True),
    ColumnSpec(FIELD_BRAND, "Марка/Модель", required=True),
    ColumnSpec(FIELD_TYPE, "Тип ТС", required=True),
    ColumnSpec(FIELD_LOADING, "Погрузка", required=True),
    ColumnSpec(FIELD_UNLOADING, "Выгрузка", required=True),
    ColumnSpec(FIELD_MASS, "Масса"),
    ColumnSpec(FIELD_PLATE, "Госномер", default_visible=False),
    ColumnSpec(FIELD_YEAR, "Год выпуска", default_visible=False),
    ColumnSpec(FIELD_COLOR, "Цвет", default_visible=False),
)

__all__ = [
    "FIELD_VIN",
    "FIELD_BRAND",
    "FIELD_TYPE",
    "FIELD_LOADING",
    "FIELD_UNLOADING",
    "FIELD_PLATE",
    "FIELD_YEAR",
    "FIELD_COLOR",
    "FIELD_MASS",
    "FIELD_LOADING_ADDRESS",
    "FIELD_UNLOADING_ADDRESS",
    "FIELD_LOADING_ADDRESS_ID",
    "FIELD_UNLOADING_ADDRESS_ID",
    "VEHICLE_COLUMNS",
]
