#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты плана импорта (services/table_import/plan.py).

Проверяется то, что диалог импорта показывает оператору и что потом уходит в
форму: строки машин с номерами точек, УНИКАЛЬНЫЕ точки маршрута, маршрут и
замечания. Справочник — синтетический, Qt и база не нужны.
"""

from __future__ import annotations

from services.table_import.columns import (
    ROLE_DATE,
    ROLE_LOADING,
    ROLE_LOADING_NAME,
    ROLE_MODEL,
    ROLE_SALON_INN,
    ROLE_TRIM,
    ROLE_UNLOADING,
    ROLE_UNLOADING_DATE,
    ROLE_UNLOADING_NAME,
    ROLE_VIN,
    detect_sheet_roles,
)
from services.table_import.plan import build_plan
from services.table_import.points import POINT_LOADING, POINT_UNLOADING, DirectoryRecord
from services.table_import.reader import Sheet

VIN_1 = "LMGJF3S8XT1001446"
VIN_2 = "LMGJU3G85T1067580"
VIN_3 = "HACAALB33T1K08937"
CHEKHOV_ADDRESS = ("Московская область, г Чехов, д Люторецкое, "
                   "тер. Промзона Люторецкое, влд. 4, стр. 1")
KAZAN_ADDRESS = "Республика Татарстан, г. Казань, ул. Пробная, д. 20"
STAVROPOL_ADDRESS = "г. Ставрополь, ул. Октябрьская д.204"


def directory() -> list[DirectoryRecord]:
    return [
        DirectoryRecord(id=1, point_type=POINT_LOADING, address=CHEKHOV_ADDRESS,
                        city="чехов"),
        DirectoryRecord(id=1329, point_type=POINT_UNLOADING,
                        address=KAZAN_ADDRESS,
                        name='ООО "ТЕРРА АВТО"', city="казань",
                        salon_city="Казань"),
        DirectoryRecord(id=74, point_type=POINT_UNLOADING,
                        address=STAVROPOL_ADDRESS,
                        name='ООО "Автоюг Ставрополь"',
                        salon_code="JMR-A061", city="ставрополь",
                        salon_city="Ставрополь"),
    ]


#: Роли файла (3): дата, VIN, модель, комплектация, склад, салон, адрес.
ROLES_C = {
    ROLE_DATE: 0, ROLE_VIN: 1, ROLE_MODEL: 2, ROLE_TRIM: 3,
    ROLE_LOADING: 4, ROLE_UNLOADING: 6,
}

ROW_C_1 = ("30.11.2026", VIN_1, "S9", "SX Premium",
           "Chekhov 1 Osnovnoy sklad (avto)", 'ООО "ТЕРРА АВТО"',
           KAZAN_ADDRESS, "Дийканов Абдушукур")
ROW_C_2 = ("30.11.2026", VIN_2, "GS8IIFL", "GX Premium",
           "Chekhov 1 Osnovnoy sklad (avto)", 'ООО "ТЕРРА АВТО"',
           KAZAN_ADDRESS, "Дийканов Абдушукур")


def sheet(rows) -> Sheet:
    width = max(len(row) for row in rows)
    return Sheet(source="Новая таблица.xlsx",
                 rows=tuple(tuple(row) + ("",) * (width - len(row))
                            for row in rows))


def plan_of(rows, roles=None, **kwargs):
    return build_plan(sheet(rows), roles or ROLES_C, directory(), **kwargs)


# ── Основной сценарий ───────────────────────────────────────────────────────

def test_plan_vehicles_and_points():
    plan = plan_of([ROW_C_1, ROW_C_2])
    assert plan.vehicle_count() == 2
    assert plan.is_empty is False
    first, second = plan.vehicles
    assert first.vin == VIN_1
    assert first.brand_model == "S9 SX Premium"
    assert second.brand_model == "GS8IIFL GX Premium"
    assert first.loading_index == 1
    assert first.unloading_index == 1
    assert len(plan.loadings) == 1
    assert len(plan.unloadings) == 1


def test_plan_points_are_unique_per_address():
    """12 машин на одного дилера — одна точка выгрузки, а не 12."""
    plan = plan_of([ROW_C_1, ROW_C_2, ROW_C_1])
    assert len(plan.unloadings) == 1
    assert plan.vehicle_count() == 3
    assert all(vehicle.unloading_index == 1 for vehicle in plan.vehicles)


def test_plan_point_fields_for_form():
    plan = plan_of([ROW_C_1])
    loading = plan.loadings[0].as_dict()
    unloading = plan.unloadings[0].as_dict()
    assert set(loading) == {"name", "address", "date", "time_window"}
    assert loading["address"] == CHEKHOV_ADDRESS
    # Даты мест из файла не переносятся (решение оператора 08.12.2026):
    # один и тот же склад в файле встречается с разными датами, и место
    # получало дату первой строки (30.11 вместо даты текущего рейса).
    assert loading["date"] == "", "дата места из файла не берётся"
    assert unloading["name"] == 'ООО "ТЕРРА АВТО"'
    assert unloading["address"] == KAZAN_ADDRESS
    assert unloading["date"] == ""


def test_plan_route():
    plan = plan_of([ROW_C_1, ROW_C_2])
    assert plan.route == "Чехов - Казань"


def test_plan_vehicle_dict_for_form():
    vehicle = plan_of([ROW_C_1]).vehicles[0]
    data = vehicle.as_dict()
    assert data == {"vin": VIN_1, "brand_model": "S9 SX Premium",
                    "loading_index": 1, "unloading_index": 1}


def test_plan_keeps_signature_and_layout_flag():
    plan = plan_of([ROW_C_1], signature="DVTTPOPF", layout_known=True,
                   layout_title="Заказчик 1")
    assert plan.signature == "DVTTPOPF"
    assert plan.layout_known is True
    assert plan.layout_title == "Заказчик 1"


# ── Пропуски и замечания ────────────────────────────────────────────────────

def test_row_without_vin_is_skipped_and_reported():
    bad = ("30.11.2026", "", "S9", "SX Premium",
           "Chekhov 1 Osnovnoy sklad (avto)", 'ООО "ТЕРРА АВТО"',
           KAZAN_ADDRESS, "Дийканов")
    plan = plan_of([ROW_C_1, bad])
    assert plan.vehicle_count() == 1
    assert plan.rows_skipped == 1
    assert any("без VIN" in problem for problem in plan.problems)


def test_repeated_vin_is_reported():
    plan = plan_of([ROW_C_1, ROW_C_1])
    assert any("повторяется" in problem for problem in plan.problems)


def test_existing_vins_are_reported():
    plan = plan_of([ROW_C_1], existing_vins=[VIN_1.lower()])
    assert any("уже есть в форме" in problem for problem in plan.problems)


def test_unknown_point_is_reported():
    unknown = ("30.11.2026", VIN_1, "S9", "SX Premium",
               "Pikino 2 sklad (avto)", 'ООО "Салон"',
               "Свердловская область, г. Екатеринбург, ул. Новая, д. 7",
               "Иванов Иван Иванович")
    plan = plan_of([unknown])
    assert len(plan.unresolved_points()) == 2
    assert any("Погрузок нет в справочнике" in problem
               for problem in plan.problems)
    assert any("Выгрузок нет в справочнике" in problem
               for problem in plan.problems)


def test_missing_brand_is_reported():
    row = ("30.11.2026", VIN_1, "", "",
           "Chekhov 1 Osnovnoy sklad (avto)", 'ООО "ТЕРРА АВТО"',
           KAZAN_ADDRESS, "Иванов Иван Иванович")
    plan = plan_of([row])
    assert plan.vehicles[0].brand_model == ""
    assert any("Марка/модель не определена" in problem
               for problem in plan.problems)


def test_plan_without_vin_column_is_empty():
    plan = build_plan(sheet([ROW_C_1]), {ROLE_LOADING: 4}, directory())
    assert plan.is_empty
    assert any("колонку с VIN" in problem for problem in plan.problems)


def test_same_loading_and_unloading_is_flagged():
    row = ("30.11.2026", VIN_1, "S9", "SX Premium",
           STAVROPOL_ADDRESS, 'ООО "Автоюг Ставрополь"', STAVROPOL_ADDRESS,
           "Иванов Иван Иванович")
    plan = plan_of([row])
    assert any("совпали" in warning
               for warning in plan.vehicles[0].warnings)


# ── Сдвинутые строки ────────────────────────────────────────────────────────

def test_vin_found_in_another_column():
    """
    Файл (6): первая строка сдвинута — VIN оказался в соседней колонке.
    Строка не теряется, марка не склеивается с VIN.
    """
    shifted = ("10.11.2026", "15801", "JETOUR DASHING", VIN_3, "JMR-A061",
               'ООО "Автоюг"', STAVROPOL_ADDRESS, "Жир Анатолий")
    plan = plan_of([shifted])
    assert plan.vehicle_count() == 1
    vehicle = plan.vehicles[0]
    assert vehicle.vin == VIN_3
    assert vehicle.brand_model == "JETOUR DASHING", "VIN в марку не попал"
    assert any("VIN найден в другой колонке" in problem
               for problem in plan.problems)


def test_unloading_taken_from_neighbour_column():
    """В колонке выгрузки стоит наименование салона — адрес ищется правее."""
    roles = {ROLE_DATE: 0, ROLE_VIN: 1, ROLE_MODEL: 2, ROLE_TRIM: 3,
             ROLE_LOADING: 4, ROLE_UNLOADING: 5}
    row = ("10.11.2026", "15801", "JETOUR DASHING", VIN_3, "JMR-A061",
           'ООО "Автоюг Ставрополь"', STAVROPOL_ADDRESS, "Жир Анатолий")
    plan = plan_of([row], roles=roles)
    assert plan.unloadings[0].address == STAVROPOL_ADDRESS
    assert any("из соседней колонки" in warning
               for warning in plan.vehicles[0].warnings)


# ── Пустой файл ─────────────────────────────────────────────────────────────

def test_empty_sheet_gives_empty_plan():
    plan = build_plan(Sheet(source="пусто.xlsx", rows=()), ROLES_C, directory())
    assert plan.is_empty
    assert plan.rows_total == 0


# ── Получатель и вторая дата из файла (рейс Бондарева) ─────────────────────

#: Раскладка с колонкой получателя и второй датой.
ROLES_FULL = {
    ROLE_DATE: 0, ROLE_VIN: 1, ROLE_MODEL: 2, ROLE_TRIM: 3, ROLE_LOADING: 4,
    ROLE_UNLOADING_NAME: 5, ROLE_UNLOADING: 6, ROLE_UNLOADING_DATE: 7,
}

ROW_FULL_1 = ("30.11.2026", VIN_1, "Aion V", "EX",
              "Chekhov 1 Osnovnoy sklad (avto)",
              'ООО "Мэйджор Авто Комплекс"', KAZAN_ADDRESS, "11.12.2026")
ROW_FULL_2 = ("30.11.2026", VIN_2, "GS4", "GL 4WD",
              "Chekhov 1 Osnovnoy sklad (avto)",
              'ООО "Мэйджор Авто Комплекс"', KAZAN_ADDRESS, "12.12.2026")


def test_receiver_name_is_taken_from_file():
    """
    Получатель печатается из файла, а не из справочника.

    Именно из-за этого в договоре оказались «Ринг С» и «СТОЛИЦА» вместо
    «Мэйджор Авто Комплекс»: имя точки бралось из базы.
    """
    plan = plan_of([ROW_FULL_1], ROLES_FULL)
    assert plan.unloadings[0].name == 'ООО "Мэйджор Авто Комплекс"'
    assert plan.unloadings[0].address == KAZAN_ADDRESS


def test_second_date_goes_to_plan_dates_only():
    """Вторая дата — выгрузка по строке: она уходит ТОЛЬКО в плановые даты."""
    plan = plan_of([ROW_FULL_1, ROW_FULL_2], ROLES_FULL)
    assert plan.unloadings[0].date == "", "дата места из файла не берётся"
    assert plan.loading_date == "11.12.2026", "подача — самая ранняя дата рейса"
    assert plan.unloading_date == "12.12.2026", "выгрузка — самая поздняя"


def test_order_date_is_not_put_into_loading_point_when_two_dates():
    """При двух датах первая — дата заявки, и в точку погрузки она не идёт."""
    plan = plan_of([ROW_FULL_1], ROLES_FULL)
    assert plan.loadings[0].date == ""


def test_salon_inn_from_file_reaches_the_point():
    roles = dict(ROLES_FULL)
    roles[ROLE_SALON_INN] = 8
    row = ROW_FULL_1 + ("7707654321",)
    plan = plan_of([row], roles)
    assert plan.unloadings[0].salon_inn == "7707654321"


def test_unused_column_is_reported():
    """«Срочный» в 9-й колонке больше не проходит молча."""
    row = ROW_FULL_1 + ("срочный",)
    plan = plan_of([row], ROLES_FULL)
    assert any("Колонка 9" in problem and "срочный" in problem
               for problem in plan.problems)


def test_new_unloading_address_is_marked_for_creation():
    new_address = ("Липецкая область, г.о. город Липецк, г. Липецк, "
                   "ул. 50 лет НЛМК, стр. 22а")
    row = (ROW_FULL_1[0], ROW_FULL_1[1], "Aion V", "EX", ROW_FULL_1[4],
           'ООО "Мэйджор Авто Комплекс"', new_address, "11.12.2026")
    plan = plan_of([row], ROLES_FULL)

    point = plan.unloadings[0]
    assert point.new, "точки нет в справочнике"
    assert point.name == 'ООО "Мэйджор Авто Комплекс"'
    assert point in plan.new_points()
    assert any("будут добавлены" in problem for problem in plan.problems)


def test_city_on_skiy_suffix_is_kept_for_route():
    """
    Город «Березовский» — не район: он должен попасть в маршрут.

    Раньше `_sane_city` отбрасывал всё на «-ский», и в договоре рейса
    Бондарева маршрут кончался «Чехов - Липецк, Омск, Новосибирск».
    """
    beryozovsky = ("Свердловская область, м.о. Березовский, г Березовский, "
                   "ул Кольцевая, стр. 4")
    directory_with_point = directory() + [
        DirectoryRecord(id=619, point_type=POINT_UNLOADING,
                        address=beryozovsky, name='ООО "СТОЛИЦА"',
                        city="березовский", salon_city="Березовский"),
    ]
    row = (ROW_FULL_1[0], ROW_FULL_1[1], "Aion V", "EX", ROW_FULL_1[4],
           'ООО "Мэйджор Авто Комплекс"', beryozovsky, "12.12.2026")
    plan = build_plan(sheet([row]), ROLES_FULL, directory_with_point)

    assert plan.unloadings[0].city == "Березовский"
    assert plan.route == "Чехов - Березовский"


# ── Салон получателя: имя места из файла (рейс Турбина) ───────────────────

SPB_LOADING = ("РФ,197701, г. Санкт-Петербург, вн. тер. г. город Сестрорецк, "
               "Левашовское шоссе, дом 20, строение 1")
ULYANOVSK_UNLOADING = ("432032, Ульяновская область, г.о. город Ульяновск, "
                       "г. Ульяновск, ул. Октябрьская, Дом 51")

ROLES_TURBA = {
    ROLE_DATE: 0, ROLE_VIN: 1, ROLE_MODEL: 2, ROLE_LOADING: 3,
    ROLE_UNLOADING: 4, ROLE_UNLOADING_NAME: 5, ROLE_UNLOADING_DATE: 6,
}


def test_unloading_name_is_taken_from_file():
    """
    Юрлицо рядом с адресами — салон ПОЛУЧАТЕЛЯ (куда везут машины).

    Оператор: «ООО "МТМ-АВТО" и "ТД АРМАДА-АВТО" — наименования салонов,
    куда везут». Колонка стоит между адресами, но по смыслу это выгрузка:
    раньше она попадала в погрузку.
    """
    row = ("07.12.2026", VIN_1, "VOTOUR V6 1.6Т", SPB_LOADING,
           ULYANOVSK_UNLOADING, 'ООО "МТМ-АВТО"', "08.12.2026")
    plan = build_plan(sheet([row]), ROLES_TURBA, [])

    assert plan.unloadings[0].name == 'ООО "МТМ-АВТО"'
    assert plan.loadings[0].name == ""
    assert plan.route == "Санкт-Петербург - Ульяновск"
    assert plan.loading_date == "08.12.2026"
    assert plan.unloading_date == "08.12.2026"


# ── Форма с шапкой: «Пункт погрузки» / «Пункт разгрузки» ────────────────────
# Та же структура, что «ЗАЯВКА на перевозку автомобилей»: шапка, две машины
# из разных городов погрузки в разные города доставки, «Дилер» с юрлицом
# получателя и прописка водителя — ещё один адрес правее выгрузки.

H_HEADER = (
    "Номер Лота", "VIN", "Марка", "Модель", "Город погрузки",
    "Пункт погрузки", "Город доставки", "Пункт разгрузки", "Дилер",
    "Код дилера", "Наименование транспортной компании", "Номер автовоза",
    "Фамилия", "Имя", "Отчество", "Дата выдачи В/У", "Прописка",
    "Планируемая дата погрузки", "Время погрузки", "Ставка с НДС",
)
H_LOAD_1 = ("Новомосковск, Тульская область, Узловский район, "
            "ул. Индустриальная, здание 11")
H_LOAD_2 = "Калуга, Калужская область, с. Росва, индустриальный парк Росва"
H_UNLOAD_1 = 'Сургут, Профсоюзов, дом № 1/3, ООО "СК-МОТОРС"'
H_UNLOAD_2 = "Новый Уренгой, Магистральная, дом № 50, ВМ-У-АЗИЯ ООО"
H_REGISTRATION = ("Тюменская область, Тюменский район, с. Червишево, "
                  "ул. Строителей, д. 5, кв. 24")


def _header_data_row(vin, model, loading_city, loading, unloading_city,
                     unloading, dealer, date):
    return ["СЛ1", vin, "Haval", model, loading_city, loading,
            unloading_city, unloading, dealer, "СЛ-001",
            'ООО "ПЕРЕВОЗЧИК"', "А001АА 01", "Иванов", "Иван", "Иванович",
            "18.08.2023", H_REGISTRATION, date, "15:00", "700000"]


def header_form_sheet(rows=None) -> Sheet:
    data = rows if rows is not None else [
        _header_data_row(VIN_1, "H3", "Новомосковск", H_LOAD_1, "Сургут",
                         H_UNLOAD_1, 'ООО "СК-МОТОРС"', "25.12.2026"),
        _header_data_row(VIN_2, "M6", "Калуга", H_LOAD_2, "Новый Уренгой",
                         H_UNLOAD_2, "ВМ-У-АЗИЯ ООО", "26.12.2026"),
    ]
    return sheet(
        [["", "ЗАЯВКА на перевозку автомобилей"],
         ["Дата заявки:", "23.12.2026"],
         list(H_HEADER), *data,
         ["", "", "Заказчик", "", "", "", "", "", "", "Перевозчик"],
         ["", "", "Сюрлогистик", "", "", "", "", "", "",
          'ООО "ПЕРЕВОЗЧИК"'],
         ["", "", "ФИО, подпись, печать"]]
    )


def header_plan(rows=None, directory_records=None):
    sheet = header_form_sheet(rows)
    roles = detect_sheet_roles(sheet)
    records = [] if directory_records is None else directory_records
    return build_plan(sheet, roles, records, header_row=2)


def test_header_form_places_loading_and_unloading_by_labels():
    """Главная проверка: где погрузка и где выгрузка — по шапке, не по правому краю."""
    plan = header_plan()

    assert plan.vehicle_count() == 2
    assert [vehicle.brand_model for vehicle in plan.vehicles] == [
        "Haval H3", "Haval M6"
    ]
    assert [vehicle.loading_index for vehicle in plan.vehicles] == [1, 2]
    assert [vehicle.unloading_index for vehicle in plan.vehicles] == [1, 2]
    assert [point.raw for point in plan.loadings] == [H_LOAD_1, H_LOAD_2]
    assert [point.raw for point in plan.unloadings] == [H_UNLOAD_1, H_UNLOAD_2]
    assert [point.name for point in plan.unloadings] == [
        'ООО "СК-МОТОРС"', "ВМ-У-АЗИЯ ООО"
    ], "получатель — из колонки «Дилер»"
    assert all(H_REGISTRATION not in (point.raw, point.address)
               for point in (*plan.loadings, *plan.unloadings))


def test_header_form_route_uses_city_columns():
    """Города маршрута — из «Город погрузки» / «Город доставки»."""
    plan = header_plan()

    assert [point.city for point in plan.loadings] == [
        "Новомосковск", "Калуга"
    ]
    assert [point.city for point in plan.unloadings] == [
        "Сургут", "Новый Уренгой"
    ]
    assert plan.route == "Новомосковск, Калуга - Сургут, Новый Уренгой"


def test_city_column_wins_over_directory_city():
    """Справочник дал «Росва» из адреса, а заказчик прямо указал «Калуга»."""
    record = DirectoryRecord(id=605, point_type=POINT_LOADING,
                             address=H_LOAD_2, city="Росва")
    plan = header_plan(directory_records=[record])

    assert plan.loadings[1].found
    assert plan.loadings[1].city == "Калуга"
    assert plan.route.startswith("Новомосковск, Калуга - ")


def test_header_form_planned_loading_date_from_column():
    """«Планируемая дата погрузки» → плановая подача (самая ранняя)."""
    plan = header_plan()

    assert plan.loading_date == "25.12.2026"
    assert plan.unloading_date == "", "даты выгрузки в форме нет"
    assert plan.loadings[0].date == "", "дата места по-прежнему не ставится"


def test_header_form_ignores_title_header_and_footer_rows():
    """Заголовок, шапка и подвал — не «пропущенные строки без VIN»."""
    plan = header_plan()

    assert plan.header_row == 2
    assert plan.rows_total == 2
    assert plan.rows_skipped == 0
    assert not any("Пропущено строк без VIN" in problem
                   for problem in plan.problems)
    assert not any("не распознана" in problem for problem in plan.problems), (
        "подписанные в шапке колонки (водитель, паспорт, прицеп…) — не мусор"
    )


def test_header_form_counts_row_without_vin_inside_data():
    rows = [
        _header_data_row(VIN_1, "H3", "Новомосковск", H_LOAD_1, "Сургут",
                         H_UNLOAD_1, 'ООО "СК-МОТОРС"', "25.12.2026"),
        ["", "пустая строка с текстом", "", "", "", "", "", "", ""],
        _header_data_row(VIN_2, "M6", "Калуга", H_LOAD_2, "Новый Уренгой",
                         H_UNLOAD_2, "ВМ-У-АЗИЯ ООО", "26.12.2026"),
    ]
    plan = header_plan(rows)

    assert plan.rows_total == 3
    assert plan.rows_skipped == 1
    assert any("Пропущено строк без VIN: 1" in problem
               for problem in plan.problems)


def test_blank_loading_cell_with_header_is_not_filled_from_unloading():
    """С шапкой пустая ячейка погрузки — это отсутствие погрузки в строке."""
    row = _header_data_row(VIN_1, "H3", "Новомосковск", H_LOAD_1, "Сургут",
                           H_UNLOAD_1, 'ООО "СК-МОТОРС"', "25.12.2026")
    row[5] = ""
    plan = header_plan([row])

    assert plan.vehicles[0].loading_index == 0
    assert plan.loadings == ()
    assert [point.raw for point in plan.unloadings] == [H_UNLOAD_1], (
        "адрес выгрузки не уехал в погрузку"
    )
    assert any("Место погрузки в файле не найдено" in problem
               for problem in plan.problems)
