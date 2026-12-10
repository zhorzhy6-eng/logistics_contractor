# -*- coding: utf-8 -*-
"""Общий раннер распознавания (ETRN-56, ui/recognition_runner.py).

Проверяем ровно те различия, из-за которых раньше было ПЯТЬ копий задачи:
промпт типа, исходный текст в результате и отмена. Сеть не используется:
клиент — двойник.
"""

from __future__ import annotations

import pytest

from core.gigachat_client import normalized_source_text
from ui.recognition_runner import RecognitionSignals, RecognitionTask


class FakeClient:
    """Двойник GigaChat: записывает аргументы, отдаёт заданный ответ."""

    def __init__(self, answer=None, error=None):
        self.answer = answer
        self.error = error
        self.calls = []

    def recognize_text(self, text, **kwargs):
        self.calls.append({"text": text, "kwargs": dict(kwargs)})
        if self.error is not None:
            raise self.error
        return self.answer


class Collector:
    """
    Слоты-методы с ТОЧНОЙ арностью сигналов вместо lambda и list.append.

    lambda в connect запрещена проектом (цикл Python ↔ Qt); а list.append
    PyQt не подключает к сигналу с двумя аргументами — соединение молча не
    срабатывает, и тест «ничего не пришло» врёт.
    """

    def __init__(self) -> None:
        self.finished = []
        self.errors = []
        self.cancelled = []
        self.progress = []

    def on_finished(self, data, source) -> None:
        self.finished.append((data, source))

    def on_error(self, message) -> None:
        self.errors.append(message)

    def on_cancelled(self) -> None:
        self.cancelled.append(True)

    def on_progress(self, percent: int, message: str) -> None:
        self.progress.append(percent)


def run_task(task: RecognitionTask) -> dict:
    """Выполняет задачу и собирает всё, что она успела насигналить."""
    collector = Collector()

    task.signals.finished.connect(collector.on_finished)
    task.signals.error.connect(collector.on_error)
    task.signals.cancelled.connect(collector.on_cancelled)
    task.signals.progress.connect(collector.on_progress)

    task.run()
    return {
        "finished": collector.finished,
        "error": collector.errors,
        "cancelled": collector.cancelled,
        "progress": collector.progress,
    }


def test_task_with_prompt_passes_it_to_client():
    client = FakeClient(answer={"contract": {"number": "1"}})
    events = run_task(RecognitionTask(client, "текст", prompt="свой промпт"))

    assert client.calls[0]["kwargs"] == {"prompt": "свой промпт"}
    assert events["finished"][0][0] == {"contract": {"number": "1"}}
    assert events["progress"][-1] == 100


def test_task_without_prompt_uses_default_system_prompt():
    client = FakeClient(answer={"ok": True})
    run_task(RecognitionTask(client, "текст"))

    assert client.calls[0]["kwargs"] == {}, "без промпта клиент зовётся как раньше"


def test_source_text_only_when_requested():
    """«Экспедиторству» нужен исходный текст, окнам типов — нет."""
    client = FakeClient(answer={"ok": True})
    with_source = run_task(RecognitionTask(client, "строка 1\nстрока 2",
                                           with_source=True))
    assert with_source["finished"][0][1] == normalized_source_text(
        "строка 1\nстрока 2"
    )

    plain = run_task(RecognitionTask(client, "текст"))
    assert plain["finished"][0][1] is None


def test_cancel_before_run_emits_cancelled_without_request():
    client = FakeClient(answer={"ok": True})
    task = RecognitionTask(client, "текст")
    task.cancel()

    events = run_task(task)

    assert events["cancelled"] and not events["finished"]
    assert client.calls == [], "отменённая задача не ходит в сеть"


def test_network_error_becomes_error_signal():
    client = FakeClient(error=RuntimeError("нет сети"))
    events = run_task(RecognitionTask(client, "текст"))

    assert events["error"] == ["нет сети"]
    assert not events["finished"]


def test_empty_answer_is_error():
    client = FakeClient(answer=None)
    events = run_task(RecognitionTask(client, "текст"))

    assert events["error"] == ["Модель вернула пустой ответ"]


def test_cancel_after_answer_does_not_apply_result():
    """Отмена во время запроса: результат уже пришёл, но не применяется."""

    class SlowClient(FakeClient):
        def recognize_text(self, text, **kwargs):
            self.calls.append({"text": text, "kwargs": dict(kwargs)})
            return {"ok": True}

    client = SlowClient()
    task = RecognitionTask(client, "текст")
    # Отменяем «в полёте»: подменяем флаг сразу после отправки — так же
    # ведёт себя оператор, нажавший «Отменить» во время запроса.
    original = client.recognize_text

    def cancel_during(text, **kwargs):
        task.cancel()
        return original(text, **kwargs)

    client.recognize_text = cancel_during
    events = run_task(task)

    assert events["cancelled"] and not events["finished"]


def test_signals_owner_is_the_task():
    task = RecognitionTask(FakeClient(), "текст")
    signals = task.signals

    assert isinstance(signals, RecognitionSignals)
    assert signals.owner() is task
    assert RecognitionSignals().owner() is None
