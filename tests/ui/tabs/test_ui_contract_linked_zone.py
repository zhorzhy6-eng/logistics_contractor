#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Зона «Зеркало с китайцами» в блоке «Стоимость услуг» (задача 4, 19.12.2026).

Окно «Создание договора» переехало в блок «Стоимость услуг»: слева — договор
с перевозчиком, справа — карточки зеркал. Зеркал может быть несколько
(например, Джитуры и Гаки), поэтому это список, а не радиокнопки.

Что проверяется здесь (сама вкладка и виджет, без главного окна):
  * две колонки в «Стоимости услуг», прежние поля слева не поехали;
  * пустое состояние и недоступность зеркала без клиентских типов;
  * добавление карточки кнопкой, значения по умолчанию — из договора слева;
  * «как слева»: форма, НДС и сумма следуют за левыми полями, пока оператор
    не поправил их в карточке;
  * удаление, перенумерация, лимит карточек, очистка вкладки;
  * проверка неполной карточки (сумма 0) и фокус в проблемное поле;
  * колесо мыши не меняет значения в карточках.

Поток «Создать договор» с несколькими зеркалами — в
`tests/ui/main_window/test_contract_pair_creation.py`.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt5.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PyQt5.QtGui import QWheelEvent  # noqa: E402
from PyQt5.QtTest import QSignalSpy  # noqa: E402
from PyQt5.QtWidgets import (  # noqa: E402
    QApplication, QHBoxLayout, QLabel, QRadioButton,
)

from core.vat import ENTITY_TYPES, VAT_RATES  # noqa: E402
from ui.tabs.contract_tab import ContractTab  # noqa: E402
from ui.widgets.linked_contracts import (  # noqa: E402
    ADD_BUTTON_TEXT, CARRIER_SECTION_TITLE, MAX_MIRRORS, MIRROR_EMPTY_HINT,
    MIRROR_HINT, MIRROR_SECTION_TITLE, MIRROR_UNAVAILABLE_HINT,
    LinkedContractChoice, LinkedContractRow, LinkedContractsPanel,
)

#: Цели зеркала — как их отдал бы менеджер окон (ключ, подпись).
TITLES = (("formika", "Формика"), ("logistiks_rus", "Логистикс Рус"))


@pytest.fixture
def tab(qt_app):
    """Вкладка с доступными целями зеркала; убирается после теста."""
    widget = ContractTab()
    widget.set_linked_target_titles(TITLES)
    yield widget
    widget.deleteLater()


def _all_label_texts(widget) -> list:
    return [label.text() for label in widget.findChildren(QLabel)]


# ─────────────────────────────────────────────────────────────
# Разметка: две колонки в «Стоимости услуг»
# ─────────────────────────────────────────────────────────────

def test_price_zone_is_two_columns(tab):
    """«Стоимость услуг» — горизонтальная раскладка: договор слева, зеркало справа."""
    assert tab.price_group.title() == "Стоимость услуг"
    assert isinstance(tab.price_group.layout(), QHBoxLayout)
    assert tab.price_group.layout().count() == 2

    texts = _all_label_texts(tab.price_group)
    assert CARRIER_SECTION_TITLE in texts
    assert MIRROR_SECTION_TITLE in texts
    assert MIRROR_HINT in texts
    assert tab.linked_panel in tab.price_group.findChildren(LinkedContractsPanel)


def test_carrier_fields_stay_on_the_left(tab):
    """Прежние поля договора с перевозчиком — в левой форме, в прежнем порядке."""
    labels = [
        tab.price_form.itemAt(row, tab.price_form.LabelRole).widget().text()
        for row in range(tab.price_form.rowCount())
    ]
    assert labels == [
        "Форма (бланк)",
        "Ставка НДС",
        "Стоимость (итог с НДС) *",
        "НДС в том числе",
        "Без НДС (расчёт)",
        "Оплата в течение, дней *",
        "Предоплата",
    ]


def test_no_radio_buttons_in_price_zone(tab):
    """Зеркало — список карточек, а не радиокнопки «одно из»."""
    assert tab.price_group.findChildren(QRadioButton) == []


def test_mirror_zone_starts_empty_and_explains(tab):
    """Пока зеркал нет — пустое состояние и понятная подсказка."""
    panel = tab.linked_panel
    assert panel.rows == []
    assert tab.linked_choices() == []
    assert panel.empty_label.isHidden() is False
    assert MIRROR_EMPTY_HINT in panel.empty_label.text()
    assert panel.add_button.isEnabled() is True
    assert panel.add_button.text() == ADD_BUTTON_TEXT


def test_without_targets_add_button_is_disabled():
    """Клиентских типов нет — зеркало недоступно, кнопка выключена."""
    widget = ContractTab()
    try:
        panel = widget.linked_panel
        assert panel.target_titles() == []
        assert panel.add_button.isEnabled() is False
        assert MIRROR_UNAVAILABLE_HINT in panel.empty_label.text()
        assert panel.add_row() is None
        # Цели появились (менеджер окон зарегистрирован) — кнопка включилась.
        widget.set_linked_target_titles(TITLES)
        assert panel.add_button.isEnabled() is True
        assert MIRROR_EMPTY_HINT in panel.empty_label.text()
    finally:
        widget.deleteLater()


# ─────────────────────────────────────────────────────────────
# Добавление карточки и значения по умолчанию
# ─────────────────────────────────────────────────────────────

def test_add_button_adds_mirror_with_left_defaults(tab):
    """Карточка наследует форму, НДС и сумму договора слева."""
    tab.entity_type.setCurrentText("ИП")
    tab.vat_rate.setCurrentText("Без НДС")
    tab.price_input.setValue(250000)

    tab.linked_panel.add_button.click()

    panel = tab.linked_panel
    assert len(panel.rows) == 1
    row = panel.rows[0]
    assert row.title() == "Зеркало 1"
    assert row.selected_target() == "formika"
    assert row.entity_combo.currentText() == "ИП"
    assert row.vat_combo.currentText() == "Без НДС"
    assert row.amount.value() == pytest.approx(250000.0)
    assert panel.empty_label.isHidden() is True
    assert tab.linked_choices() == [
        LinkedContractChoice("formika", 250000.0, "ИП", "Без НДС")
    ]


def test_added_rows_get_next_free_target_then_repeat_first(tab):
    """Вторая карточка берёт ещё не занятый тип, третья — снова первый."""
    panel = tab.linked_panel
    panel.add_button.click()
    panel.add_button.click()
    panel.add_button.click()

    assert [row.selected_target() for row in panel.rows] == [
        "formika", "logistiks_rus", "formika",
    ]
    assert [row.title() for row in panel.rows] == [
        "Зеркало 1", "Зеркало 2", "Зеркало 3",
    ]


def test_target_combo_and_field_lists(tab):
    """Списки типов, форм и ставок — из ядра; колесо мыши значения не меняет."""
    tab.linked_panel.add_button.click()
    row = tab.linked_panel.rows[0]

    assert [row.target_combo.itemText(i) for i in range(row.target_combo.count())] == [
        "Формика", "Логистикс Рус",
    ]
    assert [row.entity_combo.itemText(i) for i in range(row.entity_combo.count())] == list(
        ENTITY_TYPES
    )
    assert [row.vat_combo.itemText(i) for i in range(row.vat_combo.count())] == list(
        VAT_RATES
    )

    def wheel_event():
        return QWheelEvent(
            QPointF(5, 5), QPointF(5, 5), QPoint(), QPoint(0, 120),
            Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False,
        )

    before = (row.selected_target(), row.entity_combo.currentText(),
              row.vat_combo.currentText(), row.amount.value())
    for field in (row.target_combo, row.entity_combo, row.vat_combo, row.amount):
        event = wheel_event()
        field.wheelEvent(event)
        assert not event.isAccepted()
    after = (row.selected_target(), row.entity_combo.currentText(),
             row.vat_combo.currentText(), row.amount.value())
    assert after == before


# ─────────────────────────────────────────────────────────────
# «Как слева»: поля следуют за договором, пока их не поправили
# ─────────────────────────────────────────────────────────────

def test_fields_follow_left_until_operator_edits_them(tab):
    """Сумма, форма и НДС слева обновляют нетронутые поля карточки."""
    tab.price_input.setValue(240000)
    tab.linked_panel.add_button.click()
    row = tab.linked_panel.rows[0]

    tab.price_input.setValue(260000)
    assert row.amount.value() == pytest.approx(260000.0)

    tab.vat_rate.setCurrentText("10%")
    assert row.vat_combo.currentText() == "10%"

    tab.entity_type.setCurrentText("ИП")
    assert row.entity_combo.currentText() == "ИП"

    # Оператор поправил сумму — она становится «своей» и за левым не следует.
    row.amount.setValue(200000)
    tab.price_input.setValue(300000)
    assert row.amount.value() == pytest.approx(200000.0)
    # А форму и НДС он не менял — они по-прежнему как слева.
    tab.vat_rate.setCurrentText("Без НДС")
    assert row.vat_combo.currentText() == "Без НДС"

    # Поправил ставку и форму — они тоже перестают следовать за левым.
    row.vat_combo.setCurrentText("22%")
    row.entity_combo.setCurrentText("ООО")
    tab.vat_rate.setCurrentText("10%")
    tab.entity_type.setCurrentText("ИП")
    assert row.vat_combo.currentText() == "22%"
    assert row.entity_combo.currentText() == "ООО"


def test_new_row_after_left_change_takes_current_defaults(tab):
    """Новая карточка берёт текущие значения слева, старые не сбрасываются."""
    tab.price_input.setValue(240000)
    tab.linked_panel.add_button.click()
    first = tab.linked_panel.rows[0]
    first.amount.setValue(200000)

    tab.price_input.setValue(300000)
    tab.linked_panel.add_button.click()
    second = tab.linked_panel.rows[1]

    assert first.amount.value() == pytest.approx(200000.0)
    assert second.amount.value() == pytest.approx(300000.0)


def test_clear_tab_removes_mirrors_and_resets_defaults(tab):
    """«Очистить вкладку» убирает карточки зеркал — это уже новый договор."""
    tab.price_input.setValue(240000)
    tab.linked_panel.add_button.click()
    tab.linked_panel.add_button.click()
    assert len(tab.linked_panel.rows) == 2

    tab.clear()

    assert tab.linked_panel.rows == []
    assert tab.linked_choices() == []
    assert tab.linked_panel.empty_label.isHidden() is False
    assert tab.entity_type.currentText() == "ООО"
    assert tab.vat_rate.currentText() == "22%"
    assert tab.price_input.value() == pytest.approx(0.0)

    tab.linked_panel.add_button.click()
    row = tab.linked_panel.rows[0]
    assert row.entity_combo.currentText() == "ООО"
    assert row.vat_combo.currentText() == "22%"
    assert row.amount.value() == pytest.approx(0.0)


# ─────────────────────────────────────────────────────────────
# Удаление, перенумерация, лимит
# ─────────────────────────────────────────────────────────────

def test_remove_button_removes_row_and_renumbers(tab):
    panel = tab.linked_panel
    panel.add_button.click()
    panel.add_button.click()
    panel.add_button.click()
    removed = panel.rows[1]

    removed.remove_button.click()

    assert len(panel.rows) == 2
    assert removed not in panel.rows
    assert [row.title() for row in panel.rows] == ["Зеркало 1", "Зеркало 2"]
    # Третья карточка при добавлении получила первый тип (все были заняты),
    # поэтому после удаления второй остались два «Формика».
    assert [choice.target_type for choice in tab.linked_choices()] == [
        "formika", "formika",
    ]

    panel.remove_row(panel.rows[0])
    panel.remove_row(panel.rows[0])
    assert panel.rows == []
    assert tab.linked_choices() == []
    assert panel.empty_label.isHidden() is False


def test_mirror_limit_disables_add_button(tab):
    """Больше MAX_MIRRORS карточек не добавляется; после удаления — снова можно."""
    panel = tab.linked_panel
    for _index in range(MAX_MIRRORS):
        assert panel.add_row() is not None

    assert len(panel.rows) == MAX_MIRRORS
    assert panel.add_button.isEnabled() is False
    assert panel.add_row() is None

    panel.remove_row(panel.rows[-1])
    assert panel.add_button.isEnabled() is True


def test_set_target_titles_updates_existing_rows(tab):
    """Список целей обновился — карточка сохраняет доступный тип."""
    panel = tab.linked_panel
    panel.add_button.click()
    row = panel.rows[0]

    tab.set_linked_target_titles([("formika", "Формика"), ("logistiks_rus", "Логистикс Рус"),
                                  ("new_target", "Новый тип")])
    assert row.selected_target() == "formika"

    # Старый выбор исчез из списка — карточка переходит на первый доступный.
    tab.set_linked_target_titles([("logistiks_rus", "Логистикс Рус")])
    assert row.selected_target() == "logistiks_rus"
    assert tab.linked_choices()[0].target_type == "logistiks_rus"

    # Целей нет вовсе — карточка остаётся, но проверка не даёт создавать.
    tab.set_linked_target_titles([])
    assert "недоступно" in tab.linked_validation_problem()


# ─────────────────────────────────────────────────────────────
# Проверка карточки перед созданием
# ─────────────────────────────────────────────────────────────

def test_zero_amount_is_validation_problem_and_focus_works(tab):
    panel = tab.linked_panel
    panel.add_button.click()
    row = panel.rows[0]
    row.amount.setValue(0)

    problem = tab.linked_validation_problem()
    assert problem
    assert "Зеркало 1" in problem
    assert "сумм" in problem
    assert tab.focus_linked_problem() is True

    row.amount.setValue(12345.0)
    assert tab.linked_validation_problem() == ""
    assert tab.focus_linked_problem() is False


def test_validation_reports_second_bad_row(tab):
    tab.price_input.setValue(250000)
    panel = tab.linked_panel
    panel.add_button.click()
    panel.add_button.click()
    panel.rows[1].amount.setValue(0)

    problem = tab.linked_validation_problem()

    assert "Зеркало 2" in problem
    assert "Логистикс Рус" in problem


def test_row_can_be_built_standalone_and_validated(tab):
    """Карточка без выбранного типа (пустой список целей) не проходит проверку."""
    row = LinkedContractRow(targets=())
    assert row.selected_target() == ""
    assert row.choice().target_type == ""

    panel = LinkedContractsPanel(targets=TITLES)
    panel.rows.append(row)
    panel._refresh_state()
    try:
        assert "тип" in panel.validation_problem().lower()
        assert panel.focus_problem() is True
    finally:
        panel.rows.clear()
        row.deleteLater()
        panel.deleteLater()


# ─────────────────────────────────────────────────────────────
# Сигнал changed
# ─────────────────────────────────────────────────────────────

def test_panel_changed_signal_marks_add_edit_remove(tab):
    panel = tab.linked_panel
    spy = QSignalSpy(panel.changed)

    panel.add_button.click()
    assert len(spy) == 1

    row = panel.rows[0]
    row.amount.setValue(12345.0)
    assert len(spy) >= 2

    row.remove_button.click()
    assert panel.rows == []
    assert len(spy) >= 3
