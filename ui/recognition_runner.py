# -*- coding: utf-8 -*-
"""
Общий раннер распознавания документов: сигналы и задача для пула потоков.

Зачем отдельный модуль
----------------------
До ETRN-56 у каждого окна была СВОЯ копия `RecognitionSignals` и
`RecognitionTask`: «Экспедиторство», «Разовая аренда», «Формика»,
«Логистикс Рус» и «Хавалы». Копии уже разошлись: окна типов передавали
промпт типа (`recognize_text(text, prompt=...)`), а «Экспедиторство» —
нет, при этом «Экспедиторство» возвращало исходный текст вместе с данными,
а окна типов — только данные. Один раннер — одно поведение, одно место
правки.

ГЛАВНАЯ ГРАБЛЯ (2B.7): `lambda` и `functools.partial` в `connect`
ЗАПРЕЩЕНЫ. И то и другое держит сильную ссылку на окно, а связь живёт в
C++ объекте сигналов — получается цикл Python ↔ Qt, который роняет процесс
при выходе (0xC0000005). Поэтому сигналы соединяются с методами-слотами, а
конкретную задачу слот находит у отправителя сигнала:
`RecognitionSignals.owner()` (слабая ссылка на задачу).
"""

import logging
import weakref
from typing import Any, Optional

from PyQt5.QtCore import QObject, QRunnable, pyqtSignal

from core.gigachat_client import GigaChatClient, normalized_source_text

logger = logging.getLogger("ui.recognition_runner")

__all__ = ["RecognitionSignals", "RecognitionTask"]


class RecognitionSignals(QObject):
    """
    Сигналы задачи распознавания.

    `finished` несёт ДВА значения: данные ответа модели и, если задача
    создана с `with_source=True`, нормализованный исходный текст (он нужен
    «Экспедиторству» для выравнивания списка ТС). Окна типов передают
    `with_source=False` и получают `None` вторым аргументом: их слоты
    принимают `(data, task=None)`, и `None` не путается с задачей — задача
    берётся у отправителя сигнала.
    """

    finished = pyqtSignal(dict, object)   # данные, исходный текст или None
    error = pyqtSignal(str)
    cancelled = pyqtSignal()
    progress = pyqtSignal(int, str)       # процент, текст статуса

    def __init__(self, task: Any = None):
        super().__init__()
        # Ссылка на задачу-владельца СЛАБАЯ: сильная дала бы цикл
        # «задача → сигналы → задача».
        self._task_ref = weakref.ref(task) if task is not None else None

    def owner(self) -> Any:
        """Задача-владелец сигналов (None, если её уже собрал сборщик мусора)."""
        return self._task_ref() if self._task_ref is not None else None


class RecognitionTask(QRunnable):
    """
    Запрос к GigaChat в пуле потоков: данные ответа уходят сигналами.

    :param client: клиент GigaChat;
    :param text: текст документа (в лог пишется только его длина);
    :param prompt: промпт типа; None — системный промпт клиента;
    :param with_source: добавить в `finished` исходный текст (нужно
        «Экспедиторству», окнам типов не нужно).
    """

    def __init__(self, client: GigaChatClient, text: str,
                 prompt: Optional[str] = None, *,
                 with_source: bool = False):
        super().__init__()
        self.client = client
        self.text = text
        self.prompt = prompt
        self.with_source = with_source
        self.signals = RecognitionSignals(self)
        self._cancelled = False

    # ── Отмена ──
    def cancel(self) -> None:
        """Помечает задачу отменённой: её результат не будет применён."""
        self._cancelled = True
        logger.info("Задача распознавания помечена как отменённая")

    @property
    def is_cancelled(self) -> bool:
        return self._cancelled

    def run(self) -> None:
        """Запрос к GigaChat; результат уходит сигналами в поток интерфейса."""
        try:
            self.signals.progress.emit(5, "Подготовка текста...")

            if self._cancelled:
                self.signals.cancelled.emit()
                return

            # В лог — только длина текста: сам текст содержит ПДн.
            self.signals.progress.emit(
                20, f"Отправка в GigaChat ({len(self.text)} символов)..."
            )
            if self.prompt:
                data = self.client.recognize_text(self.text, prompt=self.prompt)
            else:
                data = self.client.recognize_text(self.text)

            if self._cancelled:
                logger.info("Распознавание отменено — результат не применяется")
                self.signals.cancelled.emit()
                return

            self.signals.progress.emit(90, "Разбор ответа модели...")

            if data is None:
                self.signals.error.emit("Модель вернула пустой ответ")
                return

            self.signals.progress.emit(100, "Распознавание завершено")
            source = (
                normalized_source_text(self.text) if self.with_source else None
            )
            self.signals.finished.emit(data, source)

        except Exception as exc:  # noqa: BLE001 — поток не должен падать молча
            if self._cancelled:
                self.signals.cancelled.emit()
                return
            logger.exception("Ошибка в задаче распознавания")
            self.signals.error.emit(str(exc))
