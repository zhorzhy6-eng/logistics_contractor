# -*- coding: utf-8 -*-
"""
Реквизиты организации из текста: проверки форматов и разбор подписей.

Модуль без Qt и без сети: только строки. Задача — вытащить из
произвольного текста (реквизитный блок договора, письмо, таблица Excel)
ИНН, КПП, ОГРН, наименование, адрес, банк, счета, телефон, e-mail и
руководителя так, чтобы в форму не попал мусор.

Главное правило: у каждого поля СВОЯ проверка, а не «первые цифры подряд».
ИНН и ОГРН проверяются по контрольным цифрам, БИК — по формату (9 цифр,
начинается на 04), расчётный и корреспондентский счета — по ключу,
который считается от БИК. Без проверок поле «ИНН» ловило бы номер
договора, а «счёт» — сумму прописью.

Подписи ищутся терпимо: «ИНН», «ИНН/КПП», «ИНН:», «ИНН №» — всё одно.
Если поле не нашлось, оно просто отсутствует в результате: заполнять
форму догадками модуль не имеет права.
"""

import logging
import re
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

from core.utils.text_normalize import normalize_position

# Имя логгера — из списка APP_LOGGERS ("core", "ui", "db", ...): иначе записи
# слоя импорта выпали бы из настройки config/logging_config.py.
logger = logging.getLogger("core.requisites")

#: Поля, которые модуль вообще умеет отдавать (ключи совпадают с полями
#: вкладок «Перевозчик» и «Заказчик», поэтому результат можно отдавать
#: прямо в fill_data без переименований).
FIELD_TITLES = {
    "full_name": "Полное наименование",
    "short_name": "Сокращённое наименование",
    "inn": "ИНН",
    "kpp": "КПП",
    "ogrn": "ОГРН / ОГРНИП",
    "legal_address": "Юридический адрес",
    "director_name": "ФИО руководителя",
    "director_position": "Должность руководителя",
    "phone": "Телефон",
    "email": "E-mail",
    "bik": "БИК",
    "bank_name": "Наименование банка",
    "bank_account": "Расчётный счёт",
    "correspondent_account": "Корр. счёт",
}

# ── Форматы ──────────────────────────────────────────────────

#: Буквенные сокращения организационно-правовых форм, которые встречаются
#: в реальных реквизитах. «ИП» — тоже ОПФ, но без кавычек.
_OPF = r"(?:ООО|ОАО|ЗАО|ПАО|НАО|АО|ИП|МУП|ГУП|ФГУП|АНО|НКО|ТОО)"

_QUOTED_NAME = re.compile(
    rf"(?P<opf>{_OPF})\s*[«\"“](?P<name>[^»\"”\n]{{2,150}})[»\"”]"
)

_LONG_FORM = re.compile(
    r"(?P<form>Общество\s+с\s+ограниченной\s+ответственностью"
    r"|Публичное\s+акционерное\s+общество"
    r"|Акционерное\s+общество"
    r"|Индивидуальный\s+предприниматель)"
    r"\s*[«\"“]?(?P<name>[^»\"”\n,;]{2,150}?)[»\"”]?(?=[,;]|\n|$|\s+ИНН)",
    re.IGNORECASE,
)

_NAME_LABEL = re.compile(
    r"(?:наименование(?:\s+организации)?|организация|контрагент)\s*[:\-—]\s*(?P<value>[^\n]{3,200})",
    re.IGNORECASE,
)

#: Наименование БЕЗ кавычек отдельной строкой: «ПАО Сбербанк», «ООО Ромашка».
#: Только начало строки и только известная ОПФ: иначе «ООО» в середине
#: фразы («поставщик ООО Ромашка пояснил…») превращалось бы в наименование.
_SHORT_NAME_LINE = re.compile(
    r"^\s*(?P<opf>" + _OPF + r")\s+(?P<name>[А-ЯЁA-Z][^\n]{1,80})\s*$",
    re.MULTILINE,
)

_INN_KPP_PAIR = re.compile(
    r"ИНН\s*/\s*КПП\s*[:№]?\s*(?P<inn>\d{10}|\d{12})\s*/\s*(?P<kpp>\d{9})",
    re.IGNORECASE,
)
_INN_LABEL = re.compile(r"ИНН\s*[:№]?\s*(?P<inn>\d{10}|\d{12})", re.IGNORECASE)
_KPP_LABEL = re.compile(r"КПП\s*[:№]?\s*(?P<kpp>\d{9})", re.IGNORECASE)
_OGRN_LABEL = re.compile(
    r"(?:ОГРНИП|ОГРН)\s*[:№]?\s*(?P<ogrn>\d{13}|\d{15})", re.IGNORECASE
)
_BARE_INN = re.compile(r"(?<!\d)(\d{10}|\d{12})(?!\d)")
_BARE_OGRN = re.compile(r"(?<!\d)(\d{13}|\d{15})(?!\d)")

_POST_AND_PERSON = re.compile(
    r"(?P<post>Генеральный\s+директор|Директор|Управляющий|Президент|Руководитель"
    r"|Индивидуальный\s+предприниматель)"
    r"\s*[:\-—]?\s*"
    r"(?P<person>[А-ЯЁ][а-яё\-]+\s+[А-ЯЁ][а-яё\-]+\s+[А-ЯЁ][а-яё\-]+)"
)

_PHONE_LABEL = re.compile(
    r"(?:телефон|тел\.?|моб\.?|контактный\s+телефон)\s*[:№]?\s*"
    r"(?P<phone>[+\d][\d\s\-()]{9,22})",
    re.IGNORECASE,
)
_PHONE = re.compile(
    r"(?<!\d)(?:\+7|8)[\s\-]?\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}(?!\d)"
)
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")

_ADDRESS_LABEL = re.compile(
    r"(?:юридический\s+адрес|адрес\s+места\s+нахождения|место\s+нахождения"
    r"|почтовый\s+адрес|адрес)\s*[:\-—]?\s*(?P<value>[^\n]{0,300})",
    re.IGNORECASE,
)
_ACTUAL_ADDRESS_LABEL = re.compile(
    r"(?:фактический\s+адрес|адрес\s+доставки)\s*[:\-—]?\s*(?P<value>[^\n]{0,300})",
    re.IGNORECASE,
)

#: Начала строк, которые НЕ являются продолжением значения: так адрес,
#: подпись которого осталась без значения, не «съест» строку с ИНН.
_OTHER_LABEL_START = re.compile(
    r"^(?:ИНН|КПП|ОГРН|ОГРНИП|БИК|Тел\b|Телефон|E-?mail|Эл\.\s*почта"
    r"|Р/с|К/с|Расч[её]тн|Корр|Банк|Директор|Генеральный)",
    re.IGNORECASE,
)

_BANK_NAME_LABEL = re.compile(
    r"(?:наименование\s+банка|банк\s+получателя|банк)\s*[:\-—]\s*(?P<value>[^\n]{3,150})",
    re.IGNORECASE,
)
_BANK_NAME_INLINE = re.compile(
    r"\bв\s+(?P<value>(?:ПАО|АО|ОАО|ЗАО|ООО|НАО|АБ|Банк)\s*[«\"“][^»\"”\n]{2,120}[»\"”])"
)

_RS_LABEL = re.compile(
    r"(?:р/с|р\.\s*с\.|расч[её]тн\w*\s+сч[её]т|сч[её]т\s+№)\s*[:\-—]?\s*(?P<num>\d{20})",
    re.IGNORECASE,
)
_KS_LABEL = re.compile(
    r"(?:к/с|к\.\s*с\.|корр\w*\.?\s*(?:сч[её]т)?)\s*[:\-—]?\s*(?P<num>\d{20})",
    re.IGNORECASE,
)

_BIK_LABEL = re.compile(r"БИК\s*[:№]?\s*(?P<bic>\d{9})", re.IGNORECASE)
_BARE_BIC = re.compile(r"(?<!\d)(04\d{7})(?!\d)")

_BARE_ACCOUNT = re.compile(r"(?<!\d)(\d{20})(?!\d)")

#: Веса контрольного ключа счёта (циклические 7-1-3). Один и тот же ряд
#: для расчётного и корреспондентского счёта — различается только префикс.
ACCOUNT_WEIGHTS = (7, 1, 3)


@dataclass
class ExtractedRequisites:
    """
    Результат разбора текста.

    `fields` — только те поля, которые найдены И проверены; `notes` —
    что стоит сказать оператору (счёт не прошёл ключ, наименование не
    найдено и т.п.). В `notes` нет значений реквизитов: это текст для
    диалога, а журнал должен оставаться обезличенным.
    """

    fields: Dict[str, str] = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)

    def get(self, key: str, default: str = "") -> str:
        """Значение поля или default."""
        return self.fields.get(key, default)

    def __bool__(self) -> bool:
        return bool(self.fields)


# ── Проверки форматов ────────────────────────────────────────


def digits_only(value: object) -> str:
    """Только цифры из значения («Корр. счёт № 301018...» → «301018...»)."""
    return re.sub(r"\D", "", str(value or ""))


def inn_is_valid(value: str) -> bool:
    """
    Проверка ИНН по контрольным цифрам.

    10 цифр — организация (одна контрольная), 12 — ИП (две). Алгоритм
    ФНС: сумма цифр на свои веса, остаток от деления на 11, остаток от
    деления на 10.
    """
    inn = digits_only(value)
    if len(inn) == 10:
        weights = (2, 4, 10, 3, 5, 9, 4, 6, 8)
        control = sum(int(d) * w for d, w in zip(inn, weights)) % 11 % 10
        return control == int(inn[9])
    if len(inn) == 12:
        first = (7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
        second = (3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
        check_1 = sum(int(d) * w for d, w in zip(inn, first)) % 11 % 10
        check_2 = sum(int(d) * w for d, w in zip(inn, second)) % 11 % 10
        return check_1 == int(inn[10]) and check_2 == int(inn[11])
    return False


def ogrn_is_valid(value: str) -> bool:
    """Проверка ОГРН (13 цифр) и ОГРНИП (15) по контрольной цифре."""
    ogrn = digits_only(value)
    if len(ogrn) == 13:
        return int(ogrn[:12]) % 11 % 10 == int(ogrn[12])
    if len(ogrn) == 15:
        return int(ogrn[:14]) % 13 % 10 == int(ogrn[14])
    return False


def bic_is_valid(value: str) -> bool:
    """БИК: 9 цифр, российский — начинается на 04."""
    bic = digits_only(value)
    return len(bic) == 9 and bic.startswith("04")


def account_key_is_valid(account: str, bic: str, correspondent: bool = False) -> bool:
    """
    Проверка контрольного ключа счёта по БИК.

    Ключ считается по 23 цифрам: три цифры из БИК + 20 цифр счёта. Для
    расчётного счёта берутся последние три цифры БИК, для
    корреспондентского — «0» и две цифры из середины БИК (4-5-я).
    Проверить нечего, если БИК не передан или неверен: тогда возвращаем
    False, и решение принимает вызывающий код (см. _pick_account).
    """
    acc = digits_only(account)
    bank = digits_only(bic)
    if len(acc) != 20 or not bic_is_valid(bank):
        return False
    prefix = "0" + bank[4:6] if correspondent else bank[6:9]
    total = sum(
        int(digit) * ACCOUNT_WEIGHTS[index % 3]
        for index, digit in enumerate(prefix + acc)
    )
    return total % 10 == 0


def normalize_phone(value: str) -> str:
    """
    Телефон в единый вид «+7 (XXX) XXX-XX-XX».

    Понимает «8 495 ...», «+7 495 ...», «495 ...» (10 цифр). Что не
    сводится к 11 цифрам РФ — пустая строка: в карточку лучше не тащить
    недописанный номер.
    """
    digits = digits_only(value)
    if len(digits) == 11 and digits[0] == "8":
        digits = "7" + digits[1:]
    elif len(digits) == 10:
        digits = "7" + digits
    if len(digits) != 11 or digits[0] != "7":
        return ""
    return (
        f"+7 ({digits[1:4]}) {digits[4:7]}-{digits[7:9]}-{digits[9:11]}"
    )


def short_name_from_full(full_name: str) -> str:
    """
    Сокращённое наименование из полного («Общество с ограниченной
    ответственностью «Х»» → «ООО «Х»»).

    Нужно, когда DaData недоступна: у вкладок есть поле «Сокращённое
    наименование», и оставлять его пустым при загруженных реквизитах
    бессмысленно. Уже сокращённое наименование возвращается как есть.
    """
    text = " ".join(str(full_name or "").split())
    if not text:
        return ""
    replacements = (
        (r"^Общество\s+с\s+ограниченной\s+ответственностью\b", "ООО"),
        (r"^Публичное\s+акционерное\s+общество\b", "ПАО"),
        (r"^Непубличное\s+акционерное\s+общество\b", "НАО"),
        (r"^Акционерное\s+общество\b", "АО"),
        (r"^Индивидуальный\s+предприниматель\b", "ИП"),
    )
    for pattern, short in replacements:
        if re.match(pattern, text, re.IGNORECASE):
            return re.sub(pattern, short, text, count=1, flags=re.IGNORECASE)
    return text


# ── Разбор полей ─────────────────────────────────────────────


def _normalize_text(text: str) -> str:
    """Переводы строк, неразрывные пробелы и «ё» — к обычному виду."""
    value = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    value = value.replace("\u00a0", " ").replace("\u2009", " ")
    return value


def _lines(text: str) -> List[str]:
    return [line.strip() for line in text.split("\n")]


def _clean_value(value: str) -> str:
    """Значение подписи без мусора по краям и склеенных подписей."""
    cleaned = " ".join(str(value or "").split())
    cleaned = cleaned.strip(" .,;:|")
    return cleaned


def _value_after_label(text: str, pattern: re.Pattern,
                       group: str = "value") -> str:
    """
    Значение после подписи: остаток строки, а если он пуст — следующая.

    Так читаются и «Адрес: г. Москва, ...», и двухстрочная вёрстка, где
    подпись на одной строке, а значение — на следующей.
    """
    lines = _lines(text)
    for index, line in enumerate(lines):
        match = pattern.search(line)
        if not match:
            continue
        value = _clean_value(match.group(group))
        if value:
            return value
        # Подпись без значения в этой же строке: берём следующую строку,
        # если она не похожа на новую подпись (нет двоеточия в начале).
        for follow in lines[index + 1:index + 3]:
            follow = _clean_value(follow)
            if not follow or ":" in follow[:20]:
                continue
            if _OTHER_LABEL_START.match(follow):
                continue
            return follow
    return ""


def _pick_name(text: str) -> Tuple[str, str]:
    """Полное и сокращённое наименование (пусто, если не нашли)."""
    lines = _lines(text)
    quoted: List[str] = []
    long_form: List[str] = []

    for line in lines:
        for match in _QUOTED_NAME.finditer(line):
            quoted.append(
                f"{match.group('opf')} «{_clean_value(match.group('name'))}»"
            )
        for match in _LONG_FORM.finditer(line):
            long_form.append(_clean_value(match.group(0)))

    # Длинная форма информативнее: «Общество с ограниченной ...» — это
    # полное наименование ЕГРЮЛ, а «ООО «Х»» может быть подписью письма.
    for candidate in long_form:
        full = _clean_value(candidate)
        if full:
            # ИП: ФИО входит в полное наименование, а сокращённое —
            # «ИП Иванов Иван Иванович» (см. short_name_from_full).
            return full, short_name_from_full(full)

    for candidate in quoted:
        return candidate, candidate

    # Наименование без кавычек отдельной строкой («ПАО Сбербанк»).
    for match in _SHORT_NAME_LINE.finditer(text):
        name = _clean_value(match.group("name"))
        # Строка не должна быть подписью поля: «ИНН», «КПП», «БИК» и т.п.
        if not name or _OTHER_LABEL_START.match(name):
            continue
        full = f"{match.group('opf')} {name}"
        return full, short_name_from_full(full)

    # Подпись «Наименование: ...» — последний шанс.
    label_value = _value_after_label(text, _NAME_LABEL)
    if label_value and re.search(_OPF, label_value, re.IGNORECASE):
        return label_value, short_name_from_full(label_value)
    return "", ""


def _pick_inn_kpp(text: str, notes: List[str]) -> Tuple[str, str]:
    """ИНН и КПП: сначала пара «ИНН/КПП», потом подписи, потом цифры."""
    match = _INN_KPP_PAIR.search(text)
    if match and inn_is_valid(match.group("inn")):
        return match.group("inn"), match.group("kpp")

    inn = ""
    for match in _INN_LABEL.finditer(text):
        if inn_is_valid(match.group("inn")):
            inn = match.group("inn")
            break
    if not inn:
        # Без подписи: ИНН должен пройти контрольные цифры, иначе это не он.
        for match in _BARE_INN.finditer(text):
            if inn_is_valid(match.group(1)):
                inn = match.group(1)
                break
    if not inn:
        notes.append(
            "ИНН в файле не найден — автозаполнение из ЕГРЮЛ не выполнено."
        )

    kpp = ""
    for match in _KPP_LABEL.finditer(text):
        kpp = match.group("kpp")
        break
    if not kpp:
        # КПП рядом с ИНН: `... 7707654321/770701001` без подписи.
        near = re.search(re.escape(inn) + r"\s*/\s*(\d{9})", text) if inn else None
        if near:
            kpp = near.group(1)
    return inn, kpp


def _pick_ogrn(text: str) -> str:
    """ОГРН (13) или ОГРНИП (15) с проверкой контрольной цифры."""
    for match in _OGRN_LABEL.finditer(text):
        if ogrn_is_valid(match.group("ogrn")):
            return match.group("ogrn")
    for match in _BARE_OGRN.finditer(text):
        if ogrn_is_valid(match.group(1)):
            return match.group(1)
    return ""


def _pick_person(text: str) -> Tuple[str, str]:
    """Должность и ФИО руководителя (только именительный падеж)."""
    match = _POST_AND_PERSON.search(text)
    if not match:
        return "", ""
    post = normalize_position(_clean_value(match.group("post")))
    person = _clean_value(match.group("person"))
    return post, person


def _pick_phone(text: str) -> str:
    """Телефон: сначала по подписи, потом по формату номера."""
    match = _PHONE_LABEL.search(text)
    if match:
        phone = normalize_phone(match.group("phone"))
        if phone:
            return phone
    for match in _PHONE.finditer(text):
        phone = normalize_phone(match.group(0))
        if phone:
            return phone
    return ""


def _pick_email(text: str) -> str:
    match = _EMAIL.search(text)
    return match.group(0).strip().lower() if match else ""


def _pick_addresses(text: str) -> Tuple[str, str]:
    """Юридический и фактический адрес."""
    legal = _value_after_label(text, _ADDRESS_LABEL)
    actual = _value_after_label(text, _ACTUAL_ADDRESS_LABEL)
    if actual and actual == legal:
        actual = ""
    return legal, actual


def _pick_bank(text: str) -> Tuple[str, str]:
    """БИК и наименование банка.

    БИК ищется в первую очередь по подписи, затем по формату (9 цифр на
    «04»). Название — по подписи «Банк»/«Банк получателя», затем по
    обороту «в ПАО «Сбербанк»» рядом с расчётным счётом.
    """
    bic = ""
    match = _BIK_LABEL.search(text)
    if match and bic_is_valid(match.group("bic")):
        bic = match.group("bic")
    if not bic:
        for match in _BARE_BIC.finditer(text):
            bic = match.group(1)
            break

    bank_name = ""
    match = _BANK_NAME_LABEL.search(text)
    if match:
        bank_name = _clean_value(match.group("value"))
    if not bank_name:
        match = _BANK_NAME_INLINE.search(text)
        if match:
            bank_name = _clean_value(match.group("value"))
    return bic, bank_name


def _pick_accounts(text: str, bic: str,
                   notes: List[str]) -> Tuple[str, str]:
    """
    Расчётный и корреспондентский счета.

    Порядок: подпись (р/с, к/с) → формат (20 цифр, префикс 301 — корр.).
    Если БИК известен, ключ счёта проверяется; неверный ключ — счёт
    всё равно возвращается (документы бывают с опечаткой), но в `notes`
    попадает просьба проверить. Терять номер из-за одной цифры хуже:
    оператор увидит замечание и поправит.
    """
    bank_account = ""
    match = _RS_LABEL.search(text)
    if match:
        bank_account = match.group("num")

    correspondent = ""
    match = _KS_LABEL.search(text)
    if match:
        correspondent = match.group("num")

    if not bank_account or not correspondent:
        for match in _BARE_ACCOUNT.finditer(text):
            number = match.group(1)
            if number == bank_account or number == correspondent:
                continue
            if number.startswith("301"):
                correspondent = correspondent or number
            else:
                bank_account = bank_account or number

    for number, is_corr, title in (
        (bank_account, False, "Расчётный счёт"),
        (correspondent, True, "Корр. счёт"),
    ):
        if not number or not bic:
            continue
        if not account_key_is_valid(number, bic, correspondent=is_corr):
            notes.append(
                f"{title} не прошёл проверку контрольного ключа по БИК — "
                "проверьте цифры."
            )

    return bank_account, correspondent


# ── Главная функция ──────────────────────────────────────────


def extract_requisites(text: str) -> ExtractedRequisites:
    """
    Разбирает текст и возвращает найденные реквизиты.

    :param text: текст документа целиком
    :return: `ExtractedRequisites` — только проверенные поля и замечания
    """
    value = _normalize_text(text)
    result = ExtractedRequisites()
    if not value.strip():
        result.notes.append("Файл не содержит текста — разбирать нечего.")
        return result

    full_name, short_name = _pick_name(value)
    if full_name:
        result.fields["full_name"] = full_name
        result.fields["short_name"] = short_name or full_name

    inn, kpp = _pick_inn_kpp(value, result.notes)
    if inn:
        result.fields["inn"] = inn
    if kpp:
        result.fields["kpp"] = kpp

    ogrn = _pick_ogrn(value)
    if ogrn:
        result.fields["ogrn"] = ogrn

    legal_address, actual_address = _pick_addresses(value)
    if legal_address:
        result.fields["legal_address"] = legal_address
    if actual_address:
        result.fields["actual_address"] = actual_address

    position, person = _pick_person(value)
    if person:
        result.fields["director_name"] = person
    if position:
        result.fields["director_position"] = position

    phone = _pick_phone(value)
    if phone:
        result.fields["phone"] = phone

    email = _pick_email(value)
    if email:
        result.fields["email"] = email

    bic, bank_name = _pick_bank(value)
    if bic:
        result.fields["bik"] = bic

    bank_account, correspondent = _pick_accounts(value, bic, result.notes)
    if bank_account:
        result.fields["bank_account"] = bank_account
    if correspondent:
        result.fields["correspondent_account"] = correspondent

    if bank_name:
        result.fields["bank_name"] = bank_name

    logger.info(
        "Реквизиты из текста: найдено полей %s из %s",
        len(result.fields), len(FIELD_TITLES),
    )
    logger.debug(
        "Реквизиты из текста: поля — %s",
        ", ".join(sorted(result.fields)) or "нет",
    )
    return result
