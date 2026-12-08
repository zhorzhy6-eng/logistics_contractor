#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Автосохранение формы и восстановление черновика (ui/main_window/save.py).

Зачем
-----
Заполненная форма терялась целиком при аварийном выходе (0xC0000005 в Qt)
и при закрытии программы: в базе только то, что успели сохранить кнопкой.
Шаг 04.12.2026 пишет черновик раз в 30 секунд и спрашивает о восстановлении
при следующем запуске (вопрос задаёт main.py, не __init__ окна).

Полное окно не строится: слоты вызываются у заглушки (QMainWindow + вкладки-
рекордеры), данные формы подменяются. Черновик пишется во временную папку
данных, модальные окна подменяются.
"""

import logging

import pytest
from PyQt5.QtWidgets import QMainWindow, QMessageBox

from core import data_paths, draft_store
from core.data.contract_data import ContractData
from ui.main_window.save import SaveMixin


class TabStub:
    """Вкладка-рекордер: запоминает, что в неё положили."""

    def __init__(self):
        self.calls = []

    def fill_data(self, *args):
        self.calls.append(args)


class ContractTabStub(TabStub):
    """
    Вкладка «Договор» с селектором заказчика (09.12.2026).

    Заказчик больше не отдельная вкладка: черновик ставит его селектором на
    «Договоре», поэтому заглушка запоминает и такие вызовы.
    """

    def __init__(self):
        super().__init__()
        self.customers = []

    def select_customer_record(self, record):
        self.customers.append(dict(record or {}))

    def clear_customer(self):
        self.customers.append({})


class WindowStub(SaveMixin, QMainWindow):
    """Заглушка главного окна: сбор данных и вкладки."""

    def __init__(self, data=None):
        super().__init__()
        self.driver_tab = TabStub()
        self.customer_tab = TabStub()
        self.carrier_tab = TabStub()
        self.contract_tab = ContractTabStub()
        self.vehicles_tab = TabStub()
        self.trailer_tab = TabStub()
        self.sync_calls = 0
        self._data = data
        self._draft_cleared_signature = ""

    def _collect_data(self):
        return self._data

    def _sync_loadings_to_vehicles(self):
        self.sync_calls += 1

    def _sync_unloadings_to_vehicles(self):
        self.sync_calls += 1


def filled_data() -> ContractData:
    """Заполненная форма (синтетические данные)."""
    return ContractData(
        driver={"full_name": "Иванов Иван Иванович", "passport_number": "000000"},
        customer={"full_name": "ООО «Заказчик-Тест»"},
        carrier={"full_name": "ООО «Перевозчик-Тест»"},
        vehicles=[{"vin": "EC3TEUMB0T0002608", "brand_model": "JETOUR T2"}],
        tractor={"plate_number": "O844XY196"},
        trailer={"plate_number": "71ABF18"},
        contract={"number": "2026-001", "date": "2026-12-04",
                  "route": "Чехов - Ростов-на-Дону"},
        loadings=[{"address": "Чехов, склад 1", "date": "2026-12-06"}],
        unloadings=[{"address": "Ростов, склад 2", "date": "2026-12-08"}],
    )


@pytest.fixture(autouse=True)
def isolated_root(tmp_path, monkeypatch):
    """Черновик — во временной папке данных."""
    monkeypatch.setattr(data_paths, "data_root", lambda: tmp_path)
    return tmp_path


@pytest.fixture(autouse=True)
def no_dialogs(monkeypatch):
    """Модальные окна подменяются; ответ задаётся в тесте."""
    state = {"question": QMessageBox.Yes, "warnings": []}
    monkeypatch.setattr(
        QMessageBox, "question",
        staticmethod(lambda *a, **k: state["question"]),
    )
    monkeypatch.setattr(
        QMessageBox, "warning",
        staticmethod(lambda parent, title, text, *a, **k: state["warnings"].append(text)),
    )
    return state


# ─────────────────────────────────────────────────────────────
# 1. Сборка черновика
# ─────────────────────────────────────────────────────────────

def test_draft_payload_keeps_points_inside_contract():
    """Точки маршрута лежат в разделе «contract» — откуда их читает форма."""
    window = WindowStub(filled_data())

    payload = SaveMixin._draft_payload(window)

    assert payload["driver"]["full_name"] == "Иванов Иван Иванович"
    assert payload["vehicles"][0]["vin"] == "EC3TEUMB0T0002608"
    assert payload["contract"]["loadings"][0]["address"] == "Чехов, склад 1"
    assert payload["contract"]["unloadings"][0]["date"] == "2026-12-08"


def test_autosave_writes_filled_form(isolated_root):
    """Заполненная форма попадает в черновик."""
    window = WindowStub(filled_data())

    SaveMixin._autosave_draft(window)

    document = draft_store.load_draft()
    assert document is not None
    assert document["data"]["contract"]["number"] == "2026-001"


def test_autosave_skips_empty_form(isolated_root):
    """Пустая форма не пишется: вопроса «восстановить?» без данных не будет."""
    window = WindowStub(ContractData())

    SaveMixin._autosave_draft(window)

    assert draft_store.load_draft() is None


def test_autosave_does_not_return_cleared_form(isolated_root):
    """После сохранения в базу/создания договора черновик не возвращается."""
    window = WindowStub(filled_data())
    SaveMixin._autosave_draft(window)
    assert draft_store.load_draft() is not None

    SaveMixin._clear_draft(window)          # как после «Сохранить в базу»
    SaveMixin._autosave_draft(window)       # таймер через 30 секунд

    assert draft_store.load_draft() is None


def test_autosave_resumes_after_form_changes(isolated_root):
    """Изменили форму после сохранения — черновик снова пишется."""
    window = WindowStub(filled_data())
    SaveMixin._clear_draft(window)

    window._data = filled_data()
    window._data.contract["number"] = "2026-002"
    SaveMixin._autosave_draft(window)

    document = draft_store.load_draft()
    assert document is not None
    assert document["data"]["contract"]["number"] == "2026-002"


# ─────────────────────────────────────────────────────────────
# 2. Восстановление
# ─────────────────────────────────────────────────────────────

def test_no_draft_no_prompt(isolated_root):
    """Черновика нет — вопроса нет, ничего не восстановлено."""
    window = WindowStub(filled_data())

    assert SaveMixin._maybe_restore_draft(window) is False
    assert window.driver_tab.calls == []


def test_restore_on_yes(isolated_root, no_dialogs):
    """«Да» — данные расходятся по вкладкам, черновик удаляется."""
    draft_store.save_draft({
        "driver": {"full_name": "Иванов Иван Иванович"},
        "customer": {"full_name": "ООО «Заказчик-Тест»"},
        "carrier": {},
        "vehicles": [{"vin": "EC3TEUMB0T0002608"}],
        "tractor": {"plate_number": "O844XY196"},
        "trailer": {},
        "contract": {"number": "2026-001",
                     "loadings": [{"address": "Чехов"}],
                     "unloadings": []},
    })
    window = WindowStub(filled_data())

    assert SaveMixin._maybe_restore_draft(window) is True

    assert window.driver_tab.calls
    # Заказчик — через селектор на вкладке «Договор».
    assert window.contract_tab.customers == [{"full_name": "ООО «Заказчик-Тест»"}]
    assert window.contract_tab.calls
    assert window.vehicles_tab.calls
    assert window.trailer_tab.calls
    assert window.sync_calls == 2, "списки точек не пересобраны"
    assert draft_store.load_draft() is None


def test_restore_on_no_removes_draft(isolated_root, no_dialogs):
    """«Нет» — форма не трогается, черновик удаляется."""
    no_dialogs["question"] = QMessageBox.No
    draft_store.save_draft({"driver": {"full_name": "Иванов Иван Иванович"}})
    window = WindowStub(filled_data())

    assert SaveMixin._maybe_restore_draft(window) is False

    assert window.driver_tab.calls == []
    assert draft_store.load_draft() is None


def test_empty_draft_is_cleared_without_prompt(isolated_root, no_dialogs):
    """Черновик без данных удаляется молча — вопроса не будет."""
    draft_store.save_draft({"driver": {"full_name": ""}, "customer": {}})
    window = WindowStub(filled_data())

    assert SaveMixin._maybe_restore_draft(window) is False
    assert window.driver_tab.calls == []
    assert draft_store.load_draft() is None


def test_restore_failure_warns_and_keeps_running(isolated_root, no_dialogs):
    """Сбой раскладки по вкладкам — предупреждение, программа работает."""
    draft_store.save_draft({"driver": {"full_name": "Иванов Иван Иванович"}})
    window = WindowStub(filled_data())

    def broken_fill(*args, **kwargs):
        raise RuntimeError("вкладка сломана")

    window.driver_tab.fill_data = broken_fill

    assert SaveMixin._maybe_restore_draft(window) is False
    assert no_dialogs["warnings"], "оператор не узнал о сбое"


# ─────────────────────────────────────────────────────────────
# 3. Логи без ПДн
# ─────────────────────────────────────────────────────────────

def test_logs_do_not_contain_personal_data(isolated_root, caplog):
    """В журнале — факты, а не ФИО, паспорт и адреса."""
    window = WindowStub(filled_data())

    with caplog.at_level(logging.DEBUG, logger="ui.main_window"):
        SaveMixin._autosave_draft(window)
        SaveMixin._maybe_restore_draft(window)
        SaveMixin._clear_draft(window)

    text = "\n".join(record.getMessage() for record in caplog.records)
    assert "Иванов" not in text
    assert "000000" not in text
    assert "Чехов" not in text
    assert "autosave" not in text  # путь к файлу тоже не нужен
