"""Свободная карточка водителя и техники: метки внутри строки.

Задание оператора 09.12.2026: текст такого вида (синтетический образец той
же структуры, реальных ПДн нет — AGENTS.md § 4):

    Водитель: …, д.р. …, место рождения: …
    Паспорт РФ: 00 00 000000, выдан …, код подразделения: 000-000 Кем выдан: …
    Адрес регистрации: …
    Водительское удостоверение: 00 00 000000, выдано …, срок действия до …,
      категории: C, C1, CE, C1E, M
    Тягач: Марка/модель: … Год выпуска ТС: … Госномер: … Цвет: …
    Форма собственности: Аренда
    Полуприцеп: Марка/модель: … Год выпуска ТС: … Госномер: … Цвет: …
    Форма собственности: лизинг

Проверяется ровно тот разбор, который раньше терял «Кем выдан», адрес
регистрации, срок действия ВУ, год и цвет техники, а марку склеивал с
подписью «/модель:».
"""
from core.document_import_service import extract_local_fields

CARD_TEXT = """Водитель: Тестов Тест Тестович, д.р. 01.02.1990, место рождения: с. Примерное, Примерного р-на, Примерного края.

Паспорт РФ: 00 00 000000, выдан 01.01.2001, код подразделения: 000-000 Кем выдан: Отделением УФМС России по Примерному краю в гор. Примерном. Адрес регистрации: Примерный край, Примерный район, п. Примерное, ул. Примерная, дом № 1.

Водительское удостоверение: 00 00 000000, выдано 01.01.2020, срок действия до 01.01.2030, категории: C, C1, CE, C1E, M.

Тягач: Марка/модель: ТЕСТ-123 Год выпуска ТС: 2012 Госномер: А001АА01 Цвет: оранжевый
Форма собственности: Аренда

Полуприцеп: Марка/модель: TESTB TYS9350TCL Год выпуска ТС: 2024 Госномер: 05ZZ000XX Тип ТС: Полуприцеп, автовоз Цвет: СИНИЙ Категория ТС: CE VIN: LA99SRKB1R2TYS397 Шасси №: LA99SRKB1R2TYS397
Форма собственности: лизинг."""


def parse(text=CARD_TEXT):
    return extract_local_fields(text)


def test_driver_card_parses_all_identity_fields():
    driver = parse()["driver"][0]

    assert driver["full_name"] == "Тестов Тест Тестович"
    assert driver["birth_date"] == "01.02.1990"
    assert driver["birth_place"].startswith("с. Примерное")
    assert driver["passport_series"] == "00 00"
    assert driver["passport_number"] == "000000"
    assert driver["passport_issue_date"] == "01.01.2001"
    assert driver["passport_code"] == "000-000"


def test_passport_issuer_and_registration_address_are_read_mid_line():
    """«Кем выдан» и адрес стоят в СЕРЕДИНЕ строки паспорта — раньше терялись."""
    driver = parse()["driver"][0]

    assert driver["passport_issuer"].startswith("Отделением УФМС России")
    assert "Адрес регистрации" not in driver["passport_issuer"]
    assert driver["registration_address"].startswith("Примерный край, Примерный район")


def test_license_expiry_and_categories_with_subcategories():
    driver = parse()["driver"][0]

    assert driver["license_series"] == "00 00"
    assert driver["license_number"] == "000000"
    assert driver["license_issue_date"] == "01.01.2020"
    assert driver["license_expiry_date"] == "01.01.2030"
    # C1 и C1E — категории с подкатегорией: цифра в токене не разрывает список.
    assert driver["license_categories"] == "C, C1, CE, C1E, M"


def test_tractor_block_has_brand_plate_year_and_colour():
    tractor = parse()["tractor"][0]

    assert tractor["brand_model"] == "ТЕСТ-123"
    assert tractor["plate_number"] == "А001АА01"
    assert tractor["year"] == "2012"
    assert tractor["color"] == "оранжевый"


def test_trailer_plate_is_taken_by_label_not_by_brand_token():
    """Раньше номером становился токен марки «TYS9350TCL»."""
    trailer = parse()["trailer"][0]

    assert trailer["brand_model"] == "TESTB TYS9350TCL"
    assert trailer["plate_number"] == "05ZZ000XX"
    assert trailer["year"] == "2024"
    assert trailer["color"] == "СИНИЙ"


def test_ownership_is_read_but_kept_out_of_form_fields():
    """«Форма собственности» показывается оператору, но поля в форме нет."""
    data = parse()

    assert data["tractor"][0]["_ownership"] == "Аренда"
    assert data["trailer"][0]["_ownership"] == "лизинг"


def test_tractor_and_trailer_are_not_mixed():
    data = parse()

    assert data["tractor"][0]["plate_number"] != data["trailer"][0]["plate_number"]
    assert "TYS9350TCL" not in data["tractor"][0]["brand_model"]


def test_brand_without_label_is_still_read():
    """Запись без подписи «Марка/модель» (через запятую) не должна сломаться."""
    data = extract_local_fields("Тягач: VOLVO FH, госномер М456ОР50, цвет красный")

    tractor = data["tractor"][0]
    assert tractor["brand_model"] == "VOLVO FH"
    assert tractor["plate_number"] == "М456ОР50"
    assert tractor["color"] == "красный"
    assert "year" not in tractor
