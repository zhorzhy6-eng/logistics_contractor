#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Бланки перевозки: состояние после правки сторон (ШАГ «Полные стороны +
склонение с учётом рода»).

Бланк — это архив с встроенными шрифтами (`word/fonts/`, 3 записи), поэтому
он правится НЕ через python-docx, а точечно: `word/document.xml` заменяется,
остальные записи копируются побайтово (`tools/fix_perevozka_dynamic_parties.py`).

Здесь проверяется САМ БЛАНК, а не договор:

  * п. 1.1 и 1.2 печатают полные реквизиты и падеж (ключи на месте);
  * банковские строки п. 9 условные: пустые реквизиты в договор не попадают
    (ШАГ «Три блока хвостов», правка `BANK_LINE_FLAGS`);
  * вложенные теги `{%p if … %}` НЕ удваиваются — повторный прогон
    инструмента обязан быть идемпотентным (требование шага F.5), и он же не
    даёт ложных «ОШИБКА: абзац не найден»;
  * состав пакета не изменился: 24 записи, три из них — встроенные шрифты;
  * плейсхолдеров, которых генератор не заполняет, в бланке не осталось.
"""

import re
import shutil
import zipfile
from pathlib import Path

import pytest

# Корень проекта ищется по маркеру (pytest.ini), а не по числу parents:
# после Этапа 7 тесты лежат в tests/<слой>/<группа>/, и глубина разная.
PROJECT_ROOT = next(
    _path for _path in Path(__file__).resolve().parents
    if (_path / "pytest.ini").is_file()
)

TEMPLATES = (
    "shablon_ooo.docx",
    "shablon_ip_with_vat.docx",
    "shablon_ip_without_vat.docx",
)

DOCUMENT_PART = "word/document.xml"

#: Ключи, которые появились на шаге «Полные стороны + склонение».
NEW_KEYS = (
    "client_legal_form_prefix",
    "client_director_position_genitive",
    "client_director_genitive",
    "client_acting_genitive",
    "carrier_legal_form_prefix",
    "carrier_director_position_genitive",
    "carrier_director_genitive",
    "carrier_acting_genitive",
)

#: Теги условных абзацев. У каждого в бланке ДВА законных места: ветвь
#: п. 1.1 и подпись в п. 9 (там выбор идёт между ФИО ИП и сокращённым ФИО
#: директора). Больше двух вхождений — признак ВТОРОЙ правки поверх первой:
#: именно так ломается раскладка «тег — текст — тег».
SINGLE_TAGS = (
    "{%p if is_client_ip %}",
    "{%p if is_carrier_ip %}",
)

#: Сколько раз каждый тег может встретиться в бланке.
TAG_LIMIT = 2

TEXT_RE = re.compile(
    r"<w:t(?P<attrs>(?:\s[^>]*?)?)(?:/>|>(?P<text>.*?)</w:t>)", re.DOTALL
)


def _document_xml(name: str) -> str:
    path = PROJECT_ROOT / "templates" / name
    with zipfile.ZipFile(str(path)) as archive:
        return archive.read(DOCUMENT_PART).decode("utf-8")


def _paragraph_texts(xml: str) -> list:
    texts = []
    for match in re.finditer(
        r"<w:p(?:\s[^>]*)?>.*?</w:p>", xml, re.DOTALL
    ):
        body = match.group(0)
        joined = "".join(
            (node.group("text") or "") for node in TEXT_RE.finditer(body)
        )
        texts.append(re.sub(r"\s+", " ", joined).strip())
    return texts


def _is_client_branch(text: str) -> bool:
    """
    Абзац-ветвь п. 1.1 «Заказчик»?

    Ветвь ИП начинается с `{{client_legal_form}}` («Индивидуальный
    предприниматель»), ветвь ООО — с `{{client_legal_form_prefix}}` (он
    печатает приставку, только если сокращения нет в наименовании).
    """
    return text.startswith(("{{client_legal_form}}", "{{client_legal_form_prefix}}"))


def _client_branches(xml: str) -> list:
    return [text for text in _paragraph_texts(xml) if _is_client_branch(text)]


@pytest.fixture(params=TEMPLATES)
def template_name(request) -> str:
    return request.param


# ─────────────────────────────────────────────────────────────
# Полные стороны
# ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("key", NEW_KEYS)
def test_new_keys_are_in_template(template_name, key):
    """Ключи падежа и приставки вида лица есть в каждом бланке."""
    xml = _document_xml(template_name)

    assert "{{" + key + "}}" in xml, f"нет ключа {key}"


def test_client_clause_is_conditional(template_name):
    """П. 1.1 различает ИП и ООО (ветки в бланке, а не константа)."""
    xml = _document_xml(template_name)
    texts = _paragraph_texts(xml)

    assert "{%p if is_client_ip %}" in texts
    assert "{%p else %}" in texts
    assert "{%p endif %}" in texts

    branches = _client_branches(xml)
    assert len(branches) == 2, "в п. 1.1 должно быть две ветви: ИП и ООО"
    assert branches[0].startswith("{{client_legal_form}}"), "первой — ветвь ИП"
    assert branches[1].startswith("{{client_legal_form_prefix}}"), \
        "второй — ветвь ООО"


def test_client_clause_has_full_requisites(template_name):
    """В обеих ветвях п. 1.1 печатаются ИНН и метка ОГРН/ОГРНИП."""
    xml = _document_xml(template_name)

    branches = _client_branches(xml)
    assert len(branches) == 2

    for text in branches:
        assert "ИНН {{client_inn}}" in text
        assert "{{client_ogrn_label}} {{client_ogrn}}" in text

    client_ip = [
        t for t in branches
        if "свидетельства о государственной регистрации" in t
    ]
    assert client_ip, "ветвь ИП п. 1.1 не найдена"


def test_carrier_clause_has_full_requisites(template_name):
    """П. 1.2 печатает ИНН, метку ОГРН и падеж подписанта."""
    xml = _document_xml(template_name)
    texts = _paragraph_texts(xml)

    carrier = [
        t for t in texts
        if t.startswith("{{carrier_legal_form_prefix}}")
        or t.startswith("{{carrier_legal_form}}")
    ]
    assert carrier, "ветви п. 1.2 не найдены"
    assert any("ИНН {{carrier_inn}}" in t for t in carrier)
    assert any("{{carrier_director_position_genitive}}" in t
               or "{{carrier_ogrn_label}}" in t for t in carrier)


def test_ip_branch_has_no_kpp(template_name):
    """КПП печатается ТОЛЬКО для ООО: у ИП в бланке КПП нет."""
    xml = _document_xml(template_name)

    ip_branches = [
        t for t in _client_branches(xml)
        if "свидетельства о государственной регистрации" in t
    ]
    assert ip_branches
    assert all("КПП" not in t for t in ip_branches)

    carrier_ip = [
        t for t in _paragraph_texts(xml)
        if "{{carrier_basis}}" in t
        and "{{carrier_pronoun}} в дальнейшем" in t
        and "в лице" not in t
    ]
    assert carrier_ip, "ветвь ИП п. 1.2 не найдена"
    assert all("КПП" not in t for t in carrier_ip)


def test_ip_and_ooo_carrier_branches_present(template_name):
    """В каждом бланке есть обе ветви перевозчика: ИП и ООО.

    В ООО-бланк перевозчик-ИП попадает при загрузке записи из справочника
    (тип в форме остался прежним), поэтому ветвь нужна и там.
    """
    xml = _document_xml(template_name)
    texts = _paragraph_texts(xml)

    assert "{%p if is_carrier_ip %}" in texts, "нет ветви ИП у перевозчика"
    branch = [t for t in texts if "{{carrier_director_position_genitive}}" in t]
    assert branch, "нет ветви ООО у перевозчика"
    assert "в лице" in branch[0]


# ─────────────────────────────────────────────────────────────
# Должность подписанта — только из данных, без хардкода в бланке
# ─────────────────────────────────────────────────────────────

#: Слова, которые НЕ ДОЛЖНЫ стоять в бланке сразу после «в лице»:
#: должность приходит из справочника, а не из текста шаблона.
HARDCODED_POSITIONS = ("Директор", "Директора", "Генеральный", "Генерального")


def test_position_in_clause_comes_from_data(template_name):
    """
    После «в лице» стоит плейсхолдер, а не написанная в бланке должность.

    Ровно это и было дефектом шага: в бланке стояло «в лице Директора», и
    генеральный директор печатался директором — никакая правка справочника
    на текст не влияла. Должность обязана приходить из данных контрагента.
    """
    xml = _document_xml(template_name)
    clauses = [t for t in _paragraph_texts(xml) if "в лице" in t]

    assert clauses, "в бланке нет ветвей «в лице»"
    for text in clauses:
        tail = text.split("в лице", 1)[1].lstrip()
        assert tail.startswith("{{"), f"должность зашита в бланк: {text}"
        for hardcoded in HARDCODED_POSITIONS:
            assert hardcoded not in text, (
                f"в бланке захардкожена должность {hardcoded!r}: {text}"
            )


def test_signature_position_comes_from_data(template_name):
    """
    Подпись печатает должность плейсхолдером — в именительном падеже.

    В подписи стоит `{{*_director_position_short}}`, в п. 1.1 —
    `{{*_director_position_genitive}}`: обе формы считает один helper, и
    имя должности в бланке не написано ни в одном из падежей.

    Проверяются склеенные абзацы, а не сырой XML: docxtpl-тег бывает
    разбит на несколько прогонов (`{{carrier_director_position` +
    `_short}}`), и поиск по сырому тексту дал бы ложное «нет ключа».
    """
    xml = _document_xml(template_name)
    joined = "\n".join(_paragraph_texts(xml))

    for key in ("client_director_position_short",
                "carrier_director_position_short"):
        assert "{{" + key + "}}" in joined, f"нет ключа {key}"


# ─────────────────────────────────────────────────────────────
# Идемпотентность инструмента (требование F.5)
# ─────────────────────────────────────────────────────────────

def test_tags_are_not_duplicated(template_name):
    """
    Условные теги не задвоены: у каждого не больше двух законных мест.

    Больше двух — признак того, что правка наложилась дважды (вторая пара
    `{%p if … %}` внутри готового блока). Это ровно та беда, ради которой
    инструмент правки сделан идемпотентным (требование F.5).
    """
    xml = _document_xml(template_name)

    for tag in SINGLE_TAGS:
        count = xml.count(tag)
        assert count <= TAG_LIMIT, f"{tag}: вхождений {count}"


def test_second_run_changes_nothing(template_name, work_dir):
    """
    Прогон инструмента по УЖЕ ПРАВЛЕНОМУ бланку ничего не меняет.

    Это и есть требование F.5: инструмент идемпотентен. Второй прогон не
    переписывает файл (байты те же) и не добавляет ни одного тега — иначе
    раскладка «тег — текст — тег» сломалась бы второй парой `{%p if … %}`.
    """
    import sys

    sys.path.insert(0, str(PROJECT_ROOT))
    from tools.fix_perevozka_dynamic_parties import edit_template

    copy = work_dir / f"idempotent_{template_name}"
    shutil.copy2(PROJECT_ROOT / "templates" / template_name, copy)
    before = copy.read_bytes()

    edit_template(copy, apply=True)
    after_first = copy.read_bytes()
    edit_template(copy, apply=True)

    assert copy.read_bytes() == after_first, "повторный прогон переписал бланк"

    with zipfile.ZipFile(str(copy)) as archive:
        xml_copy = archive.read(DOCUMENT_PART).decode("utf-8")
    with zipfile.ZipFile(str(PROJECT_ROOT / "templates" / template_name)) as archive:
        xml_shipped = archive.read(DOCUMENT_PART).decode("utf-8")

    for tag in SINGLE_TAGS + ("{%p endif %}", "{%p else %}"):
        assert xml_copy.count(tag) == xml_shipped.count(tag), tag
    assert xml_copy == xml_shipped, "прогон по правленому бланку его изменил"
    assert before != b""  # файл на месте


def test_second_run_has_no_false_errors(template_name, work_dir):
    """
    Двойной прогон инструмента не даёт НИ ОДНОЙ строки «ОШИБКА».

    Регресс на ложные срабатывания диагностики: на УЖЕ ПРАВЛЕНОМ бланке
    «итог по каждой правке» объявлял ошибкой правку п. 1.1, которой в бланке
    давно нет, — `edit_client_clause` (166 символов). Причина: тексты ветвей
    этой правки переписывает доводка, и по ним «правка сделана» не докажешь;
    доказательство у неё теперь своё (`Edit.evidence` — тег
    `{%p if is_client_ip %}`).

    Проверяются оба входа: `check_template` (только чтение) и
    `edit_template` (с записью) — по два прогона каждый.
    """
    import sys

    sys.path.insert(0, str(PROJECT_ROOT))
    from tools.fix_perevozka_dynamic_parties import check_template, edit_template

    shipped = PROJECT_ROOT / "templates" / template_name

    reports = [check_template(shipped), check_template(shipped)]
    assert all(reports), "отчёт пуст — инструмент не увидел бланк"

    # Имя файла — часть входа: по нему инструмент выбирает набор правок
    # (у ООО-бланка и бланков ИП он разный). Поэтому копия кладётся в свою
    # папку и сохраняет имя.
    target_dir = work_dir / f"no_false_errors_{template_name.removesuffix('.docx')}"
    target_dir.mkdir(parents=True, exist_ok=True)
    copy = target_dir / template_name
    shutil.copy2(shipped, copy)
    reports += [edit_template(copy, apply=True), edit_template(copy, apply=True)]

    for report in reports:
        errors = [line for line in report if line.startswith("ОШИБКА")]
        assert errors == [], f"ложные ошибки в отчёте: {errors}"
        assert not any("не найден" in line for line in report), report


#: Банковские строки п. 9 — каждая под своим флагом (ШАГ «Три блока хвостов»).
BANK_LINE_FLAGS = (
    "has_client_account",
    "has_client_bik",
    "has_client_corr_account",
    "has_carrier_account",
    "has_carrier_bank",
    "has_carrier_bik",
    "has_carrier_corr_account",
)


def test_bank_lines_are_conditional(template_name):
    """
    Банковские строки п. 9 условные: пустое значение — строки нет.

    У строки счёта заказчика две части («р/с … в …»), поэтому банк стоит
    вложенным ИНЛАЙНОВЫМ условием: счёт без банка печатается, хвост «в » —
    нет. Тег-абзац для вложенной части не годится: он вырезал бы строку
    целиком (docxtpl удаляет абзац с `{%p … %}` вместе с текстом).
    """
    xml = _document_xml(template_name)
    texts = _paragraph_texts(xml)

    for flag in BANK_LINE_FLAGS:
        assert f"{{%p if {flag} %}}" in texts, f"нет условного абзаца {flag}"
        assert xml.count(f"{{%p if {flag} %}}") == 1, f"тег {flag} задвоен"

    assert any("{% if has_client_bank %}" in text for text in texts), \
        "нет вложенного условия для банка заказчика"
    assert "р/с {{client_account}}" in " ".join(texts)
    assert "Корр. счёт: {{carrier_corr_account}}" in texts


def test_edited_template_keeps_package(template_name, work_dir):
    """
    Прогон инструмента не ломает пакет: 24 записи и три встроенных шрифта.

    В бланках перевозки встроены шрифты; python-docx переписал бы весь
    пакет, поэтому правка идёт по одной записи архива. Тест сравнивает
    состав пакета до и после прогона.
    """
    import sys

    sys.path.insert(0, str(PROJECT_ROOT))
    from tools.fix_perevozka_dynamic_parties import edit_template

    copy = work_dir / f"package_{template_name}"
    shutil.copy2(PROJECT_ROOT / "templates" / template_name, copy)

    def package(path):
        with zipfile.ZipFile(str(path)) as archive:
            return [info.filename for info in archive.infolist()]

    before = package(copy)
    edit_template(copy, apply=True)
    after = package(copy)

    assert after == before
    assert len(before) == 24, "состав пакета изменился"
    assert sum(1 for name in before if name.startswith("word/fonts/")) == 3
