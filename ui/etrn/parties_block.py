#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Блок «Стороны» окна ЭТрН: заказчик, перевозчик, грузополучатели (PLAN-A, S1.4).

Вынесен из `ui/etrn_dialog.py` как строитель: функции получают окно
(`dialog`) и создают виджеты, сохраняя прежние имена атрибутов на окне —
логика и тесты не меняются. Qt-сигналы по-прежнему подключены к методам
окна.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from PyQt5.QtWidgets import (
    QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QVBoxLayout, QWidget,
)

from core.etrn.participants import known_participant_id
from services.etrn.profile import load_participant_ids


def build_parties_block(dialog) -> None:
    form = dialog._group("Стороны")
    customer = dialog.contract.customer or {}
    carrier = dialog.contract.carrier or {}
    own_inn = str(
        dialog.profile.get("organization_inn") or dialog.profile.get("inn") or ""
    ).strip()

    # Заказчик выбирается списком из справочника: их несколько
    # (JCS, ИП и другие), и вводить реквизиты руками каждый раз не
    # нужно (требование 11.12.2026). Поля ниже остаются для правки:
    # запись справочника главнее, ручной ввод — для разовых случаев.
    dialog.customer_combo = QComboBox()
    dialog._customer_records: List[Dict[str, Any]] = []
    dialog._customer_record: Optional[Dict[str, Any]] = None
    dialog._fill_customer_combo(customer)
    form.addRow("Заказчик перевозки (выберите):", dialog.customer_combo)

    # Заказчик перевозки: в Т1 у него обязательны наименование, ИНН и
    # телефон. Если в заявке его нет (частая ситуация), ввести можно
    # прямо здесь — иначе проверка показывала ошибку, которую негде
    # исправить (баг 07.12.2026).
    dialog.customer_name = QLineEdit(
        str(customer.get("full_name") or customer.get("short_name") or "")
    )
    dialog.customer_name.setPlaceholderText("наименование заказчика")
    form.addRow("Наименование заказчика *:", dialog.customer_name)

    customer_inn = str(customer.get("inn") or "").strip()
    if not customer_inn:
        # Заказчик — наша организация: ИНН уже есть в профиле.
        name = str(customer.get("full_name") or "").strip()
        if own_inn and (not name or dialog.profile.get("full_name") == name):
            customer_inn = own_inn
    dialog.customer_inn = QLineEdit(customer_inn)
    inn_row = QHBoxLayout()
    inn_row.setContentsMargins(0, 0, 0, 0)
    inn_row.addWidget(dialog.customer_inn)
    dialog.btn_find_customer_inn = QPushButton("🔎 ИНН")
    dialog.btn_find_customer_inn.setToolTip(
        "Найти ИНН заказчика в DaData по наименованию"
    )
    dialog.btn_find_customer_inn.setMinimumWidth(40)
    dialog.btn_find_customer_inn.clicked.connect(dialog._on_find_customer_inn)
    inn_row.addWidget(dialog.btn_find_customer_inn)
    inn_widget = QWidget()
    inn_widget.setLayout(inn_row)
    form.addRow("ИНН заказчика *:", inn_widget)

    # Телефон заказчика обязателен в Т1, а в карточке его часто нет
    # (DaData телефоны не отдаёт). Правится здесь и запоминается —
    # иначе оператор не понимает, где исправить ошибку проверки.
    # Если заказчик перевозки — наша же организация, телефон берём из
    # профиля: он там уже есть, второй раз вводить нечего.
    own_inn = str(
        dialog.profile.get("organization_inn") or dialog.profile.get("inn") or ""
    ).strip()
    customer_inn = str(customer.get("inn") or "").strip()
    customer_phone = str(customer.get("phone") or "").strip()
    if not customer_phone and own_inn and customer_inn == own_inn:
        customer_phone = str(dialog.profile.get("phone") or "").strip()
    dialog.customer_phone = QLineEdit(customer_phone)
    # Подсказки-примеры в этих полях не ставим: «+7 900 000-00-00»
    # выглядел как введённый номер, хотя полем он не является.
    dialog.customer_phone.setPlaceholderText("")
    customer_row = QHBoxLayout()
    customer_row.setContentsMargins(0, 0, 0, 0)
    customer_row.addWidget(dialog.customer_phone)
    dialog.btn_save_customer_phone = QPushButton("💾 Сохранить")
    dialog.btn_save_customer_phone.setToolTip(
        "Сохранить телефон в карточку заказчика (для следующих файлов)"
    )
    dialog.btn_save_customer_phone.setMinimumWidth(40)
    dialog.btn_save_customer_phone.clicked.connect(dialog._on_save_customer_phone)
    customer_row.addWidget(dialog.btn_save_customer_phone)
    customer_widget = QWidget()
    customer_widget.setLayout(customer_row)
    form.addRow("Телефон заказчика *:", customer_widget)

    dialog.carrier_label = QLabel(
        str(carrier.get("full_name") or carrier.get("short_name") or "—")
    )
    dialog.carrier_label.setWordWrap(True)
    form.addRow("Перевозчик:", dialog.carrier_label)

    # Телефон перевозчика — та же история, что у заказчика.
    dialog.carrier_phone = QLineEdit(str(carrier.get("phone", "")))
    # Идентификатор участника ЭДО перевозчика: нужен в ИдФайл, иначе
    # Контур не находит перевозчика (дефект 11.12.2026). Известный по
    # ИНН подставляется, введённый оператором — главнее и запоминается.
    carrier_inn = str(carrier.get("inn") or "")
    saved_ids = load_participant_ids()
    dialog.carrier_edo_id = QLineEdit(
        saved_ids.get("".join(ch for ch in carrier_inn if ch.isdigit()))
        or known_participant_id(carrier_inn)
    )
    dialog.carrier_edo_id.setPlaceholderText("2BM-ИНН-КПП-…")
    form.addRow("Ид перевозчика (ЭДО):", dialog.carrier_edo_id)
    dialog.carrier_phone.setPlaceholderText("")
    carrier_row = QHBoxLayout()
    carrier_row.setContentsMargins(0, 0, 0, 0)
    carrier_row.addWidget(dialog.carrier_phone)
    dialog.btn_save_carrier_phone = QPushButton("💾 Сохранить")
    dialog.btn_save_carrier_phone.setToolTip(
        "Сохранить телефон в карточку перевозчика (для следующих файлов)"
    )
    dialog.btn_save_carrier_phone.setMinimumWidth(40)
    dialog.btn_save_carrier_phone.clicked.connect(dialog._on_save_carrier_phone)
    carrier_row.addWidget(dialog.btn_save_carrier_phone)
    carrier_widget = QWidget()
    carrier_widget.setLayout(carrier_row)
    form.addRow("Телефон перевозчика *:", carrier_widget)

    # В Т1 грузополучатель ОДИН, поэтому на каждый салон — отдельная
    # накладная. Поля видны СРАЗУ для каждого места выгрузки (не список
    # выбора): оператор сверяет салоны глазами, а не по одному в списке.
    dialog.unloading_rows: List[Dict[str, Any]] = []
    dialog.unloadings_holder = QVBoxLayout()
    points = dialog._all_unloadings() or [{}]
    for number, point in enumerate(points, start=1):
        dialog._add_unloading_row(point, number)
    holder_widget = QWidget()
    holder_widget.setLayout(dialog.unloadings_holder)
    form.addRow(holder_widget)

    dialog.btn_add_unloading = QPushButton("➕ Добавить салон")
    dialog.btn_add_unloading.setToolTip(
        "Ещё одно место выгрузки: в Т1 на каждый салон отдельный файл"
    )
    dialog.btn_add_unloading.clicked.connect(dialog._on_add_unloading)
    form.addRow("", dialog.btn_add_unloading)

    dialog.btn_generate_all = QPushButton("🗂 По всем салонам")
    dialog.btn_generate_all.setToolTip(
        "Сформировать отдельный XML для каждого места выгрузки"
    )
    dialog.btn_generate_all.clicked.connect(dialog._on_generate_all)
    dialog.btn_generate_all.setEnabled(len(dialog.unloading_rows) > 1)
    form.addRow("", dialog.btn_generate_all)

    # Поля заказчика уже созданы — переносим выбранную запись списка.
    dialog._apply_selected_customer()


def add_unloading_row(dialog, point: Dict[str, Any], number: int) -> Dict[str, Any]:
    """
    Один блок полей грузополучателя (по одному на место выгрузки).

    Внутри: наименование, ИНН, КПП, телефон и кнопки поиска/сохранения.
    Все блоки видны одновременно — оператор сверяет салоны по списку.
    """
    point = dict(point or {})
    record = dialog._point_record(point, "unloading") if point else {}
    address = str(point.get("address") or "").strip()
    title = f"Грузополучатель {number}"
    if address:
        short = address if len(address) <= 90 else address[:87] + "…"
        title += f" — {short}"
    box = QGroupBox(title)
    box_form = QFormLayout(box)

    # Ручной салон уже содержит наименование — оно главнее записи
    # справочника по адресу (адрес у него взят от текущей выгрузки).
    name = QLineEdit(str(
        point.get("salon_name") or record.get("salon_name", "")
        or point.get("name", "")
    ))
    box_form.addRow("Наименование *:", name)

    inn = QLineEdit(str(record.get("salon_inn") or ""))
    inn_row = QHBoxLayout()
    inn_row.setContentsMargins(0, 0, 0, 0)
    inn_row.addWidget(inn)
    find_inn = QPushButton("🔎 ИНН")
    find_inn.setToolTip("Найти ИНН салона в DaData по наименованию")
    find_inn.clicked.connect(dialog._on_find_salon_inn)
    inn_row.addWidget(find_inn)
    inn_widget = QWidget()
    inn_widget.setLayout(inn_row)
    box_form.addRow("ИНН *:", inn_widget)

    kpp = QLineEdit(str(record.get("salon_kpp") or ""))
    box_form.addRow("КПП:", kpp)

    phone = QLineEdit(str(record.get("salon_phone") or ""))
    phone_row = QHBoxLayout()
    phone_row.setContentsMargins(0, 0, 0, 0)
    phone_row.addWidget(phone)
    find_phone = QPushButton("🌐 Телефон")
    find_phone.setToolTip("Найти телефон салона в интернете (откроется браузер)")
    find_phone.clicked.connect(dialog._on_find_salon_phone)
    phone_row.addWidget(find_phone)
    phone_widget = QWidget()
    phone_widget.setLayout(phone_row)
    box_form.addRow("Телефон *:", phone_widget)

    # Идентификатор участника ЭДО салона: операторы у салонов разные
    # (Контур/Тензор), поэтому значение хранится по ИНН и правится тут.
    salon_inn = inn.text().strip()
    edo_id = QLineEdit(
        load_participant_ids().get(salon_inn)
        or known_participant_id(salon_inn)
    )
    edo_id.setPlaceholderText("2BM-ИНН-КПП-… или 2BE…")
    box_form.addRow("Ид грузополучателя (ЭДО):", edo_id)

    save_button = QPushButton("💾 Сохранить салон в справочник")
    save_button.clicked.connect(dialog._on_save_salon)
    box_form.addRow("", save_button)
    # Кнопки нажимаются в своём блоке — запоминаем их в строке, чтобы
    # обработчик понял, к какому салону относится нажатие.

    dialog.unloadings_holder.addWidget(box)
    row = {
        "point": point, "box": box, "name": name, "inn": inn,
        "kpp": kpp, "phone": phone, "edo_id": edo_id,
        "find_inn": find_inn, "find_phone": find_phone,
        "save": save_button,
    }
    dialog.unloading_rows.append(row)
    if number == 1:
        # Совместимость: остальной код говорит про «первый салон».
        dialog.consignee_name = name
        dialog.consignee_inn = inn
        dialog.consignee_kpp = kpp
        dialog.consignee_phone = phone
        dialog.consignee_edo_id = edo_id
    return row
