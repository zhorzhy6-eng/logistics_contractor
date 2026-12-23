#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Генератор договора-заявки на перевозку (Шаг 2 рефакторинга архитектуры).

Механический перенос класса ContractGenerator из core/contract_generator.py
(до shim) в подкласс PerevozkaGenerator(BaseContractGenerator). Вся логика
перенесена без изменений, кроме точечных правок:

  S1. Жёсткие ссылки «ContractGenerator.» внутри тел методов заменены на
      cls (classmethod): после переименования класса имени ContractGenerator
      в этом модуле больше нет, и старые ссылки дали бы NameError.
  S2. Логгер остался «core.contract_generator» — тесты ловят сообщения
      генерации через caplog именно по этому имени.
  S3. default_output_dir() считает корень проекта от нового местоположения
      файла: parents[3] = core/contracts/perevozka/generator.py → корень.
  S4. PLAN-A S2.3: `_build_replacements_map` собирает карту по таблицам
      `core/contracts/perevozka/fields.py`; старые inline-хелперы карты
      удалены. Логи и нормализация дат на месте остались здесь.

Общая часть (категория A) продублирована намеренно: до шага 4 подкласс
должен вести себя 1:1 как старый класс, независимо от базового.
"""

import logging
from datetime import datetime
from typing import Any, Dict, List, Optional, cast

from core.contract_data import ContractData
from core.contracts.base_generator import (
    BaseContractGenerator,
    ConvertNewlinesStep,
    ExpandVehicleRowsStep,
    NormalizeSpacesStep,
    PostprocessStep,
)
from core.contracts.contract_types import ContractType
from core.contracts.base.postprocess import replace_paragraph_line
from core.contracts.party_names import (
    normalize_legal_form,
    party_short_name,
)
from core.contracts.perevozka import fields
from core.contracts.perevozka.postprocess import (
    RemoveEmptyVehicleRowsStep,
    RequisitesShortNamesStep,
    RouteTablesStep,
)
from core.contracts.perevozka.validator import PerevozkaValidator
from core.contracts.ru_morphology import detect_gender
from core.vat import compute_carrier_type

logger = logging.getLogger("core.contract_generator")


class PerevozkaGenerator(BaseContractGenerator):
    """
    Договор-заявка на перевозку.

    Выбирает шаблон по виду перевозчика:
      - ООО (с НДС)     → templates/shablon_ooo.docx
      - ООО (без НДС)   → templates/shablon_ooo.docx (условный блок п. 4.1)
      - ИП с НДС        → templates/shablon_ip_with_vat.docx
      - ИП без НДС      → templates/shablon_ip_without_vat.docx

    Вид перевозчика приходит из вкладки «Договор» (там он вычисляется из
    формы и ставки НДС, см. core/vat.py). Если поля нет — выводится здесь
    из `entity_type` и `vat_rate`: так работают данные распознавания,
    справочников и старых записей.

    Поддерживает несколько мест погрузки и выгрузки (до 10), привязку
    каждой машины к точке через loading_index / unloading_index, таблицы
    машин вместо меток {{LOADING_TABLE_HERE}} / {{UNLOADING_TABLE_HERE}}
    и legacy-плоские блоки {{loading_block}} / {{unloading_block}}.
    """

    CONTRACT_TYPE = ContractType.PEREVOZKA.value

    TEMPLATE_NAMES = {
        # У ООО бланк ОДИН: «без НДС» отличается не бланком, а условным
        # блоком в п. 4.1 ({{%p if is_vat_free %}}).
        "ООО": "shablon_ooo.docx",
        "ООО (без НДС)": "shablon_ooo.docx",
        "ИП с НДС": "shablon_ip_with_vat.docx",
        "ИП без НДС": "shablon_ip_without_vat.docx",
    }

    #: Префикс имени файла (хук get_filename в базе).
    FILE_PREFIX = "Договор-заявка"

    #: Валидатор типа (хук validate в базе).
    VALIDATOR_CLASS = PerevozkaValidator

    # Папка по умолчанию для готовых договоров (Шаг 6 оптимизации).
    # Раньше файлы по 2,7 МБ падали в корень проекта и мешались с кодом.
    DEFAULT_OUTPUT_DIRNAME = "output"

    # ── Метки таблиц погрузок/выгрузок (блоки 3.2 / 3.3) ──
    # Имена совпадают с {{...}} в шаблоне, значения — текстовые маркеры,
    # которые docxtpl оставляет в документе как есть. По ним постобработка
    # и находит место вставки таблиц (docxtpl сам таблицы в середину
    # документа вставлять не умеет).
    LOADING_TABLE_PLACEHOLDER = "LOADING_TABLE_HERE"
    UNLOADING_TABLE_PLACEHOLDER = "UNLOADING_TABLE_HERE"
    LOADING_TABLE_MARKER = "LOADING_TABLE_HERE"
    UNLOADING_TABLE_MARKER = "UNLOADING_TABLE_HERE"

    #: Плейсхолдеры, у которых перенос строки несёт смысл (старые шаблоны
    #: с плоским блоком). Все остальные значения приводятся к одной строке.
    MULTILINE_PLACEHOLDERS = ("loading_block", "unloading_block")

    #: Типы ТС, которые в таблицы погрузок/выгрузок не попадают:
    #: тягач и прицеп/полуприцеп описаны в блоке 3.1 (карточка ТС).
    NON_CARGO_VEHICLE_TYPES = ("Тягач", "Полуприцеп", "Прицеп")

    #: Строка-заглушка, если ни одна погрузка/выгрузка не получила машин.
    NO_VEHICLES_TEXT = "(машины не указаны)"

    #: Заголовки колонок таблиц погрузок/выгрузок.
    VEHICLE_TABLE_HEADERS = ("№", "Марка/Модель", "VIN-номер")

    #: Ширина колонок таблиц погрузок/выгрузок: № ≈ 1 см,
    #: Марка/Модель ≈ 9 см, VIN-номер ≈ 5 см.
    VEHICLE_TABLE_COLUMN_WIDTHS_CM = (1.0, 9.0, 5.0)

    #: Стиль таблиц погрузок/выгрузок (границы — как у таблицы ТС в шаблоне).
    VEHICLE_TABLE_STYLE = "Table Grid"

    #: Сколько строк под машины в бланке (шапка + 12 строк данных).
    #: Машины сверх этого числа выводятся в строках, которые дописывает
    #: постобработка (ExpandVehicleRowsStep): плейсхолдеров car_13… в
    #: бланке нет, а Word таблицу по данным не растягивает.
    TEMPLATE_VEHICLE_ROWS = 12

    # ─────────────────────────────────────────────────────────
    # ВЫБОР ШАБЛОНА
    # ─────────────────────────────────────────────────────────

    def _get_template_path(self, carrier_type: str) -> str:
        """
        Бланк по виду перевозчика.

        У ИП бланков два — с НДС и без НДС (в них по-разному написан п. 4.1).
        У ООО бланк один: ветвь «без НДС» выбирается внутри него условным
        блоком `is_vat_free`.
        """
        text = str(carrier_type or "")
        if "ИП" in text:
            return self.templates["ИП без НДС" if "без НДС" in text else "ИП с НДС"]
        return self.templates["ООО"]

    @staticmethod
    def _carrier_type_of(data: ContractData) -> str:
        """
        Вид перевозчика для бланка и замен.

        Порядок: явное поле `carrier_type` (его ставит вкладка «Договор» и
        старые записи) → вывод из формы стороны и ставки НДС → значение по
        умолчанию. Вывод нужен данным распознавания и справочников: там
        `carrier_type` не приходит, зато есть `entity_type` и `vat_rate`.
        """
        contract = data.contract
        carrier = data.carrier

        explicit = contract.get("carrier_type") or carrier.get("carrier_type")
        if explicit:
            return str(explicit)

        computed = compute_carrier_type(
            contract.get("entity_type") or carrier.get("entity_type"),
            contract.get("vat_rate"),
        )
        return computed or "ООО (с НДС)"

    # ─────────────────────────────────────────────────────────
    # КОНВЕЙЕР ПОСТОБРАБОТКИ
    # ─────────────────────────────────────────────────────────

    def postprocess_steps(self, data) -> List[PostprocessStep]:
        """
        Шаги постобработки заявки.

        Порядок и состав повторяют прежний код _postprocess_document:
        переносы строк → таблицы маршрута (только с данными) → строки
        таблицы ТС под число машин → удаление пустых строк таблицы ТС.
        Без данных (data=None) таблицы маршрута не строятся — историческое
        поведение сохранено.

        Шаг расширения таблицы (ExpandVehicleRowsStep) стоит ПОСЛЕ таблиц
        маршрута: к этому моменту дубль таблицы ТС из блока 3.2 уже
        удалён, и первой таблицей машин в документе остаётся 3.1 — только
        её и нужно дополнять. Удаление пустых строк идёт последним:
        добавленные строки заполнены, и оно их не трогает.

        Последним идёт шаг косметики пробелов (NormalizeSpacesStep): он
        должен видеть документ уже собранным, вместе с таблицами маршрута —
        двойные пробелы и «при условии , что» есть и в бланке, и в
        заголовках этих таблиц.
        """
        steps: List[PostprocessStep] = [ConvertNewlinesStep(self)]
        if data is not None:
            steps.append(RouteTablesStep(self))
            steps.append(ExpandVehicleRowsStep(self))
        steps.append(RemoveEmptyVehicleRowsStep(self))
        # Раздел 9: «ООО …» / «ИП …» вместо полного наименования — после
        # таблиц маршрута, чтобы правка не задела их (в них полных имён нет,
        # но порядок фиксирован явно) и до косметики пробелов.
        steps.append(RequisitesShortNamesStep(self))
        steps.append(NormalizeSpacesStep(self))
        return steps

    # ─────────────────────────────────────────────────────────
    # ТАБЛИЦЫ ПОГРУЗОК / ВЫГРУЗОК В БЛОКАХ 3.2 И 3.3
    # ─────────────────────────────────────────────────────────

    def _insert_route_tables(self, doc, contract_data: ContractData) -> None:
        """
        Подставляет таблицы машин вместо меток в блоках 3.2 и 3.3.

        Точки маршрута берутся ровно в том же виде, что и для старого
        плоского блока: сначала loadings/unloadings из данных, затем
        исторические поля contract["loading_address"] /
        contract["unloading_address_1..2"].

        Если метки в шаблоне нет, _replace_marker ничего не делает —
        работает старый путь ({{loading_block}} / {{unloading_block}}).

        Важно про нумерацию и привязку (исправление бага «Выгрузка 1, 2, 4»):
          * номер блока в заголовке — порядковый номер ВЫВЕДЕННОГО блока
            (1, 2, 3… без пропусков);
          * loading_index / unloading_index машины — исходный индекс точки
            в массиве UI (1-based) и с нумерацией блоков не связан.

        Перед вставкой убираются старые таблицы машин из блоков 3.2 и 3.3
        ({{car_1..12_*}}): их роль теперь выполняют таблицы по погрузкам,
        и без удаления одни и те же VIN печатались дважды.
        """
        loadings, unloadings = self._resolve_route_points(contract_data)
        vehicles = contract_data.vehicles

        # В шаблоне нового образца таблица машин стоит сразу после метки —
        # это дубль таблиц по погрузкам. В старом шаблоне меток нет, поэтому
        # ничего не удаляется и fallback работает как раньше.
        removed = self._remove_legacy_vehicle_tables(doc)
        if removed:
            logger.info(
                f"Удалено старых таблиц машин (дубли в блоках 3.2/3.3): {removed}"
            )

        if loadings:
            inserted = self._replace_marker(
                doc,
                self.LOADING_TABLE_MARKER,
                loadings,
                vehicles,
                index_field="loading_index",
                title_prefix="Погрузка",
                no_point_title="Машины без привязки к конкретной погрузке",
            )
            logger.info(
                f"Блок 3.2: точек {len(loadings)}, выведено блоков {inserted}"
            )
        if unloadings:
            inserted = self._replace_marker(
                doc,
                self.UNLOADING_TABLE_MARKER,
                unloadings,
                vehicles,
                index_field="unloading_index",
                title_prefix="Выгрузка",
                no_point_title="Машины без привязки к конкретной выгрузке",
            )
            logger.info(
                f"Блок 3.3: точек {len(unloadings)}, выведено блоков {inserted}"
            )

    def _remove_legacy_vehicle_tables(self, doc) -> int:
        """
        Убирает старые таблицы машин из блоков 3.2 «Погрузка» и 3.3 «Выгрузка».

        В шаблоне таблиц машин две: в 3.1 «Груз» (перечень груза) и сразу
        после метки {{LOADING_TABLE_HERE}} в 3.2. После перехода на таблицы
        по погрузкам/выгрузкам вторая стала дублем: одни и те же VIN
        печатались и в ней, и в таблицах погрузок. Таблицу в 3.1 не трогаем.

        Возвращает число удалённых таблиц. Если меток в шаблоне нет
        (старый шаблон) — возвращает 0 и ничего не меняет.
        """
        removed = 0
        for marker in (self.LOADING_TABLE_MARKER, self.UNLOADING_TABLE_MARKER):
            paragraph = self._find_marker_paragraph(doc, marker)
            if paragraph is None:
                continue
            removed += self._remove_vehicle_tables_after(doc, paragraph)

        return removed

    def _remove_vehicle_tables_after(self, doc, paragraph) -> int:
        """
        Удаляет таблицы машин, идущие сразу после абзаца-метки.

        Пустые абзацы между меткой и таблицей пропускаются. Просмотр
        прекращается на первом непустом абзаце или на таблице другого вида
        (реквизиты, шапка договора) — чужие таблицы не затрагиваются.
        """
        from docx.table import Table
        from docx.text.paragraph import Paragraph

        removed = 0
        node = paragraph._p.getnext()

        while node is not None:
            next_node = node.getnext()
            tag = node.tag.split("}")[1]

            if tag == "tbl":
                if not self._is_vehicle_table(Table(node, doc)):
                    break
                node.getparent().remove(node)
                removed += 1
            elif tag == "p":
                if Paragraph(node, doc).text.strip():
                    break
            else:
                break

            node = next_node

        return removed

    def _resolve_route_points(self, contract_data: ContractData):
        """
        Возвращает (loadings, unloadings) — точки маршрута с учётом
        исторических полей в contract.

        С S2.3 правило — `fields._resolve_route_points` (единственный
        источник правды); здесь — тонкий делегат для постобработки.
        """
        loadings, unloadings = fields._resolve_route_points(
            contract_data.contract,
            contract_data.loadings,
            contract_data.unloadings,
        )
        return list(loadings), list(unloadings)

    def _replace_marker(
        self,
        doc,
        marker_text: str,
        points: List[Dict[str, Any]],
        vehicles: List[Dict[str, Any]],
        index_field: str,
        title_prefix: str,
        no_point_title: str,
    ) -> int:
        """
        Заменяет абзац-метку на последовательность «абзац-заголовок +
        таблица + пустой абзац» для каждой непустой точки маршрута.

        Возвращает число выведенных блоков. Если метки в документе нет —
        возвращает 0, ничего не меняя: это шаблон старого образца, где
        работает плоский {{loading_block}}.

        Два разных номера, которые нельзя путать:
          * ``index`` — исходный номер точки в массиве UI (1-based). Именно
            он лежит в vehicle[index_field] и только по нему машина
            привязывается к точке;
          * ``shown`` — порядковый номер выведенного блока (1, 2, 3… без
            пропусков), он и попадает в заголовок «Погрузка N: адрес».
        Пропуск точки с пустым адресом больше не сдвигает нумерацию и не
        переносит машины в чужую таблицу.

        Порядок работ:
          1. Находим абзац с текстом-меткой (с точностью до пробелов).
          2. Собираем элементы в конце документа (doc.add_paragraph /
             doc.add_table — другого способа python-docx не даёт).
          3. Переносим их на место метки через lxml addnext.
          4. Удаляем абзац с меткой.
        """
        paragraph = self._find_marker_paragraph(doc, marker_text)
        if paragraph is None:
            return 0

        # Шаблон абзаца-заголовка: метка стоит там, где должен быть
        # заголовок, поэтому берём её же (до переноса элементов).
        head_template = self._outline_paragraph(paragraph)

        elements = []
        cargo = self._cargo_vehicles(vehicles)
        # Сколько блоков реально выйдет (точка с адресом и хотя бы одной
        # машиной). Один блок — заголовок БЕЗ номера: «Погрузка: адрес»
        # (требование оператора 12.12.2026). Считать заранее нужно потому,
        # что номер печатается в том же проходе, где блоки собираются.
        show_numbers = self._count_point_blocks(points, cargo, index_field) > 1
        shown = 0          # порядковый номер выведенного блока
        numbered = 0       # сколько машин уже пронумеровано в разделе
        hidden_ids: set[int] = set()  # машины, чья точка пропущена из-за пустого адреса

        for index, point in enumerate(points, 1):
            # Привязка — строго по исходному индексу точки в UI.
            assigned = [
                v for v in cargo
                if self._matches_index(v, index_field, index)
            ]
            if not assigned:
                # Пустая погрузка/выгрузка: ни заголовка, ни таблицы.
                logger.debug(f"{title_prefix} {index}: машин нет — блок пропущен")
                continue

            address = self._normalized_point_address(point)
            if not address:
                # Машины привязаны, но адреса нет — выводить нечего.
                hidden_ids.update(id(v) for v in assigned)
                logger.warning(
                    f"Машины привязаны к точке «{title_prefix} {index}», "
                    f"но адрес точки пуст — строк не выведено: {len(assigned)}"
                )
                continue

            shown += 1
            elements.append(self._make_point_heading(
                doc, head_template,
                self._point_title(
                    title_prefix, shown if show_numbers else None, point
                ),
            ))
            # Нумерация машин сквозная по разделу (1, 2, 3, 4, 5…), а не
            # своя в каждой таблице: см. _make_vehicle_table.
            elements.append(self._make_vehicle_table(
                doc, assigned, start_number=numbered + 1
            ))
            numbered += len(assigned)
            elements.append(self._make_spacer(doc))

        # Машины без привязки к конкретной точке («— (все)» в интерфейсе) и
        # машины с несуществующей точкой. Машины пропущенных по адресу точек
        # исключены: про них уже сказано в предупреждении выше — в чужую
        # таблицу они попасть не должны.
        unassigned = [
            v for v in cargo
            if not self._has_point(v, index_field, points)
            and id(v) not in hidden_ids
        ]
        if unassigned:
            elements.append(self._make_point_heading(
                doc, head_template, no_point_title
            ))
            elements.append(self._make_vehicle_table(
                doc, unassigned, start_number=numbered + 1
            ))
            elements.append(self._make_spacer(doc))

        if not elements:
            # Ни одной непустой точки и ни одной машины без привязки —
            # оставляем явную пометку вместо пустого места.
            elements.append(self._make_point_heading(
                doc, head_template, self.NO_VEHICLES_TEXT
            ))

        # addnext вставляет каждый следующий элемент после предыдущего,
        # поэтому порядок elements сохраняется.
        anchor = paragraph._p
        for element in elements:
            anchor.addnext(element)
            anchor = element

        paragraph._p.getparent().remove(paragraph._p)

        # В лог — только счётчики: адреса, VIN и марки в логах не место.
        logger.info(
            f"Метка {marker_text}: точек {len(points)}, выведено блоков {shown}, "
            f"машин пронумеровано {numbered + len(unassigned)}, "
            f"без привязки {len(unassigned)}, "
            f"скрыто из-за пустых точек {len(hidden_ids)}"
        )
        return shown

    def _count_point_blocks(
        self,
        points: List[Dict[str, Any]],
        cargo: List[Dict[str, Any]],
        index_field: str,
    ) -> int:
        """
        Сколько блоков точек выйдет в разделе по правилам _replace_marker.

        Блок выводится, только если у точки есть адрес и хотя бы одна
        привязанная машина — ровно то же условие, что и в самом проходе.
        Нужно для нумерации заголовков: один блок печатается без номера,
        два и больше — с номерами 1, 2, 3 (12.12.2026).
        """
        blocks = 0
        for index, point in enumerate(points, 1):
            assigned = [
                v for v in cargo
                if self._matches_index(v, index_field, index)
            ]
            if not assigned:
                continue
            if not self._normalized_point_address(point):
                continue
            blocks += 1
        return blocks

    def _make_vehicle_table(self, doc, vehicles: List[Dict[str, Any]],
                            start_number: int = 1):
        """
        Таблица «№ | Марка/Модель | VIN-номер» по списку машин.

        Порядок строк — порядок машин в исходном массиве, без сортировки.
        Оформление повторяет таблицу машин из шаблона (блок 3.1): и шрифт,
        и заливку ячейки, и границы. Копировать один шрифт нельзя — в
        шаблоне шапка оформлена белым текстом на тёмной заливке, и без
        заливки белый текст становится невидимым (белое на белом).

        ``start_number`` — номер первой строки таблицы. Нумерация машин
        СКВОЗНАЯ по всем точкам раздела: три точки по 2 + 2 + 1 машине
        дают 1, 2, 3, 4, 5, а не 1, 2 / 1, 2 / 1. Раньше счёт начинался
        заново в каждой таблице, и в договоре пять машин выглядели как три
        разные группы.
        """
        sample = self._sample_vehicle_table(doc)

        table = doc.add_table(rows=1, cols=3)
        table.style = self.VEHICLE_TABLE_STYLE
        table.autofit = False

        header_samples = list(sample.rows[0].cells) if sample is not None else []
        data_samples = (
            list(sample.rows[1].cells)
            if (sample is not None and len(sample.rows) > 1)
            else []
        )

        for index, (cell, title) in enumerate(
            zip(table.rows[0].cells, self.VEHICLE_TABLE_HEADERS)
        ):
            self._fill_table_cell(
                cell, title,
                self._sample_cell(header_samples, index),
                bold=True,
            )

        for offset, vehicle in enumerate(vehicles):
            row = table.add_row()
            values = self._vehicle_row_values(vehicle, start_number + offset)
            for index, (cell, value) in enumerate(zip(row.cells, values)):
                self._fill_table_cell(
                    cell, value,
                    self._sample_cell(data_samples, index)
                    or self._sample_cell(header_samples, index),
                    bold=False,
                )

        self._set_grid_widths(table, self.VEHICLE_TABLE_COLUMN_WIDTHS_CM)
        # Таблица по одной точке может занимать страницу и больше: шапка
        # повторяется, строки между страницами не рвутся.
        self._set_page_break_flags(table)

        return table._tbl

    def _sample_vehicle_table(self, doc):
        """
        Таблица машин из шаблона — образец оформления.

        Это таблица блока 3.1 «Груз»: она остаётся в документе, в отличие
        от таблицы в 3.2, которую генератор удаляет как дубль.
        """
        for existing in doc.tables:
            if self._is_vehicle_table(existing):
                return existing
        return None

    # ─────────────────────────────────────────────────────────
    # Форматирование и данные строк таблиц
    # ─────────────────────────────────────────────────────────

    def _table_vehicles(self, contract_data: ContractData) -> List[Dict[str, Any]]:
        """
        Машины таблицы блока 3.1 «Груз»: все, кроме тягача и прицепа.

        Тягач и полуприцеп в перевозке описаны в карточке ТС рядом с
        таблицей, поэтому в перечень груза не попадают. Правило одно на
        карту замен (`car_N`) и на расширение таблицы в постобработке —
        иначе номера строк разъехались бы с номерами машин.

        С S2.3 само правило — `fields._table_vehicles` (единственный
        источник правды); здесь — тонкий делегат для постобработки.
        """
        return cast(
            List[Dict[str, Any]],
            list(fields._table_vehicles(contract_data.vehicles)),
        )

    def _cargo_vehicles(self, vehicles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Машины, которые попадают в таблицы погрузок/выгрузок.

        Тягач, полуприцеп и прицеп исключаются: они описаны в блоке 3.1.
        Строки без VIN и без марки (пустые) тоже не выводятся.
        """
        result = []
        for vehicle in vehicles:
            if vehicle.get("vehicle_type") in self.NON_CARGO_VEHICLE_TYPES:
                continue
            if not (self._get_vehicle_vin(vehicle) or self._get_vehicle_brand(vehicle)):
                continue
            result.append(vehicle)
        return result

    @classmethod
    def _is_route_vehicle(cls, vehicle: Dict[str, Any]) -> bool:
        """
        True, если машину вообще можно выводить в таблицах блоков 3.2 / 3.3.

        Тягач, полуприцеп и прицеп описываются в блоке 3.1, а строка без
        VIN и без марки — это пустая строка таблицы UI.

        S1: classmethod вместо staticmethod — раньше здесь стояли жёсткие
        ссылки ContractGenerator.NON_CARGO_VEHICLE_TYPES и т.п., которые
        после переименования класса дали бы NameError.
        """
        if vehicle.get("vehicle_type") in cls.NON_CARGO_VEHICLE_TYPES:
            return False
        return bool(
            cls._get_vehicle_vin(vehicle)
            or cls._get_vehicle_brand(vehicle)
        )

    @staticmethod
    def _raw_point_index(vehicle: Dict[str, Any], index_field: str) -> int:
        """
        Исходный индекс точки из vehicle[index_field]: 1-based, 0 — нет привязки.

        Никаких фильтров по типу ТС и заполненности здесь нет: это чистый
        разбор значения, одинаково нужный и привязке (``_matches_index``),
        и проверке «есть ли вообще привязка» (``_has_point``).
        """
        raw = vehicle.get(index_field, 0)
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            return 0

        try:
            value = int(raw)
        except (ValueError, TypeError):
            return 0

        return value if value > 0 else 0

    def _matches_index(self, vehicle: Dict[str, Any], index_field: str, index: int) -> bool:
        """
        True, если машина привязана именно к точке с ИСХОДНЫМ номером index.

        index — номер точки в массиве UI (1-based), а не порядковый номер
        выведенного блока: пропуск пустой точки его не меняет.
        """
        if not self._is_route_vehicle(vehicle):
            return False
        return self._raw_point_index(vehicle, index_field) == index

    def _has_point(self, vehicle: Dict[str, Any], index_field: str,
                   points: Optional[List[Dict[str, Any]]] = None) -> bool:
        """
        True, если машина привязана к реально выводимой точке маршрута.

        0 / None / пустая строка («— (все)» в интерфейсе) означают, что
        привязки нет.

        Если передан массив points, дополнительно проверяется, что точка
        с таким номером существует и её адрес не пуст. Машина, привязанная
        к несуществующей точке, попадёт в блок «Машины без привязки…»;
        машина, чья точка пропущена из-за пустого адреса, не выводится
        вовсе — про неё пишется предупреждение, а не строка в чужой
        таблице.

        Вызывается для строк, уже отфильтрованных через _cargo_vehicles,
        поэтому повторно тип ТС и наличие VIN здесь не проверяются.
        """
        index = self._raw_point_index(vehicle, index_field)
        if index <= 0:
            return False

        if points is not None:
            if index > len(points):
                return False
            point = points[index - 1]
            if not self._normalized_point_address(point):
                return False

        return True

    @classmethod
    def _get_vehicle_brand(cls, vehicle: Dict[str, Any]) -> str:
        return cls._single_line(vehicle.get("brand_model") or "")

    @classmethod
    def _get_vehicle_vin(cls, vehicle: Dict[str, Any]) -> str:
        return cls._single_line(vehicle.get("vin") or "")

    @classmethod
    def _vehicle_row_values(cls, vehicle: Dict[str, Any], number: int):
        """
        Значения строки таблицы машин: номер, марка/модель, VIN.

        Одно правило на обе таблицы типа: таблицы по погрузкам/выгрузкам
        (их строит _make_vehicle_table) и строки, которые постобработка
        дописывает в таблицу блока 3.1 (ExpandVehicleRowsStep). Раньше
        сборка строки была выписана в двух местах.
        """
        return (
            str(number),
            cls._get_vehicle_brand(vehicle),
            cls._get_vehicle_vin(vehicle),
        )

    # ─────────────────────────────────────────────────────────
    # Числовые реквизиты
    # ─────────────────────────────────────────────────────────

    @staticmethod
    def _digits_only(value: Any) -> str:
        """
        Только цифры из значения — для ИНН, КПП, ОГРН, БИК и счетов.

        Числовые реквизиты в бланке печатаются без слов, пробелов и знаков:
        «Корреспондентский счет БИК 044030786» в поле БИК — это мусор из
        исходного документа (распознавание или вставка), а не значение.
        Пустое поле остаётся пустым: ничего не выдумываем.

        С S2.3 правило — `fields._digits_only` (оставлено для тестов).
        """
        return fields._digits_only(value)

    # ─────────────────────────────────────────────────────────
    # УДАЛЕНИЕ ПУСТЫХ СТРОК В ТАБЛИЦЕ ТС
    # ─────────────────────────────────────────────────────────

    def _remove_empty_vehicle_rows(self, doc) -> None:
        for table in doc.tables:
            if not self._is_vehicle_table(table):
                continue

            for i in range(len(table.rows) - 1, 0, -1):
                row = table.rows[i]
                if len(row.cells) >= 2:
                    brand_text = row.cells[1].text.strip()
                    vin_text = row.cells[2].text.strip() if len(row.cells) >= 3 else ""
                    if not brand_text and not vin_text:
                        self._delete_row(table, row)
                        logger.debug(f"Удалена пустая строка {i} из таблицы ТС")

    def _is_vehicle_table(self, table) -> bool:
        if not table.rows:
            return False
        headers = [cell.text.strip() for cell in table.rows[0].cells]
        for h in headers:
            h_norm = h.replace("–", "-").replace("—", "-").strip()
            if h_norm in ("VIN-номер", "VIN- номер", "Марка/Модель"):
                return True
        return False

    # ─────────────────────────────────────────────────────────
    # ЗАГОЛОВОК ТОЧКИ В ТАБЛИЦАХ МАРШРУТА
    # ─────────────────────────────────────────────────────────

    @classmethod
    def _point_title(
        cls, prefix: str, number, point: Dict[str, Any]
    ) -> str:
        """
        Заголовок блока точки: «Выгрузка 1: ООО «Салон» г. Москва, Перерва 19».

        Наименование салона идёт ПЕРЕД адресом через пробел — как в заявке
        заказчика. Если наименования нет (записи в справочнике не нашлось
        или точку вводили руками), печатается только адрес, как раньше:
        ни прочерка, ни пустого места вместо имени в бланке не будет.

        ``number=None`` — в разделе ОДНА точка, и номер не печатается:
        «Погрузка: адрес» (требование оператора 12.12.2026). Номер точки в
        таблице машин при этом тоже не ставится — см. _get_point_label.

        С S2.3 правило — `fields._point_title` (оставлено для постобработки
        и тестов).
        """
        return fields._point_title(prefix, number, point)

    # ─────────────────────────────────────────────────────────
    # РАЗДЕЛ 9: КРАТКИЕ НАИМЕНОВАНИЯ В РЕКВИЗИТАХ
    # ─────────────────────────────────────────────────────────

    @staticmethod
    def _is_requisites_table(table) -> bool:
        """
        True, если таблица — раздел 9 «Реквизиты и подписи сторон».

        Ищется по подписи «ЗАКАЗЧИК» в text'е таблицы, а не по индексу: в
        бланке пять таблиц, и номер нужной может сдвинуться при следующей
        правке шаблона сборщиком.
        """
        for row in table.rows:
            for cell in row.cells:
                if "ЗАКАЗЧИК" in cell.text.upper():
                    return True
        return False

    def _shorten_requisites(self, doc, data) -> None:
        """
        В разделе 9 печатает ООО / ИП вместо полного наименования.

        Требование оператора 12.12.2026: в реквизитах пишется сокращённое
        наименование («ООО "АТС"», «ИП Пестряев А.А.»), а полное —
        «Общество с ограниченной ответственностью …» — уже стоит в п. 1.1
        и п. 1.2. Бланк под запретом (AGENTS.md § 4), поэтому строки
        заменяются в ГОТОВОМ документе: в абзаце реквизитов меняется ровно
        та строка, где стоит полное имя, разрывы строк не теряются.

        Замена идёт только в таблице реквизитов: в п. 1.1 полное
        наименование обязано остаться полным.
        """
        contract_data = ContractData.coerce(data)
        pairs = []
        for party in (contract_data.customer, contract_data.carrier):
            full = normalize_legal_form(party.get("full_name"))
            short = party_short_name(party)
            if full and short and short != full:
                pairs.append((full, short))
        if not pairs:
            return

        replaced = 0
        for table in doc.tables:
            if not self._is_requisites_table(table):
                continue
            for row in table.rows:
                for cell in row.cells:
                    for paragraph in cell.paragraphs:
                        for full, short in pairs:
                            replaced += replace_paragraph_line(
                                paragraph, full, short
                            )
        if replaced:
            logger.info(
                f"Раздел 9: полное наименование заменено сокращённым — {replaced}"
            )

    # ─────────────────────────────────────────────────────────
    # ПОМОЩНИКИ СТОРОН, ОСТАВЛЕННЫЕ ДЛЯ ВНЕШНИХ ВЫЗОВОВ (S2.3)
    # ─────────────────────────────────────────────────────────
    #
    # Правила вида лица, падежей, реквизитов и флагов теперь живут в
    # `core/contracts/perevozka/fields.py`. Здесь — только обёртки, которые
    # вызывают тесты (в т.ч. приватные) и прежний внешний код.

    @classmethod
    def _gender_from_name(cls, full_name: Any) -> str:
        """
        Род («male» / «female») по отчеству ФИО.

        Тонкая обёртка над `core.contracts.ru_morphology.detect_gender`:
        правила живут в одном месте (там же склонение ФИО и должности).
        """
        return detect_gender(full_name)

    @staticmethod
    def _carrier_type_from_party(
        contract: Dict[str, Any], carrier: Dict[str, Any]
    ) -> str:
        """
        Вид перевозчика из формы стороны и ставки НДС — или пустая строка.

        Делегат `fields._carrier_type_from_party` (S2.3): оставлен, потому
        что его напрямую зовут приватные тесты
        (`test_arenda_ts_vat_form_like_expedition.py`).
        """
        return fields._carrier_type_from_party(contract, carrier)

    # ─────────────────────────────────────────────────────────
    # КАРТА ЗАМЕН
    # ─────────────────────────────────────────────────────────

    #: Ключи дат в условиях договора. Значения приходят из UI (ISO), из
    #: распознавания и из справочников — в любом из форматов core.dates.
    DATE_KEYS = ("date", "loading_plan_date", "unloading_plan_date")

    @staticmethod
    def _normalize_contract_dates(contract: Dict[str, Any]) -> None:
        """
        Даты договора — в ISO, как их ждёт бланк.

        Бланк печатает дату как «{{loading_plan_date}} г.», то есть
        ПОДСТАВЛЯЕТ значение как есть. Пока в это поле попадала только дата
        из QDateEdit (ISO), вопросов не было; но распознанный документ и
        справочники отдают дату в любом из семи форматов core/dates
        («24.09.2026», «2026.09.24», «24/09/2026», «20260924»…), и в договоре
        печаталось «2026.09.24 г.» — документ с датой не в российском виде.

        Приводим к ISO ЗДЕСЬ, а не в каждом бланке: правило одно для всех
        ключей дат, а разбор уже есть — core.dates.to_iso.

        Что НЕ трогаем: значение, которое разобрать не удалось. Оно остаётся
        как есть — пусть мусор виден в договоре и ловится валидатором. Это
        лучше, чем молча напечатать пустое место вместо даты.

        С S2.3 правило — `fields._normalize_dates`; метод сохраняет прежний
        побочный эффект (правит переданный contract на месте).
        """
        contract.update(fields._normalize_dates(contract))

    def _build_replacements_map(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Карта замен договора перевозки — сборка по таблицам `fields.py` (S2.3).

        Значения всех 7 групп полей (договор, перевозчик, заказчик,
        водитель, машины, маршрут, цена) считает чистый модуль
        `core/contracts/perevozka/fields.py`. Здесь остаются коэрция входа,
        нормализация дат, логи и `_log_split_payment`.

        Даты нормализуются НА МЕСТЕ в `contract_data.contract`: старый
        метод менял переданный ContractData, и это наблюдаемое поведение
        сохранено (`build_context` сам работает с копией).
        """
        contract_data = ContractData.coerce(data)
        self._normalize_contract_dates(contract_data.contract)

        context = fields.build_context(contract_data)
        replacements = fields.collect_replacements(context)
        self._log_replacements(context, replacements)

        logger.debug(f"Сформировано {len(replacements)} плейсхолдеров")
        return replacements

    def _log_replacements(
        self, context: fields.FieldContext, replacements: Dict[str, Any]
    ) -> None:
        """Логи сборки карты замен — прежние тексты, уровни и порядок (S2.3)."""
        carrier = context.carrier_facts
        price = context.price_facts
        logger.info(
            f"ContractGenerator: тип={carrier.type_ui}, "
            f"НДС={context.vat_facts.rate_num}%, ООО={carrier.is_ooo}, "
            f"ИП_с_НДС={carrier.is_ip_with_vat}, "
            f"ИП_без_НДС={carrier.is_ip_without_vat}"
        )
        logger.debug(
            f"loading_block сформирован: погрузок {len(context.loadings)}, "
            f"символов {len(replacements['loading_block'])}"
        )
        logger.debug(
            f"unloading_block сформирован: выгрузок {len(context.unloadings)}, "
            f"символов {len(replacements['unloading_block'])}"
        )
        # WARNING о нечисловом итоге — то же условие, что в старом методе и
        # в `_build_price_facts`: price_with_vat заполнен, но не число.
        price_with_vat = context.contract.get("price_with_vat")
        if price_with_vat not in (None, ""):
            try:
                round(float(price_with_vat), 2)
            except (TypeError, ValueError):
                logger.warning(
                    "Итоговая сумма в данных не число — взята база без НДС"
                )
        # WARNING о предоплате больше стоимости раньше писала `split_payment`.
        # Теперь она не логирует (fields чистые), поэтому печатаем здесь —
        # тем же текстом и перед `_log_split_payment`, как было.
        prepayment = float(context.contract.get("prepayment_amount", 0) or 0)
        total_amount = context.price_facts.total_amount
        if total_amount > 0 and prepayment > 0 and prepayment > total_amount:
            logger.warning(
                "Предоплата больше стоимости — разбивка оплаты не печатается"
            )
        self._log_split_payment(dict(price.split))
        logger.info(
            f"Итоговые суммы: без НДС={price.sum_wo_nds:.2f}, "
            f"НДС={price.nds_amount:.2f} ({context.vat_facts.rate_num:.0f}%), "
            f"итого={price.total_amount:.2f}"
        )

    # ─────────────────────────────────────────────────────────
    # Предоплата
    # ─────────────────────────────────────────────────────────

    @staticmethod
    def _log_split_payment(split: Dict[str, Any]) -> None:
        """
        Пишет в лог факт разбивки оплаты — БЕЗ сумм, только проценты.

        Суммы договора в логе не место (AGENTS.md § 3.3), а проценты ничего
        не раскрывают: по ним видно только пропорцию.
        """
        if split.get("has_prepayment"):
            logger.info(
                f"Предоплата: {split['prepayment_percent']}%, "
                f"остаток: {split['balance_percent']}%"
            )
        else:
            logger.info("Предоплата не предусмотрена")

    # ─────────────────────────────────────────────────────────
    # Год договора
    # ─────────────────────────────────────────────────────────

    @staticmethod
    def _contract_year(date_iso: Any) -> str:
        """
        Год договора из его даты; если даты нет — текущий год.

        Дата приходит из UI в ISO («2026-09-23»), из справочников и
        распознавания — в любом виде, поэтому строку разбирает только
        строгий ISO-разбор, а остальное («23.09.2026», мусор, None) даёт
        текущий год. Год из даты всегда четыре цифры, как в бланке.

        Раньше здесь стояло `datetime.now().year`: договор, подготовленный
        в декабре, а напечатанный в январе, уезжал в новый год.

        С S2.3 правило — `fields._contract_year_from` (оставлено для тестов).
        """
        return fields._contract_year_from(date_iso, datetime.now())

    # ─────────────────────────────────────────────────────────
    # Краткая метка точки для таблицы ТС
    # ─────────────────────────────────────────────────────────

    @staticmethod
    def _get_point_label(index: Any, points: List[Dict[str, Any]], title: str) -> str:
        """
        Краткая метка точки для таблицы ТС: «Погрузка 1» / «Выгрузка 2».

        В разделе ОДНА точка — номер не печатается: в колонке таблицы ТС
        стоит просто «Погрузка» / «Выгрузка» (требование оператора
        12.12.2026: «если погрузка одна — не нужно ставить „погрузка 1“»).

        С S2.3 правило — `fields._point_label` (оставлено для тестов).
        """
        return fields._point_label(index, points, title)


#: Историческое имя класса — страховка от ссылок вида
#: «ContractGenerator.CONST» в стороннем коде и при отладке.
ContractGenerator = PerevozkaGenerator
