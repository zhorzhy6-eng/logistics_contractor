"""Поведение плановых дат и времени в условиях договора."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QPoint, QPointF, Qt, QDate, QTime
from PyQt5.QtGui import QWheelEvent
from PyQt5.QtWidgets import QApplication, QGroupBox

from ui import theme
from ui.tabs.contract_tab import ContractTab


def wheel_event():
    return QWheelEvent(
        QPointF(5, 5), QPointF(5, 5), QPoint(), QPoint(0, 120),
        Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False,
    )


def group_titles(tab) -> list:
    """Заголовки блоков вкладки в порядке на экране (сверху вниз)."""
    content = tab._scroll_area.widget()
    layout = content.layout()
    titles = []
    for index in range(layout.count()):
        item = layout.itemAt(index)
        widget = item.widget() if item is not None else None
        if isinstance(widget, QGroupBox):
            titles.append(widget.title())
    return titles


# ─────────────────────────────────────────────────────────────
# Место блока на экране (11.12.2026, задание оператора)
# ─────────────────────────────────────────────────────────────
def test_plan_dates_stand_right_under_main_conditions():
    """
    «Плановые даты» — сразу ПОД «Основные условия», то есть под заказчиком.

    Задание оператора 11.12.2026: эти даты печатаются в договоре и
    проверяются вместе с заказчиком, а не после длинной таблицы точек
    маршрута.
    """
    app = QApplication.instance() or QApplication([])
    tab = ContractTab()

    titles = group_titles(tab)
    main_index = titles.index("Основные условия")
    plan_index = titles.index("Плановые даты (печатаются в договоре)")
    route_index = titles.index("Маршрут и погрузка/выгрузка")

    assert plan_index == main_index + 1, titles
    assert route_index > plan_index, titles
    assert app is not None


def test_price_services_stand_right_under_plan_dates():
    """
    «Стоимость услуг» — сразу ПОД «Плановыми датами» (11.12.2026).

    Даты и деньги заполняются вместе; длинная таблица точек маршрута идёт
    ниже и больше не разрывает эту пару. Блок «Особые условия» остаётся
    последним.
    """
    app = QApplication.instance() or QApplication([])
    tab = ContractTab()

    titles = group_titles(tab)
    plan_index = titles.index("Плановые даты (печатаются в договоре)")
    price_index = titles.index("Стоимость услуг")
    route_index = titles.index("Маршрут и погрузка/выгрузка")
    special_index = titles.index("Особые условия")

    assert price_index == plan_index + 1, titles
    assert route_index > price_index, titles
    assert special_index > route_index, titles
    assert app is not None


def test_block_order_on_contract_tab() -> None:
    """Полный порядок блоков на вкладке — как договорились с оператором."""
    app = QApplication.instance() or QApplication([])
    tab = ContractTab()

    assert group_titles(tab) == [
        "Основные условия",
        "Плановые даты (печатаются в договоре)",
        "Стоимость услуг",
        "Маршрут и погрузка/выгрузка",
        "Особые условия",
    ]
    assert app is not None


def test_customer_field_is_above_plan_dates_inside_its_group():
    """Внутри «Основных условий» заказчик — последняя строка перед датами."""
    app = QApplication.instance() or QApplication([])
    tab = ContractTab()

    main_group = None
    content = tab._scroll_area.widget()
    layout = content.layout()
    for index in range(layout.count()):
        item = layout.itemAt(index)
        widget = item.widget() if item is not None else None
        if isinstance(widget, QGroupBox) and widget.title() == "Основные условия":
            main_group = widget
            break
    assert main_group is not None

    form = main_group.layout()
    row, role = form.getWidgetPosition(tab.customer_box)
    assert row >= 0, "заказчик не найден в «Основных условиях»"
    assert row == form.rowCount() - 1, (row, form.rowCount())
    assert app is not None


def test_plan_fields_have_calendar_and_ignore_mouse_wheel():
    app = QApplication.instance() or QApplication([])
    tab = ContractTab()

    for field in (tab.loading_plan_date, tab.unloading_plan_date):
        assert field.calendarPopup()
        assert field.calendarWidget() is not None
        assert field.styleSheet() == ""
        field.setDate(QDate(2026, 9, 27))
        event = wheel_event()
        field.wheelEvent(event)
        assert not event.isAccepted()
        assert field.date() == QDate(2026, 9, 27)

    for field in (tab.loading_plan_time_from, tab.loading_plan_time_to):
        assert field.styleSheet() == ""
        field.setTime(QTime(8, 30))
        event = wheel_event()
        field.wheelEvent(event)
        assert not event.isAccepted()
        assert field.time() == QTime(8, 30)

    assert app is not None


def test_price_fields_do_not_change_on_wheel_and_use_normal_style():
    app = QApplication.instance() or QApplication([])
    tab = ContractTab()

    # Поля стоимости: форма и ставка НДС — выпадающие списки, стоимость —
    # спинбокс. Ни одно не должно менять значение от прокрутки формы.
    assert tab.entity_type.styleSheet() == ""
    assert tab.vat_rate.styleSheet() == ""
    original_type = tab.entity_type.currentIndex()
    original_rate = tab.vat_rate.currentIndex()
    original_price = tab.price_input.value()

    for field in (tab.entity_type, tab.vat_rate, tab.price_input):
        event = wheel_event()
        field.wheelEvent(event)
        assert not event.isAccepted()

    assert tab.entity_type.currentIndex() == original_type
    assert tab.vat_rate.currentIndex() == original_rate
    assert tab.price_input.value() == original_price

    # Переключение формы и ставки не навешивает на них «заблокированный» стиль.
    tab.entity_type.setCurrentIndex(1)
    tab.entity_type.setCurrentIndex(0)
    tab.vat_rate.setCurrentIndex(tab.vat_rate.count() - 1)
    tab.vat_rate.setCurrentIndex(0)
    assert tab.entity_type.styleSheet() == ""
    assert tab.vat_rate.styleSheet() == ""
    assert app is not None


def test_recognition_area_and_removal_buttons_are_visible():
    app = QApplication.instance() or QApplication([])
    tab = ContractTab()

    assert tab.recognition_panel.text_edit.minimumHeight() >= 160
    assert tab.btn_add_loading.objectName() == "secondary"
    # Удаление строки — иконка корзины (08.12.2026): редкое действие больше
    # не занимает треть ширины панели рядом с частыми кнопками.
    assert tab.btn_remove_loading.objectName() == "ghost"
    assert not tab.btn_remove_loading.text()
    assert "Delete" in tab.btn_remove_loading.toolTip()
    assert tab.btn_add_unloading.objectName() == "secondary"
    assert tab.btn_remove_unloading.objectName() == "ghost"
    assert "Delete" in tab.btn_remove_unloading.toolTip()
    assert app is not None


def test_multiline_fields_keep_readable_height_with_application_theme():
    app = QApplication.instance() or QApplication([])
    previous_stylesheet = app.styleSheet()
    app.setStyle("Fusion")
    theme.apply_theme(app)
    try:
        tab = ContractTab()
        tab.resize(1200, 900)
        tab.show()
        app.processEvents()

        assert tab.recognition_panel.text_edit.height() >= 160
        assert tab.special_conditions.height() == 200
        assert tab.special_conditions.viewport().height() > 150
        tab.close()
    finally:
        app.setStyleSheet(previous_stylesheet)
