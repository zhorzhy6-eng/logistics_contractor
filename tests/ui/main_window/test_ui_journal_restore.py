#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Журнал договоров → форма: восстановление параметров и запись при генерации.

Зачем
-----
08.12.2026 оператор попросил: «когда я нажимаю в журнале, все параметры,
которые были, восстанавливались во всех окнах». Заодно выяснилось, что
«Создать договор» в базу не писал ничего — из 25 документов в `output/` в
базе было 12, а повторное «Сохранить в базу» добавляло дубль.

Что проверяется:

1. «Открыть в форме» раскладывает по вкладкам снимок формы (`form_data`):
   номер, дата, маршрут, стоимость, форма и НДС, водитель, перевозчик,
   заказчик, машины, тягач и полуприцеп, точки маршрута;
2. старая запись без снимка восстанавливается по строкам таблиц (шапка,
   точки, машины, записи справочников по ссылкам);
3. перед заполнением вкладки очищаются — данных прошлого рейса не остаётся;
4. «Сохранить в базу» дважды по одному договору даёт ОДНУ строку журнала
   (upsert по номеру и дате), а не дубль;
5. создание договора пишет строку журнала с настоящей папкой рейса.

Qt — offscreen, база — временная (`isolated_db`), данные синтетические.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from PyQt5.QtCore import QEvent  # noqa: E402
from PyQt5.QtWidgets import QApplication, QMessageBox  # noqa: E402

import ui.main_window.contract as contract_module  # noqa: E402
import ui.main_window.load as load_module  # noqa: E402

#: Снимок формы — ровно то, что пишет «Сохранить в базу» (`_draft_payload`).
FORM_DATA = {
    "driver": {
        "full_name": "Иванов Иван Иванович",
        "phone": "+7 (999) 111-22-33",
        "passport_number": "926830",
    },
    "customer": {"full_name": "ООО «Заказчик-Тест»", "inn": "7701234592"},
    "carrier": {
        "full_name": "ООО «Перевозчик-Тест»",
        "inn": "7701234560",
        "entity_type": "ООО",
    },
    "vehicles": [
        {
            "vin": "EC3TEUMB0T0002608",
            "brand_model": "JETOUR T2",
            "vehicle_type": "Легковой автомобиль",
            "year": 2024,
            "color": "Белый",
        }
    ],
    "tractor": {"brand_model": "Foton Auman", "plate_number": "O844XY196"},
    "trailer": {"brand_model": "YANGMINDA", "plate_number": "71ABF18"},
    "contract": {
        "number": "08122026-10",
        "date": "2026-12-08",
        "route": "Белоостров - Ростов-на-Дону",
        "entity_type": "ИП",
        "vat_rate": "Без НДС",
        "price_with_vat": 150000.0,
        "special_conditions": "Условия рейса",
        "loadings": [
            {"name": "Склад", "address": "г. Москва, ул. Тестовая, 1",
             "date": "2026-12-08", "time_window": "08:00-20:00"}
        ],
        "unloadings": [
            {"name": "Салон", "address": "г. Тула, пр-т Ленина, 2",
             "date": "2026-12-09", "time_window": "09:00-18:00"}
        ],
    },
}


def make_bundle(form_data=None, **contract):
    """Ответ `load_contract_bundle`: шапка, точки, машины и снимок формы."""
    header = {
        "id": 5,
        "contract_number": "08122026-10",
        "contract_date": "2026-12-08",
        "route": "",
        "ride_folder": "",
        "driver_id": None,
        "customer_id": None,
        "carrier_id": None,
        "price_with_vat": 0,
        "vat_rate": "22%",
    }
    header.update(contract)
    return {
        "contract": header,
        "loadings": [],
        "unloadings": [],
        "vehicles": [],
        "form_data": form_data,
    }


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def window(qt_app, isolated_db, monkeypatch):
    """MainWindow без GigaChat и без блокирующих диалогов."""
    from ui.main_window import MainWindow
    from ui.windows.base_window import clear_source_windows

    monkeypatch.setattr(
        MainWindow, "_init_gigachat_client", lambda self, show_dialog=True: False
    )
    monkeypatch.setattr(
        QMessageBox, "information", staticmethod(lambda *a, **k: None)
    )
    monkeypatch.setattr(
        QMessageBox, "critical", staticmethod(lambda *a, **k: None)
    )
    monkeypatch.setattr(
        QMessageBox, "warning", staticmethod(lambda *a, **k: QMessageBox.Yes)
    )
    # «Заменить форму?» — по умолчанию соглашаемся: иначе модальное окно
    # остановит offscreen-прогон. Отказ проверяется отдельным тестом.
    monkeypatch.setattr(
        QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes)
    )

    win = MainWindow()
    monkeypatch.setattr(win, "_confirm_validation", lambda report: True)

    def keep_data(data):
        """Согласование перевозчика не меняет данные в этих тестах."""
        return data

    monkeypatch.setattr(win, "_check_driver_carrier_match", keep_data)
    yield win

    try:
        win.system_theme_watcher.stop()
    except Exception:  # noqa: BLE001 — наблюдателя может не быть
        pass
    win.force_close()
    win.deleteLater()
    app = QApplication.instance()
    if app is not None:
        app.sendPostedEvents(None, QEvent.DeferredDelete)
    clear_source_windows()


# ─────────────────────────────────────────────────────────────
# 1. Восстановление снимком формы
# ─────────────────────────────────────────────────────────────

def test_restore_from_snapshot_fills_all_tabs(window, monkeypatch):
    """«Открыть в форме» возвращает ВСЕ параметры договора во вкладки."""
    monkeypatch.setattr(
        load_module, "load_contract_bundle",
        lambda contract_id: make_bundle(FORM_DATA),
    )

    assert window._open_contract_in_form({"id": 5}) is True

    contract_tab = window.contract_tab
    assert contract_tab.number.text() == "08122026-10"
    assert contract_tab.route.text() == "Белоостров - Ростов-на-Дону"
    assert contract_tab.date.date().toString("yyyy-MM-dd") == "2026-12-08"
    assert contract_tab.price_input.value() == pytest.approx(150000.0)
    assert contract_tab.special_conditions.toPlainText() == "Условия рейса"
    assert contract_tab.current_entity_type() == "ИП"
    assert contract_tab.current_vat_rate() == "Без НДС"

    assert window.driver_tab.full_name.text() == "Иванов Иван Иванович"
    assert window.driver_tab.phone.text() == "+7 (999) 111-22-33"
    assert window.carrier_tab.full_name.text() == "ООО «Перевозчик-Тест»"
    assert window.customer_tab.full_name.text() == "ООО «Заказчик-Тест»"

    assert window.vehicles_tab.table.rowCount() == 1
    assert window.vehicles_tab.table.item(
        0, window.vehicles_tab.COLUMN_INDEX["vin"]
    ).text() == "EC3TEUMB0T0002608"

    assert window.trailer_tab.tractor_plate.text() == "O844XY196"
    assert window.trailer_tab.trailer_plate.text() == "71ABF18"

    assert [point["address"] for point in window.contract_tab.get_loadings()] == [
        "г. Москва, ул. Тестовая, 1"
    ]
    assert [point["address"] for point in window.contract_tab.get_unloadings()] == [
        "г. Тула, пр-т Ленина, 2"
    ]


def test_restore_opens_contract_tab(window, monkeypatch):
    """После восстановления оператор попадает на вкладку «Договор»."""
    monkeypatch.setattr(
        load_module, "load_contract_bundle",
        lambda contract_id: make_bundle(FORM_DATA),
    )

    window._open_contract_in_form({"id": 5})

    assert window.tabs.currentWidget() is window.contract_tab


def test_restore_clears_previous_form(window, monkeypatch):
    """Данные прошлого рейса не остаются: вкладки очищаются перед заливкой."""
    window.driver_tab.full_name.setText("Петров Пётр Петрович")
    # Поля нет в снимке: после очистки оно обязано остаться пустым.
    window.driver_tab.license_number.setText("999999")
    window.contract_tab.route.setText("Старый маршрут")
    monkeypatch.setattr(
        load_module, "load_contract_bundle",
        lambda contract_id: make_bundle(FORM_DATA),
    )

    window._open_contract_in_form({"id": 5})

    assert window.driver_tab.full_name.text() == "Иванов Иван Иванович"
    assert window.driver_tab.license_number.text() == "", "остались данные старой формы"
    assert window.contract_tab.route.text() == "Белоостров - Ростов-на-Дону"


def test_restore_remembers_contract_id(window, monkeypatch):
    """После восстановления договор считается «открытым» — для сохранения."""
    monkeypatch.setattr(
        load_module, "load_contract_bundle",
        lambda contract_id: make_bundle(FORM_DATA),
    )

    window._open_contract_in_form({"id": 5})

    assert window._last_saved_contract_id == 5


def test_restore_refused_keeps_form(window, monkeypatch):
    """Отказ на вопрос «Заменить форму?» оставляет введённые данные."""
    window.driver_tab.full_name.setText("Петров Пётр Петрович")
    monkeypatch.setattr(
        QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.No)
    )
    monkeypatch.setattr(
        load_module, "load_contract_bundle",
        lambda contract_id: make_bundle(FORM_DATA),
    )

    assert window._open_contract_in_form({"id": 5}) is False
    assert window.driver_tab.full_name.text() == "Петров Пётр Петрович"


def test_restore_unknown_contract_reports(window, monkeypatch):
    """Договора нет в базе — понятное сообщение, форма не тронута."""
    monkeypatch.setattr(
        load_module, "load_contract_bundle", lambda contract_id: None
    )

    assert window._open_contract_in_form({"id": 404}) is False


def test_restore_without_id_rejects(window):
    """Строка без id — открывать нечего."""
    assert window._open_contract_in_form({}) is False


# ─────────────────────────────────────────────────────────────
# 2. Восстановление строк таблиц (старые договоры без снимка)
# ─────────────────────────────────────────────────────────────

def test_restore_without_snapshot_uses_tables(window, monkeypatch):
    """Старый договор: шапка, точки, машины и записи справочников по ссылкам."""
    bundle = make_bundle(
        form_data=None,
        contract_number="07122026-36",
        contract_date="2026-12-07",
        route="Чехов - Липецк",
        driver_id=11,
        carrier_id=22,
        customer_id=33,
        price_with_vat=200000.0,
        vat_rate="22%",
        ride_folder="C:/output/Рейс",
    )
    bundle["loadings"] = [
        {"name": "", "address": "г. Чехов, ул. Первая, 1",
         "date": "2026-12-07", "time_window": ""}
    ]
    bundle["unloadings"] = [
        {"name": "Салон", "address": "г. Липецк, ул. Вторая, 2",
         "date": "2026-12-08", "time_window": ""}
    ]
    bundle["vehicles"] = [
        {"vin": "XLRTE47MS0G234122", "brand_model": "DAF FTXF 105.410",
         "vehicle_type": "Легковой автомобиль", "plate_number": "С007ХТ95",
         "year": 2018, "color": "Белый"},
        {"vin": "", "brand_model": "Foton Auman", "vehicle_type": "Тягач",
         "plate_number": "O844XY196", "year": 2023, "color": "Белый"},
        {"vin": "", "brand_model": "YANGMINDA", "vehicle_type": "Полуприцеп",
         "plate_number": "71ABF18", "year": 2020, "color": "Серый"},
    ]
    monkeypatch.setattr(
        load_module, "load_contract_bundle", lambda contract_id: bundle
    )
    monkeypatch.setattr(
        load_module, "load_driver",
        lambda driver_id: {"id": driver_id, "full_name": "Бондарев Роман Владимирович"},
    )
    monkeypatch.setattr(
        load_module, "load_organization_by_id",
        lambda org_id, is_carrier=False: {
            "id": org_id,
            "full_name": "ООО «Сторона-Тест»" if not is_carrier
            else "ООО «Перевозчик-Тест»",
            "entity_type": "ООО",
        },
    )

    assert window._open_contract_in_form({"id": 7}) is True

    assert window.contract_tab.number.text() == "07122026-36"
    assert window.contract_tab.route.text() == "Чехов - Липецк"
    assert window.driver_tab.full_name.text() == "Бондарев Роман Владимирович"
    assert window.carrier_tab.full_name.text() == "ООО «Перевозчик-Тест»"
    assert window.customer_tab.full_name.text() == "ООО «Сторона-Тест»"
    # Тягач и полуприцеп не попали в список перевозимых машин.
    assert window.vehicles_tab.table.rowCount() == 1
    assert window.trailer_tab.tractor_plate.text() == "O844XY196"
    assert window.trailer_tab.trailer_plate.text() == "71ABF18"
    assert len(window.contract_tab.get_loadings()) == 1
    assert window._last_contract_folder == "C:/output/Рейс"


# ─────────────────────────────────────────────────────────────
# 3. Сохранение в базу: один договор — одна строка журнала
# ─────────────────────────────────────────────────────────────

def test_save_to_db_twice_keeps_one_row(window, isolated_db):
    """Повторное «Сохранить в базу» обновляет запись, а не добавляет дубль."""
    from db.database import list_contracts

    window.contract_tab.number.setText("08122026-77")
    window.driver_tab.full_name.setText("Иванов Иван Иванович")
    window._on_save_to_db()

    window.contract_tab.route.setText("Чехов - Тула")
    window._on_save_to_db()

    rows = list_contracts()
    assert len(rows) == 1, "появился дубль журнала"
    assert rows[0]["route"] == "Чехов - Тула", "правка не попала в запись"


def test_save_to_db_writes_form_snapshot(window, isolated_db):
    """Снимок формы пишется вместе с договором — по нему работает журнал."""
    from db.database import list_contracts, load_contract_bundle

    window.contract_tab.number.setText("08122026-78")
    window.driver_tab.full_name.setText("Иванов Иван Иванович")
    window._on_save_to_db()

    row = list_contracts()[0]
    bundle = load_contract_bundle(row["id"])

    assert bundle["form_data"], "снимок формы не записан"
    assert bundle["form_data"]["driver"]["full_name"] == "Иванов Иван Иванович"
    assert bundle["form_data"]["contract"]["number"] == "08122026-78"


def test_save_to_db_does_not_duplicate_driver(window, isolated_db):
    """Один и тот же водитель не заводится второй раз (дубли 08.12.2026)."""
    from db.database import get_all_drivers

    window.contract_tab.number.setText("08122026-79")
    window.driver_tab.full_name.setText("Иванов Иван Иванович")
    window.driver_tab.passport_number.setText("926830")
    window._on_save_to_db()

    window.contract_tab.number.setText("08122026-80")
    window._on_save_to_db()

    drivers = get_all_drivers()
    assert len(drivers) == 1, "водитель сохранён дважды"
    assert drivers[0]["full_name"] == "Иванов Иван Иванович"


# ─────────────────────────────────────────────────────────────
# 4. Создание договора: строка журнала с настоящей папкой рейса
# ─────────────────────────────────────────────────────────────

class FakeGenerator:
    """Генератор документа: файл в заданной папке (как настоящий output/)."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.calls = 0

    def generate(self, data):
        self.calls += 1
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / "Договор-заявка_08122026-10_20261208.docx"
        path.write_text("документ", encoding="utf-8")
        return str(path)


@pytest.fixture
def generating(window, monkeypatch, tmp_path):
    """Окно в режиме «Создать договор»: без диалогов, с подставным файлом."""
    from ui.main_window.contract import LinkedContractChoice

    generator = FakeGenerator(tmp_path / "output" / "Рейс")
    monkeypatch.setattr(window, "contract_generator", generator)
    monkeypatch.setattr(
        window, "_ask_linked_contract", lambda: LinkedContractChoice()
    )
    shown = []
    monkeypatch.setattr(
        window, "_show_contract_created", lambda path: shown.append(path)
    )
    window.contract_tab.number.setText("08122026-10")
    window.driver_tab.full_name.setText("Иванов Иван Иванович")
    return window, generator, shown


def test_generation_writes_contract_to_journal(generating, isolated_db):
    """«Создать договор» сразу добавляет строку журнала (было — не добавлял)."""
    from db.database import list_contracts

    window, generator, shown = generating

    window._on_create_contract()

    assert generator.calls == 1
    rows = list_contracts()
    assert len(rows) == 1, "договор не попал в журнал"
    assert rows[0]["contract_number"] == "08122026-10"
    assert shown, "диалог успеха не показан"


def test_generation_stores_real_ride_folder(generating, isolated_db):
    """Папка рейса в журнале — та, куда лёг документ (а не пересчитанная)."""
    from db.database import list_contracts

    window, generator, _shown = generating

    window._on_create_contract()

    row = list_contracts()[0]
    assert row["ride_folder"] == str(generator.folder)
    assert os.path.isdir(row["ride_folder"]), "записана несуществующая папка"


def test_generation_and_save_keep_one_row(generating, isolated_db):
    """«Сохранить в базу» + «Создать договор» — одна строка, папка сохранена."""
    from db.database import list_contracts

    window, generator, _shown = generating
    window._on_save_to_db()

    window._on_create_contract()

    rows = list_contracts()
    assert len(rows) == 1, "договор задвоился"
    assert rows[0]["ride_folder"] == str(generator.folder)


def test_journal_skipped_when_database_not_ready(window, monkeypatch, tmp_path):
    """База не готова — договор создаётся, запись в журнал пропускается."""
    monkeypatch.setattr(contract_module, "journal_ready", lambda: False)
    path = tmp_path / "Рейс" / "Договор.docx"
    path.parent.mkdir()
    path.write_text("документ", encoding="utf-8")

    contract_id = window._register_contract_in_journal(
        window._collect_data(), str(path)
    )

    assert contract_id is None


def test_same_number_in_two_folders_gives_two_rows(generating, isolated_db):
    """
    Совпавший номер при РАЗНЫХ папках — два договора, а не дубль.

    Номер договора генерируется случайно (`08122026-80`), поэтому два
    договора одного дня могут получить одинаковый номер. Перезаписывать
    строку в этом случае нельзя: документ первого уже лежит в другой папке.
    """
    from db.database import list_contracts

    window, generator, _shown = generating
    window._on_create_contract()

    second_folder = generator.folder.parent / "Второй рейс"
    second_folder.mkdir(parents=True, exist_ok=True)
    (second_folder / "Договор-заявка_08122026-10_20261208.docx").write_text("x")
    window._register_contract_in_journal(
        window._collect_data(), str(second_folder / "Договор-заявка_08122026-10_20261208.docx")
    )

    rows = list_contracts()
    assert len(rows) == 2, "второй документ с тем же номером перезаписал первый"
    assert {row["ride_folder"] for row in rows} == {
        str(generator.folder), str(second_folder),
    }


def test_generation_does_not_update_reference_books(generating, isolated_db):
    """
    Генерация не правит справочники: у заказчика полный UPDATE затирает поля.

    До шага «Создать договор» в базу не писал вовсе. Теперь он пишет строку
    журнала, но карточку заказчика/перевозчика не трогает — только ссылается
    на существующие записи (иначе сохранение частичной формы обнулило бы
    банк и адрес).
    """
    from db.database import (
        find_organization_id,
        list_contracts,
        save_organization,
    )

    carrier_id = save_organization(
        {"full_name": "ООО «Перевозчик-Тест»", "inn": "7701234560",
         "bank_name": "ПАО Тест-Банк"},
        is_carrier=True,
    )
    window, _generator, _shown = generating
    window.carrier_tab.full_name.setText("ООО «Перевозчик-Тест»")
    window.carrier_tab.inn.setText("7701234560")

    window._on_create_contract()

    stored = isolated_db.load_organization_by_id(carrier_id, is_carrier=True)
    assert stored["bank_name"] == "ПАО Тест-Банк", "карточка перевозчика затёрта"
    row = list_contracts()[0]
    saved = isolated_db.load_contract(row["id"])
    assert saved["carrier_id"] == carrier_id, "ссылка на существующего перевозчика"
    assert find_organization_id(
        {"full_name": "ООО «Перевозчик-Тест»", "inn": "7701234560"},
        is_carrier=True,
    ) == carrier_id
