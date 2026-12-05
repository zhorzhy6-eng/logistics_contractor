# -*- coding: utf-8 -*-
"""
Импорт реквизитов из файла одним вызовом: путь → поля + отчёт.

Сценарий оператора: на вкладке «Перевозчик» (или «Заказчик») нажата
кнопка «📥 Импорт из файла», выбран docx/pdf/xlsx. Дальше без его участия:

    1. файл читается (локально, без сети);
    2. из текста достаются реквизиты (только проверенные форматы);
    3. по ИНН запрашивается ЕГРЮЛ, по БИК — банк (DaData, если ключ есть);
    4. источники сливаются по приоритетам (см. merge.py).

DaData — необязательная часть: если ключа нет, кончился тариф или пропала
сеть, импорт всё равно возвращает реквизиты из файла и объясняет в
`notes`, что проверить не удалось. Бросать исключение из-за внешнего
сервиса здесь нельзя: оператор загрузил файл, и данные в нём есть.

Сети и Qt модуль не требует только в тестах: клиент передаётся снаружи
(`client=`), по умолчанию создаётся настоящий.
"""

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from services.requisites.extract import extract_requisites
from services.requisites.merge import (
    SOURCE_TITLES,
    merge_requisites,
)
from services.requisites.text_source import read_requisites_text

logger = logging.getLogger("core.requisites")

#: Полный список полей карточки в порядке показа оператору.
#: Пары «ключ — подпись»: ключи совпадают с полями вкладок «Перевозчик»
#: и «Заказчик», поэтому результат уходит в fill_data без переименований.
REQUISITE_FIELDS = (
    ("full_name", "Полное наименование"),
    ("short_name", "Сокращённое наименование"),
    ("inn", "ИНН"),
    ("kpp", "КПП"),
    ("ogrn", "ОГРН / ОГРНИП"),
    ("legal_address", "Юридический адрес"),
    ("actual_address", "Фактический адрес"),
    ("director_name", "ФИО руководителя"),
    ("director_position", "Должность руководителя"),
    ("phone", "Телефон"),
    ("email", "E-mail"),
    ("bank_account", "Расчётный счёт"),
    ("bik", "БИК"),
    ("correspondent_account", "Корр. счёт"),
    ("bank_name", "Наименование банка"),
)


@dataclass
class RequisitesImportResult:
    """
    Результат импорта: поля, источники и готовый текст отчёта.

    `text` — прочитанный текст файла. Он возвращается не для разбора
    (разбор уже сделан), а чтобы интерфейс положил его в поле панели
    «Распознавание данных»: оператор увидит, что прочитано, и сможет
    дозаполнить остальное кнопкой «Распознать вкладку».
    """

    fields: Dict[str, str] = field(default_factory=dict)
    sources: Dict[str, str] = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)
    text: str = ""
    pages: int = 1
    file_format: str = ""
    file_name: str = ""

    def filled(self) -> List[str]:
        """Подписи заполненных полей в порядке карточки."""
        return [
            title for key, title in REQUISITE_FIELDS if self.fields.get(key)
        ]

    def missing(self) -> List[str]:
        """Подписи незаполненных полей в порядке карточки."""
        return [
            title for key, title in REQUISITE_FIELDS if not self.fields.get(key)
        ]

    def groups(self) -> Dict[str, List[str]]:
        """Заполненные поля по источникам: «из файла», «из ЕГРЮЛ», …"""
        result: Dict[str, List[str]] = {}
        for key, title in REQUISITE_FIELDS:
            if not self.fields.get(key):
                continue
            source = SOURCE_TITLES.get(self.sources.get(key, ""), "")
            if not source:
                source = "неизвестно"
            result.setdefault(source, []).append(title)
        return result

    def summary_lines(self) -> List[str]:
        """Строки для диалога «что сделано» (без значений реквизитов)."""
        lines: List[str] = []
        if self.file_name:
            suffix = f", {self.file_format}" if self.file_format else ""
            lines.append(f"Файл: {self.file_name}{suffix}")
        lines.append(
            f"Заполнено полей: {len(self.filled())} из {len(REQUISITE_FIELDS)}."
        )
        for source, titles in self.groups().items():
            # «из файла» → «Из файла»: capitalize() здесь не годится — он
            # опустил бы «ЕГРЮЛ» до «егрюл».
            title = source[:1].upper() + source[1:]
            lines.append(f"{title}: {', '.join(titles)}.")
        missing = self.missing()
        if missing:
            lines.append(f"Не найдено: {', '.join(missing)}.")
        for note in self.notes:
            lines.append(note)
        return lines


def _default_client() -> Optional[Any]:
    """
    Клиент DaData или None, если его нет.

    Ключ хранится в системном хранилище Windows; его отсутствие — не
    ошибка импорта: файл всё равно разбирается.
    """
    try:
        from infrastructure.api.dadata import DadataClient
    except Exception as exc:  # noqa: BLE001 — клиент не должен ломать импорт
        logger.warning("DaData: клиент не создан (%s)", type(exc).__name__)
        return None

    try:
        return DadataClient()
    except ValueError:
        # Нет ключа — это ожидаемо на чужой машине; текст для оператора
        # готовит вызывающий код (см. import_requisites).
        logger.info("DaData: ключ не найден — импорт только по файлу")
        return None


def _lookup_egrul(client: Any, inn: str,
                  notes: List[str]) -> Optional[Dict[str, Any]]:
    """ЕГРЮЛ по ИНН; ошибки уходят в notes, а не бросаются."""
    try:
        found = client.find_party_by_inn(inn)
    except (ValueError, RuntimeError) as exc:
        logger.warning("DaData: организация не проверена (%s)", type(exc).__name__)
        notes.append(f"ЕГРЮЛ (DaData) не проверен: {exc}")
        return None
    except Exception as exc:  # noqa: BLE001 — импорт не должен падать из-за сети
        logger.warning("DaData: организация не проверена (%s)", type(exc).__name__)
        notes.append("ЕГРЮЛ (DaData) не проверен: непредвиденная ошибка.")
        return None
    if found is None:
        notes.append(
            "Организация с таким ИНН в ЕГРЮЛ не найдена — "
            "реквизиты взяты из файла."
        )
    return found


def _lookup_bank(client: Any, bic: str,
                 notes: List[str]) -> Optional[Dict[str, Any]]:
    """Банк по БИК; ошибки уходят в notes, а не бросаются."""
    try:
        found = client.find_bank_by_bic(bic)
    except (ValueError, RuntimeError) as exc:
        logger.warning("DaData: банк не проверен (%s)", type(exc).__name__)
        notes.append(f"Банк (DaData) не проверен: {exc}")
        return None
    except Exception as exc:  # noqa: BLE001 — импорт не должен падать из-за сети
        logger.warning("DaData: банк не проверен (%s)", type(exc).__name__)
        notes.append("Банк (DaData) не проверен: непредвиденная ошибка.")
        return None
    if found is None:
        notes.append(
            "Банк с таким БИК не найден — банковские реквизиты взяты из файла."
        )
    return found


def import_requisites(
    path: object,
    client: Optional[Any] = None,
    cancel: Optional[object] = None,
) -> RequisitesImportResult:
    """
    Читает файл, достаёт реквизиты и дополняет их данными DaData.

    :param path: путь к файлу (.docx/.pdf/.xlsx/.txt/.rtf/.doc)
    :param client: клиент DaData (для тестов — двойник); None — настоящий
        клиент, а если ключа нет, импорт идёт только по файлу
    :param cancel: необязательный threading.Event для читателя документов
    :raises RequisitesFileError: файл не прочитан (формат, скан, размер)
    """
    source = read_requisites_text(path, cancel)
    extracted = extract_requisites(source.text)
    notes: List[str] = list(source.warnings) + list(extracted.notes)

    logger.info(
        "Импорт реквизитов: формат %s, найдено полей %s",
        source.file_format, len(extracted.fields),
    )

    inn = extracted.get("inn")
    bic = extracted.get("bik")

    egrul = bank = None
    if inn or bic:
        if client is None:
            client = _default_client()
            if client is None:
                notes.append(
                    "Ключ DaData не найден — ЕГРЮЛ и банк не проверены. "
                    "Реквизиты взяты из файла."
                )
        if client is not None:
            if inn:
                egrul = _lookup_egrul(client, inn, notes)
            if bic:
                bank = _lookup_bank(client, bic, notes)

    merged = merge_requisites(extracted.fields, egrul, bank)
    notes.extend(merged.notes)

    result = RequisitesImportResult(
        fields=dict(merged.fields),
        sources=dict(merged.sources),
        notes=notes,
        text=source.text,
        pages=source.pages,
        file_format=source.file_format,
        file_name=Path(str(path)).name,
    )
    logger.info(
        "Импорт реквизитов завершён: заполнено %s из %s полей, источники=%s",
        len(result.filled()), len(REQUISITE_FIELDS),
        sorted({SOURCE_TITLES.get(value, "") for value in result.sources.values()}),
    )
    return result
