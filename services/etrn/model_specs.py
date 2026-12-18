#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Справочник моделей: масса и габариты перевозимого авто, параметры ТС.

Зачем
-----
Схема ЭТрН требует у позиции груза массу брутто, у тягача и прицепа —
грузоподъёмность и вместимость. В заявке этих данных нет, а «Проверка
данных» показывает их каждый раз. Модель машины от рейса к рейсу не
меняется, поэтому значения запоминаются один раз.

Почему не только по VIN
-----------------------
Память по VIN (`vehicle_sizes`) работает, когда машина уже приезжала.
Справочник моделей — уровень выше: новая машина той же модели сразу
получает массу и габариты, без истории.

Ключ — нормализованное имя модели
---------------------------------
«GS8IIFL GX Premium», «GS8IIFL GT» и «GAC GS8» — одна модель: комплектация
и «шумовые» слова отбрасываются. Нормализация — доменное правило, поэтому
живёт в сервисе, а CRUD пишет то, что ему дали.

Границы
-------
Здесь нет Qt и сети: только нормализация, чтение и запись. Заполнение
справочника — руками в окне или импортом CSV (шаг B).
"""

import csv
import logging
import os
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

from db.connection import get_connection

logger = logging.getLogger("services.etrn.model_specs")

#: Виды записей: перевозимое авто, тягач, прицеп.
KIND_CARGO = "cargo"
KIND_TRUCK = "truck"
KIND_TRAILER = "trailer"

KINDS = (KIND_CARGO, KIND_TRUCK, KIND_TRAILER)

#: Поля, которые хранит справочник (по видам).
CARGO_FIELDS = ("mass_kg", "length_m", "width_m", "height_m", "volume_m3")
TRUCK_FIELDS = ("capacity_t", "volume_m3")
SPEC_FIELDS = ("mass_kg", "length_m", "width_m", "height_m", "volume_m3", "capacity_t")

#: Комплектации и «шумовые» слова: в ключ модели не попадают. Список
#: собран по реальным записям базы оператора («GS8IIFL GX Premium»,
#: «GS4 GL 4WD», «S9 SX Premium», «JETOUR X70PLUS 1.6T 7DCT»).
_SPEC_WORDS = frozenset({
    "gx", "gl", "gb", "gt", "gs", "sx", "se", "le", "xe",
    "premium", "luxury", "comfort", "standard", "elegance", "sport",
    "plus", "pro", "max", "ultra", "flagship", "limited", "edition",
    "4wd", "2wd", "awd", "rwd", "fwd", "4x4", "4x2", "6x4",
    "mt", "at", "dct", "cvt", "amt", "at8", "dct7", "dct6",
    "lwb", "swb", "fl", "ii", "i", "new", "restyling",
    # Русские комплектации: в справочнике пишут «Комфорт», «Премиум».
    "комфорт", "премиум", "люкс", "элеганс", "стандарт", "гос",
    # Гибридные технологии в названии: «PHEV», «i-DM», «1DHT».
    "phev", "hev", "mhev", "dht", "idm", "dmi",
})

#: Двигатель и коробка в названии: «1.6T», «2.0», «1.5TD», «7DCT», «8AT».
_ENGINE_RE = re.compile(r"^\d{1,2}[.,]\d+[a-zа-я]{0,3}$")
_GEARBOX_RE = re.compile(r"^\d{1,2}(dct|cvt|at|mt|amt)$")


def normalize_model(value: Any) -> str:
    """
    Нормализованный ключ модели.

    «GS8IIFL GX Premium» → «gs8iifl»; «JETOUR X70PLUS 1.6T 7DCT» →
    «jetourx70plus»; «GAC GS8» → «gacgs8». Комплектация, двигатель и
    коробка отбрасываются: масса от них не зависит.
    """
    text = str(value or "").casefold().replace("ё", "е")
    # Точки оставляем внутри токена: «1.6T» — это двигатель, его надо
    # распознать и отбросить, а не разрывать на «1» и «6T».
    tokens = [token.strip(".") for token in re.findall(r"[a-zа-я0-9.]+", text)]
    tokens = [token for token in tokens if token]
    kept: List[str] = []
    for token in tokens:
        if token in _SPEC_WORDS:
            continue
        if _ENGINE_RE.match(token) or _GEARBOX_RE.match(token):
            continue
        kept.append(token)
    return "".join(kept)


def key_variants(model: str) -> List[str]:
    """
    Варианты ключа для поиска: полный и без первого слова-бренда.

    «gacgs8» → ['gacgs8', 'gs8']: в базе бренд то есть, то нет. Порядок
    важен: точное совпадение полного ключа приоритетнее.
    """
    full = normalize_model(model)
    variants = [full] if full else []
    text = str(model or "").casefold().replace("ё", "е")
    tokens = [token.strip(".") for token in re.findall(r"[a-zа-я0-9.]+", text)]
    tokens = [token for token in tokens if token]
    cleaned = [
        token for token in tokens
        if token not in _SPEC_WORDS
        and not _ENGINE_RE.match(token)
        and not _GEARBOX_RE.match(token)
    ]
    if len(cleaned) > 1:
        tail = normalize_model(" ".join(cleaned[1:]))
        if tail and tail not in variants:
            variants.append(tail)
    return variants


def _clean_value(value: Any) -> str:
    """Значение из формы/CSV в строку без единиц измерения."""
    text = str(value or "").strip().replace(",", ".")
    text = re.sub(r"[^\d.]", "", text)
    if not text:
        return ""
    try:
        number = float(text)
    except ValueError:
        return ""
    if number <= 0:
        return ""
    return f"{number:g}"


def _clean_payload(values: Dict[str, Any]) -> Dict[str, str]:
    payload: Dict[str, str] = {}
    for field in SPEC_FIELDS:
        cleaned = _clean_value((values or {}).get(field))
        if cleaned:
            payload[field] = cleaned
    return payload


def get_spec(kind: str, model: str) -> Optional[Dict[str, str]]:
    """
    Ищет запись справочника по модели.

    Сначала точное совпадение полного ключа, затем без бренда («GS8» для
    «GAC GS8»), затем по началу ключа — но только если такой кандидат
    единственный: две разные модели с общим префиксом дают неопределённость.
    """
    kind = str(kind or "").strip()
    variants = key_variants(model)
    if not kind or not variants:
        return None
    conn = get_connection()
    try:
        cursor = conn.cursor()
        for key in variants:
            cursor.execute(
                "SELECT * FROM model_specs WHERE kind = ? AND model_key = ?",
                (kind, key),
            )
            row = cursor.fetchone()
            if row:
                cols = [desc[0] for desc in cursor.description]
                return dict(zip(cols, row))
        # Префиксный поиск: «gs8iifl» → запись «gs8», если она одна.
        for key in variants[:1]:
            cursor.execute(
                "SELECT * FROM model_specs WHERE kind = ? AND "
                "(? LIKE model_key || '%' OR model_key LIKE ? || '%')",
                (kind, key, key),
            )
            rows = cursor.fetchall()
            if len(rows) == 1:
                cols = [desc[0] for desc in cursor.description]
                return dict(zip(cols, rows[0]))
        return None
    finally:
        conn.close()


def save_spec(kind: str, model: str, values: Dict[str, Any],
              source: str = "manual") -> bool:
    """
    Запоминает параметры модели; пустые значения не затирают сохранённые.

    :return: True, если запись создана или обновлена
    """
    kind = str(kind or "").strip()
    key = normalize_model(model)
    payload = _clean_payload(values)
    if not kind or not key or not payload:
        return False

    conn = None
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM model_specs WHERE kind = ? AND model_key = ?",
            (kind, key),
        )
        row = cursor.fetchone()
        if row:
            cols = [desc[0] for desc in cursor.description]
            current = dict(zip(cols, row))
            merged = {
                field: payload.get(field) or current.get(field) or ""
                for field in SPEC_FIELDS
            }
            cursor.execute(
                "UPDATE model_specs SET title = ?, mass_kg = ?, length_m = ?, "
                "width_m = ?, height_m = ?, volume_m3 = ?, capacity_t = ?, "
                "source = ?, updated_at = CURRENT_TIMESTAMP "
                "WHERE kind = ? AND model_key = ?",
                (
                    str(model or "").strip() or current.get("title", ""),
                    merged["mass_kg"], merged["length_m"], merged["width_m"],
                    merged["height_m"], merged["volume_m3"], merged["capacity_t"],
                    source, kind, key,
                ),
            )
        else:
            cursor.execute(
                "INSERT INTO model_specs (kind, model_key, title, mass_kg, "
                "length_m, width_m, height_m, volume_m3, capacity_t, source) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    kind, key, str(model or "").strip(),
                    payload.get("mass_kg", ""), payload.get("length_m", ""),
                    payload.get("width_m", ""), payload.get("height_m", ""),
                    payload.get("volume_m3", ""), payload.get("capacity_t", ""),
                    source,
                ),
            )
        conn.commit()
        # В лог — только ключ модели и вид: значения — данные, но длинные.
        logger.info("Модель сохранена: %s/%s", kind, key)
        return True
    except Exception as exc:  # noqa: BLE001 — окно не должно падать
        logger.error("Модель не сохранена: %s", type(exc).__name__)
        if conn:
            conn.rollback()
        return False
    finally:
        if conn:
            conn.close()


def list_specs(kind: Optional[str] = None) -> List[Dict[str, Any]]:
    """Все записи справочника (или одного вида) по алфавиту."""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        if kind:
            cursor.execute(
                "SELECT * FROM model_specs WHERE kind = ? "
                "ORDER BY model_key COLLATE NOCASE",
                (str(kind),),
            )
        else:
            cursor.execute(
                "SELECT * FROM model_specs ORDER BY kind, model_key COLLATE NOCASE"
            )
        rows = cursor.fetchall()
        cols = [desc[0] for desc in cursor.description]
        return [dict(zip(cols, row)) for row in rows]
    finally:
        conn.close()


def import_rows(rows: Iterable[Dict[str, Any]]) -> Tuple[int, int]:
    """
    Импорт CSV: (сколько сохранено, сколько пропущено).

    Ожидаемые колонки — kind, model, и любые из SPEC_FIELDS. Строка без
    вида или модели пропускается: без ключа её не к чему привязать.
    """
    saved = 0
    skipped = 0
    for row in rows or []:
        kind = str(row.get("kind") or "").strip().lower()
        model = str(row.get("model") or "").strip()
        if kind not in KINDS or not model:
            skipped += 1
            continue
        if save_spec(kind, model, row, source="import"):
            saved += 1
        else:
            skipped += 1
    logger.info("Импорт моделей: сохранено %s, пропущено %s", saved, skipped)
    return saved, skipped


def builtin_specs_path() -> str:
    """Путь к встроенному справочнику моделей (data/etrn/model_specs.csv)."""
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(root, "data", "etrn", "model_specs.csv")


def load_builtin_specs(
    overwrite_llm: bool = True,
    overwrite_all: bool = False,
) -> int:
    """
    Заполняет справочник встроенными моделями.

    Зачем: без этого оператор открывает накладную, видит «не заполнена
    масса» и должен сам догадаться импортировать CSV. Встроенный справочник
    снимает этот шаг: GAC, Jetour, Aion и типовые ТС уже размечены.

    Правила перезаписи:
      * записи нет — добавляем (`source="builtin"`);
      * запись есть, но это черновик GigaChat (`source="llm"`) — заменяем:
        встроенные данные собраны по официальным источникам и точнее;
      * `manual`, `import`, `builtin` — НЕ трогаем: оператор правил руками.

    :param overwrite_llm: заменять ли черновики нейросети
    :param overwrite_all: заменить ВСЁ (кнопка «Вернуть проверенные данные»):
        нужна, когда черновик когда-то сохранили как ручной и он остался
    :return: сколько моделей добавлено или исправлено
    """
    path = builtin_specs_path()
    if not os.path.exists(path):
        logger.info("Встроенный справочник моделей не найден")
        return 0
    changed = 0
    try:
        with open(path, "r", encoding="utf-8-sig", errors="strict", newline="") as handle:
            for row in csv.DictReader(handle):
                kind = str(row.get("kind") or "").strip().lower()
                model = str(row.get("model") or "").strip()
                if kind not in KINDS or not model:
                    continue
                if not overwrite_all:
                    existing = get_spec(kind, model)
                    if existing:
                        source = str(existing.get("source") or "").strip()
                        if not (overwrite_llm and source == "llm"):
                            continue
                if save_spec(kind, model, row, source="builtin"):
                    changed += 1
    except OSError as exc:
        logger.warning("Встроенный справочник не прочитан: %s", type(exc).__name__)
        return 0
    if changed:
        logger.info("Встроенный справочник моделей: обновлено %s", changed)
    return changed


__all__ = [
    "CARGO_FIELDS",
    "builtin_specs_path",
    "load_builtin_specs",
    "KIND_CARGO",
    "KIND_TRAILER",
    "KIND_TRUCK",
    "KINDS",
    "SPEC_FIELDS",
    "TRUCK_FIELDS",
    "get_spec",
    "import_rows",
    "key_variants",
    "list_specs",
    "normalize_model",
    "save_spec",
]
