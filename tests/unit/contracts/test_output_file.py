#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Свободный путь готового договора: файл, открытый в Word, не роняет генерацию.

Зачем отдельный файл
--------------------
Дефект был найден по журналу оператора: пять раз за октябрь–ноябрь 2026
генерация падала с `PermissionError`, потому что предыдущий договор был
открыт в Word. Здесь проверяется само правило выбора пути — «занятый файл
не трогаем, рядом берём `..._v2.docx`» — и то, что сообщение об ошибке
понятное и без пути с фамилией водителя.

Занятость в тестах имитируется атрибутом «только для чтения»: на Windows
он даёт тот же `PermissionError`, что и блокировка Word (проверка идёт
настоящей попыткой открыть файл на запись, см. output_file.py).
"""

import os
import stat

import pytest

from core.contracts.base.output_file import (
    MAX_COPIES,
    OutputFileBusyError,
    free_output_path,
    is_file_locked,
    next_copy_path,
    pick_writable_path,
)

#: Имя файла и папки как у настоящего договора — с фамилией водителя:
#: на нём же проверяется, что путь не попадает в текст ошибки.
FOLDER = "Иванов_И.И._Чехов-Ростов-на-Дону_04.12.2026"
FILENAME = "Договор-заявка_04122026-44_20261204.docx"


@pytest.fixture
def locked_file(tmp_path):
    """Файл с атрибутом «только для чтения» — аналог открытого в Word."""
    folder = tmp_path / FOLDER
    folder.mkdir()
    path = folder / FILENAME
    path.write_bytes(b"previous docx")
    os.chmod(path, stat.S_IREAD)
    yield path
    # Без возврата прав временную папку не удалить на Windows.
    os.chmod(path, stat.S_IWRITE)


def _lock(path):
    """Сделать файл недоступным для записи."""
    os.chmod(path, stat.S_IREAD)


# ─────────────────────────────────────────────────────────────
# 1. «Занят или нет»
# ─────────────────────────────────────────────────────────────

def test_missing_file_is_not_locked(tmp_path):
    """Файла нет — писать можно, его создаст рендер."""
    assert is_file_locked(str(tmp_path / "нет-такого.docx")) is False


def test_writable_file_is_not_locked(tmp_path):
    """Обычный файл перезаписывается — поведение не изменилось."""
    path = tmp_path / "Договор.docx"
    path.write_bytes(b"old")

    assert is_file_locked(str(path)) is False


def test_readonly_file_is_locked(locked_file):
    """Файл только для чтения (или занятый Word) записать нельзя."""
    assert is_file_locked(str(locked_file)) is True


# ─────────────────────────────────────────────────────────────
# 2. Выбор пути
# ─────────────────────────────────────────────────────────────

def test_free_path_is_returned_unchanged(tmp_path):
    """Свободный путь остаётся прежним: повторная генерация перезаписывает файл."""
    path = tmp_path / "Договор.docx"
    path.write_bytes(b"old")

    chosen, replaced = pick_writable_path(str(path))

    assert chosen == str(path)
    assert replaced is False


def test_missing_path_is_returned_unchanged(tmp_path):
    """Несуществующий файл — тоже прежний путь, без суффикса копии."""
    path = tmp_path / "Новый.docx"

    chosen, replaced = pick_writable_path(str(path))

    assert chosen == str(path)
    assert replaced is False


def test_locked_file_gets_copy_v2(locked_file):
    """Занятый файл не трогается: рядом выбирается `_v2`."""
    chosen, replaced = pick_writable_path(str(locked_file))

    assert replaced is True
    assert chosen == str(locked_file.with_name(
        "Договор-заявка_04122026-44_20261204_v2.docx"
    ))
    # Выбор — только имя: сам файл создаёт рендер.
    assert not os.path.exists(chosen)


def test_existing_copy_is_not_overwritten(locked_file):
    """Старая копия `_v2` — не место для новой: берётся `_v3`."""
    copy_v2 = locked_file.with_name(
        "Договор-заявка_04122026-44_20261204_v2.docx"
    )
    copy_v2.write_bytes(b"older copy")

    chosen, replaced = pick_writable_path(str(locked_file))

    assert replaced is True
    assert chosen.endswith("_v3.docx")


def test_locked_copy_is_skipped(locked_file):
    """Если и `_v2` занят — берётся `_v3`."""
    copy_v2 = locked_file.with_name(
        "Договор-заявка_04122026-44_20261204_v2.docx"
    )
    copy_v2.write_bytes(b"busy copy")
    _lock(copy_v2)
    try:
        chosen, replaced = pick_writable_path(str(locked_file))
    finally:
        os.chmod(copy_v2, stat.S_IWRITE)

    assert replaced is True
    assert chosen.endswith("_v3.docx")


def test_existing_free_copy_is_reused_when_all_names_taken(locked_file):
    """
    Все имена заняты или уже существуют — годится существующая свободная.

    Иначе программа отказалась бы создавать договор из-за старых копий,
    к которым оператор уже не привязан.
    """
    base = locked_file.with_name("Договор-заявка_04122026-44_20261204")
    for number in range(2, MAX_COPIES + 2):
        (base.parent / f"{base.name}_v{number}.docx").write_bytes(b"copy")

    chosen, replaced = pick_writable_path(str(locked_file))

    assert replaced is True
    assert chosen.endswith("_v2.docx")


def test_all_copies_busy_raises_busy_error(locked_file):
    """Заняты всё: файл и все копии — генерация честно отказывает."""
    base = locked_file.with_name("Договор-заявка_04122026-44_20261204")
    created = []
    for number in range(2, MAX_COPIES + 2):
        path = base.parent / f"{base.name}_v{number}.docx"
        path.write_bytes(b"copy")
        _lock(path)
        created.append(path)
    try:
        with pytest.raises(OutputFileBusyError):
            pick_writable_path(str(locked_file))
    finally:
        for path in created:
            os.chmod(path, stat.S_IWRITE)


def test_next_copy_path_is_none_when_everything_is_busy(locked_file):
    """Нижняя граница: свободного имени нет — функция честно отдаёт None."""
    base = locked_file.with_name("Договор-заявка_04122026-44_20261204")
    created = []
    for number in range(2, MAX_COPIES + 2):
        path = base.parent / f"{base.name}_v{number}.docx"
        path.write_bytes(b"busy")
        _lock(path)
        created.append(path)
    try:
        assert next_copy_path(str(locked_file)) is None
    finally:
        for path in created:
            os.chmod(path, stat.S_IWRITE)


# ─────────────────────────────────────────────────────────────
# 3. Сообщение об ошибке — понятное и без ПДн
# ─────────────────────────────────────────────────────────────

def test_busy_error_is_an_oserror(tmp_path):
    """Ошибка наследуется от OSError: прежние обработчики её поймают."""
    error = OutputFileBusyError(str(tmp_path / FILENAME))

    assert isinstance(error, OSError)
    assert str(error) == OutputFileBusyError.MESSAGE


def test_busy_error_hides_the_folder_and_driver_name(locked_file):
    """
    В тексте ошибки нет полного пути: в папке рейса лежит фамилия водителя.

    Логи и окна проекта идут без ПДн (AGENTS.md § 3), а старая ошибка
    печатала «Permission denied: 'C:\\...\\Иванов_И.И._…'».
    """
    base = locked_file.with_name("Договор-заявка_04122026-44_20261204")
    created = []
    for number in range(2, MAX_COPIES + 2):
        path = base.parent / f"{base.name}_v{number}.docx"
        path.write_bytes(b"copy")
        _lock(path)
        created.append(path)
    try:
        with pytest.raises(OutputFileBusyError) as caught:
            pick_writable_path(str(locked_file))
    finally:
        for path in created:
            os.chmod(path, stat.S_IWRITE)

    text = str(caught.value)
    assert "Иванов" not in text
    assert str(locked_file.parent) not in text
    assert "Permission denied" not in text
    assert "Word" in text
    # Имя файла доступно коду отдельно, без пути.
    assert caught.value.filename == FILENAME


def test_busy_error_message_is_readable():
    """Текст ошибки объясняет, что делать, и не выглядит как трассировка."""
    message = OutputFileBusyError.MESSAGE

    assert message.count("\n") == 1
    assert message.startswith("Файл договора нельзя перезаписать")
    assert "Закройте документ" in message


# ─────────────────────────────────────────────────────────────
# 4. Свободное имя для нового документа (несколько зеркал, задача 4)
# ─────────────────────────────────────────────────────────────

def test_free_output_path_keeps_missing_path(tmp_path):
    """Файла нет — путь не меняется (обычный первый документ)."""
    path = tmp_path / FILENAME

    assert free_output_path(str(path)) == str(path)


def test_free_output_path_never_overwrites_existing(tmp_path):
    """Файл есть (и не занят) — новый документ получает ..._v2.docx."""
    path = tmp_path / FILENAME
    path.write_bytes(b"first")

    chosen = free_output_path(str(path))

    assert chosen != str(path)
    assert chosen.endswith("_v2.docx")
    assert path.read_bytes() == b"first", "существующий документ не тронут"


def test_free_output_path_skips_existing_copies(tmp_path):
    """..._v2 уже есть — берётся ..._v3; старые копии не затираются."""
    path = tmp_path / FILENAME
    path.write_bytes(b"first")
    v2 = tmp_path / FILENAME.replace(".docx", "_v2.docx")
    v2.write_bytes(b"second")

    chosen = free_output_path(str(path))

    assert chosen.endswith("_v3.docx")
    assert path.read_bytes() == b"first"
    assert v2.read_bytes() == b"second"


def test_pick_writable_path_still_overwrites_free_file(tmp_path):
    """Повторная генерация того же договора по-прежнему обновляет файл."""
    path = tmp_path / FILENAME
    path.write_bytes(b"old")

    chosen, replaced = pick_writable_path(str(path))

    assert chosen == str(path)
    assert replaced is False
