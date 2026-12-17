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

Публичный фасад
---------------
Модуль — точка входа для окна ЭТрН: здесь живёт ``EtrnDialog``, отсюда же
реэкспортируются диалоги, константы и вспомогательные функции (``__all__``).
Логика без Qt — в ``ui/etrn/presenter.py``, сервисы — в ``services/etrn/``;
старые импорты и адреса подмены в тестах сохраняются.
"""

from __future__ import annotations

import logging
import os
from functools import partial
from typing import Any, Callable, Dict, List, Optional

from PyQt5.QtWidgets import (
    QApplication, QComboBox, QDialog, QFileDialog, QFormLayout, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea,
    QTableWidgetItem, QVBoxLayout, QWidget,
)
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QBrush, QColor

from core import data_paths
from db.crud.terminals import get_terminals, save_terminal
from db.crud.vehicle_sizes import get_vehicle_sizes, save_vehicle_sizes
from db.crud.vehicle_tech import get_vehicle_tech, save_vehicle_tech
from services.etrn.model_specs import KIND_CARGO, get_spec, save_spec
from core.data.contract_data import ContractData
from ui.etrn import presenter
from ui.etrn.incoming_dialog import IncomingTitleDialog
from ui.etrn.profile_dialog import OrganizationProfileDialog
from ui.etrn.constants import (
    ADD_ORGANIZATION,
    CARGO_COLUMNS,
    CARGO_FIELD_COLUMNS,
    OWNERSHIP_WITH_DOC,
    ROLE_VALUES,
    _SPEC_FIELDS,
)
from ui.etrn.cargo_block import build_cargo_block, build_vehicle_block
from ui.etrn.formatting import _clean_point_address, _short_city
from ui.etrn.parties_block import add_unloading_row, build_parties_block
from ui.etrn.route_block import build_loading_block
from services.etrn.generation import (
    TitleBuildError,
    TitleExistsError,
    TitleIdentifierError,
    TitleSchemaError,
    TitleValidationError,
    TitleWriteError,
    long_path,
    prepare_title,
    remove_previous_titles,
    title_path,
    write_title,
)
from services.etrn.incoming import (
    IncomingFileError,
    incoming_vehicles,
    load_incoming_file,
    remember_incoming,
    split_incoming_datetime,
)
from services.etrn.profile import (
    all_profiles,
    load_profile,
    organizations,
    save_profile,
)
from ui import theme

logger = logging.getLogger("ui.etrn_dialog")


def _services() -> presenter.Services:
    """Собрать сервисы для презентера в момент вызова.

    Имена, которые тесты подменяют на уровне ui.etrn_dialog (load_profile,
    save_profile, get_spec, get_terminals, ...), читаются из глобальных имён
    модуля; функции db — через модули, чтобы работали и подмены db.crud.*.
    """
    from db import database
    from db.crud import addresses as addresses_crud
    from db.crud import default_parties as default_parties_crud
    from db.crud import organizations as organizations_crud

    return presenter.Services(
        all_profiles=all_profiles,
        load_profile=load_profile,
        save_profile=save_profile,
        organizations=organizations,
        get_terminals=get_terminals,
        save_terminal=save_terminal,
        get_vehicle_sizes=get_vehicle_sizes,
        save_vehicle_sizes=save_vehicle_sizes,
        get_vehicle_tech=get_vehicle_tech,
        save_vehicle_tech=save_vehicle_tech,
        get_spec=get_spec,
        save_spec=save_spec,
        get_address=addresses_crud.get_address,
        get_addresses=addresses_crud.get_addresses,
        set_address_salon=addresses_crud.set_address_salon,
        get_all_organizations=organizations_crud.get_all_organizations,
        default_customer_inn=default_parties_crud.default_customer_inn,
        load_organization=database.load_organization,
        update_organization=database.update_organization,
    )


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
        """Делегат ``ui.etrn.presenter.ensure_builtin_specs`` (S1.5)."""
        presenter.ensure_builtin_specs()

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
            loaded = load_incoming_file(path)
        except IncomingFileError as exc:
            QMessageBox.warning(self, "Входящая ЭТрН", str(exc))
            return
        # Замечания (формат ИдФайл, имя файла, повтор) собраны сервисом.
        dialog = IncomingTitleDialog(
            self, loaded.title,
            self._incoming_applier(
                loaded.title, loaded.path, loaded.checksum,
            ),
            notes=list(loaded.notes),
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
        remember_incoming(title, path, checksum)

    @staticmethod
    def _split_datetime(value: Any) -> Dict[str, str]:
        """
        Разбирает дату-время файла: «02.11.2026T12:00:00+03:00».

        Делегат ``services.etrn.incoming.split_incoming_datetime`` (оставлен
        для совместимости тестов и внешних вызовов).
        """
        return split_incoming_datetime(value)

    @staticmethod
    def _incoming_vehicles(title: Dict[str, Any]) -> List[Dict[str, str]]:
        """
        Позиции груза → перевозимые машины.

        Делегат ``services.etrn.incoming.incoming_vehicles`` (оставлен для
        совместимости тестов и внешних вызовов).
        """
        return incoming_vehicles(title)

    def _apply_incoming(self, title: Dict[str, Any]) -> None:
        """Переносит данные накладной контрагента в форму (S1.5: презентер)."""
        presenter.apply_incoming(self, title)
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
        """Делегат ``ui.etrn.presenter.update_organization_hint`` (S1.5)."""
        presenter.update_organization_hint(self)

    def _apply_selected_customer(self) -> None:
        """Переносит выбранного заказчика в поля (после их создания)."""
        presenter.apply_customer_record(self, self.customer_combo.currentIndex())

    def _fill_organization_combo(self) -> None:
        """Заполняет список нашими организациями (делегат презентера, S1.5)."""
        presenter.fill_organization_combo(self)

    def _build_parties_block(self) -> None:
        """Делегат ``ui.etrn.parties_block.build_parties_block`` (S1.4)."""
        build_parties_block(self)

    def _add_unloading_row(self, point: Dict[str, Any],
                           number: int) -> Dict[str, Any]:
        """Делегат ``ui.etrn.parties_block.add_unloading_row`` (S1.4)."""
        return add_unloading_row(self, point, number)

    # ─────────────────────────────────────────────────────────
    # Грузополучатель: ИНН из DaData, телефон — вручную
    # ─────────────────────────────────────────────────────────


    # ─────────────────────────────────────────────────────────
    # Точки маршрута: выбор места погрузки и выгрузки
    # ─────────────────────────────────────────────────────────

    @staticmethod
    def _fill_points_combo(combo: QComboBox, points: List[Dict[str, Any]],
                           prefix: str) -> None:
        """Делегат ``ui.etrn.presenter.fill_points_combo`` (S1.5)."""
        presenter.fill_points_combo(combo, points, prefix)


    def _all_unloadings(self) -> List[Dict[str, Any]]:
        """Все места выгрузки (делегат ``presenter.all_unloadings``)."""
        return presenter.all_unloadings(self, _services())


    def _loading_point(self) -> Dict[str, Any]:
        """Точка погрузки, выбранная в списке (делегат, S1.5)."""
        return presenter.loading_point(self)

    def _unloading_point(self) -> Dict[str, Any]:
        """Точка первого места выгрузки (делегат, S1.5)."""
        return presenter.unloading_point(self, _services())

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
        return presenter.row_by_button(self, button)


    def _on_loading_point_changed(self, _index: int) -> None:
        """Смена места погрузки: адрес, дата и часовой пояс — из точки."""
        update = presenter.loading_point_update(self, _services())
        self.loading_address_label.setText(update["address"])
        if update["date"]:
            self.loading_date.setText(update["date"])
        if update["timezone"]:
            self.loading_timezone.setText(update["timezone"])

    def _on_unloading_point_changed(self, _index: int) -> None:
        """Смена места выгрузки: грузополучатель из записи справочника."""
        update = presenter.unloading_point_update(self, _services())
        self.consignee_name.setText(update["name"])
        self.consignee_inn.setText(update["inn"])
        self.consignee_kpp.setText(update["kpp"])
        self.consignee_phone.setText(update["phone"])

    def _point_geo(self, row: Dict[str, Any]) -> tuple:
        """Город и улица места выгрузки (делегат ``presenter.point_geo``)."""
        return presenter.point_geo(self, _services(), row)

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
        level, message = presenter.save_salon(self, _services())
        if level == "warning":
            QMessageBox.warning(self, "Салон", message)
        else:
            QMessageBox.information(self, "Салон", message)

    def _fill_customer_combo(self, customer: Dict[str, Any]) -> None:
        """Заполняет список заказчиков из справочника (делегат, S1.5)."""
        presenter.fill_customer_combo(self, _services(), customer)


    def _on_customer_record_changed(self, index: int) -> None:
        """Выбор заказчика в списке: реквизиты переносятся в поля."""
        self._apply_customer_record(index)

    def _apply_customer_record(self, index: int) -> None:
        """Заполняет поля заказчика выбранной записью справочника."""
        presenter.apply_customer_record(self, index)

    def _build_vehicle_block(self) -> None:
        """Делегат ``ui.etrn.cargo_block.build_vehicle_block`` (S1.4)."""
        build_vehicle_block(self)

    # ─────────────────────────────────────────────────────────
    # Память параметров тягача и прицепа по госномеру
    # ─────────────────────────────────────────────────────────




    def _apply_known_tech(self) -> None:
        """Подставляет запомненные грузоподъёмность и вместимость ТС."""
        presenter.apply_known_tech(self, _services())


    def _on_save_truck_models(self) -> None:
        """Кнопка «💾» в блоке транспорта: модель ТС → грузоподъёмность/вместимость."""
        saved = presenter.save_truck_models(self, _services())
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
        presenter.save_known_tech(self, _services())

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
        return presenter.lease_payload(self, prefix)

    # ─────────────────────────────────────────────────────────
    # Склад погрузки (справочник терминалов)
    # ─────────────────────────────────────────────────────────

    def _load_terminals(self) -> None:
        """Заполняет список складов из справочника (делегат, S1.5)."""
        presenter.load_terminals(self, _services())

    def _on_terminal_selected(self, _index: int = 0) -> None:
        """Выбор склада подставляет его реквизиты в поля."""
        presenter.select_terminal(self)

    def _on_save_terminal(self) -> None:
        """Сохраняет введённый склад в справочник, чтобы не вводить снова."""
        level, message = presenter.save_terminal(self, _services())
        if level == "warning":
            QMessageBox.warning(self, "Склад погрузки", message)
        else:
            QMessageBox.information(self, "Склад погрузки", message)

    def _build_cargo_block(self) -> None:
        """Делегат ``ui.etrn.cargo_block.build_cargo_block`` (S1.4)."""
        build_cargo_block(self)

    def _fill_cargo_table(self) -> None:
        """
        Заполняет таблицу груза по ``self.vehicles``.

        Значения (память по VIN, справочник моделей) считает презентер;
        окно создаёт ячейки и комбо. Отдельным методом, потому что таблицу
        перерисовывают не только при создании окна: импорт входящей ЭТрН
        заменяет список машин.
        """
        rows = presenter.cargo_table_rows(self, _services())
        for row, values in enumerate(rows):
            for field_name, column in CARGO_FIELD_COLUMNS.items():
                if field_name in ("loading", "unloading"):
                    continue
                self.cargo_table.setItem(
                    row, column, QTableWidgetItem(values.get(field_name, "")),
                )
            vehicle = self.vehicles[row]
            self._set_cargo_loading_combo(row, vehicle)
            self._set_cargo_unloading_combo(row, vehicle)
        self._fit_cargo_table()
        self._update_watchers_label()

    def _update_watchers_label(self) -> None:
        """Показывает, что в файл добавятся наблюдатели Jetour/Votour."""
        if not hasattr(self, "watchers_label"):
            return
        self.watchers_label.setText(presenter.watchers_text(self.vehicles))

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

        Пункты и выбранный индекс считает презентер; окно создаёт комбо.
        """
        spec = presenter.loading_combo_spec(self, vehicle)
        combo = QComboBox()
        for label, value in spec.items:
            combo.addItem(label, value)
        combo.setCurrentIndex(spec.selected_index)
        combo.currentIndexChanged.connect(self._on_cargo_loading_changed)
        # Полный адрес — в подсказке: в ячейке он обрезан по ширине.
        combo.setToolTip(spec.tooltip)
        self.cargo_table.setCellWidget(row, CARGO_FIELD_COLUMNS["loading"], combo)

    def _on_cargo_loading_changed(self, _index: int) -> None:
        """Выбор места погрузки в таблице груза: запоминаем в машине."""
        presenter.cargo_combo_changed(self, "loading", self.sender())

    def _refresh_cargo_loading_combos(self) -> None:
        """Перестраивает списки «Погрузка» в таблице груза."""
        presenter.refresh_cargo_loading_combos(self)

    def _set_cargo_unloading_combo(self, row: int, vehicle: Dict[str, Any]) -> None:
        """
        Выбор места выгрузки для машины (колонка «Выгрузка»).

        Список — все места выгрузки окна: точки заявки, выгрузки машин и
        добавленные вручную. Значение хранится в самой машине
        (`unloading_index`, 1 — первый салон).
        """
        spec = presenter.unloading_combo_spec(self, _services(), vehicle)
        combo = QComboBox()
        for label, value in spec.items:
            combo.addItem(label, value)
        combo.setCurrentIndex(spec.selected_index)
        combo.currentIndexChanged.connect(self._on_cargo_unloading_changed)
        combo.setToolTip(spec.tooltip)
        self.cargo_table.setCellWidget(
            row, CARGO_FIELD_COLUMNS["unloading"], combo,
        )

    def _refresh_cargo_unloading_combos(self) -> None:
        """Обновляет списки «Выгрузка» в таблице груза (делегат, S1.5)."""
        presenter.refresh_cargo_unloading_combos(self)

    def _on_cargo_unloading_changed(self, _index: int) -> None:
        """Выбор салона в таблице груза: запоминаем в машине."""
        presenter.cargo_combo_changed(self, "unloading", self.sender())


    def _on_save_cargo_models(self) -> None:
        """
        Кнопка «💾» под таблицей груза: запоминает модель → масса/габариты.

        Сохраняются только строки, где введено хотя бы одно значение: пустые
        модели в справочник не попадают.
        """
        saved = presenter.save_cargo_models(self, _services())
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
        """Делегат ``ui.etrn.route_block.build_loading_block`` (S1.4)."""
        build_loading_block(self)

    # ─────────────────────────────────────────────────────────
    # Заполнение и сбор данных
    # ─────────────────────────────────────────────────────────


    def _point_record(self, point: Dict[str, Any], point_type: str = "unloading"
                      ) -> Dict[str, Any]:
        """Запись справочника для точки маршрута (делегат, S1.5)."""
        return presenter.point_record(self, _services(), point, point_type)


    def _organization_summary(self) -> str:
        return presenter.organization_summary(self.profile)

    def _fill_from_data(self) -> None:
        """Дополняет поля значениями из заявки (после построения)."""
        presenter.fill_from_data(self)

    def _select_saved_organization(self) -> None:
        """Выбирает в списке ту организацию, что сохранена в профиле."""
        presenter.select_saved_organization(self)

    def _on_organization_selected(self, _index: int = 0) -> None:
        """Выбор нашей организации из сохранённых профилей (делегат, S1.5)."""
        presenter.select_organization(self)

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
            presenter.apply_edited_profile(
                self, dialog.get_profile(), _services(),
            )

    def _on_save_carrier_phone(self) -> None:
        """Кнопка «💾» у перевозчика: телефон в карточку организации."""
        level, message = presenter.save_party_phone(self, _services(), "carrier")
        if level == "warning":
            QMessageBox.warning(self, "Телефон", message)
        else:
            QMessageBox.information(self, "Телефон", message)

    def _on_save_customer_phone(self) -> None:
        """Кнопка «💾» у заказчика: телефон (и ИНН, если ввели) в карточку."""
        level, message = presenter.save_party_phone(self, _services(), "customer")
        if level == "warning":
            QMessageBox.warning(self, "Телефон", message)
        else:
            QMessageBox.information(self, "Телефон", message)

    def _on_find_customer_inn(self) -> None:
        """
        Кнопка «🔎»: ищет ИНН заказчика в DaData по наименованию.

        Заказчик перевозки в Т1 обязателен с ИНН, а в заявке его может не
        быть вовсе — искать вручную по названию долго.
        """
        self.setCursor(Qt.WaitCursor)
        try:
            level, message = presenter.find_customer_inn(self)
        finally:
            self.unsetCursor()
        if level == "warning":
            QMessageBox.warning(self, "ИНН заказчика", message)
        else:
            QMessageBox.information(self, "ИНН заказчика", message)


    def _on_save_phone(self) -> None:
        """
        Кнопка «💾»: сохраняет телефон в профиль организации сразу.

        Нужна, чтобы не ждать формирования файла: вписал номер — нажал —
        он уже в профиле и подставится в следующий раз.
        """
        error = presenter.save_profile_phone(self, _services())
        if error:
            QMessageBox.warning(self, "Телефон", error)
            return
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
        presenter.suggest_default_salon_inn(self, _services())

    def _cargo_vehicles(self) -> List[Dict[str, Any]]:
        """Машины с полями из таблицы (делегат ``presenter.cargo_vehicles``)."""
        return presenter.cargo_vehicles(self)

    def collect_extra(self) -> Dict[str, Any]:
        """Дополнительные данные, которых нет в заявке."""
        return presenter.collect_extra(self)


    def collect_data(self, extra_override: Optional[Dict[str, Any]] = None
                     ) -> Dict[str, Any]:
        """
        Собирает словарь титула из формы и профиля.

        :param extra_override: поля, которые временно главнее формы —
            генерация по всем салонам подставляет реквизиты своего блока
        """
        return presenter.collect_data(self, extra_override)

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

        План (кэш по модели, справочник → GigaChat, строки для вопроса)
        собирает презентер; окно спрашивает оператора и применяет к таблице.
        """
        from services.etrn import model_specs_llm

        plan = presenter.suggest_specs_plan(self, _services())
        if plan.unavailable:
            QMessageBox.warning(
                self, "Подсказка характеристик",
                "GigaChat недоступен. Проверьте ключ в настройках или "
                "впишите массу вручную.",
            )
            return
        if not plan.plans:
            QMessageBox.information(
                self, "Подсказка характеристик",
                "Нет моделей с пустыми характеристиками — либо ничего не "
                "нашлось в справочнике и у GigaChat.",
            )
            return
        answer = QMessageBox.question(
            self, "Подсказка характеристик",
            "Заполнить пустые поля?\n\n" + "\n".join(plan.lines),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        for item in plan.plans:
            row = item["row"]
            values = item["values"]
            for field_name, spec_field in _SPEC_FIELDS.items():
                value = str(values.get(spec_field) or "").strip()
                cell = self.cargo_table.item(
                    row, CARGO_FIELD_COLUMNS[field_name],
                )
                if value and cell is not None and not cell.text().strip():
                    cell.setText(value)
                    if item["source"] == "GigaChat":
                        self._mark_draft(cell)
            mass = str(values.get("mass_kg") or "").strip()
            cell = self.cargo_table.item(row, CARGO_FIELD_COLUMNS["mass"])
            if mass and cell is not None and not cell.text().strip():
                cell.setText(mass)
                if item["source"] == "GigaChat":
                    self._mark_draft(cell)
            if item["source"] == "GigaChat":
                model_specs_llm.apply_result(KIND_CARGO, item["model"], {
                    "values": values, "confidence": item["confidence"],
                })
        logger.info("Подсказка характеристик применена: %s", len(plan.plans))
        QMessageBox.information(
            self, "Подсказка характеристик",
            f"Заполнено строк: {len(plan.plans)}. Проверьте данные перед "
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
        presenter.refresh_cargo_from_specs(self, _services())

    def _on_check(self) -> None:
        problems = presenter.check_problems(self)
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
        problems = presenter.participant_issues(self)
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

        Подготовка (проверки, ``ИдФайл``, XML, XSD), путь и запись — в
        ``services.etrn.generation``; окно отвечает за диалоги, память
        (габариты, параметры ТС, профиль) и ``last_path``.

        :param show_ready: показывать ли окно «Файл готов»
        :param extra: реквизиты конкретного салона (при генерации по всем)
        :return: путь файла или None, если данные неполные / запись не удалась
        """
        data = self.collect_data(extra)
        try:
            prepared = prepare_title(data)
        except TitleValidationError as exc:
            QMessageBox.warning(
                self, "Данные неполные",
                "Файл не сформирован:\n\n" + "\n".join(exc.problems)
                + "\n\n" + self._problems_hint(list(exc.problems)),
            )
            return None
        except TitleIdentifierError as exc:
            QMessageBox.warning(
                self, "Идентификаторы участников ЭДО",
                "Файл не сформирован: " + exc.message,
            )
            return None
        except TitleBuildError as exc:
            QMessageBox.warning(self, "Данные неполные", exc.message)
            return None
        except TitleSchemaError as exc:
            QMessageBox.warning(
                self, "Ошибка формата",
                "Файл не прошёл проверку по схеме:\n\n"
                + "\n".join(exc.problems[:10]),
            )
            return None

        path = title_path(
            prepared,
            output_dir=self.output_dir,
            contract=self.contract,
            folder=self.folder,
        )
        if show_ready:
            try:
                write_title(prepared, path, overwrite=False)
            except TitleExistsError:
                reply = QMessageBox.question(
                    self, "Файл уже есть",
                    "Файл с таким именем уже существует:\n"
                    f"{os.path.basename(path)}\n\n"
                    "Заменить его?",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
                )
                if reply != QMessageBox.Yes:
                    return None
                try:
                    write_title(prepared, path, overwrite=True)
                except TitleWriteError as exc:
                    self._warn_write_error(exc)
                    return None
            except TitleWriteError as exc:
                self._warn_write_error(exc)
                return None
        else:
            # «По всем»: проверка «файл уже есть» не нужна, имя с новым GUID.
            try:
                write_title(prepared, path, overwrite=True)
            except TitleWriteError as exc:
                self._warn_write_error(exc)
                return None

        self.last_path = path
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
        logger.info("Сформирован XML ЭТрН (%s байт)", len(prepared.payload))
        if show_ready:
            self._show_file_ready(path)
        return path

    def _warn_write_error(self, exc: TitleWriteError) -> None:
        """Диалог «Файл не записан» — как раньше, по типу ошибки ОС."""
        QMessageBox.warning(
            self, "Не удалось сохранить",
            f"Файл не записан: {exc.error_type}.\n"
            "Проверьте, не открыт ли он в другой программе.",
        )

    def _check_cargo_distribution(self) -> bool:
        """
        Проверяет, что у каждой машины указана выгрузка.

        Текст проблем собирает презентер; окно его показывает.
        """
        message = presenter.cargo_distribution_message(self)
        if message is None:
            return True
        QMessageBox.warning(self, "Не распределён груз", message)
        return False

    @staticmethod
    def next_document_number(number: str, offset: int) -> str:
        """Номер накладной для N-го салона (делегат презентера, S1.5)."""
        return presenter.next_document_number(number, offset)


    def _on_generate_all(self) -> None:
        """
        Формирует файл на КАЖДУЮ пару «погрузка + выгрузка».

        План (пары, номера, override-словари) считает презентер; окно
        ведёт курсор, вызывает ``_generate_one`` и показывает итоги.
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

        plan = presenter.generation_plan(self)
        if not plan:
            QMessageBox.warning(
                self, "По всем", "Нет ни одной машины с указанными местами.",
            )
            return

        self.setCursor(Qt.WaitCursor)
        created: List[str] = []
        base_number = self.number_edit.text().strip()
        try:
            for item in plan:
                path = self._generate_one(show_ready=False, extra=item.override)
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
            presenter.next_document_number(base_number, len(plan))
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
        """Подсказка, где исправить (делегат ``presenter.problems_hint``)."""
        return presenter.problems_hint(problems)

    def _remove_previous_files(self, keep_path: str,
                               keep: Optional[List[str]] = None) -> None:
        """
        Удаляет прежние XML-накладные этого рейса, кроме новых файлов.

        Правило и уборка — в ``services.etrn.generation.remove_previous_titles``;
        метод оставлен точкой входа для окна и тестов.
        """
        remove_previous_titles(keep_path, keep=keep)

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
        return presenter.file_summary(self)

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
    "ADD_ORGANIZATION",
    "CARGO_COLUMNS",
    "CARGO_FIELD_COLUMNS",
    "EtrnDialog",
    "IncomingTitleDialog",
    "OrganizationProfileDialog",
    "ROLE_VALUES",
    "_clean_point_address",
    "_short_city",
    "long_path",
]
