# -*- coding: utf-8 -*-
"""
Кнопка «📥 Импорт из файла» на вкладках и её обработка главным окном.

Проверяется весь путь: кнопка панели распознавания → сигнал вкладки →
диалог выбора файла → задача чтения → заполнение вкладки и отчёт.
Чтение файла и DaData подменяются: тест не ходит в сеть и не зависит от
состояния диска. Qt — в offscreen-режиме.

Кнопка есть не на каждой вкладке (задание оператора 06.12.2026): на
«Перевозимых авто», «Договоре» и «Заказчике» её убрали, поэтому здесь
два встречных набора — где кнопка обязана быть и где её быть не должно.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt5.QtWidgets import QApplication, QFileDialog, QMessageBox  # noqa: E402

from services.requisites.import_service import RequisitesImportResult  # noqa: E402
from services.requisites.text_source import RequisitesFileError  # noqa: E402


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


class InlinePool:
    """Пул, который выполняет задачу сразу: тест без ожидания потоков."""

    def __init__(self):
        self.tasks = []

    def start(self, task):
        self.tasks.append(task)
        task.run()


def make_result(**overrides):
    fields = {
        "full_name": "ООО «Транс-Логистик»",
        "short_name": "ООО «Транс-Логистик»",
        "inn": "7707654321",
        "kpp": "770701001",
        "ogrn": "1027700132195",
        "legal_address": "127015, г. Москва, ул. Большая Новодмитровская, д. 36",
        "director_name": "Иванов Иван Иванович",
        "director_position": "Генеральный директор",
        "phone": "+7 (495) 987-65-43",
        "email": "info@trans-logistik.ru",
        "bank_account": "40702810000000000007",
        "bik": "044525225",
        "correspondent_account": "30101810400000000225",
        "bank_name": "ПАО СБЕРБАНК",
    }
    fields.update(overrides.pop("fields", {}))
    result = RequisitesImportResult(
        fields=fields,
        sources={key: "file" for key in fields},
        notes=[],
        text="ООО «Транс-Логистик» ИНН 7707654321",
        pages=1,
        file_format="DOCX",
        file_name="Реквизиты.docx",
    )
    for key, value in overrides.items():
        setattr(result, key, value)
    return result


@pytest.fixture
def window(qt_app, isolated_db, monkeypatch):
    """MainWindow без GigaChat, без модальных окон и без настоящего пула."""
    from ui.main_window import MainWindow

    monkeypatch.setattr(
        MainWindow, "_init_gigachat_client", lambda self, show_dialog=True: False
    )
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: None))
    monkeypatch.setattr(QMessageBox, "critical", staticmethod(lambda *a, **k: None))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: None))

    win = MainWindow()
    win.thread_pool = InlinePool()
    yield win

    win.system_theme_watcher.stop()
    win._force_close = True
    win.close()
    win.deleteLater()


# ─────────────────────────────────────────────────────────────
# Кнопка на панели распознавания
# ─────────────────────────────────────────────────────────────

def test_tabs_with_import_button(qt_app):
    """Кнопка осталась на вкладках, где файл реквизитов имеет смысл."""
    from ui.tabs.carrier_tab import CarrierTab
    from ui.tabs.driver_tab import DriverTab
    from ui.tabs.trailer_tab import TrailerTab

    for tab_class in (CarrierTab, DriverTab, TrailerTab):
        tab = tab_class()
        button = tab.recognition_panel.btn_import
        assert button.text() == "📥 Импорт из файла"
        assert "Word, PDF" in button.toolTip()
        tab.deleteLater()


def test_tabs_without_import_button(qt_app):
    """
    «Перевозимые авто», «Договор», «Заказчик» — без кнопки импорта.

    Кнопка не прячется, а не создаётся вовсе: иначе она занимала бы место
    в строке, а `btn_import` на панели продолжал бы существовать.
    """
    from ui.tabs.contract_tab import ContractTab
    from ui.tabs.customer_tab import CustomerTab
    from ui.tabs.vehicles_tab import VehiclesTab

    for tab_class in (ContractTab, CustomerTab, VehiclesTab):
        tab = tab_class()
        panel = tab.recognition_panel
        assert not hasattr(panel, "btn_import"), (
            f"{tab_class.__name__}: кнопка «Импорт из файла» не создаётся"
        )
        # Остальные кнопки панели на месте: вставка и распознавание.
        assert panel.btn_paste is not None
        assert panel.btn_recognize.text() == "Распознать вкладку"
        tab.deleteLater()


def test_button_emits_tab_signal(qt_app):
    from ui.tabs.carrier_tab import CarrierTab

    tab = CarrierTab()
    collected = []

    # Сигнал без аргументов: слот тоже без аргументов (list.append с
    # нулём аргументов падает TypeError прямо в обработке сигнала).
    def remember():
        collected.append(True)

    tab.file_import_requested.connect(remember)

    tab.recognition_panel.btn_import.click()

    assert collected == [True]
    tab.deleteLater()


# ─────────────────────────────────────────────────────────────
# Заполнение вкладки «Перевозчик»
# ─────────────────────────────────────────────────────────────

def test_carrier_tab_is_filled_from_file(window, monkeypatch):
    from ui.main_window import recognition as recognition_module

    monkeypatch.setattr(
        QFileDialog, "getOpenFileName",
        staticmethod(lambda *a, **k: ("D:/in/Реквизиты.docx", "")),
    )
    monkeypatch.setattr(
        recognition_module, "import_requisites",
        lambda path: make_result(),
    )

    window.carrier_tab.recognition_panel.btn_import.click()

    assert window.carrier_tab.full_name.text() == "ООО «Транс-Логистик»"
    assert window.carrier_tab.inn.text() == "7707654321"
    assert window.carrier_tab.kpp.text() == "770701001"
    assert window.carrier_tab.phone.text() == "+7 (495) 987-65-43"
    assert window.carrier_tab.email.text() == "info@trans-logistik.ru"
    assert window.carrier_tab.bank_name.text() == "ПАО СБЕРБАНК"
    assert window.carrier_tab.recognition_panel.get_text().startswith("ООО")
    # Кнопка снова доступна: задача завершилась.
    assert window.carrier_tab.recognition_panel.btn_import.isEnabled()


def test_customer_tab_has_no_file_import(window):
    """
    «Заказчик»: кнопки импорта нет, и главное окно сигнала с неё не ждёт.

    С 09.12.2026 вкладки «Заказчик» в окне нет: заказчик выбирается
    селектором на вкладке «Договор», реквизиты правятся карточкой
    «Реквизиты…». Поэтому импорт файла к заказчику не относится вовсе —
    объект остался только моделью данных для сборки договора.
    """
    assert not hasattr(window.customer_tab, "file_import_requested")
    assert not hasattr(window.customer_tab.recognition_panel, "btn_import")
    assert not window._is_party_tab(window.customer_tab)
    assert window._is_party_tab(window.carrier_tab)


def test_other_tabs_receive_text_only(window, monkeypatch):
    """На «Водителе» реквизиты организации бессмысленны: только текст."""
    from ui.main_window import recognition as recognition_module

    monkeypatch.setattr(
        QFileDialog, "getOpenFileName",
        staticmethod(lambda *a, **k: ("D:/in/Паспорт.docx", "")),
    )
    monkeypatch.setattr(
        recognition_module, "import_requisites",
        lambda path: make_result(fields={}, text="ПАСПОРТ 45 12 345678"),
    )

    window.driver_tab.recognition_panel.btn_import.click()

    assert window.driver_tab.recognition_panel.get_text() == "ПАСПОРТ 45 12 345678"
    assert window.driver_tab.recognition_panel.btn_import.isEnabled()


# ─────────────────────────────────────────────────────────────
# Отмена, ошибка, повторный запуск
# ─────────────────────────────────────────────────────────────

def test_cancelled_dialog_starts_nothing(window, monkeypatch):
    from ui.main_window import recognition as recognition_module

    calls = []
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName",
        staticmethod(lambda *a, **k: ("", "")),
    )
    monkeypatch.setattr(
        recognition_module, "import_requisites",
        lambda path: calls.append(path),
    )

    window.carrier_tab.recognition_panel.btn_import.click()

    assert calls == []
    assert window.thread_pool.tasks == []
    assert window.carrier_tab.recognition_panel.btn_import.isEnabled()


def test_file_error_shows_message_and_keeps_form(window, monkeypatch):
    from ui.main_window import recognition as recognition_module

    errors = []
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName",
        staticmethod(lambda *a, **k: ("D:/in/old.xls", "")),
    )
    monkeypatch.setattr(
        QMessageBox, "critical",
        staticmethod(lambda *a, **k: errors.append(a)),
    )

    def broken(path):
        raise RequisitesFileError("Старый формат Excel (.xls) не поддерживается.")

    monkeypatch.setattr(recognition_module, "import_requisites", broken)

    window.carrier_tab.fill_data({"inn": "7707083893"})
    window.carrier_tab.recognition_panel.btn_import.click()

    assert errors, "оператор должен увидеть причину отказа"
    assert "(.xls)" in str(errors[0][2])
    assert window.carrier_tab.inn.text() == "7707083893"   # форма не тронута
    assert window.carrier_tab.recognition_panel.btn_import.isEnabled()


def test_second_click_while_task_running_is_ignored(window, monkeypatch):
    from ui.main_window import recognition as recognition_module

    started = []
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName",
        staticmethod(lambda *a, **k: ("D:/in/Реквизиты.docx", "")),
    )

    class SlowPool:
        """Пул, который «зависает»: задача не выполняется до нашей команды."""

        def __init__(self):
            self.tasks = []

        def start(self, task):
            self.tasks.append(task)

    window.thread_pool = SlowPool()
    monkeypatch.setattr(
        recognition_module, "import_requisites",
        lambda path: started.append(path) or make_result(),
    )

    window.carrier_tab.recognition_panel.btn_import.click()
    window.carrier_tab.recognition_panel.btn_import.click()

    assert len(window.thread_pool.tasks) == 1
    assert not window.carrier_tab.recognition_panel.btn_import.isEnabled()

    # Задача завершилась — кнопка и состояние освобождены.
    window.thread_pool.tasks[0].run()
    assert window.carrier_tab.recognition_panel.btn_import.isEnabled()
    assert window.requisites_task is None


# ─────────────────────────────────────────────────────────────
# Контакты из файла доходят до карточки справочника
# ─────────────────────────────────────────────────────────────

def test_imported_contacts_reach_database_card(window, isolated_db, monkeypatch):
    """
    Требование оператора: телефон и e-mail из файла попадают и в карточку.

    Импорт заполняет форму, «Сохранить в базу» пишет её в справочник —
    проверяем, что в карточке перевозчика оказались именно контакты файла.
    """
    from ui.main_window import recognition as recognition_module

    monkeypatch.setattr(
        QFileDialog, "getOpenFileName",
        staticmethod(lambda *a, **k: ("D:/in/Реквизиты.docx", "")),
    )
    monkeypatch.setattr(
        recognition_module, "import_requisites",
        lambda path: make_result(
            fields={"phone": "+7 (8442) 55-66-77",
                    "email": "import@example.ru"},
        ),
    )

    window.carrier_tab.recognition_panel.btn_import.click()
    window.contract_tab.number.setText("IMPORT-1")
    window._on_save_to_db()

    carriers = isolated_db.get_all_organizations(is_carrier=True)
    assert len(carriers) == 1, "перевозчик не сохранён в справочник"
    card = carriers[0]
    assert card["inn"] == "7707654321"
    assert card["phone"] == "+7 (8442) 55-66-77"
    assert card["email"] == "import@example.ru"
