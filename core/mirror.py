#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Зеркало данных: Экспедиторство / Разовая аренда → клиентские типы (ШАГ FIX-4).

Зачем это нужно
---------------
Оператор заполняет один и тот же рейс дважды: сначала в «Экспедиторстве»
(договор с перевозчиком) или в «Разовой аренде» (договор аренды ТС с
экипажем на один рейс), потом в окне клиентского типа (приложение к
генеральному договору или заявка генподрядчику). Списки машин (VIN),
адреса погрузок и выгрузок, водитель и автовоз в этих документах совпадают,
и вводить их второй раз — потеря времени.

Этот модуль — «ядро» зеркала: без Qt, без диалогов, без записи в интерфейс.
Он умеет три вещи:

  1. **собрать источник** — данные вкладок окна-источника в словарь по
     разделам: для Экспедиторства это ``collect_source``, для остальных
     источников — сборщик из карт (``collect_source_for``);
  2. **построить план переноса** — что и куда кладём, по картам соответствия
     (карты живут в приватной части проекта, см. TARGETS_MODULE);
  3. **найти конфликты** — что в целевом окне уже заполнено и отличается
     (collect_conflicts).

Нажатие кнопки, диалог конфликтов и раскладка по вкладкам живут в
ui/windows/base_window.py: ядро не знает ни про кнопки, ни про QMessageBox.

Карты целевых типов — приватная часть
-------------------------------------
Движок не знает ни одного клиентского ключа: какие типы принимают зеркало
и что именно в них переносится, описано в модуле ``core.mirror_targets``
(приватная папка проекта). Он ищется лениво при первом обращении
(``supported_targets()``, ``target_profiles()``); нет модуля — зеркало
просто не находит целей, и Экспедиторство продолжает работать.

Источники зеркала
-----------------
Публичный источник — Экспедиторство (``SOURCE_TYPE``). Другие источники
добавляются картами: ``SOURCE_COLLECTORS`` (ключ типа → сборщик разделов)
и ``SOURCE_LABELS`` (ключ типа → подпись кнопки). Сборщик источника обязан
вернуть ТОТ ЖЕ словарь разделов, что ``collect_source`` у Экспедиторства:
driver, vehicles, loadings, unloadings, tractor, trailer, contract. Поэтому
карты планов (FORM for target) одни на все источники: новая цель не знает,
из какого окна пришли данные.

Что НЕ переносится (осознанно)
------------------------------
  * **стоимость** — price_input / price_without_vat / price_with_vat /
    vat_rate / vat_rate_num / payment_days. У каждого типа свой порядок
    расчёта и своя ставка НДС: перенесённая сумма «как было» разошлась бы
    с бланком молча;
  * **реквизиты сторон** — customer / carrier. В бланках клиентских типов
    стороны ФИКСИРОВАНЫ, поэтому переносить туда заказчика экспедиторского
    договора значило бы напечатать в документе чужую сторону;
  * **особые условия** — special_conditions: они относятся к конкретному
    договору, а не к рейсу.

Обратное зеркало (клиентский тип → Экспедиторство) в этом шаге НЕ
делается: источник пока только Экспедиторство (SOURCE_TYPE).

Границы модуля
--------------
Ни один публичный метод не поднимает исключений: недоступная вкладка,
падение её get_data(), окно-заглушка вместо настоящего — всё это даёт
пустой раздел и запись в лог с именем раздела и типом ошибки. Сами данные
(ФИО, адреса, VIN, номера) в лог не попадают — только имена полей и
количества (AGENTS.md § 3.3).
"""

import importlib
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from core.utils.address_utils import normalize_salon_text

logger = logging.getLogger("core.mirror")

#: Знаки препинания в адресе: при сравнении записей справочника они
#: разделяют слова так же, как пробелы («ул.Ленина» == «ул. Ленина»).
_NON_ALNUM_RE = re.compile(r"[^0-9a-zа-я]+")

#: Источник — пока только Экспедиторство.
SOURCE_TYPE = "perevozka"

#: Модуль с картами целевых типов (приватная часть проекта).
#: Здесь только имя: сам импорт — ленивый, внутри ``_load_targets()``.
TARGETS_MODULE = "core.mirror_targets"

#: Человекочитаемые названия разделов источника — для сообщений в логе.
SOURCE_SECTIONS: Dict[str, str] = {
    "driver": "водитель",
    "vehicles": "перевозимые ТС",
    "loadings": "погрузки",
    "unloadings": "выгрузки",
    "tractor": "тягач",
    "trailer": "полуприцеп",
    "contract": "условия договора",
}

#: Найдённый модуль карт (None — ещё не искали; False — искали и не нашли).
_targets_module: Any = None

#: Причина, по которой карт нет (для сообщений инструменту и в лог).
_targets_error: str = ""


@dataclass
class MirrorPlan:
    """План переноса: что кладём в целевые вкладки и что этому мешает."""

    #: {ключ_вкладки: {поле: значение}} — что переносим.
    tabs: Dict[str, Dict[str, Any]]
    #: [(вкладка, поле, старое, новое)] — конфликты.
    conflicts: List[tuple] = field(default_factory=list)

    def field_count(self) -> int:
        """Сколько полей всего в плане (для лога и отчёта)."""
        return sum(len(data) for data in self.tabs.values())


@dataclass(frozen=True)
class FieldProfile:
    """
    Как сравнивать значение поля цели с тем, что несёт план.

    Простое равенство тут не работает: целевые вкладки отдают данные своими
    ключами и своими структурами — адреса погрузки одной цели приходят
    списком строк, грузополучатели — списком словарей {name, address},
    машины другой — списком словарей {brand_model, vin}. Поэтому у поля
    есть профиль: для списков — по каким вложенным ключам сравнивать.

    Списки строк (машины) сравниваются ПОСТРОЧНО: ``row_key`` называет поле,
    которое опознаёт строку (у машин это VIN). Тогда одна изменённая или
    удалённая машина — один конфликт с парой «было / стало» именно этой
    строки, а не «список из семи строк стал списком из семи строк». Ключ
    строки — клиентское поле, поэтому его задаёт карта цели (приватная
    часть), а ядро только применяет правило.

    :param keys: ключи вложенных словарей (пусто — поле сравнивается как есть).
    :param row_key: поле-опознаватель строки списка (пусто — список
        сравнивается целиком, как раньше).
    """

    keys: Tuple[str, ...] = ()
    row_key: str = ""

    def signature(self, value: Any) -> Tuple[str, ...]:
        """
        Приводит значение к кортежу строк для сравнения.

        Пустые элементы списка отбрасываются: вкладка отдаёт только
        заполненные строки, а план может нести пустые — это не различие.
        """
        if value is None:
            return ()
        if isinstance(value, (list, tuple)):
            return tuple(
                _item_signature(item, self.keys) for item in value
                if not _is_empty(item, self.keys)
            )
        return (text(value),)

    def row_identity(self, item: Any) -> str:
        """
        Ключ строки списка — по нему сопоставляются строки цели и плана.

        Строка с заполненным ``row_key`` (VIN) опознаётся по нему. Строка
        без него (VIN не распознан) сопоставляется по полному отпечатку
        своих полей: иначе две разные машины без VIN считались бы одной,
        а повторное зеркало плодило бы дубли.
        """
        if isinstance(item, Mapping) and self.row_key:
            value = text(item.get(self.row_key))
            if value:
                return "key\x1f" + value
        return "row\x1f" + _item_signature(item, self.keys)

    def row_changed(self, old_item: Any, new_item: Any) -> bool:
        """Отличается ли содержимое строк с ОДНИМ И ТЕМ ЖЕ опознавателем."""
        return (_item_signature(old_item, self.keys)
                != _item_signature(new_item, self.keys))

    def row_changes(self, old_rows: Any, new_rows: Any) -> List[Tuple[Any, Any]]:
        """
        Построчные различия: [(старая_строка, новая_строка)].

        В список попадают только ИЗМЕНЕНИЯ и УДАЛЕНИЯ: добавление строки
        ничего в цели не затирает, поэтому конфликтом не считается (цель
        дополняет список сама — см. ``fill_mirror_data`` у вкладки-цели).
        Удалённая строка отдаётся парой (строка, {}).

        Строки без опознавателя сопоставляются по отпечатку: правка такой
        строки выглядит как «удаление + добавление» — и это честно, потому
        что опознать её иначе нельзя.
        """
        old_items = [item for item in _as_rows(old_rows)
                     if isinstance(item, Mapping)]
        new_items = [item for item in _as_rows(new_rows)
                     if isinstance(item, Mapping)]

        buckets: Dict[str, List[Any]] = {}
        for item in old_items:
            buckets.setdefault(self.row_identity(item), []).append(item)

        changes: List[Tuple[Any, Any]] = []
        for item in new_items:
            bucket = buckets.get(self.row_identity(item))
            if not bucket:
                continue                    # добавление — не перезапись
            old_item = bucket.pop(0)
            if self.row_changed(old_item, item):
                changes.append((old_item, item))

        for bucket in buckets.values():
            for old_item in bucket:         # этих строк в источнике больше нет
                changes.append((old_item, {}))
        return changes


#: Порядок вкладок в плане: по нему же идёт раскладка по вкладкам окна.
TAB_ORDER: Tuple[str, ...] = (
    "customer_tab",
    "cargo_tab",
    "route_tab",
    "driver_tab",
    "vehicle_tab",
    "price_tab",
)


# ─────────────────────────────────────────────────────────────
# Карты целевых типов (приватная часть проекта)
# ─────────────────────────────────────────────────────────────

def _load_targets():
    """
    Модуль с картами целевых типов или False, если его нет.

    Карты (какие типы принимают зеркало, что и куда переносится) лежат
    в приватной части проекта: состав вкладок клиентских типов —
    коммерческая информация. Здесь остаётся движок: он одинаков для всех
    целей и не знает ни одного клиентского ключа.

    Импорт ленивый и запоминается: модуль подключается ровно один раз,
    а его отсутствие — нормальный режим ядра, а не ошибка.
    """
    global _targets_module, _targets_error

    if _targets_module is not None:
        return _targets_module

    try:
        _targets_module = importlib.import_module(TARGETS_MODULE)
    except Exception as exc:  # noqa: BLE001 — без карт зеркало просто недоступно
        _targets_module = False
        _targets_error = f"{type(exc).__name__}: {exc}"
        logger.info(
            "Зеркало: карты целевых типов недоступны (%s) — переносить некуда",
            _targets_error,
        )

    return _targets_module


def supported_targets() -> frozenset:
    """
    Целевые типы, поддерживающие зеркало.

    Пустое множество — приватной части нет: зеркалить некуда, и кнопка
    зеркала сообщает об этом, а не падает.
    """
    module = _load_targets()
    if not module:
        return frozenset()
    return frozenset(getattr(module, "SUPPORTED_TARGETS", ()) or ())


def target_profiles() -> Mapping[str, Mapping[str, Mapping[str, "FieldProfile"]]]:
    """Карты сравнения полей цели (пусто — если карт нет).

    Устройство: тип цели → ключ вкладки → имя поля → профиль сравнения.
    """
    module = _load_targets()
    if not module:
        return {}
    return getattr(module, "TARGET_PROFILES", {}) or {}


def targets_error() -> str:
    """Почему карт нет (пустая строка — карты есть или ещё не искали)."""
    return _targets_error


# ─────────────────────────────────────────────────────────────
# Источники зеркала (публичный + добавленные картами)
# ─────────────────────────────────────────────────────────────

#: Название публичного источника в родительном падеже — для кнопки и
#: сообщений («Отзеркалить из …», «Данные перенесены из …»). Остальные
#: названия живут в картах (``SOURCE_TITLES``): имена клиентских окон в
#: публичном коде не хранятся.
DEFAULT_SOURCE_TITLE = "Экспедиторства"

#: Разделы источника — те же для любого источника (см. collect_source).
SOURCE_KEYS: Tuple[str, ...] = (
    "driver", "vehicles", "loadings", "unloadings",
    "tractor", "trailer", "contract",
)


def _source_collectors() -> Dict[str, Any]:
    """Сборщики разделов непубличных источников: {ключ типа: функция}."""
    module = _load_targets()
    if not module:
        return {}
    collectors = getattr(module, "SOURCE_COLLECTORS", {}) or {}
    if not isinstance(collectors, Mapping):
        return {}
    return {text(key): value for key, value in collectors.items()
            if text(key) and callable(value)}


def supported_sources() -> frozenset:
    """
    Типы окон-источников, с которых можно зеркалить.

    Публичный источник — Экспедиторство; остальные добавляют карты
    (приватная часть). Без карт множество содержит только Экспедиторство,
    поэтому зеркало продолжает работать как раньше.
    """
    return frozenset({SOURCE_TYPE} | set(_source_collectors()))


def source_titles() -> Dict[str, str]:
    """
    Названия источников в родительном падеже: {ключ: «Экспедиторства»}.

    Из этих названий строятся подпись кнопки («Отзеркалить из …») и текст
    сообщений. Экспедиторство — публичное название; для остальных источников
    название берётся из карт (``SOURCE_TITLES``). Источник без названия
    получает свой ключ — кнопка всё равно появляется: лучше некрасивая
    подпись, чем потерянная возможность переноса.
    """
    titles: Dict[str, str] = {SOURCE_TYPE: DEFAULT_SOURCE_TITLE}
    module = _load_targets()
    extra = getattr(module, "SOURCE_TITLES", {}) if module else {}
    if isinstance(extra, Mapping):
        for key, value in extra.items():
            name = text(key)
            title = text(value)
            if name and title:
                titles[name] = title
    return titles


def source_labels() -> Dict[str, str]:
    """
    Подписи кнопок зеркала: {ключ источника: «Отзеркалить из …»}.

    Ключи — ВСЕ поддержанные источники: источник без названия в картах
    не теряется, для него подпись строится из ключа.
    """
    titles = source_titles()
    labels: Dict[str, str] = {}
    for key in [SOURCE_TYPE] + sorted(supported_sources() - {SOURCE_TYPE}):
        labels[key] = f"Отзеркалить из {titles.get(key) or key}"
    return labels


def source_title(source_type: str) -> str:
    """Название источника для сообщений («Экспедиторства» и т. п.)."""
    key = text(source_type) or SOURCE_TYPE
    return source_titles().get(key) or key


def _empty_source() -> Dict[str, Any]:
    """Пустой источник: все разделы на месте, но пустые."""
    return {
        "driver": {},
        "vehicles": [],
        "loadings": [],
        "unloadings": [],
        "tractor": {},
        "trailer": {},
        "contract": {},
    }


def _normalize_source(value: Any) -> Dict[str, Any]:
    """
    Словарь разделов источника — ровно те ключи и типы, что у collect_source.

    Сборщик из карт может прислать неполный словарь (вкладку не тронули,
    раздел пуст). Приводим его к тому же виду, что у Экспедиторства:
    блоки — словари, списки — списки. Лишние ключи не мешают.
    """
    if not isinstance(value, Mapping):
        return _empty_source()

    normalized = _empty_source()
    for key in SOURCE_KEYS:
        section = value.get(key)
        if key in ("vehicles", "loadings", "unloadings"):
            normalized[key] = _as_list(section)
        else:
            normalized[key] = _as_mapping(section)
    return normalized


def collect_source_for(window: Any, source_type: str) -> Dict[str, Any]:
    """
    Данные окна-источника по ключу его типа (словарь разделов).

    Экспедиторство собирается публичным ``collect_source``; остальные типы —
    сборщиком из карт. Неизвестный тип или упавший сборщик дают пустой
    источник: зеркало сообщает «данных нет», а не падает.
    """
    key = text(source_type)
    if not key:
        return _empty_source()

    if key == SOURCE_TYPE:
        return collect_source(window)

    collector = _source_collectors().get(key)
    if collector is None:
        logger.info(
            "Зеркало: тип источника %r не поддержан (карты: %s)",
            key, sorted(supported_sources()),
        )
        return _empty_source()

    try:
        data = collector(window)
    except Exception as exc:  # noqa: BLE001 — источник не должен ронять зеркало
        logger.error(
            "Зеркало: источник %r не собрал данные (%s) — перенос пропущен",
            key, type(exc).__name__,
        )
        return _empty_source()

    return _normalize_source(data)


def _plan_builder(target_type: str) -> Optional[Any]:
    """Функция «источник → план» для целевого типа (None — типа нет)."""
    module = _load_targets()
    if not module:
        return None
    builders = getattr(module, "PLAN_BUILDERS", {}) or {}
    return builders.get(str(target_type))


def __getattr__(name: str):
    """
    Совместимость имён модуля: ``from core.mirror import SUPPORTED_TARGETS``.

    ``SUPPORTED_TARGETS`` и ``TARGET_PROFILES`` теперь живут в приватном
    модуле карт, а функции планов (``plan_for_<тип>`` и подобные) — там же,
    под своими именами. Старые вызовы (в том числе тесты приватной части)
    обязаны работать, поэтому неизвестное имя модуля разрешается здесь:
    сначала два словаря движка, затем атрибут приватного модуля.
    """
    if name == "SUPPORTED_TARGETS":
        return supported_targets()
    if name == "TARGET_PROFILES":
        return target_profiles()

    module = _load_targets()
    if module is not None and hasattr(module, name):
        return getattr(module, name)

    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")



# ─────────────────────────────────────────────────────────────
# Значения: пустота, текст, числа
# ─────────────────────────────────────────────────────────────

def text(value: Any) -> str:
    """
    Значение строкой без обрамляющих пробелов.

    None, bool и нестроковые пустые значения дают "": bool — это флажок
    интерфейса, а не данные (в форме такого поля нет), а 0 — наоборот,
    значение, поэтому ноль остаётся «0».
    """
    if value is None or isinstance(value, bool):
        return ""
    return str(value).strip()


def is_empty(value: Any) -> bool:
    """
    Пустое ли значение — None, пустая строка, пустой список, bool.

    Ноль, ноль целых и «0» заполненными НЕ считаются пустыми: это значения
    ставки, суммы или года. Правило одно для всего модуля (в том числе для
    кнопки в шапке окна: пустые поля формы её включают).
    """
    if value is None or isinstance(value, bool):
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, tuple, dict, set)):
        return len(value) == 0
    return False


def _is_empty(item: Any, keys: Tuple[str, ...]) -> bool:
    """
    Пустой ли элемент списка.

    У словарей с профилем «пустой» — тот, где пусты ВСЕ перечисленные ключи:
    строка таблицы без наименования и без адреса точкой не считается.
    """
    if isinstance(item, Mapping):
        if keys:
            return all(is_empty(item.get(key)) for key in keys)
        return all(is_empty(value) for value in item.values())
    return is_empty(item)


def _item_signature(item: Any, keys: Tuple[str, ...]) -> str:
    """Строковый отпечаток одного элемента списка (для сравнения)."""
    if isinstance(item, Mapping) and keys:
        # Разделитель — «\x1f»: он не встречается в данных и не даёт
        # склеек вида «AB» + «C» == «A» + «BC».
        return "\x1f".join(text(item.get(key)) for key in keys)
    return text(item)


def _as_rows(value: Any) -> List[Any]:
    """Значение списком строк (не список — пустой список)."""
    if isinstance(value, (list, tuple)):
        return list(value)
    return []


def _address_key(value: Any) -> str:
    """
    Адрес-отпечаток для сопоставления записей справочника.

    Регистр, «ё», кавычки и знаки препинания не должны мешать увидеть, что
    «г. Москва, ул. Ленина, д. 5» и «г.Москва ул.Ленина д.5» — один адрес.
    Правило одно на источник и цель: сравнение идёт по буквам и цифрам.
    """
    normalized = normalize_salon_text(value)
    return _NON_ALNUM_RE.sub(" ", normalized).strip()


def _record_id(record: Mapping) -> Any:
    """
    id записи справочника из словаря.

    Справочник отдаёт ключ ``id`` (db.crud.addresses.get_addresses), а строка
    точки Экспедиторства хранит ту же ссылку ключом ``address_id``. Оба
    имени — одна и та же ссылка, и путать их нельзя.
    """
    for key in ("id", "address_id"):
        value = record.get(key)
        if not is_empty(value):
            return value
    return ""


def address_link(record_id: Any, address: Any,
                 directory: Iterable[Mapping] = ()) -> Tuple[Any, str]:
    """
    Ссылка точки на запись справочника адресов: (id_записи, адрес).

    Зеркало переносит точки погрузки/выгрузки вместе со ссылкой на запись
    справочника, а не только текстом: по ссылке видно, что цель смотрит на
    ТУ ЖЕ запись, а не на похожую строку. Правила:

      * адреса нет — ссылки нет: ("", ""). Точка без адреса точкой не является;
      * у записи с этим id тот же адрес — ссылка остаётся как пришла;
      * id нет или он от другой записи (другой справочник, старая запись) —
        запись ищется по НОРМАЛИЗОВАННОМУ адресу среди известных: ссылка
        переносится на найденную запись;
      * не нашлось — возвращается исходная ссылка (или пусто). Новые записи
        справочника зеркало НЕ создаёт: дублей в справочнике не появляется.

    :param record_id: id записи из источника (может быть пустым).
    :param address: отображаемый адрес точки.
    :param directory: записи справочника, известные этой стороне. id берётся
        ключом ``id`` или ``address_id`` — это одна и та же ссылка.
    :return: (id записи или "", адрес строкой).
    """
    address_text = text(address)
    if not address_text:
        return "", ""

    wanted = _address_key(address_text)
    records = [item for item in directory or () if isinstance(item, Mapping)]

    record_id = record_id if not is_empty(record_id) else ""
    if record_id != "":
        for record in records:
            if text(_record_id(record)) != text(record_id):
                continue
            if _address_key(record.get("address")) == wanted:
                return record_id, address_text

    for record in records:
        if _address_key(record.get("address")) == wanted:
            found = _record_id(record)
            if not is_empty(found):
                return found, address_text

    return record_id, address_text


# ─────────────────────────────────────────────────────────────
# Чтение источника (MainWindow — Экспедиторство)
# ─────────────────────────────────────────────────────────────

def _section_data(window: Any, tab_attr: str, method: str,
                  section: str) -> Any:
    """
    Значение раздела источника: window.<tab_attr>.<method>().

    Ничего не поднимает наверх: окна может не быть, у вкладки может не быть
    метода, а сам метод может упасть — раздел останется пустым, а причина
    попадёт в лог. Значения данных в лог не пишутся: только имена.
    """
    if window is None:
        return None

    # getattr с default ловит только отсутствие атрибута, но не исключение
    # из свойства: у окна-заглушки вкладка может быть property, которое
    # падает. Ловим и это — раздел просто останется пустым.
    try:
        tab = getattr(window, tab_attr, None)
    except Exception as e:  # noqa: BLE001 — источник не должен ронять зеркало
        logger.error(
            "Зеркало: вкладка %r недоступна (%s) — раздел «%s» пуст",
            tab_attr, type(e).__name__, SOURCE_SECTIONS.get(section, section),
        )
        return None

    if tab is None:
        logger.debug("Зеркало: вкладки %r нет — раздел «%s» пуст",
                     tab_attr, SOURCE_SECTIONS.get(section, section))
        return None

    getter = getattr(tab, method, None)
    if getter is None:
        logger.warning(
            "Зеркало: у вкладки %r нет метода %s() — раздел «%s» пуст",
            tab_attr, method, SOURCE_SECTIONS.get(section, section),
        )
        return None

    try:
        return getter()
    except Exception as e:  # noqa: BLE001 — источник не должен ронять зеркало
        logger.error(
            "Зеркало: вкладка %r не отдала данные (%s) — раздел «%s» пуст",
            tab_attr, type(e).__name__, SOURCE_SECTIONS.get(section, section),
        )
        return None


def _as_list(value: Any) -> List[Any]:
    """
    Значение списком.

    Вкладка «Перевозимые автомобили» отдаёт список машин напрямую, но
    старые вызовы (и тесты) могут положить его в словарь ключом vehicles —
    принимаем обе формы.
    """
    if isinstance(value, (list, tuple)):
        return list(value)
    if isinstance(value, Mapping):
        inner = value.get("vehicles")
        if isinstance(inner, (list, tuple)):
            return list(inner)
    return []


def _as_mapping(value: Any) -> Dict[str, Any]:
    """Значение словарём (иначе пустой словарь)."""
    return dict(value) if isinstance(value, Mapping) else {}


def collect_source(main_window: Any) -> Dict[str, Any]:
    """
    Данные из MainWindow (Экспедиторство) в словарь по разделам.

    Используются публичные методы вкладок окна «Экспедиторство»:

        main_window.driver_tab.get_data()
        main_window.vehicles_tab.get_data()
        main_window.contract_tab.get_loadings()
        main_window.contract_tab.get_unloadings()
        main_window.trailer_tab.get_tractor_data()
        main_window.trailer_tab.get_trailer_data()
        main_window.contract_tab.get_data()

    Метод MainWindow._collect_data() здесь НЕ используется: он собирает
    ContractData для генератора (с приведением точек и городом) — для
    зеркала это лишнее преобразование, а приватный метод точки входа
    связал бы ядро с конкретным окном.

    :param main_window: окно «Экспедиторство» (MainWindow) или его замена.
    :return: словарь разделов driver, vehicles, loadings, unloadings,
        tractor, trailer, contract. Ключи есть всегда, значения могут быть
        пустыми: отсутствующая вкладка не ломает сборку.
    """
    source: Dict[str, Any] = {
        "driver": _as_mapping(_section_data(main_window, "driver_tab", "get_data", "driver")),
        "vehicles": _as_list(_section_data(main_window, "vehicles_tab", "get_data", "vehicles")),
        "loadings": _as_list(
            _section_data(main_window, "contract_tab", "get_loadings", "loadings")
        ),
        "unloadings": _as_list(
            _section_data(main_window, "contract_tab", "get_unloadings", "unloadings")
        ),
        "tractor": _as_mapping(
            _section_data(main_window, "trailer_tab", "get_tractor_data", "tractor")
        ),
        "trailer": _as_mapping(
            _section_data(main_window, "trailer_tab", "get_trailer_data", "trailer")
        ),
        "contract": _as_mapping(
            _section_data(main_window, "contract_tab", "get_data", "contract")
        ),
    }

    logger.info(
        "Зеркало: источник собран — машин=%s, погрузок=%s, выгрузок=%s, "
        "водитель=%s, тягач=%s, прицеп=%s",
        len(source["vehicles"]),
        len(source["loadings"]),
        len(source["unloadings"]),
        "да" if text(source["driver"].get("full_name")) else "нет",
        "да" if text(source["tractor"].get("plate_number")) else "нет",
        "да" if text(source["trailer"].get("plate_number")) else "нет",
    )
    return source


def source_has_data(source: Mapping[str, Any]) -> bool:
    """
    Есть ли в источнике хоть что-то, что имеет смысл переносить.

    Признаки — VIN машины и адрес погрузки или выгрузки (как в задании).
    Пустой договор Экспедиторства зеркалить нечего: перенос возвращает None,
    а подсказка кнопки в шапке говорит, чего не хватает (сама кнопка
    остаётся активной — выключенная ничего не объяснила бы).
    """
    if not isinstance(source, Mapping):
        return False

    vehicles = source.get("vehicles")
    for vehicle in (vehicles if isinstance(vehicles, (list, tuple)) else []):
        if isinstance(vehicle, Mapping) and text(vehicle.get("vin")):
            return True

    for section in ("loadings", "unloadings"):
        points = source.get(section)
        for point in (points if isinstance(points, (list, tuple)) else []):
            if isinstance(point, Mapping) and text(point.get("address")):
                return True

    return False


def _first_point(source: Mapping[str, Any], section: str) -> Dict[str, Any]:
    """Первая точка раздела источника (пустой словарь, если точек нет)."""
    points = source.get(section)
    if not isinstance(points, (list, tuple)):
        return {}
    for point in points:
        if isinstance(point, Mapping):
            return dict(point)
    return {}


def _contract_field(source: Mapping[str, Any], key: str) -> str:
    """Поле раздела «условия договора» источника строкой."""
    contract = source.get("contract")
    if not isinstance(contract, Mapping):
        return ""
    return text(contract.get(key))


def loading_plan_date(source: Mapping[str, Any]) -> str:
    """
    Плановая дата погрузки источника — та, которую ждёт целевое окно.

    В «Экспедиторстве» дат две, и путать их нельзя:

      * ``contract["date"]`` — дата САМОГО договора (шапка бланка). В цели она
        уходит в поле даты заявки и к погрузке отношения не имеет;
      * ``contract["loading_plan_date"]`` — «Плановая дата и время подачи
        транспортного средства под погрузку». Именно её печатает бланк
        Экспедиторства и именно её ждёт поле даты погрузки целей: у Формики
        «Плановая дата погрузки», у Логистикса «Дата погрузки».

    Дефект 05.11.2026: карты зеркала не переносили плановую дату вовсе, и в
    цели оставалось ЗАВОДСКОЕ значение поля — сегодняшнее число, совпадавшее
    с датой договора. Оператор видел «дата погрузки = дата договора».

    Запасной источник — дата ПЕРВОЙ погрузки (``loadings[0]["date"]``): она
    нужна старым записям, где плановая дата не заполнялась. Дата договора не
    подставляется ни основным путём, ни запасным — иначе ошибка вернулась бы.

    :param source: собранные данные источника (см. ``collect_source``).
    :return: дата ISO, как её отдаёт вкладка, или "" — если дат нет вовсе.
    """
    if not isinstance(source, Mapping):
        return ""

    plan_date = _contract_field(source, "loading_plan_date")
    if plan_date:
        return plan_date
    return text(_first_point(source, "loadings").get("date"))


#: Разделитель окна времени: «08:00-20:00», «08:00 – 20:00», «с 8:00 до 20:00».
_TIME_RANGE_SPLIT = re.compile(r"\s*(?:-|–|—|\bпо\b|\bдо\b)\s*", re.IGNORECASE)

#: Приставка «с» перед временем начала: «с 08:00» → «08:00».
_TIME_PREFIX = re.compile(r"^(?:с)\s+", re.IGNORECASE)


def split_time_window(value: Any) -> Tuple[str, str]:
    """
    Окно времени строкой → («с», «по»): «08:00-20:00» → («08:00», «20:00»).

    Точки маршрута Экспедиторства хранят время ОДНИМ окном
    (``time_window``), а целевые вкладки — двумя полями «с» и «по».
    Понимаем дефис (в том числе длинный), «по» и «до»: оператор пишет
    по-разному, терять время из-за тире нельзя.

    Одно значение («09:00») считается началом, конец пустой. Пустая строка —
    («», «»). Формат не проверяется: целевая вкладка сама сообщит, если
    время не «ЧЧ:ММ» (``_set_time`` пишет warning и не трогает поле).
    """
    raw = text(value)
    if not raw:
        return "", ""

    parts = _TIME_RANGE_SPLIT.split(raw, maxsplit=1)
    cleaned = [_TIME_PREFIX.sub("", part).strip() for part in parts]
    if len(cleaned) == 1:
        return cleaned[0], ""
    return cleaned[0], cleaned[1]


def loading_plan_time(source: Mapping[str, Any]) -> Tuple[str, str]:
    """
    Плановое окно погрузки источника: («с», «по»).

    Основной путь — поля раздела «условия договора»
    (``loading_plan_time_from`` / ``loading_plan_time_to``): их печатает бланк
    Экспедиторства и их ждут цели. Запасной путь — окно времени ПЕРВОЙ
    погрузки: у старых записей плановое время не заполнялось.

    Дефект 04.12.2026 (тот же класс, что дата погрузки 05.11.2026): карты
    зеркала время погрузки не переносили, и в целях оставалось заводское
    «08:00–20:00» — независимо от данных рейса.
    """
    start = _contract_field(source, "loading_plan_time_from")
    end = _contract_field(source, "loading_plan_time_to")
    if start or end:
        return start, end
    return split_time_window(_first_point(source, "loadings").get("time_window"))


def unloading_plan_date(source: Mapping[str, Any]) -> str:
    """
    Плановая дата завершения выгрузки — та, которую ждут целевые окна.

    Правило то же, что у даты погрузки (``loading_plan_date``), и по той же
    причине. Дефект 07.12.2026: карты зеркала ключ у движка берут, а движок
    смотрел ТОЛЬКО на даты точек выгрузки. Поле вкладки «Договор»
    «Плановая дата завершения выгрузки» (``contract["unloading_plan_date"]``)
    не переносилось вовсе, и в целях (Формика, Логистикс Рус) оставалось
    заводское «сегодня + 3»: оператор либо вписывал дату второй раз, либо
    отправлял контрагенту документ с чужим сроком.

    Основной путь — поле договора: именно его печатает бланк Экспедиторства
    в строке «Плановая дата завершения выгрузки». Запасной — дата ПЕРВОЙ
    выгрузки, у которой она заполнена: он нужен старым записям, где
    плановое поле не заполнялось. Дата договора не подставляется ни
    основным путём, ни запасным — это ровно та ошибка, что была с датой
    погрузки.

    :param source: собранные данные источника (см. ``collect_source``).
    :return: дата ISO, как её отдаёт вкладка, или "" — если дат нет вовсе.
    """
    if not isinstance(source, Mapping):
        return ""

    plan_date = _contract_field(source, "unloading_plan_date")
    if plan_date:
        return plan_date

    points = source.get("unloadings")
    for point in (points if isinstance(points, (list, tuple)) else []):
        if not isinstance(point, Mapping):
            continue
        value = text(point.get("date"))
        if value:
            return value
    return ""


def unloading_plan_time(source: Mapping[str, Any]) -> Tuple[str, str]:
    """
    Окно времени выгрузки: («с», «по») из ``time_window`` первой выгрузки.

    Пусто, если у выгрузки время не заполнено. Отдельного планового окна
    выгрузки в Экспедиторстве нет (в отличие от погрузки), поэтому время
    всегда берётся у точки. Дату движок берёт из поля договора, а время —
    из первой выгрузки: в цели дата и время попадают в одни и те же поля,
    и разойтись им негде.
    """
    return split_time_window(_first_point(source, "unloadings").get("time_window"))


def _drop_empty(data: Mapping[str, Any]) -> Dict[str, Any]:
    """Поля плана без пустых значений: пустое место значения не несёт."""
    return {key: value for key, value in data.items() if not is_empty(value)}


# ─────────────────────────────────────────────────────────────
# Поля водителя (общие для источника и целей)
# ─────────────────────────────────────────────────────────────

#: Поля водителя: у целевых вкладок те же ключи, что у вкладки
#: Экспедиторства (ui/tabs/driver_tab.py). Карты целей берут этот
#: список из движка, чтобы ключи не разъезжались между типами.
DRIVER_FIELDS: Tuple[str, ...] = (
    "full_name",
    "birth_date",
    "birth_place",
    "document_type",
    "document_country",
    "passport_series",
    "passport_number",
    "passport_issue_date",
    "document_expiry_date",
    "passport_issuer",
    "passport_code",
    "registration_address",
    "license_series",
    "license_number",
    "license_issue_date",
    "license_expiry_date",
    "license_categories",
    "phone",
)


def carrier_id(value: Any) -> Any:
    """
    Основной перевозчик водителя для плана зеркала.

    Пустое значение (None, пустая строка, 0, мусор) даёт "": поле тогда
    в план не попадает вовсе. Число остаётся числом — в целевой вкладке
    это id записи того же справочника carriers, и сравнивать его надо
    с id, а не со строкой.

    Переносится именно ССЫЛКА на перевозчика, а не его реквизиты: стороны
    договора зеркало не переносит (в бланках клиентских типов стороны
    фиксированы), а привязка водителя — часть карточки водителя.
    """
    if value is None or isinstance(value, bool):
        return ""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return ""
    return number if number > 0 else ""


def _keep_target_carrier(plan: MirrorPlan, target_window: Any) -> None:
    """
    Не перезаписывает основной перевозчик, уже выбранный в цели.

    План несёт default_carrier_id водителя источника. Если у целевой вкладки
    своё значение И ОНО ДРУГОЕ — поле убирается из плана и попадает
    в конфликты: перевозчика в цели мог выбрать оператор, и молча заменять
    его нельзя. Пустое значение цели конфликтом не считается — заполнить
    пустое поле можно молча (как и у остальных полей плана).

    Вкладка цели, которая такого поля не отдаёт вовсе (в форме водителя
    клиентских типов его нет), ничего не перезапишет: ключ просто
    не найдётся в её данных. Проверка на это и опирается.
    """
    fields = plan.tabs.get("driver_tab")
    if not fields or "default_carrier_id" not in fields:
        return

    current = _tab_data(target_window, "driver_tab")
    if "default_carrier_id" not in current:
        return

    old_value = current.get("default_carrier_id")
    new_value = fields.get("default_carrier_id")
    if is_empty(old_value) or text(old_value) == text(new_value):
        return

    fields.pop("default_carrier_id", None)
    if not fields:
        plan.tabs.pop("driver_tab", None)

    plan.conflicts.append(
        ("driver_tab", "default_carrier_id", old_value, new_value)
    )
    logger.info(
        "Зеркало: в цели уже выбран основной перевозчик — поле "
        "оставлено как есть, конфликт записан"
    )


def _field_pairs(keys: Any) -> Tuple[Tuple[str, str], ...]:
    """
    Пары «ключ источника → ключ цели» из описания полей.

    Карта цели называет поля либо перечнем одинаковых имён
    (``("brand_model", "vin")``), либо отображением, когда имена расходятся
    (``{"loading_address": "loading_point"}``). Обе формы допустимы: вторая
    нужна, чтобы поле источника и колонка цели назывались по-своему.
    """
    if isinstance(keys, Mapping):
        return tuple(
            (text(source), text(target)) for source, target in keys.items()
            if text(source) and text(target)
        )
    return tuple((text(key), text(key)) for key in keys or () if text(key))


def _vehicle_rows(vehicles: Any, keys: Any, *,
                  identifiers: Iterable[Tuple[str, str]] = (),
                  limit: Optional[int] = None) -> List[Dict[str, Any]]:
    """
    Машины источника строками целевой вкладки.

    Берутся только перечисленные ключи: у вкладки Экспедиторства машина
    богаче (госномер, год, цвет, тип, привязка к точкам), а в таблице
    груза цели есть марка/модель, VIN, точки и масса. Пустые поля в строку
    НЕ попадают: машина без точек и массы выглядит в плане ровно так же,
    как до появления этих колонок. Пустые строки (нет ни одного значения)
    отбрасываются, лишние — сверх ``limit``.

    :param vehicles: список машин источника (словари).
    :param keys: перечень полей или отображение {ключ источника: ключ цели}.
        Значения всегда приводятся к строке: это текстовые поля документа.
    :param identifiers: пары (ключ источника, ключ цели) для ССЫЛОК на
        записи справочников (id точек). Ссылки копируются как есть — это
        числа, и приводить их к строке значило бы терять тип.
    :param limit: сколько строк переносить (None — без предела). В бланк
        целевого типа помещается ограниченное число машин: лишние
        отбрасываются с записью в лог, а не молча.
    """
    pairs = _field_pairs(keys)
    links = tuple((text(source), text(target))
                  for source, target in identifiers or () if source and target)

    rows: List[Dict[str, Any]] = []
    dropped = 0
    for vehicle in (vehicles if isinstance(vehicles, (list, tuple)) else []):
        if not isinstance(vehicle, Mapping):
            continue

        row: Dict[str, Any] = {}
        for source, target in pairs:
            value = text(vehicle.get(source))
            if value:
                row[target] = value
        if not row:
            continue

        for source, target in links:
            link_value = vehicle.get(source)
            if not is_empty(link_value):
                row[target] = link_value

        if limit is not None and len(rows) >= int(limit):
            dropped += 1
            continue
        rows.append(row)

    if dropped:
        logger.info(
            "Зеркало: машин в источнике больше предела (%s) — лишние %s "
            "не переносятся", limit, dropped,
        )
    return rows


def _ordered_tabs(tabs: Mapping[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Вкладки плана в порядке TAB_ORDER; неизвестные — в конце."""
    ordered: Dict[str, Dict[str, Any]] = {}
    for key in TAB_ORDER:
        if tabs.get(key):
            ordered[key] = dict(tabs[key])
    for key, data in tabs.items():
        if key not in ordered and data:
            ordered[key] = dict(data)
    return ordered


# ─────────────────────────────────────────────────────────────
# Чтение цели и конфликты
# ─────────────────────────────────────────────────────────────

def _tab_data(window: Any, tab_key: str) -> Dict[str, Any]:
    """
    Текущие данные вкладки целевого окна.

    Вкладка ищется тем же способом, что и при раскладке плана
    (ui/windows/base_window.py::_tab_by_key): сначала метод окна, потом
    вкладки по порядку. Окно-заглушка вместо настоящего окна даст пустой
    словарь — это не ошибка зеркала.
    """
    getter = getattr(window, "_tab_by_key", None)
    tab = getter(tab_key) if callable(getter) else None
    if tab is None:
        return {}

    data_getter = getattr(tab, "get_data", None)
    if data_getter is None:
        return {}

    try:
        data = data_getter()
    except Exception as e:  # noqa: BLE001 — цель не должна ронять зеркало
        logger.error(
            "Зеркало: вкладка %r цели не отдала данные (%s)",
            tab_key, type(e).__name__,
        )
        return {}

    return dict(data) if isinstance(data, Mapping) else {}


def current_target_data(target_window: Any,
                        target_type: str) -> Dict[str, Dict[str, Any]]:
    """Текущие данные всех вкладок цели: {ключ вкладки: get_data()}."""
    # `TARGET_PROFILES` отдаётся модульным `__getattr__` (карты типов переехали
    # в приватный модуль), а он срабатывает ТОЛЬКО на доступ к атрибуту: чтение
    # глобального имени падало `NameError` — та же грабля, что в
    # services/recognition/import_service.py. Ниже — тот же вызов, что и в
    # `collect_conflicts`: ровно то, что вернул бы `__getattr__`.
    profiles = target_profiles().get(target_type) or {}
    data: Dict[str, Dict[str, Any]] = {}
    for key in profiles:
        data[key] = _tab_data(target_window, key)
    return data


def collect_conflicts(target_window: Any, plan: MirrorPlan,
                      *, target_type: str,
                      baseline: Optional[Mapping[str, Mapping[str, Any]]] = None
                      ) -> List[tuple]:
    """
    Возвращает [(ключ_вкладки, имя_поля, старое, новое)].

    Для каждого поля плана берётся текущее значение целевой вкладки
    (tab.get_data()): если оно ЗАПОЛНЕНО и отличается от того, что несёт
    план, — это конфликт, о котором спросят пользователя.

    Пустое текущее значение конфликтом не считается: заполнить пустое поле
    можно молча. Поля, которых в данных вкладки нет вовсе, пропускаются:
    раскладывать их некуда, и предупреждать о них не о чем.

    Поле-список строк (машины, профиль с ``row_key``) сравнивается
    ПОСТРОЧНО: изменённая или удалённая строка даёт свой конфликт с парой
    «было / стало» именно этой строки. Добавленные строки конфликтом не
    считаются: они ничего не затирают, а цель дополняет ими список сама.

    :param baseline: снимок данных вкладок сразу после открытия окна
        (заводские значения формы: сегодняшняя дата, имя заказчика).
        Значение, совпадающее со снимком, оператор не вводил — конфликтом
        оно не считается. None — сравнивать со снимком не нужно (кнопка
        «Отзеркалить», старые вызовы): поведение прежнее.
    """
    profiles: Mapping[str, Mapping[str, FieldProfile]] = (
        target_profiles().get(target_type) or {}
    )
    if not profiles:
        # Тип цели без профилей — это не цель зеркала (клиентский тип без
        # карты сравнения или само Экспедиторство): сравнивать нечего и предупреждать не о чем.
        logger.info(
            "Зеркало: у типа %r нет карты сравнения — конфликты не считаются",
            target_type,
        )
        return []

    conflicts: List[tuple] = []

    for tab_key, fields in plan.tabs.items():
        current = _tab_data(target_window, tab_key)
        if not current:
            continue

        tab_profiles: Mapping[str, FieldProfile] = profiles.get(tab_key) or {}
        base_tab = (baseline or {}).get(tab_key) or {}
        for name, new_value in fields.items():
            if name not in current:
                logger.debug(
                    "Зеркало: поле %s.%s в целевой вкладке отсутствует — "
                    "конфликт не проверяется", tab_key, name,
                )
                continue

            old_value = current.get(name)
            if is_empty(old_value):
                continue

            profile = tab_profiles.get(name) or FieldProfile()
            if (baseline is not None and name in base_tab
                    and profile.signature(old_value)
                    == profile.signature(base_tab.get(name))):
                # С момента открытия окна значение не менялось: это
                # заводское значение формы, а не ввод оператора.
                logger.debug(
                    "Зеркало: %s.%s совпадает со значением по умолчанию — "
                    "конфликтом не считается", tab_key, name,
                )
                continue

            if profile.row_key and _as_rows(old_value) and _as_rows(new_value):
                # Список строк (машины): конфликт — это КАЖДАЯ изменённая
                # или удалённая строка, а не «список стал другим списком».
                # Чистое добавление ничего в цели не затирает и конфликтом
                # не считается: цель дополняет список сама.
                for old_row, new_row in profile.row_changes(
                        old_value, new_value):
                    conflicts.append((tab_key, name, old_row, new_row))
                continue

            if profile.signature(old_value) != profile.signature(new_value):
                conflicts.append((tab_key, name, old_value, new_value))

    logger.info(
        "Зеркало: конфликтов найдено %s (цель=%s)", len(conflicts), target_type
    )
    return conflicts


# ─────────────────────────────────────────────────────────────
# Точка входа
# ─────────────────────────────────────────────────────────────

def mirror_from_source(target_window: Any,
                       target_type: str,
                       source_type: str = SOURCE_TYPE,
                       source_window: Any = None) -> Optional[MirrorPlan]:
    """
    Зеркало из окна-источника в окно цели: сбор, план, конфликты.

    Источник задаётся ключом типа окна. Публичный — Экспедиторство; другие
    источники (например, аренда) добавляют карты приватной части, и от них
    нужен только словарь разделов в том же виде, что ``collect_source``.

    :param target_window: окно цели (клиентский тип).
    :param target_type: ключ типа цели (ContractType.value).
    :param source_type: ключ типа окна-источника (по умолчанию Экспедиторство).
    :param source_window: окно источника. Обычно не передаётся: окно ищется
        само по типу (find_source_window / find_expedition_window), а
        аргумент нужен тестам и коду, который уже держит источник на руках.
    :return: MirrorPlan с планом и конфликтами или None, если:
        * target_type не в SUPPORTED_TARGETS;
        * source_type не поддержан или окно источника не найдено;
        * в источнике нет данных (все VIN и адреса пустые).
    """
    target = text(target_type)
    source_kind = text(source_type) or SOURCE_TYPE

    if target not in supported_targets():
        logger.info(
            "Зеркало: тип %r не поддержан — перенос пропущен (карты целей: %s)",
            target, sorted(supported_targets()) or "нет",
        )
        return None

    if source_kind not in supported_sources():
        logger.info(
            "Зеркало: источник %r не поддержан — перенос пропущен (источники: %s)",
            source_kind, sorted(supported_sources()) or "нет",
        )
        return None

    if source_window is None:
        # Импорт внутри функции: ссылка на окно разрешается в ui, а core
        # от ui зависеть не должен (на импорте это дало бы цикл ui ↔ core).
        from ui.windows.base_window import (
            find_expedition_window,
            find_source_window,
        )

        if source_kind == SOURCE_TYPE:
            # Отдельная функция — точка подмены в старых тестах и вызовах.
            source_window = find_expedition_window()
        else:
            source_window = find_source_window(source_kind)

    if source_window is None:
        logger.info(
            "Зеркало: окно-источник %r не найдено — перенос пропущен",
            source_kind,
        )
        return None

    source = collect_source_for(source_window, source_kind)
    if not source_has_data(source):
        logger.info(
            "Зеркало: в источнике %r нет данных (VIN и адреса пусты) — "
            "перенос пропущен",
            source_kind,
        )
        return None

    builder = _plan_builder(target)
    if builder is None:
        logger.info("Зеркало: у типа %r нет карты переноса", target)
        return None

    plan = builder(source)

    if not plan.tabs:
        logger.info("Зеркало: план пуст — перенос пропущен")
        return None

    plan.conflicts = collect_conflicts(target_window, plan, target_type=target)
    # Основной перевозчик цели не перезаписывается: заполненное значение
    # остаётся у цели и превращается в конфликт (ШАГ «Привязка водителей»).
    _keep_target_carrier(plan, target_window)
    return plan


def mirror_from_expedition(target_window: Any,
                           target_type: str,
                           main_window: Any = None) -> Optional[MirrorPlan]:
    """
    Зеркало ИЗ ЭКСПЕДИТОРСТВА (совместимый вызов, поведение прежнее).

    Тонкая обёртка над ``mirror_from_source``: у Экспедиторства свой
    публичный сборщик разделов и своя функция поиска окна, поэтому старые
    вызовы, тесты и связка договоров работают без правок.

    :param target_window: окно цели (клиентский тип).
    :param target_type: ключ типа цели (ContractType.value).
    :param main_window: окно «Экспедиторство». Обычно не передаётся: окно
        цели ищется само (find_expedition_window), а аргумент нужен тестам
        и коду, который уже держит источник на руках.
    """
    return mirror_from_source(
        target_window, target_type,
        source_type=SOURCE_TYPE, source_window=main_window,
    )


__all__ = [
    "SOURCE_TYPE",
    "DEFAULT_SOURCE_TITLE",
    "SOURCE_KEYS",
    "TARGETS_MODULE",
    "TAB_ORDER",
    "DRIVER_FIELDS",
    "SOURCE_SECTIONS",
    "MirrorPlan",
    "FieldProfile",
    "address_link",
    "carrier_id",
    "collect_source",
    "collect_source_for",
    "collect_conflicts",
    "current_target_data",
    "loading_plan_date",
    "loading_plan_time",
    "unloading_plan_date",
    "unloading_plan_time",
    "split_time_window",
    "mirror_from_expedition",
    "mirror_from_source",
    "source_has_data",
    "source_labels",
    "supported_sources",
    "supported_targets",
    "target_profiles",
    "targets_error",
    "text",
    "is_empty",
]
