# PLAN A — полный план рефакторинга

> Утверждён Сергеем 15.12.2026. Замер «до» — [`PLAN_A_BASELINE.md`](PLAN_A_BASELINE.md)
> (шаг 0.1, 15.12.2026). Каждый шаг — отдельный коммит по ритуалу
> `AGENTS.md § 3`: тесты → `STATE.md` → commit → push → отчёт → СТОП.
>
> **Важно:** план не разрешает менять поведение программы, шаблоны и
> контракты публичной части. Цель — снизить стоимость доработок, а не
> «сделать красиво».

## 0. Границы и правила

- **Что делаем:** 8 этапов (0–7), 22–32 сессии.
- **Что не меняем:** внешний вид, тексты документов, шаблоны, схему БД,
  контракты публичной части. Рефакторинг — только с зелёными тестами до и
  после.
- **Приватная часть** (`logistics_contractor_private`, 72 файла тестов):
  обязательный прогон на этапах 1, 5, 6. Известные падения из `STATE.md` —
  не регресс, не чиним в рамках плана.
- **Стоп-правило:** шаг, который не сходится по своей метрике или ломает
  golden/приватные тесты, откатывается коммитом и разбирается отдельно.
- **Зависимости** (`mypy`, `hypothesis`, `defusedxml`) добавляются только
  после «да» оператора (AGENTS.md § 4).

## 1. Метрики (замер «до» — 15.12.2026)

| № | Метрика | Сейчас | Цель | Чем меряю |
|---|---|---:|---:|---|
| M1 | Размер горячих модулей | ЭТрН 3 514; бланк 1 955 | ≤ 900 / ≤ 800 | `tools/plan_a_metrics.py` |
| M2 | Функции `cx > 25` | 33 | ≤ 10 | `tools/plan_a_metrics.py` |
| M3 | Нарушения слоёв | 7 (ядро) + 19 (UI→БД) | 1 (selftest) + 6 (белый список CRUD) | `tools/plan_a_metrics.py` + тест-страж |
| M4 | Покрытие | см. `PLAN_A_BASELINE.md` | unit+integration ≥ 80 % | coverage в CI |
| M5 | Property-тестов | 0 | ≥ 150 кейсов | подсчёт `@given` |
| M6 | Аннотации / mypy | 65,6 % / 73 ошибки (core+main, S0.2) | ≥ 90 % / 0 ошибок в `core` | mypy |
| M7 | Нативные падения Qt | 0 в прогоне 15.12 (2 известных плавающих) | 0 | CI + локальный прогон |

Полный замер и оговорки — в [`PLAN_A_BASELINE.md`](PLAN_A_BASELINE.md).

## 2. Этапы

### Этап 0. База (1–2 сессии)

**S0.1. Протокол baseline — ЗАКРЫТ 15.12.2026.**
Файлы: `docs/PLAN_A_BASELINE.md`, `docs/PLAN_A.md`, `tools/plan_a_metrics.py`,
`docs/STATE.md`.
Что: прогон unit / integration / UI (группами) / приватной части, coverage
по слоям, AST-метрики, матрица слоёв, `ruff check .`.
Проверка: цифры сходятся с `STATE.md`; расхождения объяснены.
Стоп: нативные падения Qt фиксируются как есть.

**S0.2. Dev-инструменты — ЗАКРЫТ 15.12.2026 (оператор разрешил: «поставь эти зависимости»).**
Файлы: `requirements.txt` (+ `mypy==2.4.1`, `hypothesis==6.174.1`,
`defusedxml==0.7.1`), `requirements.lock` (пересоздан `uv pip compile …
--generate-hashes`, шапка и git-строки — по прежнему процессу),
`pyproject.toml` (`[tool.mypy]`: `core` + `main.py`, ignore_missing_imports,
follow_imports=silent — жёсткие требования вводятся в S5.1).
Что: пакеты установлены в рабочее окружение (Python 3.14.4):
mypy 2.4.1 (compiled), hypothesis 6.174.1, defusedxml 0.7.1; транзитивные —
`mypy_extensions`, `pathspec`, `librt`, `ast-serialize` (в lock);
`sortedcontainers` уже был в lock.
Проверка: `python -m mypy --version` → 2.4.1; `import hypothesis, defusedxml`
→ OK; `tests/unit/core/test_requirements_lock.py` — 8 passed; `pip install
--dry-run --require-hashes -r requirements.lock` — все хеши приняты;
`tests/unit` — 3610 passed / 6 skipped; `tests/integration/infrastructure` —
46 passed; ruff — 0. CI изменений не потребовал: lock ставится в каждом
job, новые пакеты приедут вместе с ним (mypy/hypothesis — dev, в exe не
попадут; defusedxml начнёт использоваться в S3.1).
Первый замер mypy: **73 ошибки в 18 файлах** (`core` + `main.py`, 78 файлов
проверено) — это baseline для S5.1, не блокирует.
Стоп: если lock не проходит `--require-hashes` или падает unit — откат
зависимостей; `pip check` показывает только предсуществующие конфликты
сторонних пакетов (`passporteye`/`litellm`), к проекту не относятся.

**S0.3. Тест-страж слоёв — ЗАКРЫТ 15.12.2026.**
Файлы: новый `tests/unit/core/test_layer_contract.py` (в слое unit — корневые
тесты запрещены стражем раскладки `tests/test_tests_layout.py`),
`tests/test_tests_layout.py` (устаревшая карта файлов 109/42/92 приведена к
факту: 124/44/97, после нового стража unit 125).
Что: матрица «слой → слой» из белого списка; текущие нарушения перечислены
явно — видно, что их не становится больше; исправленное нарушение требует
убрать строку из WHITELIST (иначе тест красный). Сканер общий с
`tools/plan_a_metrics.py` (M3), поэтому цифры не разъезжаются.
Проверка: 14 тестов зелёные; белый список совпадает с фактом ровно —
`core` → края 7 уникальных файлов, `ui` → `db` 19; при пустом WHITELIST тест
покажет ровно эти 7 + 19. Новый страж лежит в unit-слое, поэтому его увидит
CI (в отличие от корневого `test_tests_layout.py`).
Стоп: белый список расширяется больше чем на 2 позиции — пересмотр этапа 6.

### Этап 1. Окно ЭТрН: форма + презентер + сервисы (4–6 сессий)

Горячая точка: `ui/etrn_dialog.py` — 3 514 строк, класс `EtrnDialog` —
3 105 строк / 107 методов; 138 тестов окна в `tests/ui/test_ui_etrn_dialog.py`.

**S1.1. Карта и характеризация — ЗАКРЫТ 15.12.2026.**
Файлы: новый `docs/PLAN_A_ETRN_MAP.md`; `tests/ui/test_ui_etrn_dialog.py`
(+5 характеризационных тестов, 138 → 143); `ui/etrn_dialog.py` (исправлен
дефект `customer_kpp`, минус 2 строки).
Что: 115 единиц (107 методов `EtrnDialog`, 5 — `OrganizationProfileDialog`,
3 функции модуля) разложены по 7 группам: шесть доменных из плана + «каркас
окна и общие данные». Снято покрытие по методам: 84 % → 87 %; методы
< 50 % перечислены (8 штук, все — UI-обвязка).
Проверка: каждый метод ровно в одной группе (сумма 115, пропусков и дублей
нет); `tests/ui/test_ui_etrn_dialog.py` — 143 passed; ruff — 0. Полный
UI/unit/integration не перезапускались: изменены 2 строки в `_apply_incoming`
и тесты, других потребителей `EtrnDialog` в тестах нет.
Находка: импорт входящей накладной с КПП заказчика падал с `AttributeError`
на несуществующем поле `customer_kpp` — исправлено, тест закрепляет.
Стоп: группа без тестов → сначала характеризационный тест (таких не
оказалось — у всех групп есть тесты).

**S1.2. Сервис генерации титула — ЗАКРЫТ 15.12.2026.**
Файлы: новый `services/etrn/generation.py` (303 строки); правятся
`ui/etrn_dialog.py` (`_generate_one`, `_remove_previous_files`),
`tests/test_tests_layout.py` (unit 126), новый
`tests/unit/services/test_etrn_generation.py` (15 тестов).
Что: в сервис вынесены `prepare_title` (запоминание id участников →
`validate` → `make_id_file` → `build_xml` → `validate_bytes`), `title_path`,
`write_title` (запись + копия импорта), `remove_previous_titles`, `long_path`
и типизированные исключения (`TitleValidationError`, `TitleIdentifierError`,
`TitleBuildError`, `TitleSchemaError`, `TitleExistsError`, `TitleWriteError`).
Окно оставляет диалоги, `last_path`, память (габариты, параметры ТС, профиль)
и показывает тот же текст ошибок.
Метрика: `ui/etrn_dialog.py` 3 512 → **3 471** строк; `_generate_one`
113 → **102** строки (cx 30 → 23); `_remove_previous_files` 34 → 9 строк;
методы `EtrnDialog` 107 → 108 (добавлен `_warn_write_error`).
Проверка: XML **байт в байт** — эталон с фиксированными `moment`/`guid` и
известными id участников: 4 474 байта, SHA-256 `7008f3c3…d77fc` (до/после
совпал); сверка «прежняя логика окна vs сервис» на данных фикстуры окна при
одинаковых `moment`/`guid` — `OLD==NEW: True` (4 621 байт, 15.12.2026).
Тесты: `test_ui_etrn_dialog.py` — 143 passed; `test_etrn_generation.py` —
15 passed; связанные (`test_etrn_build`, `tests/unit/etrn`,
`test_tests_layout`) — 963 passed; полный `tests/unit` — **3 625 passed /
6 skipped**; ruff — 0. Приватная часть и golden-документы не затронуты.
Стоп: расхождение XML — откат (не потребовался).

**S1.3. Сервис входящей накладной — ЗАКРЫТ 15.12.2026.**
Файлы: новый `services/etrn/incoming.py` (324 строки); новый
`tests/unit/services/test_etrn_incoming.py` (18 тестов); правятся
`ui/etrn_dialog.py`, `tests/ui/test_ui_etrn_dialog.py` (только адреса двух
подмен: `save_incoming` и набор парсера/`sha256` — утверждения не менялись),
`tests/test_tests_layout.py` (unit 127).
Что: в сервис вынесены `load_incoming_file` (чтение, разбор, замечания по
`ИдФайл`/имени файла/повтору), `remember_incoming` (журнал входящих),
`split_incoming_datetime` (ISO-дата JCS), `incoming_vehicles` (склейка
нескольких VIN, деление массы), `incoming_form` (титул → значения формы,
57 строк, cx 13) и `IncomingForm`/`IncomingFile`/`IncomingFileError`.
Окно: `_on_load_incoming` 44 → **22** строки; `_apply_incoming` 97 → **83**
строки (cx 46 → 36) — только применение значений к виджетам и правило
«заказчик и заявка — в пустые поля»; `_incoming_vehicles` 51 → 8,
`_split_datetime` 22 → 8, `_incoming_applied` 13 → 5 (делегаты);
`_positive_int` убран из окна; файл 3 471 → **3 362** строки, `EtrnDialog`
3 075 → 2 965 строк, методов 108 → 107. Тексты замечаний и диалогов —
символ в символ прежние (включая «Имя файла на диске не совпадает…»,
«Этот файл уже разбирали…» и «Файл не прочитан: …»).
Проверка: `test_ui_etrn_dialog.py` — 143 passed без изменения утверждений;
`test_etrn_incoming.py` — 18 passed; `tests/unit/etrn` + `test_etrn_build` +
`test_etrn_generation` + `test_tests_layout` — всего 984 passed; полный
`tests/unit` — **3 643 passed / 6 skipped**; ruff — 0. JCS-сценарии
(несколько VIN, ISO-даты, ИНН аренды) и `test_etrn_parser.py` зелёные;
`core/etrn/parser.py`, `naming.py`, `db/crud/etrn_incoming.py` не менялись.
Стоп: изменение поведения импорта — не потребовалось.

**S1.4. Виджеты-блоки — ЗАКРЫТ 15.12.2026 (с уточнением по QWidget).**
Файлы: новый пакет `ui/etrn/`: `__init__.py`, `constants.py` (79 строк),
`formatting.py` (41), `profile_dialog.py` (225), `incoming_dialog.py` (178),
`parties_block.py` (252), `cargo_block.py` (135), `route_block.py` (93);
`ui/etrn_incoming_dialog.py` стал шимом-реэкспортом; правятся
`ui/etrn_dialog.py`, `tests/ui/test_ui_etrn_dialog.py` (+1 тест на пакет и
алиасы).
Что: `OrganizationProfileDialog` → `ui/etrn/profile_dialog.py`;
`IncomingTitleDialog` → `ui/etrn/incoming_dialog.py` (старые пути
`ui.etrn_dialog.OrganizationProfileDialog` и `ui.etrn_incoming_dialog` ведут
к тем же классам). Константы (роли, колонки груза, типовые параметры) и
подписи точек — в `constants.py`/`formatting.py`, реэкспорт из окна.
Блоки «Стороны» (включая `_add_unloading_row`), «Водитель и транспорт»,
«Груз», «Погрузка» вынесены в `parties_block.py`/`cargo_block.py`/
`route_block.py`; методы окна стали делегатами.
**Уточнение:** блоки вынесены как строители (`build_*(dialog)`), а не
самостоятельные QWidget с собственными сигналами. Причина — стоп-правило
шага: 143 UI-теста и логика окна держатся на атрибутах `EtrnDialog` и его
методах (`customer_name`, `cargo_table`, `_on_add_unloading` и т.д.);
перенос на QWidget-сигналы потребовал бы переписать тесты или оставить
двойные алиасы. Атрибуты и сигналы сохранены на окне; Qt-обёртки блоков —
кандидат на S1.5, если понадобятся.
Метрика: `ui/etrn_dialog.py` 3 362 → **2 699** строк (от замера 0.1:
3 514 → 2 699); `EtrnDialog` 2 965 → **2 566** строк / 107 методов; весь
блок-код (≈ 470 строк) — в трёх модулях.
Проверка: `test_ui_etrn_dialog.py` — **144 passed** (добавлен тест
`test_dialogs_live_in_etrn_package`, утверждения прежних тестов не
менялись); `tests/unit` — **3 643 passed / 6 skipped**; связанные наборы —
**999 passed**; страж слоёв и раскладка (unit 127) зелёные; ruff — 0.
Стоп: тест проверяет внутреннюю структуру → атрибуты оставлены на окне.

**S1.5. Презентер — ЗАКРЫТ 16.12.2026 (ориентир ≤ 900 строк / ≤ 40 методов не достигнут).**
Файлы: новый `ui/etrn/presenter.py` (1667 строк, 66 функций + 4 dataclass;
без PyQt5 и без импортов `db`); правятся `ui/etrn_dialog.py` и
`tests/test_tests_layout.py` (unit 127 → 128, ui 97 → 98). Новые тесты:
`tests/ui/test_ui_etrn_dialog_characterization.py` (27 — characterizing до
переноса) и `tests/unit/ui/test_etrn_presenter.py` (20, идёт в CI).
Что вынесено в презентер: сборка данных (`collect_extra`, `collect_data`,
`cargo_vehicles`, `unloading_points_payload`, `lease_payload`,
`fill_from_data`), проверки (`check_problems`, `participant_issues`,
`cargo_distribution_message`), план генерации (`next_document_number`,
`cargo_pairs`, `generation_plan`), план подсказок (`suggest_specs_plan`),
связка «таблица груза ↔ маршрут» (`loading_combo_spec`,
`unloading_combo_spec`, `cargo_combo_changed`, `refresh_cargo_*_combos`,
`fill_points_combo`), значения таблицы груза (`cargo_table_rows`) и память
ТС, профиль / заказчик / терминалы / салоны, `apply_incoming`,
`problems_hint`, `file_summary`. Окно оставляет виджеты, слоты и все
QMessageBox: `_generate_one`, показ ошибок и применение подсказок к
таблице — в окне. Доступ к 19 функциям сервисов/БД — через
`presenter.Services`, который окно собирает в `_services()` в момент
вызова: подмены тестов на `ui.etrn_dialog` и `db.crud.*` работают без
правки адресов (monkeypatch в 144 тестах не менялся; утверждения — тоже).
Метрика: `ui/etrn_dialog.py` 2 699 → **1 558** строк (−1 141), `EtrnDialog`
2 566 → **1 412** строк, методов 107 → **92** (−15: `_save_party_phone` и 14 мёртвых
делегатов, чья логика теперь в презентере). M2 cx > 25: 32 → 31, функций > 80
строк: 113 → 111, M6: 65,7 → 66,3 %, M3 без изменений (7 + 19). M1-ориентир
этапа (≤ 900 строк, ≤ 40 методов) НЕ достигнут; факт зафиксирован честно:
144 UI-теста + 27 характеризационных + блоки `ui/etrn/*_block.py` вызывают
напрямую ~50 методов окна и подменяют 5 его instance-методов
(`_point_record`, `_on_edit_profile`, `_on_generate_all`, `_generate_one`,
`_pick_salon_candidate`) — эти имена обязаны остаться на классе. В окне
остались UI-обработчики салонов (≈140 строк), `_generate_one` (102) и
применение подсказок (59 строк); их перенос потребовал бы view-колбэков в
презентере или правки тестов — оставлено на следующие шаги (кандидат —
S1.6/далее). Ориентир S1.5a/S1.5b не делили: объём шага закрыт одним
коммитом.
Проверка: `test_ui_etrn_dialog.py` — **144 passed** (без правки утверждений
и адресов monkeypatch); характеризация — **27 passed**; unit презентера —
**20 passed**; полный `tests/unit` — **3 663 passed / 6 skipped**;
связанные наборы (`unit/etrn`, 3 сервисных ЭТрН-файла, раскладка, страж
слоёв) — **859 passed**; ruff — 0; XML/golden не изменились (тесты
генерации, включая `test_prepare_title_golden_bytes`, зелёные).
Стоп: расхождений поведения нет — 144 + 27 тестов без правок утверждений;
страж слоёв зелёный (новый `ui/etrn/presenter.py` не импортирует `db`).

**S1.6. Фасад и отчёт — ЗАКРЫТ 17.12.2026. Этап 1 закрыт.**
Файлы: `ui/etrn_dialog.py` (+8 строк: абзац докстринга «Публичный фасад» и
`IncomingTitleDialog` в `__all__`; класс `EtrnDialog` не переносился),
`docs/PLAN_A.md`, `docs/PLAN_A_ETRN_MAP.md`, `docs/STATE.md`.
Что проверено (свежий процесс): `from ui.etrn_dialog import EtrnDialog` и
все реэкспорты работают — `OrganizationProfileDialog`,
`IncomingTitleDialog`, `long_path`, `_clean_point_address`, `_short_city`,
`CARGO_COLUMNS`, `CARGO_FIELD_COLUMNS`, `ADD_ORGANIZATION`, `ROLE_VALUES`;
`OrganizationProfileDialog is ui.etrn.profile_dialog.OrganizationProfileDialog`;
`IncomingTitleDialog is ui.etrn.incoming_dialog.IncomingTitleDialog is
ui.etrn_incoming_dialog.IncomingTitleDialog`; `ui.etrn.presenter` в свежем
процессе не подтягивает PyQt5 (прямых импортов `db` нет — AST-страж).
`ui/etrn_dialog.py` остался публичным фасадом: `EtrnDialog` в нём же, адреса
monkeypatch 144 + 27 UI-тестов не менялись.
Метрики (`tools/plan_a_metrics.py`): `ui/etrn_dialog.py` 1 558 → **1 566**
(+8 строк фасада), `EtrnDialog` — **1 412 строк / 92 метода** (без
изменений); M2 — 31 / 111, M3 — 7 + 19, M6 — 66,3 %, M5 — 0.
Проверка: UI + характеризация — **171 passed** (144 + 27, 47,92 с); unit
презентера — **20 passed**; полный `tests/unit` — **3 663 passed /
6 skipped** (4:29); связанные наборы — **859 passed** (2:58); ruff — 0;
приватная часть (72 файла, `LOGISTICS_PUBLIC_ROOT=...`) — **4 439 passed,
1 skipped, 7 failed** (8:35) — ровно известные 7 падений, новых нет.
Стоп: приватный прогон хуже известных падений — не сработал.
Поведение не менялось: S1.6 — проверочный шаг; изменены только докстринг и
`__all__` фасада. Живая приёмка ЭТрН оператором ещё не проводилась — это
точка приёмки этапа 1.

Метрика этапа: M1 (ЭТрН 3 514 → 1 558 → 1 566 (S1.6: +8 строк фасада);
ориентир ≤ 900 не достигнут — см. S1.5), M2 (`_apply_incoming` cx 48 → 36
(S1.3) → 0 (S1.5, делегат в презентер; 8 строк), тест-цель ≤ 15
выполнена). **Этап 1 закрыт 17.12.2026** (S1.1–S1.6); следующий — этап 2
(S2.1), после живой приёмки ЭТрН оператором.

### Этап 2. Декларативная карта полей бланка (2–3 сессии)

**S2.1. Зафиксировать эталон — ЗАКРЫТ 17.12.2026.**
Вход — HEAD `07accd1` (после S1.6 прошёл ETRN-64: новые коммиты и STATE
прочитаны; запущенные `pythonw.exe ... main.py` закрыты перед прогонами).
Файлы только читались: `tests/data/golden/*`,
`tests/unit/contracts/test_contract_generator_golden.py`,
`tools/make_golden.py`. `make_golden.py` **не запускался**, golden-файлы и
утверждения тестов не менялись.
Состав публичных сценариев — 4, каждый `.docx` + `.json`: `ooo`,
`ip_with_vat`, `ip_without_vat`, `gap` (маршрут с пустой точкой).
Прогон до правок: golden — **5 passed** (4 сценария +
`test_golden_dir_has_all_scenarios`, 5,82 с); `tests/unit/contracts`
целиком — **676 passed** (5:49). Дополнительно полный `tests/unit` —
**3 664 passed / 6 skipped** (3:51, с `OPENBLAS_NUM_THREADS=1`,
`OMP_NUM_THREADS=1`, `MKL_NUM_THREADS=1`; первый прогон без ограничения
потоков дал один `MemoryError` в `test_logs_have_no_personal_data`,
точечный перепрогон — 1 passed).
Актуальный отпечаток (5 сравниваемых полей; фактические значения,
пересчитанные генерацией во временную папку, совпали с golden JSON):

| Сценарий | `paragraphs` | `tables` | `body` | `placeholders_left` | `sha256_text` |
|---|---:|---:|---:|---:|---|
| `gap` | 110 | 9 | 119 | 0 | `e288d948e91dfe36f7331a3fda1b9dc8ae038097cf7310501ee768101087bd8e` |
| `ip_with_vat` | 104 | 6 | 110 | 0 | `4fa3b9359895fae6647307412525e6b30a934e464943d726dd2e66eaf4f02e03` |
| `ip_without_vat` | 101 | 6 | 107 | 0 | `68f969e24c27a1eec8635b370534403d1bc2861eb4a630e8cb3e43e4f7dcd511` |
| `ooo` | 104 | 6 | 110 | 0 | `64b82ad6f0928c714d78c520202aff46b1dd08b7fa2dc3de810997fd7098e11d` |

SHA256 golden-файлов (байты, до и после прогонов совпали):

| Файл | Байт | SHA256 |
|---|---:|---|
| `gap.docx` | 576131 | `a2cdb6600a37c33d40c926c2b56522c063da9568c9c38beb4b169e8134298171` |
| `gap.json` | 64537 | `2115ee366bc585b1c5f7f755dad0a373af47a4840be3f49a0ead186a34016ece` |
| `ip_with_vat.docx` | 575783 | `87ba12d0e1bf42243ac418fc6c8f94a4136dedbbefa651ff65c8782d9b932e03` |
| `ip_with_vat.json` | 62642 | `0ccdad98989df41dbab8d84570f17484e5ff15b861bad7d1de7f480b1149d8b1` |
| `ip_without_vat.docx` | 575295 | `847345547ea5c876c0eafb212c1fe0a4720ab91a149188109857653c0e8a2953` |
| `ip_without_vat.json` | 60222 | `fed73bda59e205f6409c1709c84aecf7f0493abf3a360c08934c2d360b9ffaf6` |
| `ooo.docx` | 575608 | `8dd45bde14eed259319af546120599759b1eb5ccb1fdb659860e0ac4f9a0c555` |
| `ooo.json` | 62534 | `84208a276532649769721d3e90797af2fdd9cdbe7b0a6078356b5433afcb66b2` |

Проверка: ruff — 0; `tools/plan_a_metrics.py` без изменений: M1
`core/contracts/perevozka/generator.py` **1 955** строк,
`_build_replacements_map` **691** строка, cx **78**,
`ui/etrn_dialog.py` 1 566; M2 — **31** / **111**; M3 — **7 + 19**;
M5 — **0**; M6 — **66,3 %**; тест-файлов 271 (unit 128, ui 98,
integration 44, root 1), тест-функций 5 537. Код приложения и тесты не
менялись, `core/contracts/perevozka/generator.py` не трогался.
Стоп: golden зелёный до правок.
Замечание на будущее: S2.3 по плану меняет
`core/contracts/perevozka/generator.py`, а AGENTS.md § 4 относит
`core/contracts/{perevozka,formika,logistiks_rus,arenda_ts}/*` к
«не трогать» — перед S2.3 нужно отдельное подтверждение Сергея
(в S2.1 оно не требовалось).

**S2.2. Таблицы групп полей — ЗАКРЫТ 17.12.2026.**
Вход — HEAD `61f8689` (S2.1: golden 5 passed, `tests/unit/contracts`
676 passed; `git status -sb` — `## main...origin/main`, прежние untracked
не трогались; запущенных `pythonw.exe ... main.py` нет).
Файлы: новый `core/contracts/perevozka/fields.py` (1 815 строк, 182 функции),
новый `tests/unit/contracts/test_perevozka_fields.py` (**190 passed**),
`tests/test_tests_layout.py` (unit 128 → 129; 593 passed).
`core/contracts/perevozka/generator.py` **не менялся**; golden-файлы и
`tools/make_golden.py` только читались, `make_*.py` не запускались.
1. **Структура (`fields.py`):** 7 групп — кортежи пар `(ключ, функция)`:
   договор (5), перевозчик (38), заказчик (36), водитель (17), машины
   (14 записи: 13 скалярных + `cars`), маршрут (17), цена (26); всего
   **152** статических ключа + динамическое семейство `car_1_* … car_N_*`
   (`("cars", fn)` возвращает словарь; N = max(12, число машин)).
   `FieldContext` (frozen dataclass) — нормализованные данные и производные
   факты; `build_context(data, now=...)` — `ContractData.coerce` + факты,
   даты нормализуются в копии `contract`, вход не мутируется;
   `evaluate_table`, `collect_replacements` (7 групп → словарь замен +
   финальный `_flatten_replacements`). Функции чистые: без Qt, БД, логгера,
   без изменения входа.
2. **Проверка:** unit на каждую группу/ветку — **190 passed** (0,7–1,1 с),
   покрытие строк `fields.py` — **100 %** (774 statements); эквивалентность
   `collect_replacements(build_context(x)) == генератор._build_replacements_map(x)`
   на **47 наборах** (4 golden + 43 краевых: пустые данные, ООО/ИП, пол,
   НДС 0/5/7/22/Без НДС, база/итог/нечисловой итог, предоплата, 13 машин,
   legacy-маршрут, пустые точки, `0`/`0.0`, переносы строк и др.) — все
   совпали. Старый метод работает как раньше: `tests/unit/contracts` —
   **866 passed** (3:03), golden — **5 passed** (3,90 с), полный
   `tests/unit` — **3 854 passed / 6 skipped** (4:28), раскладка —
   **593 passed**, ruff — 0.
3. **Стоп-правило не сработало:** все 7 групп отделились без изменения
   текста документа, TODO-исключений нет. Логирование (`logger.info` о типе,
   суммах, предоплате; `logger.warning` о нечисловом итоге),
   `_log_split_payment` и мутация дат в `contract` остаются в старом методе
   и должны быть сохранены в S2.3; `fields.py` их не воспроизводит
   (чистые функции). `build_context` нормализует даты в копии, старый метод —
   на месте: для документа результат одинаков, но в S2.3 проверить.
4. **Метрики:** M1 без изменений (`generator.py` 1 955, `_build_replacements_map`
   691 / cx 78, `ui/etrn_dialog.py` 1 566); M2 31 / 111; M3 7 + 19; M5 0;
   M6 **66,3 → 67,3 %** (аннотированные аргументы `fields.py`); тест-файлов
   **272** (unit 129), тест-функций **5 631** (+94), `parametrize` 343.
   S2.3 (замена `_build_replacements_map`) по-прежнему требует отдельного
   подтверждения Сергея (AGENTS.md § 4) и не начинался.

**S2.3. Замена `_build_replacements_map` — ЗАКРЫТ 17.12.2026.**
Вход — HEAD `5ff8dab` (S2.2: golden 5 passed, `tests/unit/contracts`
866 passed, `test_perevozka_fields.py` 190 passed, полный `tests/unit`
3 854 passed / 6 skipped; `git status -sb` — `## main...origin/main`;
прежние untracked не трогались; запущенных `pythonw.exe ... main.py` нет).
Сергей явно разрешил в рамках S2.3 правку
`core/contracts/perevozka/generator.py` и `fields.py` при необходимости
(AGENTS.md § 4).

Файлы: `core/contracts/perevozka/generator.py` (1 955 → **1 036** строк,
`PerevozkaGenerator` 1 871 → **976** строк / 41 → **34** метода),
`core/contracts/perevozka/fields.py` (докстринг S2.3 + чистый
`_build_price_facts`), `tests/unit/contracts/test_perevozka_fields.py`
(**198 passed**), `test_perevozka_empty_bank_lines.py` и
`test_perevozka_optional_fields.py` (только докстринги). Golden-файлы,
`tools/make_golden.py`, шаблоны, БД, `core/etrn`, `services/etrn` и
приватная часть не менялись; `make_*.py` не запускались; новых файлов нет
(тест-файлов 272, unit 129 — раскладка не менялась).

1. **Метод — сборщик по таблицам.** `_build_replacements_map` — **22**
   строки, cx **0** (было 691 / 78): `ContractData.coerce(data)` →
   `_normalize_contract_dates(contract_data.contract)` →
   `fields.build_context(contract_data)` →
   `fields.collect_replacements(context)` →
   `_log_replacements(context, replacements)` → `logger.debug(...)`.
   `collect_replacements` сам делает `_flatten_replacements` — двойного
   flatten нет. Аннотация возврата — `Dict[str, Any]`: в карте 31 bool
   (не только строки), значения не приводятся к str.
2. **Эталон снят ДО правок.** Для 47 наборов `_equivalence_variants()`
   (4 golden + 43 краевых) и 4 golden-сценариев сохранены старые карты и
   логи — `_artifacts/s23_old_maps.json` (untracked, 567 509 байт,
   51 карта). После переписывания: **51/51 карт совпали** по значениям,
   типам и SHA-256 канонического JSON; **51/51 логи** совпали по уровню,
   тексту и порядку. Отличие только в порядке вставки ключей у 8
   ИП-наборов (`client_acting_genitive` старый метод добавлял позже);
   состав, значения и golden от порядка не зависят. В тестах эталон
   закреплён `_PRE_S23_SHA256` (47 SHA-256) и
   `test_generator_matches_pre_s23_snapshot`; сверка —
   `_artifacts/s23_verify_snapshot.py` (0 проблем).
3. **Логи и побочные эффекты — в генераторе.** Новый `_log_replacements`
   (45 строк, cx 7): INFO о типе/НДС/ООО/ИП (6 полей), DEBUG о
   `loading_block` / `unloading_block` (погрузок/выгрузок и символов),
   WARNING о нечисловом итоге, WARNING о предоплате больше стоимости,
   `_log_split_payment` (только проценты), INFO «Итоговые суммы», DEBUG
   «Сформировано N плейсхолдеров» — тексты, уровни и порядок как в старом
   методе. `_normalize_contract_dates` вызывается ДО `build_context`:
   мутация `contract` на месте для ContractData-входа сохранена (для dict
   `coerce` копирует); добавлены тесты на оба случая.
4. **`fields.py` — чистые функции.** `split_payment` пишет WARNING при
   предоплате больше стоимости; чтобы `build_context` не логировал,
   `_build_price_facts` в этом случае получает ту же пустую разбивку через
   `split_payment(total, 0.0)` (ветка без лога), а WARNING печатает
   генератор — в прежнем месте. Тест `test_context_and_collect_do_not_log`
   расширен на этот случай; вход `build_context` по-прежнему не мутирует.
5. **Старые хелперы.** Удалены (grep по core/, tests/, ui/, services/,
   tools/ и приватной части — вызовов не осталось):
   `_build_points_block_with_vehicles`, `_contract_city`, `_clean_ip_name`,
   `_legal_form_prefix`, `_resolve_carrier_type`, `_paren_suffix`,
   `_filled`, `_normalized_point_name`, константа `LEGAL_FORM_SHORT`,
   `IP_NAME_PREFIXES`, `FEMALE_PATRONYMIC_ENDINGS` и неиспользуемые
   импорты. Оставлены для тестов/постобработки и стали тонкими делегатами
   в `fields.py`: `_table_vehicles`, `_resolve_route_points`,
   `_point_title`, `_digits_only`, `_get_point_label`, `_contract_year`,
   `_carrier_type_from_party`, `_normalize_contract_dates`;
   `_gender_from_name` оставлен прежней обёрткой `detect_gender` (в карту
   не входил). Выбор бланка (`_get_template_path`, `_carrier_type_of`) не
   трогался.
6. **Проверки.** До правок: golden 5 passed (4,89 с), `tests/unit/contracts`
   866 passed (2:49), `test_perevozka_fields.py` 190 passed, полный
   `tests/unit` 3 854 passed / 6 skipped (4:03), раскладка 593 passed,
   ruff 0. После: golden **5 passed** (6,25 с) — все 5 полей отпечатка
   всех 4 сценариев совпали, стоп-правило не сработало;
   `tests/unit/contracts` — **874 passed** (5:30);
   `test_perevozka_fields.py` — **198 passed**; полный `tests/unit` —
   **3 862 passed / 6 skipped** (7:49); `tests/test_tests_layout.py` —
   **593 passed**; ruff — **0**;
   e2e на 3 бланка (`test_generate_docx_renders_all_templates`) — OK в
   составе contracts; UI/VAT/предоплата/стресс/банк (`test_vat_rates.py`,
   `test_vat_inclusive.py`, `test_prepayment.py`, `test_stress_regression.py`,
   `test_recognition_bank_name.py`) — **297 passed**.
7. **Метрики.** M1: `generator.py` 1 955 → **1 036**; `PerevozkaGenerator`
   1 871 → 976 строк / 41 → 34 метода; `_build_replacements_map` **691 → 22**
   строки, cx **78 → 0** (цель S2.4 ≤ 150 / ≤ 20 достигнута уже в
   S2.3); `ui/etrn_dialog.py` 1 566 — без изменений. M2: 31 / 111 →
   **30 / 110**. M3: 7 + 19; M5: 0; M6: 67,3 % (без изменений). Тест-файлов 272
   (unit 129), тест-функций 5 631 → **5 639** (+8), parametrize 343.
8. **Замечания.** (а) Порядок ключей у 8 ИП-наборов отличается от старого
   (см. п. 2) — на dict-равенство, golden и шаблоны не влияет;
   (б) `_gender_from_name` остался без вызовов в репозитории (не из карты);
   (в) цель M1 ≤ 800 для `generator.py` не достигнута — 1 036 (вне S2.3);
   (г) S2.4 не начинался.

**S2.4. Отчёт и метрика — ЗАКРЫТ 18.12.2026. Этап 2 закрыт.**
Вход — HEAD `f9cd6e1` (S2.3: `_build_replacements_map` 22 строки / cx 0,
golden 5 passed, `tests/unit/contracts` 874 passed, полный `tests/unit`
3 862 passed / 6 skipped, раскладка 593 passed, ruff 0;
`git status -sb` — `## main...origin/main`; прежние untracked `_artifacts/`,
`config/table_import_layouts.json`, `docs/video_materials/` не трогались;
запущенных `pythonw.exe ... main.py` нет). Шаг отчётно-проверочный:
изменены только `docs/PLAN_A.md` и `docs/STATE.md`; код приложения, тесты,
golden-файлы, `tools/make_golden.py`, шаблоны, БД, `core/etrn`,
`services/etrn` и приватная часть не менялись; `make_*.py` не запускались,
новых тестов нет (шаг отчётный).

1. **Входной замер (до правок) совпал с ожидаемым:** golden **5 passed**
   (4,37 с), `tests/unit/contracts` — **874 passed** (2:40),
   `test_perevozka_fields.py` — **198 passed**, `tests/test_tests_layout.py`
   — **593 passed** (1:38), ruff — 0; M1 `generator.py` **1 036**,
   `_build_replacements_map` **22** строки / cx **0**, `ui/etrn_dialog.py`
   1 566; M2 **30 / 110**, M3 7 + 19, M5 0, M6 **67,3 %**; тест-файлов
   272 (unit 129), тест-функций 5 639, parametrize 343.
2. **Проверка после правок:** golden **5 passed**, `tests/unit/contracts` —
   **874 passed**, `test_perevozka_fields.py` — **198 passed**, раскладка —
   **593 passed**, полный `tests/unit` — **3 862 passed / 6 skipped**,
   ruff — 0; метрики те же. Golden-файлы только читались: SHA256 всех
   8 файлов совпали с S2.1; e2e на 3 бланка — OK (в составе contracts).
3. **Итог этапа 2.** S2.1 — зафиксирован golden-эталон: 4 сценария (`ooo`,
   `ip_with_vat`, `ip_without_vat`, `gap`), 5 сравниваемых полей отпечатка,
   golden **5 passed**; `make_golden.py` не запускался. S2.2 — новый
   `core/contracts/perevozka/fields.py`: 7 групп `(ключ, функция)`,
   152 статических ключа + `car_1_* … car_N_*`; **190 passed**, покрытие
   строк 100 %. S2.3 — `_build_replacements_map` переведён на таблицы
   `fields.py`: **22 строки, cx 0** (было 691 / 78), логи/уровни/порядок
   и мутация дат сохранены, **51/51 карт и логов** совпали с эталоном
   до S2.3.
4. **Метрика этапа:** `_build_replacements_map` — **691 → 22** строки
   (цель ≤ 150 выполнена), cx **78 → 0** (цель ≤ 20 выполнена);
   `core/contracts/perevozka/generator.py` — **1 955 → 1 036** строк,
   `PerevozkaGenerator` — 976 строк / 34 метода; M2 — **30 / 110**
   (было 31 / 111), M3 — 7 + 19, M5 — 0, M6 — **67,3 %**; golden
   **5 passed**; 51/51 карт и логов; `tests/unit/contracts` — **874 passed**;
   полный `tests/unit` — **3 862 passed / 6 skipped**; тест-файлов 272
   (unit 129), тест-функций 5 639, parametrize 343.
5. **Замечания.** (а) Цель M1 ≤ 800 для `generator.py` не достигнута —
   **1 036** строк (сокращение на 919 строк; до 800 не хватило), но
   ключевая метрика этапа 2 (691 → ≤ 150 строк, cx 78 → ≤ 20) достигнута:
   **22 / 0**. (б) **Точка приёмки этапа 2:** живая приёмка оператора после
   этапа 2 (проверка договоров перевозки) ещё не проводилась; живая приёмка
   ЭТрН после этапа 1 тоже ещё не проводилась. (в) S3.1 «XML» (этап 3)
   в этой сессии не начинался.

### Этап 3. Безопасность и надёжность (2–3 сессии)

**S3.1. XML — ЗАКРЫТ 18.12.2026.**
Вход — HEAD `655e6f4` (S2.4: этап 2 закрыт; `git status -sb` —
`## main...origin/main`; прежние untracked `_artifacts/`,
`config/table_import_layouts.json`, `docs/video_materials/` не трогались;
запущенных `pythonw.exe ... main.py` нет). Файлы: `core/etrn/parser.py`,
`core/etrn/validation.py`, новый `tests/unit/etrn/test_etrn_security.py`
(**15 passed**), `tests/test_tests_layout.py` (unit 129 → 130),
`docs/PLAN_A.md`, `docs/STATE.md`. **Отступление от списка файлов плана:**
точечно изменён `services/etrn/incoming.py` — `load_incoming_file`
проверяет размер файла по `os.fstat` до чтения (`handle.read()`), чтобы
гигантский файл не попадал в память целиком; ошибка —
`IncomingFileError(kind="parse")` с тем же текстом (размер и лимит).
Остальные файлы (golden, шаблоны, БД, `core/contracts/*`, остальные модули
`core/etrn/*`, приватная часть) не менялись; новых зависимостей нет
(`defusedxml 0.7.1` уже был в requirements); `make_*.py` не запускались.

1. **Лимит размера (`validation.py`).** `MAX_XML_SIZE_BYTES = 20 * 1024 * 1024`
   (20 МБ, именованная константа), `xml_size_error(size)` — понятный текст
   с фактическим размером и лимитом. `validate_bytes` проверяет размер до
   создания парсера; `validate_file` — по `stat` до чтения файла;
   `parse_title` — до разбора. Граница: ровно лимит — допустимо,
   лимит + 1 байт — отказ.
2. **DTD/сущности в stdlib-ветке (`parser.py`).** `parse_title` вызывает
   `defusedxml.ElementTree.fromstring(payload, forbid_dtd=True,
   forbid_entities=True, forbid_external=True)` вместо
   `xml.etree.ElementTree.fromstring`; `DefusedXmlException` →
   `IncomingTitleError` с понятным русским текстом (DTD / сущности /
   внешний ресурс). Контракт прежний: словарь или `IncomingTitleError`;
   обычный разбор и XSD-проверка не менялись.
3. **DTD/сущности в lxml-ветке (`validation.py`).** `validate_bytes`
   разбирает через `etree.XMLParser(resolve_entities=False, no_network=True,
   load_dtd=False)`; после разбора DTD (`docinfo.doctype` / `internalDTD` /
   `externalDTD`) запрещается понятной ошибкой до XSD. libxml2 обрывает
   «XML-бомбу» сам (`Maximum entity amplification factor exceeded`) — этот
   `XMLSyntaxError` переводится в текст про запрет сущностей. XSD-схема
   читается прежним путём (`etree.parse`, без изменений).
4. **Проверки (`test_etrn_security.py`, 15 passed).** «Billion laughs»
   (10^10 «lol» при разворачивании) — отказ обоих входов быстрее 1 с, без
   разворачивания; DTD без сущностей и объявление внутренней сущности —
   отказ обоих входов; XXE `file://` — отказ, маркер файла не попал в
   ошибки/результат; XXE `http://` — отказ, локальный HTTP-сервер не
   получил ни одного запроса, маркер не утёк; файл сверх лимита — отказ до
   вызова парсеров (они подменены ловушкой), сообщение содержит размер и
   лимит; точная граница лимита допустима, +1 байт — отказ; сервис
   `load_incoming_file` отклоняет сверх лимита до `parse_title`.
   Положительные: комплекты оператора **16, 21, 25** (все три на месте)
   разбираются `parse_title` и проходят `validate_bytes`; эталонный Т1
   Контура и наш сгенерированный файл проходят оба входа.
5. **Проверки после правок.** `tests/unit/etrn` — **196 passed**
   (181 + 15, 1,94 с); `tests/unit/services/test_etrn_incoming.py` +
   `test_etrn_generation.py` — **33 passed** (0,72 с);
   `tests/test_tests_layout.py` — **596 passed** (593 + 3 новых
   параметризованных кейса на новый файл: компиляция, запрет Qt-импорта,
   запрет `isolated_db`; 3:49); полный `tests/unit` — **3 877 passed /
   6 skipped** (4:28, 17 warnings); golden — **5 passed** (3,36 с);
   `tests/unit/contracts` — **874 passed** (2:41); e2e
   `test_generate_docx_renders_all_templates` — **3 passed**; ruff — **0**.
   До правок: `tests/unit/etrn` — 181 passed, сервисы — 33 passed, ruff 0;
   метрики до/после: M1 `ui/etrn_dialog.py` **1 566**, `generator.py`
   **1 036**, M2 **30 / 110**, M3 **7 + 19**, M5 **0**, M6 **67,3 %** — без
   изменений. Тест-файлов **273** (unit **130**), тест-функций **5 651**
   (+12), parametrize **345** (+2).
6. **Стоп-правило не сработало:** комплекты оператора 16, 21, 25
   разбираются; обычные эталонные и сгенерированные файлы проходят;
   защита ради прохождения тестов не ослаблялась. Этап 3 не закрыт:
   впереди S3.2–S3.4 и живая приёмка оператором входящих файлов после
   S3.4; живые приёмки этапов 1 и 2 по-прежнему не проводились.
7. **Замечания.** (а) `services/etrn/incoming.py` изменён точечно (см.
   выше) — вне перечня файлов плана, по допуску промпта S3.1.
   (б) Комментарий в `requirements.txt` «До S3.1 код его не импортирует»
   теперь устарел; файл в S3.1 не менялся. (в) Новый файл даёт +3
   параметризованных теста в `test_tests_layout.py` (596 вместо 593) — это
   не подгонка и не регрессия.

**S3.2. SQL-идентификаторы — ЗАКРЫТ 18.12.2026.**
Вход — HEAD `104fc2d` (S3.1: XML 20 МБ, defusedxml, безопасный lxml;
golden 5 passed, contracts 874 passed, полный `tests/unit` 3 877 passed /
6 skipped; `git status -sb` — `## main...origin/main`, прежние untracked
`_artifacts/`, `config/table_import_layouts.json`, `docs/video_materials/`
не трогались; запущенных `pythonw.exe ... main.py` нет).

Файлы: `db/schema.py`, `db/fts.py`, `db/migrations.py`,
`db/crud/addresses.py`, `agent_history.py`, `agent_memory.py`,
`analytics.py`, `api_usage.py`, `contracts.py`, `counterparties.py`,
`drivers.py`, `knowledge.py`, `legal_metadata.py`, `organizations.py`,
`search.py`; новый `tests/unit/utils/test_sql_identifiers.py` (**55 passed**),
`tests/test_tests_layout.py` (unit 130 → 131), `docs/PLAN_A.md`,
`docs/STATE.md`. `db/write_access.py`, `db/database.py`, `db/connection.py`,
`db/query_logging.py`, `db/salons.py`, `db/startup_checks.py`,
`db/legal_metadata.db`, golden-файлы, шаблоны, `core/*`, `services/*`,
`ui/*`, `tools/make_*.py` и приватная часть не менялись; новых зависимостей
нет.

1. **Хелпер (`db/schema.py`).** Публичный `quote_ident(name)` с русским
   докстрингом; явные белые списки: `SQL_TABLES` (29), `SQL_COLUMNS` (177),
   `SQL_INDEXES` (35), `SQL_ALIASES` (7). Допускаются только точные имена
   из списка (регистр учитывается) и квалифицированное `alias.column` —
   каждая часть проверяется отдельно. Возвращается `"имя"` или
   `"alias"."column"`. Для `None`, пустой строки, нестрокового значения,
   неизвестного имени, другого регистра, пробелов, кавычек, `;`, комментариев
   и прочих попыток инъекции — `ValueError` с понятным текстом
   «Недопустимый SQL-идентификатор», без тихой подстановки.
2. **FTS (`db/fts.py`).** Имена FTS-таблиц (`FTS_TABLES`), источников,
   колонок и `META_TABLE` проходят `quote_ident` в DML (`SELECT`/`INSERT`,
   `delete`/`rebuild`, синхронизация). Внешние `fts_name`/`source` сначала
   проверяются прежними проверками участия в `FTS_TABLES`, поэтому контракт
   «неизвестный индекс → False/0» сохранён.
3. **Миграции и DDL (`db/migrations.py`, `db/schema.py`, `db/fts.py`,
   `db/crud/agent_history.py`, `agent_memory.py`, `api_usage.py`).** Все
   динамические имена в `ALTER TABLE ... ADD COLUMN`, `UPDATE ... SET
   is_deleted`, `PRAGMA table_info(...)`, `CREATE INDEX` проверяются
   хелпером. Чтобы не изменить текст `sqlite_master.sql` (его SHA-256
   закреплён снимком схемы), для DDL используется `_legacy_ddl_ident` /
   `_create_index_ddl`: они вызывают `quote_ident` для каждой части и
   возвращают прежнее написание без кавычек; `CREATE INDEX` в
   `agent_history`/`agent_memory` стали статическими литералами. Для
   `api_usage` разбивка по `model`/`operation` — два статических `SELECT`
   вместо f-строки с именем колонки. Схема и смысл миграций не изменены:
   `test_schema_matches_snapshot` и `test_schema_tables_and_columns` зелёные.
4. **CRUD.** `quote_ident` применён к `assignments`/`columns`/`fields` из
   `ENRICH_COLUMNS`, `SALON_COLUMNS`, `_ADDRESS_ROW_COLUMNS`,
   `COUNTERPARTY_FIELDS`, `HEADER_FIELDS`, `CONTRACT_SEARCH_FIELDS`,
   `CONTRACT_JOURNAL_FIELDS`, `DOCUMENT_FIELDS`, `fts_fields`,
   `_active_link_sql(prefix)` и к именам таблиц/индексов, выбранным внутри
   `organizations.py` и `search.py`. В `search.py` имена колонок для
   `core.fuzzy.search_levels` проходят `quote_ident` на границе БД (сам
   `core.fuzzy` не менялся). В `analytics.py` все выражения каталога
   `FIELD_CATALOG`, `Entity.source/id_column/label_expression/name_column/
   soft_delete`, подзапросы контрагента и разбивки собраны через
   `quote_ident`; оператор `sum/avg/max/min/count` и `FILTER_OPERATORS`
   по-прежнему берутся только из белых словарей. Значения везде передаются
   `?`-плейсхолдерами; число `?` (`placeholders`) — не идентификатор.
5. **Инвентаризация «источник имени → где используется → константа или
   внешние данные»:**

   | Источник имени | Где используется | Откуда имя |
   |---|---|---|
   | `FTS_TABLES` (ключи, `source`, колонки), `META_TABLE`, `FTS_TABLE` | `db/fts.py`, `db/crud/knowledge.py`: FTS DDL/DML | константы; `fts_name` — параметр с прежней проверкой членства |
   | Кортежи колонок/типов в `run`, `SOFT_DELETE_TABLES`, `("customers", "carriers")` | `db/migrations.py`: `ALTER TABLE`, `UPDATE` | внутренние константы |
   | `INDEXES` (имя, цель), аргумент `table` у `_column_exists` | `db/schema.py`: `CREATE INDEX`, `PRAGMA table_info` | константы; `table` — только из констант вызовов |
   | `ENRICH_COLUMNS`/`SALON_COLUMNS`, ключи `payload`; `_ADDRESS_ROW_COLUMNS` | `db/crud/addresses.py`: `UPDATE SET`, `SELECT` | константы + фильтр ключей по белым кортежам |
   | `COUNTERPARTY_FIELDS` | `db/crud/counterparties.py`: `INSERT`, `UPDATE SET` | константа |
   | `HEADER_FIELDS`, `CONTRACT_SEARCH_FIELDS`, `CONTRACT_JOURNAL_FIELDS`, поля очистки дублей | `db/crud/contracts.py`: `UPDATE SET`, `SELECT`, `ORDER BY` | константы/литералы |
   | `FIELD_CATALOG`, `Entity.*` (`source`, `id_column`, выражение подписи, `name_column`, `soft_delete`), подзапросы контрагента и группировки | `db/crud/analytics.py`: `SELECT`, `WHERE`, `GROUP BY`, `ORDER BY`, `COUNT/SUM/AVG/MAX/MIN` | константы, выбранные по ключу из белого списка; `OPERATIONS`/`FILTER_OPERATORS` — белые словари |
   | `DOCUMENT_FIELDS` / ключи `values` | `db/crud/legal_metadata.py`: `INSERT ... ON CONFLICT DO UPDATE` | константа |
   | `fts_fields`, `is_carrier` → `carriers`/`customers`, `fts_carriers`/`fts_customers` | `db/crud/organizations.py`: `SELECT`, `UPDATE` | константы и внутренний bool |
   | `prefix` в `_active_link_sql` (`""`, `"dc."`), `ACTIVE_LINK_SQL` | `db/crud/drivers.py`: `WHERE` связи | внутренние вызовы/константа; `prefix` — не внешние данные |
   | `columns` в `search_by_levels` (`d.full_name`, `full_name`, `short_name`) | `db/crud/search.py` → `core.fuzzy` → SQL `LIKE` | константы вызовов; на границе БД теперь `quote_ident` |
   | `column` в `grouped()` | `db/crud/api_usage.py`: `GROUP BY` | было `"model"`/`"operation"`; заменено двумя статическими SQL, динамического имени нет |
   | `placeholders` (`?`), `conditions` из строковых шаблонов | `addresses.py`, `agent_memory.py`, `vehicle_sizes.py`, `vehicle_tech.py`, `drivers.py`, `organizations.py`, `knowledge.py` | только генерация `?`/`OR`/`AND` по длине или по фиксированному шаблону; значения — параметры |

6. **Тесты (`tests/unit/utils/test_sql_identifiers.py`, 55 passed; 9 тест-функций).**
   Допустимые таблицы/колонки/индексы/квалифицированные имена; полный обход
   `SQL_TABLES | SQL_COLUMNS | SQL_INDEXES | SQL_ALIASES`; пустые/пробельные,
   `None`/нестроковые и неизвестные имена; другой регистр; инъекции
   (`;`, кавычки, `--`, `/* */`, `OR 1=1`, перевод строки, NUL), плохие
   квалифицированные имена — везде явный `ValueError`. Раскладка: unit
   130 → 131, `tests/test_tests_layout.py` — **599 passed** (596 + 3
   параметризованных кейса нового файла).
7. **Проверки до/после.** До правок: ruff 0; `tools/plan_a_metrics.py` —
   M1 `ui/etrn_dialog.py` 1 566, `core/contracts/perevozka/generator.py`
   1 036, M2 30 / 110, M3 7 + 19, M5 0, M6 67,3 %; `tests/integration/db`
   — **359 passed** (8:51). После: `tests/integration/db` — **359 passed**
   (8:21, без падений); новый файл — **55 passed** (0,50 с); полный
   `tests/unit` — **3 932 passed / 6 skipped** (4:39, 17 warnings);
   `tests/test_tests_layout.py` — **599 passed** (3:00); golden —
   **5 passed** (3,70 с); `tests/unit/contracts` — **874 passed** (3:06);
   e2e `test_generate_docx_renders_all_templates` — **3 passed** (3,56 с);
   ruff — **0**. Дополнительно: `tests/integration/services/
   test_agent_analytics_tools.py` — **71 passed** (1:30);
   `tests/integration/services/test_rag.py` + `test_legal_indexer.py` —
   **92 passed** (32,35 с). Схема-снимок и миграции применяются; стоп-правило
   не сработало.
8. **Метрики после.** M1 1 566 / 1 036, M2 30 / 110, M3 7 + 19, M5 0,
   M6 **67,3 %** (4 813 / 7 151 аннотированных аргументов — +8 к прежним
   4 805 / 7 143, процент не изменился); тест-файлов **274** (unit 131),
   тест-функций **5 660** (+9), `parametrize` **352** (+7); строк `db` по
   `plan_a_metrics.py` 11 905 → 12 185 (новый код хелпера и проверок).
   **Замечания.** (а) Для DDL сохранён прежний текст `sqlite_master.sql`,
   иначе ломается закреплённый SHA-256 снимка; поэтому там не кавычки, а
   проверка белым списком (`_legacy_ddl_ident`, `_create_index_ddl`).
   (б) `db/write_access.py` с `PROBE_TABLE` не менялся — вне списка файлов
   S3.2. (в) Этап 3 не закрыт: впереди S3.3 «Кодировки», S3.4 «HTTP-клиент»
   и живая приёмка оператором входящих файлов; живые приёмки этапов 1 и 2
   не проводились. (г) S3.3 в этой сессии не начинался.

**S3.3. Кодировки — ЗАКРЫТ 18.12.2026.**
Вход — HEAD `4f3bb0ac4dddb0d0cec82553ccdac2acfef2ac85` (S3.2: SQL-идентификаторы;
unit 3 932 / 6 skipped, golden 5, contracts 874, e2e 3). `git status -sb` до
правок — `## main...origin/main`; прежние untracked `_artifacts/`,
`config/table_import_layouts.json`, `docs/video_materials/` не трогались;
запущенных `pythonw.exe ... main.py` нет. Сергей дал отдельную команду на S3.3;
этап 3 не закрыт.

Файлы изменены (35): `core/diagnostics.py`, `core/draft_store.py`,
`core/legal_indexer.py`, `core/legal_parser.py`, `core/qt_crash_handler.py`,
`core/settings_service.py`, `design/render_button_mockups.py`,
`design/render_style_mockups.py`, `design/render_theme_mockups.py`,
`design/validate_themes.py`, `services/agent/core/prompt.py`,
`services/agent/tools/tutorial.py`, `services/etrn/model_specs.py`,
`services/etrn/profile.py`, `tests/integration/tools/test_legal_docs_pre2011.py`,
`tests/test_tests_layout.py`, `tests/ui/agent_widget/test_agent_dialogs.py`,
`tests/ui/agent_widget/test_ui_agent_settings_scroll.py`,
`tests/ui/test_ui_model_specs_dialog.py`, `tests/unit/agent/test_agent_settings.py`,
`tests/unit/services/test_etrn_model_specs.py`, `tools/agent_exit_check/exit_min.py`,
`tools/agent_exit_check/exit_with_agent.py`, `tools/download_legal_pre2011.py`,
`tools/etrn_audit.py`, `tools/etrn_conformance.py`, `tools/etrn_fields_map.py`,
`tools/night_run.py`, `tools/night_stress_test.py`,
`tools/steps20_check/live_check_steps.py`,
`tools/steps20_check/probe_limit_answer.py`, `tools/stress_test_agent.py`,
`ui/layout_dialog.py`, `ui/legal_base_dialog.py`, `ui/model_specs_dialog.py`.
Файлы созданы: `tests/unit/utils/test_file_encoding.py` (8 тестов). Документы:
`docs/PLAN_A.md`, `docs/STATE.md`. Приватная часть, БД/схема, шаблоны, golden,
`core/contracts/*`, `tools/make_*.py`, `requirements.txt`, `AGENTS.md` не
менялись; новых зависимостей нет.

1. **Замер до правок.** В 624 отслеживаемых `*.py` — 99 вызовов семейства
   `open`: 69 текстовых файловых (`open`, `Path.open`, `os.fdopen`) уже с
   явным `encoding` (62 из них — без явного `errors`, в 34 файлах; из них 22
   вызова в 13 файлах рабочего кода) и 30 без `encoding`. Все 30 без
   `encoding` — не текст: 19 файловых бинарных (`open(..., "rb"/"wb")` — 17
   встроенных + 2 `Path.open`) и 11 чужих API (`Image.open` — 7,
   `archive.open` — 2, `os.open` — 1, `urllib` `opener.open` — 1). Текстовых
   `open()` без `encoding` по факту замера **0**, а не ~50 из ранней оценки
   плана; план требует список по замеру, поэтому он и зафиксирован фактом.
2. **Что изменено.** Всем 62 текстовым вызовам без явной политики добавлен
   `errors="strict"` (в 13 файлах продукта — 22 вызова, в 21 файле
   `tools`/`design`/`tests` — 40). Итого все 69 текстовых файловых вызовов в
   34 файлах имеют и `encoding`, и `errors`; существующие явные
   `errors="replace"`/`"strict"` не менялись. Режимы и кодировки не менялись:
   UTF-8 (где нужен BOM — `utf-8-sig`), внешние — по прежней эвристике. Ни один
   бинарный вызов не получил `encoding`/`errors`; 19 бинарных и 11 чужих API
   оставлены без `encoding`.
3. **Инвентаризация (источник/файл → где → текст или бинарник → что делаем):**

   | Источник / файл (строки) | Где читается/пишется | Режим | Что делаем |
   |---|---|---|---|
   | `core/diagnostics.py:456`, `core/draft_store.py:131,159`, `core/legal_indexer.py:756,1128`, `core/legal_parser.py:311,562,571,575,591,595,651,1434`, `core/qt_crash_handler.py:134`, `core/settings_service.py:280,440` | настройки, черновик, отчёт/индекс, правовые тексты, faulthandler | текст, UTF-8 | 12 без явного `errors` — добавлен `strict`; 4 уже с явным `strict`/`replace` оставлены |
   | `services/agent/core/prompt.py:72`, `services/agent/tools/tutorial.py:166`, `services/etrn/model_specs.py:333`, `services/etrn/profile.py:178,250` | промпт, обучение, встроенный CSV, профиль ЭТрН | текст, `utf-8`/`utf-8-sig` | добавлен `errors="strict"` (5 вызовов) |
   | `ui/layout_dialog.py:416,433`, `ui/legal_base_dialog.py:409`, `ui/model_specs_dialog.py:306,333` | раскладка, просмотр правового текста, экспорт/импорт CSV моделей | текст, `utf-8`/`utf-8-sig`; CSV — `utf-8-sig`→`cp1251` | добавлен `errors="strict"` (5 вызовов); внешний cp1251 CSV не тронут |
   | `design/render_button_mockups.py:1203,1294,1343,1347`, `design/render_style_mockups.py:1051,1084,1133,1136`, `design/render_theme_mockups.py:888,931,1000,1074,1077`, `design/validate_themes.py:260` | QSS/HTML/JSON/отчёты макетов | текст, UTF-8 | добавлен `errors="strict"` (14 вызовов) |
   | `tools/agent_exit_check/exit_min.py:28`, `exit_with_agent.py:55`, `tools/download_legal_pre2011.py:189`, `tools/etrn_audit.py:334`, `tools/etrn_conformance.py:217`, `tools/etrn_fields_map.py:370`, `tools/night_run.py:656,738,740,767`, `tools/night_stress_test.py:167`, `tools/steps20_check/live_check_steps.py:97`, `probe_limit_answer.py:54`, `tools/stress_test_agent.py:516,526` | журналы/отчёты/выгрузки служебных прогонов | текст, UTF-8 | добавлен `errors="strict"` (15 вызовов) |
   | `tests/integration/tools/test_legal_docs_pre2011.py:94,252,270,287`, `tests/ui/agent_widget/test_agent_dialogs.py:251`, `test_ui_agent_settings_scroll.py:201,224,234`, `tests/ui/test_ui_model_specs_dialog.py:90,147`, `tests/unit/agent/test_agent_settings.py:89,196`, `tests/unit/services/test_etrn_model_specs.py:82,116` | чтение тестовых/рабочих JSON, CSV в тестах | текст, UTF-8/UTF-8-sig | добавлен `errors="strict"` (11 вызовов) |
   | `services/requisites/text_source.py:175-187` (вне счёта `open`: `read_bytes`+`decode`) | внешний TXT реквизитов оператора | текст; UTF-8-sig/UTF-8/cp1251 | не меняли: BOM снимает `utf-8-sig`, затем строгий UTF-8, затем cp1251; тесты на cp1251/BOM/неизвестную кодировку |
   | `core/legal_parser.py:562,591,575,595` | внешние HTML/TXT/RTF правовой базы | текст; UTF-8→cp1251, для RTF — объявленная/резервная | эвристика прежняя; добавлен явный `errors`, где его не было; существующий cp1251-тест зелёный |
   | `core/diagnostics.py:535`, `core/legal_parser.py:262,629,885`, `services/etrn/generation.py:239`, `services/etrn/incoming.py:118`, `services/recognition/reader.py:376`, `tests/ui/test_ui_etrn_dialog.py:601,1473,1792,3144,3155`, `tests/unit/services/test_etrn_generation.py:231`, `tools/doc_structure.py:76`, `tools/etrn_conformance.py:54`, `tools/etrn_fields_map.py:320`, `tools/export_seed_db.py:123`, `tools/night_run.py:488`, `tools/steps20_check/live_check_steps.py:114` | хвост лога, checksum, ZIP/XML/фото, запись XML | бинарный `rb`/`wb` | **не трогали**: `encoding`/`errors` не добавляли (19 вызовов) |
   | `core/contracts/base/output_file.py:109` (`os.open`), `infrastructure/api/fns_inn.py:132` (urllib), `core/legal_parser.py:629` и `services/recognition/reader.py:376` (`archive.open`), `services/recognition/reader.py:131`, `tests/unit/tools/test_synthetic_docs_regression.py:381`, `tools/make_app_icon.py:51,59`, `tools/make_doc_templates.py:650`, `tools/run_regression.py:244`, `tools/synthetic_stress.py:640` (`Image.open`) | низкоуровневый дискриптор, HTTP, члены ZIP, изображения | не текстовый файловый `open` | не относятся к политике `encoding`; оставлены как есть (11 вызовов) |

4. **Внешние файлы и cp1251.** Логика чтения внешних TXT реквизитов
   (`services/requisites/text_source.py::_read_plain_text`) сохранена: байты
   читаются, затем пробуются `utf-8-sig` (BOM), `utf-8`, `cp1251`; декодер
   strict, при неизвестной кодировке — `RequisitesFileError`. CSV
   `ui/model_specs_dialog.py::_read_csv` по-прежнему пробует `utf-8-sig`, затем
   `cp1251` (теперь с явным `errors="strict"`). HTML/TXT правовой базы —
   прежний порядок UTF-8→cp1251; RTF — прежний `_rtf_encoding`/резервный
   `replace` для RTF-байтов. Стоп-сценарий не сработал: cp1251-файлы
   оператора (реквизиты TXT, CSV моделей, HTML правовой базы) читаются;
   новые тесты — `test_external_txt_cp1251_is_still_read`,
   `test_external_txt_utf8_bom_is_read_without_bom`,
   `test_external_txt_unknown_encoding_raises_explicit_error`,
   `test_import_csv_cp1251` (UI).
5. **Тесты.** Новый `tests/unit/utils/test_file_encoding.py` — **8 passed**:
   страж всех текстовых `open()` рабочего кода (encoding+errors) и всего
   проекта (encoding+errors), запрет encoding/errors на бинарных режимах,
   проверка самого стража на синтетическом AST; русский текст
   `SettingsService` в UTF-8 (запись/чтение); cp1251-байты во внутреннем
   JSON дают `UnicodeDecodeError`; внешние TXT: cp1251, UTF-8 с BOM без
   BOM-символа, неизвестная кодировка → `RequisitesFileError`. В
   `tests/ui/test_ui_model_specs_dialog.py` добавлен `test_import_csv_cp1251`:
   файл — **13 passed**. Раскладка: unit 131 → **132**,
   `tests/test_tests_layout.py` — **602 passed** (599 + 3 параметризованных
   кейса нового файла: компиляция, запрет Qt-импорта, запрет `isolated_db`).
6. **Проверки до/после.** До: ruff 0; `tools/plan_a_metrics.py` — M1
   `ui/etrn_dialog.py` 1 566, `core/contracts/perevozka/generator.py` 1 036,
   M2 30 / 110, M3 7 + 19, M5 0, M6 67,3 % (4 813 / 7 151); `tests/unit` —
   **3 932 passed / 6 skipped** (4:17), `tests/test_tests_layout.py` — **599
   passed** (2:56), golden — **5 passed** (3,62 с), `tests/unit/contracts` —
   **874 passed** (2:57), e2e — **3 passed** (2,69 с). После: `tests/unit` —
   **3 940 passed / 6 skipped** (5:00, 17 warnings), раскладка — **602
   passed** (1:41), golden — **5 passed** (3,58 с), contracts — **874 passed**
   (2:36), e2e — **3 passed** (2,72 с), ruff — **0**. Дополнительно:
   `tests/integration/tools/test_legal_docs_pre2011.py` +
   `tests/integration/services/test_legal_indexer.py` + `test_rag.py` —
   **114 passed** (57,19 с); точечно UI изменённых диалогов — **33 passed**
   (26,84 с, 84 deselected).
7. **Метрики после.** M1 1 566 / 1 036, M2 30 / 110, M3 7 + 19, M5 0,
   M6 **67,3 %** (4 813 / 7 151 — без изменений); тест-файлов **275**
   (unit **132**), тест-функций **5 669** (+9: 8 unit + 1 UI), `parametrize`
   **352**; строки кода не изменились (`services` 27 665, итого 114 174, `db` 12 185). Остальные ключевые метрики совпали с базовыми.
8. **Замечания / стоп-правило.** Стоп-правило не сработало: golden 5,
   contracts 874, e2e 3, cp1251-сценарии зелёные; поведение не менялось
   (добавленные `errors="strict"` повторяют прежнее значение по умолчанию).
   Оценка плана «~50 мест без encoding» не подтвердилась: по AST их 30, все
   бинарные/чужие API; фактическая работа шага — явная политика ошибок (62
   текстовых вызова) и страж. Внешние эвристики не унифицировались и не
   переписывались. Этап 3 не закрыт: впереди S3.4 «HTTP-клиент» и живая
   приёмка оператором входящих файлов после S3.4; живые приёмки этапов 1 и 2
   не проводились. S3.4 в этой сессии не начинался.

**S3.4. HTTP-клиент — ЗАКРЫТ 19.12.2026.**
Вход — HEAD `60770240d2dc5946173fd2d3a90ae2cb6ce998f1` (S3.3: кодировки;
unit 3 940 / 6 skipped, golden 5, contracts 874, e2e 3). `git status -sb` до
правок — `## main...origin/main`; прежние untracked `_artifacts/`,
`config/table_import_layouts.json`, `docs/video_materials/` не трогались;
запущенных `pythonw.exe ... main.py` нет. Сергей дал отдельную команду на
S3.4; этап 3 не закрыт; S4.1 не начинался.

Файлы изменены (18): `infrastructure/api/gigachat.py`,
`infrastructure/api/dadata.py`, `tests/integration/infrastructure/test_dadata_failure_safety.py`,
`tests/integration/infrastructure/test_logging_config.py`,
`tests/integration/services/test_gigachat_salon_lookup.py`,
`tests/ui/windows/test_document_import.py`, `tests/test_tests_layout.py`,
`tests/unit/agent/test_agent_complete_chat.py`,
`tests/unit/agent/test_agent_tool_calls.py`, `tests/unit/core/test_dadata_client.py`,
`tests/unit/core/test_gigachat_answer_cleanup.py`,
`tests/unit/core/test_gigachat_usage.py`,
`tests/unit/core/test_import_interruptible_pause.py`,
`tests/unit/core/test_pseudonymizer.py`,
`tests/unit/core/test_series_number_split.py`,
`tests/unit/infrastructure/test_gigachat_key_format.py`, `docs/PLAN_A.md`,
`docs/STATE.md`. Файлы созданы (2): `infrastructure/api/http.py`,
`tests/unit/infrastructure/test_http_client.py`. Приватная часть, БД/схема,
шаблоны, golden, `core/contracts/*`, `core/*`, `services/*`, `ui/*` (кроме
тестов), `tools/*`, `tools/make_*.py`, `requirements.txt`, `AGENTS.md` не
менялись; новых зависимостей нет. `requests 2.34.2`, `urllib3 2.7.0`.

1. **Замер и инвентаризация HTTP-вызовов.** До правок: в
   `infrastructure/api/gigachat.py` — 4 прямых `requests.post`: токен
   (`_get_token`, `timeout=30`), Vision-запросы (`recognize_image.request`:
   `timeout=(15, min(self.timeout, 90))`, 3 попытки для 401/смены модели),
   `complete_chat` и `recognize_text` (`timeout=self.timeout`; ручные повторы
   429/500/502/503/504/Timeout/ConnectionError, обновление токена при 401);
   в `infrastructure/api/dadata.py` — 1 прямой `requests.post` в `_post`
   (`timeout=self.timeout`, по умолчанию 10 с). Все 5 переведены на
   `HttpClient`; других HTTP-вызовов в этих двух клиентах нет.
2. **Новый `infrastructure/api/http.py`.** Константы единых таймаутов:
   `DEFAULT_CONNECT_TIMEOUT=15.0`, `AUTH_TIMEOUT=30`, `DADATA_TIMEOUT=10`,
   `GIGACHAT_TIMEOUT=300`, `VISION_MAX_READ_TIMEOUT=90`; функция
   `request_timeout(read, connect=15)` возвращает пару
   `(min(connect, read), read)`. `create_session()` создаёт `requests.Session`
   и монтирует `HTTPAdapter(max_retries=Retry(...))` на `https://` и `http://`.
   `HttpClient` держит один Session на клиента, сам подставляет таймаут и
   `verify`, прокидывает `Session.post` и пишет служебный DEBUG через один
   логгер `core.http_client` (хост+путь, статус, время; без query, заголовков,
   тел, ключей и ПДн). Прежние логгеры `core.gigachat_client` и
   `core.dadata_client` не менялись. Политика `make_retry()` по умолчанию:
   `total=3, connect=3, status=3, read=0, other=0`, `allowed_methods={"POST"}`,
   `status_forcelist=(429, 500, 502, 503, 504)`, `backoff_factor=0.5`,
   `raise_on_status=False`, `respect_retry_after_header=False`; после
   исчерпания 429/5xx последний ответ возвращается вызывающему слою для
   прежнего понятного текста. Таймаут чтения не повторяется: POST уже мог
   дойти до сервера, а `Timeout` должен остаться `Timeout`.
3. **Клиенты.** `gigachat.py`: `self._http = HttpClient(timeout=timeout,
   verify=self._verify(), retry=make_retry(total=0))`; `timeout` по умолчанию
   — `GIGACHAT_TIMEOUT`. Транспортный `Retry` для GigaChat явно выключен
   (`total=0`, пустые `allowed_methods`/`status_forcelist`): иначе он удвоил
   бы существующие попытки и сломал бы прерываемую отменой паузу 1→2→4 с,
   обновление токена при 401 и смену Vision-модели при 422. Старый цикл
   повторов сохранён. Таймауты вызовов: токен — `(15, 30)`, Vision —
   `(15, min(self.timeout, 90))`, `complete_chat`/`recognize_text` —
   `(15, self.timeout)` (по умолчанию чтение 300 с осталось; установка
   соединения ограничена 15 с вместо прежних 300). `dadata.py`:
   `self._http = HttpClient(timeout=timeout)`, `_post` вызывает
   `self._http.post(..., timeout=self.timeout)`; по умолчанию `(10, 10)`
   эквивалентно прежнему scalar 10. Публичные имена, тексты ошибок и разбор
   ответов не менялись.
4. **Тесты.** Новый `tests/unit/infrastructure/test_http_client.py` —
   **9 passed**: пары таймаутов; `HTTPAdapter(max_retries=Retry(...))` на
   обеих схемах, POST/статусы 429/500/502/503/504, `raise_on_status=False`,
   `read=0`; нулевая политика для GigaChat; разные Session у GigaChat/DaData;
   с замоканной Session — таймаут и verify по умолчанию/переопределение,
   возврат 429/500 вызывающему слою, проброс `ReadTimeout` без подмены,
   один логгер и отсутствие секрета/ПДн в его сообщениях. В 13 существующих
   тест-файлах точки подмены транспорта перенесены с `requests.post` на
   `HttpClient.post`/`client._http.post`; проверяемые утверждения не
   менялись (в `test_dadata_client.py` добавлен только перевод строки в конце
   файла), тексты комментариев обновлены. Четырнадцатый изменённый
   тест-файл — `tests/test_tests_layout.py`: unit 132 → **133**, раскладка
   **605 passed** (602 + 3 параметризованных кейса нового файла).
5. **Проверки до/после.** До: ruff 0; `tests/unit` — **3 940 passed /
   6 skipped** (5:30), раскладка — **602 passed** (2:05), golden —
   **5 passed** (4,46 с), `tests/unit/contracts` — **874 passed** (3:14),
   e2e — **3 passed** (3,50 с); HTTP-зависимые integration/UI
   (`test_dadata_failure_safety.py`, `test_logging_config.py`,
   `test_gigachat_salon_lookup.py`, `test_agent_dadata_tools.py`,
   `test_document_import.py`, `test_gigachat_factory.py`) — **173 passed**
   (1:21). После: `tests/unit` — **3 949 passed / 6 skipped** (5:43,
   17 warnings), раскладка — **605 passed** (2:07), golden — **5 passed**
   (4,44 с), contracts — **874 passed** (3:15), e2e — **3 passed** (3,16 с),
   ruff — **0**; те же HTTP-зависимые integration/UI — **173 passed**
   (1:17); точечный unit по затронутым файлам — **419 passed** (7,27 с).
6. **Метрики после.** M1 `ui/etrn_dialog.py` **1 566**,
   `core/contracts/perevozka/generator.py` **1 036**, M2 **30 / 110**, M3
   **7 + 19**, M5 **0**, M6 **67,3 %** (4 827 / 7 169; было 4 813 / 7 151,
   +14 аннотаций при +18 аргументах — та же доля). Строк:
   `infrastructure` 4 110 → **4 329**, файлов слоя 8 → 9, итого
   114 174 → **114 393** (+219, весь прирост — новый `http.py`); остальные
   слои без изменений (`db` 12 185). Тест-файлов **276** (unit **133**),
   тест-функций **5 678** (+9), `parametrize` **352**, `@given` 0.
7. **Замечания / стоп-правило.** Стоп-правило не сработало: golden 5,
   contracts 874, e2e 3, HTTP-тесты 173 зелёные. Живые запросы GigaChat и
   DaData не выполнялись (сеть не трогалась); поведение проверено по
   замоканному транспорту. `Retry` применяется к DaData; в GigaChat сохранён
   собственный цикл повторов с отменой — это осознанно, чтобы не удваивать
   попытки. Единый connect-таймаут 15 с — новое ограничение для чата/агента
   и авторизации (раньше соединение делило общий 300/30 с); таймаут чтения
   не уменьшался. Живая проверка поведения внешних сервисов — отдельным
   шагом с оператором; этап 3 не закрыт: впереди живая приёмка оператором
   входящих файлов, живые приёмки этапов 1 и 2 не проводились.

**Живая приёмка этапа 3 — ПРОЙДЕНА 19.12.2026; этап 3 ЗАКРЫТ.**
Проверял: Сергей (оператор), в приложении. Сценарии и типы входящих файлов:
входящая ЭТрН — XML; распознавание документов; импорт таблицы Excel;
импорт реквизитов из файла. Результат: всё принято, замечаний нет;
дефектов не выявлено. ПДн в переписке и документах не приводились.
Приёмка оператором, автотестами не подменялась. S3.1–S3.4 закрыты ранее.
Код и тесты в этом шаге не менялись; полный pytest не повторялся,
последний полный прогон — 19.12.2026 (S3.4): `tests/unit` —
**3 949 passed / 6 skipped**, раскладка — **605 passed**, golden —
**5 passed**, contracts — **874 passed**, e2e — **3 passed**, ruff — **0**,
M6 — **67,3 %**. Новых тестов нет. S4.1 (этап 4) в этой сессии не
начинался. Живые приёмки этапов 1 (ЭТрН) и 2 (договоры перевозки) не
проводились — эта приёмка их не заменяет.

### Этап 4. Тесты (2–3 сессии)

**Статус: этап закрыт 23.12.2026 — S4.1, S4.2, S4.3 закрыты.**

**S4.1. Property-based.**
Файлы: новый `tests/property/`; модули: `core/utils/dates`,
`core/etrn/requisites`, `core/data/price_block`, `core/num_to_words`,
`core/utils/address_utils`.
Что: генераторы для дат, ИНН/ОГРН, чисел/НДС, сумм прописью, адресов;
инварианты, а не примеры.
Проверка: ≥ 150 кейсов; падения — только реальные дефекты.
Стоп: hypothesis находит дефект — фиксируем отдельным шагом, генератор не
подгоняем.

**S4.1 — ПРИОСТАНОВЛЕН 19.12.2026: Hypothesis нашёл дефекты; исправлены отдельным шагом S4.1-FIX.**
При первом заходе S4.1 черновые property-проверки нашли 5 расхождений
(D1 `resolve_rate` — валидная строка не перекрывала число: подпись 5 % и
расчёт по 22 %; D2 идемпотентность `split_salon_name`; D3 точный хвост без
запятой; D4 nan/inf в `price_block`/`num_to_words`; D5 `amount_to_words`
на 1 млрд). По стоп-правилу S4.1 не закрывался, прод-код не правился
(`_artifacts/s41/defect_report.md`, в git не идёт). Сергей дал команду
«Исправь, да» — выполнен отдельный S4.1-FIX 19.12.2026: исправлены
`core/data/price_block.py`, `core/num_to_words.py`,
`core/utils/address_utils.py` (+157 unit-кейсов в трёх существующих файлах
тестов). Полный `tests/unit` — **4 106 passed / 6 skipped** (было 3 949),
раскладка 605, golden 5, contracts 874, e2e 3, ruff 0, адресные integration
62 (полный integration/db 359 до финального guard), приватные 943;
M5 по-прежнему **0**. **S4.1 не закрыт**: `tests/property/`
ещё не создан, ≥150 property-кейсов не написано. Продолжение — по отдельной
команде Сергея.

**S4.1-FIX-2 (19.12.2026): дефекты продолжения S4.1 исправлены.**
Повод — стоп-правило S4.1 при продолжении после S4.1-FIX: property-зонды
нашли дефекты A (`split_salon_name` — смешанный хвост после `влд.` / `офис` /
`корп` / `стр` / `кв.` / `этаж` / `литер` терял адресный фрагмент) и B
(`requisites.digits_only` — `isdigit()` пропускал «²»: ложный КПП и
ValueError ИНН/ОГРН); замечание C (`resolve_rate(default="Без НДС")`) —
исправлено заодно. Правки: `_starts_with_address_marker` проверяет первое
слово по `_HOUSE_NUMBER_MARKERS`; `digits_only` — `isdecimal()`;
`resolve_rate` сохраняет метку `default`. +42 unit-кейса (unit 4 148 / 6
skipped, ruff 0; M5 = 0); S4.1 не закрыт — набор `tests/property/` впереди.

**S4.1 «Property-based» ЗАКРЫТ 19.12.2026.**
Создан слой `tests/property/` (5 файлов + `conftest.py`): 168 `@given` по
пяти модулям — `dates` 20, `requisites` 31, `price_block` 49, `num_to_words`
26, `address_utils` 42; M5 0 → **168** (цель ≥150). Профиль Hypothesis —
в `tests/property/conftest.py` (`deadline=None`, `max_examples=200`, база
примеров `tests/_tmp/_hypothesis_property`). `tests/test_tests_layout.py`
знает четыре слоя (`property` — 5 файлов, без подгрупп) — **613 passed**.
`tests/unit` + `tests/property` — **4 316 passed / 6 skipped**, `tests/property`
— **168 passed** (14,69 с), ruff 0. Прод-код не менялся; S4.2 впереди.

**S4.2. Порог покрытия и CI UI.**
Файлы: `.github/workflows/tests.yml`.
Что: `--cov-fail-under` для unit+integration (цель ≥ 80 %); **закрыть дыру
CI UI** — сейчас части запускают 1 600 из 1 995 тест-функций (19 файлов /
395 тестов не идут, включая 138 тестов окна ЭТрН; см. `PLAN_A_BASELINE.md`).
Проверка: CI прогоняет все файлы `tests/ui`; порог зелёный.
Стоп: если 80 % недостижимы без тестов на UI — порог ставится после этапа 1.

**S4.2 «Порог покрытия и CI UI» ЗАКРЫТ 20.12.2026.**
`.github/workflows/tests.yml`: `--cov-fail-under=80` для ОБЪЕДИНЁННОГО
покрытия unit+integration по `core/db/services/infrastructure` — unit
сохраняет данные артефактом `coverage-unit-data`, integration скачивает их,
дописывает свои через `--cov-append` и проверяет общий итог; область порога —
ровно 4 пакета M4 (`ui`/`main` измеряет UI-job). M4: **79,12 % → 80,82 %**
локально (26 909 statements, 5 162 непокрыто; +473 покрытых строк); в CI без
приватной части — **80,09 % → 80,34 %**. Цель ≥ 80 % на входе не достигалась
(79,12 %), порог не подгонялся: добавлены тесты на реальные пробелы —
`tests/unit/utils/test_json_text.py` (19 % → 100 %),
`tests/unit/core/test_security.py` (58 % → 100 %),
`tests/unit/agent/test_agent_tutorial.py` (27,5 % → 100 %),
`tests/integration/db/test_db_counterparties.py` (11,5 % → 100 %),
`tests/integration/db/test_db_legal_metadata.py` (67 % → 99 %).
CI UI: 8 частей покрывают все **99 файлов / 2 054 тест-функции** `tests/ui`
(0 пропущенных; было 20 файлов / 436 вне CI; добавлены `main_window_c` и
`root`), `-Parts` и junit синхронизированы. В unit-job добавлен
`tests/test_tests_layout.py`; ruff закреплён `0.16.8` (0.17.8 давал F402 в
`tools/powerful_e2e.py`). Страж — `tests/unit/tools/test_ci_ui_parts.py`
(6 тестов). Тест S7/Jolion перенесён из unit в integration (isolated_db) —
CI-unit больше не зависит от порядка/рабочей базы. Тест-файлов 282 → 288,
тест-функций 5 916 → 6 009 (+93), parametrize 372 → 374, `@given` 168;
M1–M3, M6 без изменений. Локально: unit+раскладка — 4 854 passed / 6 skipped,
integration — 1 457 passed + 1 падение таймингового FTS-теста под xdist
(одиночно passed); новые части `tests/ui` — 152 + 313 passed; ruff 0.
Первый CI-прогон (`50613731817`) вскрыл 8 падений в ранее не запускавшихся
файлах (7 UI + 1 integration; все тест-онли) — исправлены: DaData-клиент
подменяется целиком (без ключа конструктор падает), `picker_title("formika")`
без приватной части = «formika», `DEMO_TYPE` на CI = «perevozka», ручная
дата = `currentDate().addDays(1)`, путь БД не требует существования файла.
Второй прогон (`50615673491`): Ruff ✅, Unit ✅, UI ✅ (все 8 частей,
2 482 passed / 16 skipped), Integration ❌ — только FTS-тайминг (9,81 с
wall-clock; покрытие 80,34 % reached). Тест переведён на CPU-время
(`time.process_time`), пороги 10/5/3 с те же. Финальный прогон
(`50617087340`, `1abcb8b`) — ✅ success: Ruff ✅, Unit ✅, Integration ✅
(1 452 passed / 19 skipped, 69 с, 80,34 %), UI ✅ (8 частей — 2 482 passed /
16 skipped, 0 отказов), Build skipped. CI GitHub Actions — см.
`docs/STATE.md`.

**S4.3. Контрактные тесты вместо стражей внутренностей.**
Файлы: `tests/test_*_layout.py` (16 файлов), точечно тесты с
`monkeypatch.setattr(module, ...)`.
Что: стражи раскладки сокращаются до контракта публичного API.
Проверка: 16 → ≤ 6 файлов; поведение не менялось.
Стоп: тест охраняет реальный баг — оставляем, переносим в контрактные.

**S4.3 «Контрактные тесты вместо стражей внутренностей» ЗАКРЫТ 23.12.2026; этап 4 «Тесты» закрыт.**
Вход — HEAD `0a82941` (PROOFREAD-TEMPLATES; `## main...origin/main`; прежние
untracked не трогались). Аудит 16 файлов `test_*layout*.py`: **8 —
функциональные** (UI-LAYOUT: `tests/ui/test_ui_layout_apply.py` 23 теста,
`test_ui_layout_dialog.py` 18; вёрстка панели
`tests/ui/agent_widget/test_agent_panel_layout.py` 20; раскладки импорта
`tests/unit/services/test_table_import_layout_ai.py` 29,
`test_table_import_layouts.py` 12; OCR-раскладки
`tests/unit/core/test_document_layouts.py` 17; модель/команды UI-LAYOUT
`tests/unit/ui/test_layout_profile.py` 36, `test_layout_commands.py` 27) —
**не трогались**; **8 — стражи** раскладки/внутренностей (всего 200
`def test_` / 1 250 собранных тестов). Стражей стало **3** (≤ 6):
`tests/test_tests_layout.py` оставлен (структура набора тестов, идёт в CI);
пять unit-стражей (`tests/unit/core/test_core_layout.py`,
`tests/unit/services/test_services_layout.py`,
`tests/unit/infrastructure/test_infrastructure_layout.py`,
`tests/unit/contracts/test_contracts_base_layout.py`,
`tests/unit/agent/test_agent_layout.py`) заменены одним
`tests/unit/core/test_public_api_contract.py` (36 `def test_`, 256 collected);
два UI-стража (`tests/ui/main_window/test_ui_main_window_layout.py`,
`tests/ui/test_ui_layout_wiring.py`) — одним `tests/ui/test_public_contract.py`
(20, 42). Файлов `test_*layout*.py` — 9 (8 функциональных + `test_tests_layout.py`):
метрика «16 → ≤ 6» уточнена аудитом — считаются стражи.
В контракте осталось то, на что опираются внешний код, тесты и приватная
часть: 37 алиасов старых импортов ведут к тем же объектам модулей; публичные
имена из обоих путей — те же объекты (recognition 19 + infrastructure 14 +
base 4 + agent 14), реэкспорт `core` (23), `__all__`; имена логгеров (24
модуля), `APP_LOGGERS` и caplog; обратный порядок импорта в свежих процессах
(8 проб old/new + все `import`-инструкции + 5 «первых импортов»);
`core.contracts` — namespace-пакет и приватные генераторы; API
`BaseContractGenerator` (11 публичных методов, 19 хуков подклассов, 6
констант, classmethod/staticmethod, `_split_payment`, `default_output_dir`,
`postprocess_steps`); patchable `import_service`/`store.audit`; слова и промпт
агента; публичные имена `ui.main_window`, MRO и порядок 10 миксинов, сигналы,
`RecognitionTask`/`RecognitionSignals` из общего раннера, слабая ссылка
сигналов; реальное применение сохранённого профиля раскладки при сборке
`MainWindow` и `BaseContractWindow` (поведением) и `ui_layout` round-trip.
Одна AST-проверка — запрет `lambda`/`partial` в `connect` (реальный
нативный дефект 0xC0000005). Удалены проверки «где лежит файл», состава и
числа модулей пакета, докстрок, «домов» методов, `__module__`, сканы
исходников и список имён из git-истории.
Метрики: стражей 8 → 3 файла; `def test_` в стражах 200 → 83; collected
1 250 → 915; функциональные — 156 / 182 без изменений; тест-файлов 290 → 285
(unit 137 → 133, integration 47, ui 100 → 99, property 5, root 1),
`def test_` 6 035 → 5 918, parametrize 374 → 333, `@given` 168; EXPECTED_FILES
`{"unit": 133, "integration": 47, "ui": 99, "property": 5}`; 8 UI-частей
покрывают 99/99 файлов (новый UI-контракт — в части `root`). Прогоны: до —
unit+раскладка 4 873 / 6 skipped, integration 1 472 passed / **2 failed**,
UI 8 частей 2 505 passed, ruff 0; после — unit+раскладка **4 687 / 6 skipped**,
integration **1 472 passed / 2 failed** (прежние), UI 8 частей **2 356 passed**,
ruff **0**, целевой прогон **935 passed**. Два падения integration —
pre-existing на `main`: `tests/integration/db/test_db_facade.py::
test_schema_matches_snapshot` и `::test_schema_tables_and_columns` (CIS-PASSPORT.2
добавил 3 колонки в `drivers`, снимок схемы не обновлён; `drivers: 23 vs 20`) —
не S4.3, отдельный шаг. Прод-код (кроме ссылок на тесты в докстроке/комментариях),
шаблоны, golden, БД, зависимости не менялись; `tools/make_*.py` не запускались.
CI после push не проверялся; живые приёмки — за Сергеем.

### Этап 5. Типизация (3–5 сессий)

**S5.1. mypy baseline.**
Файлы: `pyproject.toml` (`[tool.mypy]`), CI job.
Что: `core` — строго по новым модулям, остальное — только новые аннотации;
список ошибок зафиксирован, «не расти».
Проверка: `mypy core` — 0 ошибок; `services` — счётчик не растёт.
Стоп: ошибок в `core` больше 50 → сначала механические замены (S5.3).

**S5.1 «mypy baseline» ЗАКРЫТ 23.12.2026.**
Вход — HEAD `fc99cf46db1a1768150d9890b350d1f6c080c636` (PLAN-A S4.3;
`## main...origin/main`; прежние untracked не трогались). Замер «до»:
`python -m mypy core` — **42 ошибки в 17 файлах** (78 файлов); `python -m mypy`
(core + main.py) — **43 в 18** (79); `python -m mypy services` — **16 в 6**
(41); шесть слоёв одной командой (core, main.py, services, db, infrastructure,
ui) — **703 в 96** (250 файлов): core 42, main 1, services 16, db 45,
infrastructure 12, ui 587. Коды 42 ошибок core: arg-type 14, var-annotated 8,
assignment 5, attr-defined 4, operator 4, return-value 3, union-attr 2,
name-defined 1, no-redef 1.
Исправлено **43 ошибки** (42 core + 1 main.py) только аннотациями, локальными
именами переменных и сужением типов — логика не менялась. Основное:
`core/import_entities.py` — атрибут `FieldValue.field` затенял
`dataclasses.field` (алиас `dataclass_field`), аннотации `OrderedDict`/`dict`
и ключ `grouped` — `int`; `core/pseudonymizer.py` — `tail is not None and
_accept_tail(tail)` в двух местах (сужение `_Candidate | None`);
`core/mirror.py` — `target_profiles()` уточнён до трёхуровневой карты
(тип цели → вкладка → поле → `FieldProfile`), аннотации `source`,
`profiles`, `tab_profiles`, локальная `link_value`; `core/api_usage.py` —
возвращаемый тип подписчика `Any` вместо `None` (значение не используется;
это сняло единственную ошибку `main.py`); `core/etrn/parser.py` — локальный
узел телефона, `_vehicle` и `signer` → `Dict[str, Any]`;
`core/contracts/base/postprocess.py` — импорт `BaseContractGenerator` только
под `TYPE_CHECKING`; `core/qt_crash_handler.py` — `_state: Dict[str, Any]`
и пропуск потока с `ident is None`; плюс точечные аннотации/локальные имена в
`core/utils/fuzzy.py`, `core/utils/text_truncate.py`,
`core/contracts/ru_morphology.py`, `core/contracts/registry.py`,
`core/contracts/paths.py`, `core/contracts/perevozka/fields.py`,
`core/contracts/perevozka/generator.py` (`hidden_ids: set[int]`, `cast`),
`core/etrn/participants.py`, `core/etrn/requisites.py`, `core/etrn/t1.py`,
`core/prompts/__init__.py`, `core/security.py`, `core/settings_service.py`,
`core/selftest.py`, `core/legal_parser.py`, `core/diagnostics.py`.
Конфигурация (`pyproject.toml`): глобальные `[tool.mypy]` (python_version
3.14, files = core + main.py, ignore_missing_imports, follow_imports silent,
exclude) сохранены; для `core`/`core.*`/`main` включены `check_untyped_defs`
и `warn_unused_ignores`; для новых модулей (`core.etrn.*`,
`core.contracts.perevozka.fields`) — строгие флаги явным списком
(`disallow_untyped_defs`, `disallow_any_generics`, `no_implicit_optional`,
`warn_return_any`, `no_implicit_reexport`, `strict_equality`, `extra_checks`
и др.). В mypy 2.4.1 `strict = true` внутри `[[tool.mypy.overrides]]` включал
строгость для всего core (проверено) — поэтому список флагов, а не `strict`;
`warn_redundant_casts` не является per-module флагом.
Baseline «не расти»: `tools/mypy_baseline.py` (запускает mypy по шести слоям,
считает ошибки по JSON-выводу; core/main — всегда 0; `--update` осознанно
переписывает `mypy-baseline.json`). Зафиксировано: `core 0, main 0,
services 16, db 45, infrastructure 12, ui 587` — 660 ошибок. Отдельный job
в CI **не добавлялся**: по промпту S5.1–S5.5 не начинать; job mypy — это
S5.5 (в плане «CI job» указан и у S5.1 — расхождение трактуем в пользу S5.5).
Новый тест `tests/unit/tools/test_mypy_baseline.py` — 6 тестов (логика
сверки; mypy внутри unit не запускается); `EXPECTED_FILES` unit 133 → 134,
тест-файлов 285 → **286**, `def test_` 5 918 → **5 924**, parametrize 333,
`@given` 168.
Проверки «после»: `python -m mypy core` — **0 ошибок** (78 файлов),
`python -m mypy` — **0** (79), `python -m mypy services` — **16** (6 файлов) —
не выросло; шесть слоёв — **660** в 78 файлах; `python tools/mypy_baseline.py`
— OK (рост 0); `tests/test_tests_layout.py` — 620 passed; M6 — 67,2 %
(4 898 / 7 287, без изменений; аннотировались возвраты/локальные, не
аргументы); ruff — 0. Прогоны после: unit+раскладка **4 696 passed /
6 skipped** (3:04, -n 4 --dist loadfile), integration **1 472 passed /
2 failed** (18:45; те же pre-existing `test_db_facade.py` — не S5.1),
UI 8 частей **2 356 passed** (agent_widget 391, main_window_a 35,
main_window_b 143, main_window_c 152, tabs 599, widgets 157, windows 556,
root 323). «До» — данные STATE на входном HEAD `fc99cf4` (unit+раскладка
4 687 / 6 skipped, integration 1 472 / 2 failed, UI 2 356, ruff 0).
Замечания: (а) `core/pseudonymizer.py` — файл из списка «Ask first» AGENTS §4;
правка только типовая (2 строки), поведение прежнее; (б) CI после push не
проверялся; (в) приватная часть (запуск из `logistics_contractor_private` с
`LOGISTICS_PUBLIC_ROOT`): **4 426 passed / 1 skipped / 25 failed** за 14:16 —
7 известных по baseline + 18 сверх него (17 × `test_gigachat_client_prompt.py`
— 401, приватный тест патчит `requests.post` мимо `HttpClient` после S3.4;
1 × `test_mirror.py::test_driver_full_name_mirrored` — три новых поля
документа после CIS-PASSPORT.2); 4 характерных теста прогнаны на worktree
`fc99cf4` без правок S5.1 — падают так же, не регресс S5.1;
(г) сборка exe и живые приёмки не выполнялись.

**S5.2. TypedDict для данных.**
Файлы: `core/data/contract_data.py`, новые `core/data/types.py`.
Что: `ContractDict`, `PartyDict`, `VehicleDict`, `PointDict`, `PriceDict`;
`ContractData.coerce` возвращает типизированные словари.
Проверка: mypy ловит `data["carrier"]["innn"]`; все тесты `core/data`.
Стоп: изменение поведения `coerce` (потеря ключей — известная грабля) —
откат.

**S5.2 «TypedDict для данных» ЗАКРЫТ 23.12.2026.**
Вход — HEAD `0ba6eb5593324434d0e22e07b4dd3495612c56f1` (PLAN-A S5.1;
`## main...origin/main`; прежние untracked не трогались). Создан
`core/data/types.py`: `ContractDict` (10 блоков + 3 ссылки-ids),
`ContractTermsDict(PriceDict)` (51 ключ блока `contract`), `PriceDict`
(13 ценовых ключей), `PartyDict` (24), `DriverDict` (23), `VehicleDict` (13),
`PointDict` (4 обязательных строковых ключа). Все, кроме `PointDict`, —
`total=False` (старые записи и распознавание неполные). Отдельного ключа
`price` в данных нет — цена лежит в `contract`, `PriceDict` наследуется
блоком условий. Ключи сверены с `get_data()` вкладок, `db/crud/*`,
`perevozka/fields.py` и `tests/conftest.py` (расхождений нет).
Изменён `core/data/contract_data.py`: только `to_generator_dict() ->
ContractDict` (те же копии словарей и тот же порядок ключей; `cast` — для
типов, на рантайм не влияет). Поведение `coerce` не менялось; страховка —
`test_coerce_does_not_lose_keys_or_change_values` и
`test_to_generator_dict_key_order_unchanged`.
**Отклонение от плана.** Поля `ContractData` остались `Dict[str, Any]`:
пробная типизация полей TypedDict'ами дала `mypy core` 31 ошибку — 24 в
`contract_data.py` (лечатся `cast`) и 7 в `core/validation/validator.py`
(`_check_organization`, `_is_russian_internal_passport`, `_missing`,
`_is_ip`, `_point_date` ждут `Dict[str, Any]`; TypedDict с `dict[str, Any]`
несовместим — словарь изменяемый, проверено на mypy 2.4.1). `validator.py` —
«Ask first» и по промпту S5.2 не трогается; `perevozka/*` — «Never».
Поэтому типизированная граница — существующий
`ContractData.to_generator_dict() -> ContractDict` (его зовут тесты;
остальные слои идут через `coerce`, их счётчики mypy не изменились).
Хвост: типизировать сами поля — отдельный шаг с правкой `validator.py`
и, вероятно, `perevozka/*`.
**Проверка.** `tests/unit/core/test_contract_data_types.py` — **14 тестов**
(один новый тест-файл: unit 134 → **135**, тест-файлов 286 → **287**,
`def test_` 5 924 → **5 932**, parametrize 333 → **334**, `@given` 168).
`test_mypy_catches_typo_in_carrier_key` пишет во временную папку пробник
`data: ContractDict = ContractData.coerce(raw).to_generator_dict();
data["carrier"]["innn"]` и запускает `python -m mypy --config-file
pyproject.toml` (MYPYPATH = корень проекта, свой `--cache-dir`): ровно одна
ошибка `TypedDict "PartyDict" has no key "innn"  [typeddict-item]`; верный
ключ `inn` ошибки не даёт. Новых зависимостей нет (mypy 2.4.1 уже в
`requirements.lock`; тест идёт ~4,6 с). Остальные тесты — экспорт и
`is_typeddict`, состав/обязательность `PointDict`, покрытие payload
(`contract_payload`) типами блоков, ценовые ключи `PriceDict`, сохранность
`coerce`, порядок ключей `to_generator_dict`.
**Цифры «после».** `python -m mypy core` — **0** (79 файлов; было 78),
`python -m mypy` (core+main) — **0** (80), `python -m mypy services` — **16**
(6 файлов; не выросло), `python tools/mypy_baseline.py` — OK (core 0, main 0,
services 16, db 45, infrastructure 12, ui 587), ruff — **0**; M6 — 67,2 %
(4 898 / 7 287; без изменений), вхождений Any 2 328 → **2 330**, Dict
1 586 → **1 587**. Прогоны после: unit+раскладка — **4 713 passed /
6 skipped** (5:58, `-n 4 --dist loadfile`; было 4 696 / 6), integration —
**1 472 passed / 2 failed** (19:27; db 387+2, services 947,
infrastructure+tools 138; те же pre-existing падения `test_db_facade.py` —
CIS-PASSPORT.2 не обновил снимок схемы, не S5.2), UI 8 частей —
**2 356 passed** (agent_widget 391, main_window_a 35, main_window_b 143,
main_window_c 152, tabs 599, widgets 157, windows 556, root 323; в первом
прогоне `main_window_b` — 141 passed / 2 флака `test_qt_shutdown_agent_pool.py`,
файл отдельно 11 passed, повтор всей части 143 passed за 2:45), целевой
прогон (data-тесты + контракт + раскладка) — **1 018 passed** (2:30). «До»
(вход `0ba6eb5`): mypy core 0 (78), core+main 0 (79), services 16, baseline
OK, ruff 0; unit+раскладка 4 696 / 6 skipped, integration 1 472 / 2 failed,
UI 2 356; `test_contract_data.py` 27 passed, data-тесты 125 passed.
`EXPECTED_FILES`: unit 134 → **135** (`{"unit": 135, "integration": 47,
"ui": 99, "property": 5}`).
**Приватная часть** (из `logistics_contractor_private` с
`LOGISTICS_PUBLIC_ROOT`): **4 426 passed / 1 skipped / 25 failed** за 10:12 —
тот же состав, что в S5.1 (7 известных по `PLAN_A_BASELINE.md` + 18
устаревших приватных: 17 × `test_gigachat_client_prompt.py`, 1 ×
`test_mirror.py::test_driver_full_name_mirrored`), новых падений нет.
Замечания: CI после push не проверялся; сборка exe и живые приёмки не
выполнялись.

**S5.3. Идиомы 3.14.**
Файлы: ~1 000 мест (`Optional` 790, `Dict` 1 520, `List` 888).
Что: `X | None`, `dict[str, X]`, `list[X]`, `StrEnum` для ролей,
`slots=True` для dataclass, `pathlib` вместо `os.path` там, где безопасно.
Проверка: ruff `UP`, `I`, `C4`, `SIM`, `RET`, `B`; тесты по слоям.
Стоп: `ruff --fix` — только по одному набору за шаг, с прогоном тестов.

**S5.4. ruff по наборам.**
Файлы: `.ruff.toml`.
Что: `I, UP, B, SIM, RET, C4, DTZ, PERF, RUF`; `S` — только
`infrastructure` и `core`; исключения — с объяснением.
Проверка: 0 замечаний; приватная часть не задета.
Стоп: набор даёт > 300 замечаний в UI — отдельным шагом, не смешивать.

**S5.5. mypy в CI.**
Что: job `mypy` блокирует `core`, остальное — advisory.
Проверка: зелёный на `main` и на PR.
Стоп: сборка exe ломается из-за типов — mypy только advisory до этапа 7.

### Этап 6. Границы слоёв (2–4 сессии)

**S6.1. Ядро без краёв.**
Файлы: `core/legal_indexer.py`, `core/legal_parser.py`,
`core/diagnostics.py` → `services/`; `core/mirror.py:1290` — DI
`window_resolver`.
Что: старые пути — алиасами в `core/__init__.py`; `selftest` остаётся
точкой входа с пометкой.
Проверка: `tests/test_layer_contract.py` зелёный (1 исключение — selftest);
приватные алиасы работают.
Стоп: расхождение приватного прогона — откат шага.

**S6.2. UI → сервис сохранения.**
Файлы: `ui/main_window/save.py`, `contract.py`, `load.py` → новый
`services/contracts/save.py`.
Что: сценарий «сохранить договор с деталями» в сервисе, UI только собирает
данные.
Проверка: тесты сохранения/загрузки, интеграционные тесты БД.
Стоп: сценарий завязан на диалоги Qt — интерфейс сервиса через колбэки, Qt
не тащим.

**S6.3. Белый список UI→БД.**
Файлы: `tests/test_layer_contract.py`.
Что: 19 → 6 (CRUD-экраны справочников); список явный, расширяется только с
обоснованием.
Проверка: тест-страж.
Стоп: белый список больше 8 — этап упрощается, остальное фиксируется как
принятое решение.

**S6.4. Фасады.**
Файлы: `ui/main_window/__init__.py`, 11 F401-исключений.
Что: публичный контракт — `__all__`; тесты переводим с внутренних имён на
публичные; реэкспорт сокращается, но не удаляется, пока приватная часть его
использует.
Проверка: импорты приватной части работают.
Стоп: приватная часть опирается на имя — имя остаётся с пометкой deprecated.

### Этап 7. Qt6 (5–8 сессий, go/no-go)

**S7.1. Прототип.**
Файлы: 2 модуля (`ui/theme.py`, одно окно) на PySide6; отдельная ветка.
Что: проверить совместимость PySide6 с Python 3.14 (версия, wheels),
offscreen-тесты, сборку PyInstaller.
Проверка: минимум один модуль и один UI-тест на PySide6.
Стоп/Go-No-Go: если PySide6 не ставится на 3.14 или ломает `QThread`-цикл —
этап закрывается, остаёмся на PyQt5; нативные падения решаются иначе
(изоляция процесса, отказ от `lambda`, таймаут выхода).

**S7.2. Миграция API.**
Файлы: 80 файлов UI, 162 импорта PyQt5, 54 `exec_()`.
Что: `exec_` → `exec`, `QAction` в `QtGui`, enum'ы, `pyqtSignal` → `Signal`.
Проверка: тесты `tests/ui` целиком (после закрытия дыры CI из S4.2).
Стоп: любой нативный обрыв сверх известных — анализ, не «автоправка».

**S7.3. Сборка и приёмка.**
Файлы: `logistics_contractor.spec`, `build.bat`, `installer.iss`.
Что: exe + `--selftest` + установщик; операторская проверка на живых
сценариях.
Проверка: сборка пересобрана, selftest «всё в порядке», договоры и ЭТрН
открываются.
Стоп: `--selftest` падает — выката нет.

## 3. Сводка

| Этап | Сессий | Ключевая метрика | Риск | Можно остановиться после |
|---|---:|---|---|---|
| 0. База | 1–2 | baseline зафиксирован | низкий | да |
| 1. ЭТрН | 4–6 | 3 514 → ≤ 900, cx 48 → ≤ 15 | средний | да |
| 2. Бланк | 2–3 | 691 → ≤ 150, golden зелёный | низкий | да |
| 3. Безопасность | 2–3 | XML/SQL/HTTP закрыты | низкий | да |
| 4. Тесты | 2–3 | покрытие ≥ 80 %, ≥ 150 property | низкий | да |
| 5. Типизация | 3–5 | mypy 0 в `core`, аннотации ≥ 90 % | низкий | да |
| 6. Слои | 2–4 | 7→1 и 19→6 | средний | да |
| 7. Qt6 | 5–8 | 0 нативных падений | высокий | только после 7.1 |
| **Итого** | **22–32** | | | |

Точки приёмки для оператора: после этапов 1, 2, 4 — проверка на живых
договорах/ЭТрН; после 3 — проверка входящих файлов (пройдена 19.12.2026);
после 7 — пересборка.

## 4. Ритуал каждого шага

1. `python -m pytest <слой> -o addopts="" -q --basetemp=tests/_tmp/_pt_planA`
   — до и после.
2. Приватная часть — на этапах 1, 5, 6: базовый результат —
   `PLAN_A_BASELINE.md`; известные падения не считать регрессом.
3. `python -m ruff check .` — 0.
4. `docs/STATE.md` — HEAD, тесты, что закрыто, следующий шаг.
5. `git add` → `git commit -m "PLAN-A.STEP-<этап>.<шаг>: ..."` →
   `git push origin main` → `git status -sb` → отчёт по формату § 3 → СТОП.
6. Push упал — СТОП, конфликт самостоятельно не разрешать.

## 5. Зависимости, требующие «да»

| Зависимость | Зачем | Где |
|---|---|---|
| `mypy` | статическая проверка типов (этап 5) | dev-зависимости |
| `hypothesis` | property-based тесты (этап 4) | dev-зависимости |
| `defusedxml` | защита входящих XML (этап 3) | runtime-зависимости |
| `PySide6` | этап 7, только после go/no-go | решение в S7.1 |

Первые три установлены 15.12.2026 (S0.2): `mypy 2.4.1`,
`hypothesis 6.174.1`, `defusedxml 0.7.1` — в `requirements.txt` и
`requirements.lock`. `PySide6` — только после go/no-go в S7.1.

## 6. Вне плана

- `ContractTab` (2 083 строки) — по тому же шаблону, что этап 1, отдельным
  решением после S1.7.
- `db/crud/analytics.py` (1 980 строк) и `services/agent/tools/fill_parser.py`
  (1 900) — отдельные кандидаты.
- Переписывание ядра, смена БД, async в UI — не делаем.

---

**Связанные документы:** [`PLAN_A_BASELINE.md`](PLAN_A_BASELINE.md),
[`STATE.md`](STATE.md), [`ARCHITECTURE.md`](ARCHITECTURE.md).
