# -*- coding: utf-8 -*-
"""
Окно «Входящая ЭТрН»: показывает разобранный титул грузоотправителя.

Зачем
-----
Накладную присылают контрагенты; чтобы не перебивать 15–20 полей руками,
окно показывает разобранные данные и по кнопке переносит их в форму.

Что показывает
--------------
Документ, стороны (с ИНН), перевозчик, водитель, тягач, прицеп, груз,
место погрузки, подписант — таблицей «раздел / поле / значение».
"""

from typing import Any, Callable, Dict, List, Optional

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from core.etrn.parser import incoming_summary


def _party_rows(prefix: str, party: Dict[str, Any]) -> List[tuple]:
    """Строки таблицы для стороны накладной."""
    labels = (
        ("name", "наименование"), ("inn", "ИНН"), ("kpp", "КПП"),
        ("ogrn", "ОГРН"), ("phone", "телефон"), ("address", "адрес"),
    )
    rows = []
    for key, label in labels:
        value = str(party.get(key) or "").strip()
        if value:
            rows.append((prefix, label, value))
    return rows


class IncomingTitleDialog(QDialog):
    """Просмотр входящей ЭТрН и перенос данных в форму."""

    def __init__(self, parent, title: Dict[str, Any],
                 on_apply: Callable[[Dict[str, Any]], None],
                 notes: Optional[List[str]] = None) -> None:
        super().__init__(parent)
        self.title = title
        self.on_apply = on_apply
        self.notes = list(notes or [])
        self.setWindowTitle("Входящая ЭТрН")
        self.resize(760, 560)

        layout = QVBoxLayout(self)
        summary = QLabel(incoming_summary(title))
        summary.setWordWrap(True)
        summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(summary)
        # Замечания о файле: имя не совпадает с @ИдФайл, повторная загрузка,
        # формат идентификатора. Не блокируют импорт, но видны сразу.
        if self.notes:
            warning = QLabel("\n".join(f"• {note}" for note in self.notes))
            warning.setWordWrap(True)
            warning.setStyleSheet("color: #d9534f;")
            layout.addWidget(warning)

        rows = self._rows(title)
        table = QTableWidget(len(rows), 3, self)
        table.setHorizontalHeaderLabels(["Раздел", "Поле", "Значение"])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeToContents,
        )
        table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeToContents,
        )
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        for row, (section, field, value) in enumerate(rows):
            table.setItem(row, 0, QTableWidgetItem(section))
            table.setItem(row, 1, QTableWidgetItem(field))
            table.setItem(row, 2, QTableWidgetItem(value))
        layout.addWidget(table)
        self.table = table

        buttons = QDialogButtonBox(self)
        self.btn_apply = QPushButton("📥 Заполнить форму")
        self.btn_apply.setToolTip(
            "Перенести данные накладной в поля формы: номер, стороны, "
            "транспорт и груз"
        )
        self.btn_apply.clicked.connect(self._apply)
        buttons.addButton(self.btn_apply, QDialogButtonBox.AcceptRole)
        self.btn_close = QPushButton("Закрыть")
        buttons.addButton(self.btn_close, QDialogButtonBox.RejectRole)
        layout.addWidget(buttons)

    @staticmethod
    def _rows(title: Dict[str, Any]) -> List[tuple]:
        """Строки «раздел / поле / значение» для всех блоков титула."""
        rows: List[tuple] = [
            ("Документ", "номер", str(title.get("number") or "")),
            ("Документ", "дата", str(title.get("date") or "")),
            ("Документ", "ИдФайл", str(title.get("id_file") or "")),
        ]
        if title.get("order_number"):
            rows.append(("Документ", "заявка", str(title["order_number"])))
        rows.extend(_party_rows("Грузоотправитель", title.get("sender") or {}))
        rows.extend(_party_rows("Грузополучатель", title.get("consignee") or {}))
        rows.extend(_party_rows("Перевозчик", title.get("carrier") or {}))
        if title.get("customer"):
            rows.extend(_party_rows("Заказчик", title["customer"]))

        driver = title.get("driver") or {}
        if driver.get("fio"):
            rows.append(("Водитель", "ФИО", str(driver["fio"])))
        if driver.get("phone"):
            rows.append(("Водитель", "телефон", str(driver["phone"])))
        licence = " ".join(filter(None, [
            str(driver.get("license_series") or ""),
            str(driver.get("license_number") or ""),
        ]))
        if licence.strip():
            rows.append(("Водитель", "ВУ", licence.strip()))
        if driver.get("license_date"):
            rows.append(("Водитель", "дата выдачи ВУ", str(driver["license_date"])))

        vehicle = title.get("vehicle") or {}
        if vehicle.get("plate"):
            rows.append(("Тягач", "госномер", str(vehicle["plate"])))
        if vehicle.get("brand"):
            rows.append(("Тягач", "марка", str(vehicle["brand"])))
        if vehicle.get("capacity"):
            rows.append(("Тягач", "грузоподъёмность", str(vehicle["capacity"])))
        if vehicle.get("volume"):
            rows.append(("Тягач", "вместимость", str(vehicle["volume"])))
        if vehicle.get("owner_type"):
            rows.append(("Тягач", "тип владения", str(vehicle["owner_type"])))

        trailer = title.get("trailer") or {}
        if trailer.get("plate"):
            rows.append(("Прицеп", "госномер", str(trailer["plate"])))
        if trailer.get("brand"):
            rows.append(("Прицеп", "марка", str(trailer["brand"])))

        loading = title.get("loading") or {}
        if loading.get("address"):
            rows.append(("Погрузка", "адрес", str(loading["address"])))
        if loading.get("datetime"):
            rows.append(("Погрузка", "дата и время подачи", str(loading["datetime"])))

        for index, item in enumerate(title.get("cargo") or [], start=1):
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            rows.append(("Груз", f"позиция {index}", name))

        signer = title.get("signer") or {}
        if signer.get("fio"):
            rows.append(("Подписант", "ФИО", str(signer["fio"])))
        if signer.get("position"):
            rows.append(("Подписант", "должность", str(signer["position"])))
        return rows

    def _apply(self) -> None:
        self.on_apply(self.title)
        self.accept()


__all__ = ["IncomingTitleDialog"]
