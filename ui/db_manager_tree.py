#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Дерево перевозчиков и водителей в справочнике (справочник базы).

Вынесено из ui/db_manager_dialog.py (шаг «разбиение огромных файлов»,
04.12.2026) в миксин: DbManagerDialog наследует его, поэтому все
методы (и поиск по дереву, и загрузка) остались доступны тестам.
"""

import logging
from typing import Dict, Any, Optional, List, Tuple

from PyQt5.QtWidgets import (
    QTreeWidgetItem,
)
from PyQt5.QtCore import Qt


from db.database import (
    get_all_drivers,
    get_all_organizations,
)

from ui import theme
from ui.db_manager_constants import (  # noqa: F401 — нужны в методах
    CARRIER_COL_DIRECTOR,
    CARRIER_COL_INN,
    CARRIER_COL_KPP,
    CARRIER_COL_NAME,
    CARRIER_COL_STATUS,
    CARRIER_NODE_PREFIX,
    CARRIER_TREE_COLUMN_MINIMUMS,
    CARRIER_TREE_COLUMNS_CONFIG,
    CARRIER_TREE_HEADERS,
    DELETED_STATUS_TITLE,
    DRIVER_NODE_PREFIX,
    DRIVER_WITHOUT_NAME,
    NODE_COLUMN,
    NODE_KIND_CARRIER,
    NODE_KIND_DRIVER,
    NODE_KIND_ROLE,
    NODE_RECORD_ROLE,
)


logger = logging.getLogger("ui.db_manager_dialog")


class CarrierTreeMixin:
    """Дерево перевозчиков и водителей: загрузка, узлы, фильтр поиска."""
    def _load_carriers_tree(self) -> None:
        """
        Перечитывает дерево перевозчиков.

        Читает оба уровня разом: перевозчиков (верхний уровень) и водителей
        (дети — те, у кого заполнен `default_carrier_id`). Мягко удалённые
        показываются по переключателю «Показывать удалённые»: по умолчанию
        их нет ни на одном уровне.
        """
        show_deleted = self._show_deleted()

        try:
            carriers = get_all_organizations(
                is_carrier=True, include_deleted=show_deleted
            )
        except Exception as e:
            logger.error(f"Ошибка загрузки перевозчиков: {e}")
            carriers = []

        try:
            # with_carrier_name не нужен: родитель в дереве и есть перевозчик.
            drivers = get_all_drivers(include_deleted=show_deleted)
        except Exception as e:
            logger.error(f"Ошибка загрузки водителей для дерева: {e}")
            drivers = []

        self._fill_carriers_tree(carriers, drivers, self._carrier_search_text)
        logger.info(
            f"Дерево перевозчиков: перевозчиков {len(carriers)}, "
            f"водителей {len(drivers)}"
        )

    def _fill_carriers_tree(
        self,
        carriers: List[Dict[str, Any]],
        drivers: List[Dict[str, Any]],
        search_text: str = "",
    ) -> None:
        """
        Собирает дерево: перевозчики и их водители.

        :param search_text: поиск по ОБОИМ уровням. Перевозчик подошёл —
        виден со всеми своими водителями; подошёл водитель — виден его
        перевозчик и только совпавшие водители; ни того, ни другого —
        перевозчика в дереве нет. Пустой поиск — все.

        Раскрытие: совпадение внутри перевозчика раскрывается сразу, иначе
        узел возвращается в то состояние, в котором оператор его оставил
        (`_expanded_carrier_ids`).
        """
        tree = self.carriers_tree
        needle = (search_text or "").strip().lower()

        drivers_by_carrier: Dict[int, List[Dict[str, Any]]] = {}
        for driver in drivers:
            carrier_id = self._as_id(driver.get("default_carrier_id"))
            if carrier_id is None:
                continue
            drivers_by_carrier.setdefault(carrier_id, []).append(driver)

        # Отключаем сортировку, пока заполняем (как у таблиц справочника).
        tree.setSortingEnabled(False)
        tree.clear()

        shown = 0
        for org in carriers:
            carrier_id = self._as_id(org.get("id"))
            children = drivers_by_carrier.get(carrier_id, [])

            if not needle or self._carrier_matches_search(org, needle):
                matching_children = children
            else:
                matching_children = [
                    driver for driver in children
                    if self._driver_matches_search(driver, needle)
                ]
                if not matching_children:
                    continue

            parent = self._make_carrier_item(org)
            tree.addTopLevelItem(parent)
            shown += 1

            for driver in matching_children:
                parent.addChild(self._make_driver_item(driver))

            if needle and matching_children:
                parent.setExpanded(True)
            elif carrier_id in self._expanded_carrier_ids:
                parent.setExpanded(True)

        # Включаем сортировку и сортируем по «Наименование» (колонка 0).
        # Явный sortItems нужен: одного setSortingEnabled(True) после
        # заполнения Qt не хватает — модель пересортировывает не всегда
        # (проверено пробой на временной базе). Порядок — как у таблиц
        # справочника: по наименованию.
        tree.setSortingEnabled(True)
        tree.sortItems(CARRIER_COL_NAME, Qt.AscendingOrder)

        if needle:
            logger.info(
                f"Поиск по дереву перевозчиков: запрос {len(needle)} симв., "
                f"перевозчиков {shown}"
            )

    def _make_carrier_item(self, org: Dict[str, Any]) -> QTreeWidgetItem:
        """Узел перевозчика: наименование, ИНН, КПП, директор, статус."""
        name = str(org.get("full_name") or org.get("short_name") or "").strip()
        item = QTreeWidgetItem([
            f"{CARRIER_NODE_PREFIX}{name}",
            str(org.get("inn") or ""),
            str(org.get("kpp") or ""),
            str(org.get("director_name") or ""),
            DELETED_STATUS_TITLE if org.get("is_deleted") else "",
        ])
        self._mark_node(item, org, NODE_KIND_CARRIER)
        return item

    def _make_driver_item(self, driver: Dict[str, Any]) -> QTreeWidgetItem:
        """
        Узел водителя внутри перевозчика.

        Колонки те же, но означают другое (вариант A разбора ТЗ): ИНН и КПП
        у водителя нет, «Директор» — дата рождения, «Статус» — телефон.
        У мягко удалённого водителя в «Статусе» стоит «удалён»: это важнее
        телефона, а сам телефон виден на вкладке «Водители».
        """
        full_name = str(driver.get("full_name") or "").strip()
        status = (
            DELETED_STATUS_TITLE if driver.get("is_deleted")
            else str(driver.get("phone") or "")
        )
        item = QTreeWidgetItem([
            f"{DRIVER_NODE_PREFIX}{full_name or DRIVER_WITHOUT_NAME}",
            "",
            "",
            str(driver.get("birth_date") or ""),
            status,
        ])
        self._mark_node(item, driver, NODE_KIND_DRIVER)
        return item

    def _mark_node(
        self, item: QTreeWidgetItem, record: Dict[str, Any], kind: str
    ) -> None:
        """
        Кладёт запись и вид узла в данные строки.

        Запись — в `NODE_RECORD_ROLE` (её читают действия: загрузка, правка,
        удаление), вид — в `NODE_KIND_ROLE`. Мягко удалённый узел целиком
        подкрашивается, как строка таблицы.
        """
        item.setData(NODE_COLUMN, NODE_RECORD_ROLE, record)
        item.setData(NODE_COLUMN, NODE_KIND_ROLE, kind)

        if record.get("is_deleted"):
            brush = theme.deleted_row_color()
            for column in range(len(CARRIER_TREE_HEADERS)):
                item.setForeground(column, brush)

    @staticmethod
    def _node_record(item: Optional[QTreeWidgetItem]) -> Dict[str, Any]:
        """Запись справочника, лежащая в узле дерева (пусто — не узел)."""
        if item is None:
            return {}
        record = item.data(NODE_COLUMN, NODE_RECORD_ROLE)
        return record if isinstance(record, dict) else {}

    @staticmethod
    def _node_kind(item: Optional[QTreeWidgetItem]) -> str:
        """Вид узла: NODE_KIND_CARRIER / NODE_KIND_DRIVER (пусто — не узел)."""
        if item is None:
            return ""
        return str(item.data(NODE_COLUMN, NODE_KIND_ROLE) or "")

    @staticmethod
    def _as_id(value: Any) -> Optional[int]:
        """ID записи числом; пустое и мусор — None."""
        if value is None or value == "":
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    def _selected_carrier_node(self) -> Optional[QTreeWidgetItem]:
        """
        Выбранный узел дерева перевозчиков (None — ничего не выбрано).

        Сначала текущий узел, затем выделение: после перестройки дерева
        «текущего» может не быть, а выделенная строка остаётся.
        """
        tree = getattr(self, "carriers_tree", None)
        if tree is None:
            return None

        item = tree.currentItem()
        if item is not None:
            return item

        selected = tree.selectedItems()
        return selected[0] if selected else None

    def _carrier_tab_selection(self) -> Tuple[str, Dict[str, Any]]:
        """Что выбрано на вкладке «Перевозчики»: (вид узла, запись)."""
        item = self._selected_carrier_node()
        return self._node_kind(item), self._node_record(item)

    @staticmethod
    def _text_matches(values: Tuple[Any, ...], needle: str) -> bool:
        """Есть ли подстрока поиска хотя бы в одном из значений."""
        return any(needle in str(value or "").lower() for value in values)

    def _carrier_matches_search(self, org: Dict[str, Any], needle: str) -> bool:
        """Поля перевозчика, по которым ищет дерево (те же, что у таблицы)."""
        return self._text_matches(
            (
                org.get("full_name"),
                org.get("short_name"),
                org.get("inn"),
                org.get("kpp"),
                org.get("director_name"),
            ),
            needle,
        )

    def _driver_matches_search(self, driver: Dict[str, Any], needle: str) -> bool:
        """Поля водителя, по которым ищет дерево (как на вкладке «Водители»)."""
        passport = (
            f"{driver.get('passport_series') or ''} "
            f"{driver.get('passport_number') or ''}"
        )
        return self._text_matches(
            (driver.get("full_name"), passport, driver.get("phone")),
            needle,
        )

    def _on_carrier_node_expanded(self, item: QTreeWidgetItem) -> None:
        """Узел раскрыт: запоминаем перевозчика — дерево перестраивается."""
        carrier_id = self._carrier_id_of_node(item)
        if carrier_id is not None:
            self._expanded_carrier_ids.add(carrier_id)

    def _on_carrier_node_collapsed(self, item: QTreeWidgetItem) -> None:
        """Узел свёрнут: перевозчик больше не раскрыт."""
        carrier_id = self._carrier_id_of_node(item)
        if carrier_id is not None:
            self._expanded_carrier_ids.discard(carrier_id)

    def _carrier_id_of_node(self, item: QTreeWidgetItem) -> Optional[int]:
        """ID перевозчика, к которому относится узел (для детей — родителя)."""
        if item is None:
            return None
        parent = item if item.parent() is None else item.parent()
        return self._as_id(self._node_record(parent).get("id"))

    # ─────────────────────────────────────────────────────────
    # Поиск по дереву перевозчиков
    # ─────────────────────────────────────────────────────────

    def _schedule_carrier_tree_filter(self, text: str) -> None:
        """Откладывает фильтрацию дерева (debounce 250 мс, как у таблиц)."""
        self._carrier_search_text = text or ""
        self._carrier_timer.start()

    def _apply_carrier_tree_filter(self) -> None:
        """
        Применяет поиск к дереву: перечитывает оба уровня из базы.

        Фильтрация идёт по уже загруженным записям, но уровней два, и
        «водитель, которого видно только вместе с перевозчиком» — это
        именно запрос к базе, а не перерисовка строк.
        """
        self._load_carriers_tree()

