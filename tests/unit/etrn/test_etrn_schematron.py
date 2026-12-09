# -*- coding: utf-8 -*-
"""
Проверки правил Schematron из схемы Т1 (то, чего не ловит XSD).

В XSD встроены 102 правила (``sch:assert``): lxml их не исполняет, поэтому
часть проверена в коде. Здесь — те, что касаются наших данных:

* водитель: ИНН физлица ЛИБО полный набор реквизитов ВУ (правила 43–46);
* подписант по доверенности (СтатПодп 2 или 5) требует её реквизитов
  (правило 86);
* документ-основание: ``ИдДок`` либо наименование, номер и дата
  (правила 2–5, 8–15 и аналогичные для других блоков).
"""

import importlib.util
from pathlib import Path

import pytest


def _helpers():
    """sample() и build_xml() из соседнего теста: tests не пакет."""
    path = Path(__file__).with_name("test_etrn_t1.py")
    spec = importlib.util.spec_from_file_location("etrn_t1_helpers", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def helpers():
    return _helpers()


def _data(helpers):
    return helpers.sample()


# ─────────────────────────────────────────────────────────────
# Водитель: ИНН или полное ВУ
# ─────────────────────────────────────────────────────────────

def test_driver_with_full_licence_is_valid(helpers):
    """Полный набор ВУ без ИНН — допустимо (базовый sample)."""
    from core.etrn.t1 import validate

    problems = validate(_data(helpers))

    assert not any("водитель" in problem for problem in problems)


def test_driver_without_inn_and_licence_is_error(helpers):
    """Нет ни ИНН, ни ВУ — накладную отклонят по правилам 43–46."""
    from core.etrn.t1 import validate

    data = _data(helpers)
    data["driver"] = {"fio": "Иванов Иван Иванович", "phone": "+79001112233"}

    problems = validate(data)

    assert any("нет ни ИНН, ни водительского удостоверения" in problem
               for problem in problems)


def test_driver_with_partial_licence_is_error(helpers):
    """Серия и номер без даты выдачи — неполный ВУ (типичная ошибка)."""
    from core.etrn.t1 import validate

    data = _data(helpers)
    data["driver"].pop("license_date", None)

    problems = validate(data)

    assert any("серия, номер и дата выдачи ВУ" in problem for problem in problems)


def test_driver_inn_and_licence_together_is_error(helpers):
    """ИНН и ВУ одновременно — взаимоисключающие наборы правил 43–46."""
    from core.etrn.t1 import validate

    data = _data(helpers)
    data["driver"]["inn"] = "770912345678"

    problems = validate(data)

    assert any("что-то одно — ИНН или данные" in problem for problem in problems)


def test_driver_inn_without_licence_is_valid(helpers):
    """ИНН физлица вместо ВУ — допустимо."""
    from core.etrn.t1 import validate

    data = _data(helpers)
    data["driver"] = {
        "fio": "Иванов Иван Иванович", "phone": "+79001112233",
        "inn": "770912345678",
    }

    problems = validate(data)

    assert not any("водитель" in problem for problem in problems)


# ─────────────────────────────────────────────────────────────
# Подписант по доверенности
# ─────────────────────────────────────────────────────────────

def test_attorney_required_for_delegate_signer(helpers):
    """СтатПодп 2 (представитель) без реквизитов доверенности — ошибка."""
    from core.etrn.t1 import validate

    data = _data(helpers)
    data["signer"]["status"] = "2"

    problems = validate(data)

    assert any("подпись по доверенности" in problem for problem in problems)


def test_attorney_present_is_valid(helpers):
    """Доверенность указана — замечаний нет (правило 86 выполнено)."""
    from core.etrn.t1 import validate

    data = _data(helpers)
    data["signer"]["status"] = "2"
    data["signer"]["attorney"] = {"number": "МЧД-42", "date": "01.02.2026"}

    problems = validate(data)

    assert not any("подпись по доверенности" in problem for problem in problems)


def test_org_signer_needs_no_attorney(helpers):
    """СтатПодп 1 (руководитель) доверенности не требует."""
    from core.etrn.t1 import validate

    data = _data(helpers)
    data["signer"]["status"] = "1"

    problems = validate(data)

    assert not any("подпись по доверенности" in problem for problem in problems)


# ─────────────────────────────────────────────────────────────
# Документ-основание: ИдДок либо реквизиты
# ─────────────────────────────────────────────────────────────

def test_lease_document_with_id_only_is_valid(helpers):
    """Только идентификатор документа — реквизиты не нужны."""
    from core.etrn.t1 import validate

    data = _data(helpers)
    data["vehicle"]["owner_type"] = "3"
    data["vehicle"]["lease"] = {"id": "МЧД-2026-00042"}

    problems = validate(data)

    assert not any("документа-основания" in problem for problem in problems)


def test_lease_document_without_date_is_error(helpers):
    """Идентификатора нет, а дата не заполнена — ошибка."""
    from core.etrn.t1 import validate

    data = _data(helpers)
    data["vehicle"]["owner_type"] = "3"
    data["vehicle"]["lease"] = {"doc_name": "Договор аренды", "number": "7"}

    problems = validate(data)

    assert any("документа-основания" in problem for problem in problems)
