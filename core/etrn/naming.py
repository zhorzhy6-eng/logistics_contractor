# -*- coding: utf-8 -*-
"""
Имя файла обмена ЭТрН: проверка формата, SHA-256 и «человеческая» метка.

Правило формата
---------------
Приказ ФНС: имя файла обмена совпадает с ``@ИдФайл`` и собирается как
``R_T_A_E_O_W_GGGGMMDD_N``:

* ``R_T`` — ``ON_TRNACLGROT`` (титул грузоотправителя);
* ``A`` — перевозчик (получатель файла),
* ``E`` — грузополучатель,
* ``O`` — грузоотправитель,
* ``W`` — признак дополнительных получателей (``0``/``1``),
* ``GGGGMMDD`` — дата формирования,
* ``N`` — номер файла (GUID).

Правило проверяет Schematron внутри схемы (``getFileName() = @ИдФайл``),
но только на стороне того, кто файл принимает. Своя проверка нужна для
входящих файлов: имя на диске может не совпасть, и это видно сразу.

Почему не переименовываем наши файлы
------------------------------------
«Понятное» имя вроде ``T_перевозка_отправитель_перевозчик.xml`` нарушило бы
правило 1: приёмная сторона проверяет имя против ``@ИдФайл``. Поэтому
человеческая метка — только для журнала и сводок, файл остаётся по
``@ИдФайл``.
"""

import hashlib
import re
from datetime import datetime
from typing import Any, Dict, List

from core.etrn.format import text

#: Префикс файла обмена титула грузоотправителя.
ID_FILE_PREFIX = "ON_TRNACLGROT"

#: Готовое имя файла: префикс и шесть частей после него.
#: Внимание: сам префикс `ON_TRNACLGROT` содержит подчёркивание (R_T),
#: поэтому при разборе по «_» частей ВОСЕМЬ, а не семь.
_ID_FILE_RE = re.compile(r"^ON_TRNACLGROT(?:_[^_]+){6}$")

#: Части имени при `split("_")`: ON, TRNACLGROT, A, E, O, W, дата, номер.
_ID_PARTS = 8


def sha256_of(payload: bytes) -> str:
    """SHA-256 содержимого файла — отпечаток для журнала."""
    return hashlib.sha256(payload or b"").hexdigest()


def id_file_problems(id_file: str) -> List[str]:
    """
    Проверяет формат ``@ИдФайл``.

    Возвращает список замечаний (пустой — формат верный): префикс,
    число частей, дата формирования, номер файла.
    """
    problems: List[str] = []
    value = text(id_file)
    if not value:
        return ["ИдФайл пустой"]
    if not value.upper().startswith(ID_FILE_PREFIX):
        problems.append(
            f"ИдФайл должен начинаться с {ID_FILE_PREFIX} (сейчас "
            f"{value.split('_')[0]})"
        )
    parts = value.split("_")
    if len(parts) != _ID_PARTS:
        problems.append(
            f"ИдФайл должен состоять из {_ID_PARTS} частей через «_» "
            f"(сейчас {len(parts)})"
        )
        return problems
    if not _ID_FILE_RE.match(value):
        problems.append("ИдФайл: пустые части или лишние символы")
    # parts[0] и parts[1] — сам префикс «ON_TRNACLGROT».
    stamp = parts[6]
    if not re.fullmatch(r"\d{8}", stamp):
        problems.append(
            f"ИдФайл: дата формирования должна быть ГГГГММДД (сейчас {stamp!r})"
        )
    else:
        try:
            datetime.strptime(stamp, "%Y%m%d")
        except ValueError:
            problems.append(f"ИдФайл: некорректная дата формирования {stamp!r}")
    if not parts[7]:
        problems.append("ИдФайл: пустой номер файла")
    return problems


def file_name_matches(id_file: str, file_name: str) -> bool:
    """Совпадает ли имя файла на диске с ``@ИдФайл`` (без учёта регистра)."""
    identifier = text(id_file).lower()
    name = text(file_name).lower()
    if name.endswith(".xml"):
        name = name[:-4]
    return bool(identifier) and name == identifier


def participant_label(title: Dict[str, Any]) -> str:
    """
    Человеческая метка для журнала: ``T_номер_отправитель_перевозчик``.

    Только для чтения глазами: в имя файла не попадает (см. докстроку
    модуля).
    """
    title = title or {}
    number = _slug(title.get("number") or "без-номера")
    sender = _slug(_party_name(title.get("sender")) or "отправитель")
    carrier = _slug(_party_name(title.get("carrier")) or "перевозчик")
    return f"T_{number}_{sender}_{carrier}"


def _party_name(party: Any) -> str:
    if isinstance(party, dict):
        return text(party.get("name"))
    return ""


def _slug(value: Any) -> str:
    """Короткий безопасный фрагмент: без запрещённых символов Windows."""
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', "-", text(value).strip())
    cleaned = resolved_dots(cleaned)
    return cleaned[:40].strip("-") or "x"


def resolved_dots(value: str) -> str:
    """Убирает точки по краям: «.» и «..» ломают путь в Windows."""
    result = value.strip(". ")
    return result or "x"


__all__ = [
    "ID_FILE_PREFIX",
    "file_name_matches",
    "id_file_problems",
    "participant_label",
    "sha256_of",
]
