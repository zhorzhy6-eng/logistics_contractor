#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Окно «Данные для ЭТрН»: заполнение и формирование файла титула Т1.

Зачем окно
----------
В заявке нет примерно трети того, что требует формат электронной
транспортной накладной: грузоподъёмности и вместимости тягача, типа ТС,
точного времени погрузки, реквизитов своей организации и подписанта.
Остальное (стороны, водитель, машины, точки) уже заполнено в форме —
окно показывает эти данные и даёт поправить там, где формат строже
заявки.

Что делает окно
---------------
Собирает словарь для ``core.etrn``, проверяет его, формирует XML и
кладёт файл в папку рейса рядом с договором. Отправки в Контур нет:
файл загружается в кабинет оператора ИС ЭПД вручную (решение
05.12.2026).

Почему профиль организации отдельно
-----------------------------------
Наша организация не описывается заявкой (там перевозчик и заказчик),
поэтому её реквизиты берутся из профиля — ``services/etrn/profile.py``.
Профиль вводится один раз и переиспользуется во всех рейсах.

Qt: в connect — только методы и слоты, без lambda (цикл ссылок
Python ↔ Qt, см. AGENTS.md § 5.1).
"""

from __future__ import annotations

import logging
import os
import re
from functools import partial
from typing import Any, Callable, Dict, List, Optional

from PyQt5.QtWidgets import (
    QApplication, QComboBox, QDialog, QFileDialog, QFormLayout, QGroupBox,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton,
    QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QBrush, QColor

from core import data_paths
from services.table_import.source_files import copy_imports_for_document
from core.contracts.paths import contract_output_path
from db.crud.terminals import get_terminals, save_terminal
from db.crud.vehicle_sizes import get_vehicle_sizes, save_vehicle_sizes
from db.crud.vehicle_tech import (
    KIND_TRAILER,
    KIND_TRUCK,
    get_vehicle_tech,
    save_vehicle_tech,
)
from services.etrn.model_specs import (
    KIND_CARGO,
    get_spec,
    save_spec,
)
from core.data.contract_data import ContractData
from core.etrn.participants import known_participant_id, participant_problems
from services.etrn.profile import load_participant_ids, save_participant_id
from ui.customer_selection import preferred_customer_index, unique_customers
from core.etrn.format import (
    DEFAULT_LEASE_DOC,
    OWNERSHIP_TYPES,
    WATCHER_PARTIES,
    watchers_for_cargo,
)
from core.etrn.naming import (
    file_name_matches,
    id_file_problems,
    sha256_of,
)
from core.etrn.parser import IncomingTitleError, parse_title
from db.crud.etrn_incoming import find_incoming, save_incoming
from ui.etrn_incoming_dialog import IncomingTitleDialog
from core.etrn import (
    EtrnDataError,
    build_xml,
    file_name_for,
    make_id_file,
    validate,
    validate_bytes,
)
from services.etrn import build_title_data
from services.etrn.profile import (
    all_profiles,
    load_profile,
    organizations,
    profile_from_organization,
    save_profile,
)
from ui import theme

logger = logging.getLogger("ui.etrn_dialog")

#: Роли в перевозке: от них зависит вид титула (экспедитор/грузоотправитель).
ROLE_EXPEDITOR = "Экспедитор (грузоотправитель по поручению)"
ROLE_SHIPPER = "Грузоотправитель"

ROLE_VALUES = {ROLE_EXPEDITOR: "expeditor", ROLE_SHIPPER: "shipper"}

#: Пункт списка «добавить организацию»: открывает поиск по справочнику.
ADD_ORGANIZATION = "__add__"

#: Коды владения, при которых формат ждёт документ-основание.
OWNERSHIP_WITH_DOC = ("3", "4", "5")

#: Типовые параметры ТС-автовоза: грузоподъёмность (т) и вместимость (м³).
#: Схема требует их у тягача и прицепа, а автовозы по этим параметрам почти
#: не различаются (образцы Контура: 18/99 у тягача, 20/110 у прицепа).
#: Значения подставляются, только если в поле пусто — введённое вручную
#: или найденное в справочнике не перетирается.
DEFAULT_TRUCK_CAPACITY = "18"
DEFAULT_TRUCK_VOLUME = "99"
DEFAULT_TRAILER_CAPACITY = "20"
DEFAULT_TRAILER_VOLUME = "110"

#: Колонки таблицы груза.
#: Колонки таблицы груза. Габариты и объём — из формата ЭТрН
#: (``Габар`` и ``@Объем``): у половины позиций в образцах они заполнены.
CARGO_COLUMNS = (
    "VIN", "Марка / модель", "Масса, кг",
    "Длина, м", "Ширина, м", "Высота, м", "Объём, м³",
    # Откуда и куда едет машина: накладная — это пара «погрузка +
    # выгрузка», груз распределяется здесь (дефект 07.12.2026: машина
    # попадала во все накладные сразу).
    "Погрузка", "Выгрузка",
)

#: Номер колонки таблицы груза по полю.
CARGO_FIELD_COLUMNS = {
    "vin": 0,
    "brand_model": 1,
    "mass": 2,
    "length": 3,
    "width": 4,
    "height": 5,
    "volume": 6,
    "loading": 7,
    "unloading": 8,
}

#: Поле формы → колонка справочника моделей.
_SPEC_FIELDS = {
    "length": "length_m",
    "width": "width_m",
    "height": "height_m",
    "volume": "volume_m3",
}


#: Префикс «Погрузка 2 — » приходит из импорта заявок и дублирует заголовок.
_POINT_PREFIX = re.compile(r"^\s*(погрузка|выгрузка)\s*\d+\s*[—-]\s*", re.IGNORECASE)


def _clean_point_address(address: Any) -> str:
    """Адрес точки без служебного префикса «Погрузка N — »."""
    value = str(address or "").strip()
    if not value:
        return "—"
    return _POINT_PREFIX.sub("", value).strip() or value


def _short_city(point: Dict[str, Any]) -> str:
    """Короткая подпись точки: город (или начало адреса) для списка."""
    address = _clean_point_address(point.get("address") if point else "")
    if address == "—":
        return "адрес не указан"
    match = re.search(
        r"(?:^|,\s*)(?:г\.|город)\s+([^,]+)", address, re.IGNORECASE,
    )
    if match:
        return match.group(1).strip()[:30]
    parts = [part.strip() for part in address.split(",") if part.strip()]
    return parts[-1][:30] if parts else address[:30]


def long_path(path: str) -> str:
    """
    Путь для Windows длиннее 260 символов.

    Имя файла ЭТрН — это ``@ИдФайл``: около 160 символов (три
    идентификатора участников, дата и GUID). Вместе с папкой данных и
    папкой рейса путь легко переваливает за предел Windows, и обычный
    ``open`` падает с FileNotFoundError. Префикс ``\\\\?\\`` снимает
    ограничение; на других системах путь возвращается как есть.
    """
    if os.name != "nt":
        return path
    absolute = os.path.abspath(path)
    if absolute.startswith("\\\\?\\"):
        return absolute
    return "\\\\?\\" + absolute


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


class EtrnDialog(QDialog):
    """
    Окно заполнения данных титула грузоотправителя и формирования XML.

    :param contract: данные заявки (ContractData)
    :param vehicles: перевозимые автомобили из формы
    :param address_of: функция «адрес → запись справочника» (для реквизитов
        салона и структурированного адреса)
    :param output_dir: куда класть файл; по умолчанию общий output/
    """

    def __init__(
        self,
        contract: ContractData,
        vehicles: Optional[List[Dict[str, Any]]] = None,
        *,
        address_of: Optional[Callable[[str], Optional[Dict[str, Any]]]] = None,
        output_dir: Optional[str] = None,
        folder: Optional[str] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Данные для ЭТрН")
        # Окно должно вмещать длинные адреса и строки реквизитов: в узком
        # окне оператор видел обрезанный адрес выгрузки (жалоба 07.12.2026).
        self.setMinimumSize(1200, 700)
        # Окно открывается по ширине экрана: в таблице груза семь колонок
        # плюс «Погрузка»/«Выгрузка», при 1280 они не помещались и требовали
        # прокрутки вбок (жалоба 09.12.2026).
        screen = QApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            width = min(1680, max(1200, available.width() - 80))
            height = min(1040, max(760, available.height() - 80))
        else:
            width, height = 1500, 950
        self.resize(width, height)

        self.contract = contract
        self.vehicles = list(vehicles or [])
        self.address_of = address_of
        #: Папка договоров — в корне программы (core/data_paths.py). Путь
        #: считается в момент открытия окна, а не берётся константой
        #: модуля: константу посчитали бы при импорте, до выбора режима.
        self.output_dir = output_dir or str(data_paths.output_dir())
        #: Точная папка файла: папка созданного договора, если окно открыли
        #: сразу после него. Тогда XML лежит рядом с договором, а не в
        #: подпапке, пересчитанной по данным.
        self.folder = folder or ""
        #: Салоны, добавленные вручную: заявка может знать одну выгрузку,
        #: а везти нужно в два-четыре салона (каждый со своим ИНН).
        self.manual_unloadings: List[Dict[str, Any]] = []
        #: Справочник организаций — нужен только при добавлении своей
        #: организации (читается по кнопке, а не при открытии окна).
        self.organizations: List[Dict[str, Any]] = []
        self.saved_profiles = all_profiles()
        self.profile = load_profile()
        #: Последний сформированный файл (для тестов и отчёта окна).
        self.last_path = ""
        #: Предлагали ли уже добавить организацию при первом показе окна.
        self._profile_prompted = False
        #: Запускали ли автоподбор ИНН салона при открытии окна.
        self._salon_lookup_started = False

        # Встроенный справочник моделей: на типовых машинах масса и габариты
        # известны заранее, и оператору не нужно импортировать CSV вручную.
        # Заполняем один раз — если справочник ещё пуст.
        self._ensure_builtin_specs()

        self._build_ui()
        self._fill_from_data()
        # Диагностика: если заявка не отдала выгрузки, в логе видно, что
        # окно работало без точек, — иначе причину «одна накладная вместо
        # двух» искать негде (07.12.2026).
        logger.info(
            "Окно ЭТрН: погрузок %s, выгрузок %s, машин %s",
            len(self.contract.loadings or []),
            len(self._all_unloadings()),
            len(self.vehicles or []),
        )

    @staticmethod
    def _ensure_builtin_specs() -> None:
        """
        Приводит справочник моделей к проверенным данным.

        Вызывается при каждом открытии окна, а не только на пустой базе:
        черновики GigaChat (`source="llm"`) должны уступить встроенному
        справочнику, иначе «кривые» цифры остаются в типовых моделях
        (баг 07.12.2026: GS4 шёл с 1430 кг вместо 1745).
        """
        from services.etrn.model_specs import load_builtin_specs

        try:
            load_builtin_specs()
        except Exception as exc:  # noqa: BLE001 — окно не должно падать
            logger.warning("Встроенный справочник моделей: %s", type(exc).__name__)

    # ─────────────────────────────────────────────────────────
    # Построение окна
    # ─────────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        self.form_layout = QVBoxLayout(inner)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)

        self._build_document_block()
        self._build_organization_block()
        self._build_parties_block()
        self._build_vehicle_block()
        self._build_cargo_block()
        self._build_loading_block()

        buttons = QHBoxLayout()
        buttons.addStretch()
        self.btn_model_specs = QPushButton("Справочник моделей…")
        self.btn_model_specs.setToolTip(
            "Масса и габариты по моделям: заполнить один раз и импортировать CSV"
        )
        self.btn_model_specs.clicked.connect(self._on_open_model_specs)
        buttons.addWidget(self.btn_model_specs)

        self.btn_check = QPushButton("Проверить")
        self.btn_check.clicked.connect(self._on_check)
        buttons.addWidget(self.btn_check)

        self.btn_generate = theme.accent_button("📄 Сформировать XML")
        self.btn_generate.clicked.connect(self._on_generate)
        buttons.addWidget(self.btn_generate)

        # Кнопка «По всем салонам» живёт в блоке «Стороны» рядом с самими
        # полями грузополучателей — здесь её дублировать не нужно.

        close = QPushButton("Закрыть")
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        outer.addLayout(buttons)

    def _group(self, title: str) -> QFormLayout:
        """Группа полей с заголовком; возвращает форму для строк."""
        box = QGroupBox(title)
        form = QFormLayout(box)
        self.form_layout.addWidget(box)
        return form

    def _build_document_block(self) -> None:
        form = self._group("Основание")

        self.role_combo = QComboBox()
        self.role_combo.addItems(list(ROLE_VALUES))
        form.addRow("Роль в перевозке:", self.role_combo)

        header = self.contract.contract or {}
        self.number_edit = QLineEdit(str(header.get("number", "")))
        self.number_edit.setToolTip(
            "При формировании по всем салонам номер увеличивается: "
            "07122026-42, 07122026-43, … — у каждой накладной свой"
        )
        # Кнопка импорта — рядом с номером: её ищут там, где начинается
        # накладная, а не в конце блока «Основание».
        self.btn_incoming = QPushButton("📥 Открыть XML контрагента")
        self.btn_incoming.setToolTip(
            "Открыть накладную контрагента (файл XML титула грузоотправителя): "
            "данные перенесутся в форму, файл попадёт в журнал входящих"
        )
        self.btn_incoming.setMinimumHeight(30)
        self.btn_incoming.clicked.connect(self._on_load_incoming)
        number_row = QHBoxLayout()
        number_row.setContentsMargins(0, 0, 0, 0)
        number_row.addWidget(self.number_edit, 1)
        number_row.addWidget(self.btn_incoming)
        form.addRow("Номер ЭТрН *:", number_row)

        self.date_edit = QLineEdit(str(header.get("date", "")))
        form.addRow("Дата накладной *:", self.date_edit)

        self.order_number = QLineEdit(str(header.get("number", "")))
        form.addRow("Номер заявки *:", self.order_number)

        self.order_date = QLineEdit(str(header.get("date", "")))
        form.addRow("Дата заявки *:", self.order_date)

        self.order_extra = QLineEdit("")
        self.order_extra.setPlaceholderText("например: к договору №ТЭ0909/01 от 09.09.2026")
        form.addRow("Основание (доп.):", self.order_extra)

    # ─────────────────────────────────────────────────────────
    # Импорт входящей ЭТрН
    # ─────────────────────────────────────────────────────────

    def _on_load_incoming(self) -> None:
        """Выбор файла накладной контрагента: разбор и показ данных."""
        path, _ = QFileDialog.getOpenFileName(
            self, "Входящая ЭТрН", "",
            "Файл обмена (*.xml);;Все файлы (*)",
        )
        if not path:
            return
        try:
            with open(path, "rb") as handle:
                payload = handle.read()
        except OSError as exc:
            QMessageBox.warning(self, "Входящая ЭТрН", f"Файл не прочитан: {exc}")
            return
        try:
            title = parse_title(payload)
        except IncomingTitleError as exc:
            QMessageBox.warning(self, "Входящая ЭТрН", str(exc))
            return

        # Замечания о файле: имя и формат идентификатора, повторная загрузка.
        checksum = sha256_of(payload)
        notes = list(id_file_problems(title.get("id_file", "")))
        if not file_name_matches(title.get("id_file", ""), os.path.basename(path)):
            notes.append(
                "Имя файла на диске не совпадает с @ИдФайл: при передаче "
                "такой файл отклонят (правило формата)."
            )
        previous = None
        try:
            previous = find_incoming(title.get("id_file", ""), checksum)
        except Exception as exc:  # noqa: BLE001 — журнал не должен ломать импорт
            logger.warning("Журнал входящих: %s", type(exc).__name__)
        if previous:
            notes.append(
                "Этот файл уже разбирали "
                f"{previous.get('processed_at', '')}: похоже на повторную загрузку."
            )
        dialog = IncomingTitleDialog(
            self, title,
            self._incoming_applier(title, path, checksum),
            notes=notes,
        )
        dialog.exec_()

    def _incoming_applier(self, title: Dict[str, Any], path: str,
                          checksum: str):
        """Возвращает функцию переноса: после него файл попадает в журнал."""
        return partial(self._incoming_applied, title, path, checksum)

    def _incoming_applied(self, title: Dict[str, Any], path: str,
                          checksum: str, _title: Dict[str, Any]) -> None:
        """Переносит данные в форму и записывает файл в журнал."""
        self._apply_incoming(title)
        try:
            save_incoming(
                id_file=str(title.get("id_file") or ""),
                sha256=checksum,
                title=title,
                file_name=os.path.basename(path),
            )
        except Exception as exc:  # noqa: BLE001 — журнал не должен мешать
            logger.warning("Журнал входящих: %s", type(exc).__name__)

    @staticmethod
    def _split_datetime(value: Any) -> Dict[str, str]:
        """
        Разбирает дату-время файла: «02.11.2026T12:00:00+03:00».

        Возвращает дату, время и часовой пояс. В накладных JCS время идёт
        слитно с датой, и без разбора поле даты получало мусор
        («02.11.2026T12:00:00+03:00»), из-за чего файл не проходил схему
        (дефект 11.12.2026).
        """
        raw = str(value or "").strip()
        match = re.match(
            r"(\d{2}\.\d{2}\.\d{4})"
            r"(?:[T ](\d{2}:\d{2})(?::\d{2})?([+-]\d{2}:\d{2})?)?",
            raw,
        )
        if not match:
            return {"date": raw, "time": "", "timezone": ""}
        return {
            "date": match.group(1),
            "time": match.group(2) or "",
            "timezone": match.group(3) or "",
        }

    @staticmethod
    def _positive_int(value: Any) -> int:
        """Целое положительное из строки («10 000» / «10000»), иначе 0."""
        digits = "".join(ch for ch in str(value or "") if ch.isdigit())
        try:
            return int(digits)
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _incoming_vehicles(title: Dict[str, Any]) -> List[Dict[str, str]]:
        """
        Позиции груза → перевозимые машины.

        В ``НаимГруз`` VIN может идти в конце («JETOUR DASHING EC3...»),
        а может быть склеено НЕСКОЛЬКО машин в одной позиции — так делают
        накладные JCS: «LMGMU1G89T1331711 M8MC LMGMU1G88T1331764 M8MC ...».
        Одна позиция на четыре машины ломала импорт: в таблице появлялась
        одна строка без массы (дефект 11.12.2026).

        Массу позиции при нескольких VIN делим между машинами: сумма
        сохраняется, а оператор поправит точные значения.
        """
        vehicles: List[Dict[str, str]] = []
        for item in title.get("cargo") or []:
            name = str(item.get("name") or "").strip()
            upper = name.upper()
            matches = list(re.finditer(r"[A-HJ-NPR-Z0-9]{17}", upper))
            if not matches:
                vehicles.append({
                    "vin": "", "brand_model": name,
                    "mass": str(item.get("mass") or ""),
                    "length": str(item.get("length") or ""),
                    "width": str(item.get("width") or ""),
                    "height": str(item.get("height") or ""),
                })
                continue
            total_mass = EtrnDialog._positive_int(item.get("mass"))
            pieces = len(matches)
            share = total_mass // pieces if total_mass else 0
            for index, match in enumerate(matches):
                vin = match.group(0)
                # Марка — текст после VIN до следующего VIN; если пусто —
                # текст перед первым VIN (наш обычный формат).
                end = matches[index + 1].start() if index + 1 < pieces else len(name)
                brand = name[match.end():end].strip(" -,;")
                if not brand:
                    brand = name[:matches[0].start()].strip(" -,;")
                mass = str(share) if share else ""
                if share and index == 0 and total_mass % pieces:
                    mass = str(share + total_mass % pieces)
                vehicles.append({
                    "vin": vin,
                    "brand_model": brand or name,
                    "mass": mass,
                    "length": str(item.get("length") or ""),
                    "width": str(item.get("width") or ""),
                    "height": str(item.get("height") or ""),
                    "places": "1",
                })
        return vehicles

    def _apply_incoming(self, title: Dict[str, Any]) -> None:
        """
        Переносит данные накладной контрагента в форму.

        Заменяются номер, дата, транспорт и груз; заказчик и заявка
        заполняются, только если в форме пусто, — чужой документ не должен
        затирать уже введённые реквизиты наших сторон.
        """
        title = title or {}
        if title.get("number"):
            self.number_edit.setText(str(title["number"]))
        if title.get("date"):
            self.date_edit.setText(str(title["date"]))
        if title.get("order_number") and not self.order_number.text().strip():
            self.order_number.setText(str(title["order_number"]))
        if title.get("order_date") and not self.order_date.text().strip():
            self.order_date.setText(str(title["order_date"]))

        customer = title.get("customer") or {}
        if customer.get("name") and not self.customer_name.text().strip():
            self.customer_name.setText(str(customer["name"]))
            if customer.get("inn") and not self.customer_inn.text().strip():
                self.customer_inn.setText(str(customer["inn"]))
            if customer.get("kpp") and not self.customer_kpp.text().strip():
                self.customer_kpp.setText(str(customer["kpp"]))
            if customer.get("phone") and not self.customer_phone.text().strip():
                self.customer_phone.setText(str(customer["phone"]))

        vehicle = title.get("vehicle") or {}
        if vehicle.get("type"):
            self.vehicle_type.setText(str(vehicle["type"]))
        if vehicle.get("capacity"):
            self.vehicle_capacity.setText(str(vehicle["capacity"]))
        if vehicle.get("volume"):
            self.vehicle_volume.setText(str(vehicle["volume"]))
        if vehicle.get("owner_type"):
            index = self.owner_type.findData(str(vehicle["owner_type"]))
            if index >= 0:
                self.owner_type.setCurrentIndex(index)
        lease = vehicle.get("lease") or {}
        if lease.get("number"):
            self.lease_number.setText(str(lease["number"]))
        if lease.get("date"):
            self.lease_date.setText(str(lease["date"]))
        if lease.get("inn"):
            self.lease_inn.setText(str(lease["inn"]))

        trailer = title.get("trailer") or {}
        if trailer.get("plate"):
            self.trailer_type.setText(str(trailer.get("type") or "Прицеп"))
            if trailer.get("capacity"):
                self.trailer_capacity.setText(str(trailer["capacity"]))
            if trailer.get("volume"):
                self.trailer_volume.setText(str(trailer["volume"]))
            if trailer.get("owner_type"):
                index = self.trailer_owner_type.findData(
                    str(trailer["owner_type"]),
                )
                if index >= 0:
                    self.trailer_owner_type.setCurrentIndex(index)
        trailer_lease = trailer.get("lease") or {}
        if trailer_lease.get("number"):
            self.trailer_lease_number.setText(str(trailer_lease["number"]))
        if trailer_lease.get("date"):
            self.trailer_lease_date.setText(str(trailer_lease["date"]))
        if trailer_lease.get("inn"):
            self.trailer_lease_inn.setText(str(trailer_lease["inn"]))

        vehicles = self._incoming_vehicles(title)
        if vehicles:
            self.vehicles = vehicles
            self.cargo_table.setRowCount(len(self.vehicles))
            self._fill_cargo_table()

        loading = title.get("loading") or {}
        if loading.get("address"):
            self.loading_address_label.setText(_clean_point_address(
                loading["address"],
            ))
        arrive = self._split_datetime(loading.get("arrive"))
        depart = self._split_datetime(loading.get("datetime"))
        date_value = arrive["date"] or depart["date"]
        if date_value:
            self.loading_date.setText(date_value)
        if arrive["time"]:
            self.loading_time.setText(arrive["time"])
        elif depart["time"]:
            self.loading_time.setText(depart["time"])
        if depart["time"]:
            self.loading_depart_time.setText(depart["time"])
        timezone = arrive["timezone"] or depart["timezone"]
        if timezone and not self.loading_timezone.text().strip():
            self.loading_timezone.setText(timezone)

        QMessageBox.information(
            self, "Входящая ЭТрН",
            "Данные перенесены в форму. Проверьте номер, транспорт и груз "
            "перед формированием файла.",
        )

    def _build_organization_block(self) -> None:
        form = self._group("Своя организация и подписант")

        # В списке — ТОЛЬКО наши организации: они сохранены профилями
        # (у нас их две — ООО и ИП). Справочник организации большой, в нём
        # все контрагенты, и показывать его целиком бессмысленно: нужная
        # организация добавляется один раз через поиск.
        self.org_combo = QComboBox()
        self.org_combo.addItem("— выберите организацию —", "")
        self._fill_organization_combo()
        self.org_combo.currentIndexChanged.connect(self._on_organization_selected)
        form.addRow("Наша организация:", self.org_combo)

        self.org_label = QLabel(self._organization_summary())
        self.org_label.setWordWrap(True)
        form.addRow("Реквизиты:", self.org_label)

        # Телефон грузоотправителя обязателен в Т1, а в карточке организации
        # его часто нет (DaData телефоны не отдаёт). Правится прямо здесь:
        # кнопка «💾» запоминает номер в профиле, не дожидаясь генерации.
        self.org_phone = QLineEdit(str(self.profile.get("phone", "")))
        self.org_phone.setPlaceholderText("")
        phone_row = QHBoxLayout()
        phone_row.setContentsMargins(0, 0, 0, 0)
        phone_row.addWidget(self.org_phone)
        self.btn_save_phone = QPushButton("💾 Сохранить")
        self.btn_save_phone.setToolTip(
            "Сохранить телефон в профиль организации (для следующих файлов)"
        )
        self.btn_save_phone.setMinimumWidth(40)
        self.btn_save_phone.clicked.connect(self._on_save_phone)
        phone_row.addWidget(self.btn_save_phone)
        phone_widget = QWidget()
        phone_widget.setLayout(phone_row)
        form.addRow("Телефон:", phone_widget)

        edit_button = QPushButton("Реквизиты и добавление организации…")
        edit_button.clicked.connect(self._on_edit_profile)
        form.addRow("", edit_button)

        self.signer_fio = QLineEdit(
            str(self.profile.get("director_name", ""))
        )
        form.addRow("Подписант (ФИО) *:", self.signer_fio)

        self.signer_position = QLineEdit(
            str(self.profile.get("director_position", ""))
        )
        form.addRow("Должность *:", self.signer_position)

        self._select_saved_organization()
        self._update_organization_hint()

    def _update_organization_hint(self) -> None:
        """Подсказка, пока не добавлено ни одной своей организации."""
        if self.saved_profiles:
            return
        self.org_label.setText(
            "Организации ещё не добавлены. Нажмите «Реквизиты и добавление "
            "организации…» и найдите организацию в справочнике по ИНН или "
            "названию — она запомнится и появится в списке."
        )

    def _apply_selected_customer(self) -> None:
        """Переносит выбранного заказчика в поля (после их создания)."""
        self._apply_customer_record(self.customer_combo.currentIndex())

    def _fill_organization_combo(self) -> None:
        """Заполняет список нашими организациями (сохранённые профили)."""
        self.org_combo.blockSignals(True)
        self.org_combo.clear()
        self.org_combo.addItem("— выберите организацию —", "")
        for inn, profile in sorted(
            self.saved_profiles.items(),
            key=lambda item: str(item[1].get("full_name", "")).lower(),
        ):
            name = str(profile.get("full_name")
                       or profile.get("short_name") or inn).strip()
            self.org_combo.addItem(f"{name} (ИНН {inn})", inn)
        self.org_combo.addItem("➕ Добавить организацию…", ADD_ORGANIZATION)
        self.org_combo.blockSignals(False)

    def _build_parties_block(self) -> None:
        form = self._group("Стороны")
        customer = self.contract.customer or {}
        carrier = self.contract.carrier or {}
        own_inn = str(
            self.profile.get("organization_inn") or self.profile.get("inn") or ""
        ).strip()

        # Заказчик выбирается списком из справочника: их несколько
        # (JCS, ИП и другие), и вводить реквизиты руками каждый раз не
        # нужно (требование 11.12.2026). Поля ниже остаются для правки:
        # запись справочника главнее, ручной ввод — для разовых случаев.
        self.customer_combo = QComboBox()
        self._customer_records: List[Dict[str, Any]] = []
        self._customer_record: Optional[Dict[str, Any]] = None
        self._fill_customer_combo(customer)
        form.addRow("Заказчик перевозки (выберите):", self.customer_combo)

        # Заказчик перевозки: в Т1 у него обязательны наименование, ИНН и
        # телефон. Если в заявке его нет (частая ситуация), ввести можно
        # прямо здесь — иначе проверка показывала ошибку, которую негде
        # исправить (баг 07.12.2026).
        self.customer_name = QLineEdit(
            str(customer.get("full_name") or customer.get("short_name") or "")
        )
        self.customer_name.setPlaceholderText("наименование заказчика")
        form.addRow("Наименование заказчика *:", self.customer_name)

        customer_inn = str(customer.get("inn") or "").strip()
        if not customer_inn:
            # Заказчик — наша организация: ИНН уже есть в профиле.
            name = str(customer.get("full_name") or "").strip()
            if own_inn and (not name or self.profile.get("full_name") == name):
                customer_inn = own_inn
        self.customer_inn = QLineEdit(customer_inn)
        inn_row = QHBoxLayout()
        inn_row.setContentsMargins(0, 0, 0, 0)
        inn_row.addWidget(self.customer_inn)
        self.btn_find_customer_inn = QPushButton("🔎 ИНН")
        self.btn_find_customer_inn.setToolTip(
            "Найти ИНН заказчика в DaData по наименованию"
        )
        self.btn_find_customer_inn.setMinimumWidth(40)
        self.btn_find_customer_inn.clicked.connect(self._on_find_customer_inn)
        inn_row.addWidget(self.btn_find_customer_inn)
        inn_widget = QWidget()
        inn_widget.setLayout(inn_row)
        form.addRow("ИНН заказчика *:", inn_widget)

        # Телефон заказчика обязателен в Т1, а в карточке его часто нет
        # (DaData телефоны не отдаёт). Правится здесь и запоминается —
        # иначе оператор не понимает, где исправить ошибку проверки.
        # Если заказчик перевозки — наша же организация, телефон берём из
        # профиля: он там уже есть, второй раз вводить нечего.
        own_inn = str(
            self.profile.get("organization_inn") or self.profile.get("inn") or ""
        ).strip()
        customer_inn = str(customer.get("inn") or "").strip()
        customer_phone = str(customer.get("phone") or "").strip()
        if not customer_phone and own_inn and customer_inn == own_inn:
            customer_phone = str(self.profile.get("phone") or "").strip()
        self.customer_phone = QLineEdit(customer_phone)
        # Подсказки-примеры в этих полях не ставим: «+7 900 000-00-00»
        # выглядел как введённый номер, хотя полем он не является.
        self.customer_phone.setPlaceholderText("")
        customer_row = QHBoxLayout()
        customer_row.setContentsMargins(0, 0, 0, 0)
        customer_row.addWidget(self.customer_phone)
        self.btn_save_customer_phone = QPushButton("💾 Сохранить")
        self.btn_save_customer_phone.setToolTip(
            "Сохранить телефон в карточку заказчика (для следующих файлов)"
        )
        self.btn_save_customer_phone.setMinimumWidth(40)
        self.btn_save_customer_phone.clicked.connect(self._on_save_customer_phone)
        customer_row.addWidget(self.btn_save_customer_phone)
        customer_widget = QWidget()
        customer_widget.setLayout(customer_row)
        form.addRow("Телефон заказчика *:", customer_widget)

        self.carrier_label = QLabel(
            str(carrier.get("full_name") or carrier.get("short_name") or "—")
        )
        self.carrier_label.setWordWrap(True)
        form.addRow("Перевозчик:", self.carrier_label)

        # Телефон перевозчика — та же история, что у заказчика.
        self.carrier_phone = QLineEdit(str(carrier.get("phone", "")))
        # Идентификатор участника ЭДО перевозчика: нужен в ИдФайл, иначе
        # Контур не находит перевозчика (дефект 11.12.2026). Известный по
        # ИНН подставляется, введённый оператором — главнее и запоминается.
        carrier_inn = str(carrier.get("inn") or "")
        saved_ids = load_participant_ids()
        self.carrier_edo_id = QLineEdit(
            saved_ids.get("".join(ch for ch in carrier_inn if ch.isdigit()))
            or known_participant_id(carrier_inn)
        )
        self.carrier_edo_id.setPlaceholderText("2BM-ИНН-КПП-…")
        form.addRow("Ид перевозчика (ЭДО):", self.carrier_edo_id)
        self.carrier_phone.setPlaceholderText("")
        carrier_row = QHBoxLayout()
        carrier_row.setContentsMargins(0, 0, 0, 0)
        carrier_row.addWidget(self.carrier_phone)
        self.btn_save_carrier_phone = QPushButton("💾 Сохранить")
        self.btn_save_carrier_phone.setToolTip(
            "Сохранить телефон в карточку перевозчика (для следующих файлов)"
        )
        self.btn_save_carrier_phone.setMinimumWidth(40)
        self.btn_save_carrier_phone.clicked.connect(self._on_save_carrier_phone)
        carrier_row.addWidget(self.btn_save_carrier_phone)
        carrier_widget = QWidget()
        carrier_widget.setLayout(carrier_row)
        form.addRow("Телефон перевозчика *:", carrier_widget)

        # В Т1 грузополучатель ОДИН, поэтому на каждый салон — отдельная
        # накладная. Поля видны СРАЗУ для каждого места выгрузки (не список
        # выбора): оператор сверяет салоны глазами, а не по одному в списке.
        self.unloading_rows: List[Dict[str, Any]] = []
        self.unloadings_holder = QVBoxLayout()
        points = self._all_unloadings() or [{}]
        for number, point in enumerate(points, start=1):
            self._add_unloading_row(point, number)
        holder_widget = QWidget()
        holder_widget.setLayout(self.unloadings_holder)
        form.addRow(holder_widget)

        self.btn_add_unloading = QPushButton("➕ Добавить салон")
        self.btn_add_unloading.setToolTip(
            "Ещё одно место выгрузки: в Т1 на каждый салон отдельный файл"
        )
        self.btn_add_unloading.clicked.connect(self._on_add_unloading)
        form.addRow("", self.btn_add_unloading)

        self.btn_generate_all = QPushButton("🗂 По всем салонам")
        self.btn_generate_all.setToolTip(
            "Сформировать отдельный XML для каждого места выгрузки"
        )
        self.btn_generate_all.clicked.connect(self._on_generate_all)
        self.btn_generate_all.setEnabled(len(self.unloading_rows) > 1)
        form.addRow("", self.btn_generate_all)

        # Поля заказчика уже созданы — переносим выбранную запись списка.
        self._apply_selected_customer()

    def _add_unloading_row(self, point: Dict[str, Any], number: int) -> Dict[str, Any]:
        """
        Один блок полей грузополучателя (по одному на место выгрузки).

        Внутри: наименование, ИНН, КПП, телефон и кнопки поиска/сохранения.
        Все блоки видны одновременно — оператор сверяет салоны по списку.
        """
        point = dict(point or {})
        record = self._point_record(point, "unloading") if point else {}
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
        find_inn.clicked.connect(self._on_find_salon_inn)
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
        find_phone.clicked.connect(self._on_find_salon_phone)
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
        save_button.clicked.connect(self._on_save_salon)
        box_form.addRow("", save_button)
        # Кнопки нажимаются в своём блоке — запоминаем их в строке, чтобы
        # обработчик понял, к какому салону относится нажатие.

        self.unloadings_holder.addWidget(box)
        row = {
            "point": point, "box": box, "name": name, "inn": inn,
            "kpp": kpp, "phone": phone, "edo_id": edo_id,
            "find_inn": find_inn, "find_phone": find_phone,
            "save": save_button,
        }
        self.unloading_rows.append(row)
        if number == 1:
            # Совместимость: остальной код говорит про «первый салон».
            self.consignee_name = name
            self.consignee_inn = inn
            self.consignee_kpp = kpp
            self.consignee_phone = phone
            self.consignee_edo_id = edo_id
        return row

    # ─────────────────────────────────────────────────────────
    # Грузополучатель: ИНН из DaData, телефон — вручную
    # ─────────────────────────────────────────────────────────

    def _unloading_record(self) -> Dict[str, Any]:
        """Запись справочника выбранной точки выгрузки (салон и город)."""
        return self._point_record(self._unloading_point(), "unloading")

    # ─────────────────────────────────────────────────────────
    # Точки маршрута: выбор места погрузки и выгрузки
    # ─────────────────────────────────────────────────────────

    @staticmethod
    def _fill_points_combo(combo: QComboBox, points: List[Dict[str, Any]],
                           prefix: str) -> None:
        """Заполняет список точек: «Выгрузка 1 — адрес», data = номер с 1."""
        combo.clear()
        for number, point in enumerate(points or [], 1):
            address = str((point or {}).get("address") or "").strip()
            short = address if len(address) <= 60 else address[:57] + "…"
            label = f"{prefix} {number} — {short}" if short else f"{prefix} {number}"
            combo.addItem(label, number)
        if combo.count() == 0:
            combo.addItem("—", 0)

    def _point_by_combo(self, combo: QComboBox,
                        points: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Точка заявки, выбранная в списке (по умолчанию — первая)."""
        if not points:
            return {}
        data = combo.currentData()
        try:
            number = int(data)
        except (TypeError, ValueError):
            number = 1
        if 1 <= number <= len(points):
            return points[number - 1]
        return points[0]

    def _all_unloadings(self) -> List[Dict[str, Any]]:
        """
        Все места выгрузки: точки заявки + добавленные вручную + те, что
        указаны у машин во вкладке «Перевозимые авто».

        У машины может стоять «Выгрузка 2», даже когда в таблице точек
        договора одна выгрузка (или она не сохранилась). Такие выгрузки
        добавляются сюда, чтобы окно не собирало одну накладную вместо двух
        (жалоба 07.12.2026: ТЕРРА АВТО и Алькор).
        """
        points = [dict(point) for point in (self.contract.unloadings or [])]
        points.extend(self.manual_unloadings)
        seen_ids = {
            str(point.get("address_id")) for point in points
            if point.get("address_id") not in (None, "", 0)
        }
        for vehicle in self.vehicles or []:
            if not isinstance(vehicle, dict):
                continue
            index = vehicle.get("unloading_index") or 0
            record_id = vehicle.get("unloading_address_id")
            try:
                index = int(index)
            except (TypeError, ValueError):
                index = 0
            # Выгрузка уже есть в списке (по номеру или по ссылке).
            if 1 <= index <= len(points):
                continue
            if record_id not in (None, "", 0):
                key = str(record_id)
                if key in seen_ids:
                    continue
                seen_ids.add(key)
                record = self._record_by_id(record_id)
                address = str(record.get("address") or "").strip()
                points.append({
                    "address": address,
                    "address_id": record_id,
                    "name": str(record.get("salon_name") or "").strip(),
                    "salon_name": str(record.get("salon_name") or "").strip(),
                    "salon_inn": str(record.get("salon_inn") or "").strip(),
                    "salon_kpp": str(record.get("salon_kpp") or "").strip(),
                    "salon_phone": str(record.get("salon_phone") or "").strip(),
                })
        return points

    @staticmethod
    def _record_by_id(record_id: Any) -> Dict[str, Any]:
        """Запись справочника адресов по id (или пустая)."""
        try:
            from db.crud.addresses import get_address

            return get_address(int(record_id)) or {}
        except Exception as exc:  # noqa: BLE001 — справочник может быть занят
            logger.warning("Адрес по id: %s", type(exc).__name__)
            return {}

    def _loading_point(self) -> Dict[str, Any]:
        return self._point_by_combo(
            getattr(self, "loading_combo", QComboBox()), self.contract.loadings,
        )

    def _unloading_point(self) -> Dict[str, Any]:
        """Точка первого места выгрузки (для города и адреса)."""
        rows = getattr(self, "unloading_rows", None) or []
        if rows:
            return dict(rows[0].get("point") or {})
        points = self._all_unloadings()
        return points[0] if points else {}

    def _on_add_unloading(self) -> None:
        """
        Кнопка «➕ Добавить салон»: появляется ещё один блок полей.

        В Т1 на каждый салон отдельная накладная (у них разные ИНН),
        а в заявке часто указана одна выгрузка. Новый блок сразу виден
        и заполняется как обычные поля.
        """
        from PyQt5.QtWidgets import QInputDialog

        name, ok = QInputDialog.getText(
            self, "Ещё один салон",
            "Наименование грузополучателя (салона):",
        )
        if not ok or not name.strip():
            return
        current = self._unloading_point()
        point = {
            "name": name.strip(),
            "salon_name": name.strip(),
            "address": str(current.get("address") or ""),
            "address_id": current.get("address_id"),
        }
        self.manual_unloadings.append(point)
        row = self._add_unloading_row(point, len(self.unloading_rows) + 1)
        # Реквизиты, уже введённые в окне, копируем в новый блок: чаще всего
        # салон тот же по форме, а ИНН оператор поправит. Пустые поля
        # остаются пустыми.
        if len(self.unloading_rows) > 1:
            previous = self.unloading_rows[-2]
            for field in ("inn", "kpp", "phone"):
                if not row[field].text().strip():
                    row[field].setText(previous[field].text().strip())
        self.btn_generate_all.setEnabled(len(self.unloading_rows) > 1)
        # Новый салон должен появиться в колонке «Выгрузка» таблицы груза.
        self._refresh_cargo_unloading_combos()

    def _row_by_button(self, button) -> Dict[str, Any]:
        """Блок грузополучателя, которому принадлежит нажатая кнопка."""
        for row in getattr(self, "unloading_rows", []) or []:
            if button in (
                row.get("find_inn"), row.get("find_phone"), row.get("save"),
            ):
                return row
        return (self.unloading_rows or [{}])[0]

    def _row_values(self, row: Dict[str, Any]) -> Dict[str, str]:
        """Значения полей одного блока грузополучателя."""
        return {
            "name": row["name"].text().strip(),
            "inn": row["inn"].text().strip(),
            "kpp": row["kpp"].text().strip(),
            "phone": row["phone"].text().strip(),
            "edo_id": row["edo_id"].text().strip(),
        }

    def _on_loading_point_changed(self, _index: int) -> None:
        """Смена места погрузки: адрес, дата, время и терминал — из точки."""
        loading = self._loading_point()
        record = self._point_record(loading, "loading")
        self.loading_address_label.setText(_clean_point_address(loading.get("address")))
        if loading.get("date"):
            self.loading_date.setText(str(loading.get("date")))
        if record.get("timezone"):
            self.loading_timezone.setText(str(record.get("timezone")))

    def _on_unloading_point_changed(self, _index: int) -> None:
        """Смена места выгрузки: грузополучатель из записи справочника."""
        unloading = self._unloading_point()
        record = self._point_record(unloading, "unloading")
        self.consignee_name.setText(
            str(record.get("salon_name", "") or unloading.get("name", ""))
        )
        self.consignee_inn.setText(str(record.get("salon_inn", "")))
        self.consignee_kpp.setText(str(record.get("salon_kpp", "")))
        self.consignee_phone.setText(str(record.get("salon_phone", "")))

    def _point_geo(self, row: Dict[str, Any]) -> tuple:
        """
        Город и улица места выгрузки для поиска салона.

        Сначала справочник адресов (бесплатно и надёжно), затем разбор
        адреса подсказками DaData — адрес в заявке часто записан словами.
        Именно улица даёт точное совпадение: «Капитан Ижевск Молодежная»
        → ООО «КАПИТАН» по той же улице (проверено 07.12.2026).
        """
        point = row.get("point") or {}
        record = self._point_record(point, "unloading")
        city = str(record.get("city") or "").strip()
        street = str(record.get("street") or "").strip()
        if city and street:
            return city, street
        address = str(point.get("address") or record.get("address") or "").strip()
        if not address:
            return city, street
        try:
            from infrastructure.api.dadata import DadataClient

            parsed = DadataClient().suggest_addresses(address, count=1)
        except Exception as exc:  # noqa: BLE001 — поиск не должен падать
            logger.warning("DaData: адрес не разобран (%s)", type(exc).__name__)
            return city, street
        if parsed:
            first = parsed[0]
            city = city or str(first.get("city") or "").strip()
            street = street or str(first.get("street") or "").strip()
        return city, street

    def _on_find_salon_inn(self) -> None:
        """
        Ищет ИНН салона в DaData по названию и подставляет реквизиты.

        Если уверенного совпадения нет — подсказывает, что ввести вручную:
        чужой ИНН в накладной хуже пустого поля.
        """
        from services.etrn.salon_lookup import find_salon

        row = self._row_by_button(self.sender())
        name = row["name"].text().strip()
        if not name:
            QMessageBox.warning(
                self, "ИНН салона",
                "Сначала заполните наименование грузополучателя.",
            )
            return

        # Если ИНН уже введён — проверяем его и сверяем с названием.
        # Опечатка в одной цифре делает ИНН чужим, поэтому проверка нужна
        # до запроса в DaData по названию.
        inn_text = row["inn"].text().strip()
        if inn_text:
            from core.etrn.requisites import inn_problems
            problems = inn_problems(inn_text)
            if problems:
                QMessageBox.warning(
                    self, "ИНН салона",
                    "\n".join(problems) + "\n\nПоиск продолжится по названию.",
                )
            else:
                if self._salon_by_inn(inn_text, row):
                    return

        city, street = self._point_geo(row)

        self.setCursor(Qt.WaitCursor)
        try:
            found = find_salon(name, city, street)
        finally:
            self.unsetCursor()

        if not found:
            # Точного совпадения нет: показываем кандидатов, чтобы оператор
            # выбрал сам. Молча подставлять чужой ИНН нельзя.
            found = self._pick_salon_candidate(name, city, street)
            if not found:
                return
        row["inn"].setText(found["inn"])
        if found.get("kpp") and not row["kpp"].text().strip():
            row["kpp"].setText(found["kpp"])
        self._found_salon = found
        QMessageBox.information(
            self, "ИНН салона",
            f"Найден ИНН {found['inn']}. Проверьте название и сохраните "
            "салон в справочник.",
        )

    def _salon_by_inn(self, inn: str, row: Dict[str, Any]) -> bool:
        """
        Сверяет введённый ИНН с названием через DaData.

        Возвращает True, если реквизиты найдены и заполнены (дальше искать
        по названию не нужно). Если ИНН принадлежит другой организации —
        спрашивает оператора: подставить её данные или нет. Молча подменять
        название нельзя: в накладной должен быть тот салон, куда едет машина.
        """
        from services.etrn.salon_lookup import normalize_company_name

        try:
            from infrastructure.api.dadata import DadataClient

            found = DadataClient().find_party_by_inn(inn)
        except Exception as exc:  # noqa: BLE001 — сеть не должна ронять окно
            logger.warning("DaData по ИНН: %s", type(exc).__name__)
            QMessageBox.warning(
                self, "ИНН салона",
                "DaData недоступен. Поиск продолжится по названию.",
            )
            return False
        if not found:
            QMessageBox.information(
                self, "ИНН салона",
                f"DaData не нашёл организацию с ИНН {inn}.\n"
                "Проверьте цифры или найдите салон по названию.",
            )
            return False

        found_name = str(found.get("name") or "").strip()
        field_name = row["name"].text().strip()
        same = (
            not field_name
            or normalize_company_name(field_name)
            == normalize_company_name(found_name)
        )
        if not same:
            answer = QMessageBox.question(
                self, "ИНН принадлежит другой организации",
                f"ИНН {found.get('inn') or inn} принадлежит "
                f"«{found_name}».\nВ поле указано «{field_name}».\n\n"
                "Подставить реквизиты найденной организации?",
                QMessageBox.Yes | QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return False
            row["name"].setText(found_name)

        row["inn"].setText(str(found.get("inn") or inn))
        if found.get("kpp"):
            row["kpp"].setText(str(found["kpp"]))
        self._found_salon = found
        QMessageBox.information(
            self, "ИНН салона",
            f"ИНН {found.get('inn') or inn} принадлежит «{found_name}». "
            "Реквизиты проверены, сохраните салон в справочник.",
        )
        return True

    def _pick_salon_candidate(self, name: str, city: str,
                              street: str = "") -> Optional[Dict[str, Any]]:
        """
        Показывает кандидатов DaData и возвращает выбранного.

        Город указывается в строке списка: «ООО "Капитан" — Ижевск» или
        «ООО "Капитан" — Москва», чтобы оператор не взял чужую фирму.
        """
        from PyQt5.QtWidgets import QInputDialog

        from services.etrn.salon_lookup import salon_candidates

        self.setCursor(Qt.WaitCursor)
        try:
            candidates = salon_candidates(name, city, street)
        finally:
            self.unsetCursor()
        if not candidates:
            QMessageBox.information(
                self, "ИНН салона",
                "DaData не нашёл ни одной организации с таким названием. "
                "Проверьте написание или введите ИНН вручную.",
            )
            return None
        labels = []
        for item in candidates:
            parts = [f'{item["inn"]} — {item["name"]}']
            if item.get("city"):
                parts.append(item["city"])
            if not item.get("city_matches") and city:
                parts.append("другой город")
            labels.append(" — ".join(parts))
        choice, ok = QInputDialog.getItem(
            self, "ИНН салона",
            f"Точного совпадения нет. Кандидаты по названию «{name}»:",
            labels, 0, False,
        )
        if not ok or not choice:
            return None
        return candidates[labels.index(choice)]

    def _on_find_salon_phone(self) -> None:
        """
        Открывает поиск телефона в браузере.

        DaData телефоны организаций не отдаёт (поле есть, значение пустое),
        поэтому телефон ищется в интернете, а вставляется и сохраняется
        оператором — так номер можно проверить и поправить вручную.
        """
        import urllib.parse
        import webbrowser

        row = self._row_by_button(self.sender())
        name = row["name"].text().strip() or "автосалон"
        record = self._point_record(row.get("point") or {}, "unloading")
        city = str(record.get("city") or "").strip()
        query = f"{name} {city} телефон".strip()
        webbrowser.open(
            "https://yandex.ru/search/?text=" + urllib.parse.quote(query)
        )
        QMessageBox.information(
            self, "Телефон салона",
            "Открыт поиск в браузере. Найдите телефон, вставьте его в поле "
            "и нажмите «Сохранить салон в справочник».",
        )

    def _on_save_salon(self) -> None:
        """Сохраняет реквизиты салона в карточку точки выгрузки."""
        from db.crud.addresses import set_address_salon

        row = self._row_by_button(self.sender())
        point = row.get("point") or {}
        record = self._point_record(point, "unloading")
        addr_id = record.get("id") or point.get("address_id")
        if not addr_id:
            QMessageBox.warning(
                self, "Салон",
                "Точка выгрузки не найдена в справочнике — сохранить некуда.",
            )
            return
        found = getattr(self, "_found_salon", {}) or {}
        values = self._row_values(row)
        values = {
            "salon_name": values["name"],
            "salon_inn": values["inn"],
            "salon_kpp": values["kpp"],
            "salon_phone": values["phone"],
        }
        for key in ("ogrn", "email"):
            if found.get(key) and not record.get(f"salon_{key}"):
                values[f"salon_{key}"] = found[key]
        if set_address_salon(int(addr_id), values):
            QMessageBox.information(
                self, "Салон", "Реквизиты салона сохранены в справочник."
            )
        else:
            QMessageBox.warning(
                self, "Салон", "Не удалось сохранить: нет данных для записи."
            )

    def _fill_customer_combo(self, customer: Dict[str, Any]) -> None:
        """
        Заполняет список заказчиков из справочника.

        По умолчанию выбирается заказчик из договора (по ИНН), а если его
        нет — заказчик по умолчанию (JCS). Пункт «ввести вручную» нужен для
        разового заказчика, которого нет в справочнике.
        """
        try:
            from db.crud.organizations import get_all_organizations

            records = unique_customers(get_all_organizations(is_carrier=False))
        except Exception as exc:  # noqa: BLE001 — окно не должно падать
            logger.warning("Заказчики: справочник не прочитан (%s)",
                           type(exc).__name__)
            records = []
        self._customer_records = records

        blocked = self.customer_combo.blockSignals(True)
        try:
            self.customer_combo.clear()
            self.customer_combo.addItem("— ввести вручную —", None)
            for record in records:
                title = (record.get("short_name")
                         or record.get("full_name") or "без названия")
                self.customer_combo.addItem(
                    f"{title} (ИНН {record.get('inn', '')})", record.get("id"),
                )

            # Заказчик у нас всегда JCS: он выбирается даже если в договоре
            # записана наша организация (дефект 11.12.2026 — «Контур всё
            # равно подгружает нас в заказчика»).
            from db.crud.default_parties import default_customer_inn

            default_index = preferred_customer_index(
                records, None, default_inn=default_customer_inn(),
                prefer_default=True,
            )
            index = default_index + 1 if default_index >= 0 else 0
            if index == 0:
                # JCS в справочнике нет — тогда заказчик из договора.
                desired_inn = "".join(
                    ch for ch in str(customer.get("inn") or "") if ch.isdigit()
                )
                if desired_inn:
                    for position, record in enumerate(records):
                        inn = "".join(
                            ch for ch in str(record.get("inn") or "")
                            if ch.isdigit()
                        )
                        if inn == desired_inn:
                            index = position + 1
                            break
            self.customer_combo.setCurrentIndex(index)
        finally:
            self.customer_combo.blockSignals(blocked)
        self.customer_combo.currentIndexChanged.connect(
            self._on_customer_record_changed
        )

    def _customer_record_at(self, index: int) -> Optional[Dict[str, Any]]:
        """Запись справочника по индексу списка (0 — ручной ввод)."""
        if index <= 0 or index > len(self._customer_records):
            return None
        return self._customer_records[index - 1]

    def _on_customer_record_changed(self, index: int) -> None:
        """Выбор заказчика в списке: реквизиты переносятся в поля."""
        self._apply_customer_record(index)

    def _apply_customer_record(self, index: int) -> None:
        """Заполняет поля заказчика выбранной записью справочника."""
        record = self._customer_record_at(index)
        self._customer_record = record
        if not record:
            return
        name = (record.get("full_name") or record.get("short_name") or "").strip()
        if name:
            self.customer_name.setText(name)
        if record.get("inn"):
            self.customer_inn.setText(str(record["inn"]))
        if record.get("phone"):
            self.customer_phone.setText(str(record["phone"]))

    def _build_vehicle_block(self) -> None:
        form = self._group("Водитель и транспорт")
        driver = self.contract.driver or {}
        self.driver_label = QLabel(str(driver.get("full_name") or "—"))
        form.addRow("Водитель:", self.driver_label)

        self.vehicle_type = QLineEdit("Седельный тягач")
        form.addRow("Тип тягача *:", self.vehicle_type)

        self.vehicle_capacity = QLineEdit("")
        self.vehicle_capacity.setPlaceholderText("тонн, например 18")
        form.addRow("Грузоподъёмность тягача *:", self.vehicle_capacity)

        self.vehicle_volume = QLineEdit("")
        self.vehicle_volume.setPlaceholderText("куб. м, например 99")
        form.addRow("Вместимость тягача *:", self.vehicle_volume)

        self.trailer_type = QLineEdit("Специальный полуприцеп")
        form.addRow("Тип прицепа:", self.trailer_type)

        self.trailer_capacity = QLineEdit("")
        form.addRow("Грузоподъёмность прицепа:", self.trailer_capacity)

        self.trailer_volume = QLineEdit("")
        form.addRow("Вместимость прицепа:", self.trailer_volume)

        # ── Владение тягачом и основание (аренда/лизинг) ──
        self.owner_type = QComboBox()
        for code, label in OWNERSHIP_TYPES:
            self.owner_type.addItem(label, code)
        self.owner_type.currentIndexChanged.connect(self._on_ownership_changed)
        form.addRow("Владение тягачом *:", self.owner_type)

        self.lease_doc_name = QLineEdit(DEFAULT_LEASE_DOC)
        form.addRow("Основание (документ):", self.lease_doc_name)
        self.lease_number = QLineEdit("")
        form.addRow("Номер документа:", self.lease_number)
        self.lease_date = QLineEdit("")
        self.lease_date.setPlaceholderText("ДД.ММ.ГГГГ")
        form.addRow("Дата документа:", self.lease_date)
        self.lease_inn = QLineEdit("")
        self.lease_inn.setPlaceholderText("ИНН арендодателя / лизингодателя")
        form.addRow("ИНН владельца:", self.lease_inn)

        # ── Владение прицепом ──
        self.trailer_owner_type = QComboBox()
        for code, label in OWNERSHIP_TYPES:
            self.trailer_owner_type.addItem(label, code)
        self.trailer_owner_type.currentIndexChanged.connect(
            self._on_trailer_ownership_changed
        )
        form.addRow("Владение прицепом *:", self.trailer_owner_type)

        self.trailer_lease_number = QLineEdit("")
        form.addRow("Прицеп: номер документа:", self.trailer_lease_number)
        self.trailer_lease_date = QLineEdit("")
        form.addRow("Прицеп: дата документа:", self.trailer_lease_date)
        self.trailer_lease_inn = QLineEdit("")
        form.addRow("Прицеп: ИНН владельца:", self.trailer_lease_inn)

        self._on_ownership_changed()
        self._on_trailer_ownership_changed()
        self._apply_known_tech()

        self.btn_save_truck_models = QPushButton(
            "💾 Запомнить грузоподъёмность и вместимость для марок ТС"
        )
        self.btn_save_truck_models.setToolTip(
            "Сохранить значения в справочник моделей: следующие машины этих "
            "марок заполнятся автоматически"
        )
        self.btn_save_truck_models.clicked.connect(self._on_save_truck_models)
        form.addRow("", self.btn_save_truck_models)

    # ─────────────────────────────────────────────────────────
    # Память параметров тягача и прицепа по госномеру
    # ─────────────────────────────────────────────────────────

    @staticmethod
    def _normalize_plate(value: Any) -> str:
        """Госномер без пробелов и в верхнем регистре."""
        return "".join(str(value or "").split()).upper()

    def _truck_plate(self) -> str:
        return self._normalize_plate((self.contract.tractor or {}).get("plate_number"))

    def _trailer_plate(self) -> str:
        return self._normalize_plate((self.contract.trailer or {}).get("plate_number"))

    def _apply_known_tech(self) -> None:
        """
        Подставляет запомненные грузоподъёмность и вместимость ТС.

        В заявке их нет, а схема ЭТрН требует у тягача И прицепа. Номер
        машины повторяется — значит достаточно ввести один раз. Заполненные
        вручную значения не перетираются.
        """
        truck_plate = self._truck_plate()
        trailer_plate = self._trailer_plate()
        try:
            known = get_vehicle_tech([truck_plate, trailer_plate])
        except Exception as exc:  # noqa: BLE001 — окно не должно падать
            logger.warning("Параметры ТС: %s", type(exc).__name__)
            return
        truck = known.get(truck_plate) or {}
        trailer = known.get(trailer_plate) or {}
        # Если по госномеру ещё не помним — берём параметры модели ТС:
        # «VOLVO FH» и «JUYUN» встречаются из рейса в рейс с другими номерами.
        if not (truck.get("capacity") or truck.get("volume")):
            truck = self._tech_spec(
                KIND_TRUCK, (self.contract.tractor or {}).get("brand_model")
            ) or truck
        if not (trailer.get("capacity") or trailer.get("volume")):
            trailer = self._tech_spec(
                KIND_TRAILER, (self.contract.trailer or {}).get("brand_model")
            ) or trailer
        for widget, value in (
            (self.vehicle_capacity, truck.get("capacity")),
            (self.vehicle_volume, truck.get("volume")),
            (self.trailer_capacity, trailer.get("capacity")),
            (self.trailer_volume, trailer.get("volume")),
        ):
            if value and not widget.text().strip():
                widget.setText(str(value))

        # Типовые параметры автовоза: если ничего не нашли — не оставляем
        # обязательные поля пустыми. Прицеп заполняем только когда он есть
        # в заявке (иначе его строки в титул не попадут).
        for widget, value in (
            (self.vehicle_capacity, DEFAULT_TRUCK_CAPACITY),
            (self.vehicle_volume, DEFAULT_TRUCK_VOLUME),
        ):
            if not widget.text().strip():
                widget.setText(value)
        if trailer_plate:
            for widget, value in (
                (self.trailer_capacity, DEFAULT_TRAILER_CAPACITY),
                (self.trailer_volume, DEFAULT_TRAILER_VOLUME),
            ):
                if not widget.text().strip():
                    widget.setText(value)

    def _tech_spec(self, kind: str, model: Any) -> Dict[str, str]:
        """Параметры ТС из справочника моделей в терминах окна."""
        spec = self._model_spec(kind, model)
        if not spec:
            return {}
        return {
            "capacity": str(spec.get("capacity_t") or ""),
            "volume": str(spec.get("volume_m3") or ""),
        }

    def _on_save_truck_models(self) -> None:
        """Кнопка «💾» в блоке транспорта: модель ТС → грузоподъёмность/вместимость."""
        saved = 0
        for kind, source, capacity, volume in (
            (KIND_TRUCK, self.contract.tractor or {},
             self.vehicle_capacity.text(), self.vehicle_volume.text()),
            (KIND_TRAILER, self.contract.trailer or {},
             self.trailer_capacity.text(), self.trailer_volume.text()),
        ):
            model = str(source.get("brand_model") or "").strip()
            values: Dict[str, Any] = {}
            if capacity.strip():
                values["capacity_t"] = capacity.strip()
            if volume.strip():
                values["volume_m3"] = volume.strip()
            if model and values and save_spec(kind, model, values):
                saved += 1
        if not saved:
            QMessageBox.warning(
                self, "Справочник моделей",
                "Нечего запоминать: нет марки ТС или пусты грузоподъёмность "
                "и вместимость.",
            )
            return
        logger.info("Модели ТС записаны в справочник: %s", saved)
        QMessageBox.information(
            self, "Справочник моделей",
            f"Запомнено моделей ТС: {saved}.",
        )

    def _save_known_tech(self) -> None:
        """Запоминает параметры ТС по госномерам для следующих рейсов."""
        items = []
        for plate, kind, capacity, volume in (
            (self._truck_plate(), KIND_TRUCK,
             self.vehicle_capacity.text(), self.vehicle_volume.text()),
            (self._trailer_plate(), KIND_TRAILER,
             self.trailer_capacity.text(), self.trailer_volume.text()),
        ):
            if plate:
                items.append({
                    "plate": plate, "kind": kind,
                    "capacity": capacity.strip(), "volume": volume.strip(),
                })
        try:
            save_vehicle_tech(items)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Параметры ТС не запомнены: %s", type(exc).__name__)

    def _ownership_document_widgets(self, prefix: str) -> List[QWidget]:
        """Поля документа-основания для тягача или прицепа."""
        if prefix == "trailer":
            return [self.trailer_lease_number, self.trailer_lease_date,
                    self.trailer_lease_inn]
        return [self.lease_doc_name, self.lease_number, self.lease_date,
                self.lease_inn]

    def _set_document_enabled(self, prefix: str, enabled: bool) -> None:
        for widget in self._ownership_document_widgets(prefix):
            widget.setEnabled(enabled)

    def _on_ownership_changed(self, _index: int = 0) -> None:
        """
        Документ-основание нужен только при аренде, лизинге и безвозмездном
        пользовании (коды 3, 4, 5). При собственности поля неактивны, чтобы
        их не заполняли зря.
        """
        code = str(self.owner_type.currentData() or "1")
        self._set_document_enabled("vehicle", code in OWNERSHIP_WITH_DOC)

    def _on_trailer_ownership_changed(self, _index: int = 0) -> None:
        code = str(self.trailer_owner_type.currentData() or "1")
        self._set_document_enabled("trailer", code in OWNERSHIP_WITH_DOC)

    def _lease_payload(self, prefix: str) -> Dict[str, str]:
        """Документ-основание в виде, который понимает сервис."""
        if prefix == "trailer":
            number = self.trailer_lease_number.text().strip()
            date = self.trailer_lease_date.text().strip()
            inn = self.trailer_lease_inn.text().strip()
            doc_name = DEFAULT_LEASE_DOC
        else:
            number = self.lease_number.text().strip()
            date = self.lease_date.text().strip()
            inn = self.lease_inn.text().strip()
            doc_name = self.lease_doc_name.text().strip()
        if not (number or date or inn):
            return {}
        return {"doc_name": doc_name, "number": number, "date": date, "inn": inn}

    # ─────────────────────────────────────────────────────────
    # Склад погрузки (справочник терминалов)
    # ─────────────────────────────────────────────────────────

    def _load_terminals(self) -> None:
        """Заполняет список складов из справочника (по частоте и алфавиту)."""
        try:
            rows = get_terminals()
        except Exception as exc:  # noqa: BLE001 — окно не должно падать
            logger.warning("Справочник терминалов: %s", type(exc).__name__)
            rows = []
        self.terminal_combo.blockSignals(True)
        self.terminal_combo.clear()
        self.terminal_combo.addItem("— ввести вручную —", "")
        for row in rows:
            name = str(row.get("name") or "").strip()
            inn = str(row.get("inn") or "").strip()
            label = f"{name} (ИНН {inn})" if inn else name
            self.terminal_combo.addItem(label, row)
        self.terminal_combo.blockSignals(False)

    def _on_terminal_selected(self, _index: int = 0) -> None:
        """Выбор склада подставляет его реквизиты в поля."""
        row = self.terminal_combo.currentData()
        if not isinstance(row, dict):
            return
        self.terminal_name.setText(str(row.get("name") or ""))
        self.terminal_inn.setText(str(row.get("inn") or ""))
        self.terminal_kpp.setText(str(row.get("kpp") or ""))
        self.terminal_phone.setText(str(row.get("phone") or ""))

    def _on_save_terminal(self) -> None:
        """Сохраняет введённый склад в справочник, чтобы не вводить снова."""
        name = self.terminal_name.text().strip()
        if not name:
            QMessageBox.warning(
                self, "Склад погрузки", "Укажите наименование склада."
            )
            return
        terminal_id = save_terminal({
            "name": name,
            "inn": self.terminal_inn.text().strip(),
            "kpp": self.terminal_kpp.text().strip(),
            "phone": self.terminal_phone.text().strip(),
        })
        if not terminal_id:
            QMessageBox.warning(
                self, "Склад погрузки",
                "Не удалось сохранить склад в справочник.",
            )
            return
        self._load_terminals()
        QMessageBox.information(
            self, "Склад погрузки", "Склад сохранён в справочник."
        )

    def _build_cargo_block(self) -> None:
        form = self._group("Груз")
        self.cargo_table = QTableWidget(len(self.vehicles), len(CARGO_COLUMNS))
        self.cargo_table.setHorizontalHeaderLabels(list(CARGO_COLUMNS))
        self.cargo_table.verticalHeader().setVisible(False)
        self.cargo_table.setMinimumHeight(120)
        # Колонки тянутся по ширине окна: горизонтальной прокрутки нет.
        header = self.cargo_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Stretch)
        self.cargo_table.verticalHeader().setDefaultSectionSize(26)
        self.cargo_table.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self._fill_cargo_table()
        form.addRow(self.cargo_table)

        # Наблюдатели: по автомобилям Jetour и Votour в файл добавляются
        # копии для трёх участников ЭДО — оператор должен это видеть.
        self.watchers_label = QLabel("")
        self.watchers_label.setWordWrap(True)
        self.watchers_label.setStyleSheet("color: #6c8ebf;")
        form.addRow(self.watchers_label)
        # Таблица уже заполнена до создания метки — выставляем текст сразу.
        self._update_watchers_label()

        self.btn_save_models = QPushButton(
            "💾 Запомнить массу и габариты для этих моделей"
        )
        self.btn_save_models.setToolTip(
            "Сохранить значения таблицы в справочник моделей: следующие "
            "машины этих моделей заполнятся автоматически"
        )
        self.btn_save_models.clicked.connect(self._on_save_cargo_models)
        form.addRow("", self.btn_save_models)

        self.btn_suggest_specs = QPushButton("🤖 Подсказать характеристики")
        self.btn_suggest_specs.setToolTip(
            "Заполнить пустые массу и габариты: справочник моделей, затем "
            "черновик GigaChat — с подтверждением, без автозамены"
        )
        self.btn_suggest_specs.clicked.connect(self._on_suggest_specs)
        form.addRow("", self.btn_suggest_specs)

    def _fill_cargo_table(self) -> None:
        """
        Заполняет таблицу груза по ``self.vehicles``.

        Отдельным методом, потому что таблицу перерисовывают не только при
        создании окна: импорт входящей ЭТрН заменяет список машин.
        """
        # Габариты машины не меняются от рейса к рейсу — их помнят по VIN.
        try:
            known_sizes = get_vehicle_sizes(
                [str(vehicle.get("vin") or "") for vehicle in self.vehicles]
            )
        except Exception as exc:  # noqa: BLE001 — окно не должно падать
            logger.warning("Габариты машин: %s", type(exc).__name__)
            known_sizes = {}

        for row, vehicle in enumerate(self.vehicles):
            vin_key = str(vehicle.get("vin") or "").strip().upper()
            known = known_sizes.get(vin_key) or {}
            # Справочник моделей — уровень выше памяти по VIN: новая машина
            # той же модели получает массу и габариты без истории рейсов.
            spec = self._model_spec(KIND_CARGO, vehicle.get("brand_model"))
            values = {
                "vin": str(vehicle.get("vin", "")),
                "brand_model": str(vehicle.get("brand_model", "")),
                # Массу брутто помним по VIN: в заявке её нет, а в титуле
                # она обязательна у каждой позиции груза.
                "mass": str(
                    vehicle.get("mass") or known.get("mass")
                    or spec.get("mass_kg") or ""
                ),
            }
            for field in ("length", "width", "height", "volume"):
                values[field] = str(
                    vehicle.get(field) or known.get(field)
                    or spec.get(_SPEC_FIELDS[field]) or ""
                )
            for field, column in CARGO_FIELD_COLUMNS.items():
                if field in ("loading", "unloading"):
                    continue
                self.cargo_table.setItem(
                    row, column, QTableWidgetItem(values.get(field, ""))
                )
            self._set_cargo_loading_combo(row, vehicle)
            self._set_cargo_unloading_combo(row, vehicle)
        self._fit_cargo_table()
        self._update_watchers_label()

    def _update_watchers_label(self) -> None:
        """Показывает, что в файл добавятся наблюдатели Jetour/Votour."""
        if not hasattr(self, "watchers_label"):
            return
        watchers = watchers_for_cargo(self.vehicles)
        if not watchers:
            self.watchers_label.setText("")
            return
        names = ", ".join(party[0] for party in WATCHER_PARTIES)
        self.watchers_label.setText(
            f"Наблюдатели (Jetour/Votour): {len(watchers)} — {names}"
        )

    def _fit_cargo_table(self) -> None:
        """
        Высота таблицы груза — по числу машин.

        «Сколько машин — такая таблица»: при 3–8 строках прокрутка внутри
        таблицы не нужна, её и не будет. Очень длинный список (больше 18
        строк) ограничивается, чтобы окно не уезжало за экран, — тогда
        прокрутка появляется осознанно.
        """
        if not hasattr(self, "cargo_table"):
            return
        rows = max(1, self.cargo_table.rowCount())
        header_height = self.cargo_table.horizontalHeader().sizeHint().height()
        row_height = self.cargo_table.verticalHeader().defaultSectionSize()
        visible = min(rows, 18)
        height = header_height + row_height * visible + 4
        self.cargo_table.setFixedHeight(max(120, height))
        if rows < visible:
            self.cargo_table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        else:
            self.cargo_table.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)

    def _set_cargo_loading_combo(self, row: int, vehicle: Dict[str, Any]) -> None:
        """
        Выбор места погрузки для машины (колонка «Погрузка»).

        В Т1 одно место погрузки, поэтому при 2–5 складах формируются
        отдельные накладные на каждую пару «погрузка + выгрузка».
        """
        combo = QComboBox()
        combo.addItem("— не указано", 0)
        points = list(self.contract.loadings or [])
        for number, point in enumerate(points, start=1):
            address = str(point.get("address") or "").strip()
            short = address if len(address) <= 40 else address[:37] + "…"
            combo.addItem(f"{number}. {short}" if short else f"{number}.", number)
        if len(points) == 1:
            combo.addItem("1. единственное место", 1)
        try:
            current = int(vehicle.get("loading_index") or 0)
        except (TypeError, ValueError):
            current = 0
        index = combo.findData(current)
        if index < 0 and len(points) == 1 and current == 0:
            index = 1                      # единственное место — по умолчанию
        combo.setCurrentIndex(index if index >= 0 else 0)
        combo.currentIndexChanged.connect(self._on_cargo_loading_changed)
        # Полный адрес — в подсказке: в ячейке он обрезан по ширине.
        combo.setToolTip("\n".join(
            _clean_point_address(point.get("address"))
            for point in points
        ) or "Места погрузки не заданы")
        self.cargo_table.setCellWidget(row, CARGO_FIELD_COLUMNS["loading"], combo)

    def _on_cargo_loading_changed(self, _index: int) -> None:
        """Выбор места погрузки в таблице груза: запоминаем в машине."""
        for row in range(self.cargo_table.rowCount()):
            combo = self.cargo_table.cellWidget(
                row, CARGO_FIELD_COLUMNS["loading"],
            )
            if combo is None or combo is not self.sender():
                continue
            try:
                value = int(combo.currentData() or 0)
            except (TypeError, ValueError):
                value = 0
            if 0 <= row < len(self.vehicles):
                self.vehicles[row]["loading_index"] = value
            return

    def _refresh_cargo_loading_combos(self) -> None:
        """Перестраивает списки «Погрузка» в таблице груза."""
        if not hasattr(self, "cargo_table"):
            return
        for row in range(self.cargo_table.rowCount()):
            combo = self.cargo_table.cellWidget(
                row, CARGO_FIELD_COLUMNS["loading"],
            )
            if not isinstance(combo, QComboBox):
                continue
            current = combo.currentData()
            vehicle = self.vehicles[row] if row < len(self.vehicles) else {}
            desired = current or int(vehicle.get("loading_index") or 0)
            self._set_cargo_loading_combo(row, dict(vehicle, loading_index=desired))

    def _set_cargo_unloading_combo(self, row: int, vehicle: Dict[str, Any]) -> None:
        """
        Выбор места выгрузки для машины (колонка «Выгрузка»).

        Список — все места выгрузки окна: точки заявки, выгрузки машин и
        добавленные вручную. Значение хранится в самой машине
        (`unloading_index`, 1 — первый салон).
        """
        combo = QComboBox()
        combo.addItem("— не указано", 0)
        for number, point in enumerate(self._all_unloadings(), start=1):
            address = str(point.get("address") or "").strip()
            name = str(point.get("salon_name") or point.get("name") or "").strip()
            label = f"{number}. {name}" if name else f"{number}."
            if address:
                short = address if len(address) <= 45 else address[:42] + "…"
                label += f" — {short}"
            combo.addItem(label, number)
        try:
            current = int(vehicle.get("unloading_index") or 0)
        except (TypeError, ValueError):
            current = 0
        index = combo.findData(current)
        combo.setCurrentIndex(index if index >= 0 else 0)
        combo.currentIndexChanged.connect(self._on_cargo_unloading_changed)
        # Полный адрес салона — в подсказке к списку.
        points = self._all_unloadings()
        combo.setToolTip("\n".join(
            _clean_point_address(point.get("address")) for point in points
        ) or "Места выгрузки не заданы")
        self.cargo_table.setCellWidget(row, CARGO_FIELD_COLUMNS["unloading"], combo)

    def _refresh_cargo_unloading_combos(self) -> None:
        """
        Обновляет списки «Выгрузка» в таблице груза после добавления салона.

        Без этого новая выгрузка не появляется в списке машин, и назначить
        её невозможно (машина остаётся «не указано»).
        """
        if not hasattr(self, "cargo_table"):
            return
        for row in range(self.cargo_table.rowCount()):
            combo = self.cargo_table.cellWidget(
                row, CARGO_FIELD_COLUMNS["unloading"],
            )
            if not isinstance(combo, QComboBox):
                continue
            current = combo.currentData()
            vehicle = self.vehicles[row] if row < len(self.vehicles) else {}
            # Если выбранного в списке нет (значение 0 = «не указано»),
            # берём то, что уже записано в машине: новый салон только
            # добавился, а намерение оператора терять нельзя.
            desired = current or int(vehicle.get("unloading_index") or 0)
            self._set_cargo_unloading_combo(
                row, dict(vehicle, unloading_index=desired),
            )

    def _on_cargo_unloading_changed(self, _index: int) -> None:
        """Выбор салона в таблице груза: запоминаем в машине."""
        for row in range(self.cargo_table.rowCount()):
            combo = self.cargo_table.cellWidget(
                row, CARGO_FIELD_COLUMNS["unloading"],
            )
            if combo is None or combo is not self.sender():
                continue
            try:
                value = int(combo.currentData() or 0)
            except (TypeError, ValueError):
                value = 0
            if 0 <= row < len(self.vehicles):
                self.vehicles[row]["unloading_index"] = value
            return

    def _model_spec(self, kind: str, model: Any) -> Dict[str, str]:
        """Запись справочника моделей или пустой словарь (окно не падает)."""
        text = str(model or "").strip()
        if not text:
            return {}
        try:
            return get_spec(kind, text) or {}
        except Exception as exc:  # noqa: BLE001
            logger.warning("Справочник моделей: %s", type(exc).__name__)
            return {}

    def _on_save_cargo_models(self) -> None:
        """
        Кнопка «💾» под таблицей груза: запоминает модель → масса/габариты.

        Сохраняются только строки, где введено хотя бы одно значение: пустые
        модели в справочник не попадают.
        """
        saved = 0
        for row, vehicle in enumerate(self.vehicles):
            model = str(vehicle.get("brand_model") or "").strip()
            if not model:
                continue
            values: Dict[str, Any] = {}
            for field, spec_field in _SPEC_FIELDS.items():
                item = self.cargo_table.item(row, CARGO_FIELD_COLUMNS[field])
                if item and item.text().strip():
                    values[spec_field] = item.text().strip()
            item = self.cargo_table.item(row, CARGO_FIELD_COLUMNS["mass"])
            if item and item.text().strip():
                values["mass_kg"] = item.text().strip()
            if values and save_spec(KIND_CARGO, model, values):
                saved += 1
        if not saved:
            QMessageBox.warning(
                self, "Справочник моделей",
                "Нечего запоминать: в таблице нет ни массы, ни габаритов.",
            )
            return
        logger.info("В справочник моделей записано: %s", saved)
        QMessageBox.information(
            self, "Справочник моделей",
            f"Запомнено моделей: {saved}. Следующие машины этих моделей "
            "заполнятся автоматически.",
        )

    def _build_loading_block(self) -> None:
        form = self._group("Погрузка")
        # В списке — только номер и город: длинный адрес в выпадающем списке
        # обрезается и читается плохо (жалоба 08.12.2026). Полный адрес
        # показывается отдельной строкой под списком.
        self.loading_combo = QComboBox()
        for number, point in enumerate(self.contract.loadings or [], start=1):
            self.loading_combo.addItem(
                f"Место погрузки {number} — {_short_city(point)}", number,
            )
        if self.loading_combo.count() == 0:
            self.loading_combo.addItem("—", 0)
        self.loading_combo.currentIndexChanged.connect(self._on_loading_point_changed)
        # Выбор нужен только когда мест погрузки несколько; в Т1 блок
        # `СвПогруз` один, поэтому выбирается место текущей накладной.
        self.loading_combo.setVisible(len(self.contract.loadings or []) > 1)
        form.addRow("Место погрузки:", self.loading_combo)

        loading = self._loading_point()
        record = self._point_record(loading, "loading")

        self.loading_address_label = QLabel(_clean_point_address(loading.get("address")))
        self.loading_address_label.setWordWrap(True)
        self.loading_address_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.loading_address_label.setStyleSheet(
            "padding: 6px; background: rgba(255,255,255,0.04); border-radius: 4px;"
        )
        form.addRow("Адрес погрузки:", self.loading_address_label)

        # Дата подачи: строка точки → плановая дата из «Договора» → дата
        # договора. Оператор заполняет плановые даты, а не строку точки.
        header = self.contract.contract or {}
        default_date = (
            str(loading.get("date") or "").strip()
            or str(header.get("loading_plan_date") or "").strip()
            or str(header.get("date") or "").strip()
        )
        self.loading_date = QLineEdit(default_date)
        form.addRow("Дата погрузки *:", self.loading_date)

        window_start = ""
        window_text = str(loading.get("time_window") or "").strip()
        if window_text:
            window_start = window_text.split("-")[0].strip()
        self.loading_time = QLineEdit(window_start)
        self.loading_time.setPlaceholderText("ЧЧ:ММ (по умолчанию — начало окна)")
        form.addRow("Время прибытия *:", self.loading_time)

        self.loading_depart_time = QLineEdit("")
        form.addRow("Время убытия:", self.loading_depart_time)

        self.loading_timezone = QLineEdit(str(record.get("timezone") or ""))
        self.loading_timezone.setPlaceholderText("+03:00")
        form.addRow("Часовой пояс:", self.loading_timezone)

        self.terminal_combo = QComboBox()
        self._load_terminals()
        self.terminal_combo.currentIndexChanged.connect(self._on_terminal_selected)
        form.addRow("Склад погрузки:", self.terminal_combo)

        self.terminal_name = QLineEdit("")
        self.terminal_name.setPlaceholderText("если погрузка на терминале")
        form.addRow("Терминал (наименование):", self.terminal_name)

        self.terminal_inn = QLineEdit("")
        form.addRow("Терминал (ИНН):", self.terminal_inn)

        self.terminal_kpp = QLineEdit("")
        form.addRow("Терминал (КПП):", self.terminal_kpp)

        self.terminal_phone = QLineEdit("")
        form.addRow("Терминал (телефон):", self.terminal_phone)

        self.btn_terminal_save = QPushButton("Сохранить склад в справочник")
        self.btn_terminal_save.clicked.connect(self._on_save_terminal)
        form.addRow("", self.btn_terminal_save)

    # ─────────────────────────────────────────────────────────
    # Заполнение и сбор данных
    # ─────────────────────────────────────────────────────────

    def _record(self, address: str) -> Dict[str, Any]:
        """Запись справочника по адресу точки (или пустая)."""
        if not address or not callable(self.address_of):
            return {}
        try:
            return self.address_of(address) or {}
        except Exception as exc:  # noqa: BLE001 — окно не должно падать
            logger.warning("Справочник адресов: %s", type(exc).__name__)
            return {}

    def _point_record(self, point: Dict[str, Any], point_type: str = "unloading"
                      ) -> Dict[str, Any]:
        """
        Запись справочника для точки маршрута.

        Порядок: ссылка ``address_id`` → точный текст адреса → поиск по
        частям адреса. Адрес в заявке часто записан иначе, чем в
        справочнике («влд. 112» против «владение 112»), и салон с ИНН и
        телефоном терялся (баг 07.12.2026).
        """
        point = point or {}
        record_id = point.get("address_id") or point.get("id")
        if record_id:
            try:
                from db.crud.addresses import get_address

                found = get_address(int(record_id))
                if found:
                    return found
            except Exception as exc:  # noqa: BLE001
                logger.warning("Запись адреса по id: %s", type(exc).__name__)
        exact = self._record(str(point.get("address", "")))
        if exact:
            return exact
        return self._search_point_record(point, point_type)

    def _search_point_record(self, point: Dict[str, Any], point_type: str
                             ) -> Dict[str, Any]:
        """
        Ищет запись справочника по первым частям адреса.

        Справочник умеет поиск подстрокой, поэтому «Московская обл, г Чехов»
        найдёт запись, даже если дом или владение в заявке написаны иначе.
        """
        from db.crud.addresses import get_addresses

        address = str(point.get("address") or "").strip()
        if not address:
            return {}
        parts = [part.strip() for part in address.split(",") if part.strip()]
        queries = []
        if len(parts) >= 2:
            queries.append(" ".join(parts[:2]))
        if parts:
            queries.append(parts[0])
        for query in queries:
            if len(query) < 6:
                continue
            try:
                rows = get_addresses(point_type, search=query, limit=20)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Поиск адреса: %s", type(exc).__name__)
                return {}
            for row in rows:
                if (str(row.get("salon_inn") or "").strip()
                        or str(row.get("salon_name") or "").strip()):
                    return row
        return {}

    def _organization_summary(self) -> str:
        if not self.profile:
            return "не заполнена — нажмите «Заполнить реквизиты…»"
        name = str(self.profile.get("full_name", "")).strip()
        inn = str(self.profile.get("inn", "")).strip()
        return f"{name} (ИНН {inn})" if name else "не заполнена"

    def _fill_from_data(self) -> None:
        """Дополняет поля значениями из заявки (после построения)."""
        loading = (self.contract.loadings or [{}])[0]
        window = str(loading.get("time_window", "")).strip()
        if window and not self.loading_time.text().strip():
            start = window.split("-")[0].strip()
            if start:
                self.loading_time.setText(start)

        # Терминал: если у точки погрузки есть наименование (склад, ТЛЦ),
        # подставляем его — ИНН/КПП оператор дополнит сам. В образцах
        # Контура владелец места погрузки указан в 21 случае из 22.
        if not self.terminal_name.text().strip():
            point_name = str(loading.get("name", "")).strip()
            if point_name:
                self.terminal_name.setText(point_name)

        trailer = self.contract.trailer or {}
        if not str(trailer.get("plate_number", "")).strip():
            self.trailer_type.setEnabled(False)
            self.trailer_capacity.setEnabled(False)
            self.trailer_volume.setEnabled(False)

    def _select_saved_organization(self) -> None:
        """Выбирает в списке ту организацию, что сохранена в профиле."""
        inn = str(
            self.profile.get("organization_inn") or self.profile.get("inn") or ""
        ).strip()
        if not inn:
            return
        for index in range(self.org_combo.count()):
            if str(self.org_combo.itemData(index) or "") == inn:
                self.org_combo.setCurrentIndex(index)
                return

    def _on_organization_selected(self, _index: int = 0) -> None:
        """
        Выбор нашей организации из сохранённых профилей.

        Список содержит только наши юрлица (ООО и ИП): в справочнике
        организации лежат все контрагенты, и показывать их целиком
        бессмысленно. Нужная организация добавляется один раз — через
        пункт «Добавить организацию…» (поиск по ИНН или названию).
        """
        data = self.org_combo.currentData()
        if data == ADD_ORGANIZATION:
            self._on_edit_profile()
            return
        inn = str(data or "").strip()
        if not inn:
            return
        self.profile = dict(self.saved_profiles.get(inn) or {})
        self.org_label.setText(self._organization_summary())
        # Подписант привязан к организации: у ООО подписывает директор, у ИП —
        # сам предприниматель. Поле обновляется ВСЕГДА, иначе при переключении
        # остаётся подписант предыдущего юрлица (баг 06.12.2026: выбрали ИП,
        # а в подписи остался директор ООО).
        self.signer_fio.setText(str(self.profile.get("director_name", "")))
        self.signer_position.setText(
            str(self.profile.get("director_position", ""))
        )
        self.org_phone.setText(str(self.profile.get("phone", "")))

    def _on_edit_profile(self) -> None:
        """
        Реквизиты организации: поиск по справочнику и сохранение профиля.

        Справочник читается здесь, а не при построении окна: 300 записей
        нужны только в момент добавления организации.
        """
        if not self.organizations:
            self.organizations = organizations()
        dialog = OrganizationProfileDialog(
            self.profile, self.organizations, parent=self
        )
        if dialog.exec_():
            self.profile = dialog.get_profile()
            save_profile(self.profile)
            inn = str(self.profile.get("organization_inn") or "").strip()
            if inn:
                self.saved_profiles[inn] = dict(self.profile)
            self._fill_organization_combo()
            self._select_saved_organization()
            self.org_label.setText(self._organization_summary())
            # Подписант из профиля: его вводят здесь же, и он относится к
            # выбранной организации, а не к предыдущей.
            self.signer_fio.setText(str(self.profile.get("director_name", "")))
            self.signer_position.setText(
                str(self.profile.get("director_position", ""))
            )
            self.org_phone.setText(str(self.profile.get("phone", "")))

    def _on_save_carrier_phone(self) -> None:
        """Кнопка «💾» у перевозчика: телефон в карточку организации."""
        self._save_party_phone("carrier", self.carrier_phone, "перевозчика")

    def _on_save_customer_phone(self) -> None:
        """Кнопка «💾» у заказчика: телефон (и ИНН, если ввели) в карточку."""
        self._save_party_phone(
            "customer", self.customer_phone, "заказчика",
            name_widget=self.customer_name, inn_widget=self.customer_inn,
        )

    def _on_find_customer_inn(self) -> None:
        """
        Кнопка «🔎»: ищет ИНН заказчика в DaData по наименованию.

        Заказчик перевозки в Т1 обязателен с ИНН, а в заявке его может не
        быть вовсе — искать вручную по названию долго.
        """
        from services.etrn.salon_lookup import find_salon

        name = self.customer_name.text().strip()
        if not name:
            QMessageBox.warning(
                self, "ИНН заказчика",
                "Сначала впишите наименование заказчика.",
            )
            return
        self.setCursor(Qt.WaitCursor)
        try:
            found = find_salon(name)
        finally:
            self.unsetCursor()
        if not found:
            QMessageBox.information(
                self, "ИНН заказчика",
                "DaData не нашёл однозначного совпадения. Введите ИНН вручную.",
            )
            return
        self.customer_inn.setText(found["inn"])
        if found.get("name") and not self.customer_name.text().strip():
            self.customer_name.setText(found["name"])
        self.found_customer = found
        QMessageBox.information(
            self, "ИНН заказчика", f"Найден ИНН {found['inn']}."
        )

    def _save_party_phone(self, key: str, widget: QLineEdit, label: str,
                          *, name_widget: Optional[QLineEdit] = None,
                          inn_widget: Optional[QLineEdit] = None) -> None:
        """
        Сохраняет телефон (и наименование/ИНН, если переданы) в карточку.

        В Т1 телефон обязателен у каждой стороны, а в справочнике его часто
        нет. Кнопка нужна, чтобы ввести номер здесь и не искать карточку.
        """
        from db.database import load_organization, update_organization

        phone = widget.text().strip()
        if not phone:
            QMessageBox.warning(self, "Телефон", f"Впишите номер телефона {label}.")
            return
        is_carrier = key == "carrier"
        party = (self.contract.carrier if is_carrier else self.contract.customer) or {}
        org_id = party.get("id")
        if not org_id:
            QMessageBox.warning(
                self, "Телефон",
                f"Карточка {label} не найдена в справочнике — сохранить некуда.",
            )
            return
        org = load_organization(int(org_id), is_carrier=is_carrier)
        if not org:
            QMessageBox.warning(
                self, "Телефон",
                f"Карточка {label} не найдена в справочнике — сохранить некуда.",
            )
            return
        org["phone"] = phone
        if name_widget is not None and name_widget.text().strip():
            org["full_name"] = name_widget.text().strip()
        if inn_widget is not None and inn_widget.text().strip():
            org["inn"] = inn_widget.text().strip()
        if update_organization(int(org_id), org, is_carrier=is_carrier):
            QMessageBox.information(
                self, "Телефон", f"Реквизиты {label} сохранены в справочник."
            )
        else:
            QMessageBox.warning(
                self, "Телефон", f"Не удалось сохранить реквизиты {label}."
            )

    def _on_save_phone(self) -> None:
        """
        Кнопка «💾»: сохраняет телефон в профиль организации сразу.

        Нужна, чтобы не ждать формирования файла: вписал номер — нажал —
        он уже в профиле и подставится в следующий раз.
        """
        phone = self.org_phone.text().strip()
        if not phone:
            QMessageBox.warning(
                self, "Телефон", "Впишите номер телефона организации."
            )
            return
        inn = str(self.profile.get("organization_inn") or "").strip()
        if not inn:
            QMessageBox.warning(
                self, "Телефон",
                "Сначала выберите организацию в списке «Наша организация».",
            )
            return
        self.profile = dict(self.profile, phone=phone)
        if not save_profile(self.profile):
            QMessageBox.warning(
                self, "Телефон", "Не удалось сохранить профиль организации."
            )
            return
        self.saved_profiles[inn] = dict(self.profile)
        logger.info("Телефон организации сохранён в профиль")
        QMessageBox.information(
            self, "Телефон",
            "Телефон сохранён в профиль организации — подставится в "
            "следующих файлах.",
        )

    def showEvent(self, event) -> None:
        """
        Первый показ окна: профиль организации и ИНН салона.

        Если своих организаций нет — сразу предлагаем добавить (иначе
        оператор видит пустой список). Отдельно: если у грузополучателя
        не заполнен ИНН, он подбирается в DaData — после показа окна,
        чтобы сеть не задерживала открытие.
        """
        super().showEvent(event)
        if not self._salon_lookup_started:
            self._salon_lookup_started = True
            QTimer.singleShot(0, self._auto_salon_inn)
        if self._profile_prompted or self.saved_profiles:
            return
        self._profile_prompted = True
        self._on_edit_profile()

    def _auto_salon_inn(self) -> None:
        """
        Тихо подставляет ИНН первого салона, если он не заполнен.

        Ошибка или неоднозначное совпадение — просто ничего не делаем:
        при открытии окна оператору не нужен диалог о том, чего нет.
        """
        rows = getattr(self, "unloading_rows", []) or []
        if not rows:
            return
        row = rows[0]
        if row["inn"].text().strip():
            return
        name = row["name"].text().strip()
        if not name:
            return
        from services.etrn.salon_lookup import find_salon

        city, street = self._point_geo(row)
        try:
            found = find_salon(name, city, street)
        except Exception as exc:  # noqa: BLE001 — окно не должно падать
            logger.warning("DaData при открытии: %s", type(exc).__name__)
            return
        if not found or row["inn"].text().strip():
            return
        row["inn"].setText(found["inn"])
        if found.get("kpp") and not row["kpp"].text().strip():
            row["kpp"].setText(found["kpp"])
        self._found_salon = found
        logger.info("ИНН салона подобран автоматически")

    def _cargo_vehicles(self) -> List[Dict[str, Any]]:
        """Машины с полями из таблицы: масса, габариты и объём правятся тут."""
        vehicles: List[Dict[str, Any]] = []
        for row, vehicle in enumerate(self.vehicles):
            copy = dict(vehicle)
            for field in ("mass", "length", "width", "height", "volume"):
                column = CARGO_FIELD_COLUMNS[field]
                item = self.cargo_table.item(row, column)
                if item is not None:
                    copy[field] = item.text().strip()
            combo = self.cargo_table.cellWidget(
                row, CARGO_FIELD_COLUMNS["unloading"],
            )
            if isinstance(combo, QComboBox):
                try:
                    copy["unloading_index"] = int(combo.currentData() or 0)
                except (TypeError, ValueError):
                    copy["unloading_index"] = 0
            loading_combo = self.cargo_table.cellWidget(
                row, CARGO_FIELD_COLUMNS["loading"],
            )
            if isinstance(loading_combo, QComboBox):
                try:
                    copy["loading_index"] = int(loading_combo.currentData() or 0)
                except (TypeError, ValueError):
                    copy["loading_index"] = 0
            vehicles.append(copy)
        return vehicles

    def collect_extra(self) -> Dict[str, Any]:
        """Дополнительные данные, которых нет в заявке."""
        extra: Dict[str, Any] = {
            "order_number": self.order_number.text().strip(),
            "order_date": self.order_date.text().strip(),
            "order_extra": self.order_extra.text().strip(),
            "signer_fio": self.signer_fio.text().strip(),
            "signer_position": self.signer_position.text().strip(),
            # Заказчик перевозки: в Т1 у него обязательны наименование, ИНН
            # и телефон. В заявке их может не быть — тогда берём из окна.
            "customer_name": self.customer_name.text().strip(),
            "customer_inn": self.customer_inn.text().strip(),
            # Телефоны сторон: в Т1 они обязательны, а в карточках их
            # часто нет — введённое в окне главнее карточки.
            "customer_phone": self.customer_phone.text().strip(),
            # Запись справочника (КПП, адрес, руководитель): сервис берёт
            # её реквизиты целиком, поля окна — только правку.
            "customer_record": self._customer_record,
            # Точки маршрута: в Т1 по одному месту погрузки и выгрузки.
            "loading_index": int(self.loading_combo.currentData() or 0),
            "unloading_index": 1,
            # Места выгрузки — все блоки окна: точки заявки, выгрузки машин
            # и добавленные вручную. Сервис делает по файлу на каждый.
            "unloading_points": self._unloading_points_payload(),
            "carrier_phone": self.carrier_phone.text().strip(),
            # Идентификаторы участников ЭДО для ИдФайл.
            "carrier_id": self.carrier_edo_id.text().strip(),
            "consignee_id": self.consignee_edo_id.text().strip(),
            "consignee_name": self.consignee_name.text().strip(),
            "consignee_inn": self.consignee_inn.text().strip(),
            "consignee_kpp": self.consignee_kpp.text().strip(),
            "consignee_phone": self.consignee_phone.text().strip(),
            "vehicle": {
                "type": self.vehicle_type.text().strip(),
                "capacity": self.vehicle_capacity.text().strip(),
                "volume": self.vehicle_volume.text().strip(),
                "owner_type": str(self.owner_type.currentData() or "1"),
                "lease": self._lease_payload("vehicle"),
            },
            "trailer": {
                "type": self.trailer_type.text().strip(),
                "capacity": self.trailer_capacity.text().strip(),
                "volume": self.trailer_volume.text().strip(),
                "owner_type": str(self.trailer_owner_type.currentData() or "1"),
                "lease": self._lease_payload("trailer"),
            },
            "loading_date": self.loading_date.text().strip(),
            "loading_time": self.loading_time.text().strip(),
            "loading_depart_time": self.loading_depart_time.text().strip(),
            "loading_timezone": self.loading_timezone.text().strip(),
        }
        terminal = {
            "name": self.terminal_name.text().strip(),
            "inn": self.terminal_inn.text().strip(),
            "kpp": self.terminal_kpp.text().strip(),
            "phone": self.terminal_phone.text().strip(),
        }
        if terminal["name"]:
            extra["terminal"] = terminal
        return extra

    def _unloading_points_payload(self) -> List[Dict[str, Any]]:
        """
        Места выгрузки для сервиса: точка + реквизиты из её блока.

        Порядок совпадает с блоками окна — по нему нумеруются накладные.
        """
        payload: List[Dict[str, Any]] = []
        for row in getattr(self, "unloading_rows", []) or []:
            point = dict(row.get("point") or {})
            values = self._row_values(row)
            point.update({
                "name": values["name"],
                "salon_name": values["name"],
                "salon_inn": values["inn"],
                "salon_kpp": values["kpp"],
                "salon_phone": values["phone"],
            })
            payload.append(point)
        return payload

    def collect_data(self, extra_override: Optional[Dict[str, Any]] = None
                     ) -> Dict[str, Any]:
        """
        Собирает словарь титула из формы и профиля.

        :param extra_override: поля, которые временно главнее формы —
            генерация по всем салонам подставляет реквизиты своего блока
        """
        role = ROLE_VALUES.get(self.role_combo.currentText(), "expeditor")
        # Телефон, введённый в окне, — часть профиля: он попадает в
        # СвГО/Контакт/Тлф сразу, а на диск сохраняется при генерации файла.
        phone = self.org_phone.text().strip()
        if phone:
            self.profile = dict(self.profile, phone=phone)
        extra = self.collect_extra()
        if extra_override:
            extra.update(extra_override)
        return build_title_data(
            self.contract,
            self._cargo_vehicles(),
            own_org=self.profile,
            role=role,
            number=(extra.get("document_number") or "").strip()
            or self.number_edit.text().strip(),
            address_of=self.address_of,
            extra=extra,
        )

    # ─────────────────────────────────────────────────────────
    # Проверка и генерация
    # ─────────────────────────────────────────────────────────

    def _on_open_model_specs(self) -> None:
        """
        Открывает справочник моделей и обновляет поля после закрытия.

        После сохранения значения должны подставиться в текущую форму,
        иначе оператор не увидит правку.
        """
        from ui.model_specs_dialog import ModelSpecsDialog

        dialog = ModelSpecsDialog(parent=self)
        dialog.exec_()
        if self.cargo_table.columnCount():
            self._refresh_cargo_from_specs()
        self._apply_known_tech()

    def _on_suggest_specs(self) -> None:
        """
        Кнопка «🤖 Подсказать»: заполняет пустые характеристики по моделям.

        Сначала справочник (проверенные данные), затем GigaChat — черновик.
        Ничего не применяется без подтверждения оператора: у языковой
        модели цифры могут быть неверными, а масса в накладной — не то
        место, где это допустимо.
        """
        from services.etrn.model_specs import KIND_CARGO
        from services.etrn.model_specs_llm import (
            CONFIDENCE_MIN,
            SpecsUnavailable,
            apply_result,
            ask_model_specs,
        )

        fields = ("mass", "length", "width", "height", "volume")
        plans = []
        # Кэш по модели: одна и та же модель в разных строках должна получить
        # ОДНИ цифры. Иначе GigaChat отвечает на каждую строку по-своему, и
        # в таблице появляются разные массы у одинаковых машин (баг 06.12.2026).
        by_model: Dict[str, Dict[str, Any]] = {}
        for row, vehicle in enumerate(self.vehicles):
            model = str(vehicle.get("brand_model") or "").strip()
            if not model:
                continue
            empty = [
                field for field in fields
                if not (self.cargo_table.item(row, CARGO_FIELD_COLUMNS[field]) or
                        QTableWidgetItem()).text().strip()
            ]
            if not empty:
                continue
            spec = by_model.get(model)
            if spec is None:
                spec = self._model_spec(KIND_CARGO, model)
                if spec:
                    by_model[model] = spec
            if spec:
                plans.append({"row": row, "model": model, "values": spec,
                              "source": "справочник", "confidence": 1.0})
                continue
            try:
                result = ask_model_specs(KIND_CARGO, model)
            except SpecsUnavailable as exc:
                logger.warning("GigaChat недоступен: %s", type(exc).__name__)
                QMessageBox.warning(
                    self, "Подсказка характеристик",
                    "GigaChat недоступен. Проверьте ключ в настройках или "
                    "впишите массу вручную.",
                )
                return
            if result:
                by_model[model] = result["values"]
                plans.append({"row": row, "model": model,
                              "values": result["values"], "source": "GigaChat",
                              "confidence": result.get("confidence", 0.0)})

        if not plans:
            QMessageBox.information(
                self, "Подсказка характеристик",
                "Нет моделей с пустыми характеристиками — либо ничего не "
                "нашлось в справочнике и у GigaChat.",
            )
            return

        lines = []
        for plan in plans:
            values = plan["values"]
            mass = values.get("mass_kg") or "—"
            size = " × ".join(
                str(values.get(key) or "—")
                for key in ("length_m", "width_m", "height_m")
            )
            note = ""
            if plan["source"] == "GigaChat" and plan["confidence"] < CONFIDENCE_MIN:
                note = f" (уверенность {plan['confidence']:.2f} — проверьте)"
            lines.append(
                f"{plan['model']}: {mass} кг, {size} м{note} "
                f"[{plan['source']}]"
            )
        answer = QMessageBox.question(
            self, "Подсказка характеристик",
            "Заполнить пустые поля?\n\n" + "\n".join(lines),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return

        for plan in plans:
            row = plan["row"]
            values = plan["values"]
            for field, spec_field in _SPEC_FIELDS.items():
                value = str(values.get(spec_field) or "").strip()
                item = self.cargo_table.item(row, CARGO_FIELD_COLUMNS[field])
                if value and item is not None and not item.text().strip():
                    item.setText(value)
                    if plan["source"] == "GigaChat":
                        self._mark_draft(item)
            mass = str(values.get("mass_kg") or "").strip()
            item = self.cargo_table.item(row, CARGO_FIELD_COLUMNS["mass"])
            if mass and item is not None and not item.text().strip():
                item.setText(mass)
                if plan["source"] == "GigaChat":
                    self._mark_draft(item)
            if plan["source"] == "GigaChat":
                apply_result(KIND_CARGO, plan["model"], {
                    "values": values, "confidence": plan["confidence"],
                })
        logger.info("Подсказка характеристик применена: %s", len(plans))
        QMessageBox.information(
            self, "Подсказка характеристик",
            f"Заполнено строк: {len(plans)}. Проверьте данные перед "
            "формированием файла.",
        )

    @staticmethod
    def _mark_draft(item: QTableWidgetItem) -> None:
        """
        Помечает значение, подставленное из GigaChat.

        Цвет и подсказка говорят оператору: это черновик нейросети, а не
        заводские данные. Проверять по ОТТС обязательно.
        """
        item.setBackground(QBrush(QColor(92, 78, 18)))
        item.setToolTip("Черновик GigaChat — проверьте по ОТТС")

    def _refresh_cargo_from_specs(self) -> None:
        """Подставляет в таблицу груза значения из справочника моделей."""
        for row, vehicle in enumerate(self.vehicles):
            spec = self._model_spec(KIND_CARGO, vehicle.get("brand_model"))
            if not spec:
                continue
            pairs = (
                (CARGO_FIELD_COLUMNS["mass"], spec.get("mass_kg")),
                (CARGO_FIELD_COLUMNS["length"], spec.get("length_m")),
                (CARGO_FIELD_COLUMNS["width"], spec.get("width_m")),
                (CARGO_FIELD_COLUMNS["height"], spec.get("height_m")),
                (CARGO_FIELD_COLUMNS["volume"], spec.get("volume_m3")),
            )
            for column, value in pairs:
                item = self.cargo_table.item(row, column)
                if item is not None and not item.text().strip() and value:
                    item.setText(str(value))

    def _on_check(self) -> None:
        data = self.collect_data()
        problems = validate(data)
        if problems:
            QMessageBox.warning(
                self, "Проверка данных",
                "Файл пока не соберётся:\n\n" + "\n".join(problems),
            )
            return
        QMessageBox.information(
            self, "Проверка данных",
            "Все обязательные реквизиты заполнены. Можно формировать XML.",
        )

    def _on_generate(self) -> None:
        """
        Кнопка «Сформировать XML»: один файл.

        Если в окне несколько салонов, одного файла недостаточно: в Т1
        грузополучатель один. Спрашиваем, иначе оператор получает одну
        накладную вместо трёх (жалоба 07.12.2026).
        """
        # ИдФайл: если идентификаторы не контурные, файл отклонят. Спрашиваем
        # один раз и явно, а не молча пишем заглушку (дефект 11.12.2026).
        if not self._confirm_participants():
            return

        rows = getattr(self, "unloading_rows", []) or []
        if len(rows) > 1:
            box = QMessageBox(self)
            box.setWindowTitle("Несколько салонов")
            box.setIcon(QMessageBox.Question)
            box.setText(
                f"В накладной {len(rows)} мест выгрузки.\n\n"
                "В одной ЭТрН грузополучатель один, поэтому обычно нужен "
                "файл на каждый салон."
            )
            all_button = box.addButton("Сформировать по всем", QMessageBox.ActionRole)
            one_button = box.addButton("Только первый", QMessageBox.ActionRole)
            box.addButton(QMessageBox.Cancel)
            box.exec_()
            if box.clickedButton() is all_button:
                self._on_generate_all()
                return
            if box.clickedButton() is not one_button:
                return
        self._generate_one()

    def _confirm_participants(self) -> bool:
        """
        Проверяет идентификаторы участников ЭДО в ``ИдФайл``.

        Если хоть один не контурный (заглушка ``2BE…`` или пусто), Контур
        ответит «Доступ запрещён». Спрашиваем оператора: сформировать всё
        равно или сначала исправить идентификаторы.
        """
        try:
            data = self.collect_data()
        except Exception as exc:  # noqa: BLE001 — проверка не важнее сборки
            logger.warning("Участники ЭДО: данные не собраны (%s)",
                           type(exc).__name__)
            return True
        problems = participant_problems(
            (data.get("sender") or {}).get("id"),
            (data.get("carrier") or {}).get("id"),
            (data.get("consignee") or {}).get("id"),
        )
        if not problems:
            return True
        answer = QMessageBox.question(
            self, "Идентификаторы участников ЭДО",
            "Файл может быть отклонён Контуром:\n\n"
            + "\n".join(f"• {problem}" for problem in problems)
            + "\n\nПродолжить формирование?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes,
        )
        if answer == QMessageBox.Yes:
            return True
        QMessageBox.information(
            self, "Идентификаторы участников ЭДО",
            "Введите точные идентификаторы участников ЭДО "
            "(2BM-ИНН-КПП-… / 2BE…) и повторите.",
        )
        return False

    def _generate_one(self, show_ready: bool = True,
                      extra: Optional[Dict[str, Any]] = None) -> Optional[str]:
        """
        Собирает и записывает один XML.

        :param show_ready: показывать ли окно «Файл готов»
        :param extra: реквизиты конкретного салона (при генерации по всем)
        :return: путь файла или None, если данные неполные / запись не удалась
        """
        data = self.collect_data(extra)
        # Введённые идентификаторы участников ЭДО запоминаем по ИНН,
        # чтобы не вводить заново в следующем рейсе.
        for party in (data.get("carrier"), data.get("consignee")):
            party = party or {}
            if str(party.get("inn") or "").strip() and str(party.get("id") or "").strip():
                save_participant_id(party["inn"], party["id"])
        problems = validate(data)
        if problems:
            QMessageBox.warning(
                self, "Данные неполные",
                "Файл не сформирован:\n\n" + "\n".join(problems)
                + "\n\n" + self._problems_hint(problems),
            )
            return None

        # ИдФайл собираем здесь же: имя файла на диске обязано с ним
        # совпадать (правило Schematron внутри схемы).
        try:
            id_file = make_id_file(
                sender_id=(data.get("sender") or {}).get("id", ""),
                carrier_id=(data.get("carrier") or {}).get("id", ""),
                consignee_id=(data.get("consignee") or {}).get("id", ""),
            )
        except EtrnDataError as exc:
            QMessageBox.warning(
                self, "Идентификаторы участников ЭДО",
                "Файл не сформирован: " + str(exc),
            )
            return None
        try:
            payload = build_xml(data, id_file=id_file)
        except EtrnDataError as exc:
            QMessageBox.warning(self, "Данные неполные", str(exc))
            return None

        errors = validate_bytes(payload)
        if errors:
            QMessageBox.warning(
                self, "Ошибка формата",
                "Файл не прошёл проверку по схеме:\n\n" + "\n".join(errors[:10]),
            )
            return None

        if self.folder:
            # Окно открыли сразу после договора — файл должен лежать рядом
            # с ним, в той же папке рейса.
            path = os.path.join(self.folder, file_name_for(id_file))
        else:
            path = contract_output_path(
                self.output_dir, file_name_for(id_file), self.contract
            )

        write_path = long_path(path)
        if os.path.exists(write_path) and show_ready:
            reply = QMessageBox.question(
                self, "Файл уже есть",
                f"Файл с таким именем уже существует:\n{os.path.basename(path)}\n\n"
                "Заменить его?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return None

        try:
            with open(write_path, "wb") as handle:
                handle.write(payload)
        except OSError as exc:
            QMessageBox.warning(
                self, "Не удалось сохранить",
                f"Файл не записан: {type(exc).__name__}.\n"
                "Проверьте, не открыт ли он в другой программе.",
            )
            return None

        self.last_path = path
        # Файл импорта — рядом с XML: он источник данных накладной (ETRN-61).
        copy_imports_for_document(path)
        # Один рейс — один файл: прежние XML-накладные этого рейса убираем
        # ПОСЛЕ записи всех нужных файлов (см. `_on_generate_all`).
        if show_ready:
            self._remove_previous_files(path)
        # Габариты и массу запоминаем по VIN: в следующем рейсе та же машина
        # подставится уже заполненной. Ошибка памяти файл не отменяет.
        try:
            save_vehicle_sizes(self._cargo_vehicles())
        except Exception as exc:  # noqa: BLE001
            logger.warning("Габариты машин не запомнены: %s", type(exc).__name__)
        # Параметры тягача/прицепа — по госномеру: в следующий раз подставятся.
        self._save_known_tech()
        # Телефон своей организации запоминаем в профиль: в следующий раз
        # поле уже заполнено, а проверка не ругается на СвГО/Контакт/Тлф.
        if self.profile.get("phone"):
            try:
                save_profile(self.profile)
                inn = str(self.profile.get("organization_inn") or "").strip()
                if inn:
                    self.saved_profiles[inn] = dict(self.profile)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Профиль не сохранён: %s", type(exc).__name__)
        logger.info("Сформирован XML ЭТрН (%s байт)", len(payload))
        if show_ready:
            self._show_file_ready(path)
        return path

    def _check_cargo_distribution(self) -> bool:
        """
        Проверяет, что у каждой машины указана выгрузка.

        Иначе машина попадает во все накладные сразу — их сумма больше
        числа машин (дефект 07.12.2026: 12 машин в первой накладной).
        """
        multiple_unloadings = len(self.unloading_rows) > 1
        multiple_loadings = len(self.contract.loadings or []) > 1
        no_unloading = []
        no_loading = []
        for number, vehicle in enumerate(self._cargo_vehicles(), start=1):
            vin = str(vehicle.get("vin") or "").strip() or f"строка {number}"
            if multiple_unloadings and not vehicle.get("unloading_index"):
                no_unloading.append(vin)
            if multiple_loadings and not vehicle.get("loading_index"):
                no_loading.append(vin)
        if not no_unloading and not no_loading:
            return True
        parts = ["В таблице «Груз» есть колонки «Погрузка» и «Выгрузка» — "
                 "выберите их для каждой машины."]
        if no_unloading:
            preview = ", ".join(no_unloading[:5])
            more = f" и ещё {len(no_unloading) - 5}" if len(no_unloading) > 5 else ""
            parts.append(
                f"Не указано место выгрузки у {len(no_unloading)} машин: "
                f"{preview}{more}."
            )
        if no_loading:
            preview = ", ".join(no_loading[:5])
            more = f" и ещё {len(no_loading) - 5}" if len(no_loading) > 5 else ""
            parts.append(
                f"Не указано место погрузки у {len(no_loading)} машин: "
                f"{preview}{more}."
            )
        parts.append("Иначе машина попадёт во все накладные сразу.")
        QMessageBox.warning(self, "Не распределён груз", "\n\n".join(parts))
        return False

    @staticmethod
    def next_document_number(number: str, offset: int) -> str:
        """
        Номер накладной для N-го салона.

        Если номер оканчивается на «-42» (обычная практика нумерации
        заявок), номер растёт: 07122026-42, 07122026-43, … Иначе к номеру
        добавляется «/2», «/3» — чтобы файлы не путались.
        """
        text = str(number or "").strip()
        if not text:
            return ""
        if offset <= 0:
            return text
        match = re.search(r"^(.*?)(\d+)$", text)
        if match:
            prefix, digits = match.group(1), match.group(2)
            return f"{prefix}{int(digits) + offset:0{len(digits)}d}"
        return f"{text}/{offset + 1}"

    def _cargo_pairs(self) -> List[tuple]:
        """
        Уникальные пары (погрузка, выгрузка) по машинам.

        Одна накладная Т1 = одно место погрузки + один грузополучатель.
        Если складов 2–5 и салонов несколько, файлов столько, сколько пар.
        """
        pairs: List[tuple] = []
        for vehicle in self._cargo_vehicles():
            key = (
                int(vehicle.get("loading_index") or 0),
                int(vehicle.get("unloading_index") or 0),
            )
            if key not in pairs:
                pairs.append(key)
        pairs.sort()
        return pairs

    def _on_generate_all(self) -> None:
        """
        Формирует файл на КАЖДУЮ пару «погрузка + выгрузка».

        В Т1 по одному месту погрузки и выгрузки, поэтому перевозка
        с двух складов в четыре салона — это столько накладных, сколько
        пар; каждая берёт машины своей пары и реквизиты своего салона.
        """
        rows = getattr(self, "unloading_rows", []) or []
        if len(rows) < 2 and len(self.contract.loadings or []) < 2:
            QMessageBox.information(
                self, "По всем",
                "Одно место погрузки и один грузополучатель — достаточно "
                "«Сформировать XML».",
            )
            return
        if not self._confirm_participants():
            return
        if not self._check_cargo_distribution():
            return

        pairs = self._cargo_pairs()
        if not pairs:
            QMessageBox.warning(
                self, "По всем", "Нет ни одной машины с указанными местами.",
            )
            return

        self.setCursor(Qt.WaitCursor)
        created: List[str] = []
        base_number = self.number_edit.text().strip()
        try:
            for number, (loading_number, unloading_number) in enumerate(pairs, 1):
                row = rows[unloading_number - 1] if 0 < unloading_number <= len(rows) else None
                values = self._row_values(row) if row else {
                    "name": self.consignee_name.text().strip(),
                    "inn": self.consignee_inn.text().strip(),
                    "kpp": self.consignee_kpp.text().strip(),
                    "phone": self.consignee_phone.text().strip(),
                }
                override = {
                    "loading_index": loading_number,
                    "unloading_index": unloading_number,
                    # У каждой накладной свой номер.
                    "document_number": self.next_document_number(
                        base_number, number - 1,
                    ),
                    "consignee_name": values["name"],
                    "consignee_inn": values["inn"],
                    "consignee_kpp": values["kpp"],
                    "consignee_phone": values["phone"],
                    # У каждого салона свой оператор ЭДО и свой идентификатор.
                    "consignee_id": str(values.get("edo_id") or ""),
                }
                path = self._generate_one(show_ready=False, extra=override)
                if path:
                    created.append(path)
        finally:
            self.unsetCursor()

        if not created:
            QMessageBox.warning(
                self, "По всем",
                "Не удалось сформировать ни одного файла: проверьте данные.",
            )
            return
        # Прежние копии этого рейса удаляем, оставляя все новые файлы.
        self._remove_previous_files(created[0], keep=created)
        self.number_edit.setText(
            self.next_document_number(base_number, len(pairs))
        )
        self._show_files_created(created)

    def _show_files_created(self, paths: List[str]) -> None:
        """Итоговое окно для нескольких файлов: список и «Открыть папку»."""
        folder = os.path.dirname(paths[0])
        box = QMessageBox(self)
        box.setWindowTitle("Файлы готовы")
        box.setIcon(QMessageBox.Information)
        box.setText(
            f"Сформировано файлов: {len(paths)}\n\n"
            + "\n".join(os.path.basename(path) for path in paths)
            + f"\n\nПапка: {folder}\n\n"
            "Загрузите каждый в кабинет Контур.ЭТрН вручную."
        )
        open_button = box.addButton("Открыть папку", QMessageBox.ActionRole)
        box.addButton(QMessageBox.Ok)
        box.exec_()
        if box.clickedButton() is open_button:
            self._open_folder(folder)

    @staticmethod
    def _problems_hint(problems: List[str]) -> str:
        """
        Подсказка, где исправить: оператор не обязан помнить структуру окна.

        Сообщение «заказчик перевозки: не заполнен телефон» само по себе не
        говорит, что поле — в блоке «Стороны» (жалоба 07.12.2026).
        """
        text = " ".join(problems)
        hints = []
        if any(word in text for word in (
            "заказчик", "перевозчик", "грузополучатель", "телефон", "ИНН"
        )):
            hints.append("реквизиты сторон — блок «Стороны»")
        if any(word in text for word in ("масса", "габарит", "груз")):
            hints.append("груз — таблица «Груз» (масса, длина, ширина, высота)")
        if "погрузка" in text:
            hints.append("погрузка — блок «Погрузка»")
        if any(word in text for word in ("транспорт", "прицеп", "номер")):
            hints.append("транспорт — блок «Водитель и транспорт»")
        if any(word in text for word in ("документ", "заявка")):
            hints.append("номер и дата — блок «Документ»")
        if not hints:
            return ""
        return "Где исправить:\n" + "\n".join(f"• {hint}" for hint in hints)

    def _remove_previous_files(self, keep_path: str,
                               keep: Optional[List[str]] = None) -> None:
        """
        Удаляет прежние XML-накладные этого рейса, кроме новых файлов.

        Имя файла — ``ON_TRNACLGROT_…_<GUID>.xml``, GUID генерируется заново,
        поэтому после нескольких формирований в папке оказывались три-четыре
        файла и было непонятно, какой грузить в Контур. Теперь остаются один
        актуальный (или все файлы «по всем выгрузкам»).
        """
        folder = os.path.dirname(keep_path)
        if not folder or not os.path.isdir(folder):
            return
        keep_paths = {
            os.path.abspath(path) for path in (keep or [])
        } or {os.path.abspath(keep_path)}
        try:
            names = os.listdir(folder)
        except OSError as exc:
            logger.warning("Папка рейса не прочитана: %s", type(exc).__name__)
            return
        for name in names:
            if not name.upper().startswith("ON_TRNACLGROT"):
                continue
            if not name.lower().endswith(".xml"):
                continue
            candidate = os.path.abspath(os.path.join(folder, name))
            if candidate in keep_paths:
                continue
            try:
                os.remove(long_path(candidate))
                logger.info("Прежний XML ЭТрН этого рейса удалён")
            except OSError as exc:
                logger.warning("Старый XML не удалён: %s", type(exc).__name__)

    def _show_file_ready(self, path: str) -> None:
        """
        Окно «Файл готов» с кнопкой «Открыть папку».

        Файл лежит в папке рейса — той же, куда сохраняются договоры
        (``contract_output_path``). Кнопка открывает её в проводнике: искать
        путь руками в длинном сообщении неудобно.
        """
        folder = os.path.dirname(path)
        rows = getattr(self, "unloading_rows", []) or []
        summary = self._file_summary()
        box = QMessageBox(self)
        box.setWindowTitle("Файл готов")
        box.setIcon(QMessageBox.Information)
        box.setText(
            f"Файл сформирован:\n{os.path.basename(path)}\n\n"
            f"{summary}\n\n"
            f"Папка: {folder}\n\n"
            "Загрузите его в кабинет Контур.ЭТрН вручную."
        )
        if len(rows) > 1:
            box.setInformativeText(
                f"Внимание: в окне {len(rows)} мест выгрузки, "
                "а этот файл — только по одному грузополучателю."
            )
        open_button = box.addButton("Открыть папку", QMessageBox.ActionRole)
        box.addButton(QMessageBox.Ok)
        box.exec_()
        if box.clickedButton() is open_button:
            self._open_folder(folder)

    def _file_summary(self) -> str:
        """Что попало в файл: грузополучатель, машин, масса."""
        count = 0
        total_mass = 0.0
        for number in range(self.cargo_table.rowCount()):
            item = self.cargo_table.item(number, CARGO_FIELD_COLUMNS["mass"])
            if item is None or not item.text().strip():
                continue
            count += 1
            try:
                total_mass += float(item.text().replace(",", ".").strip())
            except ValueError:
                pass
        salon = self.consignee_name.text().strip() or "—"
        line = f"Грузополучатель: {salon}\nМашин: {count}"
        if total_mass:
            line += f", масса: {total_mass:.0f} кг"
        return line

    def _open_folder(self, folder: str) -> None:
        """Открывает папку в проводнике (Windows) или через QDesktopServices."""
        from PyQt5.QtCore import QUrl
        from PyQt5.QtGui import QDesktopServices

        if not folder or not os.path.isdir(folder):
            QMessageBox.warning(
                self, "Открыть папку", "Папка не найдена — возможно, её удалили."
            )
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(folder)):
            QMessageBox.information(
                self, "Открыть папку", f"Папка: {folder}"
            )

    # ─────────────────────────────────────────────────────────
    # Совместимость с тестами
    # ─────────────────────────────────────────────────────────

    def get_data(self) -> Dict[str, Any]:
        """Синоним ``collect_data`` для тестов и внешних вызовов."""
        return self.collect_data()


__all__ = [
    "CARGO_COLUMNS",
    "EtrnDialog",
    "OrganizationProfileDialog",
    "ROLE_VALUES",
]
