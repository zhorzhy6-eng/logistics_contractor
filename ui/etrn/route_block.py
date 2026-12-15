#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Блок «Погрузка» окна ЭТрН (PLAN-A, S1.4).

Вынесен из `ui/etrn_dialog.py` как строитель: получает окно (`dialog`),
создаёт виджеты и оставляет атрибуты на окне — логика и тесты не меняются.
"""

from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QComboBox, QLabel, QLineEdit, QPushButton

from ui.etrn.formatting import _clean_point_address, _short_city


def build_loading_block(dialog) -> None:
    form = dialog._group("Погрузка")
    # В списке — только номер и город: длинный адрес в выпадающем списке
    # обрезается и читается плохо (жалоба 08.12.2026). Полный адрес
    # показывается отдельной строкой под списком.
    dialog.loading_combo = QComboBox()
    for number, point in enumerate(dialog.contract.loadings or [], start=1):
        dialog.loading_combo.addItem(
            f"Место погрузки {number} — {_short_city(point)}", number,
        )
    if dialog.loading_combo.count() == 0:
        dialog.loading_combo.addItem("—", 0)
    dialog.loading_combo.currentIndexChanged.connect(dialog._on_loading_point_changed)
    # Выбор нужен только когда мест погрузки несколько; в Т1 блок
    # `СвПогруз` один, поэтому выбирается место текущей накладной.
    dialog.loading_combo.setVisible(len(dialog.contract.loadings or []) > 1)
    form.addRow("Место погрузки:", dialog.loading_combo)

    loading = dialog._loading_point()
    record = dialog._point_record(loading, "loading")

    dialog.loading_address_label = QLabel(_clean_point_address(loading.get("address")))
    dialog.loading_address_label.setWordWrap(True)
    dialog.loading_address_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    dialog.loading_address_label.setStyleSheet(
        "padding: 6px; background: rgba(255,255,255,0.04); border-radius: 4px;"
    )
    form.addRow("Адрес погрузки:", dialog.loading_address_label)

    # Дата подачи: строка точки → плановая дата из «Договора» → дата
    # договора. Оператор заполняет плановые даты, а не строку точки.
    header = dialog.contract.contract or {}
    default_date = (
        str(loading.get("date") or "").strip()
        or str(header.get("loading_plan_date") or "").strip()
        or str(header.get("date") or "").strip()
    )
    dialog.loading_date = QLineEdit(default_date)
    form.addRow("Дата погрузки *:", dialog.loading_date)

    window_start = ""
    window_text = str(loading.get("time_window") or "").strip()
    if window_text:
        window_start = window_text.split("-")[0].strip()
    dialog.loading_time = QLineEdit(window_start)
    dialog.loading_time.setPlaceholderText("ЧЧ:ММ (по умолчанию — начало окна)")
    form.addRow("Время прибытия *:", dialog.loading_time)

    dialog.loading_depart_time = QLineEdit("")
    form.addRow("Время убытия:", dialog.loading_depart_time)

    dialog.loading_timezone = QLineEdit(str(record.get("timezone") or ""))
    dialog.loading_timezone.setPlaceholderText("+03:00")
    form.addRow("Часовой пояс:", dialog.loading_timezone)

    dialog.terminal_combo = QComboBox()
    dialog._load_terminals()
    dialog.terminal_combo.currentIndexChanged.connect(dialog._on_terminal_selected)
    form.addRow("Склад погрузки:", dialog.terminal_combo)

    dialog.terminal_name = QLineEdit("")
    dialog.terminal_name.setPlaceholderText("если погрузка на терминале")
    form.addRow("Терминал (наименование):", dialog.terminal_name)

    dialog.terminal_inn = QLineEdit("")
    form.addRow("Терминал (ИНН):", dialog.terminal_inn)

    dialog.terminal_kpp = QLineEdit("")
    form.addRow("Терминал (КПП):", dialog.terminal_kpp)

    dialog.terminal_phone = QLineEdit("")
    form.addRow("Терминал (телефон):", dialog.terminal_phone)

    dialog.btn_terminal_save = QPushButton("Сохранить склад в справочник")
    dialog.btn_terminal_save.clicked.connect(dialog._on_save_terminal)
    form.addRow("", dialog.btn_terminal_save)
