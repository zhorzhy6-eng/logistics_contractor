# -*- coding: utf-8 -*-
"""
Создание договора: проверка данных, генерация DOCX, диалог успеха.

Этап 6 (16.10.2026), подэтап 1.G: сюда переехали из прежнего
`ui/main_window.py` методы кнопки «Создать договор». Логика не менялась —
только переезд.

Задача 2 (05.11.2026): здесь же — быстрое создание СВЯЗАННЫХ договоров.
Раньше оператор создавал договор Экспедиторства, переходил в окно клиентского
типа, жал «Отзеркалить», отвечал на диалог конфликтов и правил сумму вручную.
Теперь при нажатии «Создать договор» появляется диалог: только Экспедиторство
или Экспедиторство + целевой тип с суммой. Целевое окно получает данные
зеркала, сумму из диалога и генерирует свой документ само; оба файла ложатся
в папку рейса.

Задача 3 (07.11.2026): в диалоге появились форма (ООО / ИП) и ставка НДС
связанного договора. Раньше окно цели оставалось с заводскими «ООО» и «22%»:
оператор оформлял Экспедиторство как «ИП без НДС», а связанный документ
печатался как ООО с налогом. Форма и НДС по умолчанию берутся из текущего
окна Экспедиторства, а в цель уходят вместе с суммой — через
`BaseContractWindow.apply_price_amount` и общий `fill_data` вкладки
«Стоимость».

Задача 4 (19.12.2026): окно «Создание договора» переехало в блок «Стоимость
услуг» (правая колонка — `ui/widgets/linked_contracts.py`). Слева оператор
заполняет договор с перевозчиком, справа добавляет одно или несколько зеркал
с китайской стороной (например, Джитуры и Гаки). Поэтому модального диалога
при «Создать договор» больше нет: выбор уже сделан в зоне. Зеркал может быть
несколько; договор того же типа, созданный вторым, получает свободное имя
файла (`..._v2.docx`), чтобы не затереть первый. Прежний диалог
(`_ask_linked_contract`) остался резервным путём для вкладки без встроенной
зоны (подставные вкладки в старых тестах).

Порядок работы кнопки (важен, менять нельзя):
  1. `_linked_choices_from_tab()` — зеркала из зоны «Стоимость услуг»
     (пусто — только Экспедиторство; зоны нет — прежний диалог);
     неполная карточка (сумма 0) останавливает создание до сбора данных;
  2. `_collect_data()` — данные со всех вкладок собираются ОДИН раз;
  3. `_check_driver_carrier_match()` — согласование перевозчика с привязкой
     водителя (отказ оператора прерывает операцию);
  4. `PerevozkaValidator().check()` — валидатор ТИПА, не базовый;
  5. `_confirm_validation()` — диалог с замечаниями;
  6. `ContractGenerator.generate()` — файл;
  7. по одному `_create_linked_contract()` на каждое зеркало (зеркало +
     сумма + документ цели); ошибка одного не отменяет остальные;
  8. `_show_contract_created()` / `_show_pair_created()` (одно зеркало) /
     `_show_many_created()` (несколько) — «Открыть папку».

Валидатор берётся прямым путём (`core.contracts.perevozka.validator`), а не
реэкспортом из `core.contract_generator`: так видно, чей это валидатор, и не
тянется лишняя зависимость от модуля генератора.
"""

import logging
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PyQt5.QtWidgets import (
    QButtonGroup, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFormLayout, QLabel, QMessageBox, QRadioButton, QVBoxLayout,
)

from core import audit
from core.contracts.perevozka.validator import PerevozkaValidator
from core.contracts.picker_order import picker_title
from core.mirror import mirror_from_expedition, supported_targets
from core.vat import (
    DEFAULT_ENTITY_TYPE, DEFAULT_VAT_RATE, ENTITY_TYPES, VAT_FREE, VAT_RATES,
    normalize_entity_type, normalize_vat_rate,
)
from db.database import journal_ready
from services.table_import.source_files import copy_imports_for_document
from ui.widgets.linked_contracts import LinkedContractChoice
from ui.windows.manager import current_window_manager

# Имя логгера задано ЯВНО (а не __name__): после переезда в пакет
# `ui.main_window.contract` прежние записи выпали бы из настройки
# `config/logging_config.py` (APP_LOGGERS = "core", "ui", "db", ...).
logger = logging.getLogger("ui.main_window")

#: Подпись режима «без связанного договора» — одна на диалог и тесты.
ONLY_EXPEDITION_LABEL = "Только Экспедиторство"

#: Формы стороны связанного договора — те же пункты, что у вкладки «Договор»
#: Экспедиторства (`core/vat.py::ENTITY_TYPES`).
ENTITY_CHOICES: Tuple[str, ...] = tuple(ENTITY_TYPES)

#: Ставки НДС, которые диалог предлагает для связанного договора. Источник —
#: общий список ядра (`core/vat.py::VAT_RATES`), но в диалог идут четыре
#: пункта из задания: «Без НДС», «0%», «10%», «22%». Ставки УСН 5% и 7%
#: оператор выбирает в самом Экспедиторстве; если такая ставка пришла
#: значением по умолчанию, она добавляется в список (см. `_vat_choices`),
#: чтобы подсказка не подменяла выбор оператора.
LINKED_VAT_CHOICES: Tuple[str, ...] = tuple(
    rate for rate in VAT_RATES if rate in (VAT_FREE, "0%", "10%", "22%")
)


def _vat_choices(default: str) -> Tuple[str, ...]:
    """
    Пункты списка НДС диалога с гарантированным значением по умолчанию.

    Обычно это ровно `LINKED_VAT_CHOICES`. Если в Экспедиторстве выбрана
    ставка вне четвёрки (5% или 7% — УСН), она добавляется последней:
    подставлять вместо неё 22% значило бы молча изменить договор.
    """
    if default and default not in LINKED_VAT_CHOICES:
        return LINKED_VAT_CHOICES + (default,)
    return LINKED_VAT_CHOICES


#: `LinkedContractChoice` теперь живёт рядом с зоной зеркала
#: (`ui/widgets/linked_contracts.py`): им пользуются и панель, и главное окно.
#: Импорт выше сохраняет прежний путь `ui.main_window.contract` для тестов.
#: Старый диалог ниже оставлен резервным путём для вкладки без зоны зеркала.

@dataclass(frozen=True)
class LinkedContractResult:
    """
    Итог создания связанного договора.

    path пустой — второй документ не создан, причина в reason (её видит
    оператор). Исключения генератора сюда не заворачиваются: их ловит
    вызывающий и показывает отдельным сообщением.
    """

    path: str = ""
    reason: str = ""

    def is_created(self) -> bool:
        """Создан ли связанный документ."""
        return bool(self.path)


class LinkedContractDialog(QDialog):
    """
    Выбор при «Создать договор»: только Экспедиторство или пара с типом.

    Радиокнопки строятся по списку типов-целей (те, у которых есть кнопка
    «Отзеркалить»); поля формы, НДС и суммы появляются только при выборе
    пары и говорят, к какому типу относятся. «Создать» недоступно, пока
    сумма пары не положительна: нулевая сумма в бланке бессмысленна.

    Форма и ставка НДС относятся к СВЯЗАННОМУ договору и по умолчанию
    приходят из текущего окна Экспедиторства (см.
    `ContractMixin._linked_price_defaults`): если Экспедиторство оформляется
    как «ИП без НДС», связанный документ должен быть таким же, а не
    заводским «ООО, 22%».
    """

    def __init__(self, target_titles: Sequence[Tuple[str, str]],
                 parent=None, entity_type: str = "", vat_rate: str = ""):
        """
        :param target_titles: [(ключ типа, подпись)] — цели зеркала.
        :param parent: родительское окно.
        :param entity_type: форма связанного договора по умолчанию
            (пусто или неизвестно — «ООО», как у вкладки «Договор»).
        :param vat_rate: ставка НДС по умолчанию (пусто или неизвестно —
            «22%»).
        """
        super().__init__(parent)
        self.setWindowTitle("Создание договора")
        self.setModal(True)

        #: Ключ типа → радиокнопка ("" — только Экспедиторство).
        self.radios: Dict[str, QRadioButton] = {}
        self._titles: Dict[str, str] = dict(target_titles)

        # Значения по умолчанию — из Экспедиторства, но только те, что
        # понимает ядро: мусор в данных не должен попадать в бланк цели.
        self._default_entity = (
            normalize_entity_type(entity_type) or DEFAULT_ENTITY_TYPE
        )
        self._default_vat = normalize_vat_rate(vat_rate) or DEFAULT_VAT_RATE

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        hint = QLabel(
            "Создать только договор Экспедиторства или сразу пару: "
            "договор Экспедиторства и связанный договор другого типа?"
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self._group = QButtonGroup(self)
        only = QRadioButton(ONLY_EXPEDITION_LABEL)
        only.setChecked(True)
        self._group.addButton(only, 0)
        self.radios[""] = only
        layout.addWidget(only)

        for index, (key, title) in enumerate(target_titles, start=1):
            radio = QRadioButton(f"Экспедиторство + {title}")
            self._group.addButton(radio, index)
            self.radios[key] = radio
            layout.addWidget(radio)

        form = QFormLayout()

        # ── Форма и ставка НДС связанного договора ──
        # Подписи с двоеточием — как в задании; прячутся вместе с полями,
        # когда выбран режим «только Экспедиторство».
        self.entity_label = QLabel("Форма:")
        self.entity_type = QComboBox()
        self.entity_type.addItems(list(ENTITY_CHOICES))
        self.entity_type.setCurrentText(self._default_entity)
        self.entity_type.setToolTip(
            "Форма стороны в связанном договоре: от неё зависит бланк "
            "(например, у Логистикса отдельные бланки ООО и ИП)"
        )
        form.addRow(self.entity_label, self.entity_type)

        self.vat_label = QLabel("НДС:")
        self.vat_rate = QComboBox()
        self.vat_rate.addItems(list(_vat_choices(self._default_vat)))
        self.vat_rate.setCurrentText(self._default_vat)
        self.vat_rate.setToolTip(
            "Ставка НДС связанного договора. «Без НДС» — не плательщик "
            "налога (УСН до 20 млн ₽), «0%» — ставка есть, налог нулевой"
        )
        form.addRow(self.vat_label, self.vat_rate)

        # ── Сумма: ИТОГ, база без НДС и налог считаются из неё ──
        self.amount_label = QLabel("")
        self.amount = QDoubleSpinBox()
        self.amount.setDecimals(2)
        self.amount.setRange(0.0, 1_000_000_000.0)
        self.amount.setSingleStep(1000.0)
        self.amount.setGroupSeparatorShown(True)
        self.amount.setValue(0.0)
        form.addRow(self.amount_label, self.amount)
        layout.addLayout(form)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        )
        self.buttons.button(QDialogButtonBox.Ok).setText("Создать")
        self.buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

        for radio in self.radios.values():
            radio.toggled.connect(self._on_mode_changed)
        self.amount.valueChanged.connect(self._on_amount_changed)

        self._refresh_amount_field()

    # ---------------------------------------------------------
    # Состояние диалога
    # ---------------------------------------------------------
    def selected_target(self) -> str:
        """Ключ выбранного типа-цели или "" (только Экспедиторство)."""
        for key, radio in self.radios.items():
            if radio.isChecked():
                return key
        return ""

    def choice(self) -> LinkedContractChoice:
        """Выбор оператора (после `exec_() == Accepted`)."""
        target = self.selected_target()
        if not target:
            return LinkedContractChoice()
        return LinkedContractChoice(
            target_type=target,
            amount=float(self.amount.value()),
            entity_type=self.entity_type.currentText(),
            vat_rate=self.vat_rate.currentText(),
        )

    def _on_mode_changed(self, checked: bool = False) -> None:
        """Переключение режима: показать/спрятать поля пары."""
        self._refresh_amount_field()

    def _on_amount_changed(self, value: float = 0.0) -> None:
        """Сумма изменилась: пересчитать доступность «Создать»."""
        self._refresh_ok()

    def _refresh_amount_field(self) -> None:
        """Поля пары видны только для неё; подпись суммы называет тип."""
        target = self.selected_target()
        linked = bool(target)
        for widget in (
            self.entity_label, self.entity_type,
            self.vat_label, self.vat_rate,
            self.amount_label, self.amount,
        ):
            widget.setVisible(linked)
        if linked:
            title = self._titles.get(target, target)
            self.amount_label.setText(
                f"Сумма (Итог) для «{title}», ₽:"
            )
        self._refresh_ok()

    def _refresh_ok(self) -> None:
        """«Создать» доступно, если сумма пары положительна."""
        button = self.buttons.button(QDialogButtonBox.Ok)
        if button is None:
            return
        target = self.selected_target()
        button.setEnabled(not target or self.amount.value() > 0)


class ContractMixin:
    """
    Создание договора DOCX и сообщение о результате.

    Своего `__init__` у миксина нет: генератор (`self.contract_generator`),
    вкладки и статус-бар готовит `MainWindow.__init__` вместе с
    `LayoutMixin`.
    """

    def _on_create_contract(self):
        logger.info("Нажата кнопка «Создать договор»")
        self._log_ui_action("нажата кнопка «Создать договор»")
        try:
            # 1. Зеркала уже выбраны в зоне «Стоимость услуг». Если у вкладки
            # такой зоны нет (подставная вкладка) — прежний диалог.
            choices = self._linked_choices_from_tab()
            if choices is None:
                choice = self._ask_linked_contract()
                if choice is None:
                    logger.info("Создание договора отменено на выборе режима")
                    self.statusBar().showMessage("Договор не создан — отменено", 5000)
                    return
                choices = [choice] if choice.is_linked() else []
            elif choices:
                problem = self._linked_validation_problem()
                if problem:
                    logger.info(
                        "Создание договора: карточка зеркала заполнена не полностью"
                    )
                    self.statusBar().showMessage(
                        "Договор не создан — заполните зеркало", 5000
                    )
                    QMessageBox.warning(self, "Зеркало с китайцами", problem)
                    self._focus_linked_problem()
                    return

            logger.info("Создание договора: сбор данных")
            data = self._collect_data()

            # Перевозчик из карточки водителя: подстановка или предупреждение
            # о расхождении (ШАГ «Привязка водителей к перевозчикам»).
            data = self._check_driver_carrier_match(data)
            if data is None:
                self.statusBar().showMessage(
                    "Договор не создан — перевозчики не совпадают", 5000
                )
                return

            logger.info("Создание договора: проверка данных")
            # Валидатор ТИПА, а не базовый: у перевозки есть свои замечания
            # (например, длины БИК и корр. счёта — ШАГ FIX-6, часть A3).
            # Диалог подтверждения — тот же (_confirm_validation ниже).
            report = PerevozkaValidator().check(data)
            if not self._confirm_validation(report):
                logger.info("Генерация договора отменена пользователем после проверки")
                audit.log_denied("contract_created", "проверка данных не пройдена")
                self.statusBar().showMessage("Договор не создан — исправьте данные", 5000)
                return

            logger.info("Создание договора: генерация файла")
            path = self.contract_generator.generate(data)
            logger.info(f"Договор создан: {path}")
            # Загруженный в импорт Excel — рядом с договором (ETRN-61):
            # через месяц видно, откуда взялись машины рейса.
            copy_imports_for_document(path)
            # Созданный договор сразу становится строкой журнала (08.12.2026):
            # раньше «Создать договор» в базу не писал, и в журнале оператора
            # не было половины договоров — только те, где он дополнительно
            # нажимал «Сохранить в базу».
            self._register_contract_in_journal(data, path)
            # Договор готов — черновик формы больше не нужен (в нём ПДн).
            # autosave-таймер продолжает работать: если оператор заполнит
            # форму заново, черновик появится снова.
            self._clear_draft()
            audit.log_event(
                "contract_created",
                contract_number=data.contract.get("number", ""),
                file=os.path.basename(path),
                mode=data.contract.get("carrier_type", ""),
            )

            if not choices:
                self._show_contract_created(path)
                return

            # 7. По договору-зеркалу на каждую карточку. Ошибка одного
            # зеркала не отменяет остальные: итог покажет одно окно.
            results = self._create_linked_contracts(choices)
            self._show_linked_results(path, results)
        except Exception as e:
            logger.exception("Ошибка при создании договора")
            audit.log_event("contract_creation_failed", result="error")
            QMessageBox.critical(
                self, "Ошибка", f"Не удалось создать договор:\n{e}"
            )

    # ---------------------------------------------------------
    # Зеркало из зоны «Стоимость услуг» (задача 4)
    # ---------------------------------------------------------

    def _linked_choices_from_tab(self) -> Optional[List[LinkedContractChoice]]:
        """
        Зеркала, выбранные в зоне «Стоимость услуг» вкладки «Договор».

        :return: список выбранных зеркал; пустой список — зеркал нет, будет
            создан только договор Экспедиторства; None — у вкладки нет
            встроенной зоны зеркала, работает прежний диалог.
        """
        tab = getattr(self, "contract_tab", None)
        getter = getattr(tab, "linked_choices", None)
        if not callable(getter):
            return None
        try:
            raw = getter() or []
            # Карточки не отфильтровываем: карточка без типа — это ошибка
            # заполнения, её ловит `_linked_validation_problem`, а не тихий
            # пропуск зеркала при создании.
            return [
                choice for choice in raw
                if isinstance(choice, LinkedContractChoice)
            ]
        except Exception as e:  # noqa: BLE001 — старая вкладка не должна ронять кнопку
            logger.error(
                "Зеркало: выбор из вкладки не прочитан (%s)", type(e).__name__
            )
            return None

    def _linked_validation_problem(self) -> str:
        """Причина, по которой карточки зеркала ещё нельзя создавать."""
        tab = getattr(self, "contract_tab", None)
        checker = getattr(tab, "linked_validation_problem", None)
        if not callable(checker):
            return ""
        try:
            return str(checker() or "")
        except Exception as e:  # noqa: BLE001 — проверка не важнее кнопки
            logger.error(
                "Зеркало: проверка карточек не выполнена (%s)", type(e).__name__
            )
            return ""

    def _focus_linked_problem(self) -> bool:
        """Фокус в первое проблемное поле зеркала (оператор видит, что не так)."""
        tab = getattr(self, "contract_tab", None)
        focus = getattr(tab, "focus_linked_problem", None)
        if not callable(focus):
            return False
        try:
            return bool(focus())
        except Exception as e:  # noqa: BLE001 — фокус не важнее сообщения
            logger.debug("Зеркало: фокус не поставлен (%s)", type(e).__name__)
            return False

    def _create_linked_contracts(
        self, choices: Sequence[LinkedContractChoice]
    ) -> List[Tuple[LinkedContractChoice, LinkedContractResult]]:
        """
        Создаёт все выбранные зеркала по очереди.

        Договор того же типа, что уже создан в этом прогоне, получает
        `unique_name=True`: генератор берёт свободное имя (`..._v2.docx`) и
        не затирает предыдущий документ. Исключение одного зеркала не
        отменяет остальные — оно возвращается как результат с причиной.

        :return: [(выбор, результат)] в порядке карточек.
        """
        results: List[Tuple[LinkedContractChoice, LinkedContractResult]] = []
        for index, choice in enumerate(choices):
            repeat = any(
                previous.target_type == choice.target_type
                for previous in choices[:index]
            )
            logger.info(
                "Создание связанного договора: тип=%s, №%s из %s%s",
                choice.target_type, index + 1, len(choices),
                " (повтор типа — свободное имя файла)" if repeat else "",
            )
            try:
                result = self._create_linked_contract(
                    choice, unique_name=repeat
                )
            except Exception as e:  # noqa: BLE001 — первый договор уже создан
                logger.exception("Связанный договор: ошибка создания")
                audit.log_event("linked_contract_creation_failed", result="error")
                reason = str(e) or type(e).__name__
                results.append((choice, LinkedContractResult(reason=reason)))
                continue

            if result.is_created():
                audit.log_event(
                    "linked_contract_created",
                    target_type=choice.target_type,
                    file=os.path.basename(result.path),
                )
            else:
                logger.warning(
                    "Связанный договор не создан (тип=%s): %s",
                    choice.target_type, result.reason,
                )
            results.append((choice, result))
        return results

    def _show_linked_results(
        self,
        expedition_path: str,
        results: Sequence[Tuple[LinkedContractChoice, LinkedContractResult]],
    ) -> None:
        """
        Итог создания зеркал: одно — как раньше «Оба договора созданы»,
        несколько — одно сводное окно со списком файлов и неудач.
        """
        created = [result.path for _choice, result in results if result.is_created()]

        if len(results) == 1:
            choice, result = results[0]
            if result.is_created():
                self._show_pair_created(expedition_path, result.path)
            else:
                QMessageBox.warning(
                    self, "Связанный договор",
                    "Договор Экспедиторства создан.\n"
                    f"Связанный договор не создан: {result.reason}"
                )
                self._show_contract_created(expedition_path)
            return

        failures = []
        for index, (choice, result) in enumerate(results, start=1):
            if result.is_created():
                continue
            failures.append(
                f"Зеркало {index}: «{picker_title(choice.target_type)}» — "
                f"{result.reason}"
            )
        self._show_many_created(expedition_path, created, failures)

    def _show_many_created(
        self,
        expedition_path: str,
        linked_paths: Sequence[str],
        failures: Optional[Sequence[str]] = None,
    ) -> None:
        """
        Сводное окно, когда зеркал несколько (или часть из них не создалась).

        Оператор видит одним взглядом все файлы и что осталось сделать;
        кнопка «Открыть папку» открывает папку договора Экспедиторства.
        """
        failure_list = list(failures or [])
        expedition_folder = os.path.dirname(os.path.abspath(expedition_path))
        other_folders: List[str] = []
        lines = [os.path.basename(expedition_path)]
        for path in linked_paths:
            lines.append(os.path.basename(path))
            folder = os.path.dirname(os.path.abspath(path))
            if folder != expedition_folder and folder not in other_folders:
                other_folders.append(folder)
        lines.append("")
        lines.append(f"Папка: {expedition_folder}")
        for folder in other_folders:
            lines.append(f"Другой документ: {folder}")
        if failure_list:
            lines.append("")
            lines.append("Не создано:")
            lines.extend(f"• {failure}" for failure in failure_list)

        box = QMessageBox(self)
        box.setWindowTitle("Связанные договоры" if failure_list else "Успех")
        box.setIcon(
            QMessageBox.Warning if failure_list else QMessageBox.Information
        )
        if failure_list and not linked_paths:
            box.setText("Договор Экспедиторства создан, но зеркала не созданы")
        elif failure_list:
            box.setText("Договоры созданы, но не все")
        else:
            box.setText("Договоры созданы")
        box.setInformativeText("\n".join(lines))

        open_button = box.addButton("Открыть папку", QMessageBox.ActionRole)
        box.addButton("OK", QMessageBox.AcceptRole)
        box.exec_()

        if box.clickedButton() is open_button:
            self._log_ui_action("диалог связанных договоров: «Открыть папку»")
            self._open_folder(expedition_folder)
        else:
            self._log_ui_action("диалог связанных договоров закрыт")

    # ---------------------------------------------------------
    # Договор в журнал (шаг «журнал: восстановление и чистка»)
    # ---------------------------------------------------------
    def _register_contract_in_journal(self, data, path: str) -> Optional[int]:
        """
        Записывает созданный договор в базу вместе с настоящей папкой рейса.

        Что было не так до 08.12.2026: «Создать договор» в базу не писал
        ничего, поэтому в журнале оказывались только те договоры, по которым
        оператор ДОПОЛНИТЕЛЬНО нажимал «Сохранить в базу» — из 25 документов
        в `output/` в базе было 12. А у сохранённых не находилась папка:
        журнал пересчитывал её имя из полей, а маршрут попадал в базу уже
        после сохранения (импорт таблицы) и в базе оставался пустым.

        Здесь папка берётся у самого генератора (`os.path.dirname(path)`), то
        есть ровно та, куда лёг документ. Ошибка записи генерацию не отменяет:
        документ уже создан, а оператор получает сообщение в статус-баре.

        :param data: данные, по которым создан документ (ContractData);
        :param path: путь готового документа.
        :return: ID договора в журнале или None.
        """
        folder = os.path.dirname(os.path.abspath(path))
        self._last_contract_folder = folder
        try:
            if not journal_ready():
                logger.info("Журнал: база не инициализирована — запись пропущена")
                return None
            # references="find": справочники не правятся — генерация документа
            # не должна молча менять карточки заказчика/перевозчика (полный
            # UPDATE затирает поля, которых нет в форме). Снимок формы в
            # строке журнала сохраняет все данные для восстановления.
            return self._save_contract_to_db(
                data, ride_folder=folder, references="find"
            )
        except Exception as error:  # noqa: BLE001 — документ уже создан
            logger.warning(
                "Договор создан, но в журнал не записан (%s)",
                type(error).__name__,
                exc_info=True,
            )
            audit.log_event("journal_write_failed", result="error")
            try:
                self.statusBar().showMessage(
                    "Договор создан, но в журнал не записан — проверьте базу данных",
                    10000,
                )
            except Exception:  # noqa: BLE001 — статус-бар может быть не готов
                pass
            return None

    # ---------------------------------------------------------
    # Связанные договоры (задача 2)
    # ---------------------------------------------------------

    def _linked_target_titles(self) -> List[Tuple[str, str]]:
        """
        Типы-цели для диалога: фабрики менеджера окон ∩ цели зеркала.

        Менеджер — единственный, кто знает, какие окна реально можно
        открыть; `supported_targets()` — те, у которых есть кнопка
        «Отзеркалить». Пересечение и даёт список «Экспедиторство + [Тип]».

        Пустой список — нормальный режим: менеджер не зарегистрирован
        (тесты, запуск без окна) или приватной части нет. Тогда диалог не
        показывается, и кнопка работает как раньше.
        """
        manager = current_window_manager()
        if manager is None:
            logger.debug("Связанные договоры: менеджер окон не зарегистрирован")
            return []

        try:
            available = tuple(manager.contract_types())
        except Exception as e:  # noqa: BLE001 — менеджер не должен ронять кнопку
            logger.error(
                "Связанные договоры: менеджер не отдал список типов (%s)",
                type(e).__name__,
            )
            return []

        try:
            targets = supported_targets()
        except Exception as e:  # noqa: BLE001 — реестр зеркала не обязателен
            logger.error(
                "Связанные договоры: список целей зеркала недоступен (%s)",
                type(e).__name__,
            )
            return []

        return [(key, picker_title(key)) for key in available if key in targets]

    def _linked_price_defaults(self) -> Tuple[str, str]:
        """
        Форма и ставка НДС связанного договора по умолчанию.

        Берутся из текущего окна Экспедиторства (`contract_tab`): оператор
        уже выбрал там форму и НДС, и связанный документ должен наследовать
        их. Раньше цель оставалась с заводскими «ООО» и «22%» — договор
        Экспедиторства «ИП без НДС» давал связанный документ ООО с налогом.

        Вкладка может не отдать значения (заглушка в тесте, окно без
        формы) — тогда возвращаются заводские значения ядра. Исключение
        вкладки диалог не роняет: подсказка не важнее создания договора.

        :return: (форма, ставка) — всегда значения из списков ядра.
        """
        tab = getattr(self, "contract_tab", None)
        entity_value, rate_value = "", ""
        try:
            getter = getattr(tab, "current_entity_type", None)
            if callable(getter):
                entity_value = getter()
            getter = getattr(tab, "current_vat_rate", None)
            if callable(getter):
                rate_value = getter()
        except Exception as e:  # noqa: BLE001 — подсказка не должна ронять диалог
            logger.warning(
                "Связанные договоры: форма и НДС из окна не прочитаны (%s)",
                type(e).__name__,
            )

        entity = normalize_entity_type(entity_value) or DEFAULT_ENTITY_TYPE
        rate = normalize_vat_rate(rate_value) or DEFAULT_VAT_RATE
        logger.info(
            "Связанные договоры: форма по умолчанию=%s, НДС=%s", entity, rate
        )
        return entity, rate

    def _ask_linked_contract(self) -> Optional[LinkedContractChoice]:
        """
        Спрашивает режим создания: только Экспедиторство или пара.

        :return: выбор оператора; None — «Отмена» (ничего не создаём).
            Если связывать нечего — режим «только Экспедиторство» без
            лишнего диалога.
        """
        titles = self._linked_target_titles()
        if not titles:
            return LinkedContractChoice()

        # Форма и НДС по умолчанию — из Экспедиторства: связанный документ
        # должен повторять то, что оператор уже выбрал в текущем окне.
        entity_type, vat_rate = self._linked_price_defaults()
        dialog = LinkedContractDialog(
            titles, self, entity_type=entity_type, vat_rate=vat_rate
        )
        if dialog.exec_() != QDialog.Accepted:
            self._log_ui_action("диалог связанных договоров закрыт без создания")
            return None

        choice = dialog.choice()
        self._log_ui_action(
            "диалог связанных договоров: режим",
            linked=choice.is_linked(),
            entity=choice.entity_type or "—",
            vat=choice.vat_rate or "—",
        )
        logger.info(
            "Связанные договоры: режим выбран (связанный=%s, форма=%s, НДС=%s)",
            choice.is_linked(), choice.entity_type or "—", choice.vat_rate or "—",
        )
        return choice

    def _ask_overwrite_target(self, title: str) -> bool:
        """«Перезаписать данные в окне «[Тип]»?» — Да/Нет."""
        box = QMessageBox(self)
        box.setWindowTitle("Связанные договоры")
        box.setIcon(QMessageBox.Question)
        box.setText(f"Перезаписать данные в окне «{title}»?")
        box.setInformativeText(
            "В окне заполнены поля, которые изменит перенос из Экспедиторства.\n"
            "«Да» — заменить их данными рейса.\n"
            "«Нет» — оставить заполненное, но сумму подставить и документ создать."
        )

        yes_button = box.addButton("Да", QMessageBox.YesRole)
        no_button = box.addButton("Нет", QMessageBox.NoRole)
        box.setDefaultButton(yes_button)
        box.setEscapeButton(no_button)
        box.exec_()

        overwrite = box.clickedButton() is yes_button
        logger.info(
            "Связанные договоры: перезапись окна — %s",
            "да" if overwrite else "нет",
        )
        return overwrite

    def _create_linked_contract(
        self,
        choice: LinkedContractChoice,
        source_window: Any = None,
        unique_name: bool = False,
    ) -> LinkedContractResult:
        """
        Зеркало → цена и НДС → документ цели. Диалог успеха НЕ показывает.

        :param choice: выбранный тип, сумма (итог с НДС), форма и ставка НДС.
        :param source_window: источник данных; по умолчанию — это окно
            (Экспедиторство). Аргумент нужен тестам с подставным источником.
        :param unique_name: True — занять свободное имя файла (`..._v2.docx`),
            если такой документ уже есть. Нужно, когда в одном прогоне
            создаётся несколько зеркал одного типа: второй документ не должен
            затирать первый. Первое зеркало типа идёт как раньше (перезапись).
        :return: путь связанного документа или причина, почему его нет.
        """
        manager = current_window_manager()
        if manager is None:
            return LinkedContractResult(reason="менеджер окон недоступен")

        title = picker_title(choice.target_type)
        window = manager.window_for(choice.target_type)
        if window is None:
            return LinkedContractResult(
                reason=f"окно типа «{title}» недоступно"
            )

        source = source_window if source_window is not None else self
        plan = mirror_from_expedition(
            window, choice.target_type, main_window=source
        )
        if plan is None:
            return LinkedContractResult(
                reason="в Экспедиторстве нет данных для переноса (ВИН, адреса)"
            )

        # Вопрос «перезаписать?» — только если зеркало изменит поля, которые
        # заполнил ОПЕРАТОР. Заводские значения формы (сегодняшняя дата, имя
        # заказчика) вопрос не вызывают — их отсекает сравнение со снимком
        # вкладок, снятым при создании окна (см. base_window.mirror_conflicts).
        conflicts = window.mirror_conflicts(plan)
        if conflicts:
            if not self._ask_overwrite_target(title):
                logger.info(
                    "Связанные договоры: зеркало не применяется, "
                    "остаётся заполненное (тип=%s)", choice.target_type,
                )
                plan = None
        else:
            logger.info(
                "Связанные договоры: заполненных полей, которые изменит "
                "зеркало, нет — перенос без вопроса"
            )

        if plan is not None:
            window.apply_mirror_plan(plan, overwrite_existing=True)

        # Сумма, форма и ставка НДС уходят в цель ОДНИМ вызовом: вкладка
        # стоимости пересчитает базу по своей ставке (ИП у Логистикса
        # печатает одну сумму без НДС, Формика — сумму с НДС).
        if not window.apply_price_amount(
            choice.amount,
            entity_type=choice.entity_type,
            vat_rate=choice.vat_rate,
        ):
            return LinkedContractResult(
                reason="не удалось подставить сумму в окно цели"
            )

        if unique_name:
            path = window.generate_document(confirm=True, unique_name=True)
        else:
            # Прежний вызов без нового аргумента: подставные окна старых
            # тестов не обязаны знать про unique_name.
            path = window.generate_document(confirm=True)
        if not path:
            return LinkedContractResult(
                reason="генерация отменена после проверки данных"
            )
        return LinkedContractResult(path=str(path))

    def _show_pair_created(self, expedition_path: str, linked_path: str):
        """
        «Оба договора созданы» + «Открыть папку».

        Папка открывается та, где лежит договор Экспедиторства. Если
        связанный документ попал в другую папку (оператор отказался от
        зеркала и заполнил своё окно), это видно в тексте сообщения.
        """
        expedition_folder = os.path.dirname(os.path.abspath(expedition_path))
        linked_folder = os.path.dirname(os.path.abspath(linked_path))

        lines = [
            os.path.basename(expedition_path),
            os.path.basename(linked_path),
            "",
            f"Папка: {expedition_folder}",
        ]
        if linked_folder != expedition_folder:
            lines.append(f"Второй документ: {linked_folder}")

        box = QMessageBox(self)
        box.setWindowTitle("Успех")
        box.setIcon(QMessageBox.Information)
        box.setText("Оба договора созданы")
        box.setInformativeText("\n".join(lines))

        open_button = box.addButton("Открыть папку", QMessageBox.ActionRole)
        box.addButton("OK", QMessageBox.AcceptRole)

        box.exec_()

        if box.clickedButton() is open_button:
            self._log_ui_action("диалог пары договоров: «Открыть папку»")
            self._open_folder(expedition_folder)
        else:
            self._log_ui_action("диалог пары договоров закрыт")

    def _show_contract_created(self, path: str):
        """
        Сообщает о созданном договоре и предлагает открыть папку (Шаг 6).

        Вместо простого «ОК» добавлена кнопка «Открыть папку» — файлы лежат
        в output/, и до них больше не нужно добираться вручную.
        """
        folder = os.path.dirname(os.path.abspath(path))
        # Запоминаем папку рейса: окно ЭТрН положит XML рядом с договором,
        # а не в пересчитанную по данным подпапку (баг 07.12.2026).
        self._last_contract_folder = folder

        box = QMessageBox(self)
        box.setWindowTitle("Успех")
        box.setIcon(QMessageBox.Information)
        box.setText("Договор создан")
        box.setInformativeText(f"{os.path.basename(path)}\n\nПапка: {folder}")

        open_button = box.addButton("Открыть папку", QMessageBox.ActionRole)
        etrn_button = box.addButton("Оформить ЭТрН", QMessageBox.ActionRole)
        box.addButton("OK", QMessageBox.AcceptRole)

        box.exec_()

        if box.clickedButton() is open_button:
            self._log_ui_action("диалог создания договора: «Открыть папку»")
            self._open_folder(folder)
        elif box.clickedButton() is etrn_button:
            # Накладная по той же заявке: форма ещё заполнена, данные уже
            # собраны — открываем окно ЭТрН сразу после договора.
            self._log_ui_action("диалог создания договора: «Оформить ЭТрН»")
            self._on_open_etrn()
        else:
            self._log_ui_action("диалог создания договора закрыт")

    def _open_folder(self, folder: str) -> bool:
        """Открывает папку в системном файловом менеджере."""
        if not folder or not os.path.isdir(folder):
            logger.warning(f"Папка для открытия не найдена: {folder!r}")
            return False

        try:
            from PyQt5.QtCore import QUrl
            from PyQt5.QtGui import QDesktopServices

            if QDesktopServices.openUrl(QUrl.fromLocalFile(folder)):
                logger.info(f"Открыта папка: {folder}")
                return True
            logger.warning(f"QDesktopServices не смог открыть папку: {folder}")
        except Exception as e:
            logger.warning(f"Не удалось открыть папку через QDesktopServices: {e}")

        # Резерв для Windows, если Qt не справился
        try:
            os.startfile(folder)  # type: ignore[attr-defined]
            logger.info(f"Открыта папка (os.startfile): {folder}")
            return True
        except Exception as e:
            logger.error(f"Не удалось открыть папку {folder}: {e}")
            return False
