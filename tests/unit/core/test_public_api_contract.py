#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PLAN-A S4.3. Публичный контракт импортов после переносов модулей.

Заменяет пять стражей раскладки (core, services, infrastructure,
contracts/base, agent). Проверяется не «где лежит файл», а то, на что
опираются публичный код, тесты и приватная часть:

* старый путь импорта работает и ведёт к ТОМУ ЖЕ объекту модуля;
* публичные имена доступны из обоих путей и это те же объекты;
* `__all__` пакетов не обещает несуществующих имён;
* имена логгеров попадают в деревья APP_LOGGERS, записи доходят до `core`;
* обратный порядок импорта в чистом процессе не даёт ImportError;
* `core.contracts` остаётся namespace-пакетом (иначе отвалится приватная часть);
* точки подмены (`import_service.read_document`, `store.audit`) patchable;
* `BaseContractGenerator` сохраняет API, которым пользуются подклассы.
"""

from __future__ import annotations

import importlib
import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = next(
    _path for _path in Path(__file__).resolve().parents
    if (_path / "pytest.ini").is_file()
)
CONTRACTS_DIR = PROJECT_ROOT / "core" / "contracts"

# ─────────────────────────────────────────────────────────
# 1. Карта совместимости: старый путь → новый путь
# ─────────────────────────────────────────────────────────
MODULE_ALIASES = [
    # Этап 1 — ядро
    ("core.dates", "core.utils.dates"),
    ("core.fuzzy", "core.utils.fuzzy"),
    ("core.text_normalize", "core.utils.text_normalize"),
    ("core.address_utils", "core.utils.address_utils"),
    ("core.contract_data", "core.data.contract_data"),
    ("core.vat", "core.data.vat"),
    ("core.validator", "core.validation.validator"),
    # Этап 2 — слой распознавания
    ("core.document_reader", "services.recognition.reader"),
    ("core.document_ocr", "services.recognition.ocr"),
    ("core.document_fields", "services.recognition.fields"),
    ("core.recognizer", "services.recognition.recognizer"),
    ("core.document_import_service", "services.recognition.import_service"),
    # Этап 3 — инфраструктура
    ("core.json_text", "core.utils.json_text"),
    ("core.secrets_store", "infrastructure.secrets.store"),
    ("core.tls_config", "infrastructure.api.tls"),
    ("core.gigachat_client", "infrastructure.api.gigachat"),
    ("core.dadata_client", "infrastructure.api.dadata"),
    # Этап 4 — базовый генератор
    ("core.contracts.base_generator", "core.contracts.base"),
]

AGENT_ALIASES = [
    ("core.agent.agent", "services.agent.core.agent"),
    ("core.agent.llm", "services.agent.core.llm"),
    ("core.agent.memory", "services.agent.core.memory"),
    ("core.agent.long_memory", "services.agent.core.long_memory"),
    ("core.agent.prompt", "services.agent.core.prompt"),
    ("core.agent.personas", "services.agent.persona.personas"),
    ("core.agent.emotional", "services.agent.persona.emotional"),
    ("core.agent.tools", "services.agent.tools.registry"),
    ("core.agent.analytics_tools", "services.agent.tools.analytics"),
    ("core.agent.dadata_tools", "services.agent.tools.dadata"),
    ("core.agent.legal_tools", "services.agent.tools.legal"),
    ("core.agent.rag", "services.agent.tools.rag"),
    ("core.agent.context_tools", "services.agent.tools.context"),
    ("core.agent.proactivity", "services.agent.tools.proactivity"),
    ("core.agent.proactivity_tools", "services.agent.tools.proactivity_tools"),
    ("core.agent.fill_parser", "services.agent.tools.fill_parser"),
    ("core.agent.tutorial", "services.agent.tools.tutorial"),
    ("core.agent.tutorial_hints", "services.agent.tools.tutorial_hints"),
    # Исторический адрес диагностики ведёт в core.diagnostics (так его понимал старый код)
    ("core.agent.diagnostics", "core.diagnostics"),
]

ALL_ALIASES = MODULE_ALIASES + AGENT_ALIASES
_OLD_PATH_BY_NEW = {new: old for old, new in MODULE_ALIASES}

# ─────────────────────────────────────────────────────────
# 2. Публичные имена: где они обязаны быть и какими объектами
# ─────────────────────────────────────────────────────────
RECOGNITION_PUBLIC_API = {
    "services.recognition.reader": (
        "read_document", "DocumentPage", "text_layer_is_suspicious",
    ),
    "services.recognition.ocr": ("recognize_image",),
    "services.recognition.fields": ("extract_document_fields",),
    "services.recognition.recognizer": (
        "DataMapper", "filled_only", "filled_only_list", "has_content",
    ),
    "services.recognition.import_service": (
        "DocumentImportService", "extract_local_fields", "compare_fields",
        "SCHEMA", "LABELS", "Evidence", "FieldResult", "valid_value",
        "LOCAL_OCR_FALLBACK_METHOD", "LOCAL_OCR_LIMIT_NOTE",
    ),
}

INFRASTRUCTURE_PUBLIC_API = {
    "infrastructure.api.gigachat": ("GigaChatClient", "normalized_source_text"),
    "infrastructure.api.dadata": (
        "DadataClient", "bank_status_warning", "normalize_position",
    ),
    "infrastructure.api.tls": (
        "describe_tls", "resolve_ca_bundle", "ssl_error_hint",
        "default_ca_bundle",
    ),
    "infrastructure.secrets.store": (
        "get_gigachat_key", "set_gigachat_key",
        "MISSING_KEY_MESSAGE", "MISSING_DADATA_KEY_MESSAGE",
    ),
    "core.utils.json_text": ("shorten_json_text",),
}

BASE_PUBLIC_API = (
    "BaseContractGenerator", "PostprocessStep",
    "ConvertNewlinesStep", "NormalizeSpacesStep",
)

AGENT_PUBLIC_API = (
    "Agent", "AgentContext", "AgentMemory", "AgentReply", "DEFAULT_PERSONA",
    "Message", "PERSONAS", "Persona", "Tool", "ToolCall", "ToolRegistry",
    "build_registry", "build_system_prompt", "persona",
)

#: Имена, которые `from core import <имя>` обязан отдавать и сегодня.
CORE_REEXPORTED = (
    "parse_date", "to_iso", "DATE_FORMATS", "stem", "search_levels",
    "normalize_position", "extract_city", "ContractData", "compute_vat",
    "VAT_FREE", "Validator", "ValidationReport",
    "GigaChatClient", "DadataClient", "MISSING_KEY_MESSAGE",
    "get_gigachat_key", "set_gigachat_key", "has_gigachat_key",
    "delete_gigachat_key", "describe_tls", "resolve_ca_bundle",
    "ssl_error_hint", "shorten_json_text",
)

# ─────────────────────────────────────────────────────────
# 3. API BaseContractGenerator: публичные методы и хуки подклассов
# ─────────────────────────────────────────────────────────
BASE_PUBLIC_METHODS = (
    "build_replacements", "default_output_dir", "generate", "generate_docx",
    "generate_pdf", "get_filename", "get_template_path", "normalize_spaces",
    "postprocess_steps", "preprocess", "validate",
)

#: Защищённые методы, которые зовут подклассы (PerevozkaGenerator и
#: клиентские генераторы приватной части). Это тоже контракт: без них
#: подклассы падают с AttributeError.
BASE_SUBCLASS_HOOKS = (
    "_find_marker_paragraph", "_outline_paragraph", "_make_point_heading",
    "_make_spacer", "_fill_table_cell", "_sample_cell", "_set_grid_widths",
    "_delete_row", "_normalized_point_address", "_split_payment",
    "_days_to_words_genitive", "_format_date_full", "_format_date_dot",
    "_day_of_month", "_month_name", "_short_fio", "_single_line",
    "_flatten_replacements", "_carrier_type_of",
)

BASE_CONTRACT_CONSTANTS = (
    "CONTRACT_TYPE", "TEMPLATE_NAMES", "FILE_PREFIX", "VALIDATOR_CLASS",
    "DEFAULT_OUTPUT_DIRNAME", "MULTILINE_PLACEHOLDERS",
)

# ─────────────────────────────────────────────────────────
# 4. Логгеры: имена — внешний контракт (APP_LOGGERS, caplog, приватные тесты)
# ─────────────────────────────────────────────────────────
LOGGER_NAMES = {
    "services.recognition.import_service": "core.document_import_service",
    "services.recognition.recognizer": "core.recognizer",
    "infrastructure.api.gigachat": "core.gigachat_client",
    "infrastructure.api.dadata": "core.dadata_client",
    "infrastructure.api.tls": "core.tls_config",
    "infrastructure.secrets.store": "core.secrets_store",
    "core.utils.json_text": "core.utils.json_text",
    "services.agent.core.agent": "core.agent.agent",
    "services.agent.core.llm": "core.agent.llm",
    "services.agent.core.memory": "core.agent.memory",
    "services.agent.core.long_memory": "core.agent.long_memory",
    "services.agent.core.prompt": "core.agent.prompt",
    "services.agent.tools.registry": "core.agent.tools",
    "services.agent.tools.analytics": "core.agent.analytics_tools",
    "services.agent.tools.dadata": "core.agent.dadata_tools",
    "services.agent.tools.legal": "core.agent.legal_tools",
    "services.agent.tools.rag": "core.agent.rag",
    "services.agent.tools.context": "core.agent.context_tools",
    "services.agent.tools.proactivity": "core.agent.proactivity",
    "services.agent.tools.proactivity_tools": "core.agent.proactivity_tools",
    "services.agent.tools.fill_parser": "core.agent.fill_parser",
    "services.agent.tools.tutorial": "core.agent.tutorial",
    "services.agent.tools.tutorial_hints": "core.agent.tutorial_hints",
    "services.agent.persona.emotional": "core.agent.emotional",
}

STAGE_PROBES = (
    "tools/check_stage2_aliases.py",
    "tools/check_stage3_aliases.py",
    "tools/check_stage4_aliases.py",
    "tools/check_stage5_aliases.py",
)


def _run_fresh_process(code: str, timeout: int = 180):
    """Запускает код в чистом процессе из корня проекта."""
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=timeout,
    )


# ─────────────────────────────────────────────────────────
# 5. Старые пути импорта ведут к тем же модулям
# ─────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "old_path,new_path", ALL_ALIASES, ids=[old for old, _ in ALL_ALIASES],
)
def test_legacy_import_path_is_same_module(old_path, new_path):
    """Старый импорт и новый — один объект модуля, а не копия."""
    old_module = importlib.import_module(old_path)
    assert old_module is importlib.import_module(new_path)
    assert sys.modules[old_path] is old_module


def test_legacy_import_statements_work_in_fresh_process():
    """
    `import <старый путь>` инструкцией — для всех алиасов в одном процессе.

    Инструкция `import a.b.c` читает последнее имя как АТРИБУТ родителя:
    одного sys.modules мало (на этом спотыкались Этапы 3–5).
    """
    code = "\n".join(f"import {old}" for old, _ in ALL_ALIASES)
    code += (
        "\nimport sys, importlib\n"
        f"pairs = {ALL_ALIASES!r}\n"
        "bad = [(o, n) for o, n in pairs "
        "if sys.modules.get(o) is not importlib.import_module(n)]\n"
        "print('BAD', bad)\n"
    )
    result = _run_fresh_process(code)
    assert result.returncode == 0, f"импорт упал:\n{result.stdout}\n{result.stderr}"
    assert "BAD []" in result.stdout, result.stdout


@pytest.mark.parametrize(
    "probe", STAGE_PROBES, ids=[Path(p).stem for p in STAGE_PROBES],
)
@pytest.mark.parametrize("mode", ["old", "new"])
def test_alias_import_order_probe_is_green(probe, mode):
    """
    Оба порядка импорта (старый первым и новый первым) — без ImportError.

    Обратный порядок в общем прогоне не виден: `core` уже поднят conftest.
    Именно на нём падали первые заходы Этапов 2–5.
    """
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    result = subprocess.run(
        [sys.executable, str(PROJECT_ROOT / probe), mode],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=180,
    )
    assert result.returncode == 0, (
        f"проба {probe} ({mode}) упала:\n{result.stdout}\n{result.stderr}"
    )


@pytest.mark.parametrize(
    "first_import",
    [
        "import infrastructure.secrets.store",
        "import infrastructure.api.dadata",
        "import infrastructure.api.tls",
        "import infrastructure.api.gigachat",
        "import core.utils.json_text",
    ],
)
def test_aliases_survive_any_first_import(first_import):
    """С какого бы модуля ни начался процесс, все старые имена регистрируются."""
    code = (
        f"{first_import}\n"
        "import sys\n"
        "import core\n"
        f"pairs = {ALL_ALIASES!r}\n"
        "missing = [o for o, _ in pairs if o not in sys.modules]\n"
        "print('MISSING', missing)\n"
    )
    result = _run_fresh_process(code)
    assert result.returncode == 0, f"импорт упал:\n{result.stdout}\n{result.stderr}"
    assert "MISSING []" in result.stdout, result.stdout


# ─────────────────────────────────────────────────────────
# 6. Публичные имена: оба пути отдают одни и те же объекты
# ─────────────────────────────────────────────────────────
_PUBLIC_PAIRS = [
    (new_module, name)
    for table in (RECOGNITION_PUBLIC_API, INFRASTRUCTURE_PUBLIC_API)
    for new_module, names in table.items()
    for name in names
]


@pytest.mark.parametrize(
    "new_module,name",
    _PUBLIC_PAIRS,
    ids=[f"{new_module.rsplit('.', 1)[-1]}:{name}" for new_module, name in _PUBLIC_PAIRS],
)
def test_public_names_available_from_both_paths(new_module, name):
    """Имя есть и по новому, и по старому пути — это тот же объект."""
    new = importlib.import_module(new_module)
    old = importlib.import_module(_OLD_PATH_BY_NEW[new_module])
    assert hasattr(new, name), f"{new_module} потерял {name}"
    assert getattr(old, name) is getattr(new, name), (
        f"{name}: старый и новый путь отдают разные объекты"
    )


@pytest.mark.parametrize("name", BASE_PUBLIC_API)
def test_base_public_api_available_from_both_paths(name):
    """Публичный API базового генератора — один и тот же для обоих путей."""
    new = importlib.import_module("core.contracts.base")
    old = importlib.import_module("core.contracts.base_generator")
    assert name in new.__all__
    assert getattr(old, name) is getattr(new, name)


@pytest.mark.parametrize("name", AGENT_PUBLIC_API)
def test_agent_public_api_available_from_both_paths(name):
    """Публичный API агента доступен из core.agent и services.agent."""
    new = importlib.import_module("services.agent")
    old = importlib.import_module("core.agent")
    assert name in new.__all__
    assert getattr(old, name) is getattr(new, name)


@pytest.mark.parametrize("name", CORE_REEXPORTED)
def test_core_reexports_public_names(name):
    """`from core import <имя>` работает и имя обещано в `core.__all__`."""
    import core

    assert name in core.__all__, f"{name} нет в core.__all__"
    assert hasattr(core, name), f"core.{name} пропало из реэкспорта"


def test_core_reexported_infrastructure_names_are_same_objects():
    """Ленивый реэкспорт `core` отдаёт те же объекты, что и модули-источники."""
    import core
    from core.utils import json_text
    from infrastructure.api import dadata, gigachat, tls
    from infrastructure.secrets import store

    assert core.GigaChatClient is gigachat.GigaChatClient
    assert core.DadataClient is dadata.DadataClient
    assert core.MISSING_KEY_MESSAGE is store.MISSING_KEY_MESSAGE
    assert core.get_gigachat_key is store.get_gigachat_key
    assert core.set_gigachat_key is store.set_gigachat_key
    assert core.has_gigachat_key is store.has_gigachat_key
    assert core.delete_gigachat_key is store.delete_gigachat_key
    assert core.describe_tls is tls.describe_tls
    assert core.resolve_ca_bundle is tls.resolve_ca_bundle
    assert core.ssl_error_hint is tls.ssl_error_hint
    assert core.shorten_json_text is json_text.shorten_json_text


def test_core_all_contains_only_existing_names():
    """`__all__` не обещает того, чего в пакете нет."""
    import core

    missing = [name for name in core.__all__ if not hasattr(core, name)]
    assert missing == [], f"в core.__all__ лишние имена: {missing}"


def test_old_module_names_are_not_in_core_all():
    """Имена старых МОДУЛЕЙ не попадают в публичный `__all__`."""
    import core

    leaked = [
        old for old, _ in MODULE_ALIASES
        if old.count(".") == 1 and old.split(".")[-1] in core.__all__
    ]
    assert leaked == []


def test_unknown_core_attribute_raises_attribute_error():
    """Ленивая дверь `core.__getattr__` не превращает опечатку в None."""
    import core

    with pytest.raises(AttributeError):
        core.НетТакогоИмени


# ─────────────────────────────────────────────────────────
# 7. core.contracts — namespace-пакет (контракт с приватной частью)
# ─────────────────────────────────────────────────────────
def test_contracts_is_namespace_package():
    """`core.contracts` — namespace-пакет; обычный пакет сломал бы приватные типы."""
    import core.contracts as contracts

    assert contracts.__file__ is None
    assert str(CONTRACTS_DIR) in list(contracts.__path__)


def test_private_contracts_dir_joins_namespace_path():
    """Приватная папка типов попадает в `__path__` namespace-пакета."""
    from core import private_path

    root = private_path.find_private_root()
    if root is None:
        pytest.skip("приватная часть не подключена — проверять нечего")

    private_contracts = root / "core" / "contracts"
    assert private_contracts.is_dir()
    private_path.attach_private_root()
    import core.contracts as contracts

    assert str(private_contracts) in list(contracts.__path__)


def test_private_generators_import_through_alias():
    """Клиентские генераторы приватной части по-прежнему наследуют базу."""
    from core import private_path

    if private_path.find_private_root() is None:
        pytest.skip("приватная часть не подключена — проверять нечего")

    private_path.attach_private_root()
    from core.contracts.base_generator import BaseContractGenerator

    imported = []
    for key in ("formika", "logistiks_rus", "arenda_ts"):
        module = importlib.import_module(f"core.contracts.{key}.generator")
        generator_class = next(
            value for name, value in vars(module).items()
            if isinstance(value, type) and name.endswith("Generator")
        )
        assert issubclass(generator_class, BaseContractGenerator), (
            f"{key}: генератор больше не наследуется от BaseContractGenerator"
        )
        imported.append(key)
    assert len(imported) == 3


# ─────────────────────────────────────────────────────────
# 8. BaseContractGenerator: API для подклассов
# ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("name", BASE_PUBLIC_METHODS + BASE_SUBCLASS_HOOKS)
def test_base_generator_api_survived(name):
    """Метод, которым пользуются снаружи или подклассы, остался в классе."""
    from core.contracts.base import BaseContractGenerator

    assert callable(getattr(BaseContractGenerator, name, None)), (
        f"BaseContractGenerator потерял {name} — подклассы упадут"
    )


@pytest.mark.parametrize("name", BASE_CONTRACT_CONSTANTS)
def test_base_generator_constants_survived(name):
    """Константы контракта типа остались в классе."""
    from core.contracts.base import BaseContractGenerator

    assert hasattr(BaseContractGenerator, name), f"потеряна константа {name}"


def test_base_generator_method_kinds_are_preserved():
    """Классовые и статические методы не превратились в обычные."""
    from core.contracts.base import BaseContractGenerator

    assert isinstance(BaseContractGenerator.__dict__["_split_payment"], classmethod)
    assert isinstance(
        BaseContractGenerator.__dict__["_days_to_words_genitive"], classmethod,
    )
    assert isinstance(BaseContractGenerator.__dict__["_triple_to_words"], classmethod)
    assert isinstance(BaseContractGenerator.__dict__["_plural_form"], staticmethod)
    assert isinstance(BaseContractGenerator.__dict__["_qname"], staticmethod)
    assert isinstance(BaseContractGenerator.__dict__["normalize_spaces"], staticmethod)


def test_split_payment_works_through_the_class():
    """`BaseContractGenerator._split_payment` работает без экземпляра."""
    from core.contracts.base import BaseContractGenerator

    split = BaseContractGenerator._split_payment(210000.0, 63000.0)
    assert split["has_prepayment"] is True
    assert split["prepayment_percent"] == "30"
    assert split["balance_percent"] == "70"


def test_default_output_dir_is_program_output_dir():
    """Папка договоров по умолчанию — та же, что отдаёт data_paths."""
    from core import data_paths
    from core.contracts.base import BaseContractGenerator

    assert BaseContractGenerator.default_output_dir() == str(data_paths.output_dir())


def test_postprocess_steps_default_step():
    """Базовый класс по-прежнему отдаёт шаг переноса строк."""
    from core.contracts.base import BaseContractGenerator, ConvertNewlinesStep

    class Stub(BaseContractGenerator):
        pass

    stub = Stub(templates_dir=str(PROJECT_ROOT / "templates"))
    steps = stub.postprocess_steps(None)
    assert len(steps) == 1
    assert isinstance(steps[0], ConvertNewlinesStep)
    assert steps[0].generator is stub


# ─────────────────────────────────────────────────────────
# 9. Точки подмены остаются patchable
# ─────────────────────────────────────────────────────────
def test_import_service_globals_are_patchable(monkeypatch):
    """
    `read_document` и `DataMapper` — обычные глобальные имена модуля.

    Тесты проекта подменяют их через monkeypatch.setattr(module, ...):
    ленивое имя обязано попадать в globals(), иначе подмена не действует.
    """
    module = importlib.import_module("services.recognition.import_service")
    for name in ("read_document", "DataMapper"):
        # Первое обращение — через ленивую дверь модуля; она обязана положить
        # значение в globals(), иначе monkeypatch.setattr не сработает.
        value = getattr(module, name)
        assert name in vars(module), f"{name} не попало в globals() модуля"
        assert vars(module)[name] is value
        sentinel = object()
        monkeypatch.setattr(module, name, sentinel)
        assert getattr(module, name) is sentinel


def test_import_service_unknown_name_raises_attribute_error():
    """Ленивая дверь import_service не превращает опечатку в None."""
    module = importlib.import_module("services.recognition.import_service")

    with pytest.raises(AttributeError):
        module.НетТакогоИмени


def test_schema_is_built_from_the_same_data_mapper():
    """`SCHEMA` собран из того же `DataMapper`, что и раньше."""
    import core.document_import_service as old_import_service
    import core.recognizer as old_recognizer

    assert old_import_service.SCHEMA["driver"] == list(old_recognizer.DataMapper.DRIVER_FIELDS)
    assert old_import_service.SCHEMA["customer"] == old_recognizer.DataMapper.ORGANIZATION_FIELDS
    assert old_import_service.SCHEMA["carrier"] == (
        old_recognizer.DataMapper.ORGANIZATION_FIELDS
        + ["carrier_type", "vat_rate"]
        + old_recognizer.DataMapper.CARRIER_EXTRA_FIELDS
    )


def test_store_audit_is_lazy_and_patchable():
    """
    `store.audit` читается как атрибут, но не импортируется на уровне модуля.

    Модульный импорт замкнул бы цикл store → core → gigachat → store.
    """
    store = importlib.import_module("infrastructure.secrets.store")
    assert hasattr(store, "audit")
    assert store.audit is importlib.import_module("core.audit")
    assert "audit" not in vars(store), (
        "audit снова попал в модуль статическим импортом — цикл вернётся"
    )


def test_store_audit_patch_is_honoured(monkeypatch):
    """Подмена `store.audit` реально доходит до записи события аудита."""
    import core.secrets_store as store

    calls = []

    class FakeAudit:
        @staticmethod
        def log_event(action, **fields):
            calls.append((action, fields))

    monkeypatch.setattr(store, "audit", FakeAudit)
    store._log_audit("проверка_подмены")

    assert calls == [("проверка_подмены", {"source": "keyring"})]


# ─────────────────────────────────────────────────────────
# 10. Логгеры
# ─────────────────────────────────────────────────────────
_LOGGER_ITEMS = list(LOGGER_NAMES.items())


@pytest.mark.parametrize(
    "module_path,logger_name", _LOGGER_ITEMS,
    ids=[module_path for module_path, _ in _LOGGER_ITEMS],
)
def test_logger_name_is_contract(module_path, logger_name):
    """Имя логгера переехавшего модуля не изменилось."""
    module = importlib.import_module(module_path)
    assert module.logger.name == logger_name


@pytest.mark.parametrize(
    "module_path,logger_name", _LOGGER_ITEMS,
    ids=[module_path for module_path, _ in _LOGGER_ITEMS],
)
def test_logger_is_covered_by_logging_config(module_path, logger_name):
    """Имя логгера входит в дерево APP_LOGGERS — записи попадут в app.log."""
    from config.logging_config import APP_LOGGERS

    assert any(
        logger_name == root or logger_name.startswith(root + ".")
        for root in APP_LOGGERS
    ), f"логгер {logger_name!r} вне деревьев APP_LOGGERS"


@pytest.mark.parametrize(
    "module_path,logger_name", _LOGGER_ITEMS,
    ids=[module_path for module_path, _ in _LOGGER_ITEMS],
)
def test_logger_record_reaches_core_root(module_path, logger_name, caplog):
    """Запись через логгер модуля реально доходит до корня `core`."""
    module = importlib.import_module(module_path)

    with caplog.at_level(logging.INFO, logger="core"):
        module.logger.info("проверка распространения логов")

    assert any(record.name == logger_name for record in caplog.records), (
        f"запись через {logger_name} не дошла до логгера 'core'"
    )


# ─────────────────────────────────────────────────────────
# 11. Агент: поведенческие контракты
# ─────────────────────────────────────────────────────────
def test_agent_words_module_is_importable():
    """Таблица служебных слов по-прежнему импортируется как core.agent.words."""
    assert importlib.import_module("core.agent.words") is not None


def test_pseudonymizer_loads_words_module():
    """Обезличивание по-прежнему загружает таблицу слов агента."""
    from core import pseudonymizer

    assert pseudonymizer._WORDS_MODULE == "core.agent.words"
    assert pseudonymizer.load_words_module() is not None


def test_core_agent_remains_package():
    """`core.agent` остался пакетом — приватный сосед labels.py должен находиться."""
    import core.agent as agent

    assert hasattr(agent, "__path__")
    assert list(agent.__path__)


def test_agent_prompt_is_real_template():
    """Читается настоящий промпт, а не запасной; подстановки на месте."""
    from services.agent.core.prompt import FALLBACK_PROMPT, load_prompt_template

    text = load_prompt_template()
    assert text
    assert text != FALLBACK_PROMPT
    assert len(text) > len(FALLBACK_PROMPT)
    for placeholder in ("{persona}", "{tools}", "{tool_steps}"):
        assert placeholder in text, f"в промпте нет {placeholder}"


def test_agent_tutorial_root_and_dirs():
    """`tutorial.project_root()` считает корень проекта, а не services/."""
    from services.agent.tools import tutorial

    assert Path(tutorial.project_root()) == PROJECT_ROOT
    assert tutorial.TUTORIAL_RELATIVE_PATH == str(
        Path("data") / "knowledge" / "tutorial"
    )
    directories = tutorial.tutorial_dirs()
    assert directories, "список папок инструкций пуст"


def test_agent_private_labels_reach_context():
    """Приватные названия и обязательные поля доезжают до инструментов агента."""
    from core.private_path import is_private_available

    if not is_private_available():
        pytest.skip("приватная часть не подключена — режим ядра")

    from services.agent.tools.context import TYPE_TITLES
    from services.agent.tools.proactivity import REQUIRED

    assert "perevozka" in TYPE_TITLES
    assert len(TYPE_TITLES) > 1
    assert len(REQUIRED) > 1


def test_agent_private_labels_import_matches_context_titles():
    """Названия из `core.agent.labels` совпадают с названиями в контексте."""
    from core.private_path import is_private_available

    if not is_private_available():
        pytest.skip("приватная часть не подключена — режим ядра")

    from core.agent.labels import TYPE_TITLES as private_titles
    from services.agent.tools import context

    for key, title in private_titles.items():
        assert context.TYPE_TITLES.get(key) == title
