#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Блоки «Водитель и транспорт» и «Груз» окна ЭТрН (PLAN-A, S1.4).

Вынесены из `ui/etrn_dialog.py` как строители: получают окно (`dialog`),
создают виджеты и оставляют атрибуты на окне — логика и тесты не меняются.
"""

from __future__ import annotations

from core.etrn.format import DEFAULT_LEASE_DOC, OWNERSHIP_TYPES
from ui.etrn.constants import CARGO_COLUMNS

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QComboBox, QHeaderView, QLabel, QLineEdit, QPushButton, QTableWidget,
)


def build_vehicle_block(dialog) -> None:
    form = dialog._group("Водитель и транспорт")
    driver = dialog.contract.driver or {}
    dialog.driver_label = QLabel(str(driver.get("full_name") or "—"))
    form.addRow("Водитель:", dialog.driver_label)

    dialog.vehicle_type = QLineEdit("Седельный тягач")
    form.addRow("Тип тягача *:", dialog.vehicle_type)

    dialog.vehicle_capacity = QLineEdit("")
    dialog.vehicle_capacity.setPlaceholderText("тонн, например 18")
    form.addRow("Грузоподъёмность тягача *:", dialog.vehicle_capacity)

    dialog.vehicle_volume = QLineEdit("")
    dialog.vehicle_volume.setPlaceholderText("куб. м, например 99")
    form.addRow("Вместимость тягача *:", dialog.vehicle_volume)

    dialog.trailer_type = QLineEdit("Специальный полуприцеп")
    form.addRow("Тип прицепа:", dialog.trailer_type)

    dialog.trailer_capacity = QLineEdit("")
    form.addRow("Грузоподъёмность прицепа:", dialog.trailer_capacity)

    dialog.trailer_volume = QLineEdit("")
    form.addRow("Вместимость прицепа:", dialog.trailer_volume)

    # ── Владение тягачом и основание (аренда/лизинг) ──
    dialog.owner_type = QComboBox()
    for code, label in OWNERSHIP_TYPES:
        dialog.owner_type.addItem(label, code)
    dialog.owner_type.currentIndexChanged.connect(dialog._on_ownership_changed)
    form.addRow("Владение тягачом *:", dialog.owner_type)

    dialog.lease_doc_name = QLineEdit(DEFAULT_LEASE_DOC)
    form.addRow("Основание (документ):", dialog.lease_doc_name)
    dialog.lease_number = QLineEdit("")
    form.addRow("Номер документа:", dialog.lease_number)
    dialog.lease_date = QLineEdit("")
    dialog.lease_date.setPlaceholderText("ДД.ММ.ГГГГ")
    form.addRow("Дата документа:", dialog.lease_date)
    dialog.lease_inn = QLineEdit("")
    dialog.lease_inn.setPlaceholderText("ИНН арендодателя / лизингодателя")
    form.addRow("ИНН владельца:", dialog.lease_inn)

    # ── Владение прицепом ──
    dialog.trailer_owner_type = QComboBox()
    for code, label in OWNERSHIP_TYPES:
        dialog.trailer_owner_type.addItem(label, code)
    dialog.trailer_owner_type.currentIndexChanged.connect(
        dialog._on_trailer_ownership_changed
    )
    form.addRow("Владение прицепом *:", dialog.trailer_owner_type)

    dialog.trailer_lease_number = QLineEdit("")
    form.addRow("Прицеп: номер документа:", dialog.trailer_lease_number)
    dialog.trailer_lease_date = QLineEdit("")
    form.addRow("Прицеп: дата документа:", dialog.trailer_lease_date)
    dialog.trailer_lease_inn = QLineEdit("")
    form.addRow("Прицеп: ИНН владельца:", dialog.trailer_lease_inn)

    dialog._on_ownership_changed()
    dialog._on_trailer_ownership_changed()
    dialog._apply_known_tech()

    dialog.btn_save_truck_models = QPushButton(
        "💾 Запомнить грузоподъёмность и вместимость для марок ТС"
    )
    dialog.btn_save_truck_models.setToolTip(
        "Сохранить значения в справочник моделей: следующие машины этих "
        "марок заполнятся автоматически"
    )
    dialog.btn_save_truck_models.clicked.connect(dialog._on_save_truck_models)
    form.addRow("", dialog.btn_save_truck_models)


def build_cargo_block(dialog) -> None:
    form = dialog._group("Груз")
    dialog.cargo_table = QTableWidget(len(dialog.vehicles), len(CARGO_COLUMNS))
    dialog.cargo_table.setHorizontalHeaderLabels(list(CARGO_COLUMNS))
    dialog.cargo_table.verticalHeader().setVisible(False)
    dialog.cargo_table.setMinimumHeight(120)
    # Колонки тянутся по ширине окна: горизонтальной прокрутки нет.
    header = dialog.cargo_table.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.Stretch)
    dialog.cargo_table.verticalHeader().setDefaultSectionSize(26)
    dialog.cargo_table.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
    dialog._fill_cargo_table()
    form.addRow(dialog.cargo_table)

    # Наблюдатели: по автомобилям Jetour и Votour в файл добавляются
    # копии для трёх участников ЭДО — оператор должен это видеть.
    dialog.watchers_label = QLabel("")
    dialog.watchers_label.setWordWrap(True)
    dialog.watchers_label.setStyleSheet("color: #6c8ebf;")
    form.addRow(dialog.watchers_label)
    # Таблица уже заполнена до создания метки — выставляем текст сразу.
    dialog._update_watchers_label()

    dialog.btn_save_models = QPushButton(
        "💾 Запомнить массу и габариты для этих моделей"
    )
    dialog.btn_save_models.setToolTip(
        "Сохранить значения таблицы в справочник моделей: следующие "
        "машины этих моделей заполнятся автоматически"
    )
    dialog.btn_save_models.clicked.connect(dialog._on_save_cargo_models)
    form.addRow("", dialog.btn_save_models)

    dialog.btn_suggest_specs = QPushButton("🤖 Подсказать характеристики")
    dialog.btn_suggest_specs.setToolTip(
        "Заполнить пустые массу и габариты: справочник моделей, затем "
        "черновик GigaChat — с подтверждением, без автозамены"
    )
    dialog.btn_suggest_specs.clicked.connect(dialog._on_suggest_specs)
    form.addRow("", dialog.btn_suggest_specs)
