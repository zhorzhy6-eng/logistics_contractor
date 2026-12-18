#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Генератор макетов кнопок для Logistics Contractor (тёмная тема).

Зачем это здесь
---------------
Кнопки рисуются настоящим Qt с реальными QSS-правилами, а не в графическом
редакторе: то, что на картинке, — это то, что получится в приложении.
Каждый вариант выгружается в трёх видах:

  * ``cards/NN_slug.png``  — карточка варианта: 5 состояний + панель действий;
  * ``qss/NN_slug.qss``    — готовый блок QSS для ``ui/theme.py``;
  * ``report.txt``         — контрасты по WCAG и предупреждения.

Запуск
------
    python design/render_button_mockups.py

Скрипт работает в offscreen-режиме (окна не появляются), шрифты Windows
подгружает вручную: плагин ``offscreen`` не видит системную базу шрифтов.

Ограничения движка QSS (учтено в макетах)
-----------------------------------------
  * ``text-transform`` не поддерживается — прописные подписи пишутся в коде;
  * ``letter-spacing`` не поддерживается — только через QFont в коде;
  * у одного виджета может быть только один QGraphicsEffect — свечение
    реализовано своей отрисовкой (см. HaloButton), а не эффектом Qt;
  * ``box-shadow`` нет вовсе — глубина имитируется градиентом и границами.
"""

import html
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.fonts.warning=false")

from PyQt5.QtCore import QRect, QRectF, QSize, Qt  # noqa: E402
from PyQt5.QtGui import (  # noqa: E402
    QColor,
    QFont,
    QFontDatabase,
    QFontMetrics,
    QIcon,
    QPainter,
    QPen,
    QPixmap,
)
from PyQt5.QtWidgets import (  # noqa: E402
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

# ─────────────────────────────────────────────────────────────
# Палитра тёмной темы приложения (ui/theme_palettes.py → DARK_PRO)
# ─────────────────────────────────────────────────────────────

BG_WINDOW = "#070B14"   # window_bg
BG_CARD = "#0B1220"     # подложка карточки макета
SURF = "#111C33"        # surface
SURF2 = "#16213C"       # surface_header
SURFH = "#1D2B4A"       # hover_bg
BORD = "#1E2A44"        # border
BORD2 = "#26344F"       # border_input
BORD3 = "#33456A"       # border_strong
TXT = "#E2E8F0"         # text
WHITE = "#F1F5FB"       # heading
MUTED = "#8FA3BF"       # text_muted
DIM = "#5A708C"         # текст «недоступно»
TEAL = "#2DD4BF"        # primary
TEAL_H = "#4FE3D0"      # primary_hover
TEAL_P = "#14B8A6"      # primary_pressed
INK = "#06231F"         # primary_text
LIME = "#A3E635"        # accent
RED = "#FB7185"         # danger

STATE_CAPTIONS = ("Норма", "Наведение", "Нажатие", "Фокус", "Недоступна")
STATE_KEYS = ("normal", "hover", "pressed", "focus", "disabled")

#: Короткий ярлык семейства для карточки.
TAGS = {
    "00": "БАЗА",
    "01": "ПЛОСКИЙ",
    "02": "ТИНТЫ",
    "03": "ГРАДИЕНТ",
    "04": "СВЕЧЕНИЕ",
    "05": "МЕТАЛЛ",
    "06": "КОНТУР",
    "07": "КАПСУЛЫ",
    "08": "СТЕКЛО",
    "09": "НЕОМОРФ",
    "10": "ПОЛОСА",
    "11": "ПОДЧЁРК",
    "12": "МОНО",
    "13": "СПЛИТ",
    "14": "ПЛИТКИ",
    "15": "ТИХИЙ",
    "16": "КАРТОЧКА",
    "17": "ФОКУС",
    "18": "ПЛАШКИ",
}

# Подписи действий — реальные из приложения
ACTION_BAR = (
    ("Распознать данные", "recognize"),
    ("Загрузить документы", "contract"),
    ("Сохранить в базу", "save"),
    ("База данных", "database"),
    ("Настройки", "settings"),
)
FOOTER = (
    ("Создать договор", "contract"),
    ("Очистить форму", "clear"),
    ("Удалить", "trash"),
)


# ─────────────────────────────────────────────────────────────
# QSS: представление стиля
# ─────────────────────────────────────────────────────────────

def style(base, hover=None, pressed=None, focus=None, disabled=None):
    """Собирает пять состояний кнопки из базового набора и наложений."""
    states = {"normal": dict(base)}
    for key, patch in (("hover", hover), ("pressed", pressed),
                       ("focus", focus), ("disabled", disabled)):
        props = dict(base)
        if patch:
            props.update(patch)
        states[key] = props
    return states


def filled(bg, fg, radius="10px", size="10.5pt", weight="600", pad="8px 18px",
           hover=None, pressed=None, focus=None, disabled=("", ""), border="none"):
    """Кнопка со сплошной заливкой."""
    base = {
        "background": bg, "color": fg, "border": border,
        "border-radius": radius, "font-size": size, "font-weight": weight,
        "padding": pad,
    }
    hov = {"background": hover} if hover else None
    pre = {"background": pressed} if pressed else None
    foc = {"border": focus} if focus else None
    dis = {"background": disabled[0], "color": disabled[1]}
    return style(base, hov, pre, foc, dis)


def outlined(bg, fg, border_color, radius="10px", size="10.5pt", weight="400",
             pad="8px 16px", hover_bg=None, hover_border=None,
             pressed_bg=None, focus_border=None,
             disabled=("", "", "")):
    """Кнопка с тонкой рамкой."""
    base = {
        "background": bg, "color": fg, "border": "1px solid " + border_color,
        "border-radius": radius, "font-size": size, "font-weight": weight,
        "padding": pad,
    }
    hov, pre, foc = None, None, None
    if hover_bg or hover_border:
        hov = {}
        if hover_bg:
            hov["background"] = hover_bg
        if hover_border:
            hov["border"] = "1px solid " + hover_border
    if pressed_bg:
        pre = {"background": pressed_bg}
    if focus_border:
        foc = {"border": "1px solid " + focus_border}
    dis = {"background": disabled[0], "color": disabled[1],
           "border": "1px solid " + disabled[2]}
    return style(base, hov, pre, foc, dis)


def ghost(fg, radius="10px", size="10.5pt", weight="400", pad="8px 14px",
          hover_fg=None, hover_bg="rgba(255,255,255,5%)",
          pressed_bg=None, focus_border=None, disabled_fg=DIM):
    """Кнопка без фона и рамки: только подпись."""
    base = {"background": "transparent", "color": fg, "border": "none",
            "border-radius": radius, "font-size": size, "font-weight": weight,
            "padding": pad}
    hov = {"background": hover_bg}
    if hover_fg:
        hov["color"] = hover_fg
    pre = {"background": pressed_bg} if pressed_bg else None
    foc = {"border": "1px solid " + focus_border} if focus_border else None
    dis = {"color": disabled_fg}
    return style(base, hov, pre, foc, dis)


def grad(stops, angle=(0, 0, 1, 1)):
    """Строка qlineargradient для QSS."""
    x1, y1, x2, y2 = angle
    parts = ["x1:%d, y1:%d, x2:%d, y2:%d" % (x1, y1, x2, y2)]
    for pos, color in stops:
        parts.append("stop:%s %s" % (pos, color))
    return "qlineargradient(%s)" % ", ".join(parts)


def qss_block(props, selector="QPushButton"):
    body = " ".join("%s: %s;" % (k, v) for k, v in props.items())
    return "%s { %s }" % (selector, body)


def diff(base, state):
    return {k: v for k, v in state.items() if base.get(k) != v}


# ─────────────────────────────────────────────────────────────
# Иконки, шрифты, вспомогательные виджеты
# ─────────────────────────────────────────────────────────────

def load_fonts():
    """Подгружает шрифты Windows в базу Qt (offscreen её не видит)."""
    windir = os.environ.get("WINDIR", r"C:\Windows")
    for name in ("segoeui.ttf", "seguisb.ttf", "segoeuib.ttf",
                 "consola.ttf", "consolab.ttf"):
        path = os.path.join(windir, "Fonts", name)
        if os.path.exists(path):
            QFontDatabase.addApplicationFont(path)


def tinted_icon(name, color, size=34):
    """Иконка actions/dark, перекрашенная в один цвет (для светлых кнопок)."""
    path = os.path.join(ROOT, "resources", "icons", "actions", "dark", name + ".svg")
    src = QIcon(path).pixmap(QSize(size, size))
    if src.isNull():
        return QIcon()
    out = QPixmap(size, size)
    out.fill(Qt.transparent)
    painter = QPainter(out)
    painter.drawPixmap(0, 0, src)
    painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
    painter.fillRect(QRect(0, 0, size, size), QColor(color))
    painter.end()
    return QIcon(out)


def plain_icon(name):
    """Исходная иконка (светлая — для тёмных кнопок)."""
    path = os.path.join(ROOT, "resources", "icons", "actions", "dark", name + ".svg")
    return QIcon(path)


def background_luminance(props):
    """Светлота фона кнопки: по ней выбирается цвет иконки."""
    background = str(props.get("background", "transparent"))
    if "gradient" in background:
        stops = re.findall(r"stop:\d(?:\.\d)?\s*(#[0-9A-Fa-f]{6})", background)
        return sum(luminance(stop) for stop in stops) / max(1, len(stops))
    if background == "transparent":
        return luminance(BG_CARD)
    return luminance(blend(background, BG_CARD))


def make_button(props, text, w, h, icon=None):
    button = QPushButton(text)
    button.setFixedSize(w, h)
    button.setCursor(Qt.PointingHandCursor)
    button.setStyleSheet(qss_block(props))
    if icon:
        if background_luminance(props) > 0.30:
            button.setIcon(tinted_icon(icon, props.get("color", TXT)))
        else:
            button.setIcon(plain_icon(icon))
        button.setIconSize(QSize(17, 17))
    return button


class HaloButton(QWidget):
    """Кнопка со свечением: ореол рисуется вручную (вне rect кнопки)."""

    def __init__(self, props, text, w, h, halo, icon=None):
        super().__init__()
        self.halo = halo
        margin = 16
        self.setFixedSize(w + margin * 2, h + margin * 2)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(margin, margin, margin, margin)
        layout.addWidget(make_button(props, text, w, h, icon))

    def paintEvent(self, event):  # noqa: N802 — имя из Qt
        color, blur = self.halo
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(16, 16, self.width() - 32, self.height() - 32)
        steps = 12
        for step in range(steps, 0, -1):
            alpha = int(14 * (1.0 - step / float(steps)) ** 2 * (blur / 24.0) * 4)
            if alpha <= 0:
                continue
            pen = QPen(QColor(color))
            pen.setWidthF(2.6)
            painter.setPen(pen)
            painter.setOpacity(alpha / 255.0)
            painter.drawRoundedRect(rect.adjusted(-step, -step, step, step), 12, 12)
        painter.setOpacity(1.0)
        painter.end()
        super().paintEvent(event)


class SplitButton(QWidget):
    """Кнопка «действие + сегмент выбора» (Создать договор ▾)."""

    def __init__(self, left_props, right_props, text, w, h, icon=None):
        super().__init__()
        self.setFixedSize(w, h)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        left = make_button(left_props, text, w - 40, h, icon)
        left.setStyleSheet(left.styleSheet() + "QPushButton { border-top-right-radius: 0px;"
                                               " border-bottom-right-radius: 0px; }")
        right = make_button(right_props, "▾", 40, h)
        right.setStyleSheet(right.styleSheet() + "QPushButton { border-top-left-radius: 0px;"
                                                 " border-bottom-left-radius: 0px; }")
        layout.addWidget(left)
        layout.addWidget(right)


class ActionCard(QFrame):
    """Финальная кнопка-карточка: заголовок + подпись."""

    def __init__(self, props, title, subtitle, w, h, sub_color=MUTED):
        super().__init__()
        self.setObjectName("cta")
        self.setFixedSize(w, h)
        body = " ".join("%s: %s;" % (k, v) for k, v in props.items())
        self.setStyleSheet(
            "QFrame#cta { %s } QLabel { background: transparent; }" % body
            + " QLabel#t { color: %s; font-size: 11pt; font-weight: 700; }"
            % props.get("color", TXT)
            + " QLabel#s { color: %s; font-size: 8.5pt; }" % sub_color
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 6, 18, 6)
        layout.setSpacing(1)
        title_label = QLabel(title)
        title_label.setObjectName("t")
        sub_label = QLabel(subtitle)
        sub_label.setObjectName("s")
        layout.addWidget(title_label)
        layout.addWidget(sub_label)


# ─────────────────────────────────────────────────────────────
# Варианты
# ─────────────────────────────────────────────────────────────

def roles(primary, secondary, accent, danger=None, radius="10px"):
    """Четвёрка ролей варианта (опасное действие по умолчанию — контур)."""
    if danger is None:
        danger = outlined(SURF, RED, "#7A3145", radius=radius, pad="8px 16px",
                          hover_bg="#2A1622", hover_border=RED,
                          pressed_bg="#2A1622", focus_border=RED,
                          disabled=(SURF, DIM, BORD))
    return {"primary": primary, "secondary": secondary, "accent": accent, "danger": danger}


def build_variants():
    V = []

    # 00 — как сейчас ------------------------------------------------------
    V.append(dict(
        num="00", slug="baseline_current", name="Как сейчас (тёмная тема)",
        idea="Точка отсчёта. Бирюза для действия, лайм для финала, рамка для "
             "второстепенных. Три разные высоты: 40 / 36 / 32, радиус 10–12.",
        use="—",
        emphasis="Нет приоритета: две яркие краски конкурируют, фокус клавиатуры "
                 "не виден, высоты в одном ряду разные.",
        roles=roles(
            filled(TEAL, INK, radius="10px", hover=TEAL_H, pressed=TEAL_P,
                   disabled=("#1B3A44", DIM)),
            outlined(SURF, WHITE, BORD2, radius="10px", weight="400", pad="7px 14px",
                     hover_bg=SURFH, hover_border=BORD3, pressed_bg="#14332F",
                     focus_border=TEAL, disabled=(SURF, DIM, BORD)),
            filled(LIME, "#16240A", radius="10px", hover="#BEF264", pressed="#84CC16",
                   disabled=("#35431F", DIM)),
        ), h=(40, 34, 38)))

    # 01 — Obsidian Flat ---------------------------------------------------
    V.append(dict(
        num="01", slug="obsidian_flat", name="01 · Obsidian Flat",
        idea="Плоская заливка, одна акцентная краска на интерфейс: бирюза — "
             "действие, белая плашка — финальный шаг. Лайм убран совсем, "
             "радиус 8, верхняя грань подсвечена 1px.",
        use="Главное окно, панель действий, диалоги — везде.",
        emphasis="Белая CTA заметно громче остальных: хорошо, когда финальный "
                 "шаг один на экран.",
        roles=roles(
            filled(TEAL, INK, radius="8px", border="1px solid #0B2A26",
                   hover=TEAL_H, pressed=TEAL_P, focus="2px solid #7CF2E1",
                   disabled=("#1B3A44", DIM)),
            outlined(SURF2, "#DCE6F5", "#2A3A5C", radius="8px", pad="7px 16px",
                     hover_bg=SURFH, hover_border="#3C506F", pressed_bg="#0F2036",
                     focus_border="#7CF2E1", disabled=(SURF, DIM, BORD)),
            filled(WHITE, "#0B1220", radius="8px", weight="700", pad="9px 20px",
                   hover="#FFFFFF", pressed="#CBD5E1", focus="2px solid #7CF2E1",
                   disabled=("#2A3348", DIM)),
            outlined(SURF2, "#FCA5B5", "#5A2A38", radius="8px",
                     hover_bg="#2A1622", hover_border=RED, pressed_bg="#2A1622",
                     focus_border=RED, disabled=(SURF, DIM, BORD)),
        ), h=(38, 34, 40)))

    # 02 — Tonal Soft ------------------------------------------------------
    V.append(dict(
        num="02", slug="tonal_soft", name="02 · Tonal Soft",
        idea="Тинты вместо сплошного цвета: главное действие — бирюза 16 %, "
             "второстепенные — стеклянная рамка, единственная сплошная "
             "кнопка — финальная.",
        use="Экран заполнения формы, где действий много и они равны.",
        emphasis="Низкий контраст: в спешке главное действие не бросается в глаза.",
        roles=roles(
            filled("rgba(45,212,191,16%)", "#7CF2E1", radius="10px",
                   border="1px solid rgba(45,212,191,35%)",
                   hover="rgba(45,212,191,26%)", pressed="rgba(45,212,191,34%)",
                   focus="1px solid #7CF2E1",
                   disabled=("rgba(255,255,255,5%)", "#4E6580")),
            outlined("transparent", "#A8BCD6", "rgba(255,255,255,12%)", radius="10px",
                     hover_bg="rgba(255,255,255,6%)", hover_border="rgba(255,255,255,20%)",
                     pressed_bg="rgba(255,255,255,10%)", focus_border=TEAL,
                     disabled=("transparent", DIM, "rgba(255,255,255,5%)")),
            filled(TEAL, INK, radius="10px", weight="700", pad="9px 20px",
                   hover=TEAL_H, pressed=TEAL_P, focus="2px solid #7CF2E1",
                   disabled=("#1B3A44", DIM)),
        ), h=(38, 34, 40)))

    # 03 — Duotone Gradient ------------------------------------------------
    V.append(dict(
        num="03", slug="duotone_gradient", name="03 · Duotone Gradient",
        idea="Диагональный градиент бирюза → циан на действиях, спокойная "
             "сталь на второстепенных. Глубина без теней и свечения.",
        use="Верхняя панель и финальная CTA.",
        emphasis="Градиент в QSS задаётся стопами вручную; на светлой теме "
                 "нужны другие стопы, иначе выглядит грязно.",
        roles=roles(
            filled(grad([(0, TEAL), (1, "#22D3EE")]), INK, radius="10px",
                   hover=grad([(0, TEAL_H), (1, "#38BDF8")]),
                   pressed=grad([(0, TEAL_P), (1, "#0EA5E9")]),
                   focus="2px solid #7CF2E1", disabled=("#1B3A44", DIM)),
            outlined(SURF, "#D6E2F2", BORD3, radius="10px",
                     hover_bg=SURFH, hover_border="#48608C", pressed_bg="#123043",
                     focus_border=TEAL, disabled=(SURF, DIM, BORD)),
            filled(grad([(0, "#5EEAD4"), (1, TEAL_P)]), INK, radius="10px",
                   weight="700", pad="9px 20px",
                   hover=grad([(0, "#8CF5E5"), (1, TEAL_H)]),
                   pressed=grad([(0, TEAL), (1, "#0F766E")]),
                   focus="2px solid #A7F3E8", disabled=("#1B3A44", DIM)),
        ), h=(38, 34, 40)))

    # 04 — Neon Halo -------------------------------------------------------
    V.append(dict(
        num="04", slug="neon_halo", name="04 · Neon Halo",
        idea="Тёмная заливка и светящийся контур; при наведении ореол "
             "усиливается. Смотрится «живым» на почти чёрном фоне.",
        use="Акцентные действия ассистента, статусные панели.",
        emphasis="Свечение не выражается в QSS — нужна своя отрисовка или "
                 "QGraphicsEffect (один на виджет).",
        special="halo",
        roles=roles(
            filled("#0C1A2B", "#7CF2E1", radius="10px", border="1px solid " + TEAL,
                   hover="#10303A", pressed="#0A1523", focus="1px solid #A7F3E8",
                   disabled=("#0A1523", DIM)),
            outlined("transparent", "#9FE9DF", "rgba(45,212,191,25%)", radius="10px",
                     hover_bg="rgba(45,212,191,8%)", hover_border="rgba(45,212,191,60%)",
                     pressed_bg="rgba(45,212,191,14%)", focus_border="#A7F3E8",
                     disabled=("transparent", DIM, BORD)),
            filled(TEAL, INK, radius="10px", weight="700", pad="9px 20px",
                   hover=TEAL_H, pressed=TEAL_P, focus="1px solid #A7F3E8",
                   disabled=("#1B3A44", DIM)),
        ), h=(38, 34, 40)))

    # 05 — Gunmetal --------------------------------------------------------
    metal = grad([(0, "#34445F"), ("0.5", "#22304A"), (1, "#18233A")], angle=(0, 0, 0, 1))
    metal_h = grad([(0, "#3D5070"), ("0.5", "#2A3A57"), (1, "#1E2B44")], angle=(0, 0, 0, 1))
    metal_p = grad([(0, "#18233A"), ("0.5", "#1D2A42"), (1, "#22304A")], angle=(0, 0, 0, 1))
    chrome = grad([(0, "#F4F7FC"), (1, "#C9D6E8")], angle=(0, 0, 0, 1))
    V.append(dict(
        num="05", slug="gunmetal", name="05 · Gunmetal",
        idea="Металл: вертикальный градиент, светлая верхняя грань, тёмная "
             "нижняя. Кнопка ведёт себя как физическая клавиша.",
        use="Панель инструментов «инструментального» вида.",
        emphasis="При десяти кнопках подряд тяжеловато; стопы нужно подбирать "
                 "под цвет панели.",
        roles=roles(
            filled(metal, "#EAF1FB", radius="8px", border="1px solid #44597F",
                   hover=metal_h, pressed=metal_p, focus="2px solid #7CF2E1",
                   disabled=("#1A2334", DIM)),
            outlined(grad([(0, "#1E2A44"), (1, "#16213C")], angle=(0, 0, 0, 1)),
                     "#C9D6E8", "#2C3D59", radius="8px",
                     hover_bg=BORD2, hover_border="#44597F", pressed_bg="#142038",
                     focus_border=TEAL, disabled=("#141C2B", DIM, BORD)),
            filled(chrome, "#0B1220", radius="8px", weight="700", pad="9px 20px",
                   hover=grad([(0, "#FFFFFF"), (1, "#DCE4EF")], angle=(0, 0, 0, 1)),
                   pressed=grad([(0, "#B9C6D8"), (1, "#D5DEEA")], angle=(0, 0, 0, 1)),
                   focus="2px solid #7CF2E1", disabled=("#2A3348", DIM)),
        ), h=(38, 34, 40)))

    # 06 — Ghost Line ------------------------------------------------------
    V.append(dict(
        num="06", slug="ghost_line", name="06 · Ghost Line",
        idea="Кнопки почти невидимы: контур и подпись, никакой заливки. "
             "Единственная заливка на экране — финальное действие.",
        use="Панели с большим числом вторичных действий, боковые панели.",
        emphasis="Иерархия держится только на одной цветной кнопке — главное "
                 "действие может потеряться.",
        roles=roles(
            outlined("transparent", "#DCE6F5", BORD3, radius="10px",
                     hover_bg="rgba(255,255,255,5%)", hover_border="#4A628A",
                     pressed_bg="rgba(45,212,191,10%)", focus_border=TEAL,
                     disabled=("transparent", "#4E6580", BORD)),
            ghost("#9FB3CC", hover_fg=TXT, focus_border=TEAL),
            filled(TEAL, INK, radius="10px", weight="700", pad="9px 20px",
                   hover=TEAL_H, pressed=TEAL_P, focus="2px solid #7CF2E1",
                   disabled=("#1B3A44", DIM)),
            ghost("#FB7185", hover_bg="rgba(251,113,133,10%)", hover_fg="#FCA5B5",
                  focus_border=RED),
        ), h=(38, 34, 40)))

    # 07 — Capsule Pill ----------------------------------------------------
    V.append(dict(
        num="07", slug="capsule_pill", name="07 · Capsule Pill",
        idea="Капсулы, прописные подписи, компактная высота. Ряды кнопок "
             "читаются как пульт: ровно, плотно, предсказуемо.",
        use="Верхняя панель действий, фильтры, переключатели режимов.",
        emphasis="Прописные в кириллице замедляют чтение длинных подписей "
                 "(«ЗАГРУЗИТЬ ДОКУМЕНТЫ»); Qt не умеет text-transform — "
                 "подписи пишутся заглавными в коде.",
        upper=True,
        roles=roles(
            filled(TEAL, INK, radius="17px", size="9.5pt", weight="700", pad="8px 20px",
                   hover=TEAL_H, pressed=TEAL_P, focus="2px solid #7CF2E1",
                   disabled=("#1B3A44", DIM)),
            outlined("transparent", "#A8BCD6", BORD3, radius="17px", size="9.5pt",
                     pad="7px 18px", hover_bg="rgba(255,255,255,5%)",
                     hover_border="#4A628A", pressed_bg="rgba(255,255,255,9%)",
                     focus_border=TEAL, disabled=("transparent", DIM, BORD)),
            filled(WHITE, "#0B1220", radius="17px", size="9.5pt", weight="700",
                   pad="9px 20px", hover="#FFFFFF", pressed="#CBD5E1",
                   focus="2px solid #7CF2E1", disabled=("#2A3348", DIM)),
        ), h=(34, 32, 38)))

    # 08 — Glass -----------------------------------------------------------
    V.append(dict(
        num="08", slug="glass", name="08 · Glass",
        idea="Полупрозрачные слои и светлая рамка: стекло поверх тёмных "
             "панелей. Прозрачность берёт цвет подложки, поэтому кнопка "
             "«встраивается» в любое место.",
        use="Плавающие панели ассистента, оверлеи, области поверх иконок.",
        emphasis="На плоской поверхности эффект почти не читается; "
                 "полупрозрачность даёт артефакты на некоторых драйверах.",
        roles=roles(
            filled("rgba(94,234,212,16%)", "#B9F7EE", radius="14px",
                   border="1px solid rgba(148,255,240,35%)",
                   hover="rgba(94,234,212,26%)", pressed="rgba(94,234,212,34%)",
                   focus="1px solid #A7F3E8",
                   disabled=("rgba(255,255,255,4%)", "#52698A")),
            outlined("rgba(255,255,255,6%)", "#D6E2F2", "rgba(255,255,255,12%)",
                     radius="14px", hover_bg="rgba(255,255,255,10%)",
                     hover_border="rgba(255,255,255,22%)",
                     pressed_bg="rgba(255,255,255,14%)", focus_border=TEAL,
                     disabled=("transparent", DIM, "rgba(255,255,255,5%)")),
            filled("rgba(241,245,251,92%)", "#0B1220", radius="14px", weight="700",
                   pad="9px 20px", hover="rgba(255,255,255,98%)",
                   pressed="rgba(203,213,225,95%)", focus="2px solid #7CF2E1",
                   disabled=("rgba(255,255,255,8%)", DIM)),
        ), h=(38, 34, 40)))

    # 09 — Soft Neumorph ---------------------------------------------------
    neum_base = {"background": grad([(0, "#1C2A46"), (1, "#0F1929")], angle=(0, 0, 0, 1)),
                 "border-radius": "12px",
                 "border-top": "1px solid #3E5378", "border-left": "1px solid #2C3D59",
                 "border-right": "1px solid #0C1626",
                 "border-bottom": "1px solid #05090F",
                 "font-size": "10.5pt", "padding": "8px 18px"}
    neum_hover = {"background": grad([(0, "#25355A"), (1, "#16213C")], angle=(0, 0, 0, 1)),
                  "border-top": "1px solid #546E9E", "border-left": "1px solid #3A4E72",
                  "border-right": "1px solid #101A2D",
                  "border-bottom": "1px solid #070C16"}
    neum_down = {"background": grad([(0, "#0B1424"), (1, "#131E33")], angle=(0, 0, 0, 1)),
                 "border-top": "1px solid #05090F", "border-left": "1px solid #0C1626",
                 "border-right": "1px solid #3E5378",
                 "border-bottom": "1px solid #4A5E86"}
    V.append(dict(
        num="09", slug="soft_neumorph", name="09 · Soft Neumorph",
        idea="Кнопка «выдавлена» из панели: свет сверху-слева, тень "
             "снизу-справа, при нажатии грани меняются местами.",
        use="Тёмная тема, панель настроек, спокойные экраны.",
        emphasis="Стиль привязан к цвету панели: смена surface ломает эффект. "
                 "Без теней Qt это имитация границами.",
        roles=roles(
            style(dict(neum_base, **{"color": "#5EEAD4", "font-weight": "600"}),
                  hover=dict(neum_hover, **{"color": "#7CF2E1"}),
                  pressed=dict(neum_down, **{"color": "#7CF2E1"}),
                  focus={"border-top": "1px solid #7CF2E1",
                         "border-bottom": "1px solid #7CF2E1"},
                  disabled={"color": DIM,
                            "background": grad([(0, "#141F31"), (1, "#0E182B")],
                                               angle=(0, 0, 0, 1))}),
            style(dict(neum_base, **{"color": "#A8BCD6"}),
                  hover=dict(neum_hover, **{"color": TXT}),
                  pressed=dict(neum_down, **{"color": TXT}),
                  focus={"border-top": "1px solid #4A628A",
                         "border-bottom": "1px solid #4A628A"},
                  disabled={"color": DIM,
                            "background": grad([(0, "#141F31"), (1, "#0E182B")],
                                               angle=(0, 0, 0, 1))}),
            style(dict(neum_base, **{"color": "#A3E635", "font-weight": "700",
                                     "padding": "9px 20px"}),
                  hover=dict(neum_hover, **{"color": "#BEF264"}),
                  pressed=dict(neum_down, **{"color": "#BEF264"}),
                  focus={"border-top": "1px solid #A3E635",
                         "border-bottom": "1px solid #A3E635"},
                  disabled={"color": DIM,
                            "background": grad([(0, "#141F31"), (1, "#0E182B")],
                                               angle=(0, 0, 0, 1))}),
        ), h=(38, 34, 40)))

    # 10 — Accent Rail -----------------------------------------------------
    V.append(dict(
        num="10", slug="accent_rail", name="10 · Accent Rail",
        idea="Плоская плашка с левой акцентной полосой 3px: строка читается "
             "как список действий, полоса — как маркер.",
        use="Списки действий, панель «Разделы», вложенные уровни.",
        emphasis="Полоса смещает текст (нужен padding-left); на узких кнопках "
                 "места для подписи меньше.",
        roles=roles(
            style({"background": SURF2, "color": "#EAF3FF",
                   "border": "1px solid " + BORD2, "border-left": "3px solid " + TEAL,
                   "border-radius": "6px", "font-size": "10.5pt",
                   "font-weight": "600", "padding": "8px 16px 8px 14px"},
                  hover={"background": SURFH, "border-left": "3px solid " + TEAL_H},
                  pressed={"background": "#0F2036", "border-left": "3px solid " + TEAL_P},
                  focus={"border-top": "1px solid #7CF2E1",
                         "border-right": "1px solid #7CF2E1",
                         "border-bottom": "1px solid #7CF2E1"},
                  disabled={"background": SURF, "color": DIM,
                            "border-left": "3px solid " + BORD}),
            style({"background": "transparent", "color": "#A8BCD6",
                   "border": "1px solid transparent",
                   "border-left": "3px solid " + BORD3, "border-radius": "6px",
                   "font-size": "10.5pt", "padding": "8px 16px 8px 14px"},
                  hover={"background": "rgba(255,255,255,4%)", "color": TXT,
                         "border-left": "3px solid #4A628A"},
                  pressed={"background": "rgba(255,255,255,8%)"},
                  focus={"border-top": "1px solid #4A628A"},
                  disabled={"color": DIM}),
            filled(TEAL, INK, radius="6px", weight="700", pad="9px 20px",
                   border="1px solid " + TEAL, hover=TEAL_H, pressed=TEAL_P,
                   focus="2px solid #7CF2E1", disabled=("#1B3A44", DIM)),
        ), h=(38, 34, 40)))

    # 11 — Underline Action ------------------------------------------------
    V.append(dict(
        num="11", slug="underline_action", name="11 · Underline Action",
        idea="Кнопки-метки: подпись и подчёркивание 2px, без плашки. "
             "Ряд читается как табы, действие — единственная плашка.",
        use="Табы, второстепенные действия над формой.",
        emphasis="Выглядит как ссылка — кликабельность держится на курсоре "
                 "и подчёркивании; нужен явный hover.",
        special="underline",
        roles=roles(
            style({"background": "transparent", "color": "#DCE6F5",
                   "border": "none", "border-bottom": "2px solid " + TEAL,
                   "border-radius": "0px", "font-size": "10.5pt",
                   "font-weight": "600", "padding": "8px 8px 6px 8px"},
                  hover={"color": "#7CF2E1", "border-bottom": "2px solid #7CF2E1"},
                  pressed={"background": "rgba(45,212,191,8%)"},
                  focus={"color": "#7CF2E1"},
                  disabled={"color": DIM, "border-bottom": "2px solid " + BORD}),
            style({"background": "transparent", "color": MUTED, "border": "none",
                   "border-bottom": "2px solid transparent", "border-radius": "0px",
                   "font-size": "10.5pt", "padding": "8px 8px 6px 8px"},
                  hover={"color": TXT, "border-bottom": "2px solid #52698A"},
                  pressed={"color": TXT},
                  focus={"color": TXT, "border-bottom": "2px solid " + TEAL},
                  disabled={"color": DIM}),
            filled(TEAL, INK, radius="8px", weight="700", pad="9px 20px",
                   hover=TEAL_H, pressed=TEAL_P, focus="2px solid #7CF2E1",
                   disabled=("#1B3A44", DIM)),
        ), h=(36, 34, 40)))

    # 12 — Terminal Mono ---------------------------------------------------
    V.append(dict(
        num="12", slug="terminal_mono", name="12 · Terminal Mono",
        idea="Моноширинный шрифт, прописные, радиус 2, при нажатии — инверсия. "
             "Инженерная эстетика: кнопка как команда.",
        use="Тёмная тема инструмента, консольные и диагностические панели.",
        emphasis="Моноширинный кириллический текст читается медленнее; "
                 "это вкусовой слой, не универсальный.",
        upper=True, mono=True,
        roles=roles(
            style({"background": "#0A1523", "color": "#5EEAD4",
                   "border": "1px solid " + TEAL, "border-radius": "2px",
                   "font-family": '"Consolas"', "font-size": "9.5pt",
                   "font-weight": "700", "padding": "8px 16px"},
                  hover={"background": "rgba(45,212,191,12%)", "color": "#A7F3E8"},
                  pressed={"background": TEAL, "color": INK},
                  focus={"border": "1px solid #A7F3E8"},
                  disabled={"border": "1px solid " + BORD, "color": "#4E6580"}),
            style({"background": "transparent", "color": MUTED,
                   "border": "1px solid " + BORD2, "border-radius": "2px",
                   "font-family": '"Consolas"', "font-size": "9.5pt",
                   "padding": "8px 14px"},
                  hover={"border": "1px solid " + BORD3, "color": TXT},
                  pressed={"background": "rgba(255,255,255,6%)"},
                  focus={"border": "1px solid " + TEAL},
                  disabled={"color": "#4E6580", "border": "1px solid " + BORD}),
            style({"background": "#5EEAD4", "color": "#04211D",
                   "border": "1px solid #A7F3E8", "border-radius": "2px",
                   "font-family": '"Consolas"', "font-size": "10pt",
                   "font-weight": "700", "padding": "9px 18px"},
                  hover={"background": "#A7F3E8"},
                  pressed={"background": TEAL},
                  focus={"border": "1px solid #FFFFFF"},
                  disabled={"background": "#1B3A44", "color": DIM}),
        ), h=(36, 32, 40)))

    # 13 — Split Button ----------------------------------------------------
    V.append(dict(
        num="13", slug="split_button", name="13 · Split Button",
        idea="Основное действие + сегмент выбора: «Создать договор ▾» "
             "(тип договора), «Распознать ▾» (движок). Один визуальный "
             "объект — два клика.",
        use="Финальная CTA главного окна, распознавание.",
        emphasis="Нужен кастомный виджет и разная обработка двух зон; "
                 "промах по сегменту раздражает.",
        special="split",
        roles=roles(
            filled(TEAL, INK, radius="10px", hover=TEAL_H, pressed=TEAL_P,
                   focus="2px solid #7CF2E1", disabled=("#1B3A44", DIM)),
            outlined(SURF, WHITE, BORD2, radius="10px", pad="7px 16px",
                     hover_bg=SURFH, hover_border=BORD3, pressed_bg="#123043",
                     focus_border=TEAL, disabled=(SURF, DIM, BORD)),
            filled(WHITE, "#0B1220", radius="10px", weight="700", pad="9px 20px",
                   hover="#FFFFFF", pressed="#CBD5E1", focus="2px solid #7CF2E1",
                   disabled=("#2A3348", DIM)),
        ), h=(38, 34, 42)))

    # 14 — Icon Tile -------------------------------------------------------
    V.append(dict(
        num="14", slug="icon_tile", name="14 · Icon Tile",
        idea="Плотная панель инструментов: плитки 44×44 с иконкой и подписью "
             "снизу. Пять действий — на той же площади, что две кнопки.",
        use="Верхняя панель при 5–7 действиях, инструменты ассистента.",
        emphasis="Подписи мельче (9pt), нужен tooltip; для тач-экрана плитки "
                 "мелковаты.",
        special="tiles",
        roles=roles(
            filled(TEAL, INK, radius="10px", weight="600", pad="0px",
                   hover=TEAL_H, pressed=TEAL_P, focus="2px solid #7CF2E1",
                   disabled=("#1B3A44", DIM)),
            outlined(SURF2, "#C9D6E8", "#2A3A5C", radius="10px", pad="0px",
                     hover_bg=SURFH, hover_border="#3C506F", pressed_bg="#123043",
                     focus_border=TEAL, disabled=(SURF, DIM, BORD)),
            filled(WHITE, "#0B1220", radius="10px", weight="700", pad="9px 20px",
                   hover="#FFFFFF", pressed="#CBD5E1", focus="2px solid #7CF2E1",
                   disabled=("#2A3348", DIM)),
        ), h=(44, 44, 40)))

    # 15 — Tinted Quiet ----------------------------------------------------
    V.append(dict(
        num="15", slug="tinted_quiet", name="15 · Tinted Quiet",
        idea="Только тинты: плашки едва видны, цвет остаётся в тексте. "
             "Самый тихий вариант — интерфейс не спорит с содержимым.",
        use="Глубоко тёмные экраны, режим «сосредоточиться на форме».",
        emphasis="Самые низкие контрасты из всех вариантов: на дешёвых "
                 "матрицах плашки пропадают.",
        roles=roles(
            style({"background": "rgba(45,212,191,10%)", "color": "#5EEAD4",
                   "border": "none", "border-radius": "10px",
                   "font-size": "10.5pt", "font-weight": "600", "padding": "8px 18px"},
                  hover={"background": "rgba(45,212,191,18%)", "color": "#A7F3E8"},
                  pressed={"background": "rgba(45,212,191,26%)"},
                  focus={"border": "1px solid #5EEAD4"},
                  disabled={"background": "rgba(255,255,255,3%)", "color": "#4E6580"}),
            style({"background": "rgba(255,255,255,3%)", "color": MUTED,
                   "border": "none", "border-radius": "10px",
                   "font-size": "10.5pt", "padding": "8px 16px"},
                  hover={"background": "rgba(255,255,255,7%)", "color": TXT},
                  pressed={"background": "rgba(255,255,255,11%)"},
                  focus={"border": "1px solid #4A628A"},
                  disabled={"color": "#4E6580"}),
            style({"background": "rgba(163,230,53,14%)", "color": "#D9F99D",
                   "border": "none", "border-radius": "10px",
                   "font-size": "10.5pt", "font-weight": "700", "padding": "9px 20px"},
                  hover={"background": "rgba(163,230,53,22%)", "color": "#ECFCCB"},
                  pressed={"background": "rgba(163,230,53,28%)"},
                  focus={"border": "1px solid #D9F99D"},
                  disabled={"background": "rgba(255,255,255,3%)", "color": "#4E6580"}),
        ), h=(38, 34, 40)))

    # 16 — Action Card CTA -------------------------------------------------
    V.append(dict(
        num="16", slug="action_card", name="16 · Action Card CTA",
        idea="Финальный шаг — кнопка-карточка: заголовок и подпись "
             "«DOCX · сохранить в журнал». Объясняет, что произойдёт.",
        use="Единственный финальный шаг экрана (Создать договор).",
        emphasis="Высота 56px съедает место в нижней панели; подпись требует "
                 "кастомного виджета, обычный QPushButton её не отрисует.",
        special="card",
        roles=roles(
            filled(TEAL, INK, radius="10px", hover=TEAL_H, pressed=TEAL_P,
                   focus="2px solid #7CF2E1", disabled=("#1B3A44", DIM)),
            outlined(SURF, WHITE, BORD2, radius="10px", pad="7px 16px",
                     hover_bg=SURFH, hover_border=BORD3, pressed_bg="#123043",
                     focus_border=TEAL, disabled=(SURF, DIM, BORD)),
            filled(grad([(0, "#F4F7FC"), (1, "#CBD5E1")], angle=(0, 0, 0, 1)),
                   "#0B1220", radius="12px", weight="700", pad="0px",
                   hover=grad([(0, "#FFFFFF"), (1, "#DCE4EF")], angle=(0, 0, 0, 1)),
                   pressed=grad([(0, "#C2CEDE"), (1, "#E3E9F2")], angle=(0, 0, 0, 1)),
                   focus="2px solid #7CF2E1", disabled=("#2A3348", DIM)),
        ), h=(38, 34, 56)))

    # 17 — Focus-Ready -----------------------------------------------------
    V.append(dict(
        num="17", slug="focus_ready", name="17 · Focus-Ready",
        idea="Плоская база плюс обязательный слой доступности: кольцо фокуса "
             "2px с отступом, высота 38 у всех, зоны нажатия не меньше 34px.",
        use="Технический слой под любую тему — брать вместе с любым "
            "понравившимся видом.",
        emphasis="Кольцо фокуса добавляет 2px — в ряду нужны одинаковые "
                 "размеры, иначе кнопки «дёргаются».",
        roles=roles(
            filled(TEAL, INK, radius="8px", border="2px solid transparent",
                   hover=TEAL_H, pressed=TEAL_P, focus="2px solid #FFFFFF",
                   disabled=("#1B3A44", DIM)),
            outlined(SURF, WHITE, BORD2, radius="8px", pad="6px 16px",
                     hover_bg=SURFH, hover_border=BORD3, pressed_bg="#123043",
                     focus_border="#7CF2E1", disabled=(SURF, DIM, BORD)),
            filled(WHITE, "#0B1220", radius="8px", weight="700", pad="8px 20px",
                   border="2px solid transparent",
                   hover="#FFFFFF", pressed="#CBD5E1", focus="2px solid " + TEAL,
                   disabled=("#2A3348", DIM)),
        ), h=(38, 38, 44)))

    # 18 — Solid Plate -----------------------------------------------------
    V.append(dict(
        num="18", slug="solid_plate", name="18 · Solid Plate",
        idea="Только заливки, ни одной рамки: иерархия — светлотой плашки "
             "(бирюза → поверхность → светлая). Самое спокойное чтение "
             "ряда из пяти кнопок.",
        use="Тёмная тема, главное окно, панели действий.",
        emphasis="Плашки почти не видны на очень тёмной панели, если не "
                 "подобрать surface чуть светлее фона.",
        roles=roles(
            style({"background": TEAL, "color": INK, "border": "none",
                   "border-radius": "10px", "font-size": "10.5pt",
                   "font-weight": "600", "padding": "8px 18px"},
                  hover={"background": TEAL_H}, pressed={"background": TEAL_P},
                  focus={"border": "2px solid #A7F3E8"},
                  disabled={"background": "#1B3A44", "color": DIM}),
            style({"background": "#1B2A47", "color": "#DCE6F5", "border": "none",
                   "border-radius": "10px", "font-size": "10.5pt",
                   "padding": "8px 16px"},
                  hover={"background": "#223555", "color": "#FFFFFF"},
                  pressed={"background": "#142038"},
                  focus={"border": "2px solid #4A628A"},
                  disabled={"background": "#141C2B", "color": DIM}),
            style({"background": WHITE, "color": "#0B1220", "border": "none",
                   "border-radius": "10px", "font-size": "10.5pt",
                   "font-weight": "700", "padding": "9px 20px"},
                  hover={"background": "#FFFFFF"}, pressed={"background": "#CBD5E1"},
                  focus={"border": "2px solid #A7F3E8"},
                  disabled={"background": "#2A3348", "color": DIM}),
            style({"background": "#2A1622", "color": "#FCA5B5", "border": "none",
                   "border-radius": "10px", "font-size": "10.5pt",
                   "padding": "8px 16px"},
                  hover={"background": "#3A1B2B", "color": "#FECDD3"},
                  pressed={"background": "#241118"},
                  focus={"border": "2px solid " + RED},
                  disabled={"background": "#1A1218", "color": DIM}),
        ), h=(38, 34, 42)))

    return V


# ─────────────────────────────────────────────────────────────
# Отрисовка карточек
# ─────────────────────────────────────────────────────────────

CARD_W = 1360
LEFT_W = 330
MARGIN = 22


def label(text, size, color, weight="400", wrap=False, mono=False):
    lab = QLabel(text)
    lab.setWordWrap(wrap)
    family = '"Consolas", "Courier New"' if mono else '"Segoe UI"'
    lab.setStyleSheet(
        "QLabel { color: %s; font-family: %s; font-size: %s; font-weight: %s;"
        " background: transparent; }" % (color, family, size, weight)
    )
    if wrap:
        lab.setFixedWidth(LEFT_W)
    return lab


def state_row(spec, role="primary"):
    states = spec["roles"][role]
    height = spec["h"][0]
    row = QHBoxLayout()
    row.setSpacing(12)
    for key, caption in zip(STATE_KEYS, STATE_CAPTIONS):
        column = QVBoxLayout()
        column.setSpacing(6)
        button = make_button(states[key], "Сохранить", 152, height)
        column.addWidget(button)
        column.addWidget(label(caption, "8.5pt", "#6E86A6"))
        column.setAlignment(Qt.AlignHCenter)
        row.addLayout(column)
    row.addStretch(1)
    return row


TILE_CAPTIONS = ("Распознать", "Документы", "В базу", "База", "Настройки")


def action_row(spec):
    roles_ = spec["roles"]
    primary = roles_["primary"]
    secondary = roles_["secondary"]
    special = spec.get("special")
    upper = spec.get("upper")
    height = spec["h"][0]

    if special == "tiles":
        row = QHBoxLayout()
        row.setSpacing(18)
        for index, (_text, icon) in enumerate(ACTION_BAR):
            props = primary["normal"] if index == 0 else secondary["normal"]
            tile = make_button(props, "", 44, 44, icon)
            column = QVBoxLayout()
            column.setSpacing(6)
            column.setAlignment(Qt.AlignHCenter)
            column.addWidget(tile, 0, Qt.AlignHCenter)
            column.addWidget(label(TILE_CAPTIONS[index], "8.5pt", "#6E86A6"))
            row.addLayout(column)
        row.addStretch(1)
        return row

    if special == "underline":
        metrics_font = QFont("Segoe UI")
        metrics_font.setPointSizeF(10.5)
        metrics = QFontMetrics(metrics_font)
        row = QHBoxLayout()
        row.setSpacing(26)
        for index, (text, icon) in enumerate(ACTION_BAR):
            props = primary["normal"] if index == 0 else secondary["normal"]
            width = metrics.horizontalAdvance(text) + 54
            row.addWidget(make_button(props, text, width, height, icon))
        row.addStretch(1)
        return row

    row = QHBoxLayout()
    row.setSpacing(8)
    for index, (text, icon) in enumerate(ACTION_BAR):
        title = text.upper() if upper else text
        if index == 0:
            if special == "split":
                title = "Распознать"
                row.addWidget(SplitButton(primary["normal"], secondary["normal"],
                                          title, 200, height, icon))
            elif special == "halo":
                row.addWidget(HaloButton(primary["normal"], title, 190, height,
                                         (TEAL, 26), icon))
            else:
                row.addWidget(make_button(primary["normal"], title, 200, height, icon))
        else:
            width = {1: 206, 2: 186, 3: 150}.get(index, 140)
            row.addWidget(make_button(secondary["normal"], title, width,
                                      spec["h"][1], icon))
    row.addStretch(1)
    return row


def footer_row(spec):
    roles_ = spec["roles"]
    special = spec.get("special")
    upper = spec.get("upper")
    row = QHBoxLayout()
    row.setSpacing(10)
    text, icon = FOOTER[0]
    text = text.upper() if upper else text
    accent = roles_["accent"]["normal"]
    if special == "card":
        row.addWidget(ActionCard(accent, text, "DOCX · сохранить в журнал", 268,
                                 spec["h"][2], sub_color="#4A5A72"))
    elif special == "split":
        row.addWidget(SplitButton(accent, roles_["secondary"]["normal"], text,
                                  286, spec["h"][2], icon))
    elif special == "halo":
        row.addWidget(HaloButton(accent, text, 226, spec["h"][2], (TEAL, 18), icon))
    else:
        row.addWidget(make_button(accent, text, 226, spec["h"][2], icon))
    second_text, second_icon = FOOTER[1]
    second_text = second_text.upper() if upper else second_text
    row.addWidget(make_button(roles_["secondary"]["normal"], second_text, 186,
                              spec["h"][1], second_icon))
    third_text, third_icon = FOOTER[2]
    third_text = third_text.upper() if upper else third_text
    row.addWidget(make_button(roles_["danger"]["normal"], third_text, 142,
                              spec["h"][1], third_icon))
    row.addStretch(1)
    return row


def build_card(spec):
    card = QWidget()
    card.setObjectName("card")
    card.setStyleSheet(
        "QWidget#card { background: %s; border: 1px solid #1B2740;"
        " border-radius: 14px; }" % BG_CARD
    )
    outer = QHBoxLayout(card)
    outer.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
    outer.setSpacing(24)

    left = QVBoxLayout()
    left.setSpacing(6)
    tag = TAGS.get(spec["num"], "ВАРИАНТ")
    left.addWidget(label("%s   ·   %s" % (spec["num"], tag), "8.5pt", "#6E86A6"))
    name = label(spec["name"], "15pt", WHITE, weight="700")
    left.addWidget(name)
    left.addSpacing(4)
    left.addWidget(label(spec["idea"], "10pt", "#9FB3CC", wrap=True))
    left.addSpacing(4)
    if spec.get("use") not in (None, "", "—"):
        left.addWidget(label("Где: " + spec["use"], "9pt", "#7C93B0", wrap=True))
    left.addStretch(1)
    left_widget = QWidget()
    left_widget.setLayout(left)
    left_widget.setFixedWidth(LEFT_W)
    outer.addWidget(left_widget)

    right = QVBoxLayout()
    right.setSpacing(12)
    right.addLayout(state_row(spec))
    right.addLayout(action_row(spec))
    right.addLayout(footer_row(spec))
    right.addStretch(1)
    outer.addLayout(right, 1)

    card.setFixedWidth(CARD_W)
    card.adjustSize()
    return card


def shoot(widget, path, background=BG_WINDOW):
    """Рендер виджета в PNG на фоне окна."""
    app = QApplication.instance()
    widget.show()
    app.processEvents()
    widget.adjustSize()
    app.processEvents()
    size = widget.size()
    image = QPixmap(size)
    image.fill(QColor(background))
    painter = QPainter(image)
    widget.render(painter)
    painter.end()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    image.save(path)
    widget.hide()
    return image


# ─────────────────────────────────────────────────────────────
# Обзорный лист
# ─────────────────────────────────────────────────────────────

def build_sheet(variants):
    sheet = QWidget()
    sheet.setObjectName("sheet")
    sheet.setStyleSheet(
        "QWidget#sheet { background: %s; }" % BG_WINDOW
    )
    column = QVBoxLayout(sheet)
    column.setContentsMargins(26, 22, 26, 22)
    column.setSpacing(8)
    column.addWidget(label("19 вариантов кнопок · тёмная тема Logistics Contractor",
                           "15pt", WHITE, weight="700"))
    column.addWidget(label(
        "Слева направо: главное действие · второстепенное · финальное · опасное. "
        "Крупные карточки — в папке cards/.", "9.5pt", MUTED))
    column.addSpacing(6)

    for spec in variants:
        row = QHBoxLayout()
        row.setSpacing(10)
        name = label(spec["name"], "10pt", "#C9D6E8", weight="600")
        name.setFixedWidth(228)
        row.addWidget(name)
        upper = spec.get("upper")
        texts = ["Действие", "Второстепенное", "Создать договор", "Удалить"]
        if upper:
            texts = [text.upper() for text in texts]
        row.addWidget(make_button(spec["roles"]["primary"]["normal"], texts[0],
                                  196, 34))
        row.addWidget(make_button(spec["roles"]["secondary"]["normal"], texts[1],
                                  170, 34))
        row.addWidget(make_button(spec["roles"]["accent"]["normal"], texts[2],
                                  190, 34))
        row.addWidget(make_button(spec["roles"]["danger"]["normal"], texts[3],
                                  120, 32))
        row.addStretch(1)
        column.addLayout(row)

    sheet.setFixedWidth(1180)
    sheet.adjustSize()
    return sheet


def build_compare(variants, ids):
    """Сравнение «до / после»: панели действий выбранных вариантов друг под другом."""
    widget = QWidget()
    widget.setObjectName("cmp")
    widget.setStyleSheet("QWidget#cmp { background: %s; }" % BG_WINDOW)
    column = QVBoxLayout(widget)
    column.setContentsMargins(24, 20, 24, 20)
    column.setSpacing(14)
    column.addWidget(label("Панель действий: до и после", "13pt", WHITE, weight="700"))
    for spec in variants:
        if spec["num"] not in ids:
            continue
        caption = "%s  —  %s" % (spec["num"], spec["name"])
        column.addWidget(label(caption, "9pt", MUTED))
        column.addLayout(action_row(spec))
        column.addSpacing(2)
        column.addLayout(footer_row(spec))
        column.addSpacing(10)
    widget.setFixedWidth(1000)
    widget.adjustSize()
    return widget


# ─────────────────────────────────────────────────────────────
# Выгрузка QSS и отчёт о контрастах
# ─────────────────────────────────────────────────────────────

ROLE_SELECTORS = {"primary": "QPushButton#primary",
                  "secondary": "QPushButton#secondary",
                  "accent": "QPushButton#accent",
                  "danger": "QPushButton#danger"}

ROLE_COMMENTS = {
    "primary": "главное действие вкладки",
    "secondary": "второстепенные действия, панель инструментов",
    "accent": "финальное действие («Создать договор»)",
    "danger": "опасное действие («Удалить», «Очистить»)",
}

def export_qss(spec, path):
    lines = []
    lines.append("/* ─────────────────────────────────────────────────────────────")
    lines.append("   %s" % spec["name"])
    lines.append("")
    lines.append("   Вариант кнопок для тёмной темы Logistics Contractor.")
    lines.append("   Вставлять в ui/theme.py → qss(), вместо блока «── Кнопки ──».")
    lines.append("   Значения даны готовыми hex/градиентами для DARK_PRO;")
    lines.append("   для архитектуры проекта каждый цвет лучше вынести в")
    lines.append("   ui/theme_palettes.py отдельным ключом палитры и подставить")
    lines.append("   в шаблон через {ключ} (theme.py собирает QSS f-строкой).")
    lines.append("")
    lines.append("   Идея: %s" % spec["idea"].replace("\n", " "))
    if spec.get("emphasis"):
        lines.append("   Внимание: %s" % spec["emphasis"].replace("\n", " "))
    lines.append("   ───────────────────────────────────────────────────────────── */")
    lines.append("")
    for role in ("primary", "secondary", "accent", "danger"):
        states = spec["roles"][role]
        base = states["normal"]
        selector = ROLE_SELECTORS[role]
        lines.append("/* %s — %s */" % (role, ROLE_COMMENTS[role]))
        lines.append(qss_block(base, selector))
        for key, pseudo in (("hover", ":hover"), ("pressed", ":pressed"),
                            ("focus", ":focus"), ("disabled", ":disabled")):
            changes = diff(base, states[key])
            if changes:
                lines.append(qss_block(changes, selector + pseudo))
        lines.append("")
    if spec.get("special") == "tiles":
        lines.append("/* Плитка 44×44: на кнопку ставится тот же QSS без текста,")
        lines.append("   подпись 8.5pt — отдельным QLabel под кнопкой. */")
    if spec["num"] == "04":
        lines.append("/* Свечение QSS не умеет: нужен QGraphicsDropShadowEffect")
        lines.append("   (один эффект на виджет) или своя отрисовка ореола, как")
        lines.append("   в HaloButton из render_mockups.py. */")
    lines.append("")
    text = "\n".join(line for line in lines if line is not None)
    with open(path, "w", encoding="utf-8", errors="strict") as handle:
        handle.write(text + "\n")


def to_rgba(color):
    """Приводит цвет QSS (#RRGGBB или rgba(...)) к (r, g, b, alpha)."""
    if color.startswith("#"):
        return (int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16), 1.0)
    match = re.match(r"rgba\(([^)]*)\)", color)
    if not match:
        return (0, 0, 0, 1.0)
    parts = [p.strip() for p in match.group(1).split(",")]
    r, g, b = int(parts[0]), int(parts[1]), int(parts[2])
    alpha_raw = parts[3] if len(parts) > 3 else "1"
    alpha = float(alpha_raw[:-1]) / 100.0 if alpha_raw.endswith("%") else float(alpha_raw)
    return (r, g, b, alpha)


def blend(color, base):
    """Накладывает полупрозрачный цвет на подложку и возвращает hex."""
    r, g, b, alpha = to_rgba(color)
    br, bg_, bb, _ = to_rgba(base)
    return "#%02X%02X%02X" % (int(r * alpha + br * (1 - alpha)),
                              int(g * alpha + bg_ * (1 - alpha)),
                              int(b * alpha + bb * (1 - alpha)))


def luminance(hex_color):
    r, g, b = (int(hex_color[1:3], 16) / 255.0,
               int(hex_color[3:5], 16) / 255.0,
               int(hex_color[5:7], 16) / 255.0)

    def channel(value):
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4

    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(fg, bg):
    lum1, lum2 = sorted((luminance(fg), luminance(bg)), reverse=True)
    return (lum1 + 0.05) / (lum2 + 0.05)


def role_contrasts(props):
    """Контраст подписи к фону кнопки (для градиента — худший из стопов)."""
    background = props.get("background", "transparent")
    foreground = props.get("color", TXT)
    if "gradient" in str(background):
        stops = re.findall(r"stop:\d(?:\.\d)?\s*(#[0-9A-Fa-f]{6})", background)
        ratios = [contrast(foreground, stop) for stop in stops] or [0.0]
        return min(ratios), max(ratios), "градиент"
    bg_hex = BG_CARD if background == "transparent" else blend(background, BG_CARD)
    value = contrast(foreground, bg_hex)
    return value, value, ""


# ─────────────────────────────────────────────────────────────
# HTML-превью
# ─────────────────────────────────────────────────────────────

def export_html(variants, path):
    rows = []
    for spec in variants:
        image = "cards/%s_%s.png" % (spec["num"], spec["slug"])
        rows.append(
            '<figure><img src="%s" alt="%s"><figcaption><b>%s</b><br>%s</figcaption></figure>'
            % (html.escape(image), html.escape(spec["name"]),
               html.escape(spec["name"]), html.escape(spec["idea"]))
        )
    page = """<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<title>Варианты кнопок · Logistics Contractor</title>
<style>
  body { background:#070B14; color:#E2E8F0; font:15px/1.5 "Segoe UI", sans-serif;
         margin:0; padding:32px; }
  h1 { font-size:26px; margin:0 0 6px; color:#F1F5FB; }
  p.lead { color:#8FA3BF; margin:0 0 28px; max-width:900px; }
  figure { margin:0 0 26px; }
  img { width:100%; max-width:1260px; border-radius:14px; display:block;
        border:1px solid #1B2740; }
  figcaption { color:#8FA3BF; font-size:13px; margin-top:8px; max-width:1260px; }
  figcaption b { color:#E2E8F0; }
</style></head><body>
<h1>Варианты кнопок · тёмная тема</h1>
<p class="lead">Картинки отрисованы настоящим Qt с QSS из файлов qss/ — это не
художественный эскиз, а то, что получится в приложении. Готовые правила —
в папке qss/, описание — в README.md.</p>
__ROWS__
</body></html>
"""
    page = page.replace("__ROWS__", "\n".join(rows))
    with open(path, "w", encoding="utf-8", errors="strict") as handle:
        handle.write(page)


# ─────────────────────────────────────────────────────────────
# Главный сценарий
# ─────────────────────────────────────────────────────────────

def main():
    global app
    app = QApplication(sys.argv)
    load_fonts()
    font = QFont("Segoe UI")
    font.setPointSizeF(10.5)
    app.setFont(font)

    variants = build_variants()
    os.makedirs(os.path.join(HERE, "cards"), exist_ok=True)
    os.makedirs(os.path.join(HERE, "qss"), exist_ok=True)

    report = []
    report.append("КОНТРАСТЫ (WCAG 2.1, минимум для текста 4.5:1, для крупного 3.0:1)")
    report.append("вариант                          роль        контраст  вывод")

    for spec in variants:
        card = build_card(spec)
        image = shoot(card, os.path.join(HERE, "cards", "%s_%s.png"
                                         % (spec["num"], spec["slug"])))
        spec["image"] = "cards/%s_%s.png" % (spec["num"], spec["slug"])
        spec["size"] = [image.width(), image.height()]
        export_qss(spec, os.path.join(HERE, "qss", "%s_%s.qss"
                                      % (spec["num"], spec["slug"])))
        for role in ("primary", "secondary", "accent", "danger"):
            low, high, note = role_contrasts(spec["roles"][role]["normal"])
            verdict = "ок" if low >= 4.5 else ("крупный текст" if low >= 3.0 else "НИЗКИЙ")
            report.append("%-32s %-11s %5.2f     %s %s"
                          % (spec["name"], role, low, verdict, note))

    sheet = build_sheet(variants)
    shoot(sheet, os.path.join(HERE, "sheet_overview.png"))

    compare = build_compare(variants, ("00", "01"))
    shoot(compare, os.path.join(HERE, "compare_before_after.png"))

    export_html(variants, os.path.join(HERE, "preview.html"))

    manifest = [{k: spec[k] for k in ("num", "slug", "name", "idea", "use",
                                      "emphasis", "image", "size")}
                for spec in variants]
    with open(os.path.join(HERE, "variants.json"), "w", encoding="utf-8",
              errors="strict") as handle:
        json.dump(manifest, handle, ensure_ascii=False, indent=2)

    with open(os.path.join(HERE, "report.txt"), "w", encoding="utf-8",
              errors="strict") as handle:
        handle.write("\n".join(report) + "\n")


if __name__ == "__main__":
    main()
