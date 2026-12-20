#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Unit-тесты базы знаний «Обучение» (services/agent/tools/tutorial.py).

PLAN-A S4.2: модуль «Обучение» (чтение инструкций, разбор, поиск по теме и
ключам, цитаты для модели) до этого проверялся только косвенно — в
unit/integration его покрытие было 27,5 %. Здесь — парсинг файлов, кэш,
темы, поиск по точной теме / ключевому слову / основе слова / тексту,
честное «инструкции нет», лимиты ответа и инструмент `tutorial(topic)`.

Файлы инструкций — синтетические, во временной папке (`set_tutorial_dir`).
"""

from __future__ import annotations

import pytest

from services.agent.tools import tutorial


GUIDE_CONTRACT = """# Как заполнить договор

Тема: Договор перевозки
Ключевые слова: договор, перевозка, заявка

## Заполнение
Введите номер и дату договора.

## Стоимость
Укажите итоговую сумму и НДС.
"""

GUIDE_ETRN = """# Работа с ЭТрН

Тема: Электронная накладная
Ключевые слова: ЭТрН, накладная, xml

## Титул
Заполните титул грузоотправителя.
"""


@pytest.fixture(autouse=True)
def _clean_tutorial_state():
    """После теста возвращаем прежнюю папку и сбрасываем кэш модуля."""
    old = tutorial.set_tutorial_dir(None)
    tutorial.reset_tutorial_cache()
    yield
    tutorial.set_tutorial_dir(old)
    tutorial.reset_tutorial_cache()


@pytest.fixture
def tutorial_folder(work_file):
    folder = work_file("tutorial")
    folder.mkdir()
    tutorial.set_tutorial_dir(str(folder))
    tutorial.reset_tutorial_cache()
    return folder


def _write(folder, name: str, text: str) -> None:
    (folder / name).write_text(text, encoding="utf-8")


# ─────────────────────────────────────────────────────────────
# Чтение и разбор файлов
# ─────────────────────────────────────────────────────────────

def test_load_guides_parses_files(tutorial_folder):
    _write(tutorial_folder, "contract.md", GUIDE_CONTRACT)
    _write(tutorial_folder, "etrn.md", GUIDE_ETRN)

    guides = tutorial.load_guides()

    assert [g["topic"] for g in guides] == [
        "Договор перевозки", "Электронная накладная",
    ]
    first = guides[0]
    assert first["source"] == "contract.md"
    assert first["title"] == "Как заполнить договор"
    assert first["keywords"] == ("договор", "перевозка", "заявка")
    assert [s["title"] for s in first["sections"]] == ["Заполнение", "Стоимость"]
    assert "номер и дату" in first["sections"][0]["text"]
    assert first["sections"][0]["text"] == "Введите номер и дату договора."


def test_load_guides_skips_bad_files(tutorial_folder):
    _write(tutorial_folder, "01_no_title.md", "Тема: Без заголовка\n\n## Раздел\nтекст\n")
    _write(tutorial_folder, "02_no_topic.md", "# Заголовок\n\n## Раздел\nтекст\n")
    _write(tutorial_folder, "03_empty.md", "   \n")
    _write(tutorial_folder, "04_text.md", "просто текст без структуры\n")
    _write(tutorial_folder, "05_ok.md", GUIDE_ETRN)

    guides = tutorial.load_guides()

    assert [g["topic"] for g in guides] == ["Электронная накладная"]


def test_parse_sections_without_heading_is_empty():
    assert tutorial._parse_sections("просто строки\nбез разделов") == []


def test_parse_sections_ignores_empty_sections():
    sections = tutorial._parse_sections("## Пусто\n\n## С текстом\nстрока\n")

    assert sections == [{"title": "С текстом", "text": "строка"}]


def test_read_file_missing_returns_none(tutorial_folder):
    assert tutorial._read_file(str(tutorial_folder / "нет-такого.md")) is None


def test_load_guides_survives_unreadable_file(monkeypatch, tutorial_folder):
    _write(tutorial_folder, "contract.md", GUIDE_CONTRACT)
    monkeypatch.setattr(tutorial, "_read_file", lambda path: None)

    assert tutorial.load_guides() == []


def test_load_guides_survives_unreadable_directory(monkeypatch, tutorial_folder):
    _write(tutorial_folder, "contract.md", GUIDE_CONTRACT)

    def broken_listdir(path):
        raise OSError("нет доступа")

    monkeypatch.setattr(tutorial.os, "listdir", broken_listdir)

    assert tutorial.load_guides() == []


def test_guides_are_cached_and_reset(tutorial_folder):
    _write(tutorial_folder, "contract.md", GUIDE_CONTRACT)
    assert len(tutorial.load_guides()) == 1

    _write(tutorial_folder, "etrn.md", GUIDE_ETRN)
    assert len(tutorial.load_guides()) == 1, "второй вызов читает кэш"

    tutorial.reset_tutorial_cache()
    assert len(tutorial.load_guides()) == 2


def test_same_name_guide_priority(tutorial_folder, work_file, monkeypatch):
    """Одноимённый файл из второй папки не читается — приоритет у первой."""
    second = work_file("tutorial_second")
    second.mkdir()
    _write(tutorial_folder, "guide.md", GUIDE_CONTRACT)
    _write(second, "guide.md", GUIDE_ETRN)
    tutorial.set_tutorial_dir(None)
    monkeypatch.setattr(tutorial, "tutorial_dirs",
                        lambda: [str(tutorial_folder), str(second)])
    tutorial.reset_tutorial_cache()

    guides = tutorial.load_guides()

    assert len(guides) == 1
    assert guides[0]["topic"] == "Договор перевозки"


# ─────────────────────────────────────────────────────────────
# Папка, темы, ключевые слова
# ─────────────────────────────────────────────────────────────

def test_tutorial_dir_helpers(tutorial_folder):
    assert tutorial.tutorial_dir() == str(tutorial_folder)
    assert tutorial.tutorial_dirs() == [str(tutorial_folder)]

    assert tutorial.set_tutorial_dir("") == str(tutorial_folder)
    assert tutorial.tutorial_dirs() == []
    assert tutorial.tutorial_dir() == ""

    assert tutorial.set_tutorial_dir(None) == ""
    dirs = tutorial.tutorial_dirs()
    assert str(tutorial_folder) not in dirs
    assert tutorial.tutorial_dir() == (dirs[0] if dirs else "")


def test_tutorial_dir_without_directories_is_empty(monkeypatch, tutorial_folder):
    tutorial.set_tutorial_dir(None)
    monkeypatch.setattr(tutorial, "tutorial_dirs", lambda: [])

    assert tutorial.tutorial_dir() == ""


def test_set_tutorial_dir_returns_previous(tutorial_folder):
    old = tutorial.set_tutorial_dir(None)
    assert old == str(tutorial_folder)
    assert tutorial.set_tutorial_dir(str(tutorial_folder)) is None


def test_list_topics_sorted(tutorial_folder):
    _write(tutorial_folder, "etrn.md", GUIDE_ETRN)
    _write(tutorial_folder, "contract.md", GUIDE_CONTRACT)

    assert tutorial.list_topics() == ["Договор перевозки", "Электронная накладная"]


def test_split_keywords_and_words_helpers():
    assert tutorial._split_keywords("договор, , перевозка ,") == ("договор", "перевозка")
    assert tutorial._split_keywords("") == ()
    assert tutorial._split_keywords(None) == ()
    assert tutorial._words("Договор-перевозки, XML 2!") == [
        "договор", "перевозки", "xml", "2",
    ]
    assert tutorial._words(None) == []


def test_common_prefix_and_stem_overlap():
    assert tutorial._common_prefix("перевозка", "перевозки") == 8
    assert tutorial._common_prefix("абв", "абв") == 3
    assert tutorial._common_prefix("абв", "где") == 0
    assert tutorial._common_prefix("", "слово") == 0
    assert tutorial._stem_overlap(["перевозку"], "Договор перевозки") == 8
    assert tutorial._stem_overlap(["космос"], "Договор перевозки") == 0
    assert tutorial._stem_overlap([], "Договор перевозки") == 0


# ─────────────────────────────────────────────────────────────
# Поиск
# ─────────────────────────────────────────────────────────────

def test_search_empty_query_lists_topics(tutorial_folder):
    empty = tutorial.search_tutorial("")

    assert empty["found"] is False
    assert empty["topics"] == []
    assert empty["text"] == "Инструкций пока нет — база знаний пуста."

    _write(tutorial_folder, "contract.md", GUIDE_CONTRACT)
    tutorial.reset_tutorial_cache()
    result = tutorial.search_tutorial("   ")

    assert result["found"] is False
    assert result["topics"] == ["Договор перевозки"]
    assert result["text"] == "Доступные темы обучения: Договор перевозки."
    assert result["sections"] == []


def test_search_by_exact_topic_returns_quote(tutorial_folder):
    _write(tutorial_folder, "contract.md", GUIDE_CONTRACT)
    _write(tutorial_folder, "etrn.md", GUIDE_ETRN)

    result = tutorial.search_tutorial("Договор перевозки")

    assert result["found"] is True
    assert result["topic"] == "Договор перевозки"
    assert result["title"] == "Как заполнить договор"
    assert result["keywords"] == ["договор", "перевозка", "заявка"]
    assert [s["title"] for s in result["sections"]] == ["Заполнение", "Стоимость"]
    assert result["text"].startswith("Инструкция «Договор перевозки» (Как заполнить договор).")
    assert "— Заполнение: Введите номер и дату договора." in result["text"]


def test_search_matches_word_stems_and_keywords(tutorial_folder):
    _write(tutorial_folder, "contract.md", GUIDE_CONTRACT)
    _write(tutorial_folder, "etrn.md", GUIDE_ETRN)

    # «перевозку» → «перевозка»/«перевозки» по общей основе слова.
    stem = tutorial.search_tutorial("перевозку")
    assert stem["found"] is True
    assert stem["topic"] == "Договор перевозки"

    # Точное ключевое слово.
    keyword = tutorial.search_tutorial("xml")
    assert keyword["found"] is True
    assert keyword["topic"] == "Электронная накладная"


def test_search_matches_title_sections_and_text(tutorial_folder):
    _write(tutorial_folder, "contract.md", GUIDE_CONTRACT)
    _write(tutorial_folder, "etrn.md", GUIDE_ETRN)

    by_title = tutorial.search_tutorial("заполнить")
    assert by_title["topic"] == "Договор перевозки"

    by_section_title = tutorial.search_tutorial("Титул")
    assert by_section_title["topic"] == "Электронная накладная"

    by_section_text = tutorial.search_tutorial("грузоотправителя")
    assert by_section_text["topic"] == "Электронная накладная"

    by_text = tutorial.search_tutorial("сумму")
    assert by_text["topic"] == "Договор перевозки"


def test_search_not_found_is_honest(tutorial_folder):
    _write(tutorial_folder, "contract.md", GUIDE_CONTRACT)

    result = tutorial.search_tutorial("космический корабль")

    assert result["found"] is False
    assert result["topic"] == "космический корабль"
    assert result["title"] == ""
    assert result["sections"] == []
    assert "Инструкции по теме «космический корабль» нет." in result["text"]
    assert "Доступные темы: Договор перевозки." in result["text"]


def test_search_not_found_without_any_guides(tutorial_folder):
    result = tutorial.search_tutorial("что-нибудь")

    assert result["found"] is False
    assert result["topics"] == []
    assert "Доступные темы: нет." in result["text"]


def test_search_respects_limits(tutorial_folder):
    long_text = "договор " * 400
    guide = (
        "# Длинная инструкция\n\n"
        "Тема: Длинная тема\n"
        "Ключевые слова: договор\n\n"
        + "\n".join(f"## Раздел {i}\n{long_text}\n" for i in range(1, 7))
    )
    _write(tutorial_folder, "long.md", guide)

    result = tutorial.search_tutorial("договор", max_chars=120, max_sections=2)

    assert result["found"] is True
    assert len(result["sections"]) == 2
    assert len(result["text"]) <= 120
    assert all(len(s["text"]) <= tutorial.MAX_SECTION_CHARS for s in result["sections"])


# ─────────────────────────────────────────────────────────────
# Инструмент tutorial(topic)
# ─────────────────────────────────────────────────────────────

def test_tutorial_tool_returns_ok(tutorial_folder):
    _write(tutorial_folder, "contract.md", GUIDE_CONTRACT)

    result = tutorial.tutorial("договор")

    assert result["ok"] is True
    assert result["data"]["found"] is True
    assert result["data"]["topic"] == "Договор перевозки"

    empty = tutorial.tutorial("")
    assert empty["ok"] is True
    assert empty["data"]["topics"] == ["Договор перевозки"]


def test_tutorial_tool_turns_exception_into_error(monkeypatch, tutorial_folder):
    def broken_search(query=""):
        raise RuntimeError("база недоступна")

    monkeypatch.setattr(tutorial, "search_tutorial", broken_search)

    result = tutorial.tutorial("договор")

    assert result["ok"] is False
    assert "не удалось найти инструкцию" in result["error"]
    assert "RuntimeError" in result["error"]
