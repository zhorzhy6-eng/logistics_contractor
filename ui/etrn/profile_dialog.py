#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Окно «Реквизиты своей организации» для ЭТрН.

Вынесено из `ui/etrn_dialog.py` (PLAN-A, S1.4): реквизиты вводятся один раз
на все рейсы; окно заполняет их из справочника или вручную и возвращает
профиль в виде, который понимает `services/etrn/profile.py`.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from PyQt5.QtWidgets import (
    QComboBox, QDialog, QFormLayout, QHBoxLayout, QLineEdit, QMessageBox,
    QPushButton, QVBoxLayout,
)

from core.etrn.participants import known_participant_id
from services.etrn.profile import profile_from_organization
from ui import theme


class OrganizationProfileDialog(QDialog):
    """Реквизиты СВОЕЙ организации — один раз на все рейсы."""

    def __init__(
        self,
        profile: Optional[Dict[str, Any]] = None,
        organizations_list: Optional[List[Dict[str, Any]]] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Реквизиты своей организации")
        self.setMinimumWidth(560)
        profile = profile or {}
        address = profile.get("address") or {}

        layout = QVBoxLayout(self)
        form = QFormLayout()

        # Прежние реквизиты не теряются при выборе организации из
        # справочника: карточка даёт основное, а структурированный адрес и
        # идентификатор ЭДО в ней не хранятся — их и оставляем.
        self._saved_participant_id = str(profile.get("participant_id", ""))
        self._organizations = list(organizations_list or [])

        # Справочник большой (в нём все контрагенты), а наших организаций
        # две. Поэтому не список «выбери из трёхсот», а поиск по ИНН или
        # названию: набрали «техноло» — в списке одна строка.
        self.search_edit = QLineEdit("")
        self.search_edit.setPlaceholderText("ИНН или часть наименования")
        self.search_edit.textChanged.connect(self._on_search_changed)
        form.addRow("Найти в справочнике:", self.search_edit)

        self.org_combo = QComboBox()
        self.org_combo.addItem("— заполнить вручную —", "")
        self.org_combo.currentIndexChanged.connect(self._on_pick_organization)
        form.addRow("Наша организация:", self.org_combo)

        self.full_name = QLineEdit(profile.get("full_name", ""))
        self.full_name.setPlaceholderText('ООО "..." или ИП Иванов Иван Иванович')
        form.addRow("Полное наименование *:", self.full_name)

        self.inn = QLineEdit(profile.get("inn", ""))
        form.addRow("ИНН *:", self.inn)

        self.kpp = QLineEdit(profile.get("kpp", ""))
        self.kpp.setPlaceholderText("пусто у ИП")
        form.addRow("КПП:", self.kpp)

        self.ogrn = QLineEdit(profile.get("ogrn", ""))
        form.addRow("ОГРН / ОГРНИП:", self.ogrn)

        self.entity_type = QComboBox()
        self.entity_type.addItems(["ООО", "ИП"])
        if str(profile.get("entity_type", "")).upper().startswith("ИП"):
            self.entity_type.setCurrentText("ИП")
        form.addRow("Форма:", self.entity_type)

        self.phone = QLineEdit(profile.get("phone", ""))
        form.addRow("Телефон *:", self.phone)

        self.email = QLineEdit(profile.get("email", ""))
        form.addRow("E-mail:", self.email)

        self.postal_code = QLineEdit(str(address.get("postal_code", "")))
        self.postal_code.setPlaceholderText("6 цифр")
        form.addRow("Индекс *:", self.postal_code)

        self.region_code = QLineEdit(str(address.get("region_code", "")))
        self.region_code.setPlaceholderText("код субъекта: 77, 02, 50…")
        form.addRow("Код региона *:", self.region_code)

        self.city = QLineEdit(str(address.get("city", "")))
        form.addRow("Город:", self.city)

        self.street = QLineEdit(str(address.get("street", "")))
        form.addRow("Улица:", self.street)

        self.house = QLineEdit(str(address.get("house", "")))
        form.addRow("Дом:", self.house)

        self.director_name = QLineEdit(profile.get("director_name", ""))
        form.addRow("Подписант (ФИО) *:", self.director_name)

        self.director_position = QLineEdit(profile.get("director_position", ""))
        self.director_position.setPlaceholderText("Генеральный директор")
        form.addRow("Должность *:", self.director_position)

        own_inn = str(profile.get("organization_inn") or profile.get("inn") or "")
        saved_id = str(profile.get("participant_id") or "").strip()
        if not saved_id:
            # Значение из таблицы известных участников Контура: оператору
            # не нужно искать его вручную (иначе ИдФайл уходил с заглушкой).
            saved_id = known_participant_id(own_inn)
        self.participant_id = QLineEdit(saved_id)
        self.participant_id.setPlaceholderText(
            "идентификатор участника ЭДО (если известен)"
        )
        form.addRow("Идентификатор ЭДО:", self.participant_id)

        layout.addLayout(form)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("Отмена")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        save = theme.accent_button("💾 Сохранить")
        save.clicked.connect(self._on_save)
        buttons.addWidget(save)
        layout.addLayout(buttons)

        # Курсор сразу в поиск: справочник большой, листать его не нужно.
        self.search_edit.setFocus()

    def _on_search_changed(self, text: str = "") -> None:
        """
        Фильтрует справочник по ИНН или названию (до 50 строк).

        Пустой запрос показывает начало списка, а не триста контрагентов:
        выбор нужен один раз, и «пролистать всё» — не выбор.
        """
        query = str(text or "").strip().casefold()
        self.org_combo.blockSignals(True)
        self.org_combo.clear()
        self.org_combo.addItem("— заполнить вручную —", "")
        shown = 0
        for row in self._organizations:
            name = str(row.get("full_name") or row.get("short_name") or "").strip()
            inn = str(row.get("inn") or "").strip()
            if query and query not in f"{name} {inn}".casefold():
                continue
            self.org_combo.addItem(f"{name} (ИНН {inn})", row)
            shown += 1
            if shown >= 50:
                break
        self.org_combo.blockSignals(False)

    def _on_pick_organization(self, _index: int = 0) -> None:
        """
        Заполняет поля из выбранной карточки справочника.

        Это явное действие оператора: поля перезаписываются тем, что есть
        в карточке. Структурированный адрес (индекс, код региона) и
        идентификатор ЭДО в карточке не хранятся — они остаются.
        """
        row = self.org_combo.currentData()
        if not isinstance(row, dict):
            return
        profile = profile_from_organization(row)
        address = profile.get("address") or {}

        self.full_name.setText(profile.get("full_name", ""))
        self.inn.setText(profile.get("inn", ""))
        self.kpp.setText(profile.get("kpp", ""))
        self.ogrn.setText(profile.get("ogrn", ""))
        entity = str(profile.get("entity_type", "")).upper()
        self.entity_type.setCurrentText("ИП" if entity.startswith("ИП") else "ООО")
        self.phone.setText(profile.get("phone", ""))
        self.email.setText(profile.get("email", ""))
        self.city.setText(str(address.get("city", "")))
        self.street.setText(str(address.get("street", "")))
        self.house.setText(str(address.get("house", "")))
        self.director_name.setText(profile.get("director_name", ""))
        self.director_position.setText(profile.get("director_position", ""))

    def _on_save(self) -> None:
        if not self.full_name.text().strip():
            QMessageBox.warning(self, "Профиль", "Укажите наименование организации.")
            return
        if not self.inn.text().strip():
            QMessageBox.warning(self, "Профиль", "Укажите ИНН.")
            return
        self.accept()

    def get_profile(self) -> Dict[str, Any]:
        """Профиль в виде, который понимает services/etrn."""
        return {
            "full_name": self.full_name.text().strip(),
            "short_name": self.full_name.text().strip(),
            "inn": self.inn.text().strip(),
            "kpp": self.kpp.text().strip(),
            "ogrn": self.ogrn.text().strip(),
            "entity_type": self.entity_type.currentText(),
            "phone": self.phone.text().strip(),
            "email": self.email.text().strip(),
            "director_name": self.director_name.text().strip(),
            "director_position": self.director_position.text().strip(),
            "participant_id": self.participant_id.text().strip(),
            # ИНН — ключ профиля: у ООО и ИП они разные, и оба помнятся.
            "organization_inn": self.inn.text().strip(),
            "address": {
                "postal_code": self.postal_code.text().strip(),
                "region_code": self.region_code.text().strip(),
                "city": self.city.text().strip(),
                "street": self.street.text().strip(),
                "house": self.house.text().strip(),
            },
        }


__all__ = ["OrganizationProfileDialog"]
