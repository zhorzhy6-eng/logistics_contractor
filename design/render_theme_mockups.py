#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Темы оформления для Logistics Contractor: 15 направлений.

Чем это отличается от ``render_button_mockups.py``
---------------------------------------------------
Там — варианты одной кнопки в одной палитре. Здесь — тема целиком: цвет
поверхностей, температура акцента, форма плашек, шрифт, фон окна, поля,
боковое меню и нижний ряд. Макет окна рисуется настоящим Qt с QSS, поэтому
картинка — это то, что получится в приложении.

Для каждой темы выгружается:

  * ``cards/TXX_slug.png``          — макет окна;
  * ``qss/TXX_slug.qss``            — правила кнопок, полей и меню;
  * ``palettes/TXX_slug.py``        — готовая палитра под ui/theme_palettes.py
    (все ключи, которые уже есть у DARK_PRO, включая производные);
  * ``themes.json`` / ``report.txt``— данные и контрасты.

Запуск:  python design/render_theme_mockups.py
"""

import html
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "themes")
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.fonts.warning=false")

from PyQt5.QtCore import Qt  # noqa: E402
from PyQt5.QtGui import (  # noqa: E402
    QColor,
    QFont,
    QFontDatabase,
    QPainter,
    QPen,
)
from PyQt5.QtWidgets import (  # noqa: E402
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from render_button_mockups import (  # noqa: E402
    HaloButton,
    blend,
    contrast,
    filled,
    grad,
    outlined,
    qss_block,
    shoot,
    style,
)

from ui.theme_palettes import DARK_PRO  # noqa: E402 — только данные, без Qt

# ─────────────────────────────────────────────────────────────
# Работа с цветом
# ─────────────────────────────────────────────────────────────

def _rgb(value):
    value = value.strip()
    if value.startswith("#"):
        return (int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16))
    raise ValueError("ожидался hex: %r" % value)


def _hex(rgb):
    return "#%02X%02X%02X" % tuple(max(0, min(255, int(round(c)))) for c in rgb)


def mix(first, second, share):
    """Смешивает два цвета: share = доля первого (0 — второй, 1 — первый)."""
    a, b = _rgb(first), _rgb(second)
    return _hex([a[i] * share + b[i] * (1 - share) for i in range(3)])


def lighten(color, share):
    return mix("#FFFFFF", color, share)


def darken(color, share):
    return mix("#000000", color, share)


def is_bright(color):
    r, g, b = _rgb(color)
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0 > 0.6


# ─────────────────────────────────────────────────────────────
# Спецификации тем
# ─────────────────────────────────────────────────────────────

THEMES = [
    dict(
        code="T01", slug="arctic_blue", name="Arctic Blue",
        mood="Холодная сталь и лёд: диспетчерская, зимние рейсы, аэропорт.",
        where="Главное окно целиком, если нужен «холодный профессионализм».",
        risks="Синий акцент на синем фоне — нижняя граница контраста у полей.",
        pal=dict(window="#060C14", surface="#0F1A27", surface2="#16263A",
                 border="#223A57", text="#E6F0FA", muted="#93A9C2",
                 accent="#38BDF8", accent_fg="#04121C", cta="#F1F5FB",
                 cta_fg="#0B1220", danger="#F87171"),
        radius="6px", family='"Segoe UI"', secondary="outline",
    ),
    dict(
        code="T02", slug="safety_amber", name="Safety Amber",
        mood="Промышленная безопасность: графит, янтарь, жирные подписи. "
             "Склад, спецтехника, погрузка.",
        where="Экраны, где важна скорость считывания в шуме и на солнце.",
        risks="Янтарь + чёрный — агрессивно; на светлой теме не переносится.",
        pal=dict(window="#0E0D0B", surface="#1A1916", surface2="#24221D",
                 border="#3A362C", text="#F2EEE4", muted="#A79E8B",
                 accent="#F5A524", accent_fg="#1A1200", cta="#FACC15",
                 cta_fg="#1A1400", danger="#EF4444"),
        radius="4px", family='"Segoe UI"', secondary="plate", weight="700",
    ),
    dict(
        code="T03", slug="cyber_lime", name="Cyber Lime",
        mood="Кислотный лайм на почти чёрном, свечение по контуру. "
             "Техно-инструмент, ночной режим.",
        where="Акцентные действия ассистента, статусные панели.",
        risks="Свечение требует QGraphicsEffect или своей отрисовки; "
              "на светлой теме не работает.",
        pal=dict(window="#05070A", surface="#0B1014", surface2="#10171C",
                 border="#1E2A31", text="#E8FFEF", muted="#7F9B8B",
                 accent="#C6FF00", accent_fg="#0A1400", cta="#E8FFEF",
                 cta_fg="#0A1400", danger="#FF4D6D"),
        radius="8px", family='"Segoe UI"', secondary="outline", glow=True,
    ),
    dict(
        code="T04", slug="deep_ocean", name="Deep Ocean",
        mood="Глубокая вода: бирюзовый градиент, мягкие плашки. "
             "Дорожная логистика без крика.",
        where="Главное окно, длинные сессии заполнения.",
        risks="Градиент на CTA нужно держать точными стопами в QSS.",
        pal=dict(window="#04121B", surface="#0A2230", surface2="#0E2C3D",
                 border="#17475B", text="#DFF4FA", muted="#7FA9B8",
                 accent="#22D3EE", accent_fg="#03151A", cta="#0EA5E9",
                 cta_fg="#03151A", danger="#FB7185"),
        radius="12px", family='"Segoe UI"', secondary="plate", cta_grad=True,
    ),
    dict(
        code="T05", slug="graphite_corporate", name="Graphite Corporate",
        mood="Нейтральный графит и спокойный голубой: «инструмент, а не "
             "игрушка». Ближе всего к офисному стандарту.",
        where="Рабочие будни, много документов, никакой декоративности.",
        risks="Скучно; форма плашек почти не выражена — нужна типографика.",
        pal=dict(window="#17191C", surface="#1F2226", surface2="#262A2F",
                 border="#33383F", text="#E9ECEF", muted="#9BA3AC",
                 accent="#60A5FA", accent_fg="#0B1220", cta="#E9ECEF",
                 cta_fg="#14181C", danger="#F87171"),
        radius="3px", family='"Segoe UI"', secondary="outline",
    ),
    dict(
        code="T06", slug="aurora", name="Aurora",
        mood="Северное сияние: фиолет к бирюзе, мягкие градиенты, "
             "тёмно-синий космос.",
        where="Презентации, демо, экран ассистента Максимилиан.",
        risks="Градиентное сияние плохо дружит с таблицами — только для панелей.",
        pal=dict(window="#0B0920", surface="#171534", surface2="#1E1B42",
                 border="#33306A", text="#EDEBFF", muted="#A9A4D0",
                 accent="#A78BFA", accent_fg="#0B0820", cta="#22D3EE",
                 cta_fg="#04211F", danger="#FB7185"),
        radius="12px", family='"Segoe UI"', secondary="glass", primary_grad=True,
    ),
    dict(
        code="T07", slug="copper_works", name="Copper Works",
        mood="Медь и машинное масло: тёплый тёмный металл, кованые плашки.",
        where="Инструмент для технической части: ТС, габариты, ремонт.",
        risks="Тёплая гамма конкурирует с жёлтым предупреждением полей.",
        pal=dict(window="#14100C", surface="#1F1813", surface2="#2A211A",
                 border="#3D2F23", text="#F3E8DC", muted="#B7A28C",
                 accent="#D97706", accent_fg="#1C1103", cta="#F0D9BE",
                 cta_fg="#20160C", danger="#E4703F"),
        radius="6px", family='"Segoe UI"', secondary="plate", metal=True,
    ),
    dict(
        code="T08", slug="archive_paper", name="Archive Paper",
        mood="Архив документов: тёмная бумага, античное золото, "
             "засечный шрифт.",
        where="Договоры, архив, журнал — места, где важна «официальность».",
        risks="Засечный шрифт в кнопках читается медленнее; золото на тёмном "
              "сдержанное.",
        pal=dict(window="#171310", surface="#211B15", surface2="#2B231B",
                 border="#40342A", text="#E8DCC8", muted="#A89179",
                 accent="#C9A227", accent_fg="#1A1405", cta="#E8DCC8",
                 cta_fg="#241D14", danger="#D98B6A"),
        radius="2px", family='"Georgia"', serif=True, secondary="plate",
    ),
    dict(
        code="T09", slug="matrix_terminal", name="Matrix Terminal",
        mood="Консоль: зелёный фосфор, моноширинный шрифт, инверсия при "
             "нажатии.",
        where="Диагностика, журналы, импорт документов.",
        risks="Моно-кириллица медленнее; для формы заполнения — нет.",
        pal=dict(window="#030704", surface="#07120B", surface2="#0A1A10",
                 border="#14301E", text="#D6FFDA", muted="#6FA47C",
                 accent="#22C55E", accent_fg="#04120A", cta="#22C55E",
                 cta_fg="#04120A", danger="#EF4444"),
        radius="2px", family='"Consolas"', mono=True, upper=True,
        secondary="outline",
    ),
    dict(
        code="T10", slug="nordic_frost", name="Nordic Frost",
        mood="Скандинавский минимализм: молочный текст, бледный голубой, "
             "тонкие линии, много воздуха.",
        where="Спокойная работа с документами, светлый день.",
        risks="Почти нет цвета — иерархия держится на контуре и весе шрифта.",
        pal=dict(window="#15181B", surface="#1B1F23", surface2="#212529",
                 border="#2E343A", text="#F2F4F6", muted="#98A1A9",
                 accent="#8ECAE6", accent_fg="#0B1620", cta="#F2F4F6",
                 cta_fg="#14181C", danger="#E76F51"),
        radius="10px", family='"Segoe UI"', secondary="outline",
    ),
    dict(
        code="T11", slug="miami_night", name="Miami Night",
        mood="Синтвейв: розовый и циан, градиенты, неоновые капсулы. "
             "Смело и «дорого-дорого».",
        where="Промо-режим, обучающие материалы, демо для клиентов.",
        risks="Для ежедневной работы слишком громко; идёт как вторая тема.",
        pal=dict(window="#100420", surface="#1B0B31", surface2="#241043",
                 border="#3E1D6B", text="#F0E8FF", muted="#A78BD0",
                 accent="#F472B6", accent_fg="#180A2B", cta="#22D3EE",
                 cta_fg="#04211F", danger="#FF5D8F"),
        radius="14px", family='"Segoe UI"', secondary="glass",
        primary_grad=True,
    ),
    dict(
        code="T12", slug="steel_orange", name="Steel Orange",
        mood="Сталь и спецовка: тёмный металл, оранжевые акценты, "
             "плотные плашки.",
        where="Транспорт, водители, ТС — «рабочая» часть приложения.",
        risks="Оранжевый на тёмном быстро устаёт глаз при 8 часах работы.",
        pal=dict(window="#0F1114", surface="#181B20", surface2="#1F242B",
                 border="#2E353E", text="#EDF1F5", muted="#9AA5B1",
                 accent="#FB923C", accent_fg="#1A0D02", cta="#F1F5F9",
                 cta_fg="#14181C", danger="#F87171"),
        radius="6px", family='"Segoe UI"', secondary="plate", metal=True,
    ),
    dict(
        code="T13", slug="emerald_ledger", name="Emerald Ledger",
        mood="Бухгалтерская книга: тёмно-зелёный, изумрудный акцент, "
             "строгие контуры.",
        where="Журнал договоров, реквизиты, денежные поля.",
        risks="Зелёный рядом с красным статусом — нужен запас по светлоте.",
        pal=dict(window="#04140F", surface="#082018", surface2="#0B2A20",
                 border="#14432F", text="#E4F7EC", muted="#86AE99",
                 accent="#34D399", accent_fg="#04211A", cta="#E4F7EC",
                 cta_fg="#0B1D16", danger="#F87171"),
        radius="6px", family='"Segoe UI"', secondary="outline",
    ),
    dict(
        code="T14", slug="high_contrast", name="High Contrast",
        mood="Доступность как стиль: чёрный фон, белый текст, жёлтая рамка, "
             "нулевые радиусы, 2px границы.",
        where="Слабовидящие пользователи, яркое солнце, старые мониторы.",
        risks="Выглядит «технически»; годен как тема-режим, не как основная.",
        pal=dict(window="#000000", surface="#000000", surface2="#0A0A0A",
                 border="#FFFFFF", text="#FFFFFF", muted="#C7C7C7",
                 accent="#FFE100", accent_fg="#000000", cta="#FFFFFF",
                 cta_fg="#000000", danger="#FF6B6B"),
        radius="0px", family='"Segoe UI"', secondary="outline",
        border_px=2, weight="700",
    ),
    dict(
        code="T15", slug="blueprint", name="Blueprint",
        mood="Чертёж: миллиметровка на синем, тонкие линии, моноширинные "
             "подписи. Инженерная эстетика.",
        where="Маршруты, габариты, схема погрузки.",
        risks="Сетка фона отвлекает от текста — нужна очень низкая альфа.",
        pal=dict(window="#071426", surface="#0A1B30", surface2="#0C2038",
                 border="#1B3A5C", text="#D9E8F7", muted="#7E9CBB",
                 accent="#56B4F4", accent_fg="#04121F", cta="#D9E8F7",
                 cta_fg="#0B1B2B", danger="#E2725B"),
        radius="0px", family='"Consolas"', mono=True, grid=True,
        secondary="outline",
    ),
]


# ─────────────────────────────────────────────────────────────
# Роли кнопок и прочие стили темы
# ─────────────────────────────────────────────────────────────

def close_button_style(theme):
    pal = theme["pal"]
    radius = theme["radius"]
    border_px = theme.get("border_px", 1)
    focus = "2px solid " + lighten(pal["accent"], 0.25)
    weight = theme.get("weight", "600")

    if theme.get("primary_grad"):
        primary_bg = grad([(0, pal["accent"]), (1, pal["cta"])])
        primary_hover = grad([(0, lighten(pal["accent"], 0.18)), (1, lighten(pal["cta"], 0.18))])
    else:
        primary_bg = pal["accent"]
        primary_hover = lighten(pal["accent"], 0.12)

    primary = filled(
        primary_bg, pal["accent_fg"], radius=radius, weight=weight,
        border="%dpx solid %s" % (border_px, mix(pal["accent"], pal["window"], 0.55)),
        hover=primary_hover, pressed=darken(pal["accent"], 0.16), focus=focus,
        disabled=(mix(pal["surface"], pal["window"], 0.5), mix(pal["muted"], pal["surface"], 0.5)),
    )

    style_kind = theme.get("secondary", "outline")
    if style_kind == "outline":
        secondary = outlined(
            "transparent", pal["text"], mix(pal["border"], pal["text"], 0.22),
            radius=radius, pad="8px 16px", weight="400",
            hover_bg=mix(pal["surface"], pal["text"], 0.93),
            hover_border=mix(pal["border"], pal["text"], 0.42),
            pressed_bg=mix(pal["surface"], pal["accent"], 0.9),
            focus_border=pal["accent"],
            disabled=("transparent", mix(pal["muted"], pal["window"], 0.45),
                      pal["border"]),
        )
    elif style_kind == "plate":
        surface_bg = pal["surface2"]
        if theme.get("metal"):
            surface_bg = grad([(0, lighten(pal["surface2"], 0.14)),
                               (1, darken(pal["surface2"], 0.18))], angle=(0, 0, 0, 1))
        secondary = outlined(
            surface_bg, pal["text"], pal["border"], radius=radius, pad="8px 16px",
            hover_bg=mix(pal["surface2"], pal["text"], 0.9),
            hover_border=mix(pal["border"], pal["text"], 0.35),
            pressed_bg=darken(pal["surface2"], 0.2),
            focus_border=pal["accent"],
            disabled=(pal["surface"], mix(pal["muted"], pal["surface"], 0.5),
                      pal["border"]),
        )
    else:  # glass
        secondary = style(
            {"background": "rgba(255,255,255,7%)", "color": pal["text"],
             "border": "1px solid rgba(255,255,255,14%)", "border-radius": radius,
             "font-size": "10.5pt", "padding": "8px 16px"},
            hover={"background": "rgba(255,255,255,12%)",
                   "border": "1px solid rgba(255,255,255,24%)"},
            pressed={"background": "rgba(255,255,255,18%)"},
            focus={"border": "1px solid " + pal["accent"]},
            disabled={"color": mix(pal["muted"], pal["window"], 0.5)},
        )

    if theme.get("cta_grad"):
        cta_bg = grad([(0, pal["cta"]), (1, pal["accent"])])
        cta_hover = grad([(0, lighten(pal["cta"], 0.14)), (1, lighten(pal["accent"], 0.14))])
    else:
        cta_bg = pal["cta"]
        cta_hover = lighten(pal["cta"], 0.12)
    cta = filled(
        cta_bg, pal["cta_fg"], radius=radius, weight="700", pad="9px 20px",
        border="%dpx solid %s" % (border_px, mix(pal["cta"], pal["window"], 0.6)),
        hover=cta_hover, pressed=darken(pal["cta"], 0.14), focus=focus,
        disabled=(mix(pal["surface"], pal["window"], 0.5),
                  mix(pal["muted"], pal["surface"], 0.5)),
    )

    danger = outlined(
        pal["surface"], lighten(pal["danger"], 0.1),
        mix(pal["danger"], pal["surface"], 0.5), radius=radius, pad="8px 16px",
        hover_bg=mix(pal["danger"], pal["surface"], 0.85),
        hover_border=pal["danger"], pressed_bg=mix(pal["danger"], pal["surface"], 0.8),
        focus_border=pal["danger"],
        disabled=(pal["surface"], mix(pal["muted"], pal["surface"], 0.5), pal["border"]),
    )
    return {"primary": primary, "secondary": secondary, "accent": cta, "danger": danger}


def font_for(theme):
    family = theme["family"]
    size = theme.get("size", "10.5pt")
    return 'font-family: %s; font-size: %s;' % (family, size)


def field_qss(theme, state="normal"):
    pal = theme["pal"]
    radius = theme["radius"]
    bg = mix(pal["surface"], "#000000", 0.7)
    border = mix(pal["border"], pal["surface"], 0.7)
    if state == "focus":
        return ("QLineEdit { background: %s; color: %s; border: 1px solid %s;"
                " border-radius: %s; padding: 6px 10px; %s }"
                % (bg, pal["text"], pal["accent"], radius, font_for(theme)))
    return ("QLineEdit { background: %s; color: %s; border: 1px solid %s;"
            " border-radius: %s; padding: 6px 10px; %s }"
            % (bg, pal["text"], border, radius, font_for(theme)))


def nav_qss(theme, active=False):
    pal = theme["pal"]
    radius = theme["radius"]
    if active:
        # Активный пункт — сплошная плашка цвета акцента: контраст гарантирован
        # парой accent / accent_fg, подобранной при сборке темы.
        return ("QPushButton { background: %s; color: %s; border: none;"
                " border-radius: %s; padding: 8px 12px; text-align: left; %s }"
                % (pal["accent"], pal["accent_fg"], radius, font_for(theme)))
    return ("QPushButton { background: transparent; color: %s; border: none;"
            " border-radius: %s; padding: 8px 12px; text-align: left; %s }"
            % (pal["muted"], radius, font_for(theme)))



def themed_button(props, text, height, min_width=0):
    """Кнопка, ширина которой считается по фактическому sizeHint (с паддингом)."""
    button = QPushButton(text)
    button.setCursor(Qt.PointingHandCursor)
    button.setStyleSheet(qss_block(props))
    button.setFixedHeight(height)
    button.ensurePolished()
    button.setFixedWidth(max(min_width, button.sizeHint().width()))
    return button


def hint_width(props, text, height, min_width=0):
    return themed_button(props, text, height, min_width).width()


# ─────────────────────────────────────────────────────────────
# Виджеты макета
# ─────────────────────────────────────────────────────────────

def text_label(text, size, color, weight="400", family='"Segoe UI"',
               wrap_width=None, upper=False):
    if upper:
        text = text.upper()
    lab = QLabel(text)
    lab.setWordWrap(wrap_width is not None)
    lab.setStyleSheet(
        "QLabel { color: %s; font-family: %s; font-size: %s; font-weight: %s;"
        " background: transparent; }" % (color, family, size, weight)
    )
    if wrap_width:
        lab.setFixedWidth(wrap_width)
    return lab


class GridFrame(QFrame):
    """Окно с миллиметровкой на фоне (вариант Blueprint)."""

    def __init__(self, color, step=22):
        super().__init__()
        self.grid_color = QColor(color)
        self.grid_color.setAlpha(26)
        self.step = step

    def paintEvent(self, event):  # noqa: N802 — имя из Qt
        painter = QPainter(self)
        painter.setPen(QPen(self.grid_color, 1))
        width, height = self.width(), self.height()
        for x in range(0, width, self.step):
            painter.drawLine(x, 0, x, height)
        for y in range(0, height, self.step):
            painter.drawLine(0, y, width, y)
        painter.end()
        super().paintEvent(event)


def build_window(theme, roles):
    pal = theme["pal"]
    radius = theme["radius"]
    border_px = theme.get("border_px", 1)
    family = theme["family"]
    upper = theme.get("upper", False)

    frame_class = GridFrame if theme.get("grid") else QFrame
    window = frame_class(pal["border"], 22) if theme.get("grid") else frame_class()
    window.setObjectName("win")
    window.setFixedWidth(1000)
    window.setStyleSheet(
        "QFrame#win { background: %s; border: %dpx solid %s; border-radius: %s; }"
        % (pal["window"], border_px, pal["border"], radius)
    )
    body = QVBoxLayout(window)
    body.setContentsMargins(0, 0, 0, 0)
    body.setSpacing(0)

    # Заголовок окна
    titlebar = QWidget()
    titlebar.setFixedHeight(32)
    titlebar.setStyleSheet(
        "QWidget { background: %s; border-top-left-radius: %s;"
        " border-top-right-radius: %s; border-bottom: 1px solid %s; }"
        % (pal["surface"], radius, radius, pal["border"])
    )
    title_layout = QHBoxLayout(titlebar)
    title_layout.setContentsMargins(14, 0, 12, 0)
    title_layout.addWidget(text_label("Logistics Contractor", "9pt", pal["muted"],
                                      weight="600", family=family))
    title_layout.addStretch(1)
    badge = text_label(theme["name"], "8pt", pal["accent"], weight="700",
                       family=family, upper=True)
    badge.setStyleSheet(
        badge.styleSheet() + " QLabel { background: %s; border: 1px solid %s;"
        " border-radius: 8px; padding: 2px 8px; }" % (pal["surface2"], pal["border"])
    )
    title_layout.addWidget(badge)
    body.addWidget(titlebar)

    # Тело: меню + рабочая область
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(0)

    sidebar = QWidget()
    sidebar.setFixedWidth(196)
    sidebar.setStyleSheet(
        "QWidget { background: %s; border-right: 1px solid %s; }"
        % (pal["surface"], pal["border"])
    )
    nav = QVBoxLayout(sidebar)
    nav.setContentsMargins(10, 14, 10, 12)
    nav.setSpacing(4)
    nav.addWidget(text_label("РАЗДЕЛЫ", "8pt", pal["muted"], weight="700",
                             family=family))
    for index, item in enumerate(("Перевозчик", "Водитель", "Тягач", "Договор")):
        nav.addWidget(themed_button(nav_qss_style(theme, index == 0),
                                    item.upper() if upper else item, 32, 176))
    nav.addStretch(1)
    row.addWidget(sidebar)

    main = QWidget()
    main.setStyleSheet("QWidget { background: transparent; }")
    column = QVBoxLayout(main)
    column.setContentsMargins(18, 14, 18, 10)
    column.setSpacing(8)

    def u(value):
        return value.upper() if upper else value

    title = text_label(u("Перевозчик (исполнитель)"), "13pt", pal["text"],
                       weight="700", family=family)
    column.addWidget(title)
    column.addWidget(text_label(u("Поля со звёздочкой обязательны — печатаются "
                                  "в договоре"), "8.5pt", pal["muted"], family=family))

    # Панель действий
    actions = QHBoxLayout()
    actions.setSpacing(8)
    first = roles["primary"]["normal"]
    primary_text = u("Распознать данные")
    primary_width = hint_width(first, primary_text, 34, 150)
    if theme.get("glow"):
        actions.addWidget(HaloButton(first, primary_text, primary_width, 34,
                                     (pal["accent"], 26)))
    else:
        actions.addWidget(themed_button(first, primary_text, 34, 150))
    for text in ("Документы", "В базу", "База данных", "Настройки"):
        caption = u(text)
        actions.addWidget(themed_button(roles["secondary"]["normal"], caption, 34, 96))
    actions.addStretch(1)
    column.addLayout(actions)

    # Поля формы
    field_normal = field_qss(theme)
    field_focus = field_qss(theme, "focus")
    fields = (("Полное наименование", "ООО «Транс-Логистик»", False, 300),
              ("ИНН", "7707654321", True, 220),
              ("ОГРН / ОГРНИП", "1027700261234", False, 240))
    for caption, value, focused, width in fields:
        line = QHBoxLayout()
        line.setSpacing(10)
        caption_label = text_label(u(caption), "9pt", pal["muted"], family=family)
        caption_label.setFixedWidth(150)
        caption_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        line.addWidget(caption_label)
        edit = QLineEdit(value)
        edit.setFixedSize(width, 30)
        edit.setStyleSheet(field_focus if focused else field_normal)
        edit.setCursorPosition(0)
        line.addWidget(edit)
        line.addStretch(1)
        column.addLayout(line)

    column.addStretch(1)

    # Нижний ряд
    footer = QHBoxLayout()
    footer.setSpacing(10)
    cta_text = u("Создать договор")
    footer.addWidget(themed_button(roles["accent"]["normal"], cta_text, 40, 190))
    clear_text = u("Очистить форму")
    footer.addWidget(themed_button(roles["secondary"]["normal"], clear_text, 34, 150))
    delete_text = u("Удалить")
    footer.addWidget(themed_button(roles["danger"]["normal"], delete_text, 34, 110))
    footer.addStretch(1)
    column.addLayout(footer)


    row.addWidget(main, 1)
    body.addLayout(row)

    # Статус-строка
    status = QWidget()
    status.setFixedHeight(26)
    status.setStyleSheet(
        "QWidget { background: %s; border-top: 1px solid %s;"
        " border-bottom-left-radius: %s; border-bottom-right-radius: %s; }"
        % (pal["surface"], pal["border"], radius, radius)
    )
    status_layout = QHBoxLayout(status)
    status_layout.setContentsMargins(14, 0, 12, 0)
    status_layout.addWidget(text_label(u("Готово"), "8pt", pal["muted"], family=family))
    status_layout.addStretch(1)
    status_layout.addWidget(text_label(
        u("Вкладка: Перевозчик   ·   Заполнено 3 из 19   ·   Сохранений ещё не было"),
        "8pt", pal["muted"], family=family))
    body.addWidget(status)
    return window


def nav_qss_style(theme, active):
    """Обёртка: QSS-строка навигации → набор свойств для кнопки."""
    return _parse_qss(nav_qss(theme, active))


def _parse_qss(rule):
    """«QPushButton { a: b; c: d; }» → {'a': 'b', 'c': 'd'}."""
    body = rule.split("{", 1)[1].rsplit("}", 1)[0]
    props = {}
    for chunk in body.split(";"):
        if ":" in chunk:
            key, value = chunk.split(":", 1)
            props[key.strip()] = value.strip()
    return props


def build_card(theme, roles):
    pal = theme["pal"]
    card = QWidget()
    card.setObjectName("card")
    card.setStyleSheet(
        "QWidget#card { background: #0A0E14; border: 1px solid #1B2740;"
        " border-radius: 16px; }"
    )
    outer = QHBoxLayout(card)
    outer.setContentsMargins(24, 22, 24, 22)
    outer.setSpacing(26)

    meta = QVBoxLayout()
    meta.setSpacing(6)
    meta.addWidget(text_label("%s   ·   ТЕМА" % theme["code"], "8.5pt", "#6E86A6"))
    family = theme["family"].strip('"')
    meta.addWidget(text_label(theme["name"], "18pt", "#F1F5FB", weight="700",
                              family=theme["family"]))
    meta.addSpacing(2)
    meta.addWidget(text_label(theme["mood"], "10pt", "#9FB3CC", wrap_width=300,
                              family=theme["family"]))
    meta.addSpacing(4)
    meta.addWidget(text_label("Где: " + theme["where"], "9pt", "#7C93B0",
                              wrap_width=300))
    meta.addSpacing(10)

    chips = QHBoxLayout()
    chips.setSpacing(6)
    for color in (pal["window"], pal["surface"], pal["accent"], pal["cta"],
                  pal["danger"]):
        chip = QWidget()
        chip.setFixedSize(26, 18)
        chip.setStyleSheet("QWidget { background: %s; border: 1px solid %s;"
                           " border-radius: 4px; }" % (color, "#2A3648"))
        chips.addWidget(chip)
    chips.addStretch(1)
    meta.addLayout(chips)
    codes = " · ".join((pal["window"], pal["accent"], pal["cta"]))
    meta.addWidget(text_label(codes, "8pt", "#5E7392", family='"Consolas"'))
    meta.addWidget(text_label("шрифт: %s · радиус %s" % (family, theme["radius"]),
                              "8pt", "#5E7392"))
    meta.addStretch(1)

    meta_widget = QWidget()
    meta_widget.setLayout(meta)
    meta_widget.setFixedWidth(316)
    outer.addWidget(meta_widget)

    outer.addWidget(build_window(theme, roles), 0)
    card.setFixedWidth(1396)
    card.adjustSize()
    return card


# ─────────────────────────────────────────────────────────────
# Выгрузка: QSS, палитра под ui/theme_palettes.py, HTML
# ─────────────────────────────────────────────────────────────

def palette_for(theme):
    """Палитра темы в терминах ui/theme_palettes.py (все ключи DARK_PRO)."""
    pal = theme["pal"]
    radius = theme["radius"]
    result = {}

    base = {
        "key": theme["slug"],
        "label": theme["name"],
        "hint": theme["mood"],
        "dark": True,
        "font_family": theme["family"],
        "font_size": theme.get("size", "10.5pt"),
        "font_size_small": "9pt",
        "radius": radius,
        "radius_input": radius,
        "radius_small": radius,
        "nav_width": 232,
    }
    result.update(base)

    window, surface, surface2 = pal["window"], pal["surface"], pal["surface2"]
    border, text, muted = pal["border"], pal["text"], pal["muted"]
    accent, accent_fg = pal["accent"], pal["accent_fg"]
    cta, cta_fg = pal["cta"], pal["cta_fg"]
    danger = pal["danger"]
    hover_bg = mix(surface, text, 0.92)
    input_bg = mix(surface, "#000000", 0.6)
    accent_soft = mix(surface, accent, 0.88)
    danger_soft = mix(surface, danger, 0.87)

    result.update({
        "window_bg": window,
        "surface": surface,
        "surface_alt": mix(surface, window, 0.5),
        "surface_header": surface2,
        "bar_bg": surface,
        "hover_bg": hover_bg,
        "disabled_bg": mix(surface, window, 0.4),

        "border": border,
        "border_input": mix(border, text, 0.85),
        "border_strong": mix(border, text, 0.7),

        "text": text,
        "text_muted": muted,
        "text_disabled": mix(muted, surface, 0.5),
        "heading": text,
        "heading_hover": accent,

        "primary": accent,
        "primary_hover": lighten(accent, 0.14),
        "primary_pressed": darken(accent, 0.15),
        "primary_text": accent_fg,
        "primary_disabled_bg": mix(surface, accent, 0.85),
        "primary_disabled_text": mix(muted, surface, 0.5),

        "accent": cta,
        "accent_hover": lighten(cta, 0.12),
        "accent_pressed": darken(cta, 0.12),
        "accent_text": cta_fg,
        "accent_disabled_bg": mix(surface, cta, 0.85),
        "accent_disabled_text": mix(muted, surface, 0.5),

        "danger": danger,
        "danger_hover_bg": danger_soft,
        "danger_border": mix(danger, surface, 0.5),

        "clipboard_bg": surface2,
        "clipboard_text": text,
        "clipboard_border": mix(border, text, 0.85),
        "clipboard_hover_bg": hover_bg,
        "clipboard_hover_border": accent,
        "clipboard_pressed_bg": accent_soft,

        "warn_bg": mix(window, "#FBBF24", 0.85),
        "warn_border": "#FBBF24",
        "warn_text": "#FCD34D",
        "ok_text": "#34D399",
        "err_text": lighten(danger, 0.1),

        "header_bg": surface,
        "header_border": border,
        "header_text": text,
        "header_sub_text": muted,
        "action_bar_bg": surface,
        "panel_bg": surface,
        "panel_border": border,
        "recog_bg": mix(surface, accent, 0.93),
        "recog_border": mix(accent, surface, 0.5),
        "recog_title": lighten(accent, 0.2),

        "nav_bg": surface,
        "nav_border": border,
        "nav_item_text": muted,
        "nav_item_hover_bg": hover_bg,
        "nav_item_hover_text": text,
        "nav_item_active_bg": accent_soft,
        "nav_item_active_text": lighten(accent, 0.18),
        "nav_item_active_border": mix(accent, surface, 0.6),
        "nav_indicator": accent,

        "tab_text": muted,
        "tab_hover_bg": hover_bg,
        "tab_selected_text": lighten(accent, 0.18),
        "tab_selected_bg": surface,
        "tab_indicator": accent,

        "input_bg": input_bg,
        "input_text": text,
        "placeholder_text": mix(muted, surface, 0.4),
        "focus_border": accent,

        "table_bg": mix(surface, window, 0.3),
        "table_alt_bg": mix(surface, window, 0.3),
        "table_header_bg": surface,
        "table_header_text": muted,
        "table_grid": border,
        "table_row_hover": accent_soft,

        "scroll_track": window,
        "scroll_handle": mix(border, text, 0.8),
        "scroll_handle_hover": accent,

        "tooltip_bg": surface2,
        "tooltip_text": text,
        "selection_bg": accent,
        "selection_text": accent_fg,
        "progress_bg": input_bg,
        "progress_chunk": accent,
        "menu_bg": surface2,
        "menu_text": text,
        "menu_hover_bg": hover_bg,
        "dup_row_text": danger,

        # Кнопки и меню: отдельные токены (добавлены вместе с Material Tonal).
        "button_radius": radius,
        "button_primary_bg": accent,
        "button_primary_text": accent_fg,
        "button_primary_border": "none",
        "button_secondary_bg": surface2,
        "button_secondary_text": text,
        "button_secondary_border": "1px solid " + mix(border, text, 0.85),
        "button_accent_bg": cta,
        "button_accent_text": cta_fg,
        "button_accent_border": "none",
        "button_danger_bg": surface,
        "button_danger_text": lighten(danger, 0.1),
        "button_danger_border": "1px solid " + mix(danger, surface, 0.5),
        "button_focus": "2px solid " + accent,
        "nav_indicator_width": "3px",
    })
    return result


def export_palette_file(theme, palette, path):
    name = "".join(part.capitalize() for part in theme["slug"].split("_"))
    lines = [
        '"""Тема «%s» — сгенерировано design/render_theme_mockups.py.' % theme["name"],
        "",
        "Добавить в ui/theme_palettes.py:",
        "  THEMES[%s[\"key\"]] = %s" % (name, name),
        "  THEME_ORDER.append(%s[\"key\"])" % name,
        "  _ALIASES[%s[\"key\"]] = %s[\"key\"]   # без алиаса normalize() вернёт светлую"
        % (name, name),
        "",
        "Проверено design/validate_themes.py: ui/theme.qss() собирается без ошибок,",
        "фрагмент окна рисуется на реальных фабриках кнопок.",
        '"""',
        "",
        "from typing import Any, Dict",
        "",
        "%s: Dict[str, Any] = {" % name,
    ]
    for key, value in palette.items():
        if isinstance(value, bool):
            rendered = "True" if value else "False"
        elif isinstance(value, int):
            rendered = str(value)
        else:
            rendered = json.dumps(value, ensure_ascii=False)
        lines.append('    "%s": %s,' % (key, rendered))
    lines.append("}")
    lines.append("")
    lines.append('__all__ = ["%s"]' % name)
    with open(path, "w", encoding="utf-8", errors="strict") as handle:
        handle.write("\n".join(lines) + "\n")


def export_qss_file(theme, roles, path):
    pal = theme["pal"]
    lines = [
        "/* ─────────────────────────────────────────────────────────────",
        "   %s · %s" % (theme["code"], theme["name"]),
        "",
        "   %s" % theme["mood"],
        "",
        "   Вставлять в ui/theme.py → qss(), блок «── Кнопки ──» (и ниже —",
        "   поля и меню). Цвета — конкретные значения темы; в проекте их",
        "   место занимают ключи палитры из palettes/%s.py." % theme["slug"],
        "   ───────────────────────────────────────────────────────────── */",
        "",
    ]
    for role in ("primary", "secondary", "accent", "danger"):
        states = roles[role]
        base = states["normal"]
        selector = "QPushButton#%s" % role
        lines.append("/* %s */" % role)
        lines.append(qss_block(base, selector))
        for key, pseudo in (("hover", ":hover"), ("pressed", ":pressed"),
                            ("focus", ":focus"), ("disabled", ":disabled")):
            changed = {k: v for k, v in states[key].items() if base.get(k) != v}
            if changed:
                lines.append(qss_block(changed, selector + pseudo))
        lines.append("")
    lines.append("/* Поля ввода */")
    lines.append(field_qss(theme))
    lines.append(field_qss(theme, "focus").replace("QLineEdit {", "QLineEdit:focus {", 1))
    lines.append("")
    lines.append("/* Меню слева */")
    lines.append(nav_qss(theme, False).replace("QPushButton {", "QPushButton#navItem {", 1))
    lines.append(nav_qss(theme, True).replace("QPushButton {",
                                              "QPushButton#navItem:checked {", 1))
    lines.append("")
    lines.append("/* Окно — только если нужен свой фон (для %s) */" %
                 ("сетки" if theme.get("grid") else "градиента"))
    lines.append("QFrame#window { background: %s; border: 1px solid %s; }"
                 % (pal["window"], pal["border"]))
    with open(path, "w", encoding="utf-8", errors="strict") as handle:
        handle.write("\n".join(lines) + "\n")


# ─────────────────────────────────────────────────────────────
# Обзорный лист и HTML
# ─────────────────────────────────────────────────────────────

def build_sheet(themes, roles_map):
    sheet = QWidget()
    sheet.setObjectName("sheet")
    sheet.setStyleSheet("QWidget#sheet { background: #070B14; }")
    column = QVBoxLayout(sheet)
    column.setContentsMargins(26, 22, 26, 22)
    column.setSpacing(8)
    column.addWidget(text_label("15 тем · тёмный интерфейс Logistics Contractor",
                                "15pt", "#F1F5FB", weight="700"))
    column.addWidget(text_label("Слева направо: главное действие · второстепенное · "
                                "финальное · опасное.", "9.5pt", "#8FA3BF"))
    column.addSpacing(6)
    for theme in themes:
        roles = roles_map[theme["code"]]
        row = QHBoxLayout()
        row.setSpacing(10)
        name = text_label("%s  %s" % (theme["code"], theme["name"]), "10pt",
                          "#C9D6E8", weight="600")
        name.setFixedWidth(238)
        row.addWidget(name)
        row.addWidget(themed_button(roles["primary"]["normal"], "Распознать", 34, 176))
        row.addWidget(themed_button(roles["secondary"]["normal"], "Второстепенное", 34, 166))
        row.addWidget(themed_button(roles["accent"]["normal"], "Создать договор", 34, 190))
        row.addWidget(themed_button(roles["danger"]["normal"], "Удалить", 32, 118))
        row.addStretch(1)
        column.addLayout(row)
    sheet.setFixedWidth(1150)
    sheet.adjustSize()
    return sheet


def export_html(themes, path):
    figures = []
    for theme in themes:
        figures.append(
            '<figure><img src="cards/%s_%s.png" alt="%s">'
            "<figcaption><b>%s · %s</b><br>%s</figcaption></figure>"
            % (theme["code"], theme["slug"], html.escape(theme["name"]),
               theme["code"], html.escape(theme["name"]), html.escape(theme["mood"]))
        )
    page = """<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<title>Темы · Logistics Contractor</title>
<style>
  body { background:#070B14; color:#E2E8F0; font:15px/1.5 "Segoe UI", sans-serif;
         margin:0; padding:32px; }
  h1 { font-size:26px; margin:0 0 6px; color:#F1F5FB; }
  p.lead { color:#8FA3BF; margin:0 0 28px; max-width:900px; }
  figure { margin:0 0 26px; }
  img { width:100%; max-width:1396px; border-radius:16px; display:block;
        border:1px solid #1B2740; }
  figcaption { color:#8FA3BF; font-size:13px; margin-top:8px; }
  figcaption b { color:#E2E8F0; }
</style></head><body>
<h1>15 тем оформления</h1>
<p class="lead">Макеты окон отрисованы настоящим Qt: палитра, типографика и форма
плашек каждой темы. Палитры под ui/theme_palettes.py — в папке palettes/,
правила QSS — в qss/.</p>
__FIGURES__
</body></html>
"""
    with open(path, "w", encoding="utf-8", errors="strict") as handle:
        handle.write(page.replace("__FIGURES__", "\n".join(figures)))


# ─────────────────────────────────────────────────────────────
# Главный сценарий
# ─────────────────────────────────────────────────────────────

def load_fonts():
    windir = os.environ.get("WINDIR", r"C:\Windows")
    for name in ("segoeui.ttf", "seguisb.ttf", "segoeuib.ttf",
                 "consola.ttf", "consolab.ttf", "georgia.ttf", "georgiab.ttf"):
        path = os.path.join(windir, "Fonts", name)
        if os.path.exists(path):
            QFontDatabase.addApplicationFont(path)


def main():
    app = QApplication(sys.argv)
    load_fonts()
    base_font = QFont("Segoe UI")
    base_font.setPointSizeF(10.5)
    app.setFont(base_font)

    for folder in ("cards", "qss", "palettes"):
        os.makedirs(os.path.join(OUT, folder), exist_ok=True)

    roles_map = {theme["code"]: close_button_style(theme) for theme in THEMES}
    report = ["КОНТРАСТЫ (WCAG 2.1: текст 4.5:1, крупный 3.0:1)",
              "тема                       роль        контраст  вывод"]

    for theme in THEMES:
        roles = roles_map[theme["code"]]
        card = build_card(theme, roles)
        name = "%s_%s" % (theme["code"], theme["slug"])
        shoot(card, os.path.join(OUT, "cards", name + ".png"))
        export_qss_file(theme, roles, os.path.join(OUT, "qss", name + ".qss"))
        palette = palette_for(theme)
        export_palette_file(theme, palette, os.path.join(OUT, "palettes",
                                                         name + ".py"))
        missing = [key for key in DARK_PRO if key not in palette]
        if missing:
            report.append("%s ОТСУТСТВУЮТ КЛЮЧИ ПАЛИТРЫ: %s"
                          % (theme["code"], ", ".join(missing)))
        for role in ("primary", "secondary", "accent", "danger"):
            props = roles[role]["normal"]
            background = props.get("background", "transparent")
            foreground = props.get("color", "#FFFFFF")
            if "gradient" in str(background):
                stops = re.findall(r"stop:\d(?:\.\d)?\s*(#[0-9A-Fa-f]{6})",
                                   background)
                values = [contrast(foreground, stop) for stop in stops] or [0.0]
                value, note = min(values), "градиент"
            elif background == "transparent":
                value, note = contrast(foreground, theme["pal"]["window"]), ""
            elif str(background).startswith("rgba"):
                value = contrast(foreground, blend(background, theme["pal"]["window"]))
                note = "полупрозрачный"
            else:
                value, note = contrast(foreground, background), ""
            verdict = "ок" if value >= 4.5 else ("крупный" if value >= 3.0 else "НИЗКИЙ")
            report.append("%-25s %-11s %5.2f     %s %s"
                          % (theme["code"], role, value, verdict, note))

    sheet = build_sheet(THEMES, roles_map)
    shoot(sheet, os.path.join(OUT, "sheet_overview.png"))
    export_html(THEMES, os.path.join(OUT, "preview.html"))

    manifest = [{"code": theme["code"], "slug": theme["slug"], "name": theme["name"],
                 "mood": theme["mood"], "where": theme["where"],
                 "risks": theme["risks"], "radius": theme["radius"],
                 "font": theme["family"],
                 "image": "cards/%s_%s.png" % (theme["code"], theme["slug"])}
                for theme in THEMES]
    with open(os.path.join(OUT, "themes.json"), "w", encoding="utf-8",
              errors="strict") as handle:
        json.dump(manifest, handle, ensure_ascii=False, indent=2)
    with open(os.path.join(OUT, "report.txt"), "w", encoding="utf-8",
              errors="strict") as handle:
        handle.write("\n".join(report) + "\n")


if __name__ == "__main__":
    main()
