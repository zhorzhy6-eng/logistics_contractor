# -*- coding: utf-8 -*-
"""
Импорт реквизитов организации из файла (Word, PDF, Excel).

Задача слоя: оператор получает реквизиты контрагента файлом (.docx, .pdf,
.xlsx, .txt, .rtf, .doc) и не должен перебивать их руками. Здесь живёт
вся логика, которая не зависит ни от Qt, ни от сети:

    text_source.py    — файл → текст (без сети, без Qt)
    extract.py        — текст → реквизиты (проверки форматов и подписей)
    merge.py          — слияние «файл + ЕГРЮЛ + банк» с приоритетами
    import_service.py — один вызов: путь → поля + отчёт для оператора

Сеть (DaData) — тоже здесь, но через клиента, которого можно подменить:
модуль не создаёт ключи и не зависит от интерфейса. Если DaData
недоступна, импорт всё равно возвращает то, что нашлось в файле.

Почему отдельный пакет, а не правка `services/recognition`: распознавание
документов — про GigaChat Vision и паспорта/договоры, а это узкий сценарий
«реквизиты из файла» с жёсткими проверками (контрольные цифры ИНН/ОГРН,
ключ счёта по БИК). Смешивать их значило бы ломать чужой контракт.
"""

from services.requisites.extract import (  # noqa: F401
    ExtractedRequisites,
    extract_requisites,
)
from services.requisites.import_service import (  # noqa: F401
    REQUISITE_FIELDS,
    RequisitesImportResult,
    import_requisites,
)
from services.requisites.merge import (  # noqa: F401
    MergedRequisites,
    merge_requisites,
)
from services.requisites.text_source import (  # noqa: F401
    LEGACY_EXCEL_SUFFIX,
    SUPPORTED_SUFFIXES,
    RequisitesFileError,
    SourceText,
    read_requisites_text,
)

__all__ = [
    "ExtractedRequisites",
    "extract_requisites",
    "REQUISITE_FIELDS",
    "RequisitesImportResult",
    "import_requisites",
    "MergedRequisites",
    "merge_requisites",
    "LEGACY_EXCEL_SUFFIX",
    "SUPPORTED_SUFFIXES",
    "RequisitesFileError",
    "SourceText",
    "read_requisites_text",
]
