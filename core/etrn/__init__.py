#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Электронная транспортная накладная (ЭТрН), формат 5.01, часть 973.

Сейчас реализован один файл обмена — титул грузоотправителя (Т1,
``ON_TRNACLGROT``). Остальные титулы (Т2–Т4) создаются в кабинете
оператора ИС ЭПД: в Т1 уже есть все данные участников и груза, и
повторно вводить их нет смысла.

Состав пакета:

* ``format``     — константы формата и нормализаторы (даты, суммы, ФИО);
* ``t1``         — сборка XML титула грузоотправителя;
* ``validation`` — проверка файла по XSD перед сохранением.

Пакет — ядро: без Qt, базы и сети. Внешний слой (окно, база) готовит
словарь данных и кладёт готовый файл в папку рейса.
"""

from core.etrn.format import EtrnDataError
from core.etrn.t1 import (
    XSD_FILENAME,
    build_title,
    build_xml,
    file_name_for,
    make_id_file,
    participant_id,
    render_xml,
    validate,
)
from core.etrn.validation import (
    schema_path,
    validate_bytes,
    validate_file,
)

__all__ = [
    "EtrnDataError",
    "XSD_FILENAME",
    "build_title",
    "build_xml",
    "file_name_for",
    "make_id_file",
    "participant_id",
    "render_xml",
    "schema_path",
    "validate",
    "validate_bytes",
    "validate_file",
]
