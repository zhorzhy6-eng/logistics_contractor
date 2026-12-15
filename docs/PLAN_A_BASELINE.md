# PLAN A — базовый замер (шаг 0.1)

**Дата:** 15.12.2026
**HEAD:** `38659bc` «BUILD: установщик 1.5.0 вместе с рабочей базой (снимок SQLite, [Code] Inno Setup, rebuild.ps1) + STATE.md»
**Ветка:** `main...origin/main`, код приложения не менялся (шаг только измеряет).
**Окружение:** Windows, Python 3.14.4, PyQt5 5.15.11 / Qt 5.15.2, pytest 9.1.1,
pytest-cov 7.1.0, pytest-xdist 3.8.0, coverage 7.18.0, ruff 0.16.8.
**Зачем:** зафиксировать «до» по метрикам плана А ([`PLAN_A.md`](PLAN_A.md)),
чтобы после каждого этапа сравнивать числа, а не ощущения.

## 1. Что сделано

1. Написан `tools/plan_a_metrics.py` — повторяемый замер M1, M2, M3, M5, M6
   (AST-скан `core`, `services`, `ui`, `db`, `infrastructure`, `main.py`).
2. Прогнаны все публичные слои: unit, integration, UI (7 группами) — команды
   ниже. Локальный прогон, без `pytest-xdist` (в CI unit/integration идут с
   `-n auto --dist loadfile`).
3. Приватная часть (72 файла тестов) прогнана отдельно из своей папки.
4. Собрано покрытие по слоям и объединённое (`unit + integration + UI`).
5. `ruff check .` — 0 замечаний (наборы F + E9).
6. Проверено, какие UI-тесты реально запускает CI: найдена дыра (см. § 5.1).

Команды (из корня проекта; `_artifacts/plan_a_baseline` — рабочая папка
замера, в git не идёт):

```powershell
$env:QT_QPA_PLATFORM='offscreen'; $env:PYTHONUTF8='1'
python -m pytest tests/unit        -o addopts="" -q -rf --tb=line --basetemp=... --cov=... --cov-report=term-missing
python -m pytest tests/integration -o addopts="" -q -rf --tb=line --basetemp=... --cov=... --cov-report=term-missing
# UI — группами (agent_widget, tabs, widgets, windows, root-файлы, main_window, qt_shutdown),
# каждая с --cov-append в общий .coverage-ui
# приватная часть — из E:\Programmy\logistics_contractor_private с LOGISTICS_PUBLIC_ROOT
python tools/plan_a_metrics.py --json ... --markdown ...
```

## 2. Метрики плана (M1–M6)

| № | Метрика | «До» (15.12.2026) | Цель | Источник |
|---|---|---:|---:|---|
| M1 | `ui/etrn_dialog.py`, строк | 3 514 | ≤ 900 | `tools/plan_a_metrics.py` |
| M1 | `core/contracts/perevozka/generator.py`, строк | 1 955 | ≤ 800 | там же |
| M2 | Функций со сложностью > 25 | 33 | ≤ 10 | там же |
| M2 | Функций длиной > 80 строк | 113 | — | там же |
| M3 | Файлов `core` → края | 7 | 1 (selftest) | там же + тест-страж |
| M3 | Файлов `ui` → `db` | 19 | 6 (белый список) | там же + тест-страж |
| M4 | Покрытие unit+integration (`core/db/services/infrastructure`) | 78 % | ≥ 80 % | coverage |
| M5 | Property-кейсов (`@given`) | 0 | ≥ 150 | `tools/plan_a_metrics.py` |
| M6 | Аннотировано аргументов | 65,6 % (4 475 / 6 818) | ≥ 90 % | там же |
| M7 | Нативные падения Qt | 0 в этом прогоне (2 известных — плавающие) | 0 | см. § 5.2 |

Детали M1 (крупнейшие объекты, 15.12.2026):

| Объект | Строк | Методов | Файл |
|---|---:|---:|---|
| Класс `EtrnDialog` | 3 105 | 107 | `ui/etrn_dialog.py:402` |
| Класс `ContractTab` | 2 083 | 74 | `ui/tabs/contract_tab.py:211` |
| Класс `PerevozkaGenerator` | 1 871 | 41 | `core/contracts/perevozka/generator.py` |
| `PerevozkaGenerator._build_replacements_map` | 691 (cx 78) | — | `core/contracts/perevozka/generator.py:1192` |
| `EtrnDialog._apply_incoming` | 99 (cx 48) | — | `ui/etrn_dialog.py:747` |

Сложность приблизительная (ветвления + BoolOp + comprehension-if), одна и
та же формула на всех шагах — сравнивать можно только между собой.

## 3. Размер кода (15.12.2026)

| Слой | Файлов | Строк (включая пустые) |
|---|---:|---:|
| `core` | 77 | 25 740 |
| `services` | 61 | 26 984 |
| `ui` | 80 | 42 097 |
| `db` | 32 | 11 905 |
| `infrastructure` | 8 | 4 110 |
| `main.py` | 1 | 794 |
| **Итого** | **259** | **111 630** |

Для сравнения: 15.12.2026 (`ui` вырос после CONTRACT-CITY-AND-NAMES и ЭТрН);
`tests/` — 266 файлов, 5 458 тест-функций, 320 `parametrize`, 0 `@given`.

## 4. Прогон тестов (15.12.2026)

| Слой / группа | Результат | Время |
|---|---|---:|
| unit (`tests/unit`) | **3 596 passed, 6 skipped**, 54 warnings | 4:22 |
| integration (`tests/integration`) | **1 444 passed**, 44 warnings | 17:47 |
| UI: `tests/ui/widgets` | 157 passed | 0:21 |
| UI: `tests/ui/tabs` | 574 passed | 7:22 |
| UI: `tests/ui/windows` | 556 passed, 30 warnings | 9:38 |
| UI: `tests/ui/agent_widget` | 391 passed | 3:16 |
| UI: корневые файлы `tests/ui/test_*.py` (9 файлов, включая окно ЭТрН) | 279 passed | 1:42 |
| UI: `tests/ui/main_window` (20 файлов, без `test_qt_shutdown_agent_pool.py`) | 469 passed | 4:03 |
| UI: `test_qt_shutdown_agent_pool.py` | 11 passed | 0:29 |
| **UI всего** | **2 437 passed, 0 failed** | 26:43 |
| **Публичная часть всего** | **7 477 passed, 6 skipped, 0 failed** | ~49 мин |
| Приватная часть (72 файла) | **4 439 passed, 1 skipped, 7 failed** | 8:23 |

Все 97 UI-файлов запускались целиком (включая те, что не входят в CI — см.
§ 5.1). Падений в публичном прогоне нет.

## 5. Покрытие тестами

Собрано `pytest-cov` по всем шести корням (`core`, `db`, `services`,
`infrastructure`, `ui`, `main`), по слоям и объединённое:

| Замер | Statements | Не покрыто | Покрытие | Набор |
|---|---:|---:|---:|---|
| unit | 45 344 | 28 291 | 38 % | все 6 корней |
| unit (только `core/db/services/infrastructure`) | 25 995 | 11 183 | 57 % | без UI |
| integration | 45 312 | 30 522 | 33 % | все 6 корней |
| integration (`core/db/services/infrastructure`) | 25 963 | 12 972 | 50 % | без UI |
| UI (все группы) | 45 344 | 14 280 | 69 % | все 6 корней |
| UI (`core/db/services/infrastructure`) | 25 995 | 10 661 | 59 % | без UI |
| **unit + integration** | 45 344 | 22 708 | **50 %** | все 6 корней |
| **unit + integration** | 25 995 | 5 633 | **78 %** | **`core/db/services/infrastructure`** |
| **unit + integration + UI** | 45 344 | 7 153 | **84 %** | все 6 корней |
| **unit + integration + UI** | 25 995 | 3 584 | **86 %** | `core/db/services/infrastructure` |

По модулям (объединённый прогон): `core` — 87 %, `services` — 87 %,
`ui` — 82 %, `db` — 84 %, `infrastructure` — 80 %.

Как читать: «все 6 корней» на unit-прогоне даёт 38 %, потому что UI-модули
в unit-тестах почти не импортируются — это не «плохое покрытие», а другой
знаменатель. **Сравнивать нужно по одинаковому набору:** целевая метрика
M4 — `core/db/services/infrastructure` на `unit + integration` = **78 %**
(цель ≥ 80 %). Старый ориентир из STATE (63,7 % на 04.12.2026) измерялся
по тому же смыслу и уже вырос; локальный `.coverage` в корне от 05.12
(56 %) устарел и не использовался.

## 6. Находки и расхождения

### 6.1. CI не запускает 19 UI-файлов / 395 тест-функций (важно)

В `.github/workflows/tests.yml` UI идёт шестью частями: `agent_widget`,
`tabs`, `widgets`, `windows`, `main_window_a` (3 файла), `main_window_b`
(8 файлов). Проверка по факту:

- всего в `tests/ui` — **97 файлов, 1 995 тест-функций** (с параметризацией
  кейсов больше — 2 437);
- CI-части покрывают **78 файлов, 1 600 тест-функций**;
- **не запускаются 19 файлов / 395 тест-функций (~20 % UI-слоя)**:
  - `tests/ui/test_ui_etrn_dialog.py` — **138** тестов окна ЭТрН;
  - `tests/ui/test_ui_layout_apply.py` (23), `test_ui_layout_dialog.py` (18),
    `test_ui_layout_wiring.py` (15) — раскладка интерфейса;
  - `tests/ui/main_window/test_contract_pair_creation.py` (24),
    `test_contract_pair_dialog.py` (18), `test_contract_pair_price_terms.py` (13);
  - `tests/ui/main_window/test_vehicle_recognition_vin_first.py` (23),
    `test_ui_journal_restore.py` (17), `test_ui_autosave_draft.py` (11),
    `test_ui_requisites_import.py` (10), `test_ui_validation_repeat.py` (7),
    `test_ui_output_folder_button.py` (6), `test_ui_db_readonly_save.py` (4);
  - `tests/ui/test_ui_table_import_apply.py` (20),
    `test_ui_table_import_dialog.py` (23), `test_ui_model_specs_dialog.py` (12),
    `test_recognition_runner.py` (8), `test_gigachat_factory.py` (5).

Следствие: зелёный CI не гарантирует, что окно ЭТрН, раскладка и импорт
таблиц не сломаны. В локальном прогоне 15.12.2026 все они зелёные, но в CI
их нет. Закрыть в этапе 4 (S4.2) — отдельным шагом, с проверкой, что
добавление частей не роняет раннер.

### 6.2. «Известные нативные падения» в этом прогоне не воспроизвелись

`test_qt_shutdown_agent_pool.py` (11 тестов) прошёл полностью за 29 с;
UI-слой — 2 437 passed, 0 failed. В STATE на 13.12.2026 зафиксированы
2 нативных падения именно этого файла (PyQt5 + Python 3.14). Вывод: дефект
**плавающий**, а не постоянный; M7 «0 падений» на одном прогоне не
доказывается — нужна серия прогонов (этап 7 / отдельная проверка).

### 6.3. Дрейф цифр плана

- `core/contracts/perevozka/generator.py`: в плане было 1 793 строки, на
  15.12.2026 — **1 955** (вырос на CONTRACT-CITY-AND-NAMES: город, одна
  точка, регистр, реквизиты). `_build_replacements_map`: 691 строка, cx 78
  (в плане 677 / 80).
- `EtrnDialog` — без изменений: 3 105 строк / 107 методов, файл 3 514.
- `ContractTab` — 2 083 строки / 74 метода (в план не входил, кандидат на
  отдельное решение).
- `Any` — 2 084 вхождения; старый typing: `Optional` 790, `Dict` 1 520,
  `List` 888, `Tuple` 297.

### 6.4. ruff

`python -m ruff check .` — **0 замечаний** (F + E9). Расширение набора
правил — этап 5 (S5.4); базовый «ноль» зафиксирован.

### 6.5. Приватная часть: без новых падений

Запуск из `E:\Programmy\logistics_contractor_private` с
`LOGISTICS_PUBLIC_ROOT=E:\Programmy\logistics_contractor`:
**4 439 passed, 1 skipped, 7 failed** за 8:23 (junit: 4 447 тестов).

Состав падений совпадает с зафиксированным в `STATE.md` на 13.12.2026:

- 4 известных: `test_exit_clean.py::test_exit_while_recognition_runs_is_clean`,
  `test_main_dispatch.py::test_real_main_switches_types_and_exits`,
  `test_ui_field_defaults.py::test_payment_days_is_required`,
  `test_ui_tables_audit.py::test_address_book_table_is_interactive_and_stored`;
- 3 воспроизводятся на baseline без правок: `test_ui_cargo_vehicle_points.py`
  (`logistiks_rus`), `test_ui_mirror_button.py` (2 теста, LogistiksRus/зеркало).

Новых падений и изменений относительно 13.12.2026 нет. Покрытие приватной
части не собиралось.

### 6.6. Страж раскладки тестов `tests/test_tests_layout.py` был красным и не входит в CI

Обнаружено при S0.3 (15.12.2026): карта файлов в `EXPECTED_FILES` отстала —
109/42/92 против фактических 124/44/97, поэтому 4 проверки
(`test_layer_file_count_matches_map` ×3 и `test_total_file_count`) падали на
HEAD `28b2d00` ещё до добавления нового стража. Файл лежит в корне
`tests/`, не входит ни в один слой, и CI (`tests/unit`, `tests/integration`,
`tests/ui`) его не запускает — поэтому краснота не была видна.

В S0.3 карта приведена к факту (unit 125 после нового
`tests/unit/core/test_layer_contract.py`), страж зелёный — 594 passed вместе
с новым файлом. Остаётся вопрос: запускать ли `test_tests_layout.py` в CI
(отдельным job или в unit) — решить в S4.2.

## 7. Что не измерялось (ограничения)

- **mypy** — на момент замера 0.1 не был установлен; зафиксированы только
  аннотации и `Any`. В S0.2 (15.12.2026) установлен `mypy 2.4.1`; первый
  прогон `core` + `main.py` — **73 ошибки в 18 файлах** (78 файлов
  проверено) — это baseline для S5.1.
- **Сборка exe/установщика и `--selftest`** — не входят в шаг 0.1; последняя
  сборка от 13.12.2026 описана в `STATE.md`.
- **Живые GigaChat/DaData** — не вызывались; все тесты с сетью замоканы.
- **Покрытие приватной части** — не собиралось (только результаты тестов).
- **Повторяемость нативных падений Qt** — один прогон; см. § 6.2.
- Локальный прогон был без `xdist`; в CI unit/integration идут с
  `-n auto --dist loadfile`. Числа тестов сопоставимы, но порядок и изоляция
  отличаются.

## 8. Артефакты

- `tools/plan_a_metrics.py` — замер M1, M2, M3, M5, M6 (в git).
- `_artifacts/plan_a_baseline/` (в git не идёт): `*.log`, `junit-*.xml`,
  `.coverage-*`, `coverage-*.txt`, `metrics.json`, `metrics.md`,
  `status.txt`, `run_baseline.ps1`.
- `docs/PLAN_A.md` — план этапов (в git).

## 9. Следующий шаг

- **S0.2** — dev-зависимости: `mypy`, `hypothesis`, `defusedxml` — **закрыт
  15.12.2026** (оператор разрешил; установлены, lock пересоздан; mypy
  baseline — 73 ошибки в `core` + `main.py`).
- **S0.3** — тест-страж слоёв — **закрыт 15.12.2026**:
  `tests/unit/core/test_layer_contract.py`, карта раскладки исправлена
  (§ 6.6).
- Дальше — этап 1 (окно ЭТрН), см. [`PLAN_A.md`](PLAN_A.md).

---

**Связанные документы:** [`PLAN_A.md`](PLAN_A.md), [`STATE.md`](STATE.md),
[`ARCHITECTURE.md`](ARCHITECTURE.md).
