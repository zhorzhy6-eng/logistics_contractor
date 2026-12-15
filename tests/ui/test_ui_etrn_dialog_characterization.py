#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Характеризационные тесты окна «Данные для ЭТрН» (PLAN-A, S1.5).

Фиксируют ФАКТИЧЕСКОЕ поведение девяти слабо покрытых методов EtrnDialog
до переноса логики в ui/etrn/presenter.py:

  * выбор в колонках «Погрузка»/«Выгрузка» таблицы груза и перестроение
    этих списков (включая соседние _set_cargo_*_combo);
  * итоговое окно «Файлы готовы» и открытие папки;
  * заполнение списка точек и смена выбранной точки маршрута.

Код приложения не меняется: тесты — страховка переноса. Qt — offscreen,
модальные окна и QDesktopServices подменяются, справочники — заглушки,
вывод — во временную папку.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt5.QtCore import QUrl  # noqa: E402
from PyQt5.QtWidgets import QComboBox, QInputDialog  # noqa: E402

from core.data.contract_data import ContractData  # noqa: E402

PROFILE = {
    "full_name": 'ООО "Технологистика"',
    "inn": "9709112631",
    "kpp": "770801001",
    "phone": "+79019300309",
    "director_name": "Ахмедов Тимур Артурович",
    "director_position": "Генеральный директор",
    "organization_inn": "9709112631",
}

#: Салон из справочника адресов (подменяет базу в тестах).
SALON = {
    "address": "г Уфа, ул Сельская Богородская, 65",
    "salon_name": 'ООО "Автосалон"',
    "salon_inn": "0276971419",
    "salon_kpp": "027601001",
    "salon_phone": "+79018300309",
    "city": "Уфа",
    "street": "ул Сельская Богородская",
    "timezone": "+05:00",
}

#: Второй салон — для проверки смены выбранной точки выгрузки.
SALON_SECOND = {
    "salon_name": 'ООО "Второй салон"',
    "salon_inn": "0276971420",
    "salon_kpp": "027601002",
    "salon_phone": "+79018300310",
}

#: Склад погрузки из справочника: часовой пояс для loading_timezone.
LOADING = {
    "address": "141870, Московская обл, с. Белый Раст, влд. 112",
    "timezone": "+03:00",
}

#: Второй склад: префикс из импорта заявки и свой часовой пояс.
LOADING_SECOND_ADDRESS = (
    "Погрузка 2 — 197730, Город Санкт-Петербург, п Белоостров"
)
LOADING_SECOND = {
    "address": LOADING_SECOND_ADDRESS,
    "timezone": "+05:00",
}

#: Наша организация в справочнике (список «своих» организаций окна).
OOO_ROW = {
    "full_name": 'ООО "Технологистика"',
    "inn": "9709112631",
    "kpp": "770801001",
    "phone": "+79019300309",
    "director_name": "Ахмедов Тимур Артурович",
    "director_position": "Генеральный директор",
    "legal_address": "105064, г Москва, ул Земляной Вал, д 9",
}


def make_contract() -> ContractData:
    return ContractData(
        contract={"number": "ТЛ-894", "date": "28.11.2026"},
        customer={"full_name": 'ООО "Клиент"', "inn": "9717156897",
                  "kpp": "771701001", "phone": "+79007654321"},
        carrier={"full_name": 'ООО "Перевозчик"', "inn": "6320033101",
                 "kpp": "632001001", "phone": "+79372044463",
                 "legal_address": "г Тольятти, ул Революционная, 18"},
        driver={"full_name": "Иванов Иван Иванович", "phone": "+79001112233",
                "license_series": "1234", "license_number": "567890",
                "license_issue_date": "01.01.2020"},
        tractor={"brand_model": "VOLVO FH460", "plate_number": "А123ВС77"},
        trailer={"brand_model": "JUYUN", "plate_number": "АВ123477"},
        loadings=[{
            "name": "ТЛЦ",
            "address": "141870, Московская обл, с. Белый Раст, влд. 112",
            "date": "29.11.2026", "time_window": "10:00-15:00",
        }],
        unloadings=[{
            "name": "Автосалон Уфа",
            "address": "г Уфа, ул Сельская Богородская, 65",
            "date": "01.12.2026", "time_window": "09:00-18:00",
        }],
    )


VEHICLES = [{"vin": "EC3DLUFD2TC018297", "brand_model": "JETOUR DASHING",
             "mass": "2500"}]


def lookup(address):
    """Справочник-заглушка: адрес точки → запись склада или салона."""
    if "Уфа" in address:
        return SALON
    if "Белый Раст" in address:
        return LOADING
    if "Белоостров" in address:
        return LOADING_SECOND
    return {}


def _two_loadings() -> ContractData:
    """Заявка с двумя местами погрузки: второе с префиксом и своим поясом."""
    contract = make_contract()
    contract.loadings = [
        {"name": "ТЛЦ", "address": LOADING["address"], "date": "29.11.2026",
         "time_window": "10:00-15:00"},
        {"name": "ТЛЦ-2", "address": LOADING_SECOND_ADDRESS,
         "date": "30.11.2026", "time_window": "12:00-14:00"},
    ]
    return contract


def _two_unloadings() -> ContractData:
    """Заявка с двумя местами выгрузки (два салона)."""
    contract = make_contract()
    contract.unloadings = [
        {"address": "г Уфа, ул Сельская Богородская, 65",
         "name": "Автосалон Уфа"},
        {"address": "г Уфа, ул Ленина, 1", "name": "Салон 2"},
    ]
    return contract


def _combo_items(combo: QComboBox):
    """Все пункты QComboBox как пары (подпись, data)."""
    return [(combo.itemText(i), combo.itemData(i)) for i in range(combo.count())]


def _cargo_combo(window, row: int, column: str) -> QComboBox:
    """Комбо строки таблицы груза в колонке «Погрузка»/«Выгрузка»."""
    from ui.etrn_dialog import CARGO_FIELD_COLUMNS

    return window.cargo_table.cellWidget(row, CARGO_FIELD_COLUMNS[column])


# ─────────────────────────────────────────────────────────────
# Фикстуры: окно с подменёнными справочниками, модальные окна
# ─────────────────────────────────────────────────────────────

@pytest.fixture
def make_window(monkeypatch, qt_app, tmp_path):
    """Фабрика окон ЭТрН: справочники и запись подменены, папка временная."""
    from ui import etrn_dialog as module

    monkeypatch.setattr(module, "load_profile", lambda: dict(PROFILE))
    # Профиль при генерации сохраняется на диск — в тестах это заглушка.
    monkeypatch.setattr(module, "save_profile", lambda data: True)
    monkeypatch.setattr(
        module, "all_profiles", lambda: {"9709112631": dict(PROFILE)},
    )
    monkeypatch.setattr(module, "organizations", lambda: [OOO_ROW])
    # Справочник заказчиков пуст: иначе окно подставит JCS из рабочей базы.
    monkeypatch.setattr(
        "db.crud.organizations.get_all_organizations", lambda **kwargs: [],
    )
    monkeypatch.setattr(module, "get_terminals", lambda: [])
    monkeypatch.setattr(module, "save_terminal", lambda data: 1)
    monkeypatch.setattr(module, "get_vehicle_sizes", lambda vins: {})
    monkeypatch.setattr(module, "save_vehicle_sizes", lambda vehicles: 0)
    monkeypatch.setattr(module, "get_vehicle_tech", lambda plates: {})
    monkeypatch.setattr(module, "save_vehicle_tech", lambda items: 0)
    monkeypatch.setattr(module, "get_spec", lambda kind, model: {})
    monkeypatch.setattr(module, "save_spec", lambda *args, **kwargs: True)
    # Справочник адресов не читаем из базы: записи задаёт address_of.
    monkeypatch.setattr("db.crud.addresses.get_addresses", lambda *a, **k: [])
    monkeypatch.setattr("db.crud.addresses.get_address", lambda *a, **k: None)

    created = []

    def _make(contract=None, vehicles=None, address_of=None):
        window = module.EtrnDialog(
            contract if contract is not None else make_contract(),
            [dict(item) for item in (VEHICLES if vehicles is None else vehicles)],
            address_of=address_of or lookup,
            output_dir=str(tmp_path),
        )
        created.append(window)
        return window

    yield _make

    for window in created:
        window.deleteLater()


class _FakeMessageBox:
    """Заглушка QMessageBox: копит окна/сообщения и выбранную кнопку."""

    #: Класс подменяет QMessageBox целиком, поэтому константы нужны свои.
    Information = 1
    ActionRole = 2
    Ok = "OK"

    instances: list = []
    static_calls: list = []
    #: Индекс кнопки, которую «нажал» оператор (None — окно просто закрыто).
    choice_index = None

    def __init__(self, parent=None):
        self.window_title = None
        self.icon = None
        self.text = None
        self.button_labels: list = []
        self.button_objects: list = []
        self.executed = False
        _FakeMessageBox.instances.append(self)

    def setWindowTitle(self, title):
        self.window_title = title

    def setIcon(self, icon):
        self.icon = icon

    def setText(self, text):
        self.text = text

    def addButton(self, *args):
        # Настоящий QMessageBox возвращает объект кнопки: код сравнивает
        # clickedButton() с ним по идентичности.
        button = object()
        self.button_labels.append(str(args[0]))
        self.button_objects.append(button)
        return button

    def exec_(self):
        self.executed = True
        return 0

    def clickedButton(self):
        if self.choice_index is None:
            return None
        return self.button_objects[self.choice_index]

    @staticmethod
    def warning(*args, **kwargs):
        _FakeMessageBox.static_calls.append(("warning", args))

    @staticmethod
    def information(*args, **kwargs):
        _FakeMessageBox.static_calls.append(("information", args))


@pytest.fixture
def fake_boxes(monkeypatch):
    """Подменяет QMessageBox на модуле окна; ведёт журнал окон и сообщений."""
    from ui import etrn_dialog as module

    _FakeMessageBox.instances = []
    _FakeMessageBox.static_calls = []
    _FakeMessageBox.choice_index = None
    monkeypatch.setattr(module, "QMessageBox", _FakeMessageBox)
    yield _FakeMessageBox
    _FakeMessageBox.instances = []
    _FakeMessageBox.static_calls = []
    _FakeMessageBox.choice_index = None


@pytest.fixture
def opened_urls(monkeypatch):
    """Подменяет QDesktopServices.openUrl: копит QUrl и отдаёт заданный ответ."""
    from PyQt5.QtGui import QDesktopServices

    state = {"calls": [], "result": True}

    def fake_open_url(url):
        state["calls"].append(url)
        return state["result"]

    monkeypatch.setattr(QDesktopServices, "openUrl", staticmethod(fake_open_url))
    return state


# ─────────────────────────────────────────────────────────────
# Список точек: _fill_points_combo
# ─────────────────────────────────────────────────────────────

def test_fill_points_combo_labels_truncation_and_numbering():
    """Метки «Выгрузка N — адрес», data = номер с 1, длинный адрес обрезан."""
    from ui.etrn_dialog import EtrnDialog

    combo = QComboBox()
    points = [
        {"address": "141870, Московская обл, с. Белый Раст, влд. 112"},
        {"address": "А" * 60},          # ровно 60 символов — без обрезки
        {"address": "Б" * 61},          # 61 — первые 57 и «…»
        {"address": "  "},
        {},
    ]

    EtrnDialog._fill_points_combo(combo, points, "Выгрузка")

    assert _combo_items(combo) == [
        ("Выгрузка 1 — 141870, Московская обл, с. Белый Раст, влд. 112", 1),
        ("Выгрузка 2 — " + "А" * 60, 2),
        ("Выгрузка 3 — " + "Б" * 57 + "…", 3),
        ("Выгрузка 4", 4),
        ("Выгрузка 5", 5),
    ]


@pytest.mark.parametrize("points", [[], None], ids=["пустой список", "None"])
def test_fill_points_combo_empty_gets_dash_and_zero(points):
    """Пустой список (или None) → один пункт «—» с data = 0; старые стёрты."""
    from ui.etrn_dialog import EtrnDialog

    combo = QComboBox()
    combo.addItem("старое", 99)

    EtrnDialog._fill_points_combo(combo, points, "Выгрузка")

    assert _combo_items(combo) == [("—", 0)]


# ─────────────────────────────────────────────────────────────
# Смена точки погрузки: _on_loading_point_changed
# ─────────────────────────────────────────────────────────────

def test_loading_point_changed_updates_address_date_and_timezone(make_window):
    """Выбор второго места погрузки: адрес без префикса, дата и пояс из точки."""
    window = make_window(contract=_two_loadings())
    assert window.loading_combo.count() == 2
    assert window.loading_combo.currentIndex() == 0
    assert window.loading_address_label.text() == LOADING["address"]
    assert window.loading_date.text() == "29.11.2026"
    assert window.loading_timezone.text() == "+03:00"

    # Сигнал currentIndexChanged → _on_loading_point_changed.
    window.loading_combo.setCurrentIndex(1)

    assert window.loading_address_label.text() == (
        "197730, Город Санкт-Петербург, п Белоостров"
    )
    assert window.loading_date.text() == "30.11.2026"
    assert window.loading_timezone.text() == "+05:00"
    # Текущее поведение: время прибытия и терминал при смене места НЕ
    # пересчитываются — остаются от прежней точки, хотя docstring обещает
    # «адрес, дата, время и терминал — из точки».
    assert window.loading_time.text() == "10:00"
    assert window.terminal_name.text() == "ТЛЦ"


def test_loading_point_changed_keeps_old_date_and_timezone_when_new_point_has_none(
        make_window):
    """Текущее поведение: пустая дата/пояс новой точки старые значения не чистят."""
    contract = make_contract()
    contract.loadings = [
        {"name": "ТЛЦ", "address": LOADING["address"], "date": "29.11.2026",
         "time_window": "10:00-15:00"},
        {"name": "Склад без даты", "address": "Склад без даты"},
    ]
    window = make_window(contract=contract)
    assert window.loading_date.text() == "29.11.2026"
    assert window.loading_timezone.text() == "+03:00"

    window.loading_combo.setCurrentIndex(1)

    assert window.loading_address_label.text() == "Склад без даты"
    assert window.loading_date.text() == "29.11.2026"
    assert window.loading_timezone.text() == "+03:00"


# ─────────────────────────────────────────────────────────────
# Смена точки выгрузки: _on_unloading_point_changed
# ─────────────────────────────────────────────────────────────

def test_unloading_point_changed_fills_consignee_from_directory(make_window):
    """Выбранная точка выгрузки → грузополучатель из записи справочника."""
    def two_salons(address):
        if "Вторая" in address:
            return dict(SALON_SECOND)
        if "Уфа" in address:
            return dict(SALON)
        return {}

    window = make_window(address_of=two_salons)
    row = window.unloading_rows[0]
    assert row["name"].text() == 'ООО "Автосалон"'

    # Оператор выбрал другую точку выгрузки; справочник знает её салон.
    row["point"] = {"address": "г Казань, ул Вторая, 2",
                    "name": "Салон из заявки"}
    for field in ("name", "inn", "kpp", "phone"):
        row[field].setText("")

    window._on_unloading_point_changed(0)

    assert row["name"].text() == 'ООО "Второй салон"'
    assert row["inn"].text() == "0276971420"
    assert row["kpp"].text() == "027601002"
    assert row["phone"].text() == "+79018300310"
    # consignee_* — те же поля первого блока грузополучателя.
    assert window.consignee_name is row["name"]
    assert window.consignee_inn is row["inn"]
    assert window.consignee_kpp is row["kpp"]
    assert window.consignee_phone is row["phone"]


def test_unloading_point_changed_falls_back_to_point_name(make_window):
    """В записи справочника нет salon_name — имя берётся из точки заявки."""
    def record_without_name(address):
        return {"salon_inn": "0276999999"}

    contract = make_contract()
    contract.unloadings = [
        {"address": "г Уфа, ул Без Названия, 7", "name": "Салон из заявки"},
    ]
    window = make_window(contract=contract, address_of=record_without_name)
    row = window.unloading_rows[0]
    assert row["name"].text() == "Салон из заявки"

    row["name"].setText("Старое имя")
    row["kpp"].setText("027601999")
    row["phone"].setText("+70000000000")

    window._on_unloading_point_changed(0)

    assert row["name"].text() == "Салон из заявки"
    assert row["inn"].text() == "0276999999"
    assert row["kpp"].text() == ""
    assert row["phone"].text() == ""


def test_unloading_point_changed_without_record_uses_point_name(make_window):
    """Справочник не знает точку: имя из точки, остальные реквизиты пустые."""
    def empty_directory(address):
        return {}

    contract = make_contract()
    contract.unloadings = [{"address": "Склад", "name": "Салон из заявки"}]
    window = make_window(contract=contract, address_of=empty_directory)
    row = window.unloading_rows[0]

    for field in ("name", "inn", "kpp", "phone"):
        row[field].setText("")

    window._on_unloading_point_changed(0)

    assert row["name"].text() == "Салон из заявки"
    assert row["inn"].text() == ""
    assert row["kpp"].text() == ""
    assert row["phone"].text() == ""


# ─────────────────────────────────────────────────────────────
# Колонки «Погрузка»/«Выгрузка» таблицы груза
# ─────────────────────────────────────────────────────────────

def test_cargo_loading_changed_saves_loading_index_in_vehicle(make_window):
    """Выбор в колонке «Погрузка» (sender — комбо) пишется в vehicles[row]."""
    window = make_window(contract=_two_loadings())
    combo = _cargo_combo(window, 0, "loading")
    assert combo.currentData() == 0
    assert "loading_index" not in window.vehicles[0]

    combo.setCurrentIndex(combo.findData(2))

    assert combo.currentData() == 2
    assert window.vehicles[0]["loading_index"] == 2

    combo.setCurrentIndex(combo.findData(0))

    assert window.vehicles[0]["loading_index"] == 0


def test_cargo_loading_changed_updates_only_its_own_row(make_window):
    """Сигнал строки 2 не меняет loading_index машины из строки 1."""
    vehicles = [
        dict(VEHICLES[0], vin="VIN-1", loading_index=1),
        {"vin": "VIN-2", "brand_model": "JETOUR X70", "mass": "1800",
         "loading_index": 1},
    ]
    window = make_window(contract=_two_loadings(), vehicles=vehicles)
    first = _cargo_combo(window, 0, "loading")
    second = _cargo_combo(window, 1, "loading")
    assert first.currentData() == 1
    assert second.currentData() == 1

    second.setCurrentIndex(second.findData(2))

    assert window.vehicles[1]["loading_index"] == 2
    assert window.vehicles[0]["loading_index"] == 1
    assert first.currentData() == 1


def test_cargo_unloading_changed_saves_unloading_index_in_vehicle(make_window):
    """Выбор в колонке «Выгрузка» (sender — комбо) пишется в vehicles[row]."""
    window = make_window(contract=_two_unloadings())
    combo = _cargo_combo(window, 0, "unloading")
    assert combo.currentData() == 0
    assert "unloading_index" not in window.vehicles[0]

    combo.setCurrentIndex(combo.findData(2))

    assert combo.currentData() == 2
    assert window.vehicles[0]["unloading_index"] == 2

    combo.setCurrentIndex(combo.findData(0))

    assert window.vehicles[0]["unloading_index"] == 0


def test_cargo_unloading_changed_updates_only_its_own_row(make_window):
    """Сигнал строки 2 не меняет unloading_index машины из строки 1."""
    vehicles = [
        dict(VEHICLES[0], vin="VIN-1", unloading_index=1),
        {"vin": "VIN-2", "brand_model": "JETOUR X70", "mass": "1800",
         "unloading_index": 1},
    ]
    window = make_window(contract=_two_unloadings(), vehicles=vehicles)
    first = _cargo_combo(window, 0, "unloading")
    second = _cargo_combo(window, 1, "unloading")
    assert first.currentData() == 1
    assert second.currentData() == 1

    second.setCurrentIndex(second.findData(2))

    assert window.vehicles[1]["unloading_index"] == 2
    assert window.vehicles[0]["unloading_index"] == 1
    assert first.currentData() == 1


def test_refresh_cargo_loading_combos_keeps_choice_after_contract_change(
        make_window):
    """После смены контрактных погрузок выбор строки (2) сохраняется."""
    window = make_window(contract=_two_loadings())
    combo = _cargo_combo(window, 0, "loading")
    assert [data for _, data in _combo_items(combo)] == [0, 1, 2]

    combo.setCurrentIndex(combo.findData(2))
    assert window.vehicles[0]["loading_index"] == 2

    # Договор изменился: погрузок стало три, адреса новые.
    window.contract.loadings = [
        {"address": "Склад А", "date": "08.12.2026"},
        {"address": "Склад Б", "date": "09.12.2026"},
        {"address": "Склад В", "date": "10.12.2026"},
    ]
    window._refresh_cargo_loading_combos()

    rebuilt = _cargo_combo(window, 0, "loading")
    assert _combo_items(rebuilt) == [
        ("— не указано", 0),
        ("1. Склад А", 1),
        ("2. Склад Б", 2),
        ("3. Склад В", 3),
    ]
    assert rebuilt.currentData() == 2
    assert window.vehicles[0]["loading_index"] == 2


def test_refresh_cargo_loading_combos_restores_intent_from_vehicle(make_window):
    """Намерение из vehicles (loading_index=2) не теряется с новой погрузкой."""
    vehicles = [dict(VEHICLES[0], loading_index=2)]
    window = make_window(vehicles=vehicles)

    combo = _cargo_combo(window, 0, "loading")
    assert [data for _, data in _combo_items(combo)] == [0, 1, 1]
    assert combo.currentData() == 0   # значения «2» в списке одной погрузки нет
    assert window.vehicles[0]["loading_index"] == 2

    window.contract.loadings.append(
        {"address": "Склад 2", "date": "09.12.2026"},
    )
    window._refresh_cargo_loading_combos()

    rebuilt = _cargo_combo(window, 0, "loading")
    assert [data for _, data in _combo_items(rebuilt)] == [0, 1, 2]
    assert rebuilt.currentData() == 2
    assert rebuilt.itemText(2) == "2. Склад 2"
    assert window.vehicles[0]["loading_index"] == 2


def test_refresh_cargo_unloading_combos_adds_new_salon_and_keeps_intent(
        make_window, monkeypatch):
    """Новый салон появляется в колонке «Выгрузка»; намерение из vehicles цело."""
    vehicles = [
        dict(VEHICLES[0], mass="1800", unloading_index=2),
        {"vin": "EC3DLUFD2TC018298", "brand_model": "JETOUR X70",
         "mass": "1800", "unloading_index": 1},
    ]
    window = make_window(vehicles=vehicles)

    first = _cargo_combo(window, 0, "unloading")
    assert [data for _, data in _combo_items(first)] == [0, 1]
    assert first.currentData() == 0   # салона №2 ещё нет в списке
    assert window.vehicles[0]["unloading_index"] == 2

    monkeypatch.setattr(
        QInputDialog, "getText",
        staticmethod(lambda *args, **kwargs: ("Салон 2", True)),
    )
    window._on_add_unloading()

    assert [point.get("name") for point in window._all_unloadings()] == [
        "Автосалон Уфа", "Салон 2",
    ]
    for row in (0, 1):
        combo = _cargo_combo(window, row, "unloading")
        assert _combo_items(combo) == [
            ("— не указано", 0),
            ("1. Автосалон Уфа — г Уфа, ул Сельская Богородская, 65", 1),
            ("2. Салон 2 — г Уфа, ул Сельская Богородская, 65", 2),
        ]
    # У первой машины сохранено намерение «салон 2», у второй — «салон 1».
    assert _cargo_combo(window, 0, "unloading").currentData() == 2
    assert _cargo_combo(window, 1, "unloading").currentData() == 1
    assert window.vehicles[0]["unloading_index"] == 2
    assert window.vehicles[1]["unloading_index"] == 1


def test_refresh_cargo_unloading_combos_keeps_current_choice(make_window):
    """Текущий выбор строки (салон 2) при перестроении сохраняется."""
    vehicles = [dict(VEHICLES[0], unloading_index=1)]
    window = make_window(contract=_two_unloadings(), vehicles=vehicles)
    combo = _cargo_combo(window, 0, "unloading")
    assert [data for _, data in _combo_items(combo)] == [0, 1, 2]
    assert combo.currentData() == 1

    combo.setCurrentIndex(combo.findData(2))
    assert window.vehicles[0]["unloading_index"] == 2

    window._refresh_cargo_unloading_combos()

    rebuilt = _cargo_combo(window, 0, "unloading")
    assert rebuilt.currentData() == 2
    assert window.vehicles[0]["unloading_index"] == 2


def test_set_cargo_loading_combo_labels_tooltip_and_selection(make_window):
    """Колонка «Погрузка»: подписи с обрезкой 40, полный адрес в подсказке."""
    vehicles = [dict(VEHICLES[0], loading_index=2)]
    window = make_window(contract=_two_loadings(), vehicles=vehicles)

    combo = _cargo_combo(window, 0, "loading")

    assert _combo_items(combo) == [
        ("— не указано", 0),
        ("1. " + LOADING["address"][:37] + "…", 1),
        ("2. " + LOADING_SECOND_ADDRESS[:37] + "…", 2),
    ]
    assert combo.currentData() == 2
    assert combo.toolTip() == "\n".join([
        LOADING["address"],
        "197730, Город Санкт-Петербург, п Белоостров",
    ])


def test_set_cargo_loading_combo_single_loading_has_duplicate_item(make_window):
    """Одна погрузка: два пункта с data = 1, по умолчанию выбран «не указано»."""
    window = make_window()

    combo = _cargo_combo(window, 0, "loading")

    assert _combo_items(combo) == [
        ("— не указано", 0),
        ("1. " + LOADING["address"][:37] + "…", 1),
        ("1. единственное место", 1),
    ]
    # findData(0) находит первый пункт «— не указано», поэтому «единственное
    # место» по умолчанию не выбирается, хотя ветка «по умолчанию» в коде есть.
    assert combo.currentIndex() == 0
    assert combo.currentData() == 0
    assert combo.toolTip() == LOADING["address"]


def test_set_cargo_loading_combo_without_loadings_has_only_placeholder(
        make_window):
    """Мест погрузки нет: один пункт «— не указано» и подсказка об этом."""
    contract = make_contract()
    contract.loadings = []
    window = make_window(contract=contract)

    combo = _cargo_combo(window, 0, "loading")

    assert _combo_items(combo) == [("— не указано", 0)]
    assert combo.toolTip() == "Места погрузки не заданы"


def test_set_cargo_unloading_combo_labels_tooltip_and_selection(make_window):
    """Колонка «Выгрузка»: номер, салон и адрес; полный адрес — в подсказке."""
    vehicles = [dict(VEHICLES[0], unloading_index=2)]
    window = make_window(contract=_two_unloadings(), vehicles=vehicles)

    combo = _cargo_combo(window, 0, "unloading")

    assert _combo_items(combo) == [
        ("— не указано", 0),
        ("1. Автосалон Уфа — г Уфа, ул Сельская Богородская, 65", 1),
        ("2. Салон 2 — г Уфа, ул Ленина, 1", 2),
    ]
    assert combo.currentData() == 2
    assert combo.toolTip() == (
        "г Уфа, ул Сельская Богородская, 65\nг Уфа, ул Ленина, 1"
    )


def test_set_cargo_unloading_combo_truncates_long_address_and_empty_name(
        make_window):
    """Без названия салона подпись «N. — адрес»; адрес длиннее 45 обрезан."""
    contract = make_contract()
    address = "Уфа, " + "х" * 60
    contract.unloadings = [{"address": address, "name": ""}]
    window = make_window(contract=contract)

    combo = _cargo_combo(window, 0, "unloading")

    assert _combo_items(combo) == [
        ("— не указано", 0),
        ("1. — " + address[:42] + "…", 1),
    ]


# ─────────────────────────────────────────────────────────────
# Итоговое окно «Файлы готовы»: _show_files_created
# ─────────────────────────────────────────────────────────────

def test_show_files_created_message_lists_count_names_and_folder(
        make_window, fake_boxes, monkeypatch, tmp_path):
    """Текст окна: число файлов, имена без пути, папка и подсказка про Контур."""
    folder = tmp_path / "рейс"
    folder.mkdir()
    paths = [
        str(folder / "ON_TRNACLGROT_AAA.xml"),
        str(folder / "ON_TRNACLGROT_BBB.xml"),
    ]
    window = make_window()
    opened = []
    monkeypatch.setattr(window, "_open_folder", opened.append)
    fake_boxes.choice_index = 1          # нажата кнопка OK

    window._show_files_created(paths)

    assert len(fake_boxes.instances) == 1
    box = fake_boxes.instances[0]
    assert box.window_title == "Файлы готовы"
    assert box.icon == fake_boxes.Information
    assert box.executed is True
    assert box.button_labels == ["Открыть папку", "OK"]
    assert box.text == (
        "Сформировано файлов: 2\n\n"
        "ON_TRNACLGROT_AAA.xml\n"
        "ON_TRNACLGROT_BBB.xml\n\n"
        f"Папка: {folder}\n\n"
        "Загрузите каждый в кабинет Контур.ЭТрН вручную."
    )
    assert opened == []


def test_show_files_created_open_button_calls_open_folder(
        make_window, fake_boxes, monkeypatch, tmp_path):
    """Кнопка «Открыть папку» вызывает _open_folder с папкой первого файла."""
    folder = tmp_path / "рейс"
    folder.mkdir()
    window = make_window()
    opened = []
    monkeypatch.setattr(window, "_open_folder", opened.append)
    fake_boxes.choice_index = 0          # нажата «Открыть папку»

    window._show_files_created([str(folder / "ON_TRNACLGROT_AAA.xml")])

    assert opened == [str(folder)]
    assert fake_boxes.instances[0].button_labels == ["Открыть папку", "OK"]


# ─────────────────────────────────────────────────────────────
# Открытие папки: _open_folder
# ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    "folder_kind", ["empty", "missing"], ids=["пустой путь", "нет папки"],
)
def test_open_folder_missing_folder_warns(
        make_window, fake_boxes, opened_urls, tmp_path, folder_kind):
    """Пустой путь или несуществующая папка → warning, openUrl не зовётся."""
    window = make_window()
    folder = "" if folder_kind == "empty" else str(tmp_path / "нет-такой-папки")

    window._open_folder(folder)

    assert fake_boxes.static_calls == [
        ("warning", (window, "Открыть папку",
                     "Папка не найдена — возможно, её удалили.")),
    ]
    assert opened_urls["calls"] == []


def test_open_folder_opens_existing_folder_without_dialogs(
        make_window, fake_boxes, opened_urls, tmp_path):
    """Существующая папка → QDesktopServices.openUrl и ни одного окна."""
    folder = tmp_path / "рейс"
    folder.mkdir()
    window = make_window()

    window._open_folder(str(folder))

    assert len(opened_urls["calls"]) == 1
    url = opened_urls["calls"][0]
    assert url.isLocalFile()
    assert url.toLocalFile() == QUrl.fromLocalFile(str(folder)).toLocalFile()
    assert fake_boxes.static_calls == []
    assert fake_boxes.instances == []


def test_open_folder_falls_back_to_information_when_open_fails(
        make_window, fake_boxes, opened_urls, tmp_path):
    """openUrl вернул False → information с путём папки (без warning)."""
    folder = tmp_path / "рейс"
    folder.mkdir()
    window = make_window()
    opened_urls["result"] = False

    window._open_folder(str(folder))

    assert len(opened_urls["calls"]) == 1
    assert fake_boxes.static_calls == [
        ("information", (window, "Открыть папку", f"Папка: {folder}")),
    ]
