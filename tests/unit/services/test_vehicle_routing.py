"""Раскладка найденных ТС по блокам: тягач и прицеп не уходят в «перевозимые авто».

Повод — жалоба оператора 09.12.2026 на реальном пакете: акт приёма-передачи к
договору аренды (марка LIANGBO TYS9350TCL, слов «полуприцеп» в тексте нет)
попал в «Перевозимые автомобили». Здесь проверяется детерминированная
раскладка по «Типу ТС» и по марке — модель на это полагаться нельзя.

Данные синтетические (AGENTS.md § 4).
"""
from core.document_import_service import DocumentImportService, route_vehicle_sections


def test_trailer_by_brand_is_moved_out_of_transported_cars():
    """LIANGBO — марка полуприцепов: в «перевозимых авто» ей не место."""
    data = {"vehicles": [{"brand_model": "LIANGBO TYS9350TCL",
                          "plate_number": "05KG579PE", "year": "2024"}]}

    routed = route_vehicle_sections(data)

    assert routed["vehicles"] == []
    assert routed["trailer"][0]["brand_model"] == "LIANGBO TYS9350TCL"


def test_trailer_by_vehicle_type():
    data = {"vehicles": [{"brand_model": "Синтетик", "vehicle_type": "Полуприцеп"}]}

    routed = route_vehicle_sections(data)

    assert routed["trailer"][0]["vehicle_type"] == "Полуприцеп"


def test_tractor_by_vehicle_type():
    data = {"vehicles": [{"brand_model": "Синтетик", "vehicle_type": "Тягач"}]}

    routed = route_vehicle_sections(data)

    assert routed["tractor"][0]["vehicle_type"] == "Тягач"
    assert routed["vehicles"] == []


def test_transported_car_stays_in_vehicles():
    data = {"vehicles": [{"vin": "LA99SRKB1R2TYS397", "brand_model": "JETOUR X70PLUS",
                          "vehicle_type": "Легковой автомобиль"}]}

    routed = route_vehicle_sections(data)

    assert routed["vehicles"]
    assert routed.get("tractor", []) == []
    assert routed.get("trailer", []) == []


def test_cargo_volvo_is_not_treated_as_tractor():
    """VOLVO есть и у легковых: по одной марке тягач не определяем."""
    data = {"vehicles": [{"brand_model": "VOLVO XC90", "year": "2022"}]}

    routed = route_vehicle_sections(data)

    assert routed["vehicles"][0]["brand_model"] == "VOLVO XC90"
    assert "tractor" not in routed or routed["tractor"] == []


def test_existing_tractor_and_trailer_are_kept():
    data = {
        "tractor": [{"brand_model": "МАЗ-535940", "plate_number": "К279УА124"}],
        "trailer": [{"brand_model": "LIANGBO TYS9350TCL"}],
    }

    routed = route_vehicle_sections(data)

    assert routed["tractor"][0]["plate_number"] == "К279УА124"
    assert routed["trailer"][0]["brand_model"] == "LIANGBO TYS9350TCL"


def test_empty_and_raw_text_answers_are_not_changed():
    assert route_vehicle_sections({}) == {}
    raw = {"_raw_text": "Тягач: МАЗ-535940"}
    assert route_vehicle_sections(raw) == raw


def test_evidence_carries_trailer_section_after_routing():
    """Путь проверки получает полуприцеп в разделе trailer, а не vehicles."""
    evidence = DocumentImportService._evidence(
        {"vehicles": [{"brand_model": "LIANGBO TYS9350TCL", "year": "2024"}]},
        "акт.pdf", "GigaChat Vision")

    sections = {item.section for item in evidence}
    assert sections == {"trailer"}
