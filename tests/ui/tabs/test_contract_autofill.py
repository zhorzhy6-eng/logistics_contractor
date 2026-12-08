#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Вкладка «Договор»: автозаполнение от точек и понятные подписи (08.12.2026).

Повод — разбор вкладки по критерию «удобство и интуитивная понятность».
Три «тупика», которые оператор проходил руками:

1. маршрут печатается в договоре и попадает в имя папки, но вводился
   текстом, хотя рядом лежат те же города в точках; без него «Создать
   договор» выдавал ошибку «Не заполнен маршрут перевозки» (в рабочей базе
   маршрут пуст у 121 договора из 122);
2. плановые даты печатаются всегда, но по умолчанию стояли «сегодня» и
   «сегодня + 3» — дата рейса в договоре расходилась с реальной;
3. у предоплаты было два равноправных поля (₽ и %) без указания, какое
   главное; подписи денег не говорили, где итог с НДС, а где расчёт.

Что проверяется здесь:

* маршрут собирается по городам точек, ручной ввод не перетирается,
  кнопка «По точкам» пересобирает его принудительно;
* плановые даты берутся из первой погрузки и последней выгрузки, ручная
  дата остаётся, а пометка говорит, откуда значение;
* номер договора не меняется при очистке вкладки, кнопка «Новый» его
  перегенерирует;
* дата и время точки приводятся к одному виду;
* у предоплаты видно одно поле, второе пересчитывается;
* Delete удаляет строку точки;
* подсказки под пустыми таблицами и строка «Осталось: …» в статус-баре.

Qt — offscreen, база — временная (`isolated_db`).
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QEvent, Qt  # noqa: E402
from PyQt5.QtGui import QKeyEvent  # noqa: E402
from PyQt5.QtWidgets import (  # noqa: E402
    QApplication, QLabel, QTabWidget, QTableWidgetItem,
)

import pytest  # noqa: E402

from ui.main_window.layout import LayoutMixin  # noqa: E402
from ui.tabs.contract_tab import (  # noqa: E402
    COL_ADDRESS, COL_DATE, COL_TIME, ContractTab,
)

#: Адреса с маркерами населённых пунктов — как в реальных заявках.
LOADING_ADDRESS = "183052, г. Мурманск, пр. Кольский, д. 53"
UNLOADING_ADDRESS = "г. Пятигорск, Бештаугорское шоссе, 17"


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def tab(qapp, isolated_db) -> ContractTab:
    return ContractTab()


def _fill_points(tab, loading=LOADING_ADDRESS, unloading=UNLOADING_ADDRESS,
                 loading_date="", unloading_date=""):
    """Заполняет по одной точке — как оператор: адрес, затем даты."""
    tab.loadings_table.setItem(0, COL_ADDRESS, QTableWidgetItem(loading))
    tab.loadings_table.setItem(0, COL_DATE, QTableWidgetItem(loading_date))
    tab.unloadings_table.setItem(0, COL_ADDRESS, QTableWidgetItem(unloading))
    tab.unloadings_table.setItem(0, COL_DATE, QTableWidgetItem(unloading_date))


# ─────────────────────────────────────────────────────────────
# 1. Маршрут из точек
# ─────────────────────────────────────────────────────────────

def test_route_is_built_from_points(tab):
    """Заполнил адреса — маршрут появился сам, ошибки при создании не будет."""
    _fill_points(tab)

    assert tab.route.text() == "Мурманск - Пятигорск"
    assert tab.get_data()["route"] == "Мурманск - Пятигорск"


def test_route_follows_points_while_auto(tab):
    """Пока маршрут не правили руками, он обновляется вслед за точками."""
    _fill_points(tab)
    assert tab.route.text() == "Мурманск - Пятигорск"

    tab.unloadings_table.item(0, COL_ADDRESS).setText(
        "г. Краснодар, ул. Северная, 490"
    )

    assert tab.route.text() == "Мурманск - Краснодар"


def test_manual_route_is_not_overwritten(tab):
    """Маршрут, набранный руками, автозаполнение не трогает."""
    tab.route.setText("Свой маршрут через склад")
    tab._on_route_edited(tab.route.text())

    _fill_points(tab)

    assert tab.route.text() == "Свой маршрут через склад"


def test_route_button_rebuilds_manual_route(tab):
    """Кнопка «По точкам» возвращает маршрут из точек и после ручного ввода."""
    _fill_points(tab)
    tab.route.setText("Что-то своё")
    tab._on_route_edited(tab.route.text())

    tab.btn_route_from_points.click()

    assert tab.route.text() == "Мурманск - Пятигорск"


def test_route_survives_without_points(tab):
    """Точек нет — маршрут пуст, а не «Москва» наугад."""
    assert tab.route.text() == ""
    assert tab.get_data()["route"] == ""


# ─────────────────────────────────────────────────────────────
# 2. Плановые даты из точек
# ─────────────────────────────────────────────────────────────

def test_plan_loading_date_comes_from_first_loading(tab):
    """Плановая подача — дата первой погрузки, а не «сегодня»."""
    _fill_points(tab, loading_date="05.12.2026", unloading_date="09.12.2026")

    assert tab.loading_plan_date.date().toString("dd.MM.yyyy") == "05.12.2026"
    assert "погрузки" in tab.plan_loading_note.text()
    assert tab.get_data()["loading_plan_date"] == "2026-12-05"


def test_plan_unloading_date_comes_from_last_unloading(tab):
    """Плановая выгрузка — дата последней выгрузки."""
    tab.unloadings_table.setItem(0, COL_ADDRESS, QTableWidgetItem(UNLOADING_ADDRESS))
    tab.unloadings_table.setItem(0, COL_DATE, QTableWidgetItem("10.12.2026"))
    row = tab.unloadings_table.rowCount()
    tab.unloadings_table.insertRow(row)
    tab.unloadings_table.setItem(row, COL_ADDRESS, QTableWidgetItem(
        "г. Липецк, ул. Вторая, 2"
    ))
    tab.unloadings_table.setItem(row, COL_DATE, QTableWidgetItem("12.12.2026"))

    assert tab.unloading_plan_date.date().toString("dd.MM.yyyy") == "12.12.2026"
    assert "выгрузки" in tab.plan_unloading_note.text()


def test_manual_plan_date_is_kept(tab):
    """Дата, поставленная руками, автозаполнение не перетирает."""
    from PyQt5.QtCore import QDate

    tab.loading_plan_date.setDate(QDate(2026, 12, 20))
    _fill_points(tab, loading_date="05.12.2026")

    assert tab.loading_plan_date.date().toString("dd.MM.yyyy") == "20.12.2026"
    assert tab.plan_loading_note.text() == "дата задана вручную"


def test_plan_note_says_date_missing(tab):
    """В точках есть адрес, но нет даты — поле не выдумываем, а предупреждаем."""
    _fill_points(tab)

    assert "проверьте" in tab.plan_loading_note.text()
    assert "проверьте" in tab.plan_unloading_note.text()


# ─────────────────────────────────────────────────────────────
# 3. Номер договора
# ─────────────────────────────────────────────────────────────

def test_clear_keeps_contract_number(tab):
    """Очистка вкладки номер НЕ меняет: тот же договор перезаполняют заново."""
    number = tab.number.text()
    assert number

    tab.clear()

    assert tab.number.text() == number


def test_new_number_button_regenerates(tab, monkeypatch):
    """Кнопка «Новый» вызывает генерацию и меняет поле."""
    generated = []
    monkeypatch.setattr(
        tab, "_generate_contract_number",
        lambda: generated.append(True) or tab.number.setText("01012027-77"),
    )

    tab.btn_new_number.click()

    assert generated == [True]
    assert tab.number.text() == "01012027-77"


# ─────────────────────────────────────────────────────────────
# 4. Дата и время точки — один вид
# ─────────────────────────────────────────────────────────────

def test_point_date_is_normalized(tab):
    """«8.12.2026» → «08.12.2026»: формат в договоре и базе один."""
    tab.loadings_table.setItem(0, COL_DATE, QTableWidgetItem("8.12.2026"))

    assert tab.loadings_table.item(0, COL_DATE).text() == "08.12.2026"


def test_point_time_is_normalized(tab):
    """Окно времени приводится к «ЧЧ:ММ-ЧЧ:ММ», лишние пробелы уходят."""
    tab.loadings_table.setItem(0, COL_TIME, QTableWidgetItem("8:00 - 20:00"))

    assert tab.loadings_table.item(0, COL_TIME).text() == "08:00-20:00"


def test_unparsed_point_date_is_kept(tab):
    """Неразобранный текст не стирается: об этом скажет валидатор."""
    tab.loadings_table.setItem(0, COL_DATE, QTableWidgetItem("после обеда"))

    assert tab.loadings_table.item(0, COL_DATE).text() == "после обеда"


# ─────────────────────────────────────────────────────────────
# 5. Предоплата: одно поле, второй режим считается
# ─────────────────────────────────────────────────────────────

def test_prepayment_shows_one_field(tab):
    """На экране одно поле предоплаты: режим выбирает переключатель."""
    # Вкладка в тесте не показана, поэтому проверяется «не спрятано ли»
    # (isHidden), а не фактическая видимость на экране.
    assert tab.prepayment_amount.isHidden() is False
    assert tab.prepayment_percent.isHidden() is True

    tab.prepayment_mode.setCurrentIndex(
        tab.prepayment_mode.findData("percent")
    )

    assert tab.prepayment_amount.isHidden() is True
    assert tab.prepayment_percent.isHidden() is False


def test_prepayment_percent_mode_computes_amount(tab):
    """Процент 30 от 100 000 ₽ → сумма предоплаты 30 000 ₽."""
    tab.price_input.setValue(100000.0)
    tab.prepayment_mode.setCurrentIndex(
        tab.prepayment_mode.findData("percent")
    )
    tab.prepayment_percent.setValue(30.0)

    data = tab.get_data()

    assert data["prepayment_percent"] == pytest.approx(30.0)
    assert data["prepayment_amount"] == pytest.approx(30000.0)
    assert tab.prepayment_amount.value() == pytest.approx(30000.0)


# ─────────────────────────────────────────────────────────────
# 6. Удаление точки клавишей
# ─────────────────────────────────────────────────────────────

def test_delete_key_removes_point_row(tab):
    """Delete в таблице удаляет выбранную строку (кнопка осталась, но клавиша
    привычнее)."""
    tab.loadings_table.insertRow(1)
    tab.loadings_table.setCurrentCell(0, COL_ADDRESS)
    rows_before = tab.loadings_table.rowCount()

    handled = tab.eventFilter(
        tab.loadings_table,
        QKeyEvent(QEvent.KeyPress, Qt.Key_Delete, Qt.NoModifier),
    )

    assert handled is True
    assert tab.loadings_table.rowCount() == rows_before - 1


# ─────────────────────────────────────────────────────────────
# 7. Подсказки и статус-бар
# ─────────────────────────────────────────────────────────────

def test_points_hint_is_visible_until_point_added(tab):
    """Подсказка «что вводить» видна, пока точек нет, и исчезает потом."""
    assert tab.loadings_hint.isVisibleTo(tab) is True

    _fill_points(tab)

    assert tab.loadings_hint.isVisibleTo(tab) is False


def test_status_hint_lists_what_is_missing(tab):
    """Пустая вкладка говорит, чего не хватает, а не «Заполнено 8 из 28»."""
    hint = tab.status_hint()

    assert hint.startswith("Осталось:")
    assert "маршрут" in hint
    assert "стоимость" in hint


def test_status_hint_ready_when_filled(tab):
    """Всё нужное заполнено — «Готово к созданию»."""
    _fill_points(tab, loading_date="05.12.2026", unloading_date="09.12.2026")
    tab.price_input.setValue(100000.0)

    assert tab.status_hint() == "Готово к созданию"


class _WindowStub:
    """Минимум для `LayoutMixin._refresh_status_fields`: вкладки и подпись."""

    def __init__(self, tab: ContractTab):
        self.tabs = QTabWidget()
        self.tabs.addTab(tab, "Договор")
        self._status_fields_label = QLabel()


def test_status_bar_uses_tab_hint(qapp, isolated_db):
    """Статус-бар окна показывает подсказку вкладки, если она есть."""
    tab = ContractTab()
    window = _WindowStub(tab)

    LayoutMixin._refresh_status_fields(window)

    assert window._status_fields_label.text().startswith("Осталось:")
