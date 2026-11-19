# -*- coding: utf-8 -*-
"""
Слой UI-тестов: Qt в режиме offscreen (Этап 7, 16.10.2026).

Прогон слоя отдельными процессами:

    python tools/run_tests_in_parts.py tests/ui

``QT_QPA_PLATFORM=offscreen`` выставляется ЗДЕСЬ и ДО первого импорта
PyQt5: без платформы offscreen Qt пытается поднять настоящее окно.
В самих тестах та же строка остаётся — тест обязан быть
самодостаточным при запуске по одному файлу.
"""

import gc
import os
from collections.abc import Iterator

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt5 import sip  # noqa: E402
from PyQt5.QtCore import QCoreApplication, QEvent  # noqa: E402
from PyQt5.QtWidgets import QApplication  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def _ui_app() -> Iterator[QApplication]:
    """Держит QApplication до конца очистки, даже с локальными фикстурами."""
    app = QApplication.instance() or QApplication([])
    yield app

    # Сначала уничтожаем окна, для которых тесты уже вызвали deleteLater().
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    for widget in app.topLevelWidgets():
        if sip.isdeleted(widget):
            continue
        force_close = getattr(widget, "force_close", None)
        if callable(force_close):
            force_close()
        else:
            widget.close()
        if not sip.isdeleted(widget):
            widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    gc.collect()


@pytest.fixture(scope="module")
def qt_app(_ui_app: QApplication) -> QApplication:
    """Общий экземпляр QApplication для фикстур и тестов модуля."""
    return _ui_app
