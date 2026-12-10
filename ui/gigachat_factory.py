# -*- coding: utf-8 -*-
"""
Единая сборка клиента GigaChat из настроек Windows (ETRN-56).

До этого модуля каждый клиентский тип держал свою копию `_ensure_gigachat`:
проверка ключа, проверка на не-ASCII (HTTP-заголовок Authorization допускает
только latin-1), чтение настроек и создание клиента. Копии были
побайтово одинаковыми — теперь одна фабрика, а окна оставляют себе только
диалоги и логи.

Фабрика НЕ показывает окон: она возвращает код ошибки, а окно решает,
каким диалогом и с каким префиксом журнала её показать. Так один код
остаётся пригодным и для консольных сценариев.
"""

import logging
from typing import Optional, Tuple

from core.gigachat_client import GigaChatClient
from core.secrets_store import MISSING_KEY_MESSAGE
from core.settings_service import get_settings_service

logger = logging.getLogger("ui.gigachat_factory")

__all__ = [
    "ERROR_CREATE",
    "ERROR_MISSING",
    "ERROR_NON_ASCII",
    "KEY_STORAGE_HINT",
    "build_gigachat_client",
    "dialog_message",
]

#: Коды ошибки: окно выбирает диалог, фабрика — только факт.
ERROR_MISSING = "missing"
ERROR_NON_ASCII = "non_ascii"
ERROR_CREATE = "init"

#: Пояснение к отсутствующему ключу: где он лежит на самом деле.
KEY_STORAGE_HINT = (
    "Ключ хранится в системном хранилище Windows "
    "(см. core/secrets_store.py), а не в файлах проекта."
)


def build_gigachat_client() -> Tuple[Optional[GigaChatClient], str, str]:
    """
    Клиент GigaChat из ключа и настроек.

    :return: (клиент, код ошибки, текст ошибки). Коды: "" — успех,
        `ERROR_MISSING` — ключа нет, `ERROR_NON_ASCII` — ключ с не-ASCII,
        `ERROR_CREATE` — клиент не создался (сеть/библиотека/ключ).
    """
    from core import secrets_store

    auth_key = (secrets_store.get_gigachat_key() or "").strip()
    if not auth_key:
        logger.error("GigaChat: %s", MISSING_KEY_MESSAGE)
        return None, ERROR_MISSING, MISSING_KEY_MESSAGE

    try:
        auth_key.encode("ascii")
    except UnicodeEncodeError as exc:
        logger.error(
            "GigaChat: ключ содержит не-ASCII символ (позиция %s)", exc.start
        )
        return (
            None,
            ERROR_NON_ASCII,
            f"Ключ GigaChat содержит не-ASCII символ (позиция {exc.start}).\n\n"
            f"HTTP-заголовок Authorization допускает только latin-1.",
        )

    settings = get_settings_service()
    try:
        client = GigaChatClient(
            auth_key=auth_key,
            scope=settings.get_str("gigachat_scope", "GIGACHAT_API_PERS"),
            model=settings.get_str("gigachat_model", "GigaChat-3-Pro"),
            timeout=settings.get_int("gigachat_timeout", 150),
            verify_ssl=settings.get_bool("gigachat_verify_ssl", True),
            ca_bundle=settings.get_str("gigachat_ca_bundle", "") or None,
        )
    except Exception as exc:  # noqa: BLE001 — ключ/сеть: показываем и живём дальше
        logger.exception("GigaChat: клиент не создан")
        return (
            None,
            ERROR_CREATE,
            f"Не удалось инициализировать GigaChat:\n{exc}",
        )

    logger.info("GigaChat: клиент создан (ленивая инициализация)")
    return client, "", ""


def dialog_message(code: str, message: str) -> str:
    """Текст диалога по коду ошибки: к «нет ключа» добавляется подсказка."""
    if code == ERROR_MISSING:
        return f"{message}\n\n{KEY_STORAGE_HINT}"
    return message
