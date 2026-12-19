#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Зона «Зеркало с китайцами» — правая половина блока «Стоимость услуг».

Зачем здесь, а не в отдельном окне
----------------------------------
Раньше при нажатии «Создать договор» открывалось модальное окно
«Создание договора»: выбрать «Только Экспедиторство» / «Экспедиторство +
Формика» / «Экспедиторство + Логистикс Рус», форму, НДС и сумму. Окно
закрывало собой форму: оператор не видел ни стоимости договора слева, ни
того, что уже заполнено, а вернуться и поправить можно было только отменой.

Теперь выбор зеркала живёт В САМОМ БЛОКЕ «Стоимость услуг»: слева — поля
договора с перевозчиком, справа — список зеркал с китайской стороной.
Каждое зеркало — отдельная карточка: тип договора (Формика / Логистикс
Рус), форма (ООО / ИП), ставка НДС и сумма (итог с НДС). Зеркал может быть
несколько: например, одновременно ведут Джитуры и Гаки. Поэтому это не
радиокнопки «одно из», а список с кнопкой «+ Добавить зеркало» и удалением
каждой карточки.

Значения по умолчанию
---------------------
Новая карточка наследует форму, ставку НДС и сумму из договора слева.
Пока оператор не менял поле карточки, оно следует за левым полем (заполнил
стоимость после добавления зеркала — сумма зеркала тоже обновилась).
Изменил поле в карточке — оно становится «своим» и за левым не следует.
Так не нужно вводить одно и то же дважды, но своя сумма зеркала не теряется.

Границы
-------
Модуль не создаёт документы и не знает про окна типов: он только отдаёт
выбор оператора (`LinkedContractChoice`) и проверяет, что у каждого зеркала
есть тип и положительная сумма. Сам перенос данных, вопрос «Перезаписать?»
и генерацию ведёт главное окно (`ui/main_window/contract.py`).
"""

import logging
from dataclasses import dataclass
from typing import Any, Callable, List, Optional, Sequence, Tuple

from PyQt5.QtCore import QSize, Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
    QSizePolicy, QVBoxLayout, QWidget,
)

from core.vat import (
    DEFAULT_ENTITY_TYPE, DEFAULT_VAT_RATE, ENTITY_TYPES, VAT_RATES,
    normalize_entity_type, normalize_vat_rate,
)
from ui import theme
from ui.icons import action_icon

logger = logging.getLogger("ui.widgets.linked_contracts")

#: Заголовок правой половины блока «Стоимость услуг».
MIRROR_SECTION_TITLE = "Зеркало с китайцами"

#: Заголовок левой половины — договор с перевозчиком.
CARRIER_SECTION_TITLE = "Договор с перевозчиком"

#: Подсказка под заголовком зеркала: зачем это и почему карточек несколько.
MIRROR_HINT = (
    "Договор с китайской стороной собирается из данных договора слева. "
    "Зеркал может быть несколько — например, Джитуры и Гаки: добавьте "
    "каждое отдельно."
)

#: Что видно, пока зеркал нет: договор с перевозчиком всё равно создаётся.
MIRROR_EMPTY_HINT = (
    "Зеркал пока нет — будет создан только договор с перевозчиком."
)

#: Почему нельзя добавить зеркало (клиентские типы не подключены).
MIRROR_UNAVAILABLE_HINT = (
    "Зеркало недоступно: в этой сборке нет клиентских типов договоров."
)

#: Подпись и подсказка кнопки добавления зеркала.
ADD_BUTTON_TEXT = "+ Добавить зеркало"
ADD_BUTTON_TOOLTIP = (
    "Добавить ещё один договор с китайской стороной. Зеркал может быть "
    "несколько — например, Джитуры и Гаки."
)

#: Подсказка полю суммы: откуда берётся значение по умолчанию.
AMOUNT_TOOLTIP = (
    "Сумма (итог с НДС) договора-зеркала. По умолчанию — как в договоре "
    "слева; поправьте, если у зеркала своя сумма."
)

#: Предел суммы — как у поля «Стоимость (итог с НДС)» и у прежнего диалога.
MAX_MIRROR_AMOUNT = 1_000_000_000.0

#: Предел числа зеркал. Не для экономии памяти, а чтобы случайное «ещё
#: разок» не сделало форму бесконечной: десять договоров с китайской
#: стороной по одному рейсу — уже крайний случай.
MAX_MIRRORS = 10


@dataclass(frozen=True)
class LinkedContractChoice:
    """
    Что выбрал оператор для одного связанного (зеркального) договора.

    :param target_type: ключ типа-цели ("" — только Экспедиторство).
    :param amount: сумма для целевого документа, ИТОГ с НДС (0 — без цели).
    :param entity_type: форма связанного договора — «ООО» или «ИП»
        ("" — не выбрана, цель остаётся со своими значениями).
    :param vat_rate: ставка НДС связанного договора — пункт списка ядра
        («Без НДС», «22%», «10%», «0%»); "" — не выбрана.
    """

    target_type: str = ""
    amount: float = 0.0
    entity_type: str = ""
    vat_rate: str = ""

    def is_linked(self) -> bool:
        """Нужно ли создавать второй (связанный) договор."""
        return bool(self.target_type)


class _NoWheelComboBox(QComboBox):
    """Не переключает пункт при прокрутке формы колёсиком мыши."""

    def wheelEvent(self, event):
        event.ignore()


class _NoWheelDoubleSpinBox(QDoubleSpinBox):
    """Не меняет сумму при прокрутке формы колёсиком мыши."""

    def wheelEvent(self, event):
        event.ignore()


def normalize_targets(
    targets: Optional[Sequence[Tuple[str, str]]],
) -> List[Tuple[str, str]]:
    """
    Приводит список целей к виду [(ключ, подпись)] без мусора и дублей.

    :param targets: то, что отдал менеджер окон и ядро зеркала.
    :return: список кортежей; пустой список — зеркало недоступно.
    """
    result: List[Tuple[str, str]] = []
    seen = set()
    for item in targets or ():
        try:
            key, title = item
        except (TypeError, ValueError):
            continue
        key = str(key or "").strip()
        title = str(title or "").strip()
        if not key or key in seen:
            continue
        seen.add(key)
        result.append((key, title or key))
    return result


class LinkedContractRow(QGroupBox):
    """
    Одна карточка зеркала: тип, форма, ставка НДС, сумма и удаление.

    Карточка — самостоятельный виджет: её можно добавить в тесте, не поднимая
    всю вкладку. `changed` сообщает, что оператор что-то поправил (панель
    пересчитывает состояние), `remove_requested` — что нажата корзина.
    """

    changed = pyqtSignal()
    remove_requested = pyqtSignal(object)

    def __init__(
        self,
        targets: Sequence[Tuple[str, str]],
        target_type: str = "",
        entity_type: str = "",
        vat_rate: str = "",
        amount: float = 0.0,
        index: int = 1,
        parent: Optional[QWidget] = None,
        entity_auto: bool = True,
        vat_auto: bool = True,
        amount_auto: bool = True,
    ):
        super().__init__(parent)
        #: Пока True — поле следует за договором слева, пока оператор не
        #: изменил его в этой карточке.
        self.entity_auto = bool(entity_auto)
        self.vat_auto = bool(vat_auto)
        self.amount_auto = bool(amount_auto)
        self._syncing = False
        self._targets: List[Tuple[str, str]] = normalize_targets(targets)

        self.setTitle(f"Зеркало {index}")
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 10)
        layout.setSpacing(6)

        self.remove_button = theme.ghost_button(
            "", tooltip="Удалить это зеркало"
        )
        self.remove_button.setIcon(action_icon("trash.svg"))
        self.remove_button.setIconSize(QSize(18, 18))

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(6)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)

        self.target_combo = _NoWheelComboBox()
        self.target_combo.setToolTip(
            "Тип договора с китайской стороной. Данные для него берутся "
            "из договора слева."
        )
        self._fill_targets(target_type)
        form.addRow("Тип договора", self.target_combo)

        self.entity_combo = _NoWheelComboBox()
        self.entity_combo.addItems(list(ENTITY_TYPES))
        entity = normalize_entity_type(entity_type) or DEFAULT_ENTITY_TYPE
        self.entity_combo.setCurrentText(entity)
        self.entity_combo.setToolTip(
            "Форма стороны в договоре-зеркале: ООО или ИП. По умолчанию — "
            "как в договоре слева."
        )
        form.addRow("Форма", self.entity_combo)

        self.vat_combo = _NoWheelComboBox()
        self.vat_combo.addItems(list(VAT_RATES))
        rate = normalize_vat_rate(vat_rate) or DEFAULT_VAT_RATE
        self.vat_combo.setCurrentText(rate)
        self.vat_combo.setToolTip(
            "Ставка НДС договора-зеркала. По умолчанию — как в договоре "
            "слева; «Без НДС» — не плательщик налога."
        )
        form.addRow("Ставка НДС", self.vat_combo)

        self.amount = _NoWheelDoubleSpinBox()
        self.amount.setDecimals(2)
        self.amount.setRange(0.0, MAX_MIRROR_AMOUNT)
        self.amount.setSingleStep(1000.0)
        self.amount.setGroupSeparatorShown(True)
        self.amount.setSuffix(" ₽")
        self.amount.setValue(max(0.0, float(amount or 0.0)))
        self.amount.setToolTip(AMOUNT_TOOLTIP)
        #: Подпись поля суммы — одна на карточку и тесты.
        self.amount_label_text = "Сумма (итог с НДС), ₽"
        amount_row = QHBoxLayout()
        amount_row.setContentsMargins(0, 0, 0, 0)
        amount_row.setSpacing(4)
        amount_row.addWidget(self.amount, 1)
        amount_row.addWidget(self.remove_button)
        form.addRow(self.amount_label_text, amount_row)

        layout.addLayout(form)

        # Сигналы — ПОСЛЕ первичного заполнения: оно не считается вводом
        # оператора и не снимает флаги «как слева».
        self.target_combo.currentIndexChanged.connect(self._on_field_changed)
        self.entity_combo.currentIndexChanged.connect(self._on_entity_changed)
        self.vat_combo.currentIndexChanged.connect(self._on_vat_changed)
        self.amount.valueChanged.connect(self._on_amount_changed)
        self.remove_button.clicked.connect(self._on_remove_clicked)

    # ── поля ──────────────────────────────────────────────────
    def _fill_targets(self, target_type: str = "") -> None:
        """Пересобирает список типов, по возможности сохраняя выбор."""
        self.target_combo.blockSignals(True)
        try:
            self.target_combo.clear()
            for key, title in self._targets:
                self.target_combo.addItem(title, key)
            if not self._targets:
                self.target_combo.setEnabled(False)
                return
            self.target_combo.setEnabled(True)
            index = self.target_combo.findData(str(target_type or ""))
            self.target_combo.setCurrentIndex(index if index >= 0 else 0)
        finally:
            self.target_combo.blockSignals(False)

    def set_targets(self, targets: Sequence[Tuple[str, str]]) -> None:
        """Обновляет доступные типы, не сбрасывая выбранный, если он остался."""
        current = self.selected_target()
        self._targets = normalize_targets(targets)
        self._fill_targets(current)

    def selected_target(self) -> str:
        """Ключ выбранного типа-цели или "" (типов нет)."""
        data = self.target_combo.currentData()
        return str(data or "")

    def selected_title(self) -> str:
        """Подпись выбранного типа-цели (для сообщений оператору)."""
        text = self.target_combo.currentText()
        return text or self.selected_target()

    def choice(self) -> LinkedContractChoice:
        """Текущий выбор карточки — ровно один связанный договор."""
        return LinkedContractChoice(
            target_type=self.selected_target(),
            amount=float(self.amount.value()),
            entity_type=self.entity_combo.currentText(),
            vat_rate=self.vat_combo.currentText(),
        )

    def apply_source_defaults(
        self,
        entity_type: str = "",
        vat_rate: str = "",
        amount: Any = None,
    ) -> None:
        """
        Обновляет поля, которые ещё «как слева».

        Меняет только те поля, которые оператор не переопределял в карточке:
        своя сумма зеркала не затирается изменением стоимости слева.
        """
        self._syncing = True
        try:
            entity = normalize_entity_type(entity_type)
            if self.entity_auto and entity:
                self.entity_combo.setCurrentText(entity)
            rate = normalize_vat_rate(vat_rate)
            if self.vat_auto and rate:
                self.vat_combo.setCurrentText(rate)
            if self.amount_auto and amount is not None:
                try:
                    value = max(0.0, float(amount))
                except (TypeError, ValueError):
                    value = 0.0
                self.amount.setValue(min(value, MAX_MIRROR_AMOUNT))
        finally:
            self._syncing = False

    # ── сигналы ───────────────────────────────────────────────
    def _on_field_changed(self, _index: int = 0) -> None:
        self.changed.emit()

    def _on_entity_changed(self, _index: int = 0) -> None:
        if not self._syncing:
            self.entity_auto = False
        self.changed.emit()

    def _on_vat_changed(self, _index: int = 0) -> None:
        if not self._syncing:
            self.vat_auto = False
        self.changed.emit()

    def _on_amount_changed(self, _value: float = 0.0) -> None:
        if not self._syncing:
            self.amount_auto = False
        self.changed.emit()

    def _on_remove_clicked(self, _checked: bool = False) -> None:
        self.remove_requested.emit(self)


class LinkedContractsPanel(QWidget):
    """
    Правая половина «Стоимости услуг»: список зеркал и кнопка добавления.

    :param targets: [(ключ типа, подпись)] — цели зеркала из менеджера окон.
    :param defaults_provider: необязательная функция без аргументов,
        отдающая (форма, ставка НДС, сумма) договора слева для новой карточки.
    :param parent: родительский виджет.

    Панель ничего не создаёт: `choices()` — это список выбранных зеркал для
    главного окна, `validation_problem()` — причина, по которой создавать
    ещё нельзя (пустая сумма, не выбран тип).
    """

    changed = pyqtSignal()

    def __init__(
        self,
        targets: Sequence[Tuple[str, str]] = (),
        defaults_provider: Optional[Callable[[], Tuple[str, str, Any]]] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._targets: List[Tuple[str, str]] = normalize_targets(targets)
        self._defaults_provider = defaults_provider
        self._source_defaults: Tuple[str, str, Any] = (
            DEFAULT_ENTITY_TYPE, DEFAULT_VAT_RATE, 0.0,
        )
        #: Карточки зеркал в порядке добавления.
        self.rows: List[LinkedContractRow] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.title = QLabel(MIRROR_SECTION_TITLE)
        self.title.setObjectName("sectionHeading")
        layout.addWidget(self.title)

        self.hint = QLabel(MIRROR_HINT)
        self.hint.setObjectName("sectionHint")
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)

        self.rows_layout = QVBoxLayout()
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(8)
        layout.addLayout(self.rows_layout)

        self.empty_label = QLabel(MIRROR_EMPTY_HINT)
        self.empty_label.setObjectName("sectionHint")
        self.empty_label.setWordWrap(True)
        layout.addWidget(self.empty_label)

        self.add_button = theme.secondary_button(
            ADD_BUTTON_TEXT, tooltip=ADD_BUTTON_TOOLTIP
        )
        self.add_button.clicked.connect(self._on_add_clicked)
        layout.addWidget(self.add_button, 0, Qt.AlignLeft)

        layout.addStretch()
        self._refresh_state()

    # ── цели зеркала ──────────────────────────────────────────
    def target_titles(self) -> List[Tuple[str, str]]:
        """Доступные цели зеркала (копия списка)."""
        return list(self._targets)

    def set_target_titles(self, targets: Sequence[Tuple[str, str]]) -> None:
        """Заменяет список целей; открытые карточки сохраняют выбор."""
        self._targets = normalize_targets(targets)
        for row in self.rows:
            row.set_targets(self._targets)
        self._refresh_state()

    # ── карточки ──────────────────────────────────────────────
    def _next_target_type(self) -> str:
        """Тип для новой карточки: первый ещё не занятый, иначе первый."""
        if not self._targets:
            return ""
        used = {row.selected_target() for row in self.rows}
        for key, _title in self._targets:
            if key not in used:
                return key
        return self._targets[0][0]

    def _source_defaults_now(self) -> Tuple[str, str, Any]:
        """Текущие (форма, НДС, сумма) договора слева для новой карточки."""
        if self._defaults_provider is not None:
            try:
                values = self._defaults_provider()
                entity, rate, amount = values
                return (str(entity), str(rate), amount)
            except Exception as e:  # noqa: BLE001 — подсказка не важнее формы
                logger.warning(
                    "Зеркало: значения слева не прочитаны (%s)",
                    type(e).__name__,
                )
        return self._source_defaults

    def add_row(
        self,
        target_type: str = "",
        amount: Optional[float] = None,
        entity_type: str = "",
        vat_rate: str = "",
        entity_auto: Optional[bool] = None,
        vat_auto: Optional[bool] = None,
        amount_auto: Optional[bool] = None,
    ) -> Optional[LinkedContractRow]:
        """
        Добавляет карточку зеркала.

        Без явных значений поля берутся из договора слева и остаются
        «как слева», пока оператор их не поправит. Явно переданное значение
        считается выбором оператора (автоследование выключается).

        :return: новая карточка или None, если зеркал уже максимум.
        """
        if not self._targets:
            logger.info("Зеркало: добавить нельзя — цели зеркала недоступны")
            return None
        if len(self.rows) >= MAX_MIRRORS:
            logger.info("Зеркало: достигнут предел карточек (%s)", MAX_MIRRORS)
            return None

        src_entity, src_vat, src_amount = self._source_defaults_now()
        explicit_entity = bool(entity_type)
        explicit_vat = bool(vat_rate)
        explicit_amount = amount is not None

        row = LinkedContractRow(
            targets=self._targets,
            target_type=target_type or self._next_target_type(),
            entity_type=entity_type or src_entity,
            vat_rate=vat_rate or src_vat,
            amount=src_amount if amount is None else amount,
            index=len(self.rows) + 1,
            parent=self,
            entity_auto=(not explicit_entity) if entity_auto is None else entity_auto,
            vat_auto=(not explicit_vat) if vat_auto is None else vat_auto,
            amount_auto=(not explicit_amount) if amount_auto is None else amount_auto,
        )
        row.changed.connect(self._on_row_changed)
        row.remove_requested.connect(self._on_remove_requested)
        self.rows.append(row)
        self.rows_layout.addWidget(row)
        self._refresh_state()
        self.changed.emit()
        logger.info(
            "Зеркало: добавлена карточка №%s (тип=%s)",
            len(self.rows), row.selected_target() or "—",
        )
        return row

    def remove_row(self, row: LinkedContractRow) -> None:
        """Удаляет карточку (если она ещё в списке)."""
        if row not in self.rows:
            return
        self.rows.remove(row)
        self.rows_layout.removeWidget(row)
        row.hide()
        row.setParent(None)
        row.deleteLater()
        self._renumber()
        self._refresh_state()
        self.changed.emit()
        logger.info("Зеркало: карточка удалена, осталось=%s", len(self.rows))

    def clear_rows(self) -> None:
        """Убирает все карточки (очистка вкладки, новый договор)."""
        while self.rows:
            row = self.rows.pop()
            self.rows_layout.removeWidget(row)
            row.hide()
            row.setParent(None)
            row.deleteLater()
        self._refresh_state()
        self.changed.emit()

    def _renumber(self) -> None:
        for index, row in enumerate(self.rows, start=1):
            row.setTitle(f"Зеркало {index}")

    def _on_add_clicked(self, _checked: bool = False) -> None:
        if not self._targets:
            self._refresh_state()
            return
        self.add_row()

    def _on_row_changed(self) -> None:
        self.changed.emit()

    def _on_remove_requested(self, row: LinkedContractRow) -> None:
        self.remove_row(row)

    # ── состояние ─────────────────────────────────────────────
    def _refresh_state(self) -> None:
        """Показывает/прячет пустое состояние и включает кнопку добавления."""
        has_rows = bool(self.rows)
        self.empty_label.setVisible(not has_rows)
        self.empty_label.setText(
            MIRROR_EMPTY_HINT if self._targets else MIRROR_UNAVAILABLE_HINT
        )
        self.add_button.setEnabled(
            bool(self._targets) and len(self.rows) < MAX_MIRRORS
        )
        self.add_button.setToolTip(
            ADD_BUTTON_TOOLTIP if self._targets
            else MIRROR_UNAVAILABLE_HINT
        )

    def set_source_defaults(
        self,
        entity_type: str = "",
        vat_rate: str = "",
        amount: Any = None,
    ) -> None:
        """
        Запоминает значения договора слева и обновляет «как слева» поля.

        Касается только тех полей карточек, которые оператор не менял сам.
        """
        entity = normalize_entity_type(entity_type) or self._source_defaults[0]
        rate = normalize_vat_rate(vat_rate) or self._source_defaults[1]
        self._source_defaults = (entity, rate, amount)
        for row in self.rows:
            row.apply_source_defaults(entity, rate, amount)

    # ── результат для главного окна ──────────────────────────
    def choices(self) -> List[LinkedContractChoice]:
        """Выбранные зеркала в порядке карточек."""
        return [row.choice() for row in self.rows]

    def validation_problem(self) -> str:
        """
        Причина, по которой зеркала ещё нельзя создавать ("" — всё готово).

        Проверяется каждая карточка: должен быть выбран тип договора и
        указана положительная сумма. Текст готов к показу оператору.
        """
        if self.rows and not self._targets:
            return MIRROR_UNAVAILABLE_HINT
        for index, row in enumerate(self.rows, start=1):
            title = row.selected_title() or "тип не выбран"
            if not row.selected_target():
                return (
                    f"Зеркало {index}: не выбран тип договора. "
                    "Выберите тип в карточке зеркала."
                )
            if float(row.amount.value()) <= 0:
                return (
                    f"Зеркало {index} («{title}»): укажите сумму больше нуля — "
                    "без суммы договор-зеркало не создаётся."
                )
        return ""

    def focus_problem(self) -> bool:
        """Ставит фокус в первое проблемное поле карточки (для оператора)."""
        for row in self.rows:
            if not row.selected_target():
                row.target_combo.setFocus()
                return True
            if float(row.amount.value()) <= 0:
                row.amount.setFocus()
                row.amount.selectAll()
                return True
        return False


__all__ = [
    "ADD_BUTTON_TEXT",
    "CARRIER_SECTION_TITLE",
    "LinkedContractChoice",
    "LinkedContractRow",
    "LinkedContractsPanel",
    "MAX_MIRRORS",
    "MIRROR_EMPTY_HINT",
    "MIRROR_HINT",
    "MIRROR_SECTION_TITLE",
    "MIRROR_UNAVAILABLE_HINT",
    "normalize_targets",
]
