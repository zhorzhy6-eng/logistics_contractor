#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Свободный путь для готового договора: занятый файл не роняет генерацию.

Зачем
-----
Оператор часто держит предыдущий договор открытым в Word, а потом создаёт
договор ещё раз (исправил данные, повторил рейс). Запись в тот же файл
падает с `PermissionError`, и генерация завершается ошибкой: в журнале
`%APPDATA%\\LogisticsContractor\\logs` таких случаев пять за октябрь–ноябрь
2026 (26.10, 02.11, 04.11 дважды, 27.11). Договор при этом не создаётся
вовсе — хотя оператору нужен просто файл.

Правила выбора пути
-------------------
* Файла нет — пишем в него, это обычный путь.
* Файл есть и НЕ занят — перезаписываем: повторная генерация того же
  договора штатно обновляет файл, поведение не меняется.
* Файл есть и занят (открыт в Word или защищён от записи) — берём
  соседнее имя `..._v2.docx`, если занято и оно — `..._v3.docx` и так
  далее. Занятый файл не трогается, документ всё равно создаётся.

Почему проверка записью, а не `os.access`
-----------------------------------------
На Windows атрибут «только для чтения» и блокировка Word дают одну и ту же
ошибку `PermissionError`, а `os.access(..., W_OK)` видит только атрибут и
пропускает блокировку. Поэтому занятость проверяется НАСТОЯЩЕЙ попыткой
открыть файл на запись: открыли и закрыли — писать можно.

Логи без персональных данных
----------------------------
В имени папки рейса есть фамилия водителя, поэтому ни в сообщения об
ошибке, ни в журнал полный путь не попадает: только имя файла.
"""

import errno
import logging
import os
from typing import Optional, Tuple

logger = logging.getLogger("core.contract_generator")

#: Сколько копий рядом готовы сделать, если целевой файл занят.
#: Двадцати достаточно: больше — уже признак, что папка не та.
MAX_COPIES = 20

#: Ошибки, которыми Windows и POSIX сообщают «в этот файл сейчас нельзя».
#: EACCES/EPERM — нет прав или атрибут «только для чтения»,
#: EBUSY/ETXTBSY — файл занят другой программой,
#: EROFS — файловая система только для чтения.
LOCKED_ERRNOS = frozenset({
    errno.EACCES,
    errno.EPERM,
    errno.EBUSY,
    errno.ETXTBSY,
    errno.EROFS,
})


class OutputFileBusyError(OSError):
    """
    Файл договора нельзя записать: он занят другой программой (обычно Word).

    Сообщение готово к показу оператору и НЕ содержит пути: в имени папки
    рейса лежит фамилия водителя (логи и окна проекта идут без ПДн).
    """

    #: Текст для окна ошибки и журнала. Полный путь сюда не подставляется.
    MESSAGE = (
        "Файл договора нельзя перезаписать: он открыт в другой программе "
        "(обычно Word) или защищён от записи.\n"
        "Закройте документ и создайте договор ещё раз."
    )

    def __init__(self, path: str):
        super().__init__(self.MESSAGE)
        #: Путь хранится для кода, но в текст исключения не попадает.
        self.path = path

    @property
    def filename(self) -> str:
        """Имя файла без папки — безопасно для журнала."""
        return os.path.basename(self.path)


def _copy_path(path: str, number: int) -> str:
    """Соседнее имя для копии: `Договор.docx` → `Договор_v2.docx`."""
    base, extension = os.path.splitext(path)
    return f"{base}_v{number}{extension}"


def is_file_locked(path: str) -> bool:
    """
    Нельзя ли сейчас записать файл `path`.

    Файла нет — писать можно (False): его создаст рендер.
    Файл есть — пробуем открыть его на запись. Открылось — можно писать
    поверх (False). Отказ по правам/блокировке — писать нельзя (True).

    Другие ошибки (например, «слишком много открытых файлов», I/O) не
    считаются блокировкой: их должен показать сам рендер, а не подмена
    имени файла.
    """
    if not os.path.exists(path):
        return False

    try:
        handle = os.open(path, os.O_WRONLY | os.O_APPEND)
    except OSError as error:
        return error.errno in LOCKED_ERRNOS
    else:
        os.close(handle)
        return False


def next_copy_path(path: str) -> Optional[str]:
    """
    Свободное имя копии рядом с занятым файлом.

    Сначала берётся имя, которого ещё НЕТ (`..._v2`, `..._v3`, …): старые
    копии не затираются. Если все имена заняты или уже существуют — годится
    первая существующая, но не занятая копия. Не нашлось ничего — None.
    """
    free_existing: Optional[str] = None
    for number in range(2, MAX_COPIES + 2):
        candidate = _copy_path(path, number)
        if not os.path.exists(candidate):
            return candidate
        if free_existing is None and not is_file_locked(candidate):
            free_existing = candidate
    return free_existing


def pick_writable_path(path: str) -> Tuple[str, bool]:
    """
    Путь, по которому файл можно записать прямо сейчас.

    :return: (путь, была_ли_замена). Второе значение — True, если целевой
        файл занят и выбрана копия рядом; вызывающий пишет об этом в журнал.

    :raises OutputFileBusyError: целевой файл занят и свободной копии нет.
    """
    if not is_file_locked(path):
        return path, False

    candidate = next_copy_path(path)
    if candidate is None:
        raise OutputFileBusyError(path)

    logger.warning(
        "Целевой файл занят другой программой — новая копия: %s",
        os.path.basename(candidate),
    )
    return candidate, True
