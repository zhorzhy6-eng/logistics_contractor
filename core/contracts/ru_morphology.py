#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Русская морфология для бланков: род ФИО, падеж должности и ФИО.

Зачем отдельный модуль
----------------------
Шаблоны договоров печатают сторону в косвенном падеже и в нужном роде:

  * п. 1.1 / 1.2 — «в лице директора Ахмедова Тимура Артуровича,
    действующего на основании Устава» (у женщины-директора —
    «действующей», у ИП — «именуемая» / «именуемый»);
  * у заказчика-ИП директора нет вовсе, и ФИО в п. 1.1 не печатается.

Раньше бланки печатали ИМЕНИТЕЛЬНЫЙ падеж и жёстко мужской род
(«в лице Генеральный директор Ахмедов Тимур Артурович, действующего»).
Падеж и род считает генератор — в одном месте, а не в трёх бланках;
здесь лежит сама морфология, без Qt, без docx и без доступа к базе,
поэтому её можно проверить тестами отдельно от документов.

Морфологического словаря (pymorphy) в проекте нет и не добавляется:
правила построены на окончаниях. Это не академическая морфология, а
рабочий инструмент для должностей и ФИО из справочника. Если правило
не подходит к конкретной фамилии — фамилия остаётся как есть: пусть
в договоре будет именительный падеж, чем испорченная фамилия.

Регистр должности нормализуется здесь же, ПЕРЕД склонением
(`core/text_normalize.py`): справочник и DaData отдают «ДИРЕКТОР», а
бланк не должен печатать «ДИРЕКТОРА». Это последний барьер — если капс
проскочил из справочника, в договор всё равно уйдёт «Директора».

Должность в договоре стоит в разных падежах, поэтому склонение живёт
здесь ОДНИМ helper'ом (шаг «должность подписанта»):

  * `decline_position(должность, падеж)` — любая из шести форм;
  * `position_forms(должность)` — все шесть сразу (`PositionForms`:
    nominative / genitive / dative / accusative / instrumental /
    prepositional);
  * `nominative_position` — подпись («Генеральный директор ________»),
    `genitive_position` — «в лице Генерального директора …».

Правила построены на окончаниях, поэтому «Генеральный директор»,
«Директор», «Индивидуальный предприниматель» и «Президент» склоняются
одинаково и без словаря; helper НИКОГДА не добавляет «Генеральный» от
себя — двойной титул возможен только из данных, и он схлопывается.
"""

from dataclasses import dataclass
from typing import List, Optional

from core.text_normalize import normalize_position as _normalize_position

__all__ = [
    "detect_gender",
    "pronoun_by_gender",
    "acting_by_gender",
    "POSITION_CASES",
    "PositionForms",
    "position_forms",
    "decline_position",
    "nominative_position",
    "genitive_position",
    "dative_position",
    "accusative_position",
    "instrumental_position",
    "prepositional_position",
    "genitive_fio",
]

#: Приставки вида лица, которые справочник хранит вместе с ФИО
#: («Индивидуальный предприниматель Добросоцкий А.Н.»). Порядок важен:
#: длинная приставка проверяется первой, иначе от «ИП » остался бы хвост.
IP_PREFIXES = ("Индивидуальный предприниматель ", "ИП ")

#: Окончания женских отчеств.
FEMALE_PATRONYMIC_ENDINGS = ("овна", "евна", "ична", "инична")

#: Окончания фамилий, которые НЕ склоняются ни у мужчин, ни у женщин:
#: украинские (-ко, -енко, -ук, -юк), русские (-их, -ых), армянские (-ян),
#: грузинские (-швили, -дзе), а также фамилии на -аго/-яго.
#: Проверяются от длинных к коротким.
NON_INFLECTED_SURNAME_ENDINGS = (
    "енко", "швили", "инична", "дзе", "аго", "яго",
    "ко", "их", "ых", "ян", "ук", "юк",
)

#: Падежные окончания отчеств: (что менять, на что менять).
PATRONYMIC_ENDINGS = (
    ("инична", "иничны"),
    ("овна", "овны"),
    ("евна", "евны"),
    ("ична", "ичны"),
    ("ович", "овича"),
    ("евич", "евича"),
)


def strip_ip_prefix(full_name: str) -> str:
    """
    ФИО без приставки «ИП » / «Индивидуальный предприниматель ».

    Приставка — не часть имени, а вид лица; в бланке её печатает
    отдельный плейсхолдер ({{*_legal_form}}).
    """
    text = str(full_name or "").strip()
    lowered = text.lower()
    for prefix in IP_PREFIXES:
        if lowered.startswith(prefix.lower()):
            return text[len(prefix):].strip()
    return text


def detect_gender(full_name: str) -> str:
    """
    Пол по отчеству: «-овна/-евна/-ична/-инична» → female, иначе male.

    Отчество — третье слово ФИО. Приставка «ИП » и «Индивидуальный
    предприниматель » снимается до разбора: у ИП в справочнике
    наименование лежит целиком, и по номеру слова род тогда не
    угадывается.

    Отчества нет (или слов меньше трёх) → male: это форма по умолчанию
    в бланке. Пустая строка → male.
    """
    parts = strip_ip_prefix(full_name).split()
    if len(parts) >= 3:
        patronymic = parts[2].lower()
        if patronymic.endswith(FEMALE_PATRONYMIC_ENDINGS):
            return "female"
    return "male"


def pronoun_by_gender(gender: str) -> str:
    """
    Причастие «именуемый» / «именуемая» / «именуемое».

    У ООО — «именуемое» (средний род, организация), у ИП — по полу ФИО.
    Незнакомый пол → «именуемое» (нейтральная форма).
    """
    return {
        "male": "именуемый",
        "female": "именуемая",
    }.get(gender, "именуемое")


def acting_by_gender(gender: str) -> str:
    """
    Причастие «действующий» / «действующая» / «действующее».

    У ИП (действует сам) — по полу ФИО; у ООО — «действующее».
    Незнакомый пол → «действующее».
    """
    return {
        "male": "действующий",
        "female": "действующая",
    }.get(gender, "действующее")


# ─────────────────────────────────────────────────────────────
# Склонение должности
# ─────────────────────────────────────────────────────────────

#: Падежи, в которых проект умеет печатать должность. Ключи — английские
#: (они же — имена свойств `PositionForms` и ключи `as_dict()`); кириллица
#: принимается как синоним, чтобы вызывающий код мог писать по-русски.
POSITION_CASES = (
    "nominative",
    "genitive",
    "dative",
    "accusative",
    "instrumental",
    "prepositional",
)

#: Синонимы падежей: полные английские, короткие и русские.
CASE_ALIASES = {
    "nominative": "nominative", "nom": "nominative", "именительный": "nominative",
    "им": "nominative",
    "genitive": "genitive", "gen": "genitive", "родительный": "genitive",
    "род": "genitive",
    "dative": "dative", "dat": "dative", "дательный": "dative",
    "дат": "dative",
    "accusative": "accusative", "acc": "accusative",
    "vin": "accusative", "винительный": "accusative", "вин": "accusative",
    "instrumental": "instrumental", "ins": "instrumental", "inst": "instrumental",
    "творительный": "instrumental", "тв": "instrumental",
    "prepositional": "prepositional", "pre": "prepositional",
    "prep": "prepositional", "предложный": "prepositional", "пр": "prepositional",
}

#: Окончания прилагательных мужского рода твёрдой основы («-ый/-ой»)
#: и мягкой («-ий») по падежам.
ADJECTIVE_HARD_ENDINGS = {
    "genitive": "ого", "dative": "ому", "accusative": "ого",
    "instrumental": "ым", "prepositional": "ом",
}
ADJECTIVE_SOFT_ENDINGS = {
    "genitive": "его", "dative": "ему", "accusative": "его",
    "instrumental": "им", "prepositional": "ем",
}
#: Прилагательное женского рода: «-ая» → «-ой», «-яя» → «-ей».
ADJECTIVE_FEMALE_ENDINGS = {
    "genitive": "ой", "dative": "ой", "accusative": "ую",
    "instrumental": "ой", "prepositional": "ой",
}
ADJECTIVE_FEMALE_SOFT_ENDINGS = {
    "genitive": "ей", "dative": "ей", "accusative": "юю",
    "instrumental": "ей", "prepositional": "ей",
}
#: Прилагательное среднего рода: «-ое» → «-ого», «-ее» → «-его».
ADJECTIVE_NEUTER_ENDINGS = {
    "genitive": "ого", "dative": "ому", "accusative": "ое",
    "instrumental": "ым", "prepositional": "ом",
}
ADJECTIVE_NEUTER_SOFT_ENDINGS = {
    "genitive": "его", "dative": "ему", "accusative": "ее",
    "instrumental": "им", "prepositional": "ем",
}

#: Окончания существительного мужского рода по падежам: на согласную,
#: на «-ь»/«-й». Винительный совпадает с родительным — должность всегда
#: одушевлённая («в лице директора», а не «в лице директор»).
NOUN_CONSONANT_ENDINGS = {
    "genitive": "а", "dative": "у", "accusative": "а",
    "instrumental": "ом", "prepositional": "е",
}
NOUN_SOFT_ENDINGS = {
    "genitive": "я", "dative": "ю", "accusative": "я",
    "instrumental": "ем", "prepositional": "е",
}

#: Окончания, по которым слово считается уже стоящим в косвенном падеже
#: (при снятии лишнего дубля титула). От длинных к коротким.
_OBLIQUE_SUFFIXES = (
    "ого", "ому", "ыми", "ами", "ями", "его", "ему", "ими",
    "ым", "им", "ом", "ем", "ах", "ях", "ая", "яя", "ое", "ее", "ую", "юю",
    "ей", "ой", "ый", "ий", "ов", "ев", "а", "я", "у", "ю", "е", "и", "ы",
    "ь", "й",
)

#: Гласные, на которые оканчиваются формы косвенных падежей: слово с таким
#: окончанием второй раз не склоняется (иначе «директораа»).
_VOWEL_ENDINGS = "аеёиоуыэюяй"


@dataclass(frozen=True)
class PositionForms:
    """
    Все шесть падежей одной должности.

    Считаются ОДИН раз и от одного нормализованного написания, поэтому
    именительный и косвенные падежи не могут разойтись по регистру:
    «ГЕНЕРАЛЬНЫЙ ДИРЕКТОР» из справочника даст и «Генеральный директор»,
    и «Генерального директора».

    Атрибуты называются по падежам (`genitive`, `dative`, …);
    `by_case("gen")` и `as_dict()` — те же значения по имени падежа,
    чтобы вызывающему коду не приходилось знать имена атрибутов.
    """

    nominative: str
    genitive: str
    dative: str
    accusative: str
    instrumental: str
    prepositional: str

    def by_case(self, case: str) -> str:
        """Значение по имени падежа (см. POSITION_CASES и синонимы)."""
        name = _normalize_case(case)
        return str(getattr(self, name))

    def as_dict(self) -> dict:
        """{падеж: значение} — удобно положить в контекст шаблона."""
        return {name: str(getattr(self, name)) for name in POSITION_CASES}


def position_forms(position: str) -> PositionForms:
    """
    Все падежи должности одним объектом.

    «Генеральный директор» → nominative «Генеральный директор»,
    genitive «Генерального директора», dative «Генеральному директору»,
    accusative «Генерального директора», instrumental «Генеральным
    директором», prepositional «Генеральном директоре».

    Пустая должность → все падежи пустые (в бланке не появится «None»
    и лишнего пробела).
    """
    return PositionForms(
        nominative=nominative_position(position),
        genitive=decline_position(position, "genitive"),
        dative=decline_position(position, "dative"),
        accusative=decline_position(position, "accusative"),
        instrumental=decline_position(position, "instrumental"),
        prepositional=decline_position(position, "prepositional"),
    )


def decline_position(position: str, case: str = "genitive") -> str:
    """
    Должность в нужном падеже: `decline_position("Директор", "gen")` →
    «Директора».

    Единая точка склонения для всех бланков. В договоре должность стоит
    в двух падежах: «в лице Генерального директора Иванова Ивана
    Ивановича» (родительный) и «Генеральный директор ________» в подписи
    (именительный). Падеж считает генератор — в одном месте, а не пять
    бланков по-своему.

    Правила — по окончаниям, морфологического словаря в проекте нет:
      - прилагательное: «-ый/-ой» → «-ого/-ому/-ым/-ом», «-ий» →
        «-его/-ему/-им/-ем», «-ая/-яя» → «-ой/-ей/…», «-ое/-ее» →
        «-ого/-его/…»;
      - субстантивированное прилагательное на «-щий» («Управляющий»,
        «Заведующий»): «-щего/-щему/-щим/-щем» — проверяется ДО общего
        правила «-ий», иначе вышло бы «Управляющого»;
      - существительное мужского рода на согласную получает «-а/-у/…»:
        «директор» → «директора/директору/директором/директоре»;
      - на «-ь» и «-й»: «предприниматель» → «предпринимателя/…»;
      - «ИП» и другие сокращения (только заглавные) не меняются;
      - слово с гласной на конце («директора», «предпринимателя») не
        трогается: это либо другой род, либо уже косвенный падеж — иначе
        получилось бы «директораа»;
      - падеж несёт последнее слово должности; прилагательные перед ним
        склоняются все. Известное ограничение: «Заместитель директора»
        останется как есть (правило проекта, закреплённое тестами);
      - капс и «по-заголовочному» набранная должность сначала приводятся
        к обычному регистру: у справочника и DaData капс — формат
        источника, а в договоре нужно «Директора», не «ДИРЕКТОРА»;
      - двойной титул из данных («Генеральный генеральный директор»)
        схлопывается: helper никогда не ДОБАВЛЯЕТ «Генеральный» от себя,
        поэтому «Генерального Генерального директора» получиться не может.

    Неизвестный падеж — ValueError (опечатка в имени падежа не должна
    молча печатать в договоре не тот падеж).
    """
    name = _normalize_case(case)
    text = _prepare_position(position)
    if not text or name == "nominative":
        return text

    words = text.split()
    last_index = len(words) - 1
    converted: List[str] = []
    for index, word in enumerate(words):
        adjective = _adjective_form(word, name)
        if adjective is not None:
            converted.append(adjective)
            continue
        if index == last_index:
            converted.append(_noun_form(word, name))
        else:
            converted.append(word)
    return " ".join(converted)


def nominative_position(position: str) -> str:
    """
    Именительный падеж должности — то, как подписант назван в подписи.

    Отличается от исходного значения двумя правками (`_prepare_position`):
    капс приводится к обычному регистру, двойной титул схлопывается. Всё
    остальное печатается как в справочнике: «Генеральный директор»,
    «Директор», «Индивидуальный предприниматель», «Президент».
    """
    return _prepare_position(position)


def genitive_position(position: str) -> str:
    """Родительный падеж: «в лице Генерального директора …»."""
    return decline_position(position, "genitive")


def dative_position(position: str) -> str:
    """Дательный падеж: «Генеральному директору …»."""
    return decline_position(position, "dative")


def accusative_position(position: str) -> str:
    """Винительный падеж: «на Генерального директора …»."""
    return decline_position(position, "accusative")


def instrumental_position(position: str) -> str:
    """Творительный падеж: «подписано Генеральным директором …»."""
    return decline_position(position, "instrumental")


def prepositional_position(position: str) -> str:
    """Предложный падеж: «о Генеральном директоре …»."""
    return decline_position(position, "prepositional")


def _normalize_case(case: str) -> str:
    """Имя падежа по синониму; неизвестное — ValueError со списком."""
    key = str(case or "").strip().lower()
    name = CASE_ALIASES.get(key)
    if name is None:
        raise ValueError(
            f"Неизвестный падеж должности: {case!r}; "
            f"допустимо: {', '.join(POSITION_CASES)} "
            f"(или кратко: {', '.join(sorted(CASE_ALIASES))})"
        )
    return name


def _prepare_position(position: str) -> str:
    """
    Должность перед печатью: регистр, пробелы, двойной титул.

    Один барьер для всех падежей: если подготовка стоит внутри каждого
    падежа, «Генерального Директора» и «Генеральный Директор» разойдутся
    по написанию в одном документе.
    """
    text = _normalize_position(position)
    if not text:
        return ""
    return _collapse_duplicate_title(_lowercase_title_tail(text))


def _lowercase_title_tail(text: str) -> str:
    """
    «Генеральный Директор» → «Генеральный директор».

    Должность — не имя собственное: со строчной пишется всё, кроме первого
    слова. Правится ТОЛЬКО значение, у которого каждое слово набрано с
    заглавной буквы: это формат ввода, а не признак имени в должности.

    Стоп-сигналы (значение остаётся как есть):
      - кавычки — внутри стоит наименование, его регистр не наш;
      - сокращения из заглавных («ИП», «ГК») — их регистр смысловой.
    """
    if any(char in text for char in "\"«»"):
        return text

    words = text.split()
    if len(words) < 2:
        return text

    for word in words:
        if not word[:1].isalpha():
            continue
        if word.isupper():
            return text              # сокращение: регистр смысловой
        if not word[:1].isupper():
            return text              # уже нормальный регистр

    return " ".join([words[0]] + [word.lower() for word in words[1:]])


def _collapse_duplicate_title(text: str) -> str:
    """
    Двойной титул в данных → одинарный.

    «Генеральный генеральный директор» и «Генерального Генеральный
    директор» в договоре недопустимы. Helper никогда не добавляет
    «Генеральный» от себя (анти-цель шага), поэтому единственный источник
    дубля — сами данные; здесь он и снимается: повтор снимается и при
    совпадении слов, и при совпадении корней в разных падежах
    («Генерального» / «Генеральный»), и для повторённой пары слов.
    """
    words = text.split()
    if len(words) < 2:
        return text

    unique: List[str] = [words[0]]
    for word in words[1:]:
        if _same_word(unique[-1], word):
            # Из двух форм одного слова остаётся именительная: иначе из
            # «Генерального Генеральный директор» вышло бы «Генерального
            # директор» — не именительный падеж для подписи.
            if _is_nominative_form(word) and not _is_nominative_form(unique[-1]):
                unique[-1] = word
            continue
        unique.append(word)

    for size in (3, 2):
        if len(unique) >= 2 * size:
            head = [word.lower() for word in unique[:size]]
            tail = [word.lower() for word in unique[size:2 * size]]
            if head == tail:
                return " ".join(unique[:size] + unique[2 * size:])

    return " ".join(unique)


def _same_word(first: str, second: str) -> bool:
    """Одно и то же слово (возможно, в разных падежных формах)."""
    if first.lower() == second.lower():
        return True
    stem_first, stem_second = _word_stem(first), _word_stem(second)
    return len(stem_first) >= 4 and stem_first == stem_second


def _is_nominative_form(word: str) -> bool:
    """
    Слово похоже на именительный падеж.

    Прилагательное на «-ый/-ий/-ой» и существительное на согласную, «-ь»
    или «-й» — именительный; слово с гласной на конце («директора»,
    «генерального») — косвенный падеж.
    """
    lower = word.lower()
    if lower.endswith(("ый", "ий", "ой")):
        return True
    if not lower:
        return True
    return lower[-1].isalpha() and lower[-1] not in _VOWEL_ENDINGS


def _word_stem(word: str) -> str:
    """Основа слова: «Генерального» и «Генеральный» → «генеральн»."""
    lower = word.lower()
    for suffix in _OBLIQUE_SUFFIXES:
        if lower.endswith(suffix) and len(lower) - len(suffix) >= 4:
            return lower[: -len(suffix)]
    return lower


def _adjective_form(word: str, case: str) -> Optional[str]:
    """
    Слово-прилагательное в нужном падеже или None.

    Прилагательное и существительное склоняются по разным правилам,
    поэтому решение принимается по окончанию, а не по части речи:
    разбирать должность морфологически здесь нечем, и словарь должностей
    — такая же догадка, только длиннее.
    """
    lower = word.lower()

    # Субстантивированное прилагательное на «-щий» («Управляющий»,
    # «Заведующий»). Проверяется ДО общего правила «-ий → -ого».
    if lower.endswith("щий") and len(word) > 3:
        return word[:-2] + ADJECTIVE_SOFT_ENDINGS[case]

    for ending in ("ый", "ий", "ой"):
        if lower.endswith(ending) and len(word) > len(ending):
            endings = (
                ADJECTIVE_SOFT_ENDINGS if ending == "ий" else ADJECTIVE_HARD_ENDINGS
            )
            return word[: -len(ending)] + endings[case]

    if lower.endswith("ая") and len(word) > 2:
        return word[:-2] + ADJECTIVE_FEMALE_ENDINGS[case]
    if lower.endswith("яя") and len(word) > 2:
        return word[:-2] + ADJECTIVE_FEMALE_SOFT_ENDINGS[case]
    if lower.endswith("ое") and len(word) > 2:
        return word[:-2] + ADJECTIVE_NEUTER_ENDINGS[case]
    if lower.endswith("ее") and len(word) > 2:
        return word[:-2] + ADJECTIVE_NEUTER_SOFT_ENDINGS[case]

    return None


def _noun_form(word: str, case: str) -> str:
    """Существительное-«голова» должности в нужном падеже."""
    lower = word.lower()

    # Сокращения («ИП», «ООО») не склоняются: у них нет падежа.
    if word.isupper():
        return word

    if lower.endswith("ь") and len(word) > 1:
        return word[:-1] + NOUN_SOFT_ENDINGS[case]
    if lower.endswith("й") and len(word) > 1:
        return word[:-1] + NOUN_SOFT_ENDINGS[case]

    # Мужской род на согласную: «директор» → «директора».
    if lower[-1].isalpha() and lower[-1] not in _VOWEL_ENDINGS:
        return word + NOUN_CONSONANT_ENDINGS[case]

    # Гласная на конце — не мужской род либо уже косвенный падеж.
    return word


# ─────────────────────────────────────────────────────────────
# Склонение ФИО
# ─────────────────────────────────────────────────────────────

def genitive_fio(full_name: str, gender: str = "") -> str:
    """
    ФИО в родительном падеже: «Ахмедов Тимур Артурович» →
    «Ахмедова Тимура Артуровича».

    Разбор по словам: 3 слова — фамилия, имя, отчество; 2 слова —
    фамилия и имя (отчества нет); 1 слово — только фамилия. Пустая
    строка → пустая строка (в бланке не появится «None» и лишнего
    пробела).

    Род берётся из аргумента, а если он не передан — определяется по
    отчеству (`detect_gender`): фамилия и имя склоняются по-разному у
    мужчин и женщин («Иванова Мария» → «Ивановой Марии», но «Иванов
    Пётр» → «Иванова Петра»).

    Род не угадывается (одно слово, отчества нет) — склоняется только
    то, что можно склонить однозначно: «Шевченко» останется
    «Шевченко», а имя на «-а» — «Елены».
    """
    text = strip_ip_prefix(full_name)
    if not text:
        return ""

    parts = text.split()
    if not gender:
        gender = detect_gender(text)

    surname, name, patronymic = _split_fio(parts)

    result: List[str] = []
    if surname:
        result.append(_genitive_surname(surname, gender))
    if name:
        result.append(_genitive_name(name, gender, has_patronymic=bool(patronymic)))
    if patronymic:
        result.append(_genitive_patronymic(patronymic))

    # Хвост ФИО (четвёртое и дальше слово) остаётся как есть: это не имя,
    # а пометка из справочника, и склонять её нельзя.
    if len(parts) > 3:
        result.extend(parts[3:])

    return " ".join(result).strip()


def _split_fio(parts: List[str]):
    """Фамилия, имя, отчество из слов ФИО (отчества может не быть)."""
    surname = parts[0] if parts else ""
    name = parts[1] if len(parts) > 1 else ""
    patronymic = parts[2] if len(parts) > 2 else ""
    return surname, name, patronymic


def _genitive_surname(surname: str, gender: str) -> str:
    """
    Фамилия в родительном падеже.

    Дефисные фамилии склоняются ПО ЧАСТЯМ («Иванов-Петров» →
    «Иванова-Петрова»): это две фамилии, и обе подчиняются одним и тем
    же правилам. Несклоняемые фамилии (см.
    NON_INFLECTED_SURNAME_ENDINGS) возвращаются как есть — у мужчин и у
    женщин одинаково.
    """
    if "-" in surname:
        return "-".join(
            _genitive_surname(part, gender) for part in surname.split("-")
        )

    lower = surname.lower()

    # Несклоняемые: Шевченко, Долгих, Кучук, Швили.
    for ending in NON_INFLECTED_SURNAME_ENDINGS:
        if lower.endswith(ending) and len(surname) > len(ending):
            return surname

    # Женские фамилии на «-ова/-ева/-ёва/-ина/-ына» → «-овой/-евой/…».
    # Проверяются ПЕРВЫМИ: окончание «-ова» длиннее, чем «-ов», и без
    # этого «Иванова» превратилась бы в «Ивановаа».
    if gender == "female":
        for ending in ("ова", "ева", "ёва", "ына", "ина"):
            if lower.endswith(ending):
                return surname[:-1] + "ой"

    # Мужские фамилии на «-ов/-ев/-ёв/-ин/-ын» → «-ова/-ева/-ёва/-ина».
    for ending in ("ов", "ев", "ёв", "ын", "ин"):
        if lower.endswith(ending):
            return surname + "а"

    # «-ский/-цкий/-ская/-цкая» → «-ского/-цкого/-ской/-цкой».
    if lower.endswith("ский") or lower.endswith("цкий"):
        return surname[:-2] + "ого"
    if lower.endswith("ская") or lower.endswith("цкая"):
        return surname[:-2] + "ой"

    # Фамилии на «-ая/-яя» (Красная, Синяя) → «-ой/-ей». Проверяются ДО
    # общего правила «гласная + а»: «Красная» — не «Краснаы».
    if lower.endswith("ая") and len(surname) > 3:
        return surname[:-2] + "ой"
    if lower.endswith("яя") and len(surname) > 3:
        return surname[:-2] + "ей"

    # Фамилия на гласную (кроме «-ая/-яя»): «Гоголь» → «Гоголя»,
    # «Ковалевская» уже обработана выше, «Дюма» у мужчины → «Дюмы» —
    # так же, как имя: после «г/к/х» пишется «-и», а не «-ы».
    if lower.endswith("а") and len(surname) > 1:
        return surname[:-1] + ("и" if lower[-2] in "гкх" else "ы")
    if lower.endswith("я") and len(surname) > 1:
        return surname[:-1] + "и"
    if lower.endswith("ь") and len(surname) > 1:
        return surname[:-1] + "я"

    # Мужская фамилия на согласную: «Пестряев» сюда не попадает
    # (сработало правило «-ев» выше), а «Смит» → «Смита».
    if gender == "male" and surname[-1].isalpha() \
            and surname[-1].lower() not in "аеёиоуыэюяйь":
        return surname + "а"

    return surname


def _genitive_name(name: str, gender: str, has_patronymic: bool = False) -> str:
    """
    Имя в родительном падеже.

    Правила: «-й» → «-я» (Андрей → Андрея), «-ь» → «-я» (Игорь → Игоря),
    «-ия» → «-ии» (Мария → Марии, Илья → Ильи), «-а» → «-ы» (Анна →
    Анны), после «г/к/х» — «-и» (Ольга → Ольги), «-я» → «-и» (Софья →
    Софьи), мужское на согласную → «+а» (Тимур → Тимура).

    Имя на «-ия» у МУЖЧИНЫ (Илия, Захария) склоняется так же, как
    женское, поэтому здесь нужен род: без отчества и без явного рода
    имя на «-ия» остаётся как есть.
    """
    lower = name.lower()

    if lower.endswith("ия"):
        # «Мария» → «Марии». Род неизвестен и отчества нет — не гадаем.
        if gender == "female" or has_patronymic:
            return name[:-1] + "и"
        return name

    # Мягкий знак и «й» — до гласных: «Игорь» → «Игоря», «Андрей» →
    # «Андрея» (окончание «-ей» здесь не при чём).
    if lower.endswith("ь"):
        return name[:-1] + "я"
    if lower.endswith("й"):
        return name[:-1] + "я"

    if lower.endswith("а"):
        return name[:-1] + ("и" if lower[-2] in "гкх" else "ы")
    if lower.endswith("я"):
        return name[:-1] + "и"

    # Мужское имя на согласную: «Тимур» → «Тимура».
    if gender == "male" and name[-1].isalpha() \
            and name[-1].lower() not in "аеёиоуыэюяйь":
        return name + "а"

    return name


def _genitive_patronymic(patronymic: str) -> str:
    """
    Отчество в родительном падеже: «-ович» → «-овича», «-овна» → «-овны».

    Отчество — самое надёжное слово ФИО: у него закрытый список
    окончаний, и правило срабатывает всегда, кроме экзотики. Незнакомое
    окончание («-ич» без «ов/ев») тоже обрабатывается.
    """
    lower = patronymic.lower()
    for ending, replacement in PATRONYMIC_ENDINGS:
        if lower.endswith(ending):
            return patronymic[: -len(ending)] + replacement

    if lower.endswith("ич"):
        return patronymic + "а"

    return patronymic
