"""Данные из текста: вставил → видно карточку → одна кнопка «Перенести данные».

Зачем отдельное окно (задание оператора 09.12.2026): прежний диалог
«Заполнение данных водителя и ТС» отправлял текст в GigaChat и заполнял форму
СРАЗУ — оператор не видел, что нашлось, и не мог поправить значение до
переноса. Кроме того, для простого списка «Водитель / Паспорт / ВУ / Тягач /
Полуприцеп» ключ GigaChat не нужен вовсе: локальные правила
(`services/recognition/fields.py`) разбирают такую запись точно и бесплатно.

Как устроено:

1. Вставляете текст (или копируете его из буфера кнопкой) и нажимаете
   **«Проверить данные»**.
2. Программа показывает **карточку** с теми же подписями, что в форме:
   Водитель, Паспорт РФ, Водительское удостоверение, Тягач, Полуприцеп.
   Значение правится двойным кликом прямо в карточке.
3. **«Перенести данные в форму»** — и только тогда форма заполняется.
   Открывается вкладка, куда попали данные.

Свободный текст, который локальные правила не разобрали (договор, реквизиты),
уходит в GigaChat прежним путём — кнопкой **«Распознать в GigaChat»**.
"""
import logging

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QBrush, QColor
from PyQt5.QtWidgets import (QAbstractItemView, QApplication, QDialog,
    QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout)

from core.document_import_service import (LABELS, SCHEMA, canonical_value,
    extract_local_fields, valid_value)
from ui import theme

logger = logging.getLogger(__name__)

WINDOW_TITLE = "Данные из текста"
HEADER_HINT = ("Вставьте текст с метками: «Водитель:», «Паспорт РФ:», "
               "«Водительское удостоверение:», «Тягач:», «Полуприцеп:».")
PLACEHOLDER = ("Водитель: Иванов Иван Иванович, д.р. 01.02.1990, "
               "место рождения: …\n\nПаспорт РФ: 00 00 000000, выдан …\n\n"
               "Водительское удостоверение: 00 00 000000, выдано …, "
               "категории: C, CE\n\nТягач: Марка/модель: … Год выпуска ТС: … "
               "Госномер: … Цвет: …")
CARD_HEADERS = ("Что нашли", "Значение")
NOT_FOUND_MARK = "— не найдено —"
EMPTY_TEXT_HINT = "Файлы не читаются здесь: это окно для текста."
NO_LOCAL_FIELDS = ("Локальные правила не нашли полей: текст не похож на "
                   "карточку водителя и техники.")
TRANSFER_BUTTON = "Перенести данные в форму"

#: Подписи групп карточки. Водитель разложен по документам: так оператор
#: сверяет с паспортом и ВУ по отдельности, а не ищет поле в общем списке.
DRIVER_GROUPS = (
    ("Водитель", ("full_name", "birth_date", "birth_place", "phone")),
    ("Паспорт РФ", ("passport_series", "passport_number", "passport_issue_date",
                    "passport_code", "passport_issuer", "registration_address")),
    ("Водительское удостоверение", ("license_series", "license_number",
                                    "license_issue_date", "license_expiry_date",
                                    "license_categories")),
)
VEHICLE_FIELDS = ("brand_model", "plate_number", "year", "color")
#: Порядок групп на экране: сначала человек, потом техника, потом договор.
SECTION_ORDER = ("driver", "tractor", "trailer", "vehicles", "carrier",
                 "customer", "contract")
SECTION_TITLES = {
    "driver": "Водитель",
    "tractor": "Тягач",
    "trailer": "Полуприцеп",
    "vehicles": "Перевозимые авто",
    "carrier": "Перевозчик",
    "customer": "Заказчик",
    "contract": "Договор",
}
#: Вкладка, которую открыть после переноса (первая заполненная по порядку).
SECTION_TABS = {
    "driver": "Водитель",
    "tractor": "Тягач и полуприцеп",
    "trailer": "Тягач и полуприцеп",
    "vehicles": "Перевозимые авто",
    "carrier": "Перевозчик",
    "contract": "Договор",
}
TAB_PRIORITY = ("driver", "tractor", "vehicles", "carrier", "contract")

#: Секции, где показываются ВСЕ поля схемы (маленькие наборы): оператор видит,
#: чего в документе нет. Реквизиты организации показываются только найденными:
#: 16 серых строк «не найдено» — шум, а не польза.
FULL_SECTIONS = {"driver", "tractor", "trailer", "vehicles"}


def _text(value):
    """Значение поля строкой; пусто — пустая строка (0 и False — тоже)."""
    if value is None:
        return ""
    return str(value).strip()


def _rows_from_driver(record):
    """Строки водителя, разложенные по документам (водитель/паспорт/ВУ)."""
    rows = []
    for title, keys in DRIVER_GROUPS:
        fields = [(key, LABELS.get(key, key), _text(record.get(key))) for key in keys]
        rows.append(("driver", None, title, fields))
    return rows


def _rows_from_vehicle(section, record, title):
    fields = [(key, LABELS.get(key, key), _text(record.get(key)))
              for key in VEHICLE_FIELDS]
    ownership = _text(record.get("_ownership"))
    if ownership:
        # Справочная строка: поля «Форма собственности» в форме нет, но
        # оператор написал её в карточке и должен видеть, что она прочитана.
        fields.append(("_ownership", "Форма собственности (справочно)", ownership))
    return [(section, None, title, fields)]


def build_card(data):
    """
    Карточка из разобранного текста: [(раздел, цель, заголовок, [(ключ, подпись, значение)])].

    `цель` — строка формы: None для обычных разделов и «new:N» для автомобиля
    (каждый автомобиль из текста заводится отдельной строкой таблицы).
    Пустые значения остаются в своих группах для маленьких разделов: серым
    «— не найдено —» видно, что именно оператору осталось заполнить руками.
    """
    groups = []
    for section in SECTION_ORDER:
        value = (data or {}).get(section)
        if not value:
            continue
        records = value if isinstance(value, list) else [value]
        for index, record in enumerate(records):
            if not isinstance(record, dict):
                continue
            if section == "driver":
                groups.extend(_rows_from_driver(record))
            elif section == "tractor":
                groups.extend(_rows_from_vehicle(section, record, SECTION_TITLES[section]))
            elif section == "trailer":
                groups.extend(_rows_from_vehicle(section, record, SECTION_TITLES[section]))
            elif section == "vehicles":
                title = SECTION_TITLES[section]
                if len(records) > 1:
                    title = f"{title} {index + 1}"
                groups.extend([(section, f"new:{index}", title,
                                [(key, LABELS.get(key, key), _text(record.get(key)))
                                 for key in VEHICLE_FIELDS])])
            else:
                keys = list(SCHEMA.get(section, ()))
                fields = [(key, LABELS.get(key, key), _text(record.get(key)))
                          for key in keys if _text(record.get(key))]
                if fields:
                    groups.append((section, None, SECTION_TITLES[section], fields))
    return groups


def card_rows_as_text(groups):
    """Карточка текстом — для журнала проверки (значения в лог не идут)."""
    lines = []
    for _section, _target, title, fields in groups:
        found = [(label, value) for _key, label, value in fields if value]
        if found:
            lines.append(f"{title}: " + "; ".join(f"{label} — {value}" for label, value in found))
    return "\n".join(lines)


class TextRecognitionDialog(QDialog):
    """Окно «Данные из текста»: проверка найденного и один перенос в форму."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.setWindowTitle(WINDOW_TITLE)
        self.resize(940, 760)
        self.groups = []
        self.rows = []                # плоский список полей карточки
        self.cloud_text = ""          # текст, который уйдёт в GigaChat
        self._rendering = False
        self._build_ui()

    # ── сборка окна ───────────────────────────────────────────

    def _build_ui(self):
        layout = QVBoxLayout(self)

        self.header_hint = QLabel(HEADER_HINT)
        self.header_hint.setWordWrap(True)
        self.header_hint.setObjectName("pageHint")
        layout.addWidget(self.header_hint)

        self.text_edit = QPlainTextEdit()
        self.text_edit.setPlaceholderText(PLACEHOLDER)
        self.text_edit.setMinimumHeight(150)
        layout.addWidget(self.text_edit)

        bar = QHBoxLayout()
        self.paste_button = theme.clipboard_button()
        self.paste_button.clicked.connect(self.paste_from_clipboard)
        bar.addWidget(self.paste_button)
        self.clear_button = theme.secondary_button("Очистить", "Очистить поле текста")
        self.clear_button.clicked.connect(self.clear_text)
        bar.addWidget(self.clear_button)
        bar.addStretch(1)
        self.check_button = theme.primary_button(
            "Проверить данные", "Найти поля в тексте и показать карточку")
        self.check_button.clicked.connect(self.parse)
        bar.addWidget(self.check_button)
        layout.addLayout(bar)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(list(CARD_HEADERS))
        self.tree.setColumnWidth(0, 340)
        self.tree.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.tree.setWordWrap(True)
        self.tree.itemChanged.connect(self._on_item_changed)
        layout.addWidget(self.tree, 1)

        self.info = QLabel(EMPTY_TEXT_HINT)
        self.info.setWordWrap(True)
        self.info.setObjectName("pageHint")
        layout.addWidget(self.info)

        footer = QHBoxLayout()
        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        footer.addWidget(self.summary, 1)
        self.cloud_button = theme.secondary_button(
            "Распознать в GigaChat",
            "Текст не похож на карточку водителя и техники: распознать свободный текст облаком")
        self.cloud_button.clicked.connect(self.recognize_in_cloud)
        self.cloud_button.setVisible(False)
        footer.addWidget(self.cloud_button)
        self.close_button = theme.secondary_button("Закрыть", "Закрыть окно, ничего не перенося")
        self.close_button.clicked.connect(self.reject)
        footer.addWidget(self.close_button)
        self.apply_button = theme.primary_button(
            TRANSFER_BUTTON, "Заполнить форму найденными данными")
        self.apply_button.clicked.connect(self.confirm)
        self.apply_button.setEnabled(False)
        footer.addWidget(self.apply_button)
        layout.addLayout(footer)

    # ── текст ─────────────────────────────────────────────────

    def set_text(self, value):
        self.text_edit.setPlainText(value or "")

    def text(self):
        return self.text_edit.toPlainText().strip()

    def paste_from_clipboard(self):
        clipboard = QApplication.clipboard()
        text = clipboard.text()
        if text:
            self.text_edit.setPlainText(text)
            logger.info("Данные из текста: вставлено из буфера, символов=%s", len(text))

    def clear_text(self):
        self.text_edit.clear()
        self.set_card([])
        self.info.setText(EMPTY_TEXT_HINT)

    # ── разбор и карточка ────────────────────────────────────

    def parse(self):
        """Разобрать текст локальными правилами и показать карточку."""
        text = self.text()
        if not text:
            self.info.setText("Вставьте текст, затем нажмите «Проверить данные».")
            self.summary.setText("")
            self.apply_button.setEnabled(False)
            return 0
        try:
            data = extract_local_fields(text) or {}
        except Exception as exc:  # noqa: BLE001 — окно не должно падать на разборе
            logger.error("Данные из текста: ошибка разбора (%s)", type(exc).__name__)
            self.info.setText("Не удалось разобрать текст. Проверьте формат.")
            self.set_card([])
            return 0
        groups = build_card(data)
        self.set_card(groups)
        found = len([row for row in self.rows if row["transferable"] and row["value"]])
        logger.info("Данные из текста: найдено полей=%s, групп=%s", found, len(groups))
        if found:
            self.info.setText("Найденное можно поправить двойным кликом по значению. "
                              "Пустые поля в форму не переносятся.")
            self.cloud_button.setVisible(False)
        else:
            self.info.setText(NO_LOCAL_FIELDS)
            self._show_cloud_option()
        return found

    def _show_cloud_option(self):
        """Свободный текст: предложить облако, если ключ есть."""
        client = getattr(self.window, "gigachat", None)
        if client is None:
            self.cloud_button.setVisible(False)
            self.info.setText(NO_LOCAL_FIELDS + " Для свободного текста нужен ключ "
                              "GigaChat — раздел «⚙ Настройки».")
            return
        self.cloud_button.setVisible(True)
        self.cloud_button.setEnabled(True)

    def set_card(self, groups):
        """Перерисовать карточку по группам из `build_card`."""
        self.groups = list(groups)
        self.rows = []
        self._rendering = True
        try:
            self.tree.clear()
            for section, target, title, fields in self.groups:
                head = QTreeWidgetItem(self.tree, [title, ""])
                head.setFlags(Qt.ItemIsEnabled)
                font = head.font(0)
                font.setBold(True)
                head.setFont(0, font)
                for key, label, value in fields:
                    transferable = not key.startswith("_")
                    if not value and (not transferable or section not in FULL_SECTIONS):
                        continue
                    item = QTreeWidgetItem(head, [label, value or NOT_FOUND_MARK])
                    item.setData(0, Qt.UserRole, len(self.rows))
                    if transferable:
                        item.setFlags(item.flags() | Qt.ItemIsEditable)
                    else:
                        item.setFlags(Qt.ItemIsEnabled)
                    self.rows.append({"section": section, "target": target,
                                      "key": key, "label": label, "value": value,
                                      "transferable": transferable, "item": item})
                    self._style_row(self.rows[-1])
            self.tree.expandAll()
        finally:
            self._rendering = False
        self._refresh_state()

    def _style_row(self, row):
        item = row["item"]
        if not row["transferable"]:
            font = item.font(1)
            font.setItalic(True)
            item.setFont(1, font)
            item.setForeground(1, QBrush(QColor("#8A97A6")))
            item.setToolTip(1, "В форме такого поля нет — строка справочная, "
                               "в договор она не переносится.")
            return
        if row["value"]:
            item.setForeground(1, QBrush(QColor("#E8EDF2")))
            item.setToolTip(1, "")
        else:
            item.setForeground(1, QBrush(QColor("#8A97A6")))
            item.setToolTip(1, "В документе этого поля нет — заполните в форме вручную.")

    def _refresh_state(self):
        """Сводка под карточкой и доступность главной кнопки."""
        transferable = [row for row in self.rows if row["transferable"]]
        found = len([row for row in transferable if row["value"]])
        missing = [row["label"] for row in transferable if not row["value"]]
        self.apply_button.setEnabled(found > 0)
        if not transferable:
            self.summary.setText("")
            return
        parts = [f"Найдено полей: {found} из {len(transferable)}."]
        if missing:
            tail = ", ".join(missing[:5]) + (" и ещё " + str(len(missing) - 5) if len(missing) > 5 else "")
            parts.append("Не найдено: " + tail + ".")
        self.summary.setText(" ".join(parts))

    # ── правка значений ──────────────────────────────────────

    def _on_item_changed(self, item, column):
        if self._rendering:
            return
        index = item.data(0, Qt.UserRole)
        if not isinstance(index, int) or not 0 <= index < len(self.rows):
            return
        row = self.rows[index]
        if column != 1:
            # Подпись поля — не значение: правка возвращается как была.
            self._rendering = True
            try:
                item.setText(0, row["label"])
            finally:
                self._rendering = False
            return
        value = item.text(1).strip()
        if value == NOT_FOUND_MARK:
            value = ""
        row["value"] = value
        self._rendering = True
        try:
            self._style_row(row)
        finally:
            self._rendering = False
        self._refresh_state()

    # ── перенос в форму ──────────────────────────────────────

    def collect(self):
        """(переносимые изменения, поля с неверным форматом)."""
        changes, invalid = [], []
        for row in self.rows:
            if not row["transferable"]:
                continue
            value = str(row["value"] or "").strip()
            if not value:
                continue
            if not valid_value(row["key"], value):
                invalid.append(row)
                continue
            changes.append((row["section"], row["target"], row["key"],
                            canonical_value(row["key"], value)))
        return changes, invalid

    def transfer(self):
        """Заполнить форму. Возвращает итог: что перенесено и что отклонено."""
        from ui.document_import_dialog import apply_approved

        changes, invalid = self.collect()
        if changes:
            apply_approved(self.window, changes)
        result = {
            "applied": len(changes),
            "invalid": [row["label"] for row in invalid],
            "sections": [section for section in SECTION_ORDER
                         if any(change[0] == section for change in changes)],
        }
        logger.info("Данные из текста: перенесено полей=%s, отклонено=%s",
                    result["applied"], len(invalid))
        return result

    def confirm(self):
        """Кнопка «Перенести данные в форму»: перенос, итог и закрытие окна."""
        result = self.transfer()
        if not result["applied"] and not result["invalid"]:
            QMessageBox.information(self, "Перенос данных",
                                    "Переносить нечего: в карточке нет значений.")
            return False
        self._open_target_tab(result["sections"])
        message = f"Перенесено полей: {result['applied']}."
        if result["invalid"]:
            message += ("\n\nНе перенесено — формат не подходит: "
                        + ", ".join(result["invalid"]) + ".")
        QMessageBox.information(self, "Данные перенесены в форму", message)
        self.accept()
        return True

    def _open_target_tab(self, sections):
        """Открыть вкладку, куда попали данные (первую заполненную)."""
        tabs = getattr(self.window, "tabs", None)
        if tabs is None or not hasattr(tabs, "count"):
            return ""
        for section in TAB_PRIORITY:
            if section not in sections:
                continue
            title = SECTION_TABS.get(section, "")
            for index in range(tabs.count()):
                if tabs.tabText(index) == title:
                    tabs.setCurrentIndex(index)
                    return title
        return ""

    def recognize_in_cloud(self):
        """Локальные правила не справились: отдать текст прежнему пути GigaChat."""
        text = self.text()
        if not text:
            return False
        self.cloud_text = text
        logger.info("Данные из текста: передано в GigaChat, символов=%s", len(text))
        self.accept()
        return True

    def cloud_requested(self):
        """Текст для GigaChat (пусто — оператор закрыл окно или всё сделал локально)."""
        return self.cloud_text
