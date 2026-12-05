# -*- coding: utf-8 -*-
"""
Слияние трёх источников реквизитов: файл, ЕГРЮЛ (DaData), банк (DaData).

Приоритеты не «кто первый», а по смыслу поля:

  * ЕГРЮЛ — авторитетный источник по наименованию, КПП, ОГРН, адресу,
    руководителю и ИНН: это данные реестра, а не то, что напечатали в
    письме (там бывают опечатки и старые наименования);
  * файл — источник контактов (телефон, e-mail) и расчётного счёта:
    ЕГРЮЛ телефонов не содержит, а расчётный счёт банк не отдаёт;
  * банк — источник наименования банка и корреспондентского счёта по
    БИК: это ровно то, что подставляет кнопка «🔎» у поля БИК.

Каждое итоговое поле помнит, откуда оно взято (`sources`), чтобы
оператор видел в диалоге, что проверено по реестру, а что пришло из
файла и требует доверия к бумаге.
"""

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional

from infrastructure.api.dadata import bank_status_warning, status_warning
from services.requisites.extract import digits_only

logger = logging.getLogger("core.requisites")

#: Откуда взято значение.
SOURCE_FILE = "file"
SOURCE_EGRUL = "egrul"
SOURCE_BANK = "bank"

#: Человекочитаемые названия источников для диалога.
SOURCE_TITLES = {
    SOURCE_FILE: "из файла",
    SOURCE_EGRUL: "из ЕГРЮЛ",
    SOURCE_BANK: "из банка",
}

#: Поля, где авторитетен ЕГРЮЛ.
EGRUL_FIRST_FIELDS = (
    "full_name", "short_name", "kpp", "ogrn", "legal_address",
    "director_name", "director_position",
)

#: Поля, где авторитетен файл (в ЕГРЮЛ их просто нет).
FILE_FIRST_FIELDS = ("phone", "email", "bank_account", "actual_address")

#: Поля, где авторитетен банк по БИК.
BANK_FIRST_FIELDS = ("bank_name", "correspondent_account")

#: Числовые реквизиты: в форму кладутся только цифры.
DIGITS_FIELDS = (
    "inn", "kpp", "ogrn", "bik", "bank_account", "correspondent_account",
)


@dataclass
class MergedRequisites:
    """Итоговые поля, источники и замечания для оператора."""

    fields: Dict[str, str] = field(default_factory=dict)
    sources: Dict[str, str] = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)

    def source_title(self, key: str) -> str:
        """Название источника поля («из файла» / «из ЕГРЮЛ» / …)."""
        return SOURCE_TITLES.get(self.sources.get(key, ""), "")


def _text(value: Any) -> str:
    """Значение как строка без лишних пробелов."""
    return " ".join(str(value or "").split())


def _put(target: Dict[str, str], sources: Dict[str, str],
         key: str, value: Any, source: str) -> None:
    """Кладёт непустое значение и запоминает источник."""
    text = digits_only(value) if key in DIGITS_FIELDS else _text(value)
    if not text:
        return
    target[key] = text
    sources[key] = source


def merge_requisites(
    file_fields: Mapping[str, Any],
    egrul: Optional[Mapping[str, Any]] = None,
    bank: Optional[Mapping[str, Any]] = None,
) -> MergedRequisites:
    """
    Собирает итоговые реквизиты из файла, ЕГРЮЛ и банка.

    :param file_fields: поля, извлечённые из файла (см. extract)
    :param egrul: результат ``DadataClient.find_party_by_inn`` или None
    :param bank: результат ``DadataClient.find_bank_by_bic`` или None
    :return: `MergedRequisites`
    """
    result = MergedRequisites()
    fields, sources = result.fields, result.sources

    # 1. Всё, что нашлось в файле (кроме полей, где файл не авторитетен:
    #    их перезапишет более надёжный источник ниже).
    for key, value in dict(file_fields).items():
        _put(fields, sources, key, value, SOURCE_FILE)

    # 2. ЕГРЮЛ поверх файла: реестр важнее письма.
    if egrul:
        for key in EGRUL_FIRST_FIELDS:
            _put(fields, sources, key, egrul.get(key), SOURCE_EGRUL)
        # ИНН из реестра — тоже авторитетнее, но только если он не
        # противоречит файлу: иначе это чужая организация.
        egrul_inn = digits_only(egrul.get("inn"))
        file_inn = digits_only(file_fields.get("inn"))
        if egrul_inn and (not file_inn or file_inn == egrul_inn):
            _put(fields, sources, "inn", egrul_inn, SOURCE_EGRUL)
        elif egrul_inn and file_inn and file_inn != egrul_inn:
            result.notes.append(
                "ИНН в файле не совпадает с найденным в ЕГРЮЛ — "
                "оставлен ИНН из файла. Проверьте документ."
            )
        warning = status_warning(_text(egrul.get("status")).upper())
        if warning:
            result.notes.append(warning)

    # 3. Поля, где файл главнее: контакты и расчётный счёт.
    for key in FILE_FIRST_FIELDS:
        value = file_fields.get(key)
        if not _text(digits_only(value) if key in DIGITS_FIELDS else value):
            continue
        _put(fields, sources, key, value, SOURCE_FILE)

    # 4. Банк по БИК: название банка и корр. счёт.
    if bank:
        for key in BANK_FIRST_FIELDS:
            _put(fields, sources, key, bank.get(key), SOURCE_BANK)
        if not fields.get("bik"):
            _put(fields, sources, "bik", bank.get("bic"), SOURCE_BANK)
        warning = bank_status_warning(_text(bank.get("state")).upper())
        if warning:
            result.notes.append(warning)

    # 5. Телефон и e-mail из ЕГРЮЛ — только если в файле их нет.
    if egrul:
        for key in ("phone", "email"):
            if not fields.get(key):
                _put(fields, sources, key, egrul.get(key), SOURCE_EGRUL)

    logger.info(
        "Реквизиты собраны: заполнено полей %s (ЕГРЮЛ=%s, банк=%s)",
        len(fields), bool(egrul), bool(bank),
    )
    return result
