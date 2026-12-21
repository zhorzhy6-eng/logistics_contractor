#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Диалоги редактирования справочника: перевозчик, водитель, история
работы у перевозчиков.

Вынесено из ui/db_manager_dialog.py (шаг «разбиение огромных файлов»,
04.12.2026). ui/db_manager_dialog.py ре-экспортирует классы: тесты
импортируют их оттуда, и подменяют ИМЕННО атрибут своего модуля.
"""

import logging
from typing import Dict, Any, Optional, List

from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QWidget, QTableWidget, QTableWidgetItem, QMessageBox, QLabel, QAbstractItemView,
    QLineEdit, QFormLayout, QScrollArea, QGroupBox, QTextEdit,
    QComboBox, QDateEdit,
)
from PyQt5.QtCore import Qt, QDate


from db.database import (
    get_all_organizations,
    load_driver_vehicle,
    get_driver_carriers,
    link_driver_to_carrier,
    unlink_driver_from_carrier,
)

from ui import theme
from ui.tabs.driver_tab import CARRIER_NONE_TITLE
from ui.widgets.table_helpers import (
    MODE_FIXED,
    install_tooltip_on_table, setup_point_table,
)
from ui.db_manager_constants import (  # noqa: F401 — ре-экспорт в диалог
    CARRIER_COL_DIRECTOR,
    CARRIER_COL_INN,
    CARRIER_COL_KPP,
    CARRIER_COL_NAME,
    CARRIER_COL_STATUS,
    CARRIER_TREE_HEADERS,
    DELETED_STATUS_TITLE,
    DRIVER_COL_BIRTH_DATE,
    DRIVER_COL_CARRIER,
    DRIVER_COL_ID,
    DRIVER_COL_NAME,
    DRIVER_COL_PASSPORT,
    DRIVER_COL_PHONE,
    DRIVER_COL_STATUS,
    DRIVER_CARRIERS_WIDTHS_KEY,
    OPEN_TAB_CARRIERS,
    OPEN_TAB_CUSTOMERS,
    OPEN_TAB_DRIVERS,
)

logger = logging.getLogger("ui.db_manager_dialog")


def _carrier_drivers_class() -> Any:
    """
    Класс диалога «Водители перевозчика» — из модуля-фасада справочника.

    Почему не прямой импорт: после разбиения ui/db_manager_dialog.py
    (04.12.2026) карточка перевозчика живёт здесь, а тесты и приватная
    часть подменяют ИМЕННО атрибут `ui.db_manager_dialog.CarrierDriversDialog`
    (так было до разбиения). Прямой импорт сделал бы подмену незаметной, и
    в offscreen-тесте открылся бы настоящий модальный диалог — тест виснет.
    """
    from ui import db_manager_dialog

    return db_manager_dialog.CarrierDriversDialog


class EditCarrierDialog(QDialog):
    """
    Диалог создания/редактирования перевозчика или заказчика.

    Поля — те же, что печатает бланк в п. 1.1 / 1.2 и п. 9: вид лица,
    реквизиты, банк, подписант и основание его полномочий. Пока в диалоге
    не было «Тип», «Директор», «Должность», «Основание», они не попадали
    в базу, и при следующей загрузке стороны в форму ИП печатался как ООО,
    а вместо падежа подставлялась формулировка по умолчанию.
    """

    #: Вид лица — те же значения, что на вкладке «Договор» и в генераторе
    #: (`_resolve_carrier_type`): по ним выбирается бланк и ветвь п. 1.1 / 1.2.
    #: Ставка НДС указана явно: у ИП она в справочнике не хранится, а бланк
    #: выбирается по этому значению.
    ENTITY_TYPES = ("ООО (с НДС)", "ИП с НДС", "ИП без НДС")

    #: Основание полномочий по умолчанию — по виду лица.
    DEFAULT_BASES = {
        "ООО (с НДС)": "Устава",
        "ИП с НДС": "свидетельства о государственной регистрации",
        "ИП без НДС": "свидетельства о государственной регистрации",
    }

    def __init__(self, org: Dict[str, Any], is_carrier: bool = True, parent=None):
        super().__init__(parent)

        self.is_carrier = is_carrier
        # Режим создания: запись без id (пустой dict из _on_add_org)
        self.is_new = not org.get("id")
        self.org_id = org.get("id")

        #: Менялись ли привязки водителей (диалог «👤 Водители…»): по этому
        #: признаку менеджер базы обновляет таблицы, даже если карточку
        #: перевозчика оператор в итоге не сохранил.
        self.drivers_changed = False

        if self.is_new:
            title = "➕ Новый перевозчик" if is_carrier else "➕ Новый заказчик"
        else:
            title = "✏ Редактирование перевозчика" if is_carrier else "✏ Редактирование заказчика"
        self.setWindowTitle(title)
        self.setMinimumSize(650, 760)

        layout = QVBoxLayout(self)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)

        content = QWidget()
        content_layout = QVBoxLayout(content)

        # ── Общие сведения ──
        g1 = QGroupBox("Общие сведения")
        f1 = QFormLayout(g1)
        self.entity_type = QComboBox()
        self.entity_type.addItems(list(self.ENTITY_TYPES))
        self.entity_type.setCurrentText(self._initial_entity_type(org))
        self.entity_type.currentIndexChanged.connect(self._on_entity_type_changed)
        self.full_name = QLineEdit(org.get("full_name", ""))
        self.short_name = QLineEdit(org.get("short_name", ""))
        self.inn = QLineEdit(org.get("inn", ""))
        self.kpp = QLineEdit(org.get("kpp", ""))
        self.ogrn = QLineEdit(org.get("ogrn", ""))
        self.phone = QLineEdit(org.get("phone", ""))
        self.email = QLineEdit(org.get("email", ""))
        f1.addRow("Тип:", self.entity_type)
        f1.addRow("Полное наименование:", self.full_name)
        f1.addRow("Сокращённое:", self.short_name)
        f1.addRow("ИНН:", self.inn)
        f1.addRow("КПП:", self.kpp)
        f1.addRow("ОГРН / ОГРНИП:", self.ogrn)
        f1.addRow("Телефон:", self.phone)
        f1.addRow("E-mail:", self.email)
        content_layout.addWidget(g1)

        # ── Адреса ──
        g2 = QGroupBox("Адреса")
        f2 = QFormLayout(g2)
        self.legal_address = QTextEdit(org.get("legal_address", ""))
        self.legal_address.setMaximumHeight(60)
        self.actual_address = QTextEdit(org.get("actual_address", ""))
        self.actual_address.setMaximumHeight(60)
        f2.addRow("Юридический адрес:", self.legal_address)
        f2.addRow("Фактический адрес:", self.actual_address)
        content_layout.addWidget(g2)

        # ── Банк ──
        g3 = QGroupBox("Банковские реквизиты")
        f3 = QFormLayout(g3)
        self.bank_account = QLineEdit(org.get("bank_account", ""))
        self.bik = QLineEdit(org.get("bik", ""))
        self.corr_account = QLineEdit(org.get("correspondent_account", ""))
        self.bank_name = QLineEdit(org.get("bank_name", ""))
        f3.addRow("Расчётный счёт:", self.bank_account)
        f3.addRow("БИК:", self.bik)
        f3.addRow("Корр. счёт:", self.corr_account)
        f3.addRow("Банк:", self.bank_name)
        content_layout.addWidget(g3)

        # ── Руководитель: должность, ФИО и основание полномочий ──
        # Основание печатается в п. 1.1 / 1.2 сразу после причастия
        # («действующего на основании Устава»), поэтому оно живёт здесь же,
        # рядом с подписантом, а не в «Общих сведениях».
        g4 = QGroupBox("Руководитель")
        f4 = QFormLayout(g4)
        self.director_name = QLineEdit(org.get("director_name", ""))
        self.director_position = QLineEdit(org.get("director_position", ""))
        self.basis = QLineEdit(self._initial_basis(org))
        f4.addRow("ФИО директора:", self.director_name)
        f4.addRow("Должность:", self.director_position)
        f4.addRow("Основание полномочий:", self.basis)

        if is_carrier:
            self.license_number = QLineEdit(org.get("license_number", ""))
            self.license_date = QLineEdit(org.get("license_date", ""))
            f4.addRow("Номер лицензии:", self.license_number)
            f4.addRow("Дата лицензии:", self.license_date)
        else:
            self.license_number = None
            self.license_date = None

        content_layout.addWidget(g4)

        # Телефон и e-mail — контакты стороны; печатаются в п. 9 бланка.
        if self.entity_type.currentText().startswith("ИП"):
            self.kpp.setEnabled(False)
            self.director_name.setToolTip(
                "У индивидуального предпринимателя директора нет: "
                "подписант — сам ИП, а в договоре печатается его ФИО."
            )

        content_layout.addStretch()
        scroll.setWidget(content)
        layout.addWidget(scroll)

        # Кнопки
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        # ── Водители перевозчика (ДОПОЛНЕНИЕ к шагу «Дерево перевозчиков») ──
        # Кнопка есть только у СОХРАНЁННОГО перевозчика: у новой записи
        # водителей ещё нет — привязывать не к кому.
        self.btn_drivers = theme.secondary_button(
            "👤 Водители…",
            tooltip="Привязать водителей к перевозчику и отвязать лишних",
        )
        self.btn_drivers.clicked.connect(self._on_drivers)
        self.btn_drivers.setVisible(bool(is_carrier) and not self.is_new)
        btn_layout.addWidget(self.btn_drivers)

        btn_cancel = theme.secondary_button("Отмена")
        btn_cancel.clicked.connect(self.reject)
        btn_layout.addWidget(btn_cancel)

        btn_save = theme.accent_button(
            "💾 Сохранить",
            tooltip="Создать запись" if self.is_new else "Сохранить изменения",
        )
        btn_save.clicked.connect(self._on_save)
        btn_layout.addWidget(btn_save)

        layout.addLayout(btn_layout)

    def _initial_entity_type(self, org: Dict[str, Any]) -> str:
        """
        Вид лица для выпадающего списка: из записи, а если её нет — по виду
        наименования.

        В базе до этого шага колонки `entity_type` не было, поэтому у старых
        записей её значение пустое: тогда вид определяется по наименованию
        («Индивидуальный предприниматель …» и «ИП …» — это ИП). Ставка НДС
        из наименования не видна, поэтому у такого ИП берётся вариант «с НДС»
        — как на вкладке «Перевозчик» по умолчанию; оператор поправит.
        """
        saved = str(org.get("entity_type") or "").strip()
        if saved:
            # Запись могла быть сохранена и КОРОТКИМ видом («ООО», «ИП»):
            # ставка НДС в списке указана явно, поэтому сверяем по части до
            # скобки, а не по строке целиком — иначе «ООО» не нашлось бы.
            base = saved.split(" (")[0].strip().upper()
            for title in self.ENTITY_TYPES:
                if title.split(" (")[0].strip().upper() == base:
                    return title
            if base == "ИП":
                return "ИП с НДС"

        full_name = str(org.get("full_name") or "").strip().lower()
        if full_name.startswith(("индивидуальный предприниматель", "ип ")):
            return "ИП с НДС"
        return "ООО (с НДС)"

    def _initial_basis(self, org: Dict[str, Any]) -> str:
        """Основание полномочий: из записи или по виду лица."""
        saved = str(org.get("basis") or "").strip()
        if saved:
            return saved
        return self.DEFAULT_BASES.get(self.entity_type.currentText(), "Устава")

    def _on_entity_type_changed(self) -> None:
        """
        Смена вида лица: у ИП не бывает КПП, а основание — свидетельство.

        Основание подставляется только если оператор его ещё не менял сам:
        своё значение важнее умолчания (у части ИП в договоре стоит
        «свидетельства о государственной регистрации» с уточнением).
        """
        entity_type = self.entity_type.currentText()
        is_ip = entity_type.startswith("ИП")

        self.kpp.setEnabled(not is_ip)
        current = self.basis.text().strip()
        defaults = set(self.DEFAULT_BASES.values())
        if not current or current in defaults:
            self.basis.setText(self.DEFAULT_BASES.get(entity_type, "Устава"))

        logger.debug(f"Вид стороны в карточке: {entity_type!r}, ИП={is_ip}")

    def _on_drivers(self) -> None:
        """
        «👤 Водители…»: привязка водителей к этому перевозчику.

        Привязки пишутся в базу сразу (диалог их не откладывает), поэтому
        после закрытия поднимаем флаг `drivers_changed` — менеджер базы по
        нему перечитает таблицу водителей и дерево.
        """
        if not self.org_id:
            QMessageBox.information(
                self, "Водители", "Сначала сохраните перевозчика."
            )
            return

        dialog = _carrier_drivers_class()(
            self.org_id,
            parent=self,
            carrier_name=self.full_name.text().strip(),
        )
        dialog.exec_()
        if dialog.changed:
            self.drivers_changed = True
            logger.info(
                f"Привязки водителей перевозчика изменены: ID={self.org_id}"
            )

    def _on_save(self):
        if not self.full_name.text().strip():
            QMessageBox.warning(self, "Ошибка", "Полное наименование обязательно.")
            return
        self.accept()

    def get_data(self) -> Dict[str, Any]:
        """
        Все поля карточки — в том числе вид лица и основание полномочий.

        `kpp` у ИП уходит пустым: в бланке КПП индивидуального
        предпринимателя не печатается, и оставшееся от прежнего вида
        значение попало бы в договор.
        """
        is_ip = self.entity_type.currentText().startswith("ИП")
        data = {
            "entity_type": self.entity_type.currentText(),
            "full_name": self.full_name.text().strip(),
            "short_name": self.short_name.text().strip(),
            "inn": self.inn.text().strip(),
            "kpp": "" if is_ip else self.kpp.text().strip(),
            "ogrn": self.ogrn.text().strip(),
            "legal_address": self.legal_address.toPlainText().strip(),
            "actual_address": self.actual_address.toPlainText().strip(),
            "bank_account": self.bank_account.text().strip(),
            "bik": self.bik.text().strip(),
            "correspondent_account": self.corr_account.text().strip(),
            "bank_name": self.bank_name.text().strip(),
            "director_name": self.director_name.text().strip(),
            "director_position": self.director_position.text().strip(),
            "basis": self.basis.text().strip(),
            "phone": self.phone.text().strip(),
            "email": self.email.text().strip(),
        }
        if self.is_carrier and self.license_number is not None:
            data["license_number"] = self.license_number.text().strip()
            data["license_date"] = self.license_date.text().strip()
        return data


class EditDriverDialog(QDialog):
    """Диалог создания/редактирования водителя (с тягачом и прицепом)."""

    def __init__(self, driver: Dict[str, Any], parent=None):
        super().__init__(parent)

        self.driver_id = driver.get("id")
        # Режим создания: запись без id (пустой dict из _on_add_driver)
        self.is_new = not self.driver_id

        self.setWindowTitle(
            "➕ Новый водитель" if self.is_new else "✏ Редактирование водителя"
        )
        self.setMinimumSize(620, 850)

        layout = QVBoxLayout(self)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)

        content = QWidget()
        content_layout = QVBoxLayout(content)

        # ── Документ, удостоверяющий личность (РФ и СНГ) ──
        g1 = QGroupBox("Документ, удостоверяющий личность")
        f1 = QFormLayout(g1)
        self.full_name = QLineEdit(driver.get("full_name", ""))
        self.birth_date = QLineEdit(driver.get("birth_date", ""))
        self.birth_place = QLineEdit(driver.get("birth_place", ""))
        self.document_type = QLineEdit(driver.get("document_type", ""))
        self.document_country = QLineEdit(driver.get("document_country", ""))
        self.passport_series = QLineEdit(driver.get("passport_series", ""))
        self.passport_number = QLineEdit(driver.get("passport_number", ""))
        self.passport_issue_date = QLineEdit(driver.get("passport_issue_date", ""))
        self.document_expiry_date = QLineEdit(
            driver.get("document_expiry_date", "")
        )
        self.passport_issuer = QLineEdit(driver.get("passport_issuer", ""))
        self.passport_code = QLineEdit(driver.get("passport_code", ""))
        self.registration_address = QTextEdit(driver.get("registration_address", ""))
        self.registration_address.setMaximumHeight(60)

        f1.addRow("ФИО:", self.full_name)
        f1.addRow("Дата рождения:", self.birth_date)
        f1.addRow("Место рождения:", self.birth_place)
        f1.addRow("Вид документа:", self.document_type)
        f1.addRow("Страна документа:", self.document_country)
        f1.addRow("Серия:", self.passport_series)
        f1.addRow("Номер:", self.passport_number)
        f1.addRow("Дата выдачи:", self.passport_issue_date)
        f1.addRow("Срок действия:", self.document_expiry_date)
        f1.addRow("Кем выдан:", self.passport_issuer)
        f1.addRow("Код подразделения (РФ):", self.passport_code)
        f1.addRow("Адрес регистрации:", self.registration_address)
        content_layout.addWidget(g1)

        # ── ВУ ──
        g2 = QGroupBox("Водительское удостоверение")
        f2 = QFormLayout(g2)
        self.license_series = QLineEdit(driver.get("license_series", ""))
        self.license_number = QLineEdit(driver.get("license_number", ""))
        self.license_issue_date = QLineEdit(driver.get("license_issue_date", ""))
        self.license_expiry_date = QLineEdit(driver.get("license_expiry_date", ""))
        self.license_categories = QLineEdit(driver.get("license_categories", ""))
        self.phone = QLineEdit(driver.get("phone", ""))
        f2.addRow("Серия ВУ:", self.license_series)
        f2.addRow("Номер ВУ:", self.license_number)
        f2.addRow("Дата выдачи ВУ:", self.license_issue_date)
        f2.addRow("Срок действия:", self.license_expiry_date)
        f2.addRow("Категории:", self.license_categories)
        f2.addRow("Телефон:", self.phone)
        content_layout.addWidget(g2)

        # ── Перевозчик (ШАГ «Привязка водителей к перевозчикам») ──
        # Основной перевозчик водителя: тот же справочник carriers, что
        # и вкладка «Водитель» Экспедиторства. История работы (у каких
        # перевозчиков и с каких дат) — отдельным диалогом.
        g_carrier = QGroupBox("Перевозчик")
        f_carrier = QFormLayout(g_carrier)

        self.carrier_combo = QComboBox()
        self.carrier_combo.setToolTip(
            "Основной перевозчик водителя. Подставляется в договор,\n"
            "если в нём перевозчик не выбран."
        )
        self._fill_carriers()
        self._select_carrier(driver.get("default_carrier_id"))
        f_carrier.addRow("Перевозчик:", self.carrier_combo)

        self.btn_carrier_history = theme.secondary_button(
            "📅 История работы у перевозчиков…",
            tooltip="У каких перевозчиков водитель работал и с каких дат",
        )
        self.btn_carrier_history.clicked.connect(self._on_carrier_history)
        if self.is_new:
            # Историю несут записи driver_carriers, а у новой записи id ещё нет.
            self.btn_carrier_history.setEnabled(False)
            self.btn_carrier_history.setToolTip(
                "История появится после сохранения водителя"
            )
        f_carrier.addRow("", self.btn_carrier_history)
        content_layout.addWidget(g_carrier)

        # ── Тягач ──
        g3 = QGroupBox("Тягач")
        f3 = QFormLayout(g3)
        self.tractor_brand = QLineEdit()
        self.tractor_plate = QLineEdit()
        self.tractor_color = QLineEdit()
        self.tractor_year = QLineEdit()
        f3.addRow("Марка/Модель:", self.tractor_brand)
        f3.addRow("Гос. номер:", self.tractor_plate)
        f3.addRow("Цвет:", self.tractor_color)
        f3.addRow("Год выпуска:", self.tractor_year)
        content_layout.addWidget(g3)

        # ── Прицеп ──
        g4 = QGroupBox("Прицеп / Полуприцеп")
        f4 = QFormLayout(g4)
        self.trailer_brand = QLineEdit()
        self.trailer_plate = QLineEdit()
        self.trailer_color = QLineEdit()
        self.trailer_year = QLineEdit()
        f4.addRow("Марка/Модель:", self.trailer_brand)
        f4.addRow("Гос. номер:", self.trailer_plate)
        f4.addRow("Цвет:", self.trailer_color)
        f4.addRow("Год выпуска:", self.trailer_year)
        content_layout.addWidget(g4)

        # Загружаем тягач/прицеп из БД
        self._load_driver_vehicle()

        content_layout.addStretch()
        scroll.setWidget(content)
        layout.addWidget(scroll)

        # Кнопки
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        btn_cancel = theme.secondary_button("Отмена")
        btn_cancel.clicked.connect(self.reject)
        btn_layout.addWidget(btn_cancel)

        btn_save = theme.accent_button(
            "💾 Сохранить",
            tooltip="Создать запись" if self.is_new else "Сохранить изменения",
        )
        btn_save.clicked.connect(self._on_save)
        btn_layout.addWidget(btn_save)

        layout.addLayout(btn_layout)

    def _fill_carriers(self) -> int:
        """
        Заполняет список перевозчиков диалога.

        Первый пункт — «— не указан —» (itemData = None). Справочник может
        быть недоступен (нет базы) — тогда список остаётся с одним пунктом,
        диалог этим не ломается.

        :return: сколько перевозчиков в списке (без пункта «не указан»).
        """
        carriers: List[Dict[str, Any]] = []
        try:
            carriers = get_all_organizations(is_carrier=True)
        except Exception as e:  # noqa: BLE001 — без справочника диалог живёт
            logger.warning(f"Справочник перевозчиков недоступен: {e}")

        self.carrier_combo.clear()
        self.carrier_combo.addItem(CARRIER_NONE_TITLE, None)
        for org in carriers:
            name = str(org.get("full_name") or org.get("short_name") or "").strip()
            if not name:
                continue
            self.carrier_combo.addItem(name, org.get("id"))

        return self.carrier_combo.count() - 1

    def _select_carrier(self, carrier_id: Any) -> bool:
        """Выбирает перевозчика по id; нет такого — «— не указан —»."""
        if carrier_id is None or carrier_id == "":
            self.carrier_combo.setCurrentIndex(0)
            return False

        try:
            wanted = int(carrier_id)
        except (TypeError, ValueError):
            self.carrier_combo.setCurrentIndex(0)
            return False

        for index in range(self.carrier_combo.count()):
            if self.carrier_combo.itemData(index) == wanted:
                self.carrier_combo.setCurrentIndex(index)
                return True

        logger.debug(
            f"Водитель ID={self.driver_id}: перевозчик ID={wanted} "
            f"в справочнике не найден — оставлено «{CARRIER_NONE_TITLE}»"
        )
        self.carrier_combo.setCurrentIndex(0)
        return False

    def _on_carrier_history(self):
        """Кнопка «История работы у перевозчиков…»."""
        if not self.driver_id:
            QMessageBox.information(
                self, "История работы",
                "Сначала сохраните водителя — история привязана к записи.",
            )
            return

        dialog = DriverCarrierHistoryDialog(self.driver_id, parent=self)
        dialog.exec_()

    def _load_driver_vehicle(self):
        """Подгружает тягач/прицеп из БД."""
        if not self.driver_id:
            return
        try:
            data = load_driver_vehicle(self.driver_id)
            if data:
                self.tractor_brand.setText(data.get("tractor_brand", "") or "")
                self.tractor_plate.setText(data.get("tractor_plate", "") or "")
                self.tractor_color.setText(data.get("tractor_color", "") or "")
                self.tractor_year.setText(data.get("tractor_year", "") or "")
                self.trailer_brand.setText(data.get("trailer_brand", "") or "")
                self.trailer_plate.setText(data.get("trailer_plate", "") or "")
                self.trailer_color.setText(data.get("trailer_color", "") or "")
                self.trailer_year.setText(data.get("trailer_year", "") or "")
        except Exception as e:
            logger.warning(f"Не удалось загрузить тягач/прицеп: {e}")

    def _on_save(self):
        if not self.full_name.text().strip():
            QMessageBox.warning(self, "Ошибка", "ФИО обязательно.")
            return
        self.accept()

    def get_driver_data(self) -> Dict[str, Any]:
        return {
            "full_name": self.full_name.text().strip(),
            "birth_date": self.birth_date.text().strip(),
            "birth_place": self.birth_place.text().strip(),
            "document_type": self.document_type.text().strip(),
            "document_country": self.document_country.text().strip(),
            "passport_series": self.passport_series.text().strip(),
            "passport_number": self.passport_number.text().strip(),
            "passport_issue_date": self.passport_issue_date.text().strip(),
            "document_expiry_date": self.document_expiry_date.text().strip(),
            "passport_issuer": self.passport_issuer.text().strip(),
            "passport_code": self.passport_code.text().strip(),
            "registration_address": self.registration_address.toPlainText().strip(),
            "license_series": self.license_series.text().strip(),
            "license_number": self.license_number.text().strip(),
            "license_issue_date": self.license_issue_date.text().strip(),
            "license_expiry_date": self.license_expiry_date.text().strip(),
            "license_categories": self.license_categories.text().strip(),
            "phone": self.phone.text().strip(),
            # Основной перевозчик: None — «— не указан —».
            "default_carrier_id": self.carrier_combo.currentData(),
        }

    def get_vehicle_data(self) -> Dict[str, Any]:
        return {
            "tractor_brand": self.tractor_brand.text().strip(),
            "tractor_plate": self.tractor_plate.text().strip(),
            "tractor_color": self.tractor_color.text().strip(),
            "tractor_year": self.tractor_year.text().strip(),
            "trailer_brand": self.trailer_brand.text().strip(),
            "trailer_plate": self.trailer_plate.text().strip(),
            "trailer_color": self.trailer_color.text().strip(),
            "trailer_year": self.trailer_year.text().strip(),
        }


class DriverCarrierHistoryDialog(QDialog):
    """
    История работы водителя у перевозчиков (ШАГ «Привязка водителей
    к перевозчикам»).

    Таблица — записи driver_carriers: перевозчик, дата начала, дата
    окончания. Пустая дата окончания значит «работает сейчас».
    «Добавить» открывает связь с выбранным перевозчиком (и закрывает
    прежнюю активную), «Закрыть связь» ставит дату окончания у выбранной
    строки. Записи не удаляются: это история.
    """

    #: Колонки таблицы истории.
    COLUMNS = ("Перевозчик", "Начало", "Окончание")

    def __init__(self, driver_id: int, parent=None):
        super().__init__(parent)

        self.driver_id = driver_id
        self.setWindowTitle("📅 История работы у перевозчиков")
        self.setMinimumSize(640, 460)

        layout = QVBoxLayout(self)

        layout.addWidget(theme.page_title(
            "История работы у перевозчиков",
            "💡 Пустое «Окончание» — водитель работает у этого перевозчика сейчас\n"
            "💡 «Добавить» открывает новую связь и закрывает прежнюю активную\n"
            "💡 «Закрыть связь» ставит дату окончания — запись остаётся историей",
        ))

        # ── Добавление связи ──
        add_layout = QHBoxLayout()
        add_layout.addWidget(QLabel("Перевозчик:"))

        self.carrier_combo = QComboBox()
        self.carrier_combo.setMinimumWidth(240)
        add_layout.addWidget(self.carrier_combo, 1)

        add_layout.addWidget(QLabel("Начало:"))
        self.started_edit = QDateEdit()
        self.started_edit.setDisplayFormat("dd.MM.yyyy")
        self.started_edit.setCalendarPopup(True)
        self.started_edit.setDate(QDate.currentDate())
        add_layout.addWidget(self.started_edit)

        self.btn_add = theme.primary_button(
            "➕ Добавить", tooltip="Открыть связь с выбранным перевозчиком",
        )
        self.btn_add.clicked.connect(self._on_add)
        add_layout.addWidget(self.btn_add)

        layout.addLayout(add_layout)

        # ── Таблица истории ──
        self.table = QTableWidget()
        self.table.setColumnCount(len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(list(self.COLUMNS))
        self.table.setSortingEnabled(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setWordWrap(False)
        setup_point_table(
            self.table,
            (
                (0, MODE_FIXED, 300),   # Перевозчик
                (1, MODE_FIXED, 120),   # Начало
                (2, MODE_FIXED, 120),   # Окончание
            ),
            storage_key=DRIVER_CARRIERS_WIDTHS_KEY,
            minimums={0: 160, 1: 100, 2: 100},
        )
        install_tooltip_on_table(self.table)
        layout.addWidget(self.table)

        # ── Кнопки ──
        buttons = QHBoxLayout()

        self.btn_close_link = theme.danger_button(
            "🔗 Закрыть связь",
            tooltip="Поставить дату окончания у выбранной записи",
        )
        self.btn_close_link.clicked.connect(self._on_close_link)
        buttons.addWidget(self.btn_close_link)

        buttons.addStretch()

        self.btn_close = theme.secondary_button("Закрыть")
        self.btn_close.clicked.connect(self.accept)
        buttons.addWidget(self.btn_close)

        layout.addLayout(buttons)

        self._load_carriers()
        self.reload()

    # ─────────────────────────────────────────────────────────
    # Данные
    # ─────────────────────────────────────────────────────────

    def _load_carriers(self) -> None:
        """Список перевозчиков для добавления связи."""
        try:
            carriers = get_all_organizations(is_carrier=True)
        except Exception as e:  # noqa: BLE001 — без справочника список пуст
            logger.warning(f"Справочник перевозчиков недоступен: {e}")
            carriers = []

        self.carrier_combo.clear()
        for org in carriers:
            name = str(org.get("full_name") or org.get("short_name") or "").strip()
            if not name:
                continue
            self.carrier_combo.addItem(name, org.get("id"))

    def reload(self) -> None:
        """Перечитывает историю работы водителя из базы."""
        try:
            links = get_driver_carriers(self.driver_id)
        except Exception as e:  # noqa: BLE001 — пустая история лучше падения
            logger.error(f"Ошибка чтения истории работы водителя: {e}")
            links = []

        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)

        for link in links:
            row = self.table.rowCount()
            self.table.insertRow(row)

            item_carrier = QTableWidgetItem(
                str(link.get("carrier_name") or link.get("carrier_short_name") or "")
            )
            item_carrier.setData(Qt.UserRole, link)
            self.table.setItem(row, 0, item_carrier)

            started = str(link.get("started_at") or "")
            finished = str(link.get("ended_at") or "")
            self.table.setItem(row, 1, QTableWidgetItem(started))
            # Пустое окончание — активная связь: пишем словами, чтобы
            # пустая ячейка не читалась как «данных нет».
            item_finish = QTableWidgetItem(finished or "работает")
            if not finished:
                item_finish.setForeground(theme.deleted_row_color())
            self.table.setItem(row, 2, item_finish)

        self.table.setSortingEnabled(True)
        logger.debug(
            f"История работы водителя ID={self.driver_id}: записей {len(links)}"
        )

    def _current_link(self) -> Optional[Dict[str, Any]]:
        """Выбранная запись истории (None — строка не выбрана)."""
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return item.data(Qt.UserRole) if item else None

    # ─────────────────────────────────────────────────────────
    # Действия
    # ─────────────────────────────────────────────────────────

    def _on_add(self):
        """Открывает связь с выбранным перевозчиком."""
        carrier_id = self.carrier_combo.currentData()
        if not carrier_id:
            QMessageBox.warning(
                self, "Добавление связи",
                "Выберите перевозчика в списке. Если справочник пуст — "
                "заведите перевозчика на вкладке «🚛 Перевозчики».",
            )
            return

        started = self.started_edit.date().toString("yyyy-MM-dd")
        link_id = link_driver_to_carrier(
            self.driver_id, int(carrier_id), started_at=started
        )
        if not link_id:
            QMessageBox.critical(self, "Ошибка", "Не удалось добавить связь.")
            return

        self.reload()
        logger.info(
            f"Связь водителя ID={self.driver_id} с перевозчиком "
            f"ID={carrier_id} добавлена"
        )

    def _on_close_link(self):
        """Ставит дату окончания у выбранной связи."""
        link = self._current_link()
        if not link:
            QMessageBox.warning(self, "Закрытие связи", "Выберите запись в списке.")
            return

        if str(link.get("ended_at") or ""):
            QMessageBox.information(
                self, "Закрытие связи", "У этой записи уже стоит дата окончания."
            )
            return

        carrier_id = link.get("carrier_id")
        if carrier_id in (None, ""):
            QMessageBox.warning(
                self, "Закрытие связи", "В записи нет перевозчика."
            )
            return
        if not unlink_driver_from_carrier(self.driver_id, int(carrier_id)):
            QMessageBox.critical(self, "Ошибка", "Не удалось закрыть связь.")
            return

        self.reload()
        logger.info(
            f"Связь водителя ID={self.driver_id} с перевозчиком "
            f"ID={carrier_id} закрыта"
        )


# ═════════════════════════════════════════════════════════════
# Основной диалог
# ═════════════════════════════════════════════════════════════
