# -*- coding: utf-8 -*-
"""
Шаги постобработки договора-заявки на перевозку (Шаг 5 рефакторинга).

Каждый шаг — тонкая обёртка над соответствующим методом генератора:
логика осталась в PerevozkaGenerator, а состав и порядок конвейера
объявляются в postprocess_steps().
"""


from core.contracts.base_generator import PostprocessStep


class RouteTablesStep(PostprocessStep):
    """
    Таблицы машин вместо меток {{LOADING_TABLE_HERE}} /
    {{UNLOADING_TABLE_HERE}} в блоках 3.2 «Погрузка» и 3.3 «Выгрузка».
    """

    name = "route_tables"

    def apply(self, doc, data) -> None:
        self.generator._insert_route_tables(doc, data)


class RemoveEmptyVehicleRowsStep(PostprocessStep):
    """Удаление пустых строк таблицы ТС шаблона (в шаблоне их 12)."""

    name = "remove_empty_vehicle_rows"

    def apply(self, doc, data) -> None:
        self.generator._remove_empty_vehicle_rows(doc)


class RequisitesShortNamesStep(PostprocessStep):
    """
    Раздел 9: сокращённые наименования сторон вместо полных.

    В бланке реквизиты печатают `{{client_full_name}}` и
    `{{carrier_full_name}}` — «Общество с ограниченной ответственностью …».
    Оператор требует в реквизитах «ООО …» / «ИП …» (12.12.2026); полное
    наименование остаётся там, где ему место, — в п. 1.1 и п. 1.2.
    Правка идёт в готовом документе, бланк не меняется (AGENTS.md § 4).
    """

    name = "requisites_short_names"

    def apply(self, doc, data) -> None:
        self.generator._shorten_requisites(doc, data)


__all__ = [
    "RemoveEmptyVehicleRowsStep",
    "RequisitesShortNamesStep",
    "RouteTablesStep",
]
