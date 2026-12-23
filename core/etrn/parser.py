# -*- coding: utf-8 -*-
"""
Разбор входящей ЭТрН (титул 1, ``ON_TRNACLGROT``) в данные программы.

Зачем
-----
Накладную формируют не только мы: грузоотправитель присылает файл, и его
данные нужно перенести в форму (приёмка, свой титул, сверка). Ручной перенос
— это 15–20 полей на каждую накладную и гарантированные опечатки.

Что делает
----------
* ``parse_title(payload)`` — разбирает XML в плоский словарь:
  документ, стороны, перевозчик, водитель, тягач, прицеп, груз, погрузка,
  выгрузки, подписант.
* ``incoming_summary(title)`` — краткая строка для окна («№ … от …:
  отправитель → получатель, N машин»).
* Отдельно проверяется, что файл — именно титул грузоотправителя
  (``ON_TRNACLGROT``), а не Т2/Т3/Т4: у них другая структура.

Границы
-------
Парсер только читает. Ничего не пишет, не проверяет бизнес-правила
(это делает `core.etrn.t1.validate`) и не требует Schematron.
"""

from xml.etree.ElementTree import Element, ParseError
from typing import Any, Dict, List, Optional

from defusedxml import (
    DefusedXmlException,
    DTDForbidden,
    EntitiesForbidden,
    ExternalReferenceForbidden,
)
from defusedxml.ElementTree import fromstring as defused_fromstring

from core.etrn.format import format_date, text
from core.etrn.validation import (
    XML_DTD_ERROR,
    XML_ENTITIES_ERROR,
    XML_EXTERNAL_ERROR,
    XML_UNSAFE_ERROR,
    validate_bytes,
    xml_size_error,
)

#: Префикс файла обмена титула грузоотправителя.
TITLE_PREFIX = "ON_TRNACLGROT"


class IncomingTitleError(Exception):
    """Файл не является корректной входящей ЭТрН."""


def _child(node: Optional[Element], name: str) -> Optional[Element]:
    if node is None:
        return None
    return node.find(name)


def _value(node: Optional[Element], attribute: str) -> str:
    if node is None:
        return ""
    return text(node.get(attribute))


def _org(node: Optional[Element]) -> Dict[str, str]:
    """
    Организация из блока ``РекИдент…``: юрлицо, ИП, физлицо или иностранец.

    Возвращает единый набор полей: наименование, ИНН, КПП, ОГРН, телефон,
    адрес. Источник определяется по тому, какой узел есть в файле.
    """
    result: Dict[str, str] = {
        "name": "", "inn": "", "kpp": "", "ogrn": "", "phone": "", "address": "",
    }
    if node is None:
        return result
    identity = _child(node, "ИдСв")
    if identity is not None:
        legal = _child(identity, "СвЮЛУч")
        if legal is not None:
            result["name"] = _value(legal, "НаимОрг")
            result["inn"] = _value(legal, "ИННЮЛ")
            result["kpp"] = _value(legal, "КПП")
            result["ogrn"] = _value(legal, "ОГРН")
        individual = _child(identity, "СвИП")
        if individual is not None:
            result["name"] = " ".join(filter(None, [
                _value(_child(individual, "ФИО"), "Фамилия"),
                _value(_child(individual, "ФИО"), "Имя"),
                _value(_child(individual, "ФИО"), "Отчество"),
            ])).strip()
            result["inn"] = _value(individual, "ИННФЛ")
            result["ogrn"] = _value(individual, "ОГРНИП")
        person = _child(identity, "СвФЛУчаст")
        if person is not None:
            result["name"] = " ".join(filter(None, [
                _value(_child(person, "ФИО"), "Фамилия"),
                _value(_child(person, "ФИО"), "Имя"),
                _value(_child(person, "ФИО"), "Отчество"),
            ])).strip()
            result["inn"] = _value(person, "ИННФЛ")
        foreign = _child(identity, "СвИнНеУч")
        if foreign is not None:
            result["name"] = _value(foreign, "НаимОрг")
            result["inn"] = _value(foreign, "ИНН")
            result["kpp"] = _value(foreign, "КПП")
    contact = _child(node, "Контакт")
    if contact is not None:
        phone_node = _child(contact, "Тлф")
        result["phone"] = _value(phone_node, "Тлф") or (
            text(phone_node.text) if phone_node is not None else ""
        )
    address = _child(node, "Адрес")
    if address is not None:
        result["address"] = _address_text(address)
    return result


def _address_text(address: Element) -> str:
    """Адрес одной строкой: структурированный ``АдрРФ`` или готовый текст."""
    # В Т1 адрес — `АдресРФ`; `АдрРФ` встречается в других формах ЭПД.
    russian = _child(address, "АдресРФ")
    if russian is None:
        russian = _child(address, "АдрРФ")
    if russian is not None:
        parts = [
            _value(russian, "Индекс"), _value(russian, "КодРегион"),
            _value(russian, "Район"), _value(russian, "Город"),
            _value(russian, "НаселПункт"), _value(russian, "Улица"),
            _value(russian, "Дом"), _value(russian, "Корпус"),
            _value(russian, "Кварт"),
        ]
        return ", ".join(part for part in parts if part)
    # `АдресИнф` (эталоны Контура) и `АдрИнф` (наши файлы) — адрес строкой.
    for name in ("АдресИнф", "АдрИнф"):
        info = _child(address, name)
        if info is not None and _value(info, "АдрТекст"):
            return _value(info, "АдрТекст")
    return ""


def _driver(node: Optional[Element]) -> Dict[str, str]:
    """Водитель: ФИО, телефон, ИНН, реквизиты ВУ."""
    result = {
        "fio": "", "phone": "", "inn": "", "license_series": "",
        "license_number": "", "license_date": "",
    }
    if node is None:
        return result
    fio = _child(node, "ФИО")
    result["fio"] = " ".join(filter(None, [
        _value(fio, "Фамилия"), _value(fio, "Имя"), _value(fio, "Отчество"),
    ])).strip()
    phone = _child(node, "Тлф")
    result["phone"] = text(phone.text if phone is not None else "")
    result["inn"] = _value(node, "ИННФЛ")
    result["license_series"] = _value(node, "СерВУ")
    result["license_number"] = _value(node, "НомВУ")
    result["license_date"] = format_date(_value(node, "ДатаВыдВУ"))
    return result


def _vehicle(node: Optional[Element]) -> Dict[str, Any]:
    """Тягач или прицеп: номер, тип, марка, грузоподъёмность, вместимость, владение."""
    result = {
        "plate": "", "type": "", "brand": "", "capacity": "", "volume": "",
        "owner_type": "", "lease": {},
    }
    if node is None:
        return result
    result["plate"] = _value(node, "РегНомер")
    result["owner_type"] = _value(node, "ТипВлад")
    params = _child(node, "ПарТС")
    if params is not None:
        result["type"] = _value(params, "Тип")
        result["brand"] = _value(params, "Марка")
        result["capacity"] = _value(params, "Грузопод")
        result["volume"] = _value(params, "Вместим")
    lease = _child(node, "ОснАрЛиз")
    if lease is not None:
        # ИНН владельца лежит в обязательном блоке `ИдРекСост`:
        # у юрлица `ИННЮЛ`, у физлица `ИННФЛ`.
        owner_inn = ""
        for requisites in lease.findall("ИдРекСост"):
            for tag in ("ИННЮЛ", "ИННФЛ"):
                node_inn = _child(requisites, tag)
                if node_inn is None:
                    continue
                # ИНН — текст элемента; атрибут встречается в других формах.
                owner_inn = _value(node_inn, tag) or text(node_inn.text)
                if owner_inn:
                    break
            if owner_inn:
                break
        result["lease"] = {
            "doc_name": _value(lease, "НаимДок"),
            "number": _value(lease, "НомерДок"),
            "date": format_date(_value(lease, "ДатаДок")),
            "id": _value(lease, "ИдДок"),
            "inn": owner_inn,
        }
    return result


def _cargo(node: Optional[Element]) -> List[Dict[str, str]]:
    """Позиции груза: наименование, масса, места, габариты."""
    items: List[Dict[str, str]] = []
    if node is None:
        return items
    for item in node.findall("ОпГруз"):
        name = _value(item, "НаимГруз")
        # Масса бывает трёх видов: атрибут позиции, отдельный блок
        # `ПлМасГруз` (в накладных JCS) или общая масса груза.
        mass = (
            _value(item, "МассаБрутто")
            or _value(_child(item, "ПлМасГруз"), "МасБрутЗнач")
            or _value(node, "МасБрутто")
        )
        dimensions = _child(item, "Габар")
        items.append({
            "name": name,
            "mass": mass,
            "places": (_value(item, "КолМест")
                       or _value(item, "КолМестГр")
                       or _value(node, "КолМест")),
            "length": (_value(dimensions, "Длина")
                       or _value(dimensions, "ДлЗнач")),
            "width": (_value(dimensions, "Ширина")
                      or _value(dimensions, "ШирЗнач")),
            "height": (_value(dimensions, "Высота")
                       or _value(dimensions, "ВысЗнач")),
        })
    return items


def _loading(node: Optional[Element]) -> Dict[str, Any]:
    """Место погрузки: адрес, дата и время подачи, время прибытия."""
    if node is None:
        return {"address": "", "datetime": "", "arrive": ""}
    address = _child(node, "ФАдресПогр")
    return {
        "address": _address_text(address) if address is not None else "",
        "datetime": format_date(_value(node, "ФДатВрУбыт")),
        "arrive": format_date(_value(node, "ФДатаВрПриб")),
        "time_window": "",
    }


def parse_title(payload: bytes) -> Dict[str, Any]:
    """
    Разбирает файл обмена Т1 в плоский словарь.

    :raises IncomingTitleError: файл не XML, не титул 1 или не проходит XSD
    """
    size_error = xml_size_error(len(payload))
    if size_error:
        raise IncomingTitleError(size_error)
    try:
        root = defused_fromstring(
            payload,
            forbid_dtd=True,
            forbid_entities=True,
            forbid_external=True,
        )
    except DefusedXmlException as exc:
        if isinstance(exc, DTDForbidden):
            message = XML_DTD_ERROR
        elif isinstance(exc, EntitiesForbidden):
            message = XML_ENTITIES_ERROR
        elif isinstance(exc, ExternalReferenceForbidden):
            message = XML_EXTERNAL_ERROR
        else:
            message = XML_UNSAFE_ERROR
        raise IncomingTitleError(message) from exc
    except ParseError as exc:
        raise IncomingTitleError(f"файл не является XML: {exc}") from exc
    id_file = text(root.get("ИдФайл"))
    if not id_file.upper().startswith(TITLE_PREFIX):
        raise IncomingTitleError(
            f"это не титул грузоотправителя: ИдФайл {id_file!r} "
            f"начинается не с {TITLE_PREFIX}"
        )
    schema_errors = validate_bytes(payload)
    if schema_errors:
        raise IncomingTitleError(
            "файл не прошёл проверку по схеме: " + "; ".join(schema_errors[:3])
        )
    document = _child(root, "Документ")
    info = _child(document, "СодИнфГО")
    if info is None:
        raise IncomingTitleError("в файле нет блока СодИнфГО (титул грузоотправителя)")

    sender_node = _child(info, "СвГО")
    consignee_node = _child(info, "СвГП")
    carrier_node = _child(info, "СвПер")
    sender = _org(_child(sender_node, "РекИдентГО"))
    consignee = _org(_child(consignee_node, "РекИдентГП"))
    carrier = _org(_child(carrier_node, "РекИдентПер"))
    if not carrier.get("inn"):
        # У перевозчика реквизиты лежат без обёртки РекИдентПер.
        carrier = _org(carrier_node)
    customer_node = _child(info, "СвЗак")
    customer = _org(_child(customer_node, "РекИдентЗак"))
    if not customer.get("inn"):
        customer = _org(customer_node)

    vehicles_node = _child(info, "СвТС")
    tractor = _vehicle(_child(vehicles_node, "ТС"))
    trailer = _vehicle(_child(vehicles_node, "Прицеп"))
    cargo_node = _child(info, "СвГруз")
    loadings_node = _child(info, "СвПогруз")
    signer_node = _child(document, "Подписант")
    signer: Dict[str, Any] = {
        "fio": " ".join(filter(None, [
            _value(_child(signer_node, "ФИО"), "Фамилия"),
            _value(_child(signer_node, "ФИО"), "Имя"),
            _value(_child(signer_node, "ФИО"), "Отчество"),
        ])).strip(),
        "position": _value(signer_node, "Должн"),
        "status": _value(signer_node, "СтатПодп"),
    }
    attorney_node = _child(signer_node, "СвДовер")
    if attorney_node is not None:
        signer["attorney"] = {
            "number": _value(attorney_node, "НомерДовер"),
            "date": format_date(_value(attorney_node, "ДатаДовер")),
            "identifier": _value(attorney_node, "ИдентДовер"),
        }

    return {
        "id_file": id_file,
        "number": _value(info, "НомерТрН") or _value(info, "НомТрН"),
        "date": format_date(_value(info, "ДатаТрН")),
        "order_number": _value(info, "НомЗак"),
        "order_date": format_date(_value(info, "ДатаЗак")),
        "sod_oper": _value(info, "СодОпер"),
        "sender": sender,
        "consignee": consignee,
        "carrier": carrier,
        "customer": customer,
        "driver": _driver(_child(info, "СвВодит")),
        "vehicle": tractor,
        "trailer": trailer,
        "cargo": _cargo(cargo_node),
        "loading": _loading(loadings_node),
        "signer": signer,
        "is_expeditor": _value(sender_node, "ГОЭксп") == "1",
    }


def incoming_summary(title: Dict[str, Any]) -> str:
    """Короткая строка для окна: номер, стороны, число машин."""
    number = title.get("number") or "без номера"
    date = title.get("date") or "без даты"
    sender = title.get("sender", {}).get("name") or "грузоотправитель не указан"
    consignee = title.get("consignee", {}).get("name") or "грузополучатель не указан"
    vehicles = len(title.get("cargo") or [])
    return (f"№ {number} от {date}: {sender} → {consignee}, "
            f"машин: {vehicles}")


__all__ = ["IncomingTitleError", "incoming_summary", "parse_title"]
