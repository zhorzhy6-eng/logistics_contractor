#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Раскладка тестов по слоям после Этапа 7 (16.10.2026).

Проверяет не поведение приложения, а СТРУКТУРУ набора тестов: четыре слоя
(`unit`, `integration`, `ui`, `property`), обязательные группы внутри каждого,
отсутствие забытых файлов в корне `tests/`, целостность путей и границ между
слоями.

Зачем отдельный файл: переезд 142 тестов — операция механическая, и её
результат легко проверить глазами «вроде всё на месте». Этот файл проверяет
то же самое машиной и падает, если раскладка поехала.

Запуск:
    pytest tests/test_tests_layout.py -v -o addopts=""
"""

from __future__ import annotations

import ast
import configparser
import re
from pathlib import Path

import pytest

# ── Корень проекта: ищется по маркеру, как и в остальных тестах ──
PROJECT_ROOT = next(
    _path for _path in Path(__file__).resolve().parents
    if (_path / "pytest.ini").is_file()
)
TESTS_ROOT = PROJECT_ROOT / "tests"

#: Слои и обязательные группы внутри них (Этап 7, подэтап 1.A).
REQUIRED_GROUPS = {
    "unit": ("core", "utils", "contracts", "agent", "services",
             "infrastructure", "tools"),
    "integration": ("db", "services", "infrastructure", "tools"),
    "ui": ("main_window", "widgets", "windows", "agent_widget", "tabs"),
    # Слой property (PLAN-A S4.1, 19.12.2026): файлы лежат прямо в корне
    # слоя, обязательных подгрупп нет — все пять модулей S4.1 в одном слое.
    "property": (),
}

#: Сколько файлов легло в каждый слой (карта подэтапа 1.A, docs/STATE.md).
#: unit: 57 → 58 в ЧАСТИ 3 пост-рефакторинга — добавлен
#: `tests/unit/core/test_checksums.py` (общий модуль контрольных сумм);
#: 58 → 59 в фиксе TLS 17.10.2026 — добавлен
#: `tests/unit/core/test_tls_config.py` (регресс на поиск корня по маркеру);
#: 59 → 66 в шаге «юридическая помощь и правка шаблонов» 17.10.2026 —
#: добавлены test_legal_rules.py (core) и шесть файлов в unit/agent:
#: test_legal_check, test_legal_hints, test_legal_advice, test_legal_compare,
#: test_template_analyzer, test_template_editor.
#: ui: 60 → 63 — три диалога шага: legal_check_dialog,
#: template_diff_dialog, template_tools_dialog (все в ui/widgets).
#: 63 → 64 в шаге «вёрстка панели и плавающий кот» 17.10.2026 — добавлен
#: `tests/ui/agent_widget/test_agent_panel_layout.py` (стражи вёрстки
#: шапки панели и прокрутки чата).
#: 66 → 68 и ui 64 → 65 в шаге «обрезка текста и проактивность при запуске»
#: 17.10.2026 — добавлены `tests/unit/agent/test_agent_text_truncation.py`
#: (обрезка по границе слова), `tests/unit/agent/test_agent_hints_startup.py`
#: (тишина при запуске и пустая форма) и
#: `tests/ui/agent_widget/test_agent_hints_startup.py` (панель молчит при
#: старте, но не глушит режим «Обучение»).
#: ui 65 → 66 в шаге «окно ввода ключей API» 18.10.2026 — добавлен
#: `tests/ui/widgets/test_keys_dialog.py` (окно ключей GigaChat и DaData).
#: unit 68 → 69 в шаге «app_paths — корень приложения и ресурсы» 18.10.2026 —
#: добавлен `tests/unit/core/test_app_paths.py` (пути в разработке и в .exe).
#: unit 69 → 70 в шаге «PyInstaller spec + сборка exe» 18.10.2026 — добавлен
#: `tests/unit/core/test_selftest.py` (самопроверка сборки --selftest).
#: unit 70 → 72 в шаге «данные в %APPDATA%» 18.10.2026 — добавлены
#: `tests/unit/core/test_data_paths.py` (пути к данным, миграция старых
#: данных, WAL) и `tests/unit/core/test_main_user_data.py` (подготовка
#: папки данных при старте main.py).
#: unit 72 → 73 в фиксе «ключ GigaChat неверного формата» 02.11.2026 —
#: добавлен `tests/unit/infrastructure/test_gigachat_key_format.py`
#: (одно правило формата ключа на хранилище, консоль и клиент GigaChat).
#: ui 66 → 67 в фиксе «список ТС: VIN + марка одной строкой» 05.11.2026 —
#: добавлен `tests/ui/main_window/test_vehicle_recognition_vin_first.py`
#: (7 машин из текста оператора, склейка перенесённого VIN, отсев мусора).
#: ui 67 → 69 в задаче «быстрые связанные договоры» 05.11.2026 — добавлены
#: `test_contract_pair_dialog.py` (выбор режима и суммы) и
#: `test_contract_pair_creation.py` (два файла, сумма, ветки «Да/Нет/Отмена»).
#: unit 73 → 74 и ui 69 → 70 в фиксе «дата погрузки в зеркале» 05.11.2026 —
#: добавлены `tests/unit/core/test_mirror_loading_date.py` (правило ядра: где
#: в источнике дата погрузки) и
#: `tests/ui/tabs/test_ui_contract_tab_mirror_source.py` (живая вкладка
#: Экспедиторства отдаёт дату договора и дату погрузки раздельно).
#: unit 74 → 75 в фиксе импорта салонов 05.11.2026 — добавлен
#: `tests/unit/utils/test_address_utils.py` (правило split_salon_name:
#: наименование в хвосте адреса, чистый адрес, идемпотентность).
#: integration 25 → 26, ui 70 → 72 в фиксе «база только для чтения»
#: 05.11.2026 — добавлены `tests/integration/db/test_db_write_access.py`
#: (починка атрибута, проба записи, тексты ошибок),
#: `tests/ui/main_window/test_ui_db_readonly_save.py` (диалог сохранения) и
#: `tests/ui/widgets/test_main_db_readonly_notice.py` (окно при старте).
#: ui 72 → 73 в задаче «форма и НДС связанного договора» 07.11.2026 —
#: добавлен `tests/ui/main_window/test_contract_pair_price_terms.py`
#: (значения по умолчанию из Экспедиторства, передача формы и НДС в цель,
#: `apply_price_amount` с тремя полями).
#: unit 75 → 76 и ui 73 → 74 в шаге «зеркало перевозимых автомобилей» 27.11.2026 —
#: добавлены `tests/unit/core/test_mirror_vehicles.py` (поля строки машины,
#: ключ строки VIN, построчные конфликты, ссылки на справочник адресов) и
#: `tests/ui/tabs/test_ui_vehicles_mass_points.py` (колонка «Масса», адрес и
#: id записи справочника в строке машины). Тесты вкладки «Условия договора»
#: (ссылка точки на справочник) и базового окна (раскладка списков строк)
#: дописаны в существующие файлы — число файлов от них не изменилось.
#: unit 76 → 77 в шаге «зеркало из Аренды» 28.11.2026 — добавлен
#: `tests/unit/core/test_mirror_sources.py`: источники зеркала из карт
#: (сборщик разделов, подписи кнопок, `mirror_from_source`, совместимость
#: `mirror_from_expedition`). Кнопки по источникам и их подсказки
#: проверяются в существующем `tests/ui/windows/test_ui_base_window.py`.
#: unit 77 → 78 в шаге «должность подписанта в шаблонах» 29.11.2026 —
#: добавлен `tests/unit/contracts/test_position_cases.py` (шесть падежей
#: должности, ИП без «Генерального», защита от двойного титула). Подпись
#: и п. 1.1 готового бланка проверяются в существующем
#: `tests/unit/contracts/test_perevozka_party_full_rendering.py`.
#: unit 78 → 84 и integration 26 → 27 в шаге «импорт таблиц Excel» 03.12.2026 —
#: добавлены шесть файлов уровня unit (чтение книги, роли колонок по
#: содержимому, поиск точек в справочнике, маршрут, план импорта, сохранённые
#: раскладки) и один интеграционный (`test_table_import_directory.py` —
#: справочник на настоящей SQLite и сквозной разбор файла). Диалог и перенос
#: в форму добавляются в шаге 2.
#: ui 75 → 78 в шаге 2: диалог предпросмотра, перенос в форму (заглушки
#: вкладок) и кнопка «Импорт из Excel» на вкладке «Перевозимые авто».
#: unit 84 → 85 в шаге «занятый файл при генерации» 04.12.2026 — добавлен
#: `tests/unit/contracts/test_output_file.py` (выбор свободного пути:
#: занятый Word файл даёт `_v2`, сообщение без пути с фамилией водителя).
#: Тесты самого генератора (копия `_v2` на занятом файле, отказ от ручной
#: замены) дописаны в существующий `tests/unit/contracts/test_contract_generator.py`.
#: integration 27 → 28 в шаге «ежедневная копия базы» 04.12.2026 — добавлен
#: `tests/integration/db/test_startup_checks.py` (копия не чаще суток,
#: ротация, `integrity_check`, битый файл). Окна старта и вызовы из main.py
#: проверяются в существующем `tests/ui/widgets/test_main_db_readonly_notice.py`.
#: integration 28 → 29 и ui 78 → 79 в шаге «журнал договоров» 04.12.2026 —
#: добавлены `tests/integration/db/test_db_contracts_journal.py` (тип
#: договора в базе, чтение журнала, поиск/фильтр, миграция старой базы) и
#: `tests/ui/windows/test_ui_contracts_journal_dialog.py` (таблица, папка
#: рейса, экспорт в Excel, кнопка главного окна).
#: unit 85 → 87, ui 79 → 81 в остальных улучшениях Волны 2 (04.12.2026):
#: `tests/unit/core/test_mirror_times.py` (время погрузки и дата/время
#: выгрузки в зеркале), `tests/unit/core/test_draft_store.py` (черновик
#: формы), `tests/ui/main_window/test_ui_validation_repeat.py` (повторные
#: замечания не показываются второй раз), `tests/ui/main_window/
#: test_ui_autosave_draft.py` (автосохранение и восстановление формы).
#: Волна 3 (04.12.2026): unit 87 → 89 (`test_version.py` — единый источник
#: версии, `test_gigachat_usage.py` — расход токенов из клиента),
#: integration 29 → 31 (`test_db_api_usage.py` — таблица расхода,
#: `test_db_address_audit.py` — проверка справочника), ui 81 → 82
#: (`test_ui_address_book_audit_dialog.py` — окно проверки справочника).
#: unit 89 → 90 — `test_requirements_lock.py` (lock зависимостей и CI).
#: unit 90 → 94 и ui 82 → 83 в шаге «импорт реквизитов из файла» 05.12.2026 —
#: добавлены `tests/unit/services/test_requisites_extract.py` (разбор и
#: проверки форматов), `test_requisites_text_source.py` (DOCX/XLSX/TXT и
#: скан без текста), `test_requisites_merge.py` (приоритеты источников) и
#: `test_requisites_import_service.py` (файл + DaData одним вызовом);
#: `tests/ui/main_window/test_ui_requisites_import.py` — кнопка «📥 Импорт
#: из файла» и заполнение вкладок.
#: 05.12.2026, шаг «справочник адресов + DaData»: unit 94 → 95
#: (`test_enrich_address.py` — правила обогащения и часовой пояс),
#: integration 31 → 33 (`test_db_address_enrich.py` — колонки обогащения и
#: миграция, `tools/test_enrich_address_book.py` — массовый прогон),
#: ui 83 → 84 (`test_ui_address_book_dadata.py` — блок DaData в карточке).
#: 06.12.2026, шаг «ядро ЭТрН»: unit 95 → 97 — `tests/unit/etrn/
#: test_etrn_format.py` (нормализаторы формата: даты, суммы, ФИО, пояс) и
#: `test_etrn_t1.py` (сборка титула грузоотправителя и валидация по XSD).
#: 06.12.2026, шаг «данные ЭТрН»: unit 97 → 98 (`services/test_etrn_build.py`
#: — переходник «заявка + справочник → словарь Т1» и сквозная проверка по
#: XSD), integration 33 → 34 (`test_db_vehicles.py` — масса и точки машины
#: в базе и миграция vehicles).
#: 06.12.2026, шаг «окно ЭТрН»: unit 98 → 99 (`test_etrn_profile.py` —
#: профиль своей организации), ui 84 → 85 (`test_ui_etrn_dialog.py` — окно
#: данных титула, проверка и запись файла).
#: 06.12.2026, шаг «справочник терминалов»: integration 34 → 35
#: (`test_db_terminals.py` — склад один раз, повторное сохранение, поиск).
#: 07.12.2026, шаг «папка договоров и ЭТрН в корне программы»: ui 88 → 89 —
#: `tests/ui/main_window/test_ui_output_folder_button.py` (кнопка
#: «📂 Папка договоров»: кнопка создаётся и подключена, папка создаётся и
#: открывается, ошибка записи не роняет окно).
#: ⚠️ 07.12.2026, ETRN-34 в карту не попал: `tests/unit/etrn/
#: test_etrn_scenarios.py` (матрица сценариев ЭТрН) добавил unit 103 → 104,
#: но `EXPECTED_FILES` остался 103 — проверки раскладки краснели на HEAD.
#: Заодно исправлено: unit 104.
#: 07.12.2026, ETRN-46 «получатель и дата выгрузки из файла, строгая
#: сверка адреса, автозаведение новых салонов»: integration 40 → 41 —
#: новый `tests/integration/services/test_table_import_salons.py` (новые
#: точки в справочник адресов, сверка по ИНН, без записи при конфликте).
#: Остальные тесты шага дописаны в существующие файлы (unit и ui — без
#: изменения числа файлов).
#: 09.12.2026, CUSTOMER-1 «заказчик — селектор вместо вкладки»: unit 106 → 107
#: (`tests/unit/utils/test_customer_selection.py` — ключ организации, дубли,
#: поиск записи), ui 91 → 92 (`tests/ui/tabs/test_contract_customer.py` —
#: селектор, карточка реквизитов, сохранение без дубля).
#: 08.12.2026, ETRN-50 «подсказка раскладки через GigaChat и лечение старой
#: сохранённой раскладки»: unit 104 → 105 (`test_table_import_layout_ai.py`
#: — спорная раскладка, проверка ответа модели, отказ при плохом ответе);
#: остальные тесты дописаны в существующие файлы.
#: 08.12.2026, «первая волна» вкладки «Договор» (маршрут и плановые даты из
#: точек, одно поле предоплаты, понятные подписи денег): unit 105 → 106
#: (`test_route_text.py` — сборка маршрута из городов точек) и ui 89 → 90
#: (`test_contract_autofill.py` — автозаполнение, номер, Delete, подсказки).
#: 08.12.2026, шаг «журнал: восстановление параметров и чистка»:
#: integration 41 → 42 (`test_db_journal_restore.py` — папка рейса, upsert
#: по номеру и дате, загрузка договора для формы, удаление записей,
#: миграция новых колонок) и ui 89 → 90
#: (`test_ui_journal_restore.py` — «Открыть в форме» заполняет все вкладки,
#: повторное сохранение не даёт дубля, генерация пишет папку рейса).
#: Тесты самого окна журнала дописаны в существующий файл.
#: 09.12.2026, RECOGNITION-DOCS «загруженные документы: карточка и вопрос
#: «вставить в поля?»»: unit 107 → 108 (`test_document_card_text.py` —
#: свободная карточка водителя и техники: метки внутри строки, «Кем выдан»,
#: адрес, срок действия ВУ, категории с подкатегориями, год и номер
#: тягача/полуприцепа). Тесты окна документов дописаны в
#: `tests/ui/windows/test_ui_document_import_dialog.py` — ui остаётся 92.
#: 09.12.2026, RECOGNITION-ROUTING «тягач и прицеп не в перевозимых авто»:
#: unit 108 → 109 (`test_vehicle_routing.py` — раскладка найденных ТС по
#: блокам: прицеп по марке/типу, перевозимый автомобиль остаётся на месте,
#: VOLVO XC90 не считается тягачом).
#: 15.12.2026, PLAN-A 0.1/S0.3: карта приведена к факту — после серии шагов
#: она отстала (было 109/42/92, фактически 124/44/97, из-за чего этот файл
#: краснел четырьмя проверками ещё до шага 0.3). Добавлен страж границ
#: слоёв `tests/unit/core/test_layer_contract.py` — unit 124 → 125.
#: 15.12.2026, PLAN-A S1.2: добавлен `tests/unit/services/test_etrn_generation.py`
#: (сервис генерации титула) — unit 125 → 126.
#: 15.12.2026, PLAN-A S1.3: добавлен `tests/unit/services/test_etrn_incoming.py`
#: (сервис входящей накладной) — unit 126 → 127.
#: 16.12.2026, PLAN-A S1.5: добавлен
#: `tests/ui/test_ui_etrn_dialog_characterization.py` (характеризация окна
#: ЭТрН перед переносом в presenter) — ui 97 → 98; добавлен
#: `tests/unit/ui/test_etrn_presenter.py` (чистая логика презентера) —
#: unit 127 → 128.
#: 17.12.2026, PLAN-A S2.2: добавлен `tests/unit/contracts/test_perevozka_fields.py`
#: (таблицы групп полей перевозки, 7 групп) — unit 128 → 129.
#: 18.12.2026, PLAN-A S3.1: добавлен `tests/unit/etrn/test_etrn_security.py`
#: (защита XML: DTD/сущности, XXE, лимит размера) — unit 129 → 130.
#: 18.12.2026, PLAN-A S3.2: добавлен `tests/unit/utils/test_sql_identifiers.py`
#: (quote_ident: белый список, отказ для неизвестных имён и инъекций) — unit 130 → 131.
#: 18.12.2026, PLAN-A S3.3: добавлен `tests/unit/utils/test_file_encoding.py`
#: (UTF-8/errors, запрет кодировки на бинарных режимах, внешний cp1251) —
#: unit 131 → 132.
#: 19.12.2026, PLAN-A S3.4: добавлен `tests/unit/infrastructure/test_http_client.py`
#: (Session/Retry, единые таймауты, 429/500/таймаут, логгер) — unit 132 → 133.
#: 19.12.2026, PLAN-A S4.1: добавлен слой `property` — 5 файлов (даты,
#: реквизиты, price_block, num_to_words, address_utils; 168 property-кейсов).
#: 19.12.2026, задача «зеркало в Стоимости услуг»: добавлен
#: `tests/ui/tabs/test_ui_contract_linked_zone.py` (зона зеркала: две колонки,
#: несколько карточек, «как слева», проверка суммы) — ui 98 → 99.
#: 20.12.2026, PLAN-A S4.2: добавлен `tests/unit/tools/test_ci_ui_parts.py`
#: (страж CI: все 99 файлов tests/ui в частях workflow, порог 80 %, -Parts);
#: тест поиска S7/Jolion перенесён из unit в integration (isolated_db) —
#: число файлов слоёв не изменилось. Для добивки порога M4 до 80 % добавлены
#: unit-тесты `test_json_text.py`, `test_security.py` (unit 134 → 136),
#: `test_agent_tutorial.py` (136 → 137) и integration
#: `test_db_counterparties.py` (44 → 45), `test_db_legal_metadata.py` (45 → 46).
#: 23.12.2026, PLAN-A S4.3: стражи раскладки заменены контрактными тестами —
#: пять unit-стражей удалены, добавлен `tests/unit/core/test_public_api_contract.py`
#: (unit 137 → 133); два UI-стража удалены, добавлен
#: `tests/ui/test_public_contract.py` (ui 100 → 99).
#: 23.12.2026, PLAN-A S5.1: добавлен `tests/unit/tools/test_mypy_baseline.py`
#: (unit 133 → 134) — сверка счётчиков mypy с mypy-baseline.json.
#: 23.12.2026, PLAN-A S5.2: добавлен
#: `tests/unit/core/test_contract_data_types.py` (unit 134 → 135) —
#: TypedDict-типы данных договора и живая проверка mypy на опечатку ключа.
EXPECTED_FILES = {"unit": 135, "integration": 47, "ui": 99, "property": 5}

#: Файлы, которым положено остаться в корне tests/.
ROOT_KEEP = {"conftest.py", "test_tests_layout.py"}

#: Старый способ считать корень проекта — после переезда он врёт.
STALE_ROOT_IDIOMS = (
    re.compile(r"Path\(__file__\)\.resolve\(\)\.parent\.parent"),
    re.compile(r"Path\(__file__\)\.resolve\(\)\.parents\[1\]"),
)


# ─────────────────────────────────────────────────────────────
# Помощники
# ─────────────────────────────────────────────────────────────
def layer_dir(layer: str) -> Path:
    return TESTS_ROOT / layer


def tests_in(directory: Path, recursive: bool = False) -> list[Path]:
    """Тестовые файлы в папке: `test_*.py`, при желании — со всеми подпапками."""
    source = directory.rglob if recursive else directory.glob
    return sorted(p for p in source("test_*.py") if p.is_file())


def all_test_files() -> list[Path]:
    """
    Все test_*.py во всём дереве tests/, кроме папок вне сбора pytest.

    Список пропускаемых папок берётся из `pytest.ini::norecursedirs`, а не
    переписывается здесь: иначе он разъедется с настоящим сбором. Причина
    проверки — 02.11.2026: в `tests/_tmp` остался venv (`video_tools`), в его
    site-packages лежат файлы `test_*.py`. pytest их не собирал никогда, а
    счётчик карты слоёв видел — и три проверки раскладки краснели на ровном
    месте, выдавая чужой venv за «тест вне слоя».
    """
    ignored = set(_not_collected_directories())
    found = []
    for path in TESTS_ROOT.rglob("test_*.py"):
        if not path.is_file():
            continue
        if ignored & set(path.relative_to(TESTS_ROOT).parts):
            continue
        found.append(path)
    return sorted(found)


def _not_collected_directories() -> tuple[str, ...]:
    """Папки, которые pytest не собирает (`norecursedirs` из pytest.ini)."""
    return tuple(_pytest_ini().get("pytest", "norecursedirs").split())


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _pytest_ini() -> configparser.ConfigParser:
    # interpolation=None: в значениях pytest.ini встречается символ «%»
    # (он же разделитель подстановок configparser), и разбор падал бы.
    #
    # Функция объявлена здесь, а не в разделе 8: `all_test_files()` вызывается
    # на импорте модуля (parametrize для сборки компиляции ниже), и имя,
    # объявленное позже, к этому моменту ещё не существует.
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(PROJECT_ROOT / "pytest.ini", encoding="utf-8")
    return parser


# ─────────────────────────────────────────────────────────────
# 1. Слои существуют
# ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("layer", sorted(REQUIRED_GROUPS))
def test_layer_directory_exists(layer):
    """Папка слоя есть и это папка."""
    assert layer_dir(layer).is_dir(), f"нет папки tests/{layer}/"


@pytest.mark.parametrize(
    "layer,group",
    [(layer, group) for layer in sorted(REQUIRED_GROUPS)
     for group in REQUIRED_GROUPS[layer]],
)
def test_required_group_exists(layer, group):
    """Обязательная группа внутри слоя есть."""
    assert (layer_dir(layer) / group).is_dir(), f"нет папки tests/{layer}/{group}/"


@pytest.mark.parametrize("layer", sorted(REQUIRED_GROUPS))
def test_layer_has_tests(layer):
    """В слое есть хотя бы один тестовый файл."""
    found = all_test_files()
    inside = [p for p in found if layer_dir(layer) in p.parents]
    assert inside, f"в tests/{layer}/ нет ни одного test_*.py"


@pytest.mark.parametrize(
    "layer,group",
    [(layer, group) for layer in sorted(REQUIRED_GROUPS)
     for group in REQUIRED_GROUPS[layer]],
)
def test_group_has_tests(layer, group):
    """В каждой группе есть хотя бы один тестовый файл."""
    found = tests_in(layer_dir(layer) / group)
    assert found, f"в tests/{layer}/{group}/ нет ни одного test_*.py"


# ─────────────────────────────────────────────────────────────
# 2. В корне tests/ ничего не забыто
# ─────────────────────────────────────────────────────────────
def test_no_test_files_left_in_root():
    """В корне tests/ остались только conftest.py и этот файл."""
    leftovers = sorted(p.name for p in tests_in(TESTS_ROOT)
                       if p.name not in ROOT_KEEP)
    assert leftovers == [], f"в корне tests/ остались тесты: {leftovers}"


def test_root_has_conftest():
    """Корневой conftest.py на месте — на нём держатся общие фикстуры."""
    assert (TESTS_ROOT / "conftest.py").is_file()


def test_every_test_file_lives_in_a_layer():
    """Каждый тест лежит в одном из четырёх слоёв, а не в корне или в data/."""
    layers = set(REQUIRED_GROUPS)
    outside = []
    for path in all_test_files():
        relative = path.relative_to(TESTS_ROOT)
        if relative.name in ROOT_KEEP:
            continue
        if relative.parts[0] not in layers:
            outside.append(relative.as_posix())
    assert outside == [], f"тесты вне слоёв: {outside}"


# ─────────────────────────────────────────────────────────────
# 3. Состав слоёв совпадает с картой
# ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("layer", sorted(EXPECTED_FILES))
def test_layer_file_count_matches_map(layer):
    """В слое ровно столько файлов, сколько записано в карте Этапа 7."""
    found = [p for p in all_test_files() if layer_dir(layer) in p.parents]
    assert len(found) == EXPECTED_FILES[layer], (
        f"tests/{layer}/: {len(found)} файлов, в карте {EXPECTED_FILES[layer]}"
    )


def test_total_file_count():
    """
    Всего тестовых файлов — сумма карты слоёв (без test_tests_layout.py).

    Итог считается из `EXPECTED_FILES`, а не пишется третьим числом: иначе
    добавление файла требовало бы синхронной правки в трёх местах, и карта
    расходилась бы с набором (так и вышло при добавлении теста в шаге
    «занятый файл» 04.12.2026: слой обновили, итог — забыли).
    """
    expected = sum(EXPECTED_FILES.values())
    found = [p for p in all_test_files() if p.name != "test_tests_layout.py"]
    assert len(found) == expected, (
        f"тестовых файлов {len(found)}, ожидается {expected} "
        f"(сумма карты слоёв {EXPECTED_FILES})"
    )


def test_no_test_module_name_collision():
    """
    Имена тестовых модулей уникальны по всему дереву.

    Папки тестов — не пакеты (`__init__.py` нет), поэтому pytest грузит
    модуль по имени файла: два `test_db_facade.py` в разных слоях дали бы
    «import file mismatch» вместо честного прогона.
    """
    by_name: dict[str, list[str]] = {}
    for path in all_test_files():
        by_name.setdefault(path.name, []).append(
            path.relative_to(TESTS_ROOT).as_posix()
        )
    duplicates = {name: paths for name, paths in by_name.items() if len(paths) > 1}
    assert duplicates == {}, f"дубли имён тестовых модулей: {duplicates}"


def test_test_directories_are_not_packages():
    """
    В папках тестов нет `__init__.py`.

    Если папка станет пакетом, pytest начнёт искать тесты по имени пакета,
    а не по пути, — и весь смысл раскладки по слоям пропадёт.
    """
    packages = sorted(
        p.relative_to(TESTS_ROOT).as_posix()
        for p in TESTS_ROOT.rglob("__init__.py")
        if "_tmp" not in p.parts and "data" not in p.parts
    )
    assert packages == [], f"папки тестов стали пакетами: {packages}"


# ─────────────────────────────────────────────────────────────
# 4. Пути: старый способ счёта корня проекта больше не используется
# ─────────────────────────────────────────────────────────────
def test_no_stale_project_root_idiom():
    """
    Ни один тест не считает корень проекта через `parent.parent`/`parents[1]`.

    После переезда такой счёт даёт `tests/` вместо корня проекта — тихо
    ломаются пути к `templates/`, `main.py` и `tests/data/` (проверено:
    именно так упал `test_recognition_bank_name.py` при переезде).
    Сам этот файл исключён: в нём эти образцы лежат как тексты шаблонов.
    """
    offenders = []
    for path in all_test_files():
        if path.name == Path(__file__).name:
            continue
        source = read(path)
        for pattern in STALE_ROOT_IDIOMS:
            if pattern.search(source):
                offenders.append(path.relative_to(TESTS_ROOT).as_posix())
                break
    assert offenders == [], f"старый счёт корня проекта: {offenders}"


def test_root_of_tests_holds_only_service_files():
    """
    В корне tests/ — только conftest.py и сам этот файл.

    Проверка страхует счётчики слоёв: если в корне появится ещё один тест,
    `test_total_file_count` и карта разъедутся.
    """
    names = sorted(p.name for p in tests_in(TESTS_ROOT))
    assert names == ["test_tests_layout.py"], names
    assert (TESTS_ROOT / "conftest.py").is_file()


# ─────────────────────────────────────────────────────────────
# 5. Фикстуры данных указывают на существующие папки
# ─────────────────────────────────────────────────────────────
def test_golden_dir_fixture(golden_dir):
    """Фикстура golden_dir ведёт к tests/data/golden с эталонами."""
    assert golden_dir.is_dir()
    assert (golden_dir / "ooo.json").is_file()


def test_tests_data_dir_fixture(tests_data_dir):
    """Фикстура tests_data_dir ведёт к tests/data."""
    assert tests_data_dir.is_dir()
    assert (tests_data_dir / "golden").is_dir()
    assert (tests_data_dir / "synthetic_docs").is_dir()


def test_synthetic_docs_dir_fixture(synthetic_docs_dir):
    """Фикстура synthetic_docs_dir ведёт к tests/data/synthetic_docs."""
    assert synthetic_docs_dir.is_dir()
    assert (synthetic_docs_dir / "seeds.json").is_file()


def test_project_root_fixture(project_root):
    """Фикстура project_root — это корень проекта, а не папка тестов."""
    assert (project_root / "pytest.ini").is_file()
    assert (project_root / "main.py").is_file()
    assert (project_root / "tests").is_dir()


# ─────────────────────────────────────────────────────────────
# 6. Границы слоёв: unit без Qt и без БД
# ─────────────────────────────────────────────────────────────
def _imported_modules(path: Path) -> set[str]:
    """Имена модулей, импортируемых файлом (верхний уровень инструкции)."""
    tree = ast.parse(read(path))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module and node.level == 0:
                found.add(node.module)
    return found


@pytest.mark.parametrize("path", tests_in(layer_dir("unit"), recursive=True),
                         ids=lambda p: p.name)
def test_unit_layer_has_no_direct_qt_import(path):
    """Ни один unit-тест не импортирует PyQt5 напрямую."""
    qt = {name for name in _imported_modules(path) if name.startswith("PyQt5")}
    assert qt == set(), f"{path.name} тянет Qt: {sorted(qt)}"


@pytest.mark.parametrize("path", tests_in(layer_dir("unit"), recursive=True),
                         ids=lambda p: p.name)
def test_unit_layer_does_not_use_isolated_db(path):
    """Ни один unit-тест не просит фикстуру isolated_db."""
    tree = ast.parse(read(path))
    users = [
        node.name for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
        and any(arg.arg == "isolated_db" for arg in node.args.args)
    ]
    assert users == [], f"{path.name} использует isolated_db: {users}"


def test_ui_conftest_sets_offscreen_first():
    """
    `tests/ui/conftest.py` ставит QT_QPA_PLATFORM ДО импорта PyQt5.

    Иначе Qt поднимает настоящее окно, и слой не запускается на сервере.
    """
    source = read(layer_dir("ui") / "conftest.py")
    offset_platform = source.index('os.environ.setdefault("QT_QPA_PLATFORM"')
    offset_pyqt = source.index("from PyQt5")
    assert offset_platform < offset_pyqt


def test_ui_conftest_provides_qt_app():
    """В `tests/ui/conftest.py` объявлена фикстура qt_app."""
    source = read(layer_dir("ui") / "conftest.py")
    assert "def qt_app(" in source


def test_integration_conftest_does_not_duplicate_isolated_db():
    """
    `isolated_db` объявлена ОДИН раз — в корневом conftest.py.

    Её используют и интеграционные тесты, и 27 файлов слоя ui/ (диалоги и
    вкладки работают с временной базой), поэтому фикстура живёт на уровне
    tests/. Вторая копия в integration/conftest.py разошлась бы с первой.
    """
    source = read(layer_dir("integration") / "conftest.py")
    assert "def isolated_db(" not in source
    assert "def isolated_db(" in read(TESTS_ROOT / "conftest.py")


# ─────────────────────────────────────────────────────────────
# 7. Импорты между тестами и синтаксис
# ─────────────────────────────────────────────────────────────
def test_no_broken_test_to_test_imports():
    """
    Импорты вида `from tests.<...>` указывают на существующие файлы.

    Сейчас таких импортов нет вовсе (проверено на подэтапе 1.I), но проверка
    остаётся сторожем: если тест начнёт импортировать соседний тест, путь
    обязан быть верным после переезда.
    """
    broken: list[str] = []
    for path in all_test_files():
        for module in _imported_modules(path):
            if module != "tests" and not module.startswith("tests."):
                continue
            relative = module.split(".")[1:]
            candidate = TESTS_ROOT.joinpath(*relative)
            if not (candidate.with_suffix(".py").is_file() or candidate.is_dir()):
                broken.append(f"{path.name}: {module}")
    assert broken == [], f"битые импорты между тестами: {broken}"


@pytest.mark.parametrize("path", all_test_files(), ids=lambda p: p.name)
def test_every_test_file_compiles(path):
    """Каждый тестовый файл разбирается как корректный Python."""
    ast.parse(read(path))


# ─────────────────────────────────────────────────────────────
# 8. pytest.ini: пути и маркеры слоёв
# ─────────────────────────────────────────────────────────────
def test_pytest_ini_testpaths():
    """`testpaths` указывает на tests."""
    assert _pytest_ini().get("pytest", "testpaths").strip() == "tests"


@pytest.mark.parametrize("marker", ["slow", "needs_private", "needs_db", "needs_qt"])
def test_pytest_ini_declares_marker(marker):
    """Маркеры слоёв объявлены — иначе pytest ругается PytestUnknownMark."""
    markers = _pytest_ini().get("pytest", "markers")
    assert re.search(rf"^\s*{marker}:", markers, re.M), f"нет маркера {marker}"


def test_pytest_ini_ignores_working_dirs():
    """Рабочая папка тестов и эталоны не собираются как тесты."""
    ignored = _pytest_ini().get("pytest", "norecursedirs").split()
    assert "_tmp" in ignored
    assert "data" in ignored
