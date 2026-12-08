#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Снимок настоящего главного окна в выбранной теме (offscreen).

Зачем: проверить тему на реальном окне — меню, шапка, вкладки, форма,
нижний ряд, а не на фрагменте. Служебные данные (база, настройки, логи)
кладутся в design/_tmp_data, чтобы не трогать рабочие.

Запуск:  python design/preview_app_window.py material_tonal
"""

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.fonts.warning=false")

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PyQt5.QtWidgets import QApplication  # noqa: E402

from ui.theme import apply_theme  # noqa: E402


def main(theme_key: str) -> int:
    scratch = HERE / "_tmp_data"
    scratch.mkdir(parents=True, exist_ok=True)

    import core.data_paths as data_paths
    import db.connection as db_connection
    import db.database as db_database

    data_paths.data_root = lambda: scratch
    db_file = str(scratch / "contracts.db")
    db_connection.DB_PATH = db_file
    db_database.DB_PATH = db_file

    from db.database import init_database
    from core.settings_service import get_settings_service

    app = QApplication.instance() or QApplication([])
    init_database()

    service = get_settings_service()
    service.update({"ui_theme_follow_system": False, "ui_theme": theme_key})
    service.update_agent({"enabled": True, "mode": "hybrid",
                          "show_floating": False})

    apply_theme(app, theme_key)

    from ui.main_window import MainWindow

    window = MainWindow()
    window.resize(1440, 900)
    window.show()
    for _ in range(4):
        app.processEvents()

    target = HERE / ("app_window_%s.png" % theme_key)
    window.grab().save(str(target))
    print("saved:", target)

    window.force_close()
    app.processEvents()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "material_tonal"))
