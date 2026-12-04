#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты диалога справочника адресов/салонов (ШАГ FIX-2.2, часть C).

Проверяется ui/address_book_dialog.py:

  * колонки таблицы — наименование салона, город, адрес (значения берутся
    из полей записи, а не из адреса); ID, код и счётчик использований в
    таблицу не выводятся;
  * EditAddressDialog: поля кода, наименования, ИНН и города, get_data()
    и обязательность адреса;
  * импорт из Excel: графы ищутся по заголовкам (КОД / ИНН / Юр. Лицо /
    Город / Адрес доставки автомобилей), а файл прежнего формата
    (одна колонка) читается запасным путём;
  * выбор записи отдаёт наружу и наименование салона, и адрес выгрузки;
  * поиск в UI по коду и наименованию доходит до базы.

Qt — в offscreen-режиме. Модальные диалоги подменяются: ни один тест
не должен останавливаться на QMessageBox и QFileDialog.

Все данные синтетические, реальных ПДн нет.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import openpyxl  # noqa: E402
import pytest  # noqa: E402
from PyQt5.QtCore import Qt  # noqa: E402
from PyQt5.QtWidgets import (  # noqa: E402
    QApplication, QDialog, QHeaderView,
)

from db.database import get_addresses, save_address  # noqa: E402
from ui.address_book_dialog import (  # noqa: E402
    COL_ADDRESS, COL_SALON_CITY, COL_SALON_NAME,
    COLUMN_MINIMUMS, WIDTHS_KEY, AddressBookDialog, EditAddressDialog,
)
from ui.widgets.table_helpers import (  # noqa: E402
    STORAGE_KEY_PROPERTY, stored_widths,
)

#: Заголовки граф тестового файла справочника салонов.
SALON_HEADERS = (
    "№", "КОД", "ИНН", "КПП", "Юр. Лицо", "КОД", "Город",
    "Юридический адрес", "Адрес доставки автомобилей",
    "Получатели уведомлений (e-mail)", "Контактный номер",
    "Контактный номер приемщика", "Комментарии (график и время приемки)",
    "Региональный Менеджер",
)

SALON_ROW = (
    "JMR-A048", "7701234567", 'ООО "КАР АЦ"', "Москва",
    "г. Москва, ул. Складская, д. 8",
)

#: Строки файла оператора: (наименование, адрес в файле, чистый адрес).
TWO_COLUMN_SALON_ROWS = [
    (
        "АВТОМАГ (Нижневартовск) ООО",
        "Нижневартовск, Мира, владение 3/п, строение 11, "
        "АВТОМАГ (Нижневартовск) ООО",
        "Нижневартовск, Мира, владение 3/п, строение 11",
    ),
    (
        "ВМ-С-АЗИЯ ООО",
        "Сургут, Югорский тракт, дом № 23, сооружение 1, ВМ-С-АЗИЯ ООО",
        "Сургут, Югорский тракт, дом № 23, сооружение 1",
    ),
    (
        'ООО "СК-МОТОРС ПРЕМИУМ"',
        'Сургут, Профсоюзов, дом № 1/3, ООО "СК-МОТОРС ПРЕМИУМ"',
        "Сургут, Профсоюзов, дом № 1/3",
    ),
    (
        'АО "Моторавто"',
        "Кировская область, г.о. город Киров, г. Киров, "
        "ул. Московская, д. 106а",
        "Кировская область, г.о. город Киров, г. Киров, "
        "ул. Московская, д. 106а",
    ),
]


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture(autouse=True)
def _no_real_salons_file(monkeypatch):
    """Изолированная база не заливает рабочий файл справочника салонов."""
    import db.database as database

    monkeypatch.setattr(
        database, "salons_xlsx_path",
        lambda: "tests/_tmp/no-such-salons-file.xlsx",
    )


@pytest.fixture
def quiet_dialogs(monkeypatch):
    """Модальные окна не должны останавливать тест."""
    from PyQt5.QtWidgets import QMessageBox

    def answer(box, *args, **kwargs):
        # question ждёт Yes/No, остальным достаточно Ok.
        return QMessageBox.Yes if box is QMessageBox.question else QMessageBox.Ok

    monkeypatch.setattr(QMessageBox, "warning",
                        staticmethod(lambda *a, **k: answer(QMessageBox.warning)))
    monkeypatch.setattr(QMessageBox, "information",
                        staticmethod(lambda *a, **k: answer(QMessageBox.information)))
    monkeypatch.setattr(QMessageBox, "critical",
                        staticmethod(lambda *a, **k: answer(QMessageBox.critical)))
    monkeypatch.setattr(QMessageBox, "question",
                        staticmethod(lambda *a, **k: answer(QMessageBox.question)))


@pytest.fixture
def salon_xlsx(work_dir):
    """Файл справочника салонов с шапкой «Места выгрузок»."""
    path = work_dir / "salons.xlsx"
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.append(list(SALON_HEADERS))
    sheet.append([
        1, SALON_ROW[0], SALON_ROW[1], "667845001", SALON_ROW[2], SALON_ROW[0],
        SALON_ROW[3], "юридический адрес", SALON_ROW[4],
        "mail@example.ru", "8(900) 000-00-00", "", "с 9 до 20", "Менеджеров М",
    ])
    workbook.save(str(path))
    return str(path)


@pytest.fixture
def plain_xlsx(work_dir):
    """Файл прежнего формата: одна колонка «Адрес»."""
    path = work_dir / "plain.xlsx"
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.append(["Адрес"])
    sheet.append(["г. Москва, ул. Южная, д. 2"])
    sheet.append(["г. Москва, ул. Третья, д. 3"])
    workbook.save(str(path))
    return str(path)


@pytest.fixture
def two_column_salon_xlsx(work_dir):
    """Файл оператора: «Наименование салона» + «Адрес»."""
    path = work_dir / "salons_two_columns.xlsx"
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.append(["Наименование салона", "Адрес"])
    for name, address, _clean in TWO_COLUMN_SALON_ROWS:
        sheet.append([name, address])
    workbook.save(str(path))
    return str(path)


@pytest.fixture
def names_without_addresses_xlsx(work_dir):
    """Файл, где адресная графа пуста: запасной путь не должен брать имена."""
    path = work_dir / "names_only.xlsx"
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.append(["Наименование салона", "Адрес"])
    for name, _address, _clean in TWO_COLUMN_SALON_ROWS:
        sheet.append([name, ""])
    workbook.save(str(path))
    return str(path)


@pytest.fixture
def dealer_names_only_xlsx(work_dir):
    """Файл дилера с пустой адресной графой: имена не должны стать адресами."""
    path = work_dir / "dealer_names_only.xlsx"
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.append(["Юридическое название", "Адрес доставки а/м"])
    for name, _address, _clean in TWO_COLUMN_SALON_ROWS:
        sheet.append([name, ""])
    workbook.save(str(path))
    return str(path)


# ─────────────────────────────────────────────────────────────
# Таблица справочника
# ─────────────────────────────────────────────────────────────

def test_table_columns(qt_app, isolated_db):
    """В таблице три колонки: ID, код и «использован» убраны."""
    dialog = AddressBookDialog("unloading")

    headers = [
        dialog.table.horizontalHeaderItem(i).text()
        for i in range(dialog.table.columnCount())
    ]
    assert headers == ["Наименование салона", "Город", "Адрес"]


def test_table_shows_salon_fields(qt_app, isolated_db):
    """Колонки заполняются полями записи, а не только адресом."""
    record_id = save_address(
        "unloading", SALON_ROW[4],
        salon_name=SALON_ROW[2], salon_code=SALON_ROW[0],
        salon_inn=SALON_ROW[1], salon_city=SALON_ROW[3],
    )

    dialog = AddressBookDialog("unloading")

    assert dialog.table.rowCount() == 1
    assert dialog.table.item(0, COL_SALON_NAME).text() == 'ООО "КАР АЦ"'
    assert dialog.table.item(0, COL_SALON_CITY).text() == "Москва"
    assert dialog.table.item(0, COL_ADDRESS).text() == SALON_ROW[4]
    # Кода и счётчика использований в таблице нет, а id записи не потерян:
    # он лежит в ячейке наименования и по нему работают правка и удаление.
    assert dialog.table.columnCount() == 3
    assert dialog.table.item(0, COL_SALON_NAME).data(Qt.UserRole)["id"] == record_id


def test_table_row_without_salon_fields(qt_app, isolated_db):
    """Прежняя запись (только адрес) показывается пустым наименованием."""
    save_address("loading", "г. Москва, ул. Южная, д. 2")

    dialog = AddressBookDialog("loading")

    assert dialog.table.rowCount() == 1
    assert dialog.table.item(0, COL_SALON_NAME).text() == ""
    assert dialog.table.item(0, COL_ADDRESS).text() == "г. Москва, ул. Южная, д. 2"


def test_search_by_code_and_name(qt_app, isolated_db):
    """Поиск в UI по коду и по наименованию доходит до базы."""
    save_address(
        "unloading", SALON_ROW[4],
        salon_name=SALON_ROW[2], salon_code=SALON_ROW[0],
    )
    save_address(
        "unloading", "г. Тверь, ул. Новая, д. 1",
        salon_name='ООО "Другой салон"', salon_code="JMR-B001",
    )
    dialog = AddressBookDialog("unloading")

    dialog.search_input.setText("JMR-A048")
    dialog._reload_first_page()
    assert dialog.table.rowCount() == 1
    assert dialog.table.item(0, COL_SALON_NAME).text() == 'ООО "КАР АЦ"'

    dialog.search_input.setText("Другой")
    dialog._reload_first_page()
    assert dialog.table.rowCount() == 1
    assert dialog.table.item(0, COL_SALON_NAME).text() == 'ООО "Другой салон"'

    dialog._on_reset_search()
    dialog._reload_first_page()
    assert dialog.table.rowCount() == 2


def test_pick_returns_salon_name_and_address(qt_app, isolated_db):
    """Выбор записи отдаёт и «Юр. Лицо», и «Адрес доставки»."""
    record_id = save_address(
        "unloading", SALON_ROW[4],
        salon_name=SALON_ROW[2], salon_code=SALON_ROW[0],
        salon_inn=SALON_ROW[1], salon_city=SALON_ROW[3],
    )
    dialog = AddressBookDialog("unloading")
    dialog.table.setCurrentCell(0, 0)

    dialog._on_pick()

    assert dialog.result() == QDialog.Accepted
    assert dialog.selected_address == {
        # id записи — ссылка на справочник: её хранит строка точки и переносит
        # зеркало машин (ШАГ «Зеркало перевозимых автомобилей»).
        "id": record_id,
        "address": SALON_ROW[4],
        "date": "",
        "time_window": "",
        "salon_name": SALON_ROW[2],
        "salon_code": SALON_ROW[0],
        "salon_inn": SALON_ROW[1],
        "salon_city": SALON_ROW[3],
    }


# ─────────────────────────────────────────────────────────────
# EditAddressDialog
# ─────────────────────────────────────────────────────────────

def test_edit_dialog_has_salon_fields(qt_app):
    dialog = EditAddressDialog(
        address="г. Москва, ул. Складская, д. 8",
        salon_name='ООО "КАР АЦ"', salon_code="JMR-A048",
        salon_inn="7701234567", salon_city="Москва",
    )

    data = dialog.get_data()

    assert data == {
        "address": "г. Москва, ул. Складская, д. 8",
        "date": "",
        "time_window": "",
        "salon_name": 'ООО "КАР АЦ"',
        "salon_code": "JMR-A048",
        "salon_inn": "7701234567",
        "salon_city": "Москва",
    }


def test_edit_dialog_empty_values_are_empty_strings(qt_app):
    dialog = EditAddressDialog()

    assert dialog.get_data() == {
        "address": "", "date": "", "time_window": "",
        "salon_name": "", "salon_code": "", "salon_inn": "", "salon_city": "",
    }


def test_edit_dialog_requires_address(qt_app, quiet_dialogs):
    """Без адреса диалог не закрывается: адрес — ключ уникальности записи."""
    dialog = EditAddressDialog(salon_name='ООО "КАР АЦ"')

    dialog._on_save()

    assert dialog.result() != QDialog.Accepted


def test_edit_dialog_accepts_with_address(qt_app, quiet_dialogs):
    dialog = EditAddressDialog(address="г. Москва, ул. Складская, д. 8")

    dialog._on_save()

    assert dialog.result() == QDialog.Accepted


# ─────────────────────────────────────────────────────────────
# Импорт из Excel
# ─────────────────────────────────────────────────────────────

def _patch_file_dialog(monkeypatch, path):
    """QFileDialog.getOpenFileName возвращает заданный файл."""
    from PyQt5.QtWidgets import QFileDialog

    monkeypatch.setattr(
        QFileDialog, "getOpenFileName",
        staticmethod(lambda *args, **kwargs: (path, "")),
    )


def test_import_reads_columns_by_header(
    qt_app, isolated_db, salon_xlsx, monkeypatch, quiet_dialogs
):
    """Импорт из файла с шапкой раскладывает графы по полям записи."""
    _patch_file_dialog(monkeypatch, salon_xlsx)
    dialog = AddressBookDialog("unloading")
    monkeypatch.setattr(dialog, "_reload_first_page", lambda: None)

    dialog._on_import_excel()

    rows = get_addresses("unloading")
    assert len(rows) == 1
    row = rows[0]
    assert row["salon_code"] == SALON_ROW[0]
    assert row["salon_name"] == SALON_ROW[2]
    assert row["salon_inn"] == SALON_ROW[1]
    assert row["salon_city"] == SALON_ROW[3]
    assert row["address"] == SALON_ROW[4]
    # Контакты и региональный менеджер не импортируются.
    assert "@" not in str(row)
    assert "Менеджеров" not in str(row)


def test_import_falls_back_to_first_column(
    qt_app, isolated_db, plain_xlsx, monkeypatch, quiet_dialogs
):
    """Файл без шапки справочника читается как раньше — по первой колонке."""
    _patch_file_dialog(monkeypatch, plain_xlsx)
    dialog = AddressBookDialog("unloading")
    monkeypatch.setattr(dialog, "_reload_first_page", lambda: None)

    dialog._on_import_excel()

    rows = get_addresses("unloading")
    # Записи полные: адрес есть, поля салона пустые (в файле их не было).
    assert sorted(row["address"] for row in rows) == [
        "г. Москва, ул. Третья, д. 3",
        "г. Москва, ул. Южная, д. 2",
    ]
    assert {row["salon_name"] for row in rows} == {""}


def test_import_two_column_file_fills_salon_name(
    qt_app, isolated_db, two_column_salon_xlsx, monkeypatch, quiet_dialogs
):
    """Файл «Наименование салона» + «Адрес» заполняет обе колонки таблицы."""
    _patch_file_dialog(monkeypatch, two_column_salon_xlsx)
    dialog = AddressBookDialog("unloading")
    monkeypatch.setattr(dialog, "_reload_first_page", lambda: None)

    dialog._on_import_excel()

    rows = get_addresses("unloading")
    assert len(rows) == len(TWO_COLUMN_SALON_ROWS)
    for row in rows:
        assert row["address"], "потерялся адрес"
        assert row["salon_name"], "потерялось наименование"
        assert row["salon_name"].casefold() not in row["address"].casefold()

    # Перечитываем таблицу и проверяем именно колонку «Наименование салона».
    dialog._load_data()
    assert dialog.table.rowCount() == len(TWO_COLUMN_SALON_ROWS)
    names_by_address = {
        dialog.table.item(row, COL_ADDRESS).text():
        dialog.table.item(row, COL_SALON_NAME).text()
        for row in range(dialog.table.rowCount())
    }
    for name, _address, clean in TWO_COLUMN_SALON_ROWS:
        assert names_by_address[clean] == name


def test_import_does_not_take_name_column_as_address(
    qt_app, isolated_db, names_without_addresses_xlsx, monkeypatch, quiet_dialogs
):
    """
    Если адресная графа пуста, запасной путь не заливает наименования.

    Раньше такой файл уходил в _read_first_column и все салоны попадали
    в адреса. Теперь файл с графой «Наименование» запасным путём не читается.
    """
    _patch_file_dialog(monkeypatch, names_without_addresses_xlsx)
    dialog = AddressBookDialog("unloading")
    monkeypatch.setattr(dialog, "_reload_first_page", lambda: None)

    dialog._on_import_excel()

    assert get_addresses("unloading") == []


def test_import_does_not_take_dealer_name_as_address(
    qt_app, isolated_db, dealer_names_only_xlsx, monkeypatch, quiet_dialogs
):
    """
    Файл дилера («Юридическое название» + «Адрес доставки а/м») с пустой
    адресной графой запасным путём не читается: иначе наименования снова
    попали бы в адреса.
    """
    _patch_file_dialog(monkeypatch, dealer_names_only_xlsx)
    dialog = AddressBookDialog("unloading")
    monkeypatch.setattr(dialog, "_reload_first_page", lambda: None)

    dialog._on_import_excel()

    assert get_addresses("unloading") == []


def test_import_cancelled_does_nothing(
    qt_app, isolated_db, salon_xlsx, monkeypatch, quiet_dialogs
):
    """Отмена выбора файла ничего не импортирует."""
    _patch_file_dialog(monkeypatch, "")
    dialog = AddressBookDialog("unloading")
    monkeypatch.setattr(dialog, "_reload_first_page", lambda: None)

    dialog._on_import_excel()

    assert get_addresses("unloading") == []


# ─────────────────────────────────────────────────────────────
# Ширины колонок, подсказки и раскладка (ШАГ FIX-5, уточнено в FIX-6/D)
# ─────────────────────────────────────────────────────────────

#: Длинный адрес салона: в колонке не помещается — нужен для подсказки.
LONG_SALON_ADDRESS = (
    "г. Москва, ул. Перерва, д. 19, стр. 3, въезд со стороны "
    "Курьяновского бульвара, пост охраны № 2"
)

#: Ожидаемые ширины колонок. Адрес — Stretch: его ширину считает Qt,
#: поэтому в ожиданиях его нет.
EXPECTED_WIDTHS = {
    COL_SALON_NAME: 320,
    COL_SALON_CITY: 160,
}


def test_name_and_city_interactive_address_stretch(qt_app, isolated_db):
    """Наименование и город тянутся мышью, адрес занимает остаток ширины."""
    dialog = AddressBookDialog("unloading")
    header = dialog.table.horizontalHeader()

    assert header.sectionResizeMode(COL_SALON_NAME) == QHeaderView.Interactive
    assert header.sectionResizeMode(COL_SALON_CITY) == QHeaderView.Interactive
    assert header.sectionResizeMode(COL_ADDRESS) == QHeaderView.Stretch


def test_column_widths_are_configured(qt_app, isolated_db):
    """Ширины колонок — как задано: Наименование 320, Город 160."""
    dialog = AddressBookDialog("unloading")
    header = dialog.table.horizontalHeader()

    for column, expected in EXPECTED_WIDTHS.items():
        assert header.sectionSize(column) == expected, (
            f"колонка {column}: {header.sectionSize(column)}, ожидалось {expected}"
        )


def test_columns_can_be_resized(qt_app, isolated_db):
    """Колонку можно растянуть и сжать — ниже общего минимума не пустит."""
    dialog = AddressBookDialog("unloading")
    header = dialog.table.horizontalHeader()

    header.resizeSection(COL_SALON_NAME, 420)
    assert header.sectionSize(COL_SALON_NAME) == 420

    header.resizeSection(COL_SALON_NAME, 10)       # ниже минимума не пустит
    assert header.sectionSize(COL_SALON_NAME) == header.minimumSectionSize()


def test_column_minimums_are_applied(qt_app, isolated_db):
    """
    Нижние границы ширин заданы.

    Общий пол (minimumSectionSize) берётся по самой узкой колонке — 120 у
    «Города»: ниже него Qt не даёт сжать ни одну колонку. При настройке
    каждая колонка поднята до своего минимума, поэтому широкие значения
    видны с самого открытия диалога.
    """
    dialog = AddressBookDialog("unloading")
    header = dialog.table.horizontalHeader()

    assert header.minimumSectionSize() == min(COLUMN_MINIMUMS.values()) == 120

    for column, minimum in COLUMN_MINIMUMS.items():
        assert header.sectionSize(column) >= minimum, column


def test_minimum_section_size_protects_columns(qt_app, isolated_db):
    """
    Уже общего минимума колонку не сжать (п. D.4 ТЗ).

    Персональные минимумы выше общего держит настройка таблицы
    (`setup_point_table` + `apply_minimum_widths`); при ручном перетаскивании
    границы Qt не даёт уйти ниже общего пола — это и проверяется.
    """
    dialog = AddressBookDialog("unloading")
    header = dialog.table.horizontalHeader()

    for column in range(dialog.table.columnCount()):
        header.resizeSection(column, 10)
        assert header.sectionSize(column) >= header.minimumSectionSize(), column


def test_widths_persist_between_sessions(qt_app, isolated_db):
    """
    Раскладка колонок переживает перезапуск (QSettings).

    Наименование и город — Interactive, поэтому сохранённая ширина
    применяется к новой таблице как есть — проверяется на наименовании.
    """
    save_address("unloading", SALON_ROW[4], salon_name=SALON_ROW[2])
    first = AddressBookDialog("unloading")
    first.table.horizontalHeader().resizeSection(COL_SALON_NAME, 380)
    first.table._widths_saver.flush()

    saved = stored_widths(first.table, WIDTHS_KEY)
    assert len(saved) == first.table.columnCount()
    assert first.table.property(STORAGE_KEY_PROPERTY) == WIDTHS_KEY

    second = AddressBookDialog("unloading")

    assert second.table.horizontalHeader().sectionSize(COL_SALON_NAME) == 380
    assert [
        second.table.horizontalHeader().sectionSize(column)
        for column in range(second.table.columnCount())
    ] == saved


def test_closing_dialog_saves_widths(qt_app, isolated_db):
    """Раскладка записывается и на закрытии диалога (кнопка «Закрыть»)."""
    dialog = AddressBookDialog("unloading")
    header = dialog.table.horizontalHeader()

    dialog.reject()

    assert stored_widths(dialog.table, WIDTHS_KEY) == [
        header.sectionSize(column)
        for column in range(dialog.table.columnCount())
    ]


def test_tooltip_on_address(qt_app, isolated_db):
    """Наведение на длинный адрес показывает его целиком."""
    save_address("unloading", LONG_SALON_ADDRESS, salon_name=SALON_ROW[2])
    dialog = AddressBookDialog("unloading")
    table = dialog.table
    assert table.item(0, COL_ADDRESS).text() == LONG_SALON_ADDRESS

    table.itemEntered.emit(table.item(0, COL_ADDRESS))

    assert table.item(0, COL_ADDRESS).toolTip() == LONG_SALON_ADDRESS


def test_tooltip_on_salon_name(qt_app, isolated_db):
    """Наименование салона тоже видно целиком, а пустая ячейка — без подсказки."""
    save_address(
        "unloading", SALON_ROW[4],
        salon_name="ООО «Очень длинное наименование салона для проверки»",
    )
    dialog = AddressBookDialog("unloading")
    table = dialog.table

    table.itemEntered.emit(table.item(0, COL_SALON_NAME))
    table.itemEntered.emit(table.item(0, COL_SALON_CITY))

    assert table.item(0, COL_SALON_NAME).toolTip() == (
        "ООО «Очень длинное наименование салона для проверки»"
    )
    assert table.item(0, COL_SALON_CITY).toolTip() == ""

# ─────────────────────────────────────────────────────────────
# Проверка справочника (шаг 04.12.2026)
# ─────────────────────────────────────────────────────────────

def test_audit_button_opens_audit_dialog(qt_app, isolated_db, monkeypatch):
    """Кнопка «Проверить справочник» открывает окно проверки (только чтение)."""
    opened = []

    class _AuditStub:
        """Заглушка окна проверки: запоминает, что её открыли."""

        def __init__(self, parent=None):
            opened.append(parent)

        def exec_(self):
            return 0

    monkeypatch.setattr(
        "ui.address_book_audit_dialog.AddressBookAuditDialog", _AuditStub
    )
    dialog = AddressBookDialog("unloading")

    assert dialog.btn_audit.isEnabled()
    dialog.btn_audit.click()

    assert len(opened) == 1, "окно проверки справочника не открыто"
