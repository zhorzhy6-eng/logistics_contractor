#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Проверка сгенерированных тем на живом движке темы приложения.

Что делает
----------
1. Загружает палитры из ``design/themes/palettes/*.py``.
2. Сверяет набор ключей с ``DARK_PRO`` из ``ui/theme_palettes.py``.
3. Регистрирует палитру в памяти и собирает настоящий QSS через
   ``ui.theme.qss()`` — если в палитре не хватает ключа, будет KeyError.
4. Применяет тему к QApplication и рисует фрагмент окна реальными
   фабриками кнопок (``theme.primary_button`` и т.д.): кнопки, поля,
   таблица, меню слева.
5. Считает контрасты по палитре и пишет ``report.txt``.

Запуск:  python design/validate_themes.py

Ничего в проекте не меняет: тема регистрируется только в памяти процесса.
"""

import glob
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, ROOT)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.fonts.warning=false")

from PyQt5.QtCore import Qt  # noqa: E402
from PyQt5.QtGui import QColor, QFont, QFontDatabase, QPainter, QPixmap  # noqa: E402
from PyQt5.QtWidgets import (  # noqa: E402
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui import theme  # noqa: E402
from ui import theme_palettes  # noqa: E402


# ─────────────────────────────────────────────────────────────
# Загрузка и регистрация
# ─────────────────────────────────────────────────────────────

def load_palette(path):
    """Импортирует файл палитры и возвращает её словарь."""
    name = os.path.splitext(os.path.basename(path))[0]
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for value in vars(module).values():
        if isinstance(value, dict) and "window_bg" in value:
            return value
    raise RuntimeError("в %s нет словаря палитры" % path)


def register(pal):
    """Регистрирует тему в памяти процесса (как если бы её добавили в проект)."""
    key = pal["key"]
    theme_palettes.THEMES[key] = pal
    theme_palettes._ALIASES[key] = key
    if key not in theme_palettes.THEME_ORDER:
        theme_palettes.THEME_ORDER.append(key)


# ─────────────────────────────────────────────────────────────
# Контраст
# ─────────────────────────────────────────────────────────────

def _lum(color):
    color = color.lstrip("#")
    channels = [int(color[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]

    def channel(value):
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4

    return (0.2126 * channel(channels[0]) + 0.7152 * channel(channels[1])
            + 0.0722 * channel(channels[2]))


def ratio(first, second):
    high, low = sorted((_lum(first), _lum(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


# ─────────────────────────────────────────────────────────────
# Фрагмент окна на реальных фабриках темы
# ─────────────────────────────────────────────────────────────

def build_fragment(pal):
    window = QWidget()
    window.setObjectName("fragment")
    window.setStyleSheet("QWidget#fragment { background: %s; }" % pal["window_bg"])
    window.setFixedWidth(980)

    column = QVBoxLayout(window)
    column.setContentsMargins(20, 16, 20, 16)
    column.setSpacing(10)

    head = QLabel("Перевозчик (исполнитель)")
    head.setStyleSheet("QLabel { color: %s; font-size: 14pt; font-weight: 700;"
                       " background: transparent; }" % pal["header_text"])
    column.addWidget(head)

    hint = QLabel("Поля со звёздочкой обязательны — печатаются в договоре")
    hint.setStyleSheet("QLabel { color: %s; font-size: 8.5pt;"
                       " background: transparent; }" % pal["header_sub_text"])
    column.addWidget(hint)

    actions = QHBoxLayout()
    actions.setSpacing(8)
    actions.addWidget(theme.primary_button("Распознать данные"))
    actions.addWidget(theme.secondary_button("Загрузить документы"))
    actions.addWidget(theme.secondary_button("Сохранить в базу"))
    actions.addWidget(theme.clipboard_button("Вставить из буфера"))
    actions.addStretch(1)
    column.addLayout(actions)

    form = QHBoxLayout()
    form.setSpacing(10)
    for caption, value in (("Полное наименование", "ООО «Транс-Логистик»"),
                           ("ИНН", "7707654321")):
        label = QLabel(caption)
        label.setFixedWidth(150)
        label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        label.setStyleSheet("QLabel { color: %s; font-size: 9pt; background: transparent; }"
                            % pal["text_muted"])
        edit = QLineEdit(value)
        edit.setFixedSize(240, 30)
        form.addWidget(label)
        form.addWidget(edit)
    empty = QLineEdit()
    empty.setPlaceholderText("Пустое обязательное")
    empty.setFixedSize(200, 30)
    empty.setStyleSheet(theme.required_empty_qss(pal["key"]))
    form.addWidget(empty)
    form.addStretch(1)
    column.addLayout(form)

    table = QTableWidget(2, 3)
    table.setFixedHeight(78)
    table.setHorizontalHeaderLabels(["Наименование", "ИНН", "Статус"])
    table.setColumnWidth(0, 190)
    table.setColumnWidth(1, 130)
    table.setColumnWidth(2, 120)
    table.verticalHeader().setVisible(False)
    for row, values in enumerate((("Транс-Логистик", "7707654321", "проверен"),
                                  ("Вектор", "7701234567", "черновик"))):
        for col, value in enumerate(values):
            table.setItem(row, col, QTableWidgetItem(value))
    column.addWidget(table)

    footer = QHBoxLayout()
    footer.setSpacing(10)
    footer.addWidget(theme.accent_button("Создать договор"))
    footer.addWidget(theme.secondary_button("Очистить форму"))
    footer.addWidget(theme.danger_button("Удалить"))
    footer.addStretch(1)
    footer.addWidget(QLabel(""))
    column.addLayout(footer)

    window.adjustSize()
    return window


def shoot(widget, path):
    app = QApplication.instance()
    widget.show()
    app.processEvents()
    widget.adjustSize()
    app.processEvents()
    image = QPixmap(widget.size())
    image.fill(QColor(widget.palette().window().color()))
    painter = QPainter(image)
    widget.render(painter)
    painter.end()
    image.save(path)
    widget.hide()


def load_fonts():
    windir = os.environ.get("WINDIR", r"C:\Windows")
    for name in ("segoeui.ttf", "seguisb.ttf", "segoeuib.ttf", "consola.ttf",
                 "consolab.ttf", "georgia.ttf", "georgiab.ttf"):
        path = os.path.join(windir, "Fonts", name)
        if os.path.exists(path):
            QFontDatabase.addApplicationFont(path)


def main():
    app = QApplication(sys.argv)
    load_fonts()
    font = QFont("Segoe UI")
    font.setPointSizeF(10.5)
    app.setFont(font)

    checks_dir = os.path.join(HERE, "themes", "checks")
    os.makedirs(checks_dir, exist_ok=True)

    report = ["ПРОВЕРКА ТЕМ НА ЖИВОМ ДВИЖКЕ (ui/theme.py)",
              "тема           ключи  qss       текст/фон  ввод/фон  меню      вывод"]
    failures = 0

    # Сначала — темы, которые уже зарегистрированы в самом приложении.
    palettes_to_check = [(key, theme_palettes.THEMES[key])
                         for key in theme_palettes.THEME_ORDER]

    # Затем — сгенерированные палитры из design/themes/palettes/.
    for path in sorted(glob.glob(os.path.join(HERE, "themes", "palettes", "*.py"))):
        pal = load_palette(path)
        register(pal)
        palettes_to_check.append((pal["key"], pal))

    for key, pal in palettes_to_check:
        missing = [name for name in theme_palettes.DARK_PRO if name not in pal]
        register(pal)

        try:
            stylesheet = theme.qss(key)
            qss_len = len(stylesheet)
        except Exception as error:  # noqa: BLE001 — проверка должна всё сообщить
            report.append("%-14s ОШИБКА QSS: %r" % (key, error))
            failures += 1
            continue

        try:
            theme.apply_theme(app, key)
            fragment = build_fragment(pal)
            shoot(fragment, os.path.join(checks_dir, "%s_app.png" % key))
        except Exception as error:  # noqa: BLE001
            report.append("%-14s ОШИБКА РЕНДЕРА: %r" % (key, error))
            failures += 1

        text_ratio = ratio(pal["text"], pal["surface"])
        input_ratio = ratio(pal["input_text"], pal["input_bg"])
        nav_ratio = ratio(pal["nav_item_active_text"], pal["nav_item_active_bg"])
        verdict = "ок"
        if missing:
            verdict = "НЕТ КЛЮЧЕЙ: %s" % ", ".join(missing)
            failures += 1
        elif min(text_ratio, input_ratio, nav_ratio) < 4.5:
            verdict = "НИЗКИЙ КОНТРАСТ"
        report.append("%-14s %5s  %7s   %6.2f     %6.2f    %5.2f   %s"
                      % (key, "ок" if not missing else "нет", qss_len,
                         text_ratio, input_ratio, nav_ratio, verdict))

    report.append("")
    report.append("Скриншоты реального движка темы: themes/checks/<ключ>_app.png")
    report.append("Ошибок: %d" % failures)
    with open(os.path.join(HERE, "themes", "check_report.txt"), "w",
              encoding="utf-8", errors="strict") as handle:
        handle.write("\n".join(report) + "\n")
    print("\n".join(report))


if __name__ == "__main__":
    main()
