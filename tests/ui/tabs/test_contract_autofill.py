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
    QAbstractItemView, QApplication, QLabel, QTabWidget, QTableWidgetItem,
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


def test_route_button_keeps_manual_text_without_cities(tab):
    """
    Точек с городами нет — кнопка «По точкам» не стирает введённый маршрут.
    """
    tab.route.setText("Мой маршрут")
    tab._on_route_edited(tab.route.text())
    tab.loadings_table.setItem(0, COL_ADDRESS, QTableWidgetItem("Склад №1"))

    tab.btn_route_from_points.click()

    assert tab.route.text() == "Мой маршрут"


def test_route_survives_without_points(tab):
    """Точек нет — маршрут пуст, а не «Москва» наугад."""
    assert tab.route.text() == ""
    assert tab.get_data()["route"] == ""


def test_cleared_route_is_not_silently_restored(tab):
    """
    Оператор очистил маршрут — в данные уходит пусто, а не собранный текст.

    Иначе в договор попадал бы маршрут, которого оператор не видел, а статус
    «Осталось: …» про него молчал (ревью 08.12.2026).
    """
    _fill_points(tab)
    tab.route.clear()
    tab._on_route_edited("")

    assert tab.get_data()["route"] == ""
    assert "маршрут" in tab.status_hint()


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

    # Дата заведомо отличается от сегодняшней: иначе setDate не шлёт
    # dateChanged (поле уже стоит на «сегодня»), и тест ломается в тот день,
    # когда зашитое «20.12.2026» само становится сегодняшним числом.
    manual = QDate.currentDate().addDays(1)
    tab.loading_plan_date.setDate(manual)
    _fill_points(tab, loading_date="05.12.2026")

    assert tab.loading_plan_date.date() == manual
    assert tab.plan_loading_note.text() == "дата задана вручную"


def test_plan_note_says_date_missing(tab):
    """В точках есть адрес, но нет даты — поле не выдумываем, а предупреждаем."""
    _fill_points(tab)

    assert "проверьте" in tab.plan_loading_note.text()
    assert "проверьте" in tab.plan_unloading_note.text()


# ─────────────────────────────────────────────────────────────
# 3. Номер договора
# ─────────────────────────────────────────────────────────────

def test_clear_generates_new_number(tab, monkeypatch):
    """
    Очистка вкладки даёт НОВЫЙ номер: начинается другой договор.

    Иначе второй договор того же дня получил бы тот же номер и дату, а журнал
    считает такую пару дублем (JOURNAL-1) и при чистке слил бы две настоящие
    записи в одну (ревью 08.12.2026).
    """
    number = tab.number.text()
    assert number
    monkeypatch.setattr(
        tab, "_generate_contract_number",
        lambda: tab.number.setText("01012027-99"),
    )

    tab.clear()

    assert tab.number.text() == "01012027-99"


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


def test_date_in_time_column_is_not_turned_into_time(tab):
    """
    «08.12.2026» в колонке «Время» остаётся датой.

    Раньше нормализатор считал точку разделителем времени и делал
    «08:12.2026» — молча портил введённое (ревью 08.12.2026).
    """
    tab.loadings_table.setItem(0, COL_TIME, QTableWidgetItem("08.12.2026"))

    assert tab.loadings_table.item(0, COL_TIME).text() == "08.12.2026"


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


def test_prepayment_mode_is_restored_from_data(tab):
    """
    Режим предоплаты восстанавливается из данных, а не угадывается.

    Оператор вводил сумму — после «Открыть в форме» должно быть видно поле
    суммы, даже если процент пересчитан и больше нуля (ревью 08.12.2026).
    """
    tab.fill_data({
        "prepayment_amount": 30000.0,
        "prepayment_percent": 30.0,
        "prepayment_mode": "amount",
    })

    assert tab.prepayment_mode.currentData() == "amount"
    assert tab.prepayment_amount.isHidden() is False
    assert tab.prepayment_percent.isHidden() is True
    assert tab.get_data()["prepayment_mode"] == "amount"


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


def test_backspace_does_not_delete_row(tab):
    """Backspace — «стереть текст», а не «удалить точку»."""
    rows_before = tab.loadings_table.rowCount()

    handled = tab.eventFilter(
        tab.loadings_table,
        QKeyEvent(QEvent.KeyPress, Qt.Key_Backspace, Qt.NoModifier),
    )

    assert handled is False
    assert tab.loadings_table.rowCount() == rows_before


def test_delete_key_is_ignored_while_editing_cell(tab, monkeypatch):
    """Пока ячейка редактируется, Delete работает по тексту, а не по строке."""
    tab.loadings_table.insertRow(1)
    rows_before = tab.loadings_table.rowCount()
    # Состояние «редактор открыт» подменяем на уровне Python-помощника:
    # трогать C++ метод QAbstractItemView.state нельзя — процесс падает.
    monkeypatch.setattr(tab, "_points_table_is_editing", lambda table: True)

    handled = tab.eventFilter(
        tab.loadings_table,
        QKeyEvent(QEvent.KeyPress, Qt.Key_Delete, Qt.NoModifier),
    )

    assert handled is False
    assert tab.loadings_table.rowCount() == rows_before


def test_event_filter_is_installed_on_point_tables(tab):
    """
    Фильтр клавиш установлен на обеих таблицах, иначе Delete не дойдёт.

    Проверяется доставкой события: если фильтра нет, sendEvent не удалит
    строку (QTableWidget сам Delete не обрабатывает).
    """
    for table, fill in (
        (tab.loadings_table, _fill_points),
        (tab.unloadings_table, _fill_points),
    ):
        table.insertRow(table.rowCount())
        table.setCurrentCell(0, COL_ADDRESS)
        rows_before = table.rowCount()

        QApplication.sendEvent(
            table, QKeyEvent(QEvent.KeyPress, Qt.Key_Delete, Qt.NoModifier)
        )

        assert table.rowCount() == rows_before - 1, "фильтр Delete не установлен"


# ─────────────────────────────────────────────────────────────
# 7. Высота таблиц точек и колесо мыши
# ─────────────────────────────────────────────────────────────

def test_points_table_grows_with_rows(tab):
    """
    Таблица точек растёт под число строк — без внутренней прокрутки.

    Оператор просил: «добавляю 3 места погрузки — пусть расширяется».
    """
    tab.loadings_table.removeRow(0)
    one_row = tab.loadings_table.minimumHeight()
    for _ in range(3):
        row = tab.loadings_table.rowCount()
        tab.loadings_table.insertRow(row)
        tab.loadings_table.setItem(row, COL_ADDRESS, QTableWidgetItem(
            f"г. Москва, ул. Тестовая, {row + 1}"
        ))
        tab._refresh_auto_fields()

    grown = tab.loadings_table.minimumHeight()

    assert grown > one_row, "таблица не выросла"
    assert grown == tab.loadings_table.maximumHeight(), "высота не фиксирована"
    assert tab.loadings_table.verticalScrollBar().maximum() == 0 or grown >= 120


def test_points_table_height_is_capped(tab):
    """Больше десяти строк не бывает, выше предела таблица не растёт."""
    from ui.tabs.contract_tab import POINT_TABLE_MAX_HEIGHT

    for row in range(9):
        tab.loadings_table.insertRow(tab.loadings_table.rowCount())
    tab._refresh_auto_fields()

    assert tab.loadings_table.minimumHeight() <= POINT_TABLE_MAX_HEIGHT


def test_wheel_over_short_table_scrolls_page(tab):
    """
    Колесо над таблицей без своей прокрутки уходит странице, а не «съедается».

    Иначе вкладка стоит на месте, пока таблица прокручивается внутри себя.
    """
    from PyQt5.QtCore import QPoint, QPointF
    from PyQt5.QtGui import QWheelEvent

    event = QWheelEvent(
        QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, -120),
        Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False,
    )

    handled = tab.eventFilter(tab.loadings_table, event)

    assert handled is True


# ─────────────────────────────────────────────────────────────
# 8. Подсказки и статус-бар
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


class _VehiclesStub:
    """Заглушка вкладки «Перевозимые авто»: только `get_data`."""

    def __init__(self, vehicles):
        self._vehicles = list(vehicles)

    def get_data(self):
        return list(self._vehicles)


class _WindowStub(LayoutMixin):
    """
    Минимум для `_refresh_status_fields`: вкладки и подпись.

    Наследуется от LayoutMixin, потому что метод зовёт и свой
    `_add_window_missing` — без миксина в заглушке его нет.
    """

    def __init__(self, tab: ContractTab, vehicles=()):
        self.tabs = QTabWidget()
        self.tabs.addTab(tab, "Договор")
        self.contract_tab = tab
        self.vehicles_tab = _VehiclesStub(vehicles)
        self._status_fields_label = QLabel()


def test_status_bar_uses_tab_hint(qapp, isolated_db):
    """Статус-бар окна показывает подсказку вкладки, если она есть."""
    tab = ContractTab()
    window = _WindowStub(tab)

    LayoutMixin._refresh_status_fields(window)

    assert window._status_fields_label.text().startswith("Осталось:")


def test_status_bar_lists_missing_vehicles(qapp, isolated_db):
    """
    Без машин статус «Готово» не показывается.

    «Добавьте хотя бы одно транспортное средство» — ошибка общего валидатора,
    но живёт она на другой вкладке, поэтому список дополняет окно.
    """
    tab = ContractTab()
    _fill_points(tab, loading_date="05.12.2026", unloading_date="09.12.2026")
    tab.price_input.setValue(100000.0)
    assert tab.status_hint() == "Готово к созданию"

    window = _WindowStub(tab, vehicles=[])
    LayoutMixin._refresh_status_fields(window)
    assert "машины" in window._status_fields_label.text()

    window.vehicles_tab = _VehiclesStub([{"vin": "X" * 17}])
    LayoutMixin._refresh_status_fields(window)
    assert window._status_fields_label.text() == "Готово к созданию"


def test_status_bar_does_not_require_payment_days(qapp, isolated_db):
    """Срок оплаты — предупреждение валидатора, а не препятствие печати."""
    tab = ContractTab()
    _fill_points(tab, loading_date="05.12.2026", unloading_date="09.12.2026")
    tab.price_input.setValue(100000.0)
    tab.payment_days.setText("")

    assert "срок" not in tab.status_hint().lower()
