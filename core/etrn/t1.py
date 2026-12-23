#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Титул грузоотправителя (Т1) электронной транспортной накладной.

Собирает XML файла обмена ``ON_TRNACLGROT`` версии 5.01 из данных заявки.
Модуль — ядро: ни Qt, ни базы, ни сети; на входе словарь, на выходе байты
XML. Окно и слой базы только готовят словарь и складывают файл.

Схема данных
------------
Ключи верхнего уровня (все, кроме ``document``, необязательны — блок
попадает в файл, только если он заполнен):

``document``
    number, date, order_number, order_date, sod_oper, created_at
``sender``     — грузоотправитель (``СвГО``), дополнительно ``is_expeditor``
``customer``   — заказчик перевозки (``СвЗак``)
``consignee``  — грузополучатель (``СвГП``)
``carrier``    — перевозчик (``СвПер``)
``driver``     — водитель (``СвВодит``)
``vehicle``    — транспортное средство (``СвТС/ТС``)
``trailer``    — прицеп (``СвТС/Прицеп``)
``cargo``      — груз (``СвГруз``)
``loading``    — погрузка (``СвПогруз``)
``signer``     — подписант (``Подписант``)
``additional_recipients`` — список ``ИдПолИной`` (0..n)

Участник (``sender``/``customer``/``consignee``/``carrier``)::

    {"name", "inn", "kpp", "ogrn", "entity_type": "ООО"|"ИП",
     "phone", "email", "id",
     "address": {"postal_code", "region_code", "region", "area", "city",
                 "settlement", "street", "house", "block", "flat",
                 "fias_id", "text", "coords"}}

Если структура адреса заполнена, пишется ``АдрРФ``; если известна только
строка адреса — ``АдрИнф`` (код страны 643 + текст). Так файл собирается
и на старых записях справочника, и на обогащённых через DaData.

Оформление блоков проверено по образцу Контура: у грузоотправителя,
грузополучателя и заказчика реквизиты лежат внутри ``РекИдентX``, а у
перевозчика обёртки нет — ``ИдСв`` идёт прямо в ``СвПер``. Это не
симметрия ради симметрии: схема принимает только такой вид.

Чего модуль не делает
---------------------
Не подписывает и не отправляет: файл уходит в кабинет оператора ИС ЭПД
вручную, подпись ставится там. Криптографии здесь нет намеренно.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional
from xml.etree import ElementTree as ET

from core.etrn.format import watchers_for_cargo
from core.etrn.requisites import inn_problems, kpp_is_valid, ogrn_problems
from core.etrn.format import (
    COUNTRY_CODE,
    DEFAULT_CARGO_STATE,
    DEFAULT_LEASE_DOC,
    OWNERSHIP_WITH_DOCUMENT,
    DEFAULT_MASS_METHOD,
    DEFAULT_OWNER_TYPE,
    DEFAULT_PACKAGING,
    DEFAULT_TARE,
    DEFAULT_TIMEZONE,
    DEFAULT_TRAILER_TYPE,
    DEFAULT_VEHICLE_TYPE,
    FILE_PREFIX,
    format_plate,
    GO_EXPEDITOR,
    GO_SHIPPER,
    KND,
    MARK_ABSENT,
    MATCH_NO,
    MATCH_YES,
    OPERATOR_CODE_DEFAULT,
    PRIZN_FAKT,
    SIGNER_STATUS_ORG,
    SOD_OPER,
    VERSION_FORM,
    EtrnDataError,
    clean_ip_name,
    digits,
    format_date,
    format_datetime,
    format_money,
    parse_geo_point,
    person_attr,
    text,
)

#: Имя файла схемы внутри проекта (валидация идёт по ней).
#: Актуальная схема формата Т1. По справочнику периодов применения форматов
#: ФНС схема ..._01 не применяется с 06.02.2025, действует ..._02
#: (применяется с 01.06.2023). Файл лежит в data/etrn/xsd.
XSD_FILENAME = "ON_TRNACLGROT_1_973_01_05_01_02.xsd"

#: Версия схемы для отчётов и логов (последние два разряда имени файла).
XSD_SCHEMA_VERSION = "01_05_01_02"

#: Прежняя версия схемы: остаётся на диске как резерв, если актуальный файл
#: не попал в сборку. Проверка работает, но лог предупреждает об откате.
XSD_FALLBACK_FILENAMES = (
    "ON_TRNACLGROT_1_973_01_05_01_01_v1.xsd",
)


# ─────────────────────────────────────────────────────────────
# Имя файла обмена
# ─────────────────────────────────────────────────────────────

def participant_id(value: Any, default_operator: str = OPERATOR_CODE_DEFAULT) -> str:
    """
    Идентификатор участника для имени файла: 3 символа оператора + GUID.

    Если оператор уже пришёл готовой строкой (``2BM-…`` или ``2BE…``),
    она возвращается как есть: приказ ограничивает длину 46 символами.
    Если идентификатора нет — собирается корректный по форме с признаком
    ``default_operator`` (Контур) и случайным GUID: файл сформируется, но
    оператор увидит предупреждение, что участника нужно указать точно.
    """
    raw = text(value)
    if raw:
        return raw[:46]
    # Последний резерв: заглушка по форме с оператором по умолчанию.
    # Точный идентификатор должен подставить сервис (по ИНН/КПП из
    # справочника) или оператор в окне — иначе Контур участника не найдёт.
    return f"{default_operator}{uuid.uuid4().hex}"


def make_id_file(
    *,
    sender_id: str,
    carrier_id: str,
    consignee_id: str,
    has_additional: bool = False,
    moment: Optional[datetime] = None,
    guid: Optional[str] = None,
) -> str:
    """
    Собирает ``@ИдФайл`` по правилу приказа: ``R_T_A_E_O_W_GGGGMMDD_N``.

    * ``A`` — перевозчик (получатель файла),
    * ``E`` — грузополучатель,
    * ``O`` — грузоотправитель,
    * ``W`` — признак дополнительных получателей (``0``/``1``),
    * ``GGGGMMDD`` — дата формирования,
    * ``N`` — GUID (36 символов).

    Имя файла на диске обязано совпадать с этим значением (правило
    проверяет Schematron внутри схемы), поэтому ``file_name_for`` просто
    добавляет расширение.
    """
    moment = moment or datetime.now()
    stamp = moment.strftime("%Y%m%d")
    guid = (guid or str(uuid.uuid4())).strip()
    flag = "1" if has_additional else "0"
    return "_".join((
        FILE_PREFIX,
        participant_id(carrier_id),
        participant_id(consignee_id),
        participant_id(sender_id),
        flag,
        stamp,
        guid,
    ))


def file_name_for(id_file: str) -> str:
    """Имя файла на диске: ``ИдФайл`` + ``.xml`` (регистр расширения любой)."""
    return f"{text(id_file)}.xml"


# ─────────────────────────────────────────────────────────────
# Проверки данных
# ─────────────────────────────────────────────────────────────

_REQUIRED_PARTY = (
    ("sender", "грузоотправитель"),
    ("consignee", "грузополучатель"),
    ("carrier", "перевозчик"),
)


def address_filled(address: Dict[str, Any]) -> bool:
    """Заполнен ли адрес: строка ИЛИ структура (город/населённый пункт/улица)."""
    if not address:
        return False
    return any(text(address.get(key)) for key in (
        "text", "street", "settlement", "city", "region", "house",
    ))


def _party_problems(party: Dict[str, Any], label: str) -> List[str]:
    """Обязательные реквизиты участника: наименование, ИНН, адрес, телефон."""
    problems: List[str] = []
    if not text(party.get("name")):
        problems.append(f"{label}: не заполнено наименование")
    # ИНН: длина и контрольная сумма (методика ФНС). Опечатка в одной
    # цифре делает документ недействительным, а иногда — валидным для
    # чужой организации.
    inn = digits(party.get("inn"))
    problems.extend(
        f"{label}: {problem}" for problem in inn_problems(inn)
    )
    address = party.get("address") or {}
    if not address_filled(address):
        problems.append(f"{label}: не заполнен адрес")
    if text(address.get("street")):
        if not digits(address.get("postal_code")):
            problems.append(f"{label}: не заполнен индекс")
        if len(digits(address.get("region_code"))) != 2:
            problems.append(f"{label}: код региона должен быть двузначным (77, 02, 50…)")
    if not text(party.get("phone")):
        problems.append(f"{label}: не заполнен телефон (в Т1 он обязателен)")
    ogrn = digits(party.get("ogrn"))
    if ogrn:
        problems.extend(
            f"{label}: {problem}" for problem in ogrn_problems(ogrn)
        )
    kpp = digits(party.get("kpp"))
    if kpp and not kpp_is_valid(kpp):
        problems.append(
            f"{label}: КПП должен быть 9 цифр, код причины не «00» "
            f"(сейчас {kpp})"
        )
    return problems


def _fio_problems(person: Dict[str, Any], label: str) -> List[str]:
    """ФИО: либо готовой строкой, либо двумя частями."""
    has_line = bool(text(person.get("fio")))
    has_parts = bool(text(person.get("last"))) and bool(text(person.get("first")))
    if has_line or has_parts:
        return []
    return [f"{label}: не заполнены фамилия и имя"]


def _document_problems(lease: Any, label: str) -> List[str]:
    """
    Документ-основание: либо ``@ИдДок``, либо три реквизита.

    Правила Schematron (2–5, 8–15, 19–34, 39–42 и аналогичные): если
    документ описан, то при наличии идентификатора реквизиты не нужны,
    а без идентификатора обязательны наименование, номер и дата.
    """
    problems: List[str] = []
    document = lease if isinstance(lease, dict) else {}
    if not document:
        return problems
    if text(document.get("id")):
        return problems
    # Схема требует в ОснАрЛиз обязательный `ИдРекСост` — сведения о
    # владельце ТС. Без ИНН владельца файл не пройдёт XSD, поэтому
    # проверка стоит до сборки.
    if not digits(document.get("inn")):
        problems.append(
            f"{label}: при аренде/лизинге не заполнен ИНН владельца "
            "(ИдРекСост обязателен в схеме)"
        )
    # Наименование не проверяем: сборка подставляет документ по умолчанию
    # (DEFAULT_LEASE_DOC), поэтому пустым оно в файл не попадёт.
    if not text(document.get("number")):
        problems.append(f"{label}: не заполнен номер документа-основания")
    if not format_date(document.get("date")):
        problems.append(f"{label}: не заполнена дата документа-основания")
    return problems


def validate(data: Dict[str, Any]) -> List[str]:
    """
    Проверяет данные ДО сборки и возвращает список проблем.

    Проверка повторяет обязательность схемы и закрывает дыры, которые
    схема не ловит: телефон и индекс в блоках участников, масса и места
    груза, время погрузки.
    """
    problems: List[str] = []
    document = data.get("document") or {}
    if not text(document.get("number")):
        problems.append("документ: не заполнен номер транспортной накладной")
    if not format_date(document.get("date")):
        problems.append("документ: не заполнена дата транспортной накладной")
    if not text(document.get("order_number")):
        problems.append("документ: не заполнен номер заявки (основание перевозки)")
    if not format_date(document.get("order_date")):
        problems.append("документ: не заполнена дата заявки")

    for key, label in _REQUIRED_PARTY:
        party = data.get(key) or {}
        if not party:
            problems.append(f"{label}: блок не заполнен")
            continue
        problems.extend(_party_problems(party, label))

    # Заказчик перевозки (СвЗак) в _REQUIRED_PARTY не входит — он есть не
    # у всех ролей. Если блок заполнен, схема требует у него телефон (почта
    # без телефона роняет файл, баг 06.12.2026), но НЕ требует адреса:
    # заявка может быть без адреса заказчика, и файл при этом проходит.
    customer = data.get("customer") or {}
    if customer:
        if not text(customer.get("phone")):
            problems.append(
                "заказчик перевозки: не заполнен телефон (в Т1 он обязателен)"
            )
        inn = digits(customer.get("inn"))
        if len(inn) not in (10, 12):
            problems.append(
                f"заказчик перевозки: ИНН должен быть 10 или 12 цифр "
                f"(сейчас {len(inn)})"
            )

    driver = data.get("driver") or {}
    problems.extend(_fio_problems(driver, "водитель"))
    # Схема СвВодит: сначала Тлф (обязателен), затем ФИО. Без телефона
    # ФИО оказывается не на своём месте и файл не проходит XSD.
    if not text(driver.get("phone")):
        problems.append("водитель: не заполнен телефон (в Т1 он обязателен)")
    # Правила 43–46 Schematron: либо ИНН физлица, либо все три реквизита
    # водительского удостоверения. Номер без серии/даты файл по XSD пройдёт,
    # но оператор ЭДО отклонит.
    driver_inn = digits(driver.get("inn"))
    licence = [
        text(driver.get("license_series")),
        text(driver.get("license_number")),
        format_date(
            driver.get("license_date") or driver.get("license_issue_date")
        ),
    ]
    licence_filled = [part for part in licence if part]
    if driver_inn and licence_filled:
        problems.append(
            "водитель: укажите что-то одно — ИНН или данные "
            "водительского удостоверения"
        )
    elif not driver_inn and len(licence_filled) not in (0, 3):
        problems.append(
            "водитель: серия, номер и дата выдачи ВУ заполняются все три"
        )
    elif not driver_inn and not licence_filled:
        problems.append(
            "водитель: нет ни ИНН, ни водительского удостоверения "
            "(правило формата: одно из двух)"
        )

    vehicle = data.get("vehicle") or {}
    if not text(vehicle.get("plate")):
        problems.append("транспорт: не заполнен государственный номер")
    if not text(vehicle.get("brand")):
        problems.append("транспорт: не заполнена марка/модель")
    if not text(vehicle.get("capacity")):
        problems.append("транспорт: не заполнена грузоподъёмность (обязательна в схеме)")
    if not text(vehicle.get("volume")):
        problems.append("транспорт: не заполнена вместимость (обязательна в схеме)")
    # Схема ограничивает `РегНомер` девятью символами; пробелы убираются
    # при сборке, но номер с лишними символами всё равно не пройдёт.
    plate = format_plate(vehicle.get("plate"))
    if plate and len(plate) > 9:
        problems.append(
            f"транспорт: государственный номер длиннее 9 символов ({plate})"
        )
    # Аренда (3), лизинг (4) и безвозмездное пользование (5) требуют
    # документа-основания: в нём номер и дата обязательны (правило
    # Schematron внутри схемы, которое наш XSD-валидатор не исполняет).
    owner_type = text(vehicle.get("owner_type"))
    if owner_type in OWNERSHIP_WITH_DOCUMENT:
        problems.extend(
            _document_problems(vehicle.get("lease"), "транспорт")
        )

    trailer = data.get("trailer") or {}
    if trailer:
        if not text(trailer.get("plate")):
            problems.append("прицеп: не заполнен государственный номер")
        if not text(trailer.get("capacity")):
            problems.append("прицеп: не заполнена грузоподъёмность")
        if not text(trailer.get("volume")):
            problems.append("прицеп: не заполнена вместимость")
        trailer_plate = format_plate(trailer.get("plate"))
        if trailer_plate and len(trailer_plate) > 9:
            problems.append(
                f"прицеп: государственный номер длиннее 9 символов "
                f"({trailer_plate})"
            )
        trailer_owner = text(trailer.get("owner_type"))
        if trailer_owner in OWNERSHIP_WITH_DOCUMENT:
            problems.extend(
                _document_problems(trailer.get("lease"), "прицеп")
            )

    cargo = data.get("cargo") or {}
    items = cargo.get("items") or []
    if not items:
        problems.append("груз: нет ни одной позиции (перевозимых автомобилей)")
    for index, item in enumerate(items, start=1):
        # В сообщении — модель позиции: в таблице строк несколько, и «позиция
        # 2» без названия не говорит оператору, какую машину править.
        label = text(item.get("name")) or f"позиция {index}"
        if not text(item.get("name")):
            problems.append(f"груз, позиция {index}: не заполнено наименование")
        if not digits(item.get("places")):
            problems.append(f"груз, позиция {index}: не заполнено количество мест")
        if not format_money(item.get("mass")):
            problems.append(f"груз, {label}: не заполнена масса брутто")

    loading = data.get("loading") or {}
    if not format_date(loading.get("datetime")):
        problems.append("погрузка: не заполнены дата и время подачи")
    if not format_date(loading.get("arrive")):
        problems.append("погрузка: не заполнено время прибытия")
    load_address = loading.get("address") or {}
    if not address_filled(load_address):
        problems.append("погрузка: не заполнен адрес места погрузки")

    signer = data.get("signer") or {}
    problems.extend(_fio_problems(signer, "подписант"))
    # Правило 86 Schematron: подпись представителя по доверенности
    # (СтатПодп 2 или 5) требует сведений о доверенности, если подпись
    # не хранится в информационной системе (ИдСистХран).
    signer_status = text(signer.get("status")) or SIGNER_STATUS_ORG
    attorney = signer.get("attorney") or {}
    has_attorney = bool(
        text(attorney.get("number")) or text(attorney.get("date"))
        or text(attorney.get("identifier"))
    )
    if signer_status in ("2", "5") and not has_attorney:
        problems.append(
            "подписант: подпись по доверенности требует её реквизитов "
            "(номер и дата)"
        )
    return problems


def _require(data: Dict[str, Any]) -> None:
    """Бросает EtrnDataError, если данные неполные."""
    problems = validate(data)
    if problems:
        raise EtrnDataError(problems)


# ─────────────────────────────────────────────────────────────
# Построение XML
# ─────────────────────────────────────────────────────────────

def _sub(parent: ET.Element, tag: str, **attrs: Any) -> ET.Element:
    """Дочерний элемент: пустые значения атрибутов отбрасываются."""
    clean = {key: str(value) for key, value in attrs.items() if text(value)}
    return ET.SubElement(parent, tag, clean)


def _text_node(parent: ET.Element, tag: str, value: Any) -> None:
    """Элемент с текстом (не атрибутом): Тлф, ИННЮЛ, Марк…"""
    content = text(value)
    if not content:
        return
    node = ET.SubElement(parent, tag)
    node.text = content


def _address_element(
    parent: ET.Element,
    tag: str,
    address: Dict[str, Any],
    street_tag: str = "АдрРФ",
    text_tag: str = "АдрИнф",
) -> None:
    """
    Адрес: структурированный ``АдрРФ`` предпочтительнее строки ``АдрИнф``.

    Оба варианта допустимы схемой, но ``АдрРФ`` несёт индекс и код региона,
    без которых адрес в перевозочном документе нечитаем.
    """
    if not address:
        return
    has_text = bool(text(address.get("text")))
    has_structure = address_filled(address) and not has_text
    # Пустой адрес (ни строки, ни структуры) не создаёт даже обёртку:
    # <Адрес><АдрИнф КодСтр="643"/></Адрес> схема не принимает — АдрТекст
    # обязателен внутри АдрИнф. Так бывает у необязательного заказчика.
    if not has_text and not has_structure:
        return
    holder = _sub(parent, tag)
    if has_structure:
        _sub(
            holder, street_tag,
            Индекс=digits(address.get("postal_code")),
            КодРегион=digits(address.get("region_code")),
            Район=text(address.get("area")),
            Город=text(address.get("city")),
            НаселПункт=text(address.get("settlement")),
            Улица=text(address.get("street")),
            Дом=text(address.get("house")),
            Корпус=text(address.get("block")),
            Кварт=text(address.get("flat")),
        )
    else:
        _sub(
            holder, text_tag,
            КодСтр=COUNTRY_CODE,
            АдрТекст=text(address.get("text")),
        )
    coords = parse_geo_point(address.get("coords"))
    if coords:
        _sub(holder, "Коорд", **coords)


def _fill_identity(holder: ET.Element, party: Dict[str, Any]) -> None:
    """``ИдСв`` + ``Адрес`` + ``Контакт`` внутри блока участника."""
    identity = _sub(holder, "ИдСв")
    inn = digits(party.get("inn"))
    is_ip = text(party.get("entity_type")).upper().startswith("ИП") or len(inn) == 12

    if is_ip:
        ip = _sub(identity, "СвИП", ИННФЛ=inn, ОГРНИП=digits(party.get("ogrn")))
        # У ИП в титуле пишется ФИО: «ИП» в наименовании — ОПФ, не фамилия.
        fio_source = text(party.get("fio")) or clean_ip_name(party.get("name"))
        ET.SubElement(ip, "ФИО", person_attr(fio_source))
    else:
        _sub(
            identity, "СвЮЛУч",
            НаимОрг=text(party.get("name")),
            ИННЮЛ=inn,
            КПП=digits(party.get("kpp")),
        )

    _address_element(holder, "Адрес", party.get("address") or {})

    # Контакт обязателен у участника, а `ЭлПочта` по схеме идёт ПОСЛЕ
    # `Тлф` и без телефона недопустима. Поэтому почту пишем только рядом
    # с телефоном: иначе файл падает с «Element 'ЭлПочта': not expected.
    # Expected is (Тлф)» (баг 06.12.2026: заказчик перевозки с почтой, но
    # без телефона не проверялся перед сборкой).
    phone = text(party.get("phone"))
    email = text(party.get("email"))
    if phone:
        contact = _sub(holder, "Контакт")
        _text_node(contact, "Тлф", phone)
        if email:
            _text_node(contact, "ЭлПочта", email)


def _customer_block(parent: ET.Element, customer: Dict[str, Any]) -> None:
    """Заказчик перевозки (``СвЗак``): реквизиты + договор-основание."""
    if not customer:
        return
    holder = _sub(parent, "СвЗак")
    person = _sub(holder, "РекИдентЗак")
    _fill_identity(person, customer)

    document = customer.get("basis") or {}
    if text(document.get("number")) or text(document.get("date")):
        deal = _sub(
            holder, "ДогУслПер",
            НаимДок=text(document.get("doc_name")) or "заявка",
            НомерДок=text(document.get("number")),
            ДатаДок=format_date(document.get("date")),
            ДопСведДок=text(document.get("extra")),
        )
        # `ИдРекСост` схема требует внутри `ДогУслПер` всегда. Если стороны
        # не передали ИНН в основании, берём ИНН самого заказчика — без
        # этого файл падал на «Missing child element ИдРекСост» (аудит
        # 07.12.2026, 192 сценария из 768).
        identities = [
            digits(document.get("sender_inn")),
            digits(document.get("customer_inn")),
            digits(customer.get("inn")),
        ]
        for inn_digits in identities:
            if inn_digits:
                ident = _sub(deal, "ИдРекСост")
                _text_node(ident, "ИННЮЛ", inn_digits)
                break


def _consignee_block(parent: ET.Element, consignee: Dict[str, Any]) -> None:
    """Грузополучатель (``СвГП``): реквизиты и адрес доставки."""
    if not consignee:
        return
    holder = _sub(parent, "СвГП")
    person = _sub(holder, "РекИдентГП")
    _fill_identity(person, consignee)

    address = consignee.get("address") or {}
    address_text = text(address.get("text"))
    if not address_text:
        address_text = " ".join(
            part for part in (
                digits(address.get("postal_code")),
                text(address.get("region")),
                text(address.get("city")),
                text(address.get("settlement")),
                text(address.get("street")),
                text(address.get("house")),
            ) if part
        )
    if address_text:
        delivery = _sub(holder, "АдресДостГр")
        _sub(delivery, "АдресИнф", КодСтр=COUNTRY_CODE, АдрТекст=address_text)


def _cargo_block(parent: ET.Element, cargo: Dict[str, Any]) -> None:
    """
    Груз (``СвГруз``): каждая перевозимая машина — отдельная позиция.

    Габариты (``Габар``) пишутся, только если заданы ВСЕ три размера:
    внутри блока это обязательные атрибуты, а частично заполненный
    элемент схема примет, но смысла в нём нет. Объём (``@Объем``)
    необязателен и пишется отдельно — он есть в образцах у 14 позиций.
    """
    items = cargo.get("items") or []
    if not items:
        return
    holder = _sub(parent, "СвГруз")
    for item in items:
        op = _sub(
            holder, "ОпГруз",
            НаимГруз=text(item.get("name")),
            СостГруз=text(item.get("state")) or DEFAULT_CARGO_STATE,
            СпУпак=text(item.get("packaging")) or DEFAULT_PACKAGING,
            ВидТар=text(item.get("tare")) or DEFAULT_TARE,
            КолМестГр=digits(item.get("places")) or "1",
            УчГосСист=text(item.get("state_system")) or "0",
            Объем=format_money(item.get("volume")),
        )
        _text_node(op, "Марк", text(item.get("mark")) or MARK_ABSENT)
        length = format_money(item.get("length"))
        width = format_money(item.get("width"))
        height = format_money(item.get("height"))
        if length and width and height:
            _sub(op, "Габар", ДлЗнач=length, ШирЗнач=width, ВысЗнач=height)
        _sub(op, "ПлМасГруз", МасБрутЗнач=format_money(item.get("mass")))


def _instructions_block(parent: ET.Element, sender: Dict[str, Any]) -> None:
    """
    Указания грузоотправителя (``УказГО``) — ОБЯЗАТЕЛЬНЫЙ блок схемы.

    В образце Контура он заполнен «пустыми» значениями: нормативный срок
    («Отсутствует»), перегруз запрещён («0»), способ переадресовки —
    электронное уведомление, лицо — грузоотправитель. Повторяем это, чтобы
    файл проходил проверку: содержательно блок означает «указаний нет».
    Телефон в ``КонтПА`` обязателен — берём телефон грузоотправителя.
    """
    holder = _sub(
        parent, "УказГО",
        ЗапрПерегруз="0",
        УкНормПрвз="Отсутствует",
    )
    notification = _sub(
        holder, "СвПА",
        ЛицоПА="Грузоотправитель",
        СпосПерУкПА="Электронное уведомление перевозчика о переадресовке",
    )
    contact = _sub(notification, "КонтПА")
    _text_node(contact, "Тлф", sender.get("phone"))


def _lease_element(parent: ET.Element, lease: Dict[str, Any]) -> None:
    """
    Основание аренды/лизинга ТС (``ОснАрЛиз``).

    Формат ждёт этот блок при ``ТипВлад`` 3 (аренда), 4 (лизинг) и 5
    (безвозмездное пользование) — [табл. 5.37 приказа ФНС]. В образцах
    Контура наименование документа — «Договор аренды транспортного
    средства», а в ``ИдРекСост`` указан ИНН арендодателя.
    """
    if not lease:
        return
    document = _sub(
        parent, "ОснАрЛиз",
        НаимДок=text(lease.get("doc_name")) or DEFAULT_LEASE_DOC,
        НомерДок=text(lease.get("number")),
        ДатаДок=format_date(lease.get("date")),
    )
    inn = digits(lease.get("inn"))
    if inn:
        ident = _sub(document, "ИдРекСост")
        _text_node(ident, "ИННЮЛ" if len(inn) == 10 else "ИННФЛ", inn)


def _vehicle_block(
    parent: ET.Element,
    vehicle: Dict[str, Any],
    trailer: Dict[str, Any],
) -> None:
    """Транспорт (``СвТС``): тягач и, если есть, прицеп."""
    if not vehicle and not trailer:
        return
    holder = _sub(parent, "СвТС")
    if vehicle:
        truck = _sub(
            holder, "ТС",
            # Схема: не больше 9 символов. «Н 658 РВ 790» с пробелами — 12.
            РегНомер=format_plate(vehicle.get("plate")),
            ТипВлад=text(vehicle.get("owner_type")) or DEFAULT_OWNER_TYPE,
        )
        _sub(
            truck, "ПарТС",
            Тип=text(vehicle.get("type")) or DEFAULT_VEHICLE_TYPE,
            Марка=text(vehicle.get("brand")),
            Грузопод=text(vehicle.get("capacity")),
            Вместим=text(vehicle.get("volume")),
        )
        _lease_element(truck, vehicle.get("lease") or {})
    if trailer:
        wagon = _sub(
            holder, "Прицеп",
            РегНомер=format_plate(trailer.get("plate")),
            ТипВлад=text(trailer.get("owner_type")) or DEFAULT_OWNER_TYPE,
        )
        _sub(
            wagon, "ПарТС",
            Тип=text(trailer.get("type")) or DEFAULT_TRAILER_TYPE,
            Марка=text(trailer.get("brand")),
            Грузопод=text(trailer.get("capacity")),
            Вместим=text(trailer.get("volume")),
        )
        _lease_element(wagon, trailer.get("lease") or {})


def _cargo_sum(items: List[Dict[str, Any]], key: str) -> str:
    """Сумма по позициям груза (места или масса), строкой."""
    total = 0.0
    for item in items:
        raw = format_money(item.get(key))
        if raw:
            total += float(raw)
    if not total:
        return ""
    return str(int(total)) if key == "places" else f"{total:.2f}"


def _loading_block(
    parent: ET.Element,
    loading: Dict[str, Any],
    cargo: Dict[str, Any],
    sender: Dict[str, Any],
    driver: Dict[str, Any],
) -> None:
    """Погрузка (``СвПогруз``): время, адрес, кто грузил, владелец терминала."""
    if not loading:
        return
    items = cargo.get("items") or []
    offset = text(loading.get("timezone")) or DEFAULT_TIMEZONE
    # `ФДатВрУбыт` схема требует всегда. В заявке времени убытия обычно
    # нет, поэтому без него берём время подачи: файл проходит проверку,
    # а не падает на «attribute is required but missing» (аудит 07.12.2026).
    depart = loading.get("depart") or loading.get("datetime")
    depart_time = loading.get("depart_time") or loading.get("datetime_time")
    holder = _sub(
        parent, "СвПогруз",
        ЗаявПогр=format_datetime(loading.get("datetime"), offset,
                                 loading.get("datetime_time")),
        НалКоорТочВрЗаяв="1",
        ФДатВрПриб=format_datetime(loading.get("arrive"), offset,
                                   loading.get("arrive_time")),
        НалКоорТочВрФПогр="1",
        ФДатВрУбыт=format_datetime(depart, offset, depart_time),
        НалКоорТочВрФУбыт="1",
        МасБрутОтгр=format_money(loading.get("mass")) or _cargo_sum(items, "mass"),
        МетОпрМасс=text(loading.get("mass_method")) or DEFAULT_MASS_METHOD,
        КолМестПрием=(digits(loading.get("places")) or _cargo_sum(items, "places")),
    )

    # В блоке адреса погрузки элементы называются АдресРФ/АдресИнф
    # (тип «адрес пользователя»), у участников — АдрРФ/АдрИнф. Схема
    # различает их строго, перепутать нельзя.
    _address_element(
        holder, "ФАдресПогр", loading.get("address") or {},
        street_tag="АдресРФ", text_tag="АдресИнф",
    )

    # Кто осуществил погрузку: по умолчанию — сам грузоотправитель.
    loader = _sub(holder, "СвЛицПогрГр", СовпГОП=MATCH_YES)
    driver_attrs = person_attr(driver.get("fio"))
    if not driver_attrs["Фамилия"]:
        driver_attrs = {
            "Фамилия": text(driver.get("last")),
            "Имя": text(driver.get("first")),
            "Отчество": text(driver.get("middle")),
        }
    if driver_attrs["Фамилия"]:
        worker = _sub(loader, "РабЛицПогрГр", Должность="водитель")
        # Схема требует основание полномочий (choice: ОДолжОб | ОПИное)
        # ПЕРЕД ФИО: «должностные обязанности» — вариант из образца.
        _text_node(worker, "ОДолжОб", "Должностные обязанности")
        ET.SubElement(worker, "ФИО", driver_attrs)
    sender_inn = digits(sender.get("inn"))
    if sender_inn:
        ident = _sub(loader, "ИдентРекГО")
        _text_node(ident, "ИННЮЛ" if len(sender_inn) == 10 else "ИННФЛ", sender_inn)

    # Владелец инфраструктуры погрузки: терминал или сам грузоотправитель.
    # Реквизиты терминала пишутся, только если есть имя, ИНН и телефон:
    # `СвЮЛУч` без ИНН схема не примет, а `Контакт` без `Тлф` — тем более
    # (телефон в контакте обязателен). Иначе ставится признак «совпадает
    # с грузоотправителем», чтобы файл остался корректным.
    terminal = loading.get("terminal") or {}
    if (text(terminal.get("name")) and digits(terminal.get("inn"))
            and text(terminal.get("phone"))):
        owner = _sub(holder, "ВладИнфр", СовпГОВ=MATCH_NO)
        rek = _sub(owner, "РекВладИнф")
        _fill_identity(rek, terminal)
    else:
        _sub(holder, "ВладИнфр", СовпГОВ=MATCH_YES)


def _driver_block(parent: ET.Element, driver: Dict[str, Any]) -> None:
    """Водитель (``СвВодит``): ФИО, телефон, водительское удостоверение."""
    if not driver:
        return
    holder = _sub(
        parent, "СвВодит",
        НомВУ=text(driver.get("license_number")),
        СерВУ=text(driver.get("license_series")),
        ДатаВыдВУ=format_date(driver.get("license_date")),
    )
    _text_node(holder, "Тлф", driver.get("phone"))
    attrs = person_attr(driver.get("fio"))
    if not attrs["Фамилия"]:
        attrs = {
            "Фамилия": text(driver.get("last")),
            "Имя": text(driver.get("first")),
            "Отчество": text(driver.get("middle")),
        }
    if attrs["Фамилия"]:
        ET.SubElement(holder, "ФИО", attrs)


def build_title(
    data: Dict[str, Any],
    *,
    id_file: str = "",
    moment: Optional[datetime] = None,
    version_program: str = "Logistics Contractor",
) -> ET.Element:
    """
    Строит корневой элемент ``<Файл>`` титула грузоотправителя.

    :param data: словарь по схеме модуля (см. докстроку)
    :param id_file: готовый ``@ИдФайл``; пусто — соберётся сам
    :param moment: момент формирования (для тестов и повторяемости)
    :param version_program: значение ``@ВерсПрог``
    :raises EtrnDataError: если данные неполные (список проблем)
    """
    _require(data)
    moment = moment or datetime.now()
    document = data.get("document") or {}
    sender = data.get("sender") or {}
    consignee = data.get("consignee") or {}
    carrier = data.get("carrier") or {}
    additional = [
        text(item) for item in (data.get("additional_recipients") or []) if text(item)
    ]

    if not id_file:
        id_file = make_id_file(
            sender_id=text(sender.get("id")),
            carrier_id=text(carrier.get("id")),
            consignee_id=text(consignee.get("id")),
            has_additional=bool(additional),
            moment=moment,
        )

    root = ET.Element("Файл", {
        "ИдФайл": id_file,
        "ВерсФорм": VERSION_FORM,
        "ВерсПрог": text(version_program),
    })
    # Наблюдатели: по автомобилям Jetour и Votour копия файла направляется
    # трём участникам ЭДО (`Файл/ИдПолИной`). Явный список
    # (`data["watchers"]` или старый `additional_recipients`) главнее:
    # если его задали, марки не добавляют наблюдателей, чтобы не было
    # дублей и неожиданных получателей.
    watchers = data.get("watchers")
    if watchers is None and not additional:
        watchers = watchers_for_cargo((data.get("cargo") or {}).get("items") or [])
    for watcher in watchers or ():
        value = text(watcher)
        if value and value not in additional:
            additional.append(value)

    for value in additional:
        _text_node(root, "ИдПолИной", value)

    created = text(document.get("created_at"))
    created_at = datetime.fromisoformat(created) if created else moment
    doc_node = _sub(
        root, "Документ",
        КНД=KND,
        ПоФактХЖ=PRIZN_FAKT,
        ДатИнфГО=created_at.strftime("%d.%m.%Y"),
        ВрИнфГО=created_at.strftime("%H:%M:%S"),
    )

    info = _sub(
        doc_node, "СодИнфГО",
        СодОпер=text(document.get("sod_oper")) or SOD_OPER,
        НомерТрН=text(document.get("number")),
        ДатаТрН=format_date(document.get("date")),
        НомЗак=text(document.get("order_number")),
        ДатаЗак=format_date(document.get("order_date")),
    )

    # Грузоотправитель: признак «экспедитор» влияет на формулировки.
    sender_holder = _sub(
        info, "СвГО",
        ГОЭксп=GO_EXPEDITOR if sender.get("is_expeditor") else GO_SHIPPER,
    )
    sender_requisites = _sub(sender_holder, "РекИдентГО")
    _fill_identity(sender_requisites, sender)

    _customer_block(info, data.get("customer") or {})
    _consignee_block(info, consignee)
    _cargo_block(info, data.get("cargo") or {})
    _instructions_block(info, sender)

    carrier_holder = _sub(info, "СвПер")
    _fill_identity(carrier_holder, carrier)

    _driver_block(info, data.get("driver") or {})
    _vehicle_block(info, data.get("vehicle") or {}, data.get("trailer") or {})
    _loading_block(
        info,
        data.get("loading") or {},
        data.get("cargo") or {},
        sender,
        data.get("driver") or {},
    )

    signer = data.get("signer") or {}
    signer_attrs = person_attr(signer.get("fio"))
    if not signer_attrs["Фамилия"]:
        signer_attrs = {
            "Фамилия": text(signer.get("last")),
            "Имя": text(signer.get("first")),
            "Отчество": text(signer.get("middle")),
        }
    signer_node = _sub(
        doc_node, "Подписант",
        СтатПодп=text(signer.get("status")) or SIGNER_STATUS_ORG,
        Должн=text(signer.get("position")),
    )
    ET.SubElement(signer_node, "ФИО", signer_attrs)

    return root


def render_xml(root: ET.Element) -> bytes:
    """
    Сериализует дерево в файл обмена: windows-1251 и двойные кавычки.

    ElementTree пишет объявление с одинарными кавычками; приказ требует
    ``<?xml version = "1.0" encoding = "windows-1251"?>``. Точное
    совпадение объявления — не придирка: по нему файл и опознаётся.
    """
    ET.indent(root, space="  ")
    # xml_declaration=False: своё объявление ниже, с двойными кавычками.
    body: bytes = ET.tostring(root, encoding="windows-1251", xml_declaration=False)
    declaration = b'<?xml version="1.0" encoding="windows-1251"?>\r\n'
    return declaration + body


def build_xml(
    data: Dict[str, Any],
    *,
    id_file: str = "",
    moment: Optional[datetime] = None,
    version_program: str = "Logistics Contractor",
) -> bytes:
    """Данные → байты XML (то же, что build_title + render_xml)."""
    root = build_title(
        data,
        id_file=id_file,
        moment=moment,
        version_program=version_program,
    )
    return render_xml(root)


__all__ = [
    "XSD_FILENAME",
    "XSD_FALLBACK_FILENAMES",
    "XSD_SCHEMA_VERSION",
    "build_title",
    "build_xml",
    "file_name_for",
    "make_id_file",
    "participant_id",
    "render_xml",
    "validate",
]
