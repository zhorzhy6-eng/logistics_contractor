# -*- coding: utf-8 -*-
"""
Файл реквизитов → текст. Без сети и без Qt.

Поддерживаются те форматы, в которых оператор реально получает реквизиты:
Word (.docx, .doc), PDF, Excel (.xlsx), обычный текст и RTF. Старый
Excel (.xls) сознательно не поддерживается: для него нужна отдельная
библиотека, а сохранить файл как .xlsx — одно действие. Сообщение об этом
конкретное, без «неизвестный формат».

Чтение PDF/DOC/RTF отдано уже существующему читателю документов
(`services.recognition.reader`): там учтены ограничения по размеру,
кодировки и резервные пути через Word/LibreOffice. Своей копии этих
правил здесь нет — иначе пути разойдутся.

Excel читается openpyxl: каждая непустая строка листа становится строкой
текста, ячейки разделены табуляцией. Для разбора подписей («ИНН» и
значение в соседней ячейке) это ровно то, что нужно.
"""

import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger("core.requisites")

#: Форматы, которые читаются. Расширения сравниваются в нижнем регистре.
SUPPORTED_SUFFIXES = (".docx", ".pdf", ".xlsx", ".txt", ".rtf", ".doc")

#: Старый формат Excel: не читаем, но объясняем, что делать.
LEGACY_EXCEL_SUFFIX = ".xls"

#: Ограничение размера файла: реквизиты не бывают на 50 МБ, а память
#: беречь нужно. Совпадает с ограничением читателя документов.
MAX_FILE_BYTES = 50 * 1024 * 1024

#: Ограничение текста: разбирать больше не нужно, а регулярки по
#: мегабайтам — это секунды ожидания в интерфейсе.
MAX_TEXT_CHARS = 400_000

#: Сколько знаков «букв и цифр» должно быть в тексте, чтобы считать файл
#: прочитанным. Для скана PDF без текстового слоя текста нет вовсе.
MIN_MEANINGFUL_CHARS = 20

#: Строк из Excel, которые переносим в текст (лист может быть размечен
#: на тысячи строк, а данных в нём — десяток).
MAX_EXCEL_ROWS = 5000


class RequisitesFileError(RuntimeError):
    """Файл реквизитов не прочитан (формат, размер, кодировка, скан)."""


@dataclass
class SourceText:
    """Текст файла и то, откуда он взялся."""

    text: str = ""
    pages: int = 1
    file_format: str = ""
    warnings: List[str] = field(default_factory=list)


def _meaningful_chars(text: str) -> int:
    """Сколько в тексте букв и цифр — мера «текст вообще есть»."""
    return sum(1 for char in (text or "") if char.isalnum())


def _split_for_search(text: str) -> str:
    """Нормализация текста: переводы строк и неразрывные пробелы."""
    value = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    return value.replace("\u00a0", " ")


def _truncate(text: str, warnings: List[str]) -> str:
    value = _split_for_search(text)
    if len(value) > MAX_TEXT_CHARS:
        warnings.append(
            "Файл большой: разобрано начало документа "
            f"({MAX_TEXT_CHARS} символов из {len(value)})."
        )
        value = value[:MAX_TEXT_CHARS]
    return value


def _read_docx(path: Path) -> SourceText:
    """Абзацы и таблицы DOCX: реквизиты часто лежат именно в таблице."""
    try:
        import docx
    except ImportError as exc:  # pragma: no cover — python-docx в requirements
        raise RequisitesFileError(
            "python-docx не установлен — чтение Word недоступно."
        ) from exc

    try:
        document = docx.Document(str(path))
    except Exception as exc:  # noqa: BLE001 — файл может быть битым или занятым
        logger.warning("Word-файл не открылся (%s)", type(exc).__name__)
        raise RequisitesFileError(
            "Не удалось открыть файл Word. Возможно, он повреждён или "
            "занят другой программой."
        ) from exc

    parts: List[str] = []
    for paragraph in document.paragraphs:
        text = (paragraph.text or "").strip()
        if text:
            parts.append(text)

    for table in document.tables:
        for row in table.rows:
            cells = [(cell.text or "").strip() for cell in row.cells]
            cells = [cell for cell in cells if cell]
            if cells:
                parts.append("\t".join(cells))

    return SourceText(text="\n".join(parts), pages=1, file_format="DOCX")


def _read_xlsx(path: Path) -> SourceText:
    """Все листы книги Excel: непустые строки через табуляцию."""
    try:
        import openpyxl
    except ImportError as exc:  # pragma: no cover — openpyxl в requirements
        raise RequisitesFileError(
            "openpyxl не установлен — чтение Excel недоступно."
        ) from exc

    try:
        workbook = openpyxl.load_workbook(
            str(path), data_only=True, read_only=True
        )
    except Exception as exc:  # noqa: BLE001 — битый или занятый файл
        logger.warning("Excel-файл не открылся (%s)", type(exc).__name__)
        raise RequisitesFileError(
            "Не удалось открыть файл Excel. Возможно, он повреждён или "
            "открыт другой программой."
        ) from exc

    parts: List[str] = []
    rows_read = 0
    try:
        for worksheet in workbook.worksheets:
            if worksheet is None:
                continue
            for row in worksheet.iter_rows(values_only=True):
                rows_read += 1
                if rows_read > MAX_EXCEL_ROWS:
                    break
                cells = [str(cell).strip() for cell in row if cell is not None]
                cells = [cell for cell in cells if cell]
                if cells:
                    parts.append("\t".join(cells))
            if rows_read > MAX_EXCEL_ROWS:
                break
    finally:
        close = getattr(workbook, "close", None)
        if callable(close):
            close()

    warning = (
        [f"Из Excel прочитано только {MAX_EXCEL_ROWS} строк — файл больше."]
        if rows_read > MAX_EXCEL_ROWS else []
    )
    return SourceText(
        text="\n".join(parts),
        pages=len(parts),
        file_format="XLSX",
        warnings=warning,
    )


def _read_plain_text(path: Path) -> SourceText:
    """TXT: UTF-8 (с BOM и без), затем cp1251 — самый частый случай."""
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            text = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        return SourceText(text=text, pages=text.count("\n") + 1,
                          file_format="TXT")
    raise RequisitesFileError(
        "Не удалось прочитать текстовый файл: неизвестная кодировка."
    )


def _read_with_document_reader(path: Path) -> SourceText:
    """
    PDF, DOC и RTF читает общий читатель документов.

    Отмена — свой Event: читатель принимает её как threading.Event, а у
    импорта реквизитов отдельной кнопки «Отменить» нет.
    """
    from services.recognition.reader import read_document

    cancel = threading.Event()
    pages = 0
    chunks: List[str] = []
    try:
        for page in read_document(path, cancel):
            pages += 1
            if page.text:
                chunks.append(page.text)
    except RequisitesFileError:
        raise
    except RuntimeError as exc:
        raise RequisitesFileError(str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 — читатель бросает разное
        logger.warning("Документ не прочитан (%s)", type(exc).__name__)
        raise RequisitesFileError(
            "Не удалось прочитать документ. Возможно, он повреждён или "
            "защищён паролем."
        ) from exc

    text = "\n".join(chunks)
    warnings: List[str] = []
    if _meaningful_chars(text) < MIN_MEANINGFUL_CHARS:
        raise RequisitesFileError(
            "В документе нет текстового слоя — это скан или фотография.\n\n"
            "Нажмите «Загрузить документы» в верхней панели: там "
            "распознавание по изображению (GigaChat Vision)."
        )
    return SourceText(
        text=text, pages=pages or 1, file_format=path.suffix.lstrip(".").upper(),
        warnings=warnings,
    )


def _looks_like_text(value: str) -> bool:
    """Похоже ли содержимое на текст документа (а не на шифр)."""
    return _meaningful_chars(value) >= MIN_MEANINGFUL_CHARS


def read_requisites_text(path: object,
                         cancel: Optional[object] = None) -> SourceText:
    """
    Читает файл реквизитов и возвращает текст.

    :param path: путь к файлу
    :param cancel: необязательный threading.Event — читатель документов
        проверяет его между страницами
    :raises RequisitesFileError: файл не найден, формат не поддержан,
        файл больше лимита, текста в файле нет
    """
    file_path = Path(str(path))
    if not file_path.is_file():
        raise RequisitesFileError(f"Файл не найден: {file_path.name}")

    suffix = file_path.suffix.lower()
    if suffix == LEGACY_EXCEL_SUFFIX:
        raise RequisitesFileError(
            "Старый формат Excel (.xls) не поддерживается.\n\n"
            "Откройте файл в Excel и сохраните его как «Книга Excel "
            "(*.xlsx)» — после этого импорт прочитает реквизиты."
        )
    if suffix not in SUPPORTED_SUFFIXES:
        supported = ", ".join(SUPPORTED_SUFFIXES)
        raise RequisitesFileError(
            f"Формат {suffix or 'без расширения'} не поддерживается.\n\n"
            f"Допустимые форматы: {supported}."
        )

    size = file_path.stat().st_size
    if size > MAX_FILE_BYTES:
        raise RequisitesFileError(
            f"Файл больше {MAX_FILE_BYTES // (1024 * 1024)} МБ — "
            "импорт ограничен для защиты памяти."
        )

    logger.info(
        "Импорт реквизитов: чтение файла формата %s (размер=%s байт)",
        suffix, size,
    )
    if suffix == ".docx":
        source = _read_docx(file_path)
    elif suffix == ".xlsx":
        source = _read_xlsx(file_path)
    elif suffix == ".txt":
        source = _read_plain_text(file_path)
    else:
        source = _read_with_document_reader(file_path)

    source.text = _truncate(source.text, source.warnings)
    # Проверка «текст вообще есть» разная по форматам: у PDF/DOC/RTF скан
    # ловится в _read_with_document_reader (там есть страницы и картинки),
    # а для DOCX/XLSX/TXT достаточно непустого текста — короткая записка
    # «ИНН 7707654321» в txt-файле тоже имеет право на импорт.
    if not source.text.strip():
        raise RequisitesFileError(
            "В файле не оказалось текста: реквизиты не из чего собрать.\n\n"
            "Если файл — скан, нажмите «Загрузить документы» в верхней "
            "панели (там распознавание по изображению)."
        )
    return source
