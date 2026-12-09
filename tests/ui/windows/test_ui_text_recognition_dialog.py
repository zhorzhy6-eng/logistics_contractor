"""Окно «Данные из текста»: вставил → карточка → одна кнопка «Перенести данные».

Данные синтетические (AGENTS.md § 4): реальных ПДн в тестах нет.
"""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

CARD_TEXT = """Водитель: Тестов Тест Тестович, д.р. 01.02.1990, место рождения: с. Примерное, Примерного р-на, Примерного края.

Паспорт РФ: 00 00 000000, выдан 01.01.2001, код подразделения: 000-000 Кем выдан: Отделением УФМС России по Примерному краю в гор. Примерном. Адрес регистрации: Примерный край, Примерный район, п. Примерное, ул. Примерная, дом № 1.

Водительское удостоверение: 00 00 000000, выдано 01.01.2020, срок действия до 01.01.2030, категории: C, C1, CE, C1E, M.

Тягач: Марка/модель: ТЕСТ-123 Год выпуска ТС: 2012 Госномер: А001АА01 Цвет: оранжевый
Форма собственности: Аренда

Полуприцеп: Марка/модель: TESTB TYS9350TCL Год выпуска ТС: 2024 Госномер: 05ZZ000XX Цвет: СИНИЙ
Форма собственности: лизинг"""


@pytest.fixture
def window(monkeypatch):
    from PyQt5.QtWidgets import QApplication, QMessageBox
    from ui.main_window import MainWindow
    app = QApplication.instance() or QApplication([])  # noqa: F841
    monkeypatch.setattr(MainWindow, "_init_gigachat_client", lambda *a, **k: False)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    window = MainWindow()
    yield window
    window.close()


@pytest.fixture
def dialog(window):
    from ui.text_recognition_dialog import TextRecognitionDialog
    dialog = TextRecognitionDialog(window)
    yield dialog
    dialog.deleteLater()


def parse(dialog, text=CARD_TEXT):
    dialog.set_text(text)
    return dialog.parse()


def group_titles(dialog):
    return [dialog.tree.topLevelItem(i).text(0)
            for i in range(dialog.tree.topLevelItemCount())]


def row_of(dialog, key):
    for row in dialog.rows:
        if row["key"] == key:
            return row
    raise AssertionError(f"в карточке нет поля {key}")


def test_window_is_simple_and_named(dialog):
    from ui.text_recognition_dialog import TRANSFER_BUTTON, WINDOW_TITLE

    assert dialog.windowTitle() == WINDOW_TITLE
    assert WINDOW_TITLE == "Данные из текста"
    assert dialog.check_button.text() == "Проверить данные"
    assert dialog.apply_button.text() == TRANSFER_BUTTON
    # Главная кнопка недоступна, пока ничего не найдено.
    assert not dialog.apply_button.isEnabled()


def test_card_groups_follow_the_document(dialog):
    assert parse(dialog) > 0
    assert group_titles(dialog) == [
        "Водитель", "Паспорт РФ", "Водительское удостоверение",
        "Тягач", "Полуприцеп"]


def test_card_shows_values_without_sources_and_columns(dialog):
    parse(dialog)
    assert dialog.tree.columnCount() == 2
    assert dialog.tree.headerItem().text(0) == "Что нашли"
    assert dialog.tree.headerItem().text(1) == "Значение"
    assert row_of(dialog, "full_name")["value"] == "Тестов Тест Тестович"
    assert row_of(dialog, "license_categories")["value"] == "C, C1, CE, C1E, M"
    plates = [row["value"] for row in dialog.rows if row["key"] == "plate_number"]
    assert plates == ["А001АА01", "05ZZ000XX"]
    # Пустое поле видно серым, но перенос не блокирует.
    assert row_of(dialog, "phone")["value"] == ""
    assert dialog.apply_button.isEnabled()


def test_ownership_is_shown_as_reference_not_transferred(window, dialog):
    """«Форма собственности» видна, но поля в форме нет — в перенос не идёт."""
    parse(dialog)
    ownership = [row for row in dialog.rows if row["key"] == "_ownership"]

    assert [row["value"] for row in ownership] == ["Аренда", "лизинг"]
    assert all(not row["transferable"] for row in ownership)

    result = dialog.transfer()
    assert "Форма собственности (справочно)" not in result["invalid"]


def test_transfer_fills_form_and_opens_driver_tab(window, dialog):
    parse(dialog)
    result = dialog.transfer()

    assert result["applied"] > 0
    driver = window.driver_tab.get_data()
    assert driver["full_name"] == "Тестов Тест Тестович"
    assert driver["passport_series"] == "00 00"
    assert driver["license_series"] == "00 00"
    assert window.trailer_tab.get_tractor_data()["plate_number"] == "А001АА01"
    assert window.trailer_tab.get_trailer_data()["plate_number"] == "05ZZ000XX"
    assert window.trailer_tab.get_tractor_data()["year"] == "2012"
    assert "driver" in result["sections"]


def test_nothing_is_transferred_before_the_button(window, dialog):
    parse(dialog)

    assert window.driver_tab.get_data()["full_name"] == ""


def test_confirm_transfers_and_closes(window, dialog):
    parse(dialog)
    assert dialog.confirm() is True
    assert dialog.result() == dialog.Accepted


def test_edited_value_is_transferred(window, dialog):
    parse(dialog)
    row_of(dialog, "full_name")["item"].setText(1, "Правкин Прав Правович")

    dialog.transfer()

    assert window.driver_tab.get_data()["full_name"] == "Правкин Прав Правович"


def test_bad_format_is_reported_and_not_transferred(window, dialog):
    parse(dialog)
    row_of(dialog, "passport_number")["item"].setText(1, "12")

    result = dialog.transfer()

    assert "Номер паспорта" in result["invalid"]
    assert window.driver_tab.get_data()["passport_number"] == ""
    assert window.driver_tab.get_data()["full_name"] == "Тестов Тест Тестович"


def test_empty_text_asks_for_it(dialog):
    dialog.set_text("")
    assert dialog.parse() == 0
    assert "Вставьте текст" in dialog.info.text()


def test_free_text_offers_cloud_only_when_key_exists(window, dialog):
    dialog.set_text("ПРОСТО ТЕКСТ БЕЗ МЕТОК")
    dialog.parse()
    assert dialog.cloud_button.isHidden()

    window.gigachat = object()
    dialog.set_text("ПРОСТО ТЕКСТ БЕЗ МЕТОК")
    dialog.parse()
    assert not dialog.cloud_button.isHidden()


def test_cloud_request_returns_text_for_old_path(window, dialog):
    window.gigachat = object()
    dialog.set_text("Договор перевозки № 1 от 01.01.2026, стороны: …")

    assert dialog.recognize_in_cloud() is True
    assert dialog.cloud_requested().startswith("Договор перевозки")


def test_toolbar_button_opens_the_text_dialog(window, monkeypatch):
    """«Распознать данные» открывает это окно, а не прежний диалог вставки."""
    import ui.text_recognition_dialog as module

    created = []

    def fake_exec(dialog):
        created.append(dialog)
        return 0

    monkeypatch.setattr(module.TextRecognitionDialog, "exec_", fake_exec)
    window._on_recognize_clicked()

    assert created, "окно «Данные из текста» не открылось"
    assert created[0].windowTitle() == "Данные из текста"
