#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Новые точки импорта → справочник адресов (ЭТрН-совместимо).

Зачем отдельный шаг
-------------------
Файл заказчика приходит со своими точками выгрузки. Раньше импорт искал
похожую запись в справочнике и подставлял ЕЁ адрес и наименование — из-за
этого в договор уезжало чужое юрлицо (рейс Бондарева: «Ринг С» и
«СТОЛИЦА» вместо «Мэйджор Авто Комплекс»). Теперь:

  * адрес из файла сверяется со справочником СТРОГО (`points.address_key`);
  * совпал — используется запись справочника (канонический адрес);
  * не совпал — точка заводится здесь: адрес и наименование из файла,
    структурированный адрес и реквизиты организации — от DaData.

Почему это ЭТрН-совместимо
--------------------------
ЭТрН (титул Т1) требует у грузополучателя не «строку адреса», а разобранные
поля: индекс, регион и его код, населённый пункт, улицу, дом, а также ИНН,
КПП и телефон. `db.crud.addresses` уже хранит эти колонки, а
`services.enrich_address` умеет их заполнять. Здесь только связка:
создать запись → обогатить → сохранить.

Ошибки базы и сети не поднимаются наверх: импорт формы уже состоялся, и
сбой заведения записи не должен его отменять — причина уходит в `notes`
и видна оператору в отчёте.

Ключ DaData не обязателен: без него запись создаётся с адресом и
наименованием из файла, а в `notes` появляется «ИНН не заполнен».
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from services.table_import.plan import ImportPlan, PointRow
from services.table_import.points import (
    POINT_LOADING,
    POINT_UNLOADING,
    address_key,
)

logger = logging.getLogger("services.table_import.salons")

#: Сколько точек перечисляем в одном замечании (остальные — счётчиком).
MAX_LISTED = 5


@dataclass
class SalonSaveResult:
    """Что сделано с новыми точками при переносе импорта в форму."""

    created: List[Dict[str, Any]] = field(default_factory=list)
    updated: List[Dict[str, Any]] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    @property
    def created_count(self) -> int:
        return len(self.created)

    @property
    def updated_count(self) -> int:
        return len(self.updated)

    def summary_lines(self) -> List[str]:
        """Строки отчёта для диалога импорта."""
        lines: List[str] = []
        if self.created:
            lines.append(
                f"Добавлено в справочник адресов: {self.created_count}."
            )
        if self.updated:
            lines.append(
                f"Дополнено записей справочника: {self.updated_count}."
            )
        lines.extend(self.notes)
        return lines


def _points_to_save(plan: ImportPlan) -> List[Tuple[str, PointRow]]:
    """
    Точки, которых нет в справочнике, по порядку и без повторов.

    Повтор — тот же нормализованный адрес в пределах одного типа точки:
    в файле один салон может стоять в десяти строках.
    """
    result: List[Tuple[str, PointRow]] = []
    seen: set = set()
    for point_type, points in ((POINT_LOADING, plan.loadings),
                               (POINT_UNLOADING, plan.unloadings)):
        for point in points:
            if not point.new or not str(point.address or "").strip():
                continue
            key = (point_type, address_key(point.address))
            if key in seen:
                continue
            seen.add(key)
            result.append((point_type, point))
    return result


def _dataset():
    """
    Функции базы отдаются одной пачкой.

    Импорт `db.crud.addresses` — внутри функции: слой разбора не должен
    зависеть от SQLite на импорте модуля (те же правила, что в
    `directory.load_directory`).
    """
    from db.crud.addresses import (
        ENRICH_COLUMNS,
        SALON_COLUMNS,
        get_addresses,
        save_address,
        set_address_details,
        set_address_salon,
    )

    return {
        "ENRICH_COLUMNS": ENRICH_COLUMNS,
        "SALON_COLUMNS": SALON_COLUMNS,
        "get_addresses": get_addresses,
        "save_address": save_address,
        "set_address_details": set_address_details,
        "set_address_salon": set_address_salon,
    }


def _existing(api, point_type: str, address: str) -> Optional[Dict[str, Any]]:
    """Запись справочника с ТЕМ ЖЕ адресом (строго, без «похоже»)."""
    try:
        rows = api["get_addresses"](point_type, limit=5000)
    except Exception as exc:  # noqa: BLE001 — база может быть недоступна
        logger.warning("Справочник адресов не прочитан (%s)", type(exc).__name__)
        return None
    key = address_key(address)
    for row in rows or ():
        if not isinstance(row, dict):
            continue
        if address_key(row.get("address")) == key:
            return row
    return None


def _inn_owner(api, inn: str, address: str) -> Optional[Dict[str, Any]]:
    """
    Запись справочника с этим ИНН, но ДРУГИМ адресом.

    Нужна для сверки: один и тот же ИНН на двух адресах — это либо второй
    салон той же организации, либо ошибка в файле. Молча заводить вторую
    запись нельзя, оператор должен увидеть.
    """
    if not inn:
        return None
    key = address_key(address)
    try:
        rows = list(api["get_addresses"](POINT_LOADING, limit=5000) or ())
        rows += list(api["get_addresses"](POINT_UNLOADING, limit=5000) or ())
    except Exception:  # noqa: BLE001 — сверка не должна ронять импорт
        return None
    for row in rows:
        if not isinstance(row, dict):
            continue
        if str(row.get("salon_inn") or "").strip() != inn.strip():
            continue
        if address_key(row.get("address")) == key:
            continue
        return row
    return None


def _default_client() -> Optional[Any]:
    """Клиент DaData или None (нет ключа / библиотеки)."""
    try:
        from infrastructure.api.dadata import DadataClient
    except Exception as exc:  # noqa: BLE001
        logger.warning("DaData: клиент не создан (%s)", type(exc).__name__)
        return None
    try:
        return DadataClient()
    except ValueError:
        logger.info("DaData: ключ не найден — реквизиты салона не заполнены")
        return None


def _enrich(client: Any, api, addr_id: int, address: str,
            salon_name: str, inn: str, notes: List[str]) -> int:
    """
    Дополняет запись справочника: структурированный адрес и реквизиты.

    :return: сколько полей записано
    """
    from services.enrich_address import enrich_record, party_values

    written = 0

    # ИНН из файла — точный ключ: по нему и проверяем организацию.
    if inn:
        try:
            party = client.find_party_by_inn(inn) or {}
        except (ValueError, RuntimeError) as exc:
            logger.info("DaData: ИНН салона не проверен (%s)", type(exc).__name__)
            notes.append(f"ИНН салона не проверен: {exc}")
            party = {}
        if party:
            values = party_values(party)
            values.setdefault("salon_inn", inn)
            salon_part = {key: value for key, value in values.items()
                          if key in api["SALON_COLUMNS"]}
            if salon_part and api["set_address_salon"](addr_id, salon_part):
                written += len(salon_part)
            if api["set_address_details"](addr_id, values):
                written += 1
        elif inn:
            notes.append("ИНН из файла не найден в ЕГРЮЛ — проверьте номер.")

    try:
        result = enrich_record(client, {
            "address": address,
            "salon_name": salon_name,
            "salon_inn": inn,
        })
    except Exception as exc:  # noqa: BLE001 — сеть и ключ
        logger.warning("DaData: обогащение не выполнено (%s)", type(exc).__name__)
        notes.append("Адрес не разобран по частям: сервис DaData недоступен.")
        return written

    values = result.get("values") or {}
    details = {key: value for key, value in values.items()
               if key in api["ENRICH_COLUMNS"]}
    salon = {key: value for key, value in values.items()
             if key in api["SALON_COLUMNS"]}
    if details and api["set_address_details"](addr_id, details):
        written += len(details)
    if salon and api["set_address_salon"](addr_id, salon):
        written += len(salon)
    for note in result.get("notes") or ():
        notes.append(str(note))
    return written


def save_plan_points(plan: ImportPlan, *, client: Any = None,
                     enrich: bool = True) -> SalonSaveResult:
    """
    Заводит в справочнике адресов новые точки плана импорта.

    :param plan: план импорта (см. `plan.build_plan`);
    :param client: клиент DaData (для тестов — двойник); None — настоящий;
    :param enrich: False — только запись адреса и названия, без сети.
    :return: `SalonSaveResult` — что добавлено, что дополнено и замечания.
    """
    result = SalonSaveResult()
    pending = _points_to_save(plan)
    if not pending:
        return result

    api = _dataset()
    if enrich and client is None:
        client = _default_client()
        if client is None:
            result.notes.append(
                "Ключ DaData не найден — адреса салонов не разобраны по "
                "частям, ИНН не заполнен."
            )
            enrich = False

    created_labels: List[str] = []
    for point_type, point in pending:
        try:
            row = _existing(api, point_type, point.address)
        except Exception as exc:  # noqa: BLE001 — сбой базы не отменяет импорт
            logger.error("Справочник: чтение не удалось (%s)", type(exc).__name__)
            row = None

        if row is not None:
            # Запись уже есть: дополняем название, если его не было.
            addr_id = row.get("id")
            if point.name and not str(row.get("salon_name") or "").strip() \
                    and addr_id:
                api["set_address_salon"](addr_id, {"salon_name": point.name})
                result.updated.append({
                    "point_type": point_type,
                    "address": point.address,
                    "name": point.name,
                })
            continue

        served = _inn_owner(api, point.salon_inn, point.address)
        if served is not None:
            result.notes.append(
                "Организация с этим ИНН уже есть в справочнике по другому "
                "адресу — запись не добавлена, проверьте файл."
            )
            continue

        addr_id = api["save_address"](
            point_type,
            point.address,
            salon_name=point.name,
            salon_inn=point.salon_inn,
            salon_city=point.city,
        )
        if not addr_id:
            result.notes.append("Не удалось добавить точку в справочник адресов.")
            continue

        fields = 0
        if enrich and client is not None:
            fields = _enrich(client, api, addr_id, point.address, point.name,
                             point.salon_inn, result.notes)

        result.created.append({
            "id": addr_id,
            "point_type": point_type,
            "address": point.address,
            "name": point.name,
            "fields": fields,
        })
        created_labels.append(
            f"{'погрузка' if point_type == POINT_LOADING else 'выгрузка'}"
        )

    logger.info(
        "Справочник адресов: добавлено=%s, дополнено=%s, замечаний=%s",
        result.created_count, result.updated_count, len(result.notes),
    )
    if created_labels:
        # Значения (адреса, названия) в журнал не пишем — только счётчик.
        logger.debug("Новые точки импорта: %s", ", ".join(created_labels))
    return result


__all__ = [
    "MAX_LISTED",
    "SalonSaveResult",
    "save_plan_points",
]
