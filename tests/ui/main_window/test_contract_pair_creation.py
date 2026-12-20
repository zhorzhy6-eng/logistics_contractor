#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Связанные договоры: «Создать договор» → Экспедиторство + целевой тип.

Проверяется поток кнопки без приватных окон: цель — заглушка, которая
повторяет публичный контракт `BaseContractWindow` (конфликты, раскладка
плана, сумма, генерация), а менеджер окон — подставной. Поэтому тесты идут
и без приватной части проекта (CI).

Что подтверждается:
  * создаются ДВА файла: договор Экспедиторства и связанный документ;
  * сумма из диалога доходит до цели без искажений (итог с НДС);
  * «Перезаписать?» спрашивается только когда зеркало изменит заполненные
    оператором поля; «Да» — перенос применяется, «Нет» — нет, но сумма
    подставляется и документ создаётся;
  * «Отмена» в диалоге не создаёт ничего;
  * без менеджера окон (режим ядра) диалог не показывается и работает
    прежний поток «только Экспедиторство»;
  * публичный API окна-цели: `apply_price_amount`, `mirror_conflicts`
    (заводские значения формы не считаются вводом оператора) и
    `generate_document`.
"""

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt5.QtCore import QEvent  # noqa: E402
from PyQt5.QtWidgets import QApplication, QMessageBox, QWidget  # noqa: E402

import core.mirror as mirror_module  # noqa: E402
import ui.main_window.contract as contract_module  # noqa: E402
from ui.main_window.contract import (  # noqa: E402
    LinkedContractChoice, LinkedContractResult,
)
from ui.windows.base_window import (  # noqa: E402
    BaseContractWindow, clear_source_windows,
)
from ui.windows.manager import (  # noqa: E402
    clear_window_manager, register_window_manager,
)


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture(autouse=True)
def clean_manager():
    """Реестр менеджера окон не должен переживать тест."""
    clear_window_manager()
    yield
    clear_window_manager()


# ─────────────────────────────────────────────────────────────
# Заглушки: план зеркала, окно-цель, менеджер, генератор
# ─────────────────────────────────────────────────────────────

class FakePlan:
    """План зеркала: конфликты и данные плана."""

    def __init__(self, conflicts=(), tabs=None):
        self.conflicts = list(conflicts)
        self.tabs = dict(tabs or {"customer_tab": {"number": "ЦБ-1"}})

    def field_count(self):
        return sum(len(fields) for fields in self.tabs.values())


class StubTargetWindow:
    """
    Заглушка приватного окна-цели: публичный контракт BaseContractWindow.

    Пишет свой «документ» в отдельную папку и запоминает всё, что с ним
    делали, — по этим вызовам видно, применилось ли зеркало и какая сумма
    ушла в окно.
    """

    CONTRACT_TYPE = "formika"

    def __init__(self, output_dir):
        self.output_dir = Path(output_dir)
        self.calls = []
        self.amount = 0.0
        #: Форма и НДС, переданные в окно вместе с суммой (задача 3).
        self.entity_type = ""
        self.vat_rate = ""
        #: None — обычная генерация; "" — оператор отменил; путь — готовый.
        self.generate_result = None
        self.generate_confirmed = None
        #: Значения `unique_name` по вызовам генерации (задача 4).
        self.unique_names = []
        self.generate_calls = 0

    def mirror_conflicts(self, plan):
        self.calls.append(("conflicts", list(plan.conflicts)))
        return list(plan.conflicts)

    def apply_mirror_plan(self, plan, overwrite_existing=True):
        self.calls.append(("mirror", bool(overwrite_existing)))

    def apply_price_amount(self, amount, entity_type="", vat_rate=""):
        self.calls.append(("amount", float(amount), entity_type, vat_rate))
        self.amount = float(amount)
        self.entity_type = entity_type
        self.vat_rate = vat_rate
        return True

    def generate_document(self, confirm=True, output_dir=None, unique_name=False):
        # Кортеж вызова — прежней формы (для старых утверждений), а
        # unique_name запоминается отдельно.
        self.calls.append(("generate", confirm))
        self.generate_confirmed = confirm
        self.unique_names.append(bool(unique_name))
        self.generate_calls += 1
        if self.generate_result == "":
            return ""
        if self.generate_result:
            return self.generate_result
        folder = Path(output_dir or self.output_dir)
        folder.mkdir(parents=True, exist_ok=True)
        if self.generate_calls == 1:
            name = "Связанный документ.docx"
        else:
            # Как настоящий генератор: второй документ того же типа не
            # затирает первый, а получает свободное имя.
            name = f"Связанный документ ({self.generate_calls}).docx"
        path = folder / name
        path.write_text("stub", encoding="utf-8")
        return str(path)

    def call_names(self):
        return [name for name, *_rest in self.calls]


class FakeManager:
    """Менеджер окон: отдаёт типы и уже созданное окно-цель."""

    def __init__(self, types, window):
        self._types = tuple(types)
        self._window = window

    def contract_types(self):
        return self._types

    def window_for(self, contract_type):
        if contract_type in self._types:
            return self._window
        return None


class MultiWindowManager:
    """Менеджер окон с разными окнами-целями по типам (несколько зеркал)."""

    def __init__(self, windows):
        self._windows = dict(windows)

    def contract_types(self):
        return tuple(self._windows)

    def window_for(self, contract_type):
        return self._windows.get(contract_type)


class FakeExpeditionGenerator:
    """Генератор договора Экспедиторства: файл в своей папке."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.calls = 0

    def generate(self, data):
        self.calls += 1
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / "Договор Экспедиторства.docx"
        path.write_text("expedition", encoding="utf-8")
        return str(path)


class Recorder:
    """Запоминает вызовы (вместо лямбды в тестах)."""

    def __init__(self, result=None):
        self.calls = []
        self.result = result

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return self.result

    @property
    def called(self):
        return bool(self.calls)


# ─────────────────────────────────────────────────────────────
# Окно Экспедиторства
# ─────────────────────────────────────────────────────────────

@pytest.fixture
def window(qt_app, isolated_db, monkeypatch):
    """MainWindow без GigaChat и без блокирующих диалогов."""
    from ui.main_window import MainWindow

    monkeypatch.setattr(
        MainWindow, "_init_gigachat_client", lambda self, show_dialog=True: False
    )
    monkeypatch.setattr(QMessageBox, "information", staticmethod(
        lambda *args, **kwargs: None
    ))
    monkeypatch.setattr(QMessageBox, "critical", staticmethod(
        lambda *args, **kwargs: None
    ))
    warnings = Recorder()
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(warnings))

    win = MainWindow()
    monkeypatch.setattr(win, "_confirm_validation", Recorder(result=True))

    def keep_data(data):
        """Согласование перевозчика не меняет данные в этих тестах."""
        return data

    monkeypatch.setattr(win, "_check_driver_carrier_match", keep_data)
    yield win

    try:
        win.system_theme_watcher.stop()
    except Exception:  # noqa: BLE001 — наблюдателя может не быть
        pass
    win.force_close()
    win.deleteLater()
    app = QApplication.instance()
    if app is not None:
        app.sendPostedEvents(None, QEvent.DeferredDelete)
    clear_source_windows()


def _choose(window, monkeypatch, target_type="", amount=0.0,
            entity_type="", vat_rate=""):
    """
    Оператор выбрал зеркало в зоне «Стоимость услуг» (или не выбрал ни одного).

    Раньше helper подменял `_ask_linked_contract` — модального диалога больше
    нет. Теперь выбираем так же, как оператор: добавляем карточку в правую
    колонку блока «Стоимость услуг».
    """
    panel = window.contract_tab.linked_panel
    panel.set_target_titles(window._linked_target_titles())
    panel.clear_rows()
    if target_type:
        panel.add_row(
            target_type=target_type, amount=amount,
            entity_type=entity_type, vat_rate=vat_rate,
        )
    return panel.choices()


def _prepare(window, monkeypatch, tmp_path, plan=None, manager_types=None,
             mirror_calls=None):
    """
    Готовит поток: подставной менеджер, окно-цель, фейковый генератор.

    `mirror_from_expedition` и `supported_targets` подменяются на уровне
    модуля ui.main_window.contract — тест не зависит от приватной части.
    """
    stub = StubTargetWindow(tmp_path / "target")
    types = manager_types if manager_types is not None else ("perevozka", "formika")
    if "formika" in types:
        manager = FakeManager(types, stub)
        # Реестр держит ССЫЛКУ СЛАБУЮ: без живой ссылки менеджер соберётся
        # сборщиком сразу после регистрации.
        stub.manager = manager
        register_window_manager(manager)

    if plan is not None:
        def fake_mirror(target_window, target_type, main_window=None):
            if mirror_calls is not None:
                mirror_calls.append((target_window, target_type, main_window))
            return plan

        monkeypatch.setattr(contract_module, "mirror_from_expedition", fake_mirror)
        monkeypatch.setattr(
            contract_module, "supported_targets",
            Recorder(result=frozenset({"formika", "logistiks_rus"})),
        )

    generator = FakeExpeditionGenerator(tmp_path / "expedition")
    monkeypatch.setattr(window, "contract_generator", generator)
    return stub, generator


def _output_files(folder):
    return sorted(path.name for path in Path(folder).glob("*") if path.is_file())


# ─────────────────────────────────────────────────────────────
# Пара договоров: два файла и сумма
# ─────────────────────────────────────────────────────────────

def test_pair_creates_two_files_with_amount(window, monkeypatch, tmp_path):
    stub, generator = _prepare(window, monkeypatch, tmp_path, plan=FakePlan())
    _choose(window, monkeypatch, "formika", 150000.0)
    pair_shown = Recorder()
    single_shown = Recorder()
    monkeypatch.setattr(window, "_show_pair_created", pair_shown)
    monkeypatch.setattr(window, "_show_contract_created", single_shown)

    window._on_create_contract()

    assert generator.calls == 1
    assert _output_files(tmp_path / "expedition") == ["Договор Экспедиторства.docx"]
    assert _output_files(tmp_path / "target") == ["Связанный документ.docx"]
    assert stub.amount == pytest.approx(150000.0)
    assert ("mirror", True) in stub.calls
    assert pair_shown.called is True
    assert single_shown.called is False


def test_pair_amount_matches_the_one_entered(window, monkeypatch, tmp_path):
    """Сумма доходит до цели без искажений — включая копейки."""
    stub, _generator = _prepare(window, monkeypatch, tmp_path, plan=FakePlan())
    _choose(window, monkeypatch, "formika", 212500.50)
    monkeypatch.setattr(window, "_show_pair_created", Recorder())
    monkeypatch.setattr(window, "_show_contract_created", Recorder())

    window._on_create_contract()

    assert stub.amount == pytest.approx(212500.50)
    assert ("mirror", True) in stub.calls


def test_pair_uses_registered_target_window(window, monkeypatch, tmp_path):
    """Окно цели берётся из менеджера; тип и сумма — из выбора."""
    stub, _generator = _prepare(window, monkeypatch, tmp_path, plan=FakePlan())
    _choose(window, monkeypatch, "formika", 1000.0)
    monkeypatch.setattr(window, "_show_pair_created", Recorder())
    monkeypatch.setattr(window, "_show_contract_created", Recorder())

    window._on_create_contract()

    assert ("generate", True) in stub.calls
    assert stub.generate_confirmed is True


# ─────────────────────────────────────────────────────────────
# Вопрос «Перезаписать?»
# ─────────────────────────────────────────────────────────────

def test_no_conflicts_means_no_question(window, monkeypatch, tmp_path):
    """Заводские значения цели вопрос не вызывают."""
    stub, _generator = _prepare(window, monkeypatch, tmp_path, plan=FakePlan())

    def fail(_title):
        raise AssertionError("вопрос «Перезаписать?» не должен задаваться")

    monkeypatch.setattr(window, "_ask_overwrite_target", fail)
    _choose(window, monkeypatch, "formika", 1000.0)
    monkeypatch.setattr(window, "_show_pair_created", Recorder())
    monkeypatch.setattr(window, "_show_contract_created", Recorder())

    window._on_create_contract()

    assert ("mirror", True) in stub.calls


def test_conflicts_yes_applies_mirror(window, monkeypatch, tmp_path):
    plan = FakePlan(conflicts=[("driver_tab", "full_name", "Петров", "Иванов")])
    stub, _generator = _prepare(window, monkeypatch, tmp_path, plan=plan)
    asked = Recorder(result=True)
    monkeypatch.setattr(window, "_ask_overwrite_target", asked)
    _choose(window, monkeypatch, "formika", 1000.0)
    monkeypatch.setattr(window, "_show_pair_created", Recorder())
    monkeypatch.setattr(window, "_show_contract_created", Recorder())

    window._on_create_contract()

    assert asked.called is True
    assert ("mirror", True) in stub.calls


def test_conflicts_no_keeps_data_but_sets_amount_and_generates(
        window, monkeypatch, tmp_path):
    """«Нет» — зеркало не применяется, сумма и документ — да."""
    plan = FakePlan(conflicts=[("driver_tab", "full_name", "Петров", "Иванов")])
    stub, _generator = _prepare(window, monkeypatch, tmp_path, plan=plan)
    monkeypatch.setattr(window, "_ask_overwrite_target", Recorder(result=False))
    _choose(window, monkeypatch, "formika", 175000.0)
    monkeypatch.setattr(window, "_show_pair_created", Recorder())
    monkeypatch.setattr(window, "_show_contract_created", Recorder())

    window._on_create_contract()

    assert "mirror" not in stub.call_names()
    assert stub.amount == pytest.approx(175000.0)
    assert "generate" in stub.call_names()
    assert _output_files(tmp_path / "target") == ["Связанный документ.docx"]


# ─────────────────────────────────────────────────────────────
# Отмена и ветки без пары
# ─────────────────────────────────────────────────────────────

def test_cancel_in_legacy_dialog_creates_nothing(window, monkeypatch, tmp_path):
    """Резервный путь: у вкладки нет зоны зеркала — работает прежний диалог."""
    _stub, generator = _prepare(window, monkeypatch, tmp_path)
    # Вкладка без встроенной зоны: метода linked_choices нет.
    monkeypatch.setattr(window.contract_tab, "linked_choices", None)
    monkeypatch.setattr(
        window, "_ask_linked_contract", Recorder(result=None)
    )

    window._on_create_contract()

    assert generator.calls == 0
    assert not (tmp_path / "expedition").exists()
    assert not (tmp_path / "target").exists()


def test_mirrors_do_not_open_the_old_dialog(window, monkeypatch, tmp_path):
    """Модального «Создание договора» больше нет: выбор уже сделан в зоне."""
    _stub, _generator = _prepare(window, monkeypatch, tmp_path, plan=FakePlan())
    _choose(window, monkeypatch, "formika", 1000.0)
    asked = Recorder(result=None)
    monkeypatch.setattr(window, "_ask_linked_contract", asked)
    monkeypatch.setattr(window, "_show_pair_created", Recorder())
    monkeypatch.setattr(window, "_show_contract_created", Recorder())

    window._on_create_contract()

    assert asked.called is False


def test_no_mirrors_does_not_open_the_old_dialog(window, monkeypatch, tmp_path):
    """Зеркал нет — создаётся только Экспедиторство, без лишнего вопроса."""
    _stub, generator = _prepare(window, monkeypatch, tmp_path, plan=FakePlan())
    _choose(window, monkeypatch)
    asked = Recorder(result=None)
    monkeypatch.setattr(window, "_ask_linked_contract", asked)
    monkeypatch.setattr(window, "_show_contract_created", Recorder())

    window._on_create_contract()

    assert generator.calls == 1
    assert asked.called is False


def test_only_expedition_creates_one_file(window, monkeypatch, tmp_path):
    stub, generator = _prepare(window, monkeypatch, tmp_path)
    _choose(window, monkeypatch)
    pair_shown = Recorder()
    single_shown = Recorder()
    monkeypatch.setattr(window, "_show_pair_created", pair_shown)
    monkeypatch.setattr(window, "_show_contract_created", single_shown)

    window._on_create_contract()

    assert generator.calls == 1
    assert _output_files(tmp_path / "expedition") == ["Договор Экспедиторства.docx"]
    assert stub.calls == []
    assert pair_shown.called is False
    assert single_shown.called is True


def test_without_manager_dialog_is_not_shown(window, monkeypatch, tmp_path):
    """Режим ядра: связанных типов нет — диалог не появляется."""
    generator = FakeExpeditionGenerator(tmp_path / "expedition")
    monkeypatch.setattr(window, "contract_generator", generator)

    def fail(*args, **kwargs):
        raise AssertionError("без менеджера диалог не должен создаваться")

    monkeypatch.setattr(contract_module, "LinkedContractDialog", fail)
    single_shown = Recorder()
    monkeypatch.setattr(window, "_show_contract_created", single_shown)

    window._on_create_contract()

    assert generator.calls == 1
    assert single_shown.called is True


def test_plan_missing_warns_and_creates_expedition(window, monkeypatch, tmp_path):
    stub, generator = _prepare(window, monkeypatch, tmp_path, plan=None)
    # supported_targets/менеджер есть, а зеркало не собралось (нет данных).
    monkeypatch.setattr(
        contract_module, "supported_targets", Recorder(result=frozenset({"formika"}))
    )
    monkeypatch.setattr(
        contract_module, "mirror_from_expedition", Recorder(result=None)
    )
    _choose(window, monkeypatch, "formika", 1000.0)
    single_shown = Recorder()
    pair_shown = Recorder()
    monkeypatch.setattr(window, "_show_contract_created", single_shown)
    monkeypatch.setattr(window, "_show_pair_created", pair_shown)

    window._on_create_contract()

    assert generator.calls == 1
    assert single_shown.called is True
    assert pair_shown.called is False
    assert stub.calls == []


def test_cancelled_target_generation_warns(window, monkeypatch, tmp_path):
    stub, generator = _prepare(window, monkeypatch, tmp_path, plan=FakePlan())
    stub.generate_result = ""
    _choose(window, monkeypatch, "formika", 1000.0)
    single_shown = Recorder()
    pair_shown = Recorder()
    monkeypatch.setattr(window, "_show_contract_created", single_shown)
    monkeypatch.setattr(window, "_show_pair_created", pair_shown)

    window._on_create_contract()

    assert generator.calls == 1
    assert single_shown.called is True
    assert pair_shown.called is False


# ─────────────────────────────────────────────────────────────
# Несколько зеркал в одном прогоне (задача 4)
# ─────────────────────────────────────────────────────────────

def _prepare_many(window, monkeypatch, tmp_path, target_types):
    """Окна-цели на каждый тип + менеджер: несколько зеркал в одном прогоне."""
    windows = {}
    for index, target_type in enumerate(target_types):
        stub = StubTargetWindow(tmp_path / f"target_{index}_{target_type}")
        stub.CONTRACT_TYPE = target_type
        windows[target_type] = stub
    manager = MultiWindowManager(windows)
    for stub in windows.values():
        stub.manager = manager  # сильная ссылка: реестр держит слабую
    register_window_manager(manager)
    monkeypatch.setattr(
        contract_module, "supported_targets", Recorder(result=frozenset(windows))
    )

    def fake_mirror(target_window, target_type, main_window=None):
        return FakePlan()

    monkeypatch.setattr(contract_module, "mirror_from_expedition", fake_mirror)
    generator = FakeExpeditionGenerator(tmp_path / "expedition")
    monkeypatch.setattr(window, "contract_generator", generator)
    return windows, generator


def _fill_panel(window, rows):
    """Заполняет правую колонку так, как это сделал бы оператор."""
    panel = window.contract_tab.linked_panel
    panel.set_target_titles(window._linked_target_titles())
    panel.clear_rows()
    for target_type, amount in rows:
        panel.add_row(target_type=target_type, amount=amount)


def test_two_mirrors_different_types_create_two_documents(
        window, monkeypatch, tmp_path):
    """Два зеркала разных типов — два документа, у каждого своя сумма."""
    windows, generator = _prepare_many(
        window, monkeypatch, tmp_path, ("formika", "logistiks_rus")
    )
    _fill_panel(window, [("formika", 120000.0), ("logistiks_rus", 150000.0)])
    shown = Recorder()
    pair_shown = Recorder()
    single_shown = Recorder()
    monkeypatch.setattr(window, "_show_many_created", shown)
    monkeypatch.setattr(window, "_show_pair_created", pair_shown)
    monkeypatch.setattr(window, "_show_contract_created", single_shown)

    window._on_create_contract()

    assert generator.calls == 1
    assert windows["formika"].amount == pytest.approx(120000.0)
    assert windows["logistiks_rus"].amount == pytest.approx(150000.0)
    assert shown.called is True
    expedition_path, linked_paths, failures = shown.calls[0][0]
    assert str(expedition_path).endswith("Договор Экспедиторства.docx")
    assert len(linked_paths) == 2
    assert failures == []
    assert pair_shown.called is False
    assert single_shown.called is False
    assert _output_files(tmp_path / "target_0_formika") == [
        "Связанный документ.docx"
    ]
    assert _output_files(tmp_path / "target_1_logistiks_rus") == [
        "Связанный документ.docx"
    ]


def test_two_mirrors_same_type_second_uses_unique_file_name(
        window, monkeypatch, tmp_path):
    """Два зеркала одного типа: второе не затирает первый документ."""
    stub, generator = _prepare(window, monkeypatch, tmp_path, plan=FakePlan())
    _fill_panel(window, [("formika", 100000.0), ("formika", 110000.0)])
    shown = Recorder()
    monkeypatch.setattr(window, "_show_many_created", shown)
    monkeypatch.setattr(window, "_show_pair_created", Recorder())

    window._on_create_contract()

    assert generator.calls == 1
    assert stub.unique_names == [False, True]
    amounts = [call[1] for call in stub.calls if call[0] == "amount"]
    assert amounts == [pytest.approx(100000.0), pytest.approx(110000.0)]
    assert _output_files(tmp_path / "target") == [
        "Связанный документ (2).docx", "Связанный документ.docx",
    ]
    assert shown.called is True


def test_mirror_with_zero_amount_stops_before_generation(
        window, monkeypatch, tmp_path):
    """Карточка с нулевой суммой останавливает создание и показывает поле."""
    _stub, generator = _prepare(window, monkeypatch, tmp_path, plan=FakePlan())
    _fill_panel(window, [("formika", 100000.0), ("formika", 0.0)])
    warn = Recorder()
    focus = Recorder(result=True)
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(warn))
    monkeypatch.setattr(window.contract_tab, "focus_linked_problem", focus)
    showed = Recorder()
    monkeypatch.setattr(window, "_show_many_created", showed)
    monkeypatch.setattr(window, "_show_pair_created", showed)
    monkeypatch.setattr(window, "_show_contract_created", showed)

    window._on_create_contract()

    assert generator.calls == 0
    assert warn.called is True
    text = warn.calls[0][0][2]
    assert "Зеркало 2" in text
    assert "сумму" in text
    assert focus.called is True
    assert showed.called is False


def test_one_failed_mirror_does_not_cancel_others(
        window, monkeypatch, tmp_path):
    """Одно зеркало не создалось — остальные всё равно создаются."""
    windows, generator = _prepare_many(
        window, monkeypatch, tmp_path, ("formika", "logistiks_rus")
    )
    windows["formika"].generate_result = ""
    _fill_panel(window, [("formika", 100000.0), ("logistiks_rus", 150000.0)])
    shown = Recorder()
    monkeypatch.setattr(window, "_show_many_created", shown)
    monkeypatch.setattr(window, "_show_contract_created", Recorder())

    window._on_create_contract()

    assert generator.calls == 1
    _expedition, linked_paths, failures = shown.calls[0][0]
    assert len(linked_paths) == 1
    assert len(failures) == 1
    # Название — через picker_title: без приватной части «formika» не
    # зарегистрирован, и заголовок честно остаётся ключом.
    from core.contracts.picker_order import picker_title

    assert picker_title("formika") in failures[0]
    assert windows["logistiks_rus"].generate_calls == 1


def test_exception_in_one_mirror_does_not_cancel_others(
        window, monkeypatch, tmp_path):
    """Исключение в одном зеркале становится причиной, а не отменой остальных."""
    windows, generator = _prepare_many(
        window, monkeypatch, tmp_path, ("formika", "logistiks_rus")
    )

    def broken(confirm=True, output_dir=None, unique_name=False):
        raise RuntimeError("сбой генератора")

    monkeypatch.setattr(windows["formika"], "generate_document", broken)
    _fill_panel(window, [("formika", 100000.0), ("logistiks_rus", 150000.0)])
    shown = Recorder()
    monkeypatch.setattr(window, "_show_many_created", shown)
    monkeypatch.setattr(window, "_show_contract_created", Recorder())

    window._on_create_contract()

    assert generator.calls == 1
    _expedition, linked_paths, failures = shown.calls[0][0]
    assert len(linked_paths) == 1
    assert len(failures) == 1
    assert "сбой генератора" in failures[0]
    assert windows["logistiks_rus"].generate_calls == 1


# ─────────────────────────────────────────────────────────────
# Список типов для диалога
# ─────────────────────────────────────────────────────────────

def test_main_window_builds_mirror_targets_from_registered_manager(
        qt_app, window, monkeypatch):
    """
    При сборке окна вкладка сама получает цели зеркала от менеджера.

    Проверка стыка: `MainWindow._build_tabs` → `set_linked_target_titles`.
    Окно `window` из фикстуры построено без менеджера, поэтому строим новое —
    уже после регистрации менеджера (в приложении менеджер регистрируется
    до создания окна, см. main.py).
    """
    from ui.main_window import MainWindow

    stub = StubTargetWindow("unused")
    manager = FakeManager(("perevozka", "formika"), stub)
    stub.manager = manager  # сильная ссылка: реестр держит слабую
    register_window_manager(manager)
    monkeypatch.setattr(
        contract_module, "supported_targets",
        Recorder(result=frozenset({"formika", "logistiks_rus"})),
    )

    fresh = MainWindow()
    try:
        panel = fresh.contract_tab.linked_panel
        from core.contracts.picker_order import picker_title

        assert panel.target_titles() == [("formika", picker_title("formika"))]
        assert panel.add_button.isEnabled() is True
    finally:
        try:
            fresh.system_theme_watcher.stop()
        except Exception:  # noqa: BLE001 — наблюдателя может не быть
            pass
        fresh.force_close()
        fresh.deleteLater()


def test_linked_target_titles_are_manager_and_mirror_intersection(
        window, monkeypatch):
    stub = StubTargetWindow("unused")
    manager = FakeManager(("perevozka", "formika", "arenda_ts"), stub)
    stub.manager = manager  # сильная ссылка: реестр держит слабую
    register_window_manager(manager)
    monkeypatch.setattr(
        contract_module, "supported_targets",
        Recorder(result=frozenset({"formika", "logistiks_rus"})),
    )

    titles = window._linked_target_titles()

    assert [key for key, _title in titles] == ["formika"]
    assert titles[0][1]


def test_linked_target_titles_empty_without_manager(window):
    assert window._linked_target_titles() == []


# ─────────────────────────────────────────────────────────────
# Форма и НДС по умолчанию — из Экспедиторства (задача 3)
# ─────────────────────────────────────────────────────────────

def test_linked_defaults_come_from_real_expedition_tab(window):
    """
    Живая вкладка «Договор» Экспедиторства отдаёт форму и НДС.

    Это те самые значения, которые диалог создания пары показывает по
    умолчанию: «ИП без НДС» в Экспедиторстве не должен превращаться в
    «ООО, 22%» в связанном договоре.
    """
    assert window._linked_price_defaults() == ("ООО", "22%")

    window.contract_tab.entity_type.setCurrentText("ИП")
    window.contract_tab.vat_rate.setCurrentText("Без НДС")

    assert window._linked_price_defaults() == ("ИП", "Без НДС")


# ─────────────────────────────────────────────────────────────
# Источник данных (нужен приватному тесту и проверяется здесь)
# ─────────────────────────────────────────────────────────────

def test_create_linked_contract_uses_given_source(window, monkeypatch, tmp_path):
    stub, _generator = _prepare(window, monkeypatch, tmp_path, plan=FakePlan())
    mirror_calls = []
    monkeypatch.setattr(
        contract_module, "mirror_from_expedition",
        lambda target, target_type, main_window=None: mirror_calls.append(
            (target, target_type, main_window)
        ) or FakePlan(),
    )
    monkeypatch.setattr(
        contract_module, "supported_targets", Recorder(result=frozenset({"formika"}))
    )
    source = object()

    result = window._create_linked_contract(
        LinkedContractChoice("formika", 1000.0), source_window=source
    )

    assert result.is_created() is True
    assert mirror_calls and mirror_calls[0][2] is source


def test_create_linked_contract_without_manager_returns_reason(
        window, monkeypatch):
    result = window._create_linked_contract(
        LinkedContractChoice("formika", 1000.0)
    )

    assert isinstance(result, LinkedContractResult)
    assert result.is_created() is False
    assert "менеджер" in result.reason


# ─────────────────────────────────────────────────────────────
# Публичный API окна-цели
# ─────────────────────────────────────────────────────────────

class _StubTab(QWidget):
    """Вкладка-заглушка: хранит данные и принимает fill_data."""

    def __init__(self, data=None):
        super().__init__()
        self._data = dict(data or {})

    def get_data(self):
        return dict(self._data)

    def fill_data(self, data):
        self._data.update(data)


_TITLES = ("Заказчик", "Груз", "Маршрут", "Водитель", "ТС", "Стоимость")


class ProbeWindow(BaseContractWindow):
    """Подкласс каркаса с шестью вкладками-заглушками."""

    CONTRACT_TYPE = "formika"
    WINDOW_TITLE = "Тестовое окно-цель"
    TAB_CONFIGS = [(title, "contract.svg") for title in _TITLES]

    #: Заводские значения формы: «сегодняшняя дата» и пустой номер.
    DEFAULTS = {"customer_tab": {"number": "", "date": "2026-11-05"}}

    def _make_tab(self, title, icon_key):
        key = self._TAB_KEYS[_TITLES.index(title)]
        return _StubTab(self.DEFAULTS.get(key))


@pytest.fixture
def probe(qt_app, messages_off):
    win = ProbeWindow()
    yield win
    win.force_close()


@pytest.fixture
def messages_off(monkeypatch):
    """Модальные окна каркаса в offscreen не показываем."""
    monkeypatch.setattr(QMessageBox, "information", staticmethod(
        lambda *args, **kwargs: None
    ))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(
        lambda *args, **kwargs: None
    ))


def test_apply_price_amount_puts_total(probe):
    assert probe.apply_price_amount(150000.0) is True

    price = probe._tab_by_key("price_tab").get_data()
    assert price["price_with_vat"] == pytest.approx(150000.0)


def test_apply_price_amount_accepts_text_with_spaces(probe):
    assert probe.apply_price_amount("212 500,50") is True

    assert probe._tab_by_key("price_tab").get_data()["price_with_vat"] == (
        pytest.approx(212500.50)
    )


@pytest.mark.parametrize("amount", [0, 0.0, -100, "", "abc", None])
def test_apply_price_amount_rejects_bad_values(probe, amount):
    assert probe.apply_price_amount(amount) is False


def test_mirror_conflicts_ignore_factory_defaults(probe, monkeypatch):
    """Дата из формы и имя заказчика — не ввод оператора."""
    monkeypatch.setattr(
        mirror_module, "target_profiles",
        Recorder(result={"formika": {"customer_tab": {}}}),
    )
    plan = FakePlan(tabs={
        "customer_tab": {"number": "ЦБ-1", "date": "2026-09-23"},
    })

    assert probe.mirror_conflicts(plan) == []


def test_mirror_conflicts_see_operator_input(probe, monkeypatch):
    monkeypatch.setattr(
        mirror_module, "target_profiles",
        Recorder(result={"formika": {"customer_tab": {}}}),
    )
    probe._tab_by_key("customer_tab").fill_data({"number": "ФМ-7"})
    plan = FakePlan(tabs={
        "customer_tab": {"number": "ЦБ-1", "date": "2026-09-23"},
    })

    conflicts = probe.mirror_conflicts(plan)

    assert [(tab, name) for tab, name, _old, _new in conflicts] == [
        ("customer_tab", "number"),
    ]


def test_generate_document_without_collector_returns_none(probe):
    """У окна без сбора данных генерация не выдумывается."""
    assert probe.generate_document(confirm=False) is None


# ─────────────────────────────────────────────────────────────
# Сообщение «Оба договора созданы»
# ─────────────────────────────────────────────────────────────

class _FakeButton:
    def __init__(self, label):
        self.label = label


class FakeMessageBox:
    """Минимальная замена QMessageBox для проверки текста и кнопок."""

    Information = 1
    Question = 2
    ActionRole = 3
    AcceptRole = 4
    Warning = 5

    instances = []
    #: Индекс кнопки, которую «нажимает» оператор в `exec_` (None — никакую).
    auto_click = None

    def __init__(self, parent=None):
        self.title = ""
        self.text = ""
        self.info = ""
        self.buttons = []
        self.clicked = None
        FakeMessageBox.instances.append(self)

    def setWindowTitle(self, text):
        self.title = text

    def setIcon(self, icon):
        self.icon = icon

    def setText(self, text):
        self.text = text

    def setInformativeText(self, text):
        self.info = text

    def addButton(self, label, role):
        button = _FakeButton(label)
        self.buttons.append(button)
        return button

    def exec_(self):
        if FakeMessageBox.auto_click is not None:
            self.clicked = self.buttons[FakeMessageBox.auto_click]
        return 0

    def clickedButton(self):
        return self.clicked


def test_pair_message_says_both_created_and_opens_folder(window, monkeypatch,
                                                          tmp_path):
    FakeMessageBox.instances = []
    FakeMessageBox.auto_click = None
    monkeypatch.setattr(contract_module, "QMessageBox", FakeMessageBox)
    opened = Recorder(result=True)
    monkeypatch.setattr(window, "_open_folder", opened)
    first = tmp_path / "expedition" / "Договор Экспедиторства.docx"
    second = tmp_path / "expedition" / "Связанный документ.docx"
    first.parent.mkdir(parents=True)
    first.write_text("1", encoding="utf-8")
    second.write_text("2", encoding="utf-8")

    window._show_pair_created(str(first), str(second))

    box = FakeMessageBox.instances[-1]
    assert box.text == "Оба договора созданы"
    assert [button.label for button in box.buttons] == ["Открыть папку", "OK"]
    assert "Договор Экспедиторства.docx" in box.info
    assert "Связанный документ.docx" in box.info
    assert opened.called is False

    FakeMessageBox.auto_click = 0
    window._show_pair_created(str(first), str(second))

    assert opened.called is True
    assert opened.calls[-1][0][0] == str(first.parent)


def test_pair_message_mentions_other_folder(window, monkeypatch, tmp_path):
    FakeMessageBox.instances = []
    FakeMessageBox.auto_click = None
    monkeypatch.setattr(contract_module, "QMessageBox", FakeMessageBox)
    first = tmp_path / "a" / "Экспедиторство.docx"
    second = tmp_path / "b" / "Связанный.docx"
    first.parent.mkdir(parents=True)
    second.parent.mkdir(parents=True)
    first.write_text("1", encoding="utf-8")
    second.write_text("2", encoding="utf-8")

    window._show_pair_created(str(first), str(second))

    box = FakeMessageBox.instances[-1]
    assert f"Второй документ: {second.parent}" in box.info


def test_many_message_lists_files_and_failures(window, monkeypatch, tmp_path):
    """Сводное окно: все созданные файлы и что не получилось."""
    FakeMessageBox.instances = []
    FakeMessageBox.auto_click = None
    monkeypatch.setattr(contract_module, "QMessageBox", FakeMessageBox)
    opened = Recorder(result=True)
    monkeypatch.setattr(window, "_open_folder", opened)
    folder = tmp_path / "рейс"
    folder.mkdir()
    first = folder / "Договор Экспедиторства.docx"
    second = folder / "Заявка_Логистикс_Рус.docx"
    third = folder / "Заявка_Логистикс_Рус_v2.docx"
    for path in (first, second, third):
        path.write_text("x", encoding="utf-8")

    window._show_many_created(
        str(first), [str(second), str(third)], ["«Формика»: нет данных для переноса"]
    )

    box = FakeMessageBox.instances[-1]
    assert box.text == "Договоры созданы, но не все"
    assert box.icon == FakeMessageBox.Warning
    assert box.title == "Связанные договоры"
    assert [button.label for button in box.buttons] == ["Открыть папку", "OK"]
    assert "Договор Экспедиторства.docx" in box.info
    assert "Заявка_Логистикс_Рус.docx" in box.info
    assert "Заявка_Логистикс_Рус_v2.docx" in box.info
    assert "Не создано:" in box.info
    assert "«Формика»: нет данных для переноса" in box.info
    assert opened.called is False

    FakeMessageBox.auto_click = 0
    window._show_many_created(str(first), [str(second), str(third)], [])
    assert FakeMessageBox.instances[-1].text == "Договоры созданы"
    assert opened.called is True
    assert opened.calls[-1][0][0] == str(folder)
