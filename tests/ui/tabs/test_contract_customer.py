# -*- coding: utf-8 -*-
"""
Заказчик: селектор на вкладке «Договор» и карточка реквизитов (09.12.2026).

Вкладки «Заказчик» больше нет. Заказчиков в работе два (ООО
«ТЕХНОЛОГИСТИКА», ИП Хейгетян), поэтому:
  * выбирается селектором в «Основных условиях» договора;
  * реквизиты правятся карточкой «Реквизиты…» (сохраняются в справочник);
  * распознавание и «Открыть в форме» ставят выбор по ИНН/id;
  * в договор уходят реквизиты выбранной записи (модель данных — прежняя).

Проверяется: список без дублей, выбор и подстановка реквизитов, поиск из
распознавания, строка «из документа», сохранение карточки (обновление и
создание без дубля), отсутствие вкладки «Заказчик» в окне.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt5.QtWidgets import QApplication, QDialog, QMessageBox  # noqa: E402

from db.database import (  # noqa: E402
    get_all_organizations, save_organization,
)
from ui.customer_details_dialog import CustomerDetailsDialog  # noqa: E402
from ui.tabs.contract_tab import ContractTab  # noqa: E402


#: Две организации из рабочего справочника (без ПДн физлиц: только
#: реквизиты юрлиц, они и так в шаблонах договора).
TECHNO = {
    "full_name": "Общество с ограниченной ответственностью «ТЕХНОЛОГИСТИКА»",
    "short_name": "ООО «ТЕХНОЛОГИСТИКА»",
    "inn": "9709112631",
    "kpp": "770801001",
    "ogrn": "1205000062882",
    "legal_address": "101000, Город Москва, пер Уланский, д. 22, стр. 1",
    "director_name": "Ахмедов Тимур Артурович",
    "director_position": "Генеральный директор",
}
HEYGETYAN = {
    "full_name": "Индивидуальный предприниматель Хейгетян Елена Валентиновна",
    "short_name": "ИП Хейгетян Е. В.",
    "inn": "616610295207",
    "ogrn": "325619600016460",
    "legal_address": "344029, Ростовская область, г Ростов-на-Дону",
    "director_name": "",
    "director_position": "Генеральный директор",
}


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def seeded(isolated_db):
    """Справочник заказчиков: две организации плюс дубль Технологистики."""
    techno_id = save_organization(dict(TECHNO), is_carrier=False)
    save_organization(dict(HEYGETYAN), is_carrier=False)
    # Дубль: то же ИНН, «голая» запись — селектор обязан показать один пункт.
    save_organization(
        {"full_name": 'ООО "ТЕХНОЛОГИСТИКА"', "inn": "9709112631"},
        is_carrier=False,
    )
    return techno_id


@pytest.fixture
def tab(qt_app, seeded):
    widget = ContractTab()
    widget.load_customers()
    yield widget
    widget.deleteLater()


def _titles(widget) -> list:
    return [
        widget.customer_combo.itemText(index)
        for index in range(widget.customer_combo.count())
    ]


def test_selector_lists_customers_without_duplicates(tab):
    """
    В списке две организации, хотя в справочнике три записи.

    Дубли схлопываются по ИНН: оператор выбирает организацию, а не запись
    базы, и не должен видеть «ТЕХНОЛОГИСТИКА» три раза.
    """
    titles = _titles(tab)

    assert len(titles) == 2, titles
    assert "ООО «ТЕХНОЛОГИСТИКА»" in titles
    assert "ИП Хейгетян Е. В." in titles


def test_selector_keeps_preferred_customer(tab, seeded):
    """Заказчик договора (по id) остаётся выбранным после перечитывания."""
    tab.load_customers(preferred_id=seeded)

    assert tab.current_customer_id() == seeded


def test_selector_is_highlighted_for_the_operator(tab):
    """
    Заказчик стоит в рамке внимания, а не обычной строкой формы (ETRN-60).

    Ошибка выбора заказчика — самая дорогая из «тихих»: договор печатается
    с чужими реквизитами. Поэтому поле выделено цветом предупреждения темы,
    подпись жирная, подсказка прямо говорит «Проверьте заказчика».
    """
    from ui import theme

    box = tab.customer_box
    assert box.objectName() == "attentionBox"
    assert box.attention_level == "warn"
    assert "QFrame#attentionBox" in box.styleSheet()
    assert theme.palette()["warn_border"] in box.styleSheet()

    assert tab.customer_title.text() == "Заказчик договора *"
    assert "Проверьте заказчика" in tab.customer_hint.text()
    assert "проверьте" in box.toolTip()


def test_selector_controls_live_inside_the_frame(tab):
    """Селектор и кнопка «Реквизиты…» — внутри рамки, а не сбоку от неё."""
    assert tab.customer_box.isAncestorOf(tab.customer_combo)
    assert tab.customer_box.isAncestorOf(tab.btn_customer_details)


def test_selector_frame_survives_theme_switch(tab):
    """После перекраски темы рамка остаётся выделенной."""
    from ui import theme

    theme._refresh_themed_widgets(QApplication.instance())

    assert "QFrame#attentionBox" in tab.customer_box.styleSheet()
    assert theme.palette()["warn_border"] in tab.customer_box.styleSheet()


def test_selected_record_returns_all_requisites(tab):
    """
    Из селектора приходят ВСЕ реквизиты записи, а не только название.

    Их берёт генератор договора: наименование, ИНН, КПП, банк, директор.
    """
    tab.load_customers(preferred_id=None)
    record = tab.current_customer_record()

    assert record.get("inn") in {"9709112631", "616610295207"}
    assert record.get("full_name")
    assert "_customer_records" in dir(tab)


def test_selecting_emits_customer_and_fills_model(tab, qt_app):
    """Выбор в селекторе сообщает окну запись целиком (сигнал)."""
    received = []
    tab.customer_selected.connect(received.append)

    techno = [record for record in tab._customer_records
              if record.get("inn") == "9709112631"][0]
    tab.select_customer_record({"id": techno["id"]})

    assert received, "сигнал выбора не отправлен"
    assert received[-1]["inn"] == "9709112631"
    assert received[-1]["kpp"] == "770801001"


def test_unknown_customer_becomes_document_row(tab):
    """
    Заказчика нет в справочнике — он остаётся данными «из документа».

    Распознавание не должно терять реквизиты: даже если организации нет в
    справочнике, в договор она попадёт, а оператор увидит отдельную строку
    «(из документа)» и сможет завести её кнопкой «Реквизиты…».
    """
    tab.select_customer_record({"full_name": "ООО «ЛЕКСА»",
                                "inn": "4217210811"})

    titles = _titles(tab)
    assert any("из документа" in title for title in titles), titles
    assert tab.current_customer_id() is None
    assert tab.current_customer_record()["inn"] == "4217210811"


def test_recognition_matches_book_by_inn(tab):
    """Распознанный заказчик с ИНН из справочника выбирается, а не «из документа»."""
    tab.select_customer_record({"full_name": "ООО Технологистика (как в ТЗ)",
                                "inn": "7709112631"})
    # ИНН с опечаткой не совпадёт — строка «из документа»; проверяем верный.
    tab.select_customer_record({"full_name": "ООО Технологистика",
                                "inn": "9709112631"})

    assert tab.current_customer_id() is not None
    assert "из документа" not in " ".join(_titles(tab))


def test_details_button_asks_window(tab):
    """Кнопка «Реквизиты…» отдаёт окну выбранную запись — окно откроет карточку."""
    asked = []
    tab.customer_details_requested.connect(asked.append)

    tab.btn_customer_details.click()

    assert asked, "сигнал карточки не отправлен"
    assert asked[-1].get("inn")


def test_details_dialog_edits_requisites(qt_app, seeded):
    """
    Карточка показывает реквизиты и отдаёт правки.

    Поля карточки — те же, что были на вкладке (одна реализация), поэтому
    значения не расходятся между формой и справочником.
    """
    dialog = CustomerDetailsDialog(
        {"id": seeded, **TECHNO}, parent=None
    )
    try:
        data = dialog.customer_data()
        assert data["inn"] == "9709112631"
        dialog._tab.phone.setText("+7 999 000-00-00")
        assert dialog.customer_data()["phone"] == "+7 999 000-00-00"
    finally:
        dialog.deleteLater()


def test_details_dialog_starts_empty_for_new_customer(qt_app):
    """Без записи карточка пустая: завести нового заказчика можно ею же."""
    dialog = CustomerDetailsDialog({}, parent=None)
    try:
        data = dialog.customer_data()
        assert data["full_name"] == ""
        assert data["inn"] == ""
        assert dialog._tab.director_position.text() == "Генеральный директор"
    finally:
        dialog.deleteLater()


# ─────────────────────────────────────────────────────────────
# Окно: вкладки «Заказчик» нет, данные уходят в договор
# ─────────────────────────────────────────────────────────────

@pytest.fixture
def window(qt_app, isolated_db, monkeypatch):
    """MainWindow без GigaChat и без блокирующих диалогов."""
    from ui.main_window import MainWindow
    from ui.windows.base_window import clear_source_windows

    monkeypatch.setattr(
        MainWindow, "_init_gigachat_client", lambda self, show_dialog=True: False
    )
    for name in ("information", "critical", "warning"):
        monkeypatch.setattr(
            QMessageBox, name, staticmethod(lambda *a, **k: QMessageBox.Ok)
        )
    monkeypatch.setattr(
        QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes)
    )

    win = MainWindow()
    yield win

    try:
        win.system_theme_watcher.stop()
    except Exception:  # noqa: BLE001
        pass
    win.force_close()
    win.deleteLater()
    clear_source_windows()


def test_main_window_has_no_customer_tab(window):
    """Вкладки «Заказчик» в окне нет — только селектор на «Договоре»."""
    titles = [window.tabs.tabText(index) for index in range(window.tabs.count())]

    assert "Заказчик" not in titles
    assert hasattr(window.contract_tab, "customer_combo")
    assert window.customer_tab.isHidden()


def test_selected_customer_reaches_contract_data(window):
    """
    Выбранный заказчик уходит в данные договора целиком.

    Модель данных заказчика прежняя (`ContractData.customer`), поэтому
    генератор, зеркало и ЭТрН получают реквизиты без изменений.
    """
    window.contract_tab.select_customer_record({"full_name": "ООО «Тест-Заказчик»",
                                                "inn": "7700000001",
                                                "kpp": "770001001"})
    data = window._collect_data()

    assert data.customer.get("inn") == "7700000001"
    assert data.customer.get("kpp") == "770001001"


def test_load_customer_from_db_selects_and_fills(window):
    """«Загрузить из базы» ставит заказчика в селектор и в модель данных."""
    window._load_customer_from_db({"full_name": "ООО «Заказчик из базы»",
                                   "inn": "7700000002"})

    assert window.tabs.currentWidget() is window.contract_tab
    assert window.customer_tab.get_data()["inn"] == "7700000002"


def test_customer_card_saves_existing_record_once(window, monkeypatch, seeded):
    """
    Правка реквизитов обновляет запись, а не заводит дубль.

    Иначе каждая правка карточки добавляла бы в справочник ещё одну
    «ТЕХНОЛОГИСТИКУ» (так их и накопилось семь).
    """
    dialog_data = dict(TECHNO, phone="+7 495 000-00-00")

    class _Dialog:
        Accepted = QDialog.Accepted

        def __init__(self, *a, **k):
            pass

        def exec_(self):
            return QDialog.Accepted

        def customer_data(self):
            return dict(dialog_data)

    monkeypatch.setattr(
        "ui.customer_details_dialog.CustomerDetailsDialog", _Dialog
    )
    before = len(get_all_organizations(is_carrier=False))

    window._on_customer_details_requested({"id": seeded})

    records = get_all_organizations(is_carrier=False)
    assert len(records) == before, "создан дубль вместо обновления"
    updated = [record for record in records if record["id"] == seeded][0]
    assert updated["phone"] == "+7 495 000-00-00"


def test_customer_card_creates_new_record(window, monkeypatch):
    """Нового заказчика карточка заводит один раз и сразу выбирает."""
    new_customer = {
        "full_name": "ООО «Новый Заказчик»",
        "short_name": "ООО «НЗ»",
        "inn": "7700000009",
    }

    class _Dialog:
        Accepted = QDialog.Accepted

        def __init__(self, *a, **k):
            pass

        def exec_(self):
            return QDialog.Accepted

        def customer_data(self):
            return dict(new_customer)

    monkeypatch.setattr(
        "ui.customer_details_dialog.CustomerDetailsDialog", _Dialog
    )

    window._on_customer_details_requested({})

    selected = window.contract_tab.current_customer_record()
    assert selected.get("inn") == "7700000009"
    assert window.contract_tab.current_customer_id() is not None
    # Второй раз та же карточка — снова обновление, без новой записи.
    before = len(get_all_organizations(is_carrier=False))
    window._on_customer_details_requested({})
    assert len(get_all_organizations(is_carrier=False)) == before


def test_clear_form_keeps_customer_choice(window, seeded):
    """
    «Очистить вкладку» на «Договоре» не сбрасывает заказчика.

    Заказчик один на серию договоров: выбирать его заново после каждой
    очистки — та же лишняя работа, ради которой убрали вкладку.
    """
    # Справочник наполнился после построения окна — перечитываем список.
    window.contract_tab.load_customers()
    techno = [record for record in window.contract_tab._customer_records
              if record.get("inn") == "9709112631"][0]
    window.contract_tab.select_customer_record({"id": techno["id"]})
    chosen = window.contract_tab.current_customer_id()

    window.contract_tab.clear()

    assert window.contract_tab.current_customer_id() == chosen


def test_draft_restore_selects_customer(qt_app, isolated_db, monkeypatch):
    """Черновик возвращает заказчика в селектор (а не в несуществующую вкладку)."""
    from core import draft_store
    from core.data.contract_data import ContractData
    from ui.main_window.save import SaveMixin
    from PyQt5.QtWidgets import QMainWindow

    class _ContractTab:
        def __init__(self):
            self.customers = []

        def select_customer_record(self, record):
            self.customers.append(dict(record or {}))

        def clear_customer(self):
            self.customers.append({})

    class _Tab:
        def fill_data(self, *args):
            pass

    class _Window(SaveMixin, QMainWindow):
        def __init__(self):
            super().__init__()
            self.driver_tab = _Tab()
            self.carrier_tab = _Tab()
            self.contract_tab = _ContractTab()
            self.vehicles_tab = _Tab()
            self.trailer_tab = _Tab()
            self._draft_cleared_signature = ""

        def _collect_data(self):
            return ContractData(customer={"full_name": "ООО «Черновик»"})

        def _sync_loadings_to_vehicles(self):
            pass

        def _sync_unloadings_to_vehicles(self):
            pass

    draft_store.save_draft({
        "customer": {"full_name": "ООО «Черновик»", "inn": "7700000010"},
    })
    window = _Window()
    monkeypatch.setattr(
        QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes)
    )

    assert SaveMixin._maybe_restore_draft(window) is True
    assert window.contract_tab.customers == [
        {"full_name": "ООО «Черновик»", "inn": "7700000010"}
    ]
