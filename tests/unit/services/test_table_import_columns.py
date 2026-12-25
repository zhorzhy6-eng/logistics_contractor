#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты определения колонок (services/table_import/columns.py).

Главное, что проверяется: роли колонок находятся ПО СОДЕРЖИМОМУ для всех
четырёх раскладок, которые встречаются в файлах заказчика, и подпись
раскладки у одинаковых файлов совпадает (на ней стоит «запомнить раскладку»).

Синтетические сетки повторяют реальные файлы по смыслу, но без данных
заказчика: VIN вымышленные, адреса — вымышленные улицы.
"""

from __future__ import annotations

import json

from services.table_import.columns import (
    ROLE_DATE,
    ROLE_DRIVER,
    ROLE_LOADING,
    ROLE_LOADING_CITY,
    ROLE_LOADING_DATE,
    ROLE_LOADING_NAME,
    ROLE_MODEL,
    ROLE_PLATE,
    ROLE_SALON_INN,
    ROLE_TRIM,
    ROLE_UNLOADING,
    ROLE_UNLOADING_CITY,
    ROLE_UNLOADING_DATE,
    ROLE_UNLOADING_NAME,
    ROLE_VIN,
    describe_roles,
    detect_roles,
    detect_sheet_roles,
    find_header,
    is_address,
    is_date,
    is_fio,
    is_inn,
    is_model_like,
    is_org,
    is_place,
    is_plate,
    is_salon_code,
    is_vin,
    is_warehouse_code,
    layout_signature,
    profile_column,
    profile_columns,
    roles_are_valid,
    saved_layout_conflicts_with_header,
    saved_layout_is_stale,
)
from services.table_import.layout_store import LAYOUT_VERSION, remember_layout
from services.table_import.reader import Sheet

VIN_1 = "LMGJF3S8XT1001446"
VIN_2 = "LMGJU3G85T1067580"
VIN_3 = "HACAALB33T1K08937"
ADDRESS_LOADING = "Московская область, г. Тестовск, ул. Заводская, д. 1"
ADDRESS_UNLOADING = "Республика Татарстан, г. Казань, ул. Пробная, д. 20"
WAREHOUSE = "Chekhov 1 Osnovnoy sklad (avto)"


def sheet_of(rows) -> Sheet:
    """Sheet из списка строк (ширина — по самой длинной строке)."""
    width = max(len(row) for row in rows)
    padded = tuple(tuple(str(value) for value in row) + ("",) * (width - len(row))
                   for row in rows)
    return Sheet(source="test.xlsx", rows=padded)


# ── Признаки значений ───────────────────────────────────────────────────────

def test_vin_predicate():
    assert is_vin(VIN_1)
    assert is_vin(VIN_1.lower())
    assert not is_vin("LMGJF3S8XT100144")      # 16 символов
    assert not is_vin("LMGJF3S8XT1001446X")    # 18 символов
    assert not is_vin("LMGJF3S8XT100144I")     # буква I в VIN запрещена
    assert not is_vin("")


def test_date_plate_fio_org_predicates():
    assert is_date("04.12.2026")
    assert is_date("4.12.26")
    assert not is_date("04.12.2026 09:00")
    assert is_plate("К164УР790")
    assert is_plate("Н039СО 190")
    assert not is_plate("04KG770AFG")
    assert is_fio("Хабибуллаев Авазбек Рустамжонович")
    assert not is_fio("ООО Ромашка Люкс")
    assert is_org('ООО "ТЕРРА АВТО"')
    assert is_org("ИП Хейгетян")
    assert not is_org("ВОТУР РУС")


def test_place_predicates():
    assert is_address(ADDRESS_LOADING)
    assert not is_address("г. Москва")             # слишком коротко
    assert is_warehouse_code(WAREHOUSE)
    assert is_warehouse_code('ТЛЦ "Белый Раст"')
    assert is_salon_code("JMR-A061")
    assert not is_salon_code("JMR-061")
    assert is_place(ADDRESS_LOADING)
    assert is_place(WAREHOUSE)
    assert is_place("JMR-A061")
    assert not is_place('ООО "ТЕРРА АВТО"')


def test_model_like_predicate():
    assert is_model_like("S9")
    assert is_model_like("GS8IIFL")
    assert is_model_like("SX Premium")
    assert is_model_like("JETOUR DASHING")
    assert is_model_like("Volvo")
    assert not is_model_like("04.12.2026")
    assert not is_model_like(ADDRESS_LOADING)
    assert not is_model_like('ООО "ТЕРРА АВТО"')
    assert not is_model_like("12345")


# ── Профиль колонки ─────────────────────────────────────────────────────────

def test_profile_counts_filled_and_unique():
    profile = profile_column(0, [VIN_1, VIN_2, "", VIN_1])
    assert profile.index == 0
    assert profile.filled == 3
    assert profile.unique == 2
    assert profile.score("vin") == 1.0
    assert profile.sample == VIN_1


def test_profile_of_empty_column():
    profile = profile_column(3, ["", "  "])
    assert profile.filled == 0
    assert profile.kind == "E"


# ── Четыре раскладки заказчика ──────────────────────────────────────────────

def layout_a() -> Sheet:
    """Файл (1): модель, VIN, погрузка, салон выгрузки, адрес выгрузки…"""
    return sheet_of([
        ["JETOUR DASHING", VIN_1, ADDRESS_LOADING, 'ООО "Альфа"',
         ADDRESS_UNLOADING, "Иванов Иван Иванович", "Volvo", "04KG770AFG",
         "04.12.2026"],
        ["S9", VIN_2, WAREHOUSE, 'ООО "Бета"', ADDRESS_UNLOADING,
         "Иванов Иван Иванович", "Volvo", "04KG770AFG", "04.12.2026"],
    ])


def layout_b() -> Sheet:
    """Файл (2): дата, модель, VIN, погрузка, юрлицо, выгрузка, водитель…"""
    return sheet_of([
        ["11.11.2026", "VOTOUR V5", VIN_1, ADDRESS_LOADING, "ВОТУР РУС ООО",
         ADDRESS_UNLOADING, "Клюкин Денис Васильевич", "MAN", "К164УР790",
         "03.12.2026"],
        ["11.11.2026", "VOTOUR V5", VIN_2, ADDRESS_LOADING, "ВОТУР РУС ООО",
         ADDRESS_UNLOADING, "Клюкин Денис Васильевич", "MAN", "К164УР790",
         "03.12.2026"],
    ])


def layout_c() -> Sheet:
    """Файл (3): дата, VIN, модель, комплектация, склад, салон, адрес…"""
    return sheet_of([
        ["30.11.2026", VIN_1, "S9", "SX Premium", WAREHOUSE, 'ООО "ТЕРРА"',
         ADDRESS_UNLOADING, "Дийканов Абдушукур", "volvo", "04KG667ARJ",
         "02.12.2026"],
        ["30.11.2026", VIN_2, "GS8IIFL", "GX Premium", WAREHOUSE, 'ООО "ТЕРРА"',
         ADDRESS_UNLOADING, "Дийканов Абдушукур", "volvo", "04KG667ARJ",
         "02.12.2026"],
    ])


def layout_d() -> Sheet:
    """
    Файл (6): как С, но марка перед VIN и сдвинутая первая строка.

    Строк четыре, а не две: в реальном файле сдвинута ОДНА строка из семи,
    и доля адресов в колонке выгрузки остаётся высокой. На двух строках
    (одна сдвинута) доля падала бы до 0.5 — это не свойство раскладки, а
    следствие слишком короткой пробы.
    """
    return sheet_of([
        ["10.11.2026", "15801", "JETOUR DASHING", VIN_3, "JMR-A061",
         'ТЛЦ "Белый Раст", Московская обл., Дмитровский район',
         "АВТОЮГ СТАВРОПОЛЬ ООО",
         "355047, Ставропольский край, г. Ставрополь, ул. Октябрьская, 204",
         "Жир Анатолий Григорьевич", "Volvo", "С206ОХ 125", "02.12.2026"],
        ["27.11.2026", VIN_1, "GS4", "GL 4WD", WAREHOUSE, 'ООО "Диамант"',
         ADDRESS_UNLOADING, "Жир Анатолий Григорьевич", "Volvo", "С206ОХ 125",
         "02.12.2026"],
        ["27.11.2026", VIN_2, "GS4", "GL 4WD", WAREHOUSE, 'ООО "Диамант"',
         ADDRESS_UNLOADING, "Жир Анатолий Григорьевич", "Volvo", "С206ОХ 125",
         "02.12.2026"],
        ["27.11.2026", VIN_3, "S7", "SX Premium", WAREHOUSE, 'ООО "Диамант"',
         ADDRESS_UNLOADING, "Жир Анатолий Григорьевич", "Volvo", "С206ОХ 125",
         "02.12.2026"],
    ])


def test_layout_a_roles():
    roles = detect_roles(profile_columns(layout_a()))
    assert roles[ROLE_VIN] == 1
    assert roles[ROLE_MODEL] == 0
    assert roles[ROLE_LOADING] == 2
    assert roles[ROLE_UNLOADING] == 4
    assert roles[ROLE_DRIVER] == 5
    assert roles[ROLE_DATE] == 8
    assert ROLE_PLATE not in roles, "номера «04KG770AFG» — не формат госномера"


def test_layout_b_roles():
    roles = detect_roles(profile_columns(layout_b()))
    assert roles[ROLE_VIN] == 2
    assert roles[ROLE_MODEL] == 1
    assert roles[ROLE_LOADING] == 3
    assert roles[ROLE_UNLOADING] == 5
    assert roles[ROLE_PLATE] == 8
    assert roles[ROLE_DRIVER] == 6
    assert roles[ROLE_DATE] == 0


def test_layout_c_roles_with_trim():
    roles = detect_roles(profile_columns(layout_c()))
    assert roles[ROLE_VIN] == 1
    assert roles[ROLE_MODEL] == 2
    assert roles[ROLE_TRIM] == 3, "комплектация — колонка сразу за моделью"
    assert roles[ROLE_LOADING] == 4
    assert roles[ROLE_UNLOADING] == 6


def test_layout_d_roles():
    roles = detect_roles(profile_columns(layout_d()))
    assert roles[ROLE_VIN] == 1
    assert roles[ROLE_MODEL] == 2
    assert roles[ROLE_LOADING] == 4
    assert roles[ROLE_UNLOADING] == 6


def test_signature_is_same_for_same_layout():
    """Два файла одного заказчика дают одну подпись — на ней «запомнить»."""
    first = layout_signature(profile_columns(layout_c()))
    second = layout_signature(profile_columns(layout_c()))
    assert first == second
    assert len(first) == layout_c().width


def test_signature_differs_for_different_layouts():
    assert layout_signature(profile_columns(layout_a())) != \
        layout_signature(profile_columns(layout_c()))


def test_signature_has_no_data():
    """Подпись — только типы колонок: её можно писать в журнал и файл."""
    signature = layout_signature(profile_columns(layout_c()))
    assert set(signature) <= set("VAPDNFOMTEI")


def test_detect_roles_without_vin_gives_no_vin_role():
    sheet = sheet_of([["a", "b", "c"], ["d", "e", "f"]])
    roles = detect_roles(profile_columns(sheet))
    assert ROLE_VIN not in roles


# ── Раскладка с получателем и второй датой (файл оператора) ────────────────

def real_layout() -> Sheet:
    """
    Файл с двумя датами и колонкой получателя — как «Новая таблица.xlsx».

    Прежний разбор её не понимал: дата заявки уходила в точку погрузки,
    вторая дата и юрлицо получателя пропадали, и в договор попадало имя
    из справочника.
    """
    return sheet_of([
        ["30.11.2026", VIN_1, "Aion V", "EX", WAREHOUSE,
         'ООО "Мэйджор Авто Комплекс"', ADDRESS_UNLOADING,
         "Бондарев Роман Владимирович", "SCANIA", "У163НО716", "11.12.2026"],
        ["30.11.2026", VIN_2, "GS4", "GL 4WD", WAREHOUSE,
         'ООО "Мэйджор Авто Комплекс"', ADDRESS_UNLOADING,
         "Бондарев Роман Владимирович", "SCANIA", "У163НО716", "12.12.2026"],
    ])


def test_real_layout_roles_with_receiver_and_second_date():
    roles = detect_roles(profile_columns(real_layout()))
    assert roles[ROLE_VIN] == 1
    assert roles[ROLE_MODEL] == 2
    assert roles[ROLE_TRIM] == 3
    assert roles[ROLE_LOADING] == 4
    assert roles[ROLE_UNLOADING] == 6
    assert roles[ROLE_DRIVER] == 7
    assert roles[ROLE_PLATE] == 9
    assert roles[ROLE_DATE] == 0, "первая дата — дата заявки"
    assert roles[ROLE_UNLOADING_DATE] == 10, "вторая дата — дата рейса"
    assert roles[ROLE_UNLOADING_NAME] == 5, "колонка юрлица — получатель"


def test_salon_inn_column_is_detected():
    """Колонка ИНН (10/12 цифр с контрольными) отделяется от прочих цифр."""
    sheet = sheet_of([
        ["7707654321", VIN_1, ADDRESS_LOADING],
        ["7707083893", VIN_2, ADDRESS_LOADING],
    ])
    roles = detect_roles(profile_columns(sheet))
    assert roles[ROLE_SALON_INN] == 0


def test_inn_predicate_checks_control_digits():
    assert is_inn("7707654321")
    assert is_inn("500100732259")
    assert not is_inn("7707654320"), "контрольная цифра не сходится"
    assert not is_inn("1234567890")
    assert not is_inn("ООО Ромашка")
    assert not is_inn("7707654321/770701001")


# ── Три «похожих на место» колонки: код + адрес погрузки + адрес выгрузки ──

def turba_layout() -> Sheet:
    """
    Файл рейса Турбина: код SVO, адрес погрузки, юрлицо, адрес выгрузки.

    Слева код («VR-139», «JMR-A203»), потом адрес погрузки (колонка F),
    юрлицо отправителя, адрес выгрузки (колонка H). Импорт считал погрузкой
    КОД, а адрес погрузки уезжал в выгрузку.
    """
    return sheet_of([
        ["07.12.2026", "Заявка на перевозку LTL № 433 от 19.11.2026",
         "VOTOUR V6 1.6Т 8 АКП Престиж", VIN_1, "VR-139",
         "РФ,197701, г. Санкт-Петербург, вн. тер. г. город Сестрорецк, "
         "Левашовское шоссе, дом 20, строение 1", 'ООО "МТМ-АВТО"',
         "432032, Ульяновская область, г.о. город Ульяновск, г. Ульяновск, "
         "ул. Октябрьская, Дом 51", "Турбин Алексей Юрьевич",
         "Hyundai HD-500", "к843мр147", "08.12.2026", "ООО Технологистика"],
        ["07.12.2026", "Заявка на перевозку LTL № 16620 от 03.12.2026",
         "JETOUR T1 2.0Т 8AT Престиж", VIN_2, "JMR-A108",
         "197730, Город Санкт-Петербург, п Белоостров, ш Новое, Дом 49, "
         "Литера А", 'ООО "ТД АРМАДА-АВТО"',
         "432071, Ульяновская область, г Ульяновск, ул Урицкого, д. 39",
         "Турбин Алексей Юрьевич", "Hyundai HD-500", "к843мр147",
         "08.12.2026", "ООО Технологистика"],
    ])


def test_address_columns_win_over_codes():
    """
    Погрузка — ЛЕВЫЙ адрес, выгрузка — ПРАВЫЙ; код местом не считается.

    Это правило оператора: «адреса левее — погрузка, правее — разгрузка».
    """
    roles = detect_roles(profile_columns(turba_layout()))
    assert roles[ROLE_VIN] == 3
    assert roles[ROLE_LOADING] == 5, "колонка F — адрес погрузки"
    assert roles[ROLE_UNLOADING] == 7, "колонка H — адрес выгрузки"
    assert roles[ROLE_UNLOADING_NAME] == 6, "юрлицо рядом — получатель"
    assert ROLE_LOADING_NAME not in roles
    assert roles[ROLE_LOADING] != 4, "код VR-139 погрузкой быть не должен"
    assert roles[ROLE_LOADING] != 4


def test_code_column_keeps_name_role_for_our_warehouse_layout():
    """
    Погрузка кодом нашего склада: юрлицо между адресами — получатель.

    Так было в рейсе Бондарева («Chekhov 1 Osnovnoy sklad (avto)» + адрес
    выгрузки и «Мэйджор Авто Комплекс» между ними).
    """
    roles = detect_roles(profile_columns(real_layout()))
    assert roles[ROLE_LOADING] == 4
    assert roles[ROLE_UNLOADING] == 6
    assert roles[ROLE_UNLOADING_NAME] == 5
    assert ROLE_LOADING_NAME not in roles


def test_places_are_found_regardless_of_column_letter():
    """
    «Левее — погрузка, правее — выгрузка» не зависит от букв колонок.

    Здесь адреса стоят в других местах (B и E), между ними код салона и
    юрлицо — раскладка не совпадает ни с файлом Турбина, ни с Бондарева.
    """
    sheet = sheet_of([
        [VIN_1, ADDRESS_LOADING, "JMR-A203", 'ООО "Альфа"', ADDRESS_UNLOADING,
         "04.12.2026"],
        [VIN_2, ADDRESS_LOADING, "JMR-A204", 'ООО "Бета"', ADDRESS_UNLOADING,
         "04.12.2026"],
    ])
    roles = detect_roles(profile_columns(sheet))
    assert roles[ROLE_VIN] == 0
    assert roles[ROLE_LOADING] == 1
    assert roles[ROLE_UNLOADING] == 4
    assert roles[ROLE_UNLOADING_NAME] == 3, "юрлицо — получатель"


def test_warehouse_code_is_loading_even_to_the_right_of_address():
    """
    Код нашего склада — это ПОГРУЗКА, где бы колонка ни стояла.

    Заказчик пишет склад латиницей («Chekhov 1 Osnovnoy sklad (avto)») —
    это место, откуда забирают машины.
    """
    sheet = sheet_of([
        [ADDRESS_UNLOADING, WAREHOUSE, VIN_1],
        [ADDRESS_UNLOADING, WAREHOUSE, VIN_2],
    ])
    roles = detect_roles(profile_columns(sheet))
    assert roles[ROLE_LOADING] == 1, "код склада — погрузка"
    assert roles[ROLE_UNLOADING] == 0, "единственный адрес — выгрузка"


def test_salon_code_is_not_loading():
    """
    Код салона (JMR-A203) погрузкой не становится.

    Это не место начала маршрута: в файле Турбина такой код стоял слева от
    адресов, и импорт делал его погрузкой. Теперь адрес из файла — погрузка,
    а код салона относится к стороне выгрузки.
    """
    sheet = sheet_of([
        [VIN_1, "JMR-A203", ADDRESS_UNLOADING],
        [VIN_2, "JMR-A204", ADDRESS_UNLOADING],
    ])
    roles = detect_roles(profile_columns(sheet))
    assert roles[ROLE_LOADING] == 2, "погрузка — адрес из файла"
    assert roles[ROLE_UNLOADING] == 1, "код салона — сторона выгрузки"


def test_unknown_code_is_not_a_place_at_all():
    """Код «VR-139» местом не считается: остаётся адрес из файла."""
    sheet = sheet_of([
        [VIN_1, "VR-139", ADDRESS_UNLOADING],
        [VIN_2, "VR-140", ADDRESS_UNLOADING],
    ])
    roles = detect_roles(profile_columns(sheet))
    assert roles[ROLE_LOADING] == 2
    assert ROLE_UNLOADING not in roles


# ── Проверка сохранённой раскладки ──────────────────────────────────────────

def test_roles_are_valid():
    assert roles_are_valid({ROLE_VIN: 0, ROLE_LOADING: 2}, width=3)
    assert not roles_are_valid({ROLE_VIN: 5}, width=3), "колонки нет"
    assert not roles_are_valid({ROLE_VIN: 0, ROLE_LOADING: 0}, width=3), "повтор"
    assert not roles_are_valid({"неизвестная": 0}, width=3)


def test_describe_roles_counts_columns_from_one():
    text = describe_roles({ROLE_VIN: 1, ROLE_LOADING: 4})
    assert "VIN-код=2" in text
    assert "Место погрузки=5" in text


# ── Устаревшая сохранённая раскладка ───────────────────────────────────────

def test_old_saved_layout_with_salon_code_as_loading_is_stale():
    """
    Старая раскладка (до ETRN-49) сделала погрузкой код салона.

    Подпись файла не изменилась, поэтому без проверки такая раскладка
    применялась бы к каждому следующему файлу заказчика.
    """
    profiles = profile_columns(turba_layout())
    saved = {ROLE_VIN: 3, ROLE_LOADING: 4, ROLE_UNLOADING: 5}
    assert saved_layout_is_stale(saved, profiles)


def test_old_saved_layout_with_org_as_loading_is_stale():
    profiles = profile_columns(real_layout())
    saved = {ROLE_VIN: 1, ROLE_LOADING: 5, ROLE_UNLOADING: 6}
    assert saved_layout_is_stale(saved, profiles)


def test_saved_layout_with_addresses_is_not_stale():
    """Оператор мог поправить раскладку руками — это уважаем."""
    profiles = profile_columns(real_layout())
    saved = {ROLE_VIN: 1, ROLE_LOADING: 4, ROLE_UNLOADING: 6}
    assert not saved_layout_is_stale(saved, profiles)


def test_saved_layout_with_warehouse_code_is_not_stale():
    """Код нашего склада — законная погрузка."""
    profiles = profile_columns(real_layout())
    saved = {ROLE_VIN: 1, ROLE_LOADING: 4}
    assert not saved_layout_is_stale(saved, profiles)


def test_saved_layout_without_place_roles_is_stale():
    """
    Раскладка без погрузки/выгрузки при адресах в файле — бесполезна.

    Так выглядела сохранённая раскладка 08.12.2026: подсказка ИИ назвала
    адреса «наименованиями» и вытеснила места, и в таблице машин появился
    JMR-A203 в погрузке.
    """
    profiles = profile_columns(turba_layout())
    saved = {ROLE_VIN: 3, ROLE_LOADING_NAME: 5, ROLE_UNLOADING_NAME: 7}
    assert saved_layout_is_stale(saved, profiles)


def test_saved_layout_with_loading_name_near_unloading_is_stale():
    """
    «Наименование погрузки» вплотную к выгрузке — это ошибка ETRN-50.

    Колонка рядом с адресом выгрузки означает салон ПОЛУЧАТЕЛЯ; такая
    сохранённая раскладка пересчитывается.
    """
    profiles = profile_columns(turba_layout())
    saved = {ROLE_VIN: 3, ROLE_LOADING: 5, ROLE_UNLOADING: 7,
             ROLE_LOADING_NAME: 6}
    assert saved_layout_is_stale(saved, profiles)


def test_saved_layout_with_name_on_address_is_stale():
    profiles = profile_columns(turba_layout())
    saved = {ROLE_VIN: 3, ROLE_LOADING: 5, ROLE_UNLOADING: 7,
             ROLE_UNLOADING_NAME: 7}
    assert saved_layout_is_stale(saved, profiles)


def test_saved_layout_with_one_place_role_is_not_stale():
    """Место хотя бы одной стороны назначено — раскладка рабочая."""
    profiles = profile_columns(real_layout())
    assert not saved_layout_is_stale(
        {ROLE_VIN: 1, ROLE_LOADING: 4}, profiles
    )


# ── Адрес с МКАД и километрами (ETRN-61) ─────────────────────────────
MKAD_ADDRESS = "108820, МКАД, 44-й километр, д.1"
BELIY_RAST = ('ТЛЦ "Белый Раст", Московская обл., Дмитровский район, '
              "с. Белый Раст, влад. 112")
AGERMES = "АВТОГЕРМЕС-ЗАПАД ООО"


def test_mkad_address_is_recognized_as_address():
    """«108820, МКАД, 44-й километр, д.1» — адрес, а не пустая колонка."""
    assert is_address(MKAD_ADDRESS)
    assert is_address("Ленинградское шоссе, 44-й километр")


def test_detect_roles_finds_unloading_after_terminal_address():
    """
    Файл оператора: погрузка ТЛЦ «Белый Раст», затем салон и его адрес.

    Колонка «АВТОГЕРМЕС-ЗАПАД ООО» — получатель: она не должна становиться
    наименованием погрузки (жалоба оператора, ETRN-61).
    """
    rows = [
        ("10.12.2026", "16889", "SOUEAST S07", VIN_1, BELIY_RAST,
         AGERMES, MKAD_ADDRESS),
        ("10.12.2026", "16889", "SOUEAST S07", VIN_2, BELIY_RAST,
         AGERMES, MKAD_ADDRESS),
    ]
    sheet = sheet_of(rows)

    roles = detect_roles(profile_columns(sheet))

    assert roles[ROLE_LOADING] == 4
    assert roles[ROLE_UNLOADING] == 6
    assert roles[ROLE_UNLOADING_NAME] == 5
    assert ROLE_LOADING_NAME not in roles


def test_model_with_parentheses_is_recognized():
    """Модель со скобками — как в файле «Объединение» (ETRN-63)."""
    assert is_model_like("EX5 EM-R (P145)")
    assert is_model_like("X5 EM-R (P145)")
    assert is_model_like("JETOUR DASHING")


# ── Форма с шапкой: «Пункт погрузки» / «Пункт разгрузки» ────────────────────
# Синтетическая форма той же структуры, что «ЗАЯВКА на перевозку
# автомобилей»: шапка в третьей строке, слева VIN/марка/модель, затем города
# и пункты, «Дилер», а ПРОПИСКА водителя — ещё одна адресная колонка правее
# выгрузки. По содержимому крайний правый адрес становился выгрузкой.

HEADER_FORM_HEADER = (
    "Номер Лота", "VIN", "Марка", "Модель", "Город погрузки",
    "Пункт погрузки", "Город доставки", "Пункт разгрузки", "Дилер",
    "Код дилера", "Наименование транспортной компании", "Номер автовоза",
    "Фамилия", "Имя", "Отчество", "Дата выдачи В/У", "Прописка",
    "Планируемая дата погрузки", "Время погрузки", "Ставка с НДС",
)
LOAD_1 = "Новомосковск, Тульская область, Узловский район, ул. Индустриальная, здание 11"
LOAD_2 = "Калуга, Калужская область, с. Росва, индустриальный парк Росва"
UNLOAD_1 = 'Сургут, Профсоюзов, дом № 1/3, ООО "СК-МОТОРС"'
UNLOAD_2 = "Новый Уренгой, Магистральная, дом № 50, ВМ-У-АЗИЯ ООО"
REGISTRATION = ("Тюменская область, Тюменский район, с. Червишево, "
                "ул. Строителей, д. 5, кв. 24")


def header_form_rows() -> list:
    """Заголовок, дата заявки, шапка, две машины и подвал «Заказчик»."""
    return [
        ["", "ЗАЯВКА на перевозку автомобилей"],
        ["Дата заявки:", "23.12.2026"],
        list(HEADER_FORM_HEADER),
        ["СЛ1", VIN_1, "Haval", "H3", "Новомосковск", LOAD_1, "Сургут",
         UNLOAD_1, 'ООО "СК-МОТОРС"', "СЛ-001", 'ООО "ПЕРЕВОЗЧИК"',
         "А001АА 01", "Иванов", "Иван", "Иванович", "18.08.2023",
         REGISTRATION, "25.12.2026", "15:00", "700000"],
        ["СЛ1", VIN_2, "Haval", "M6", "Калуга", LOAD_2, "Новый Уренгой",
         UNLOAD_2, "ВМ-У-АЗИЯ ООО", "S-30-001", 'ООО "ПЕРЕВОЗЧИК"',
         "А001АА 01", "Иванов", "Иван", "Иванович", "18.08.2023",
         REGISTRATION, "26.12.2026", "09:00", ""],
        ["", "", "Заказчик", "", "", "", "", "", "", "Перевозчик"],
        ["", "", "Сюрлогистик", "", "", "", "", "", "", 'ООО "ПЕРЕВОЗЧИК"'],
    ]


def header_form_sheet() -> Sheet:
    return sheet_of(header_form_rows())


def test_header_form_content_rules_pick_registration_as_unloading():
    """Ловушка, из-за которой форма разбиралась неверно (до шапки)."""
    roles = detect_roles(profile_columns(header_form_sheet()))
    assert roles[ROLE_LOADING] == 5
    assert roles[ROLE_UNLOADING] == 16, "крайний правый адрес — прописка"


def test_find_header_recognizes_form_labels():
    row, roles = find_header(header_form_sheet())
    assert row == 2
    assert roles[ROLE_VIN] == 1
    assert roles[ROLE_MODEL] == 2
    assert roles[ROLE_TRIM] == 3
    assert roles[ROLE_LOADING_CITY] == 4
    assert roles[ROLE_LOADING] == 5
    assert roles[ROLE_UNLOADING_CITY] == 6
    assert roles[ROLE_UNLOADING] == 7
    assert roles[ROLE_UNLOADING_NAME] == 8
    assert roles[ROLE_LOADING_DATE] == 17


def test_header_does_not_map_service_columns_with_similar_words():
    """«Марка автовоза», «Дата выдачи В/У» — не марка машины и не дата рейса."""
    _row, roles = find_header(header_form_sheet())
    assert ROLE_DATE not in roles
    assert ROLE_UNLOADING_DATE not in roles
    assert ROLE_LOADING_NAME not in roles
    assert all(index not in (10, 15, 16, 18) for index in roles.values())


def test_detect_sheet_roles_header_beats_registration_address():
    """Шапка главнее догадки: выгрузка — «Пункт разгрузки», не «Прописка»."""
    roles = detect_sheet_roles(header_form_sheet())
    assert roles[ROLE_LOADING] == 5
    assert roles[ROLE_UNLOADING] == 7
    assert roles[ROLE_UNLOADING_NAME] == 8
    assert roles[ROLE_LOADING_CITY] == 4
    assert roles[ROLE_UNLOADING_CITY] == 6
    assert roles[ROLE_LOADING_DATE] == 17
    assert ROLE_DATE not in roles
    assert ROLE_UNLOADING_DATE not in roles
    assert 16 not in roles.values(), "прописка водителя роли не получила"


def test_sheet_without_header_keeps_content_rules():
    """Файлы без шапки разбираются по содержимому, как и раньше."""
    sheet = layout_a()
    assert find_header(sheet) == (-1, {})
    assert detect_sheet_roles(sheet) == detect_roles(profile_columns(sheet))


def test_header_ignores_unlabelled_data_row_as_header():
    """Обычные строки данных шапкой не считаются."""
    sheet = header_form_sheet()
    without_header = Sheet(
        source=sheet.source,
        rows=tuple(row for index, row in enumerate(sheet.rows) if index != 2),
    )
    assert find_header(without_header) == (-1, {})


def test_old_saved_layout_contradicting_header_is_stale():
    """Сохранённая до правил с шапкой раскладка с пропиской в выгрузке."""
    _row, header = find_header(header_form_sheet())
    saved = {ROLE_VIN: 1, ROLE_MODEL: 2, ROLE_TRIM: 3, ROLE_LOADING: 5,
             ROLE_LOADING_NAME: 7, ROLE_DATE: 15, ROLE_UNLOADING: 16}
    assert saved_layout_conflicts_with_header(saved, 2, header)
    assert not saved_layout_conflicts_with_header(
        saved, LAYOUT_VERSION, header
    ), "раскладка новой версии — осознанная правка оператора"


def test_saved_layout_matching_header_is_not_in_conflict():
    _row, header = find_header(header_form_sheet())
    assert not saved_layout_conflicts_with_header(
        dict(header), 0, header
    )
    assert not saved_layout_conflicts_with_header(
        {ROLE_VIN: 1}, 2, {}
    ), "без шапки сравнивать не с чем"


def test_detect_layout_recomputes_old_saved_layout_against_header(tmp_path):
    """Импорт (не только диалог) пересчитывает старую раскладку по шапке."""
    from services.table_import import detect_layout

    sheet = header_form_sheet()
    signature = layout_signature(profile_columns(sheet))
    storage = tmp_path / "layouts.json"
    remember_layout(
        signature, sheet.width,
        {ROLE_VIN: 1, ROLE_LOADING: 5, ROLE_UNLOADING: 16},
        title="Житнево-Новомосковск", path=storage,
    )
    data = json.loads(storage.read_text(encoding="utf-8"))
    for value in data["layouts"].values():
        value["version"] = 2
    storage.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    layout = detect_layout(sheet, storage)

    assert layout["known"] is False
    assert layout["header_row"] == 2
    assert layout["roles"][ROLE_LOADING] == 5
    assert layout["roles"][ROLE_UNLOADING] == 7
    assert ROLE_UNLOADING_NAME in layout["roles"]


def test_detect_layout_respects_new_saved_layout_even_against_header(tmp_path):
    """Свежая правка оператора (версия с шапкой) уважается."""
    from services.table_import import detect_layout

    sheet = header_form_sheet()
    signature = layout_signature(profile_columns(sheet))
    storage = tmp_path / "layouts.json"
    swapped = {ROLE_VIN: 1, ROLE_MODEL: 2, ROLE_TRIM: 3,
               ROLE_LOADING: 7, ROLE_UNLOADING: 5}
    assert remember_layout(signature, sheet.width, swapped, path=storage)

    layout = detect_layout(sheet, storage)

    assert layout["known"] is True
    assert layout["roles"] == swapped
