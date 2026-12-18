#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Окно «Справочник моделей».

Зачем отдельное окно
--------------------
Масса перевозимого авто и грузоподъёмность тягача нужны в каждом титуле,
а в заявке их нет. Заполнять их в накладной по одной машине долго, если
моделей несколько десятков. Здесь справочник видно целиком: править,
добавлять, импортировать CSV (собранный из ОТТС или вручную) и
экспортировать шаблон.

Правила
-------
- Вид записи: «Авто (груз)», «Тягач», «Прицеп» — от него зависит, какие
  поля попадут в титул.
- Пустые клетки не затирают сохранённое: `save_spec` дополняет запись.
- Ключ модели нормализуется сервисом: комплектация в названии не мешает.
"""

import csv
import logging

from PyQt5.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
    QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from db.crud.vehicles import list_vehicle_models
from services.etrn.model_specs import (
    KIND_CARGO,
    KIND_TRAILER,
    KIND_TRUCK,
    import_rows,
    list_specs,
    save_spec,
)

logger = logging.getLogger("ui.model_specs_dialog")

#: Подписи видов записи (в CSV и в базе — коды).
KIND_TITLES = {
    KIND_CARGO: "Авто (груз)",
    KIND_TRUCK: "Тягач",
    KIND_TRAILER: "Прицеп",
}

#: Колонки таблицы: (заголовок, поле справочника).
COLUMNS = (
    ("Вид", None),
    ("Модель", "title"),
    ("Источник", "source"),
    ("Масса, кг", "mass_kg"),
    ("Длина, м", "length_m"),
    ("Ширина, м", "width_m"),
    ("Высота, м", "height_m"),
    ("Объём, м³", "volume_m3"),
    ("Грузопод., т", "capacity_t"),
)

#: Заголовки CSV-шаблона.
CSV_COLUMNS = ("kind", "model", "mass_kg", "length_m", "width_m", "height_m",
               "volume_m3", "capacity_t")


class ModelSpecsDialog(QDialog):
    """Просмотр, правка и импорт справочника моделей."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Справочник моделей")
        self.setMinimumSize(900, 480)

        layout = QVBoxLayout(self)
        hint = QLabel(
            "Масса и габариты перевозимого авто, грузоподъёмность и "
            "вместимость тягача и прицепа. Комплектация в названии не важна: "
            "«GS8IIFL GX Premium» и «GS8IIFL GT» — одна модель."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels([title for title, _field in COLUMNS])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        layout.addWidget(self.table)

        buttons = QHBoxLayout()
        self.btn_add = QPushButton("➕ Добавить строку")
        self.btn_add.clicked.connect(self._on_add)
        buttons.addWidget(self.btn_add)

        self.btn_from_db = QPushButton("📋 Модели из базы")
        self.btn_from_db.setToolTip(
            "Добавить в таблицу все модели перевозимых машин из сохранённых "
            "договоров — останется вписать массу и габариты"
        )
        self.btn_from_db.clicked.connect(self._on_add_from_db)
        buttons.addWidget(self.btn_from_db)

        self.btn_import = QPushButton("📥 Импорт CSV")
        self.btn_import.clicked.connect(self._on_import)
        buttons.addWidget(self.btn_import)

        self.btn_export = QPushButton("📤 Экспорт CSV")
        self.btn_export.clicked.connect(self._on_export)
        buttons.addWidget(self.btn_export)

        self.btn_builtin = QPushButton("↺ Вернуть проверенные данные")
        self.btn_builtin.setToolTip(
            "Заменить все записи встроенным справочником (GAC, Jetour, "
            "Aion, типовые тягачи и прицепы). Черновики GigaChat уйдут."
        )
        self.btn_builtin.clicked.connect(self._on_restore_builtin)
        buttons.addWidget(self.btn_builtin)

        buttons.addStretch(1)
        self.btn_save = QPushButton("💾 Сохранить")
        self.btn_save.clicked.connect(self._on_save)
        buttons.addWidget(self.btn_save)

        close_button = QPushButton("Закрыть")
        close_button.clicked.connect(self.accept)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)

        self.fill_table()

    # ─────────────────────────────────────────────────────────
    # Таблица
    # ─────────────────────────────────────────────────────────

    def fill_table(self) -> None:
        """Перечитывает справочник в таблицу."""
        try:
            rows = list_specs()
        except Exception as exc:  # noqa: BLE001 — окно не должно падать
            logger.warning("Справочник моделей: %s", type(exc).__name__)
            rows = []
        self.table.setRowCount(0)
        for row in rows:
            self._append_row(row)

    def _append_row(self, data=None) -> None:
        data = data or {}
        row = self.table.rowCount()
        self.table.insertRow(row)
        kind = data.get("kind") or KIND_CARGO
        combo = QComboBox()
        for code, title in KIND_TITLES.items():
            combo.addItem(title, code)
        index = combo.findData(kind)
        combo.setCurrentIndex(index if index >= 0 else 0)
        self.table.setCellWidget(row, 0, combo)
        for column, (_title, field) in enumerate(COLUMNS[1:], start=1):
            value = data.get(field) or ""
            if field == "title":
                value = data.get("title") or ""
            self.table.setItem(row, column, QTableWidgetItem(str(value)))
        self.table.setColumnWidth(1, 260)

    def rows(self):
        """Строки таблицы в виде словарей для save_spec/CSV."""
        result = []
        for row in range(self.table.rowCount()):
            widget = self.table.cellWidget(row, 0)
            kind = widget.currentData() if isinstance(widget, QComboBox) else KIND_CARGO
            values = {"kind": kind}
            for column, (_title, field) in enumerate(COLUMNS[1:], start=1):
                item = self.table.item(row, column)
                values[field] = item.text().strip() if item else ""
            if values.get("title"):
                result.append(values)
        return result

    # ─────────────────────────────────────────────────────────
    # Кнопки
    # ─────────────────────────────────────────────────────────

    def _on_add(self) -> None:
        self._append_row({})
        self.table.scrollToBottom()

    def _on_add_from_db(self) -> None:
        """
        Добавляет в таблицу модели перевозимых машин из сохранённых договоров.

        Пустые значения оператор заполнит сам — смысл в том, чтобы не
        выписывать модели вручную: в базе их несколько десятков.
        """
        try:
            models = list_vehicle_models()
        except Exception as exc:  # noqa: BLE001 — окно не должно падать
            logger.warning("Модели из базы: %s", type(exc).__name__)
            models = []
        if not models:
            QMessageBox.information(
                self, "Справочник моделей",
                "В сохранённых договорах нет моделей машин.",
            )
            return
        existing = {
            str(row.get("title") or "").strip()
            for row in self.rows()
        }
        added = 0
        for model in models:
            if model in existing:
                continue
            self._append_row({"kind": KIND_CARGO, "title": model})
            existing.add(model)
            added += 1
        if not added:
            QMessageBox.information(
                self, "Справочник моделей",
                "Все модели из базы уже есть в таблице.",
            )
            return
        logger.info("Моделей из базы добавлено: %s", added)
        QMessageBox.information(
            self, "Справочник моделей",
            f"Добавлено моделей: {added}. Впишите массу и габариты и нажмите "
            "«Сохранить».",
        )

    def _on_save(self) -> None:
        saved = 0
        for row in self.rows():
            kind = row["kind"]
            model = row["title"]
            values = {
                key: row[key]
                for key in ("mass_kg", "length_m", "width_m", "height_m",
                            "volume_m3", "capacity_t")
                if row.get(key)
            }
            if values and save_spec(kind, model, values):
                saved += 1
        if not saved:
            QMessageBox.warning(
                self, "Справочник моделей",
                "Нечего сохранять: заполните модель и хотя бы одно значение.",
            )
            return
        self.fill_table()
        QMessageBox.information(
            self, "Справочник моделей", f"Сохранено моделей: {saved}."
        )

    def _on_restore_builtin(self) -> None:
        """
        Заменяет записи встроенным справочником.

        Нужна, когда в справочник когда-то попали черновики GigaChat и
        сохранились как ручные: встроенные данные собраны по официальным
        источникам, и для типовых моделей их стоит вернуть.
        """
        from services.etrn.model_specs import load_builtin_specs

        answer = QMessageBox.question(
            self, "Проверенные данные",
            "Заменить ВСЕ записи справочника встроенным набором?\n\n"
            "Ручные правки будут потеряны: для моделей из встроенного "
            "справочника вернутся проверенные масса и габариты.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        changed = load_builtin_specs(overwrite_all=True)
        self.fill_table()
        QMessageBox.information(
            self, "Проверенные данные",
            f"Записей обновлено: {changed}."
            if changed else "Обновлять было нечего.",
        )

    def _on_import(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self, "Импорт справочника моделей", "", "CSV (*.csv)"
        )
        if not path:
            return
        try:
            saved, skipped = import_rows(self._read_csv(path))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Импорт моделей: %s", type(exc).__name__)
            QMessageBox.warning(
                self, "Справочник моделей", "Не удалось прочитать CSV."
            )
            return
        self.fill_table()
        QMessageBox.information(
            self, "Справочник моделей",
            f"Импорт: сохранено {saved}, пропущено {skipped}.",
        )

    def _on_export(self) -> None:
        path, _filter = QFileDialog.getSaveFileName(
            self, "Экспорт справочника моделей", "model_specs.csv", "CSV (*.csv)"
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8-sig", errors="strict", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
                writer.writeheader()
                for row in self.rows():
                    writer.writerow({
                        "kind": row["kind"],
                        "model": row["title"],
                        **{
                            key: row.get(key, "")
                            for key in CSV_COLUMNS[2:]
                        },
                    })
        except OSError as exc:
            logger.warning("Экспорт моделей: %s", type(exc).__name__)
            QMessageBox.warning(
                self, "Справочник моделей", "Не удалось записать файл."
            )
            return
        QMessageBox.information(
            self, "Справочник моделей", "Справочник выгружен в CSV."
        )

    @staticmethod
    def _read_csv(path: str):
        """Читает CSV в utf-8 (с BOM) или cp1251 — Excel сохраняет по-разному."""
        for encoding in ("utf-8-sig", "cp1251"):
            try:
                with open(path, "r", encoding=encoding, errors="strict", newline="") as handle:
                    return list(csv.DictReader(handle))
            except UnicodeDecodeError:
                continue
        return []


__all__ = ["CSV_COLUMNS", "KIND_TITLES", "ModelSpecsDialog"]
