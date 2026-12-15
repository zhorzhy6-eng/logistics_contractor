#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Генерация файла ЭТрН (титул Т1): данные → проверки → XML → файл.

Где чьи обязанности
-------------------
* `core/etrn` — правила формата: `validate`, `make_id_file`, `build_xml`,
  `validate_bytes`; про папки и файлы он не знает.
* `services/etrn/generation.py` (этот модуль) — середина: проверки, сборка
  `ИдФайл`, XML, путь в папке рейса, запись, копия файла импорта, уборка
  прежних XML. Без Qt и без диалогов.
* `ui/etrn_dialog.py` — форма, диалоги оператору, память (габариты, параметры
  ТС, профиль) и `last_path`.

Порядок сохранён прежним (дефекты 11–12.12.2026):
  1. идентификаторы участников ЭДО запоминаются по ИНН ДО проверки данных;
  2. `validate` → `make_id_file` → `build_xml` → `validate_bytes`;
  3. путь — папка договора (окно открыто из рейса) или `output/<папка рейса>`;
  4. запись, копия импортов; прежние XML рейса убирает `remove_previous_titles`.

Ошибки — типизированные исключения (`TitleGenerationError` и наследники):
окно по `kind` показывает тот же диалог, что и раньше, а сервис остаётся
тестируемым без Qt.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, Optional, Sequence

from core.contracts.paths import contract_output_path
from core.etrn import (
    EtrnDataError,
    build_xml,
    file_name_for,
    make_id_file,
    validate,
    validate_bytes,
)
from services.etrn.profile import save_participant_id
from services.table_import.source_files import copy_imports_for_document

logger = logging.getLogger("services.etrn.generation")

#: Префикс файла обмена титула грузоотправителя (для уборки прежних XML).
TITLE_PREFIX = "ON_TRNACLGROT"


@dataclass(frozen=True)
class PreparedTitle:
    """Готовый к записи титул: `ИдФайл`, имя файла и байты XML."""

    id_file: str
    file_name: str
    payload: bytes


class TitleGenerationError(Exception):
    """Ошибка генерации; `kind` — для выбора диалога в окне."""

    kind = "error"

    def __init__(self, message: str = "", *,
                 problems: Sequence[str] = ()) -> None:
        super().__init__(message or " ".join(problems))
        self.message = message
        self.problems = tuple(problems)


class TitleValidationError(TitleGenerationError):
    """`validate(data)` вернул замечания: данные неполные."""

    kind = "validation"


class TitleIdentifierError(TitleGenerationError):
    """`make_id_file` не смог собрать `ИдФайл`."""

    kind = "identifier"


class TitleBuildError(TitleGenerationError):
    """`build_xml` не смог собрать XML."""

    kind = "build"


class TitleSchemaError(TitleGenerationError):
    """XML не прошёл проверку по XSD-схеме."""

    kind = "schema"


class TitleExistsError(TitleGenerationError):
    """Файл с таким именем уже есть, а перезапись не разрешена."""

    kind = "exists"

    def __init__(self, path: str) -> None:
        super().__init__(path)
        self.path = path


class TitleWriteError(TitleGenerationError):
    """Файл не записан из-за ошибки файловой системы (`OSError`)."""

    kind = "write"

    def __init__(self, error_type: str, detail: str = "") -> None:
        super().__init__(detail or error_type)
        self.error_type = error_type


def long_path(path: str) -> str:
    """
    Путь для Windows длиннее 260 символов.

    Имя файла ЭТрН — это ``@ИдФайл``: около 160 символов (три
    идентификатора участников, дата и GUID). Вместе с папкой данных и
    папкой рейса путь легко переваливает за предел Windows, и обычный
    ``open`` падает с FileNotFoundError. Префикс ``\\\\?\\`` снимает
    ограничение; на других системах путь возвращается как есть.
    """
    if os.name != "nt":
        return path
    absolute = os.path.abspath(path)
    if absolute.startswith("\\\\?\\"):
        return absolute
    return "\\\\?\\" + absolute


def _remember_participant_ids(data: Dict[str, Any]) -> None:
    """
    Запоминает введённые идентификаторы участников ЭДО по ИНН.

    Делается до проверки данных — как было в окне: даже если файл не
    сформируется, введённые id не придётся вводить заново.
    """
    for party in (data.get("carrier"), data.get("consignee")):
        party = party or {}
        inn = str(party.get("inn") or "").strip()
        party_id = str(party.get("id") or "").strip()
        if inn and party_id:
            save_participant_id(party["inn"], party["id"])


def prepare_title(
    data: Dict[str, Any],
    *,
    moment: Optional[datetime] = None,
    guid: Optional[str] = None,
) -> PreparedTitle:
    """
    Проверяет данные и собирает XML титула (без записи на диск).

    :param data: словарь титула из ``build_title_data``.
    :param moment: момент формирования (для тестов и повторяемости);
        None — текущее время.
    :param guid: номер файла (GUID); None — новый случайный.
    :raises TitleValidationError: ``validate`` нашёл замечания.
    :raises TitleIdentifierError: ``ИдФайл`` не собрался.
    :raises TitleBuildError: XML не собрался.
    :raises TitleSchemaError: XML не прошёл XSD.
    """
    _remember_participant_ids(data)

    problems = validate(data)
    if problems:
        raise TitleValidationError(problems=problems)

    # ИдФайл собираем здесь же: имя файла на диске обязано с ним совпадать
    # (правило Schematron внутри схемы).
    try:
        id_file = make_id_file(
            sender_id=(data.get("sender") or {}).get("id", ""),
            carrier_id=(data.get("carrier") or {}).get("id", ""),
            consignee_id=(data.get("consignee") or {}).get("id", ""),
            moment=moment,
            guid=guid,
        )
    except EtrnDataError as exc:
        raise TitleIdentifierError(str(exc)) from exc

    try:
        payload = build_xml(data, id_file=id_file, moment=moment)
    except EtrnDataError as exc:
        raise TitleBuildError(str(exc)) from exc

    errors = validate_bytes(payload)
    if errors:
        raise TitleSchemaError(problems=errors)

    return PreparedTitle(
        id_file=id_file,
        file_name=file_name_for(id_file),
        payload=payload,
    )


def title_path(
    prepared: PreparedTitle,
    *,
    output_dir: str,
    contract: Any,
    folder: str = "",
) -> str:
    """
    Куда положить файл.

    Окно, открытое сразу после договора, передаёт ``folder`` — файл ляжет
    рядом с договором в папке рейса. Иначе путь строит
    ``contract_output_path`` (та же папка рейса, что у договора).
    """
    if folder:
        return os.path.join(folder, prepared.file_name)
    return contract_output_path(output_dir, prepared.file_name, contract)


def write_title(prepared: PreparedTitle, path: str, *,
                overwrite: bool = False) -> str:
    """
    Записывает XML в ``path`` и копирует рядом файл импорта.

    :param overwrite: True — заменить существующий файл; False — если файл
        уже есть, поднять ``TitleExistsError`` (окно спросит оператора).
    :raises TitleExistsError: файл уже есть и ``overwrite=False``.
    :raises TitleWriteError: запись не удалась (``OSError``).
    :return: тот же ``path`` (для удобства цепочки вызовов).
    """
    write_path = long_path(path)
    if not overwrite and os.path.exists(write_path):
        raise TitleExistsError(path)

    try:
        with open(write_path, "wb") as handle:
            handle.write(prepared.payload)
    except OSError as exc:
        raise TitleWriteError(type(exc).__name__, str(exc)) from exc

    # Файл импорта — рядом с XML: он источник данных накладной (ETRN-61).
    copy_imports_for_document(path)
    return path


def remove_previous_titles(keep_path: str,
                           keep: Optional[Sequence[str]] = None) -> None:
    """
    Удаляет прежние XML-накладные этого рейса, кроме новых файлов.

    Имя файла — ``ON_TRNACLGROT_…_<GUID>.xml``, GUID генерируется заново,
    поэтому после нескольких формирований в папке оказывались три-четыре
    файла и было непонятно, какой грузить в Контур. Теперь остаются один
    актуальный (или все файлы «по всем выгрузкам»).

    :param keep_path: новый файл (его папка — папка рейса).
    :param keep: все новые файлы (при генерации «по всем»); пусто — только
        ``keep_path``.
    """
    folder = os.path.dirname(keep_path)
    if not folder or not os.path.isdir(folder):
        return
    keep_paths = {
        os.path.abspath(path) for path in (keep or [])
    } or {os.path.abspath(keep_path)}
    try:
        names = os.listdir(folder)
    except OSError as exc:
        logger.warning("Папка рейса не прочитана: %s", type(exc).__name__)
        return
    for name in names:
        if not name.upper().startswith(TITLE_PREFIX):
            continue
        if not name.lower().endswith(".xml"):
            continue
        candidate = os.path.abspath(os.path.join(folder, name))
        if candidate in keep_paths:
            continue
        try:
            os.remove(long_path(candidate))
            logger.info("Прежний XML ЭТрН этого рейса удалён")
        except OSError as exc:
            logger.warning("Старый XML не удалён: %s", type(exc).__name__)


__all__ = [
    "PreparedTitle",
    "TitleBuildError",
    "TitleExistsError",
    "TitleGenerationError",
    "TitleIdentifierError",
    "TitleSchemaError",
    "TitleValidationError",
    "TitleWriteError",
    "long_path",
    "prepare_title",
    "remove_previous_titles",
    "title_path",
    "write_title",
]
