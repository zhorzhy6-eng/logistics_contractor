#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Стилистика интерфейса: 14 направлений от строгой до футуристичной.

Третий слой макетов после вариантов кнопок (design/) и тем (design/themes/):
здесь меняется не цвет, а форма — углы, рамки, толщина линий, блеск,
прописные, разрядка, срезы, свечение, орнамент.

Почему своя отрисовка
---------------------
QSS умеет не всё: нет `box-shadow`, `letter-spacing`, `text-transform`,
срезанных углов, двойных рамок, блика и глитча. Стиль — как раз это, поэтому
кнопки рисуются `QPainter`-ом в `StyleButton`. Палитра и типографика при этом
описываются так же, как в остальных генераторах, а QSS-выгрузка показывает,
что из стиля можно выразить штатными правилами, а что требует кода.

Выгрузка на каждый стиль
------------------------
  * ``cards/SXX_slug.png``   — фрагмент окна, все роли и три состояния;
  * ``qss/SXX_slug.qss``     — QSS-приближение + пометка, что рисуется кодом;
  * ``report.txt``           — контрасты текста кнопки к её фону.

Запуск:  python design/render_style_mockups.py
"""

import html
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "styles")
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.fonts.warning=false")

from PyQt5.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PyQt5.QtGui import (  # noqa: E402
    QColor,
    QFont,
    QFontDatabase,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PyQt5.QtWidgets import (  # noqa: E402
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from render_button_mockups import contrast, shoot, tinted_icon  # noqa: E402

# ─────────────────────────────────────────────────────────────
# Цвет
# ─────────────────────────────────────────────────────────────

def _rgb(value):
    value = value.strip().lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def _hex(rgb):
    return "#%02X%02X%02X" % tuple(max(0, min(255, int(round(c)))) for c in rgb)


def mix(first, second, share):
    a, b = _rgb(first), _rgb(second)
    return _hex([a[i] * share + b[i] * (1 - share) for i in range(3)])


def lighten(color, share):
    return mix("#FFFFFF", color, share)


def darken(color, share):
    return mix("#000000", color, share)


def qcol(color, value=1.0):
    """QColor с альфой: строка rgba() для QPainter не годится."""
    result = QColor(color)
    result.setAlphaF(max(0.0, min(1.0, value)))
    return result


def alpha(color, value):
    """Строка rgba() — только для QSS."""
    r, g, b = _rgb(color)
    return "rgba(%d, %d, %d, %d)" % (r, g, b, int(value * 255))


# ─────────────────────────────────────────────────────────────
# Стили: строгие сверху, футуристичные снизу
# ─────────────────────────────────────────────────────────────

STYLES = [
    dict(
        code="S01", slug="swiss_grid", name="Swiss Grid", strict=1,
        mood="Международный типографический стиль: сетка, волосяные линии, "
             "один сигнальный красный, ноль декора.",
        where="Всё приложение, если нужен вид «серьёзного документа».",
        risks="Пустота читается как незаконченность; ошибка в отступах сразу видна.",
        kind="flat",
        pal=dict(window="#0B0B0C", surface="#101012", surface2="#16161A",
                 border="#2E2E33", text="#F5F5F5", muted="#9A9A9A",
                 accent="#D22F2F", accent_fg="#FFFFFF", cta="#F5F5F5",
                 cta_fg="#0B0B0C", danger="#F25555"),
        radius=0, family='"Segoe UI"', size=10, weight="600",
        upper=True, tracking=0.6, height=32, border_px=1,
        invert_hover=True, secondary_fill="transparent",
    ),
    dict(
        code="S02", slug="corporate_formal", name="Corporate Formal", strict=2,
        mood="Корпоративный формализм: сдержанный графит, тонкая рамка, "
             "строчные подписи, средняя плотность.",
        where="Государственные и корпоративные заказчики.",
        risks="Ничем не запоминается; держится на аккуратности линий.",
        kind="flat",
        pal=dict(window="#14171C", surface="#1A1E24", surface2="#20252C",
                 border="#31373F", text="#E7EBF0", muted="#9AA4B0",
                 accent="#2563EB", accent_fg="#FFFFFF", cta="#E7EBF0",
                 cta_fg="#14171C", danger="#F05252"),
        radius=2, family='"Segoe UI"', size=10.5, weight="600",
        upper=False, tracking=0, height=32, border_px=1,
        invert_hover=False, secondary_fill="surface2",
    ),
    dict(
        code="S03", slug="technical_drawing", name="Technical Drawing", strict=3,
        mood="Чертёж: миллиметровка, волосяные контуры, уголки-засечки, "
             "моноширинные подписи.",
        where="Маршруты, габариты, схема погрузки.",
        risks="Фон-сетка отвлекает: держать альфу ниже 12 %.",
        kind="tech",
        pal=dict(window="#071426", surface="#0A1B30", surface2="#0C2038",
                 border="#2B527C", text="#D9E8F7", muted="#7E9CBB",
                 accent="#56B4F4", accent_fg="#04121F", cta="#D9E8F7",
                 cta_fg="#0B1B2B", danger="#E2725B"),
        radius=0, family='"Consolas"', size=9.5, weight="700",
        upper=True, tracking=0.8, height=32, border_px=1,
        invert_hover=False, secondary_fill="transparent",
    ),
    dict(
        code="S04", slug="aerospace_panel", name="Aerospace Panel", strict=4,
        mood="Приборная панель: срезанные углы, янтарные индикаторы, "
             "рифлёные плашки, моно-подписи.",
        where="ТС, диагностика, телеметрия.",
        risks="Кажется «пультом», а не формой; роли надо подписывать словами.",
        kind="aero",
        pal=dict(window="#0E1216", surface="#141A20", surface2="#1A222A",
                 border="#2A3742", text="#DDE6EE", muted="#8EA3B5",
                 accent="#F5B301", accent_fg="#1A1300", cta="#F5B301",
                 cta_fg="#1A1300", danger="#E0664F"),
        radius=0, family='"Consolas"', size=9.5, weight="700",
        upper=True, tracking=0.7, height=34, border_px=1,
        invert_hover=False, secondary_fill="surface2",
    ),
    dict(
        code="S05", slug="metro_tiles", name="Metro Tiles", strict=5,
        mood="Плиточный интерфейс: плоские блоки без рамок и скруглений, "
             "прописные подписи, крупные зоны нажатия.",
        where="Верхняя панель действий, разделы, сенсорные экраны.",
        risks="Прописные кириллические подписи длиннее; плитки любят место.",
        kind="metro",
        pal=dict(window="#0B0F14", surface="#10151B", surface2="#161C23",
                 border="#1E252D", text="#FFFFFF", muted="#A0A8B2",
                 accent="#0078D4", accent_fg="#FFFFFF", cta="#FFFFFF",
                 cta_fg="#0B0F14", danger="#E8555A"),
        radius=0, family='"Segoe UI"', size=10, weight="400",
        upper=True, tracking=0.8, height=38, border_px=0,
        invert_hover=True, secondary_fill="surface2",
    ),
    dict(
        code="S06", slug="brutalist", name="Brutalist", strict=6,
        mood="Брутализм: жёсткие плашки, толстые рамки, офсетная тень, "
             "сигнальный жёлтый, ничего мягкого.",
        where="Внутренние инструменты, где важна скорость узнавания.",
        risks="Быстро утомляет; на светлой теме требует другой палитры.",
        kind="brutal",
        pal=dict(window="#0A0A0A", surface="#111111", surface2="#1A1A1A",
                 border="#FFFFFF", text="#FFFFFF", muted="#BDBDBD",
                 accent="#FFE600", accent_fg="#000000", cta="#FFFFFF",
                 cta_fg="#000000", danger="#FF3B30"),
        radius=0, family='"Segoe UI"', size=10.5, weight="700",
        upper=True, tracking=1.0, height=36, border_px=2,
        invert_hover=False, secondary_fill="transparent",
    ),
    dict(
        code="S07", slug="material_tonal", name="Material Tonal", strict=7,
        mood="Материальный дизайн: большие скругления, тональные заливки, "
             "минимум контуров, спокойная иерархия.",
        where="Форма заполнения, экраны с большим числом действий.",
        risks="Низкий контраст вторичных кнопок; главное действие надо "
              "держать единственной заливкой.",
        kind="material",
        pal=dict(window="#101418", surface="#151A20", surface2="#1B222A",
                 border="#28323C", text="#E8EDF2", muted="#98A5B3",
                 accent="#A8C7FA", accent_fg="#04121F", cta="#A8C7FA",
                 cta_fg="#04121F", danger="#F2B8B5"),
        radius=18, family='"Segoe UI"', size=10.5, weight="600",
        upper=False, tracking=0, height=36, border_px=0,
        invert_hover=False, secondary_fill="tonal", primary_tonal=True,
    ),
    dict(
        code="S08", slug="neumorphic_soft", name="Neumorphic Soft", strict=8,
        mood="Неоморфизм: кнопка выдавлена из поверхности, света и тени "
             "вместо рамок, мягкие 14px.",
        where="Настройки, спокойные экраны, ночной режим.",
        risks="Привязан к цвету панели; на смене темы ломается.",
        kind="neumorph",
        pal=dict(window="#1A1D21", surface="#202428", surface2="#252A2F",
                 border="#2E343A", text="#E6E9EC", muted="#8E979F",
                 accent="#6EE7B7", accent_fg="#0B1F1A", cta="#E6E9EC",
                 cta_fg="#14181B", danger="#F08787"),
        radius=14, family='"Segoe UI"', size=10.5, weight="600",
        upper=False, tracking=0, height=36, border_px=0,
        invert_hover=False, secondary_fill="neumorph", primary_plate=True,
    ),
    dict(
        code="S09", slug="art_deco", name="Art Deco", strict=9,
        mood="Геометрия 1920-х: двойная золотая рамка, засечный шрифт, "
             "прописные, симметрия.",
        where="Договоры, архив, «официальный» экран.",
        risks="Декоративно: не для таблиц и длинных форм.",
        kind="deco",
        pal=dict(window="#0C0A08", surface="#14100B", surface2="#1A150E",
                 border="#C9A227", text="#E8DCC8", muted="#A89179",
                 accent="#C9A227", accent_fg="#14100B", cta="#E8DCC8",
                 cta_fg="#1C1509", danger="#CD7C5C"),
        radius=0, family='"Georgia"', size=10, weight="700",
        upper=True, tracking=2.2, height=36, border_px=1,
        invert_hover=False, secondary_fill="transparent",
    ),
    dict(
        code="S10", slug="glass_frosted", name="Glass Frosted", strict=10,
        mood="Стекло: полупрозрачные слои, светлая волосяная рамка, "
             "цветные пятна под панелью, крупные скругления.",
        where="Плавающие панели ассистента, оверлеи.",
        risks="На плоском фоне эффект теряется; полупрозрачность любит артефакты.",
        kind="glass",
        pal=dict(window="#0A1024", surface="#111A34", surface2="#16203F",
                 border="#3B4A78", text="#F8FAFC", muted="#A9B4D0",
                 accent="#5154DE", accent_fg="#FFFFFF", cta="#F8FAFC",
                 cta_fg="#0F1530", danger="#FDA4AF"),
        radius=14, family='"Segoe UI"', size=10.5, weight="600",
        upper=False, tracking=0, height=36, border_px=1,
        invert_hover=False, secondary_fill="glass",
    ),
    dict(
        code="S11", slug="liquid_organic", name="Liquid Organic", strict=11,
        mood="Органика: разные радиусы у каждого угла, плавные градиенты, "
             "никаких прямых углов.",
        where="Дружелюбные экраны, онбординг, помощник.",
        risks="Плохо стыкуется с таблицами и сетками; «мягко» не значит «понятно».",
        kind="liquid",
        pal=dict(window="#07110F", surface="#0B1A17", surface2="#102420",
                 border="#1B4038", text="#E9FFF8", muted="#8FBDB2",
                 accent="#34D399", accent_fg="#062018", cta="#A7F3D0",
                 cta_fg="#062018", danger="#FCA5A5"),
        radius=22, family='"Segoe UI"', size=10.5, weight="600",
        upper=False, tracking=0, height=38, border_px=1,
        invert_hover=False, secondary_fill="glassy",
    ),
    dict(
        code="S12", slug="y2k_gloss", name="Y2K Gloss", strict=12,
        mood="Ретро-футуризм 2000-х: капсулы, глянцевый блик, фиолет и циан, "
             "толстые белые подписи.",
        where="Демо, обучающие материалы, промо-режим.",
        risks="Игрушечно; для ежедневной работы — нет.",
        kind="gloss",
        pal=dict(window="#0B0D1A", surface="#12152A", surface2="#191D3A",
                 border="#3A4178", text="#FFFFFF", muted="#A9B0E0",
                 accent="#7C4DFF", accent_fg="#FFFFFF", cta="#00D4FF",
                 cta_fg="#001B22", danger="#FF5DA2"),
        radius=17, family='"Segoe UI"', size=10.5, weight="700",
        upper=False, tracking=0.2, height=34, border_px=1,
        invert_hover=False, secondary_fill="surface2",
    ),
    dict(
        code="S13", slug="cyberpunk_neon", name="Cyberpunk Neon", strict=13,
        mood="Киберпанк: двойной контур со сдвигом, магента и циан, "
             "моно-прописные, глитч.",
        where="Ночной режим, ассистент, демо.",
        risks="Глитч и свечение требуют своей отрисовки; чтение длинных подписей хуже.",
        kind="cyber",
        pal=dict(window="#0A0410", surface="#140722", surface2="#1B0B2E",
                 border="#3B1460", text="#FFE9FF", muted="#B388D6",
                 accent="#FF2E97", accent_fg="#14000A", cta="#00E5FF",
                 cta_fg="#001318", danger="#FF3D3D"),
        radius=2, family='"Consolas"', size=9.5, weight="700",
        upper=True, tracking=1.0, height=34, border_px=1,
        invert_hover=False, secondary_fill="transparent",
    ),
    dict(
        code="S14", slug="sci_fi_hud", name="Sci-Fi HUD", strict=14,
        mood="Футуристичный HUD: срезы на всех углах, тонкие циановые линии, "
             "внутренний контур, сканлайны, свечение.",
        where="Диагностика, карта маршрута, экран ассистента.",
        risks="Максимум декора на единицу площади; для формы заполнения — нет.",
        kind="hud",
        pal=dict(window="#04070C", surface="#070C14", surface2="#0A1119",
                 border="#1B3346", text="#D6F3FF", muted="#6E93A8",
                 accent="#22D3EE", accent_fg="#02131A", cta="#7DF9FF",
                 cta_fg="#001318", danger="#FF4D6D"),
        radius=0, family='"Consolas"', size=9.5, weight="700",
        upper=True, tracking=0.9, height=34, border_px=1,
        invert_hover=False, secondary_fill="transparent",
    ),
]

#: Что из стиля выражается штатным QSS, а что требует кода.
QSS_NOTES = {
    "flat": "Всё выражается QSS: заливка, рамка, радиус, цвета состояний.",
    "metro": "Всё выражается QSS. Прописные подписи — в коде (text-transform нет).",
    "material": "Всё выражается QSS: тональная заливка = background с альфой.",
    "neumorph": "Приближение QSS: градиент + разные цвета граней (border-top/bottom).",
    "glass": "Приближение QSS: rgba-заливка и волосяная рамка. Размытие — эффект Qt.",
    "liquid": "Разные радиусы углов QSS не умеет — нужна отрисовка QPainterPath.",
    "tech": "Рамка и цвета — QSS; уголки-засечки и сетка фона — отрисовка.",
    "aero": "Срезанные углы (срезы) — отрисовка; цвета и подписи — QSS.",
    "brutal": "Офсетная «тень» — отрисовка (box-shadow в QSS нет).",
    "deco": "Двойная рамка — отрисовка; шрифт и цвета — QSS.",
    "gloss": "Блик — отрисовка; градиент и капсула — QSS.",
    "cyber": "Двойной контур со сдвигом — отрисовка; свечение — эффект.",
    "hud": "Срезы, внутренний контур и свечение — отрисовка.",
}


# ─────────────────────────────────────────────────────────────
# Состояния и цвета ролей
# ─────────────────────────────────────────────────────────────

STATES = ("normal", "hover", "pressed", "disabled")


def role_colors(style, role, state):
    """Цвета одной роли в одном состоянии."""
    pal = style["pal"]
    accent = pal["accent"]

    if role == "primary":
        fill, text = accent, pal["accent_fg"]
    elif role == "cta":
        fill, text = pal["cta"], pal["cta_fg"]
    elif role == "secondary":
        fill, text = {
            "transparent": pal["surface"],
            "surface2": pal["surface2"],
            "tonal": mix(pal["surface"], accent, 0.85),
            "glass": mix(pal["surface2"], pal["text"], 0.94),
            "neumorph": pal["surface"],
            "glassy": pal["surface2"],
        }[style["secondary_fill"]], (
            accent if style["secondary_fill"] == "tonal" else pal["text"])
    else:  # danger
        fill, text = pal["surface"], pal["danger"]

    # Стили, где главное действие — не заливка акцента:
    #   primary_tonal — тональная плашка (Material 3),
    #   primary_plate — «выдавленная» плашка цвета поверхности (неоморфизм).
    if role == "primary" and style.get("primary_tonal"):
        fill, text = mix(pal["surface"], accent, 0.8), lighten(accent, 0.05)
    elif role == "primary" and style.get("primary_plate"):
        fill, text = pal["surface"], accent

    border = None
    if role == "secondary":
        border = pal["border"] if style["secondary_fill"] != "transparent" else pal["border"]
    elif role == "primary":
        border = mix(accent, pal["window"], 0.55)
    elif role == "cta":
        border = mix(pal["cta"], pal["window"], 0.6)
    elif role == "danger":
        border = mix(pal["danger"], pal["surface"], 0.55)

    if state == "hover":
        if style["invert_hover"] and role == "primary":
            fill, text = pal["text"], pal["window"]
        elif style["invert_hover"] and role == "cta":
            fill, text = pal["accent"], pal["accent_fg"]
        elif style["invert_hover"] and role == "secondary":
            fill, text = pal["text"], pal["window"]
        elif role == "secondary":
            fill = mix(pal["surface2"], "#FFFFFF", 0.92)
            border = mix(pal["border"], pal["text"], 0.35)
        elif role == "danger":
            fill = mix(pal["surface"], pal["danger"], 0.85)
            text = lighten(pal["danger"], 0.12)
            border = pal["danger"]
        else:
            fill = lighten(fill, 0.07)
    elif state == "pressed":
        if role == "secondary":
            fill = mix(pal["surface2"], pal["text"], 0.92)
        elif role == "danger":
            fill = mix(pal["surface"], pal["danger"], 0.72)
            text = lighten(pal["danger"], 0.32)
        else:
            fill = darken(fill, 0.16)
    elif state == "disabled":
        fill = mix(pal["surface"], pal["window"], 0.45)
        text = mix(pal["muted"], pal["window"], 0.45)
        border = pal["border"]

    shadow = pal["cta"] if role == "primary" else pal["accent"]
    return {"fill": fill, "text": text, "border": border, "shadow": shadow}


# ─────────────────────────────────────────────────────────────
# Кнопка со своей отрисовкой
# ─────────────────────────────────────────────────────────────

def draw_flat(painter, style, rect, colors, state):
    radius = style["radius"]
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(colors["fill"]))
    painter.drawRoundedRect(rect, radius, radius)
    if style["border_px"] and colors["border"]:
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(colors["border"]), style["border_px"]))
        inset = style["border_px"] / 2.0
        painter.drawRoundedRect(rect.adjusted(inset, inset, -inset, -inset),
                                radius, radius)


def draw_metro(painter, style, rect, colors, state):
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(colors["fill"]))
    painter.drawRect(rect)
    if state == "hover":
        painter.setBrush(qcol("#FFFFFF", 0.06))
        painter.drawRect(rect)


def draw_neumorph(painter, style, rect, colors, state):
    gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    gradient.setColorAt(0, QColor(lighten(colors["fill"], 0.14)))
    gradient.setColorAt(1, QColor(darken(colors["fill"], 0.16)))
    painter.setPen(Qt.NoPen)
    painter.setBrush(gradient)
    painter.drawRoundedRect(rect, style["radius"], style["radius"])
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(qcol("#FFFFFF", 0.16), 1))
    painter.drawLine(QPointF(rect.left() + style["radius"] / 2, rect.top() + 0.5),
                     QPointF(rect.right() - style["radius"] / 2, rect.top() + 0.5))
    painter.setPen(QPen(qcol("#000000", 0.55), 1))
    painter.drawLine(QPointF(rect.left() + style["radius"] / 2, rect.bottom() - 0.5),
                     QPointF(rect.right() - style["radius"] / 2, rect.bottom() - 0.5))


def rounded_path(rect, tl, tr, br, bl):
    """Прямоугольник со своими радиусами у каждого угла (Qt так не умеет)."""
    path = QPainterPath()
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    path.moveTo(x + tl, y)
    path.lineTo(x + w - tr, y)
    path.arcTo(x + w - 2 * tr, y, 2 * tr, 2 * tr, 90, -90)
    path.lineTo(x + w, y + h - br)
    path.arcTo(x + w - 2 * br, y + h - 2 * br, 2 * br, 2 * br, 0, -90)
    path.lineTo(x + bl, y + h)
    path.arcTo(x, y + h - 2 * bl, 2 * bl, 2 * bl, 270, -90)
    path.lineTo(x, y + tl)
    path.arcTo(x, y, 2 * tl, 2 * tl, 180, -90)
    path.closeSubpath()
    return path


def draw_liquid(painter, style, rect, colors, state):
    limit = rect.height() / 2.0
    big = min(limit, style["radius"])
    small = max(6.0, big * 0.55)
    path = rounded_path(rect, big, small, big, small)
    gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
    gradient.setColorAt(0, QColor(lighten(colors["fill"], 0.16)))
    gradient.setColorAt(1, QColor(darken(colors["fill"], 0.12)))
    painter.setPen(Qt.NoPen)
    painter.setBrush(gradient)
    painter.drawPath(path)
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(qcol("#FFFFFF", 0.22), 1))
    painter.drawPath(path)


def chamfer_path(rect, cut, corners=("tr", "bl")):
    path = QPainterPath()
    left, top, right, bottom = rect.left(), rect.top(), rect.right(), rect.bottom()
    path.moveTo(left, top)
    path.lineTo(right - (cut if "tr" in corners else 0), top)
    if "tr" in corners:
        path.lineTo(right, top + cut)
    path.lineTo(right, bottom - (cut if "br" in corners else 0))
    if "br" in corners:
        path.lineTo(right - cut, bottom)
    path.lineTo(left + (cut if "bl" in corners else 0), bottom)
    if "bl" in corners:
        path.lineTo(left, bottom - cut)
    path.lineTo(left, top + (cut if "tl" in corners else 0))
    if "tl" in corners:
        path.lineTo(left + cut, top)
    return path


def draw_tech(painter, style, rect, colors, state):
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(colors["fill"]))
    painter.drawRect(rect)
    pen = QPen(QColor(colors["border"]), 1)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    painter.drawRect(rect.adjusted(0.5, 0.5, -0.5, -0.5))
    # уголки-засечки как на чертеже
    tick = 5
    painter.setPen(QPen(QColor(style["pal"]["accent"]), 1))
    for x, y, dx, dy in ((rect.left(), rect.top(), 1, 1),
                         (rect.right(), rect.top(), -1, 1),
                         (rect.left(), rect.bottom(), 1, -1),
                         (rect.right(), rect.bottom(), -1, -1)):
        painter.drawLine(QPointF(x + dx * 2, y + dy * 2),
                         QPointF(x + dx * (tick + 2), y + dy * 2))
        painter.drawLine(QPointF(x + dx * 2, y + dy * 2),
                         QPointF(x + dx * 2, y + dy * (tick + 2)))


def draw_aero(painter, style, rect, colors, state):
    path = chamfer_path(rect, 8, ("tr", "bl"))
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(colors["fill"]))
    painter.drawPath(path)
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(QColor(colors["border"]), 1))
    painter.drawPath(path)
    # рифление вторичной кнопки
    if colors["fill"] == style["pal"]["surface2"]:
        painter.setPen(QPen(qcol(style["pal"]["text"], 0.06), 1))
        for offset in range(6, int(rect.width()) - 6, 6):
            painter.drawLine(QPointF(rect.left() + offset, rect.top() + 4),
                             QPointF(rect.left() + offset, rect.bottom() - 4))


def draw_brutal(painter, style, rect, colors, state):
    shadow = QRectF(rect).adjusted(5, 5, 5, 5)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(colors["shadow"]))
    painter.drawRect(shadow)
    painter.setBrush(QColor(colors["fill"]))
    painter.drawRect(rect)
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(QColor(colors["border"]), style["border_px"]))
    painter.drawRect(rect.adjusted(1, 1, -1, -1))


def draw_deco(painter, style, rect, colors, state):
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(colors["fill"]))
    painter.drawRect(rect)
    gold = QColor(colors["border"] or style["pal"]["border"])
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(gold, 1))
    painter.drawRect(rect.adjusted(0.5, 0.5, -0.5, -0.5))
    painter.setPen(QPen(qcol(gold.name(), 0.55), 1))
    painter.drawRect(rect.adjusted(4.5, 4.5, -4.5, -4.5))
    # ромб-маркер в верхней части плашки
    cx = rect.center().x()
    top = rect.top() + 7
    diamond = QPainterPath()
    diamond.moveTo(cx, top - 3)
    diamond.lineTo(cx + 3, top)
    diamond.lineTo(cx, top + 3)
    diamond.lineTo(cx - 3, top)
    diamond.closeSubpath()
    painter.setPen(Qt.NoPen)
    painter.setBrush(gold)
    painter.drawPath(diamond)


def draw_glass(painter, style, rect, colors, state):
    painter.setPen(Qt.NoPen)
    painter.setBrush(qcol(colors["fill"], 0.62))
    painter.drawRoundedRect(rect, style["radius"], style["radius"])
    gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    gradient.setColorAt(0, qcol("#FFFFFF", 0.16))
    gradient.setColorAt(0.5, qcol("#FFFFFF", 0.02))
    gradient.setColorAt(1, qcol("#FFFFFF", 0.0))
    painter.setBrush(gradient)
    painter.drawRoundedRect(rect, style["radius"], style["radius"])
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(qcol("#FFFFFF", 0.28), 1))
    painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5),
                            style["radius"], style["radius"])


def draw_gloss(painter, style, rect, colors, state):
    radius = style["radius"]
    gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    gradient.setColorAt(0, QColor(lighten(colors["fill"], 0.24)))
    gradient.setColorAt(0.48, QColor(colors["fill"]))
    gradient.setColorAt(1, QColor(darken(colors["fill"], 0.18)))
    painter.setPen(Qt.NoPen)
    painter.setBrush(gradient)
    painter.drawRoundedRect(rect, radius, radius)
    gloss = QRectF(rect.left() + 3, rect.top() + 2, rect.width() - 6, rect.height() * 0.42)
    shine = QLinearGradient(gloss.topLeft(), gloss.bottomLeft())
    shine.setColorAt(0, qcol("#FFFFFF", 0.5))
    shine.setColorAt(1, qcol("#FFFFFF", 0.0))
    painter.setBrush(shine)
    painter.drawRoundedRect(gloss, radius - 3, radius - 3)
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(qcol("#FFFFFF", 0.55), 1))
    painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)


def draw_cyber(painter, style, rect, colors, state):
    # глитч: два контура со сдвигом, затем основной
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(QColor(style["pal"]["cta"]), 1))
    painter.drawRect(rect.adjusted(-2, 0, -2, 0))
    painter.setPen(QPen(QColor(style["pal"]["accent"]), 1))
    painter.drawRect(rect.adjusted(2, 0, 2, 0))
    painter.setPen(Qt.NoPen)
    painter.setBrush(qcol(style["pal"]["window"], 0.92))
    painter.drawRect(rect)
    painter.setBrush(QColor(colors["fill"]))
    painter.drawRect(rect.adjusted(1, 1, -1, -1))
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(QColor(colors["border"]), 1))
    painter.drawRect(rect.adjusted(0.5, 0.5, -0.5, -0.5))


def draw_hud(painter, style, rect, colors, state):
    path = chamfer_path(rect, 7, ("tl", "tr", "br", "bl"))
    painter.setPen(Qt.NoPen)
    painter.setBrush(qcol(colors["fill"], 0.85))
    painter.drawPath(path)
    inner = QRectF(rect).adjusted(3, 3, -3, -3)
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(qcol(colors["border"], 0.75), 1))
    painter.drawPath(chamfer_path(inner, 5, ("tl", "tr", "br", "bl")))
    pen = QPen(QColor(colors["border"]), 1)
    painter.setPen(pen)
    painter.drawPath(path)
    # свечение по контуру
    painter.setPen(QPen(qcol(colors["border"], 0.16), 3))
    painter.drawPath(path)
    # боковые насечки
    painter.setPen(QPen(QColor(colors["border"]), 1))
    painter.drawLine(QPointF(rect.left() + 8, rect.top() + 1),
                     QPointF(rect.left() + 18, rect.top() + 1))


DRAWERS = {
    "flat": draw_flat,
    "metro": draw_metro,
    "material": draw_flat,
    "neumorph": draw_neumorph,
    "liquid": draw_liquid,
    "tech": draw_tech,
    "aero": draw_aero,
    "brutal": draw_brutal,
    "deco": draw_deco,
    "glass": draw_glass,
    "gloss": draw_gloss,
    "cyber": draw_cyber,
    "hud": draw_hud,
}


class StyleButton(QWidget):
    """Кнопка в стиле: фон и орнамент рисуются QPainter-ом, подпись — тоже."""

    def __init__(self, style, role, state, text, width, height=None, icon=None,
                 fixed_height=None):
        super().__init__()
        self.style = style
        self.role = role
        self.state = state
        self.text = text.upper() if style["upper"] else text
        self.icon_name = icon
        self.colors = role_colors(style, role, state)
        self.setFixedSize(width, fixed_height or height or style["height"])

    def style_font(self):
        font = QFont(self.style["family"].strip('"'))
        font.setPointSizeF(self.style["size"])
        weight = self.style["weight"]
        font.setWeight(QFont.Bold if weight in ("700", "800") else QFont.DemiBold
                       if weight == "600" else QFont.Normal)
        if self.style.get("tracking"):
            font.setLetterSpacing(QFont.AbsoluteSpacing, self.style["tracking"])
        return font

    def style_metrics(self):
        return QFontMetrics(self.style_font())

    def paintEvent(self, event):  # noqa: N802 — имя из Qt
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        DRAWERS[self.style["kind"]](painter, self.style, rect, self.colors,
                                    self.state)

        font = self.style_font()
        painter.setFont(font)
        text_color = QColor(self.colors["text"])
        if self.state == "disabled":
            text_color.setAlpha(150)
        painter.setPen(text_color)

        icon_width = 0
        pixmap = None
        if self.icon_name:
            pixmap = tinted_icon(self.icon_name, self.colors["text"], 32).pixmap(16, 16)
            if not pixmap.isNull():
                icon_width = 23
            else:
                pixmap = None

        text_width = painter.fontMetrics().horizontalAdvance(self.text)
        total = text_width + icon_width
        start_x = (self.width() - total) / 2.0
        if pixmap is not None:
            painter.drawPixmap(QPointF(start_x, (self.height() - 16) / 2.0), pixmap)
        painter.drawText(QRectF(start_x + icon_width, 0, text_width + 2, self.height()),
                         Qt.AlignLeft | Qt.AlignVCenter, self.text)
        painter.end()


# ─────────────────────────────────────────────────────────────
# Фон окна с орнаментом стиля
# ─────────────────────────────────────────────────────────────

class StyleFrame(QFrame):
    """Окно: свой фон под стиль (сетка, пятна, сканлайны)."""

    def __init__(self, style, width=1000):
        super().__init__()
        self.style = style
        self.setFixedWidth(width)
        self.setObjectName("win")

    def paintEvent(self, event):  # noqa: N802 — имя из Qt
        pal = self.style["pal"]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = self.rect()
        painter.fillRect(rect, QColor(pal["window"]))

        if self.style["kind"] in ("tech",):
            grid = QColor(pal["border"])
            grid.setAlpha(30)
            painter.setPen(QPen(grid, 1))
            for x in range(0, rect.width(), 22):
                painter.drawLine(x, 0, x, rect.height())
            for y in range(0, rect.height(), 22):
                painter.drawLine(0, y, rect.width(), y)
        elif self.style["kind"] == "glass":
            for center, color in (((0.16, 0.1), "#2563EB"), ((0.86, 0.85), "#A855F7"),
                                  ((0.55, 0.2), "#0EA5E9")):
                blob = QRadialGradient(
                    QPointF(rect.width() * center[0], rect.height() * center[1]),
                    rect.width() * 0.42)
                tint = QColor(color)
                tint.setAlpha(120)
                blob.setColorAt(0, tint)
                transparent = QColor(color)
                transparent.setAlpha(0)
                blob.setColorAt(1, transparent)
                painter.fillRect(rect, blob)
        elif self.style["kind"] == "hud":
            line = QColor(pal["border"])
            line.setAlpha(24)
            painter.setPen(QPen(line, 1))
            for y in range(0, rect.height(), 4):
                painter.drawLine(0, y, rect.width(), y)
        painter.end()
        super().paintEvent(event)


# ─────────────────────────────────────────────────────────────
# Сборка карточки
# ─────────────────────────────────────────────────────────────

ACTION_BAR = (
    ("Распознать данные", "recognize", "primary"),
    ("Документы", "contract", "secondary"),
    ("В базу", "save", "secondary"),
    ("Настройки", "settings", "secondary"),
)


def text_label(text, size, color, weight="400", family='"Segoe UI"', width=None):
    lab = QLabel(text)
    lab.setWordWrap(width is not None)
    lab.setStyleSheet("QLabel { color: %s; font-family: %s; font-size: %s;"
                      " font-weight: %s; background: transparent; }"
                      % (color, family, size, weight))
    if width:
        lab.setFixedWidth(width)
    return lab


def button_width(style, text, role, icon=False, extra=0):
    probe = StyleButton(style, role, "normal", text, 10,
                        icon="recognize" if icon else None)
    inside = probe.style_metrics().horizontalAdvance(probe.text)
    if icon:
        inside += 23
    padding = {"brutal": 56, "deco": 52, "metro": 60}.get(style["kind"], 46)
    return max(96, int(inside + padding + extra))


def build_window(style):
    pal = style["pal"]
    frame = StyleFrame(style, 1000)
    column = QVBoxLayout(frame)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(0)

    titlebar = QWidget()
    titlebar.setFixedHeight(30)
    titlebar.setStyleSheet("QWidget { background: %s; border-bottom: 1px solid %s; }"
                           % (pal["surface"], pal["border"]))
    title_layout = QHBoxLayout(titlebar)
    title_layout.setContentsMargins(14, 0, 12, 0)
    title_layout.addWidget(text_label("Logistics Contractor", "9pt", pal["muted"],
                                      weight="600", family=style["family"]))
    title_layout.addStretch(1)
    title_layout.addWidget(text_label(style["name"].upper(), "8pt", pal["accent"],
                                      weight="700", family=style["family"]))
    column.addWidget(titlebar)

    body = QWidget()
    body.setStyleSheet("QWidget { background: transparent; }")
    content = QVBoxLayout(body)
    content.setContentsMargins(20, 16, 20, 16)
    content.setSpacing(10)

    content.addWidget(text_label(
        "ПЕРЕВОЗЧИК (ИСПОЛНИТЕЛЬ)" if style["upper"] else "Перевозчик (исполнитель)",
        "13pt", pal["text"], weight="700", family=style["family"]))
    content.addWidget(text_label(
        "Поля со звёздочкой обязательны — печатаются в договоре",
        "8.5pt", pal["muted"], family=style["family"]))

    row = QHBoxLayout()
    row.setSpacing({"brutal": 14, "metro": 10}.get(style["kind"], 8))
    for text, icon, role in ACTION_BAR:
        row.addWidget(StyleButton(style, role, "normal", text,
                                  button_width(style, text, role, icon=True),
                                  icon=icon))
    row.addStretch(1)
    content.addLayout(row)

    states = QHBoxLayout()
    states.setSpacing(10)
    captions = {"normal": "норма", "hover": "наведение",
                "pressed": "нажатие", "disabled": "недоступна"}
    for state in STATES:
        cell = QVBoxLayout()
        cell.setSpacing(4)
        cell.addWidget(StyleButton(style, "primary", state, "Сохранить в базу",
                                   button_width(style, "Сохранить в базу", "primary")))
        cell.addWidget(text_label(captions[state], "8pt", pal["muted"],
                                  family=style["family"]))
        cell.setAlignment(Qt.AlignHCenter)
        states.addLayout(cell)
    states.addStretch(1)
    content.addLayout(states)

    footer = QHBoxLayout()
    footer.setSpacing({"brutal": 16, "metro": 10}.get(style["kind"], 10))
    footer.addWidget(StyleButton(style, "cta", "normal", "Создать договор",
                                 button_width(style, "Создать договор", "cta",
                                              icon=True, extra=14),
                                 icon="contract", fixed_height=40))
    footer.addWidget(StyleButton(style, "danger", "normal", "Удалить",
                                 button_width(style, "Удалить", "danger",
                                              icon=True),
                                 icon="trash"))
    footer.addStretch(1)
    content.addLayout(footer)

    column.addWidget(body, 1)
    frame.adjustSize()
    return frame


class StrictBar(QWidget):
    """Шкала «строгость»: заполнение пропорционально номеру стиля."""

    def __init__(self, value, total=14):
        super().__init__()
        self.setFixedSize(150, 6)
        self.ratio = (value - 1) / float(total - 1)

    def paintEvent(self, event):  # noqa: N802 — имя из Qt
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#222B36"))
        painter.drawRoundedRect(QRectF(0, 0, self.width(), 6), 3, 3)
        painter.setBrush(QColor("#5EEAD4"))
        painter.drawRoundedRect(QRectF(0, 0, max(4, self.width() * self.ratio), 6), 3, 3)
        painter.end()


def build_card(style):
    card = QWidget()
    card.setObjectName("card")
    card.setStyleSheet("QWidget#card { background: #0A0E14;"
                       " border: 1px solid #1B2740; border-radius: 16px; }")
    outer = QHBoxLayout(card)
    outer.setContentsMargins(24, 20, 24, 20)
    outer.setSpacing(24)

    meta = QVBoxLayout()
    meta.setSpacing(5)
    meta.addWidget(text_label("%s   ·   СТИЛЬ" % style["code"], "8.5pt", "#6E86A6"))
    meta.addWidget(text_label(style["name"], "17pt", "#F1F5FB", weight="700"))
    meta.addSpacing(2)
    meta.addWidget(text_label(style["mood"], "10pt", "#9FB3CC", width=300))
    meta.addSpacing(4)
    meta.addWidget(text_label("Где: " + style["where"], "9pt", "#7C93B0", width=300))
    meta.addSpacing(8)
    meta.addWidget(text_label("Строгость %d из 14" % style["strict"], "8.5pt",
                              "#6E86A6"))
    meta.addWidget(StrictBar(style["strict"]))
    meta.addSpacing(6)
    meta.addWidget(text_label("шрифт: %s · %spt · %s" % (
        style["family"].strip('"'), style["size"],
        "прописные" if style["upper"] else "строчные"), "8pt", "#5E7392"))
    meta.addStretch(1)

    meta_widget = QWidget()
    meta_widget.setLayout(meta)
    meta_widget.setFixedWidth(316)
    outer.addWidget(meta_widget)
    outer.addWidget(build_window(style), 0)

    card.setFixedWidth(1396)
    card.adjustSize()
    return card


def build_sheet(styles):
    sheet = QWidget()
    sheet.setObjectName("sheet")
    sheet.setStyleSheet("QWidget#sheet { background: #070B14; }")
    column = QVBoxLayout(sheet)
    column.setContentsMargins(26, 22, 26, 22)
    column.setSpacing(8)
    column.addWidget(text_label("14 стилей · от строгого к футуристичному",
                                "15pt", "#F1F5FB", weight="700"))
    column.addWidget(text_label("Слева — главное действие, второстепенное, "
                                "финальное и опасное. Порядок — по шкале строгости.",
                                "9.5pt", "#8FA3BF"))
    column.addSpacing(12)
    for style in styles:
        row = QHBoxLayout()
        row.setSpacing(10)
        index = text_label("%02d" % style["strict"], "9pt", "#5E7392",
                           family='"Consolas"')
        index.setFixedWidth(26)
        row.addWidget(index)
        name = text_label(style["name"], "10pt", "#C9D6E8", weight="600")
        name.setFixedWidth(196)
        row.addWidget(name)
        row.addWidget(StyleButton(style, "primary", "normal", "Распознать",
                                  button_width(style, "Распознать", "primary"),
                                  fixed_height=32))
        row.addWidget(StyleButton(style, "secondary", "normal", "Второстепенное",
                                  button_width(style, "Второстепенное", "secondary"),
                                  fixed_height=32))
        row.addWidget(StyleButton(style, "cta", "normal", "Создать договор",
                                  button_width(style, "Создать договор", "cta"),
                                  fixed_height=32))
        row.addWidget(StyleButton(style, "danger", "normal", "Удалить",
                                  button_width(style, "Удалить", "danger"),
                                  fixed_height=32))
        row.addStretch(1)
        column.addLayout(row)
    sheet.setFixedWidth(1180)
    sheet.adjustSize()
    return sheet


# ─────────────────────────────────────────────────────────────
# Выгрузка
# ─────────────────────────────────────────────────────────────

def export_qss(style, path):
    pal = style["pal"]
    role_pairs = (
        ("primary", "главное действие"),
        ("secondary", "второстепенные действия"),
        ("cta", "финальное действие"),
        ("danger", "опасное действие"),
    )
    lines = [
        "/* ─────────────────────────────────────────────────────────────",
        "   %s · %s" % (style["code"], style["name"]),
        "",
        "   %s" % style["mood"],
        "",
        "   Что выражается штатным QSS: %s" % QSS_NOTES.get(style["kind"], ""),
        "   Значения — для тёмной палитры стиля; в проекте их место занимают",
        "   ключи палитры (см. design/themes/palettes/).",
        "   ───────────────────────────────────────────────────────────── */",
        "",
    ]
    selectors = {"primary": "QPushButton#primary", "secondary": "QPushButton#secondary",
                 "cta": "QPushButton#accent", "danger": "QPushButton#danger"}
    for role, comment in role_pairs:
        normal = role_colors(style, role, "normal")
        hover = role_colors(style, role, "hover")
        pressed = role_colors(style, role, "pressed")
        disabled = role_colors(style, role, "disabled")
        radius = "%dpx" % style["radius"]
        border = ("none" if not style["border_px"] or not normal["border"]
                  else "%dpx solid %s" % (style["border_px"], normal["border"]))
        lines.append("/* %s — %s */" % (role, comment))
        lines.append("QPushButton#%s {" % ("accent" if role == "cta" else role))
        lines.append("    background: %s; color: %s; border: %s;"
                     % (normal["fill"], normal["text"], border))
        lines.append('    border-radius: %s; padding: 8px 18px; '
                     'font-family: %s; font-size: %spt; font-weight: %s; }'
                     % (radius, style["family"].strip('"'), style["size"],
                        style["weight"]))
        lines.append("%s:hover { background: %s; color: %s; }"
                     % (selectors[role], hover["fill"], hover["text"]))
        lines.append("%s:pressed { background: %s; }"
                     % (selectors[role], pressed["fill"]))
        lines.append("%s:focus { border: 2px solid %s; }"
                     % (selectors[role], pal["accent"]))
        lines.append("%s:disabled { background: %s; color: %s; }"
                     % (selectors[role], disabled["fill"], disabled["text"]))
        lines.append("")
    if style["kind"] not in ("flat", "metro", "material"):
        lines.append("/* Орнамент стиля в QSS не выражается — рисуется кодом:")
        lines.append("   см. draw_%s() в design/render_style_mockups.py. */"
                     % style["kind"])
    with open(path, "w", encoding="utf-8", errors="strict") as handle:
        handle.write("\n".join(lines) + "\n")


def export_html(styles, path):
    figures = []
    for style in styles:
        figures.append(
            '<figure><img src="cards/%s_%s.png" alt="%s">'
            "<figcaption><b>%s · %s</b> — %s</figcaption></figure>"
            % (style["code"], style["slug"], html.escape(style["name"]),
               style["code"], html.escape(style["name"]), html.escape(style["mood"])))
    page = """<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<title>Стилистика · Logistics Contractor</title>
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
<h1>14 стилей: от строгого к футуристичному</h1>
<p class="lead">Фрагменты окон отрисованы Qt: орнамент (срезы, двойные рамки,
блик, глитч, сканирующие линии) нарисован кодом, потому что QSS этого не умеет.
QSS-приближение лежит в папке qss/.</p>
__FIGURES__
</body></html>
"""
    with open(path, "w", encoding="utf-8", errors="strict") as handle:
        handle.write(page.replace("__FIGURES__", "\n".join(figures)))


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
    base = QFont("Segoe UI")
    base.setPointSizeF(10.5)
    app.setFont(base)

    for folder in ("cards", "qss"):
        os.makedirs(os.path.join(OUT, folder), exist_ok=True)

    report = ["КОНТРАСТЫ ПОДПИСИ К ФОНУ КНОПКИ (WCAG 2.1: 4.5:1)",
              "стиль                     роль        норма  наведение  нажатие"]

    for style in STYLES:
        card = build_card(style)
        name = "%s_%s" % (style["code"], style["slug"])
        shoot(card, os.path.join(OUT, "cards", name + ".png"))
        export_qss(style, os.path.join(OUT, "qss", name + ".qss"))
        for role in ("primary", "secondary", "cta", "danger"):
            values = []
            for state in ("normal", "hover", "pressed"):
                colors = role_colors(style, role, state)
                values.append(contrast(colors["text"], colors["fill"])
                              if colors["fill"].startswith("#") else 0.0)
            report.append("%-25s %-11s %5.2f    %5.2f      %5.2f"
                          % (style["code"], role, *values))

    sheet = build_sheet(STYLES)
    shoot(sheet, os.path.join(OUT, "sheet_overview.png"))
    export_html(STYLES, os.path.join(OUT, "preview.html"))

    manifest = [{key: style[key] for key in
                 ("code", "slug", "name", "mood", "where", "risks", "strict")}
                | {"image": "cards/%s_%s.png" % (style["code"], style["slug"]),
                   "qss_note": QSS_NOTES.get(style["kind"], "")}
                for style in STYLES]
    with open(os.path.join(OUT, "styles.json"), "w", encoding="utf-8",
              errors="strict") as handle:
        json.dump(manifest, handle, ensure_ascii=False, indent=2)
    with open(os.path.join(OUT, "report.txt"), "w", encoding="utf-8",
              errors="strict") as handle:
        handle.write("\n".join(report) + "\n")


if __name__ == "__main__":
    main()
