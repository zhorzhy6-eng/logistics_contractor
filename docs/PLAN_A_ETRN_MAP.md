# PLAN A — карта окна ЭТрН (S1.1)

**Дата:** 15.12.2026 · **Шаг:** S1.1 «Карта и характеризация» ·
**План:** [PLAN_A.md](PLAN_A.md) · **Замер «до»:** [PLAN_A_BASELINE.md](PLAN_A_BASELINE.md)

**Снимок:** `ui/etrn_dialog.py` — 3 512 строк: `EtrnDialog` — 3 103 строки /
107 методов, `OrganizationProfileDialog` — 198 строк / 5 методов, 3 функции
модуля (`_clean_point_address`, `_short_city`, `long_path`). **Размечено 115
единиц** — каждая ровно в одной группе (сверка скриптом: сумма групп = 115,
пропусков и дублей нет).

> **Обновление S1.2–S1.4 (15.12.2026):** генерация, путь, запись, копия
> импорта и уборка прежних XML вынесены в `services/etrn/generation.py`;
> импорт входящей (чтение, замечания, журнал, ISO-даты, склейка VIN, маппинг
> «титул → форма») — в `services/etrn/incoming.py`; диалоги профиля и
> входящей, константы, подписи точек и блоки формы — в пакет `ui/etrn/`.
> `long_path` реэкспортируется из сервиса; `_generate_one` 102 строки,
> `_remove_previous_files` — делегат; `_apply_incoming` 83 строки,
> `_incoming_vehicles`/`_split_datetime` — делегаты; методы сборки блоков —
> делегаты в `ui/etrn/*_block.py`. Файл окна 2 699 строк (`EtrnDialog`
> 2 566 строк / 107 методов).

> **Обновление S1.5 (16.12.2026):** логика без Qt вынесена в
> `ui/etrn/presenter.py` (1 667 строк, 66 функций + 4 dataclass): сборка
> данных и проверки, план генерации и подсказок, комбо «Погрузка»/
> «Выгрузка», значения таблицы груза, память ТС, профиль, заказчик,
> терминалы, салоны. `ui/etrn_dialog.py` — 2 699 → **1 558** строк,
> `EtrnDialog` — 2 566 → **1 412** строк / 107 → **92** метода (−15 мёртвых
> делегатов). Окно оставило виджеты, слоты-адаптеры и все QMessageBox;
> `_generate_one` и применение подсказок — в окне. Тесты: 144 + 27
> характеризационных (`tests/ui/test_ui_etrn_dialog_characterization.py`)
> + 20 unit (`tests/unit/ui/test_etrn_presenter.py`). Таблицы §3 — снимок
> S1.1; актуальные размеры — в `STATE.md` и `PLAN_A.md`. Ориентир
> ≤ 900 строк / ≤ 40 методов не достигнут — разбор в `PLAN_A.md`, S1.5.

> **Обновление S1.6 (17.12.2026): этап 1 закрыт.** `ui/etrn_dialog.py`
> остался публичным фасадом — `EtrnDialog` не переносился; в `__all__`
> добавлен `IncomingTitleDialog`, в докстринге зафиксировано назначение
> фасада. Файл 1 558 → **1 566** строк, `EtrnDialog` — 1 412 строк /
> 92 метода. Проверены импорты и тождество реэкспортов, `ui.etrn.presenter`
> не тянет PyQt5. Тесты: 171 UI (144 + 27), 20 unit презентера, полный
> unit — 3 663 passed / 6 skipped, связанные — 859 passed, ruff — 0,
> приватная часть — 4 439 passed / 1 skipped / 7 известных failed.
> Живая приёмка ЭТрН оператором не проводилась; следующий — этап 2 (S2.1).

## 1. Что сделано

1. Файл прочитан целиком; 115 единиц разложены по 7 группам: шесть доменных
   из плана (профиль, участники, груз/ТС, маршрут/салоны, генерация, импорт)
   плюс «каркас окна и общие данные» — без неё 10 методов (`__init__`,
   `_build_ui`, `collect_data` и др.) остались бы без группы.
2. Снята характеризация: покрытие окна UI-тестами по методам, список методов
   с покрытием < 50 %, что уже вынесено в сервисы/ядро и где дубли.
3. Добавлено 5 характеризационных тестов и исправлен найденный ими дефект
   (см. § 6).
4. Проверка: `tests/ui/test_ui_etrn_dialog.py` — **143 passed** (было 138),
   `ruff` — 0. Полный UI/unit/integration не перезапускались: изменены только
   `_apply_incoming` (минус 2 строки, см. § 6.1) и тесты; другие тесты
   `EtrnDialog` не используют (проверено поиском по `tests/`).

## 2. Группы (сводка)

| Группа | Единиц | Строк | Макс. cx | Покрытие |
|---|---:|---:|---:|---|
| 1. Каркас окна и общие данные | 10 | 299 | 8 | 50–100 % |
| 2. Профиль своей организации | 13 | 371 | 8 | 50–100 % |
| 3. Участники (стороны договора) | 10 | 312 | 27 | 50–100 % |
| 4. Груз, ТС и модели | 30 | 702 | 32 | 8–100 % |
| 5. Маршрут, точки и салоны | 30 | 750 | 17 | 11–100 % |
| 6. Генерация, проверка и файлы | 15 | 493 | 30 | 9–100 % |
| 7. Импорт входящей накладной | 7 | 238 | 46 | 67–100 % |
| **Итого** | **115** | **3165** | — | — |

«Покрытие» — по прогону `tests/ui/test_ui_etrn_dialog.py` с
`--cov=ui.etrn_dialog` (15.12.2026, после характеризации): 1 897 statements,
254 не покрыто, **87 %** (до шага — 84 %). Это покрытие *поведения окна*;
сервисы `services/etrn/*` и ядро `core/etrn/*` покрываются отдельными
наборами (`tests/unit/etrn/` — 16 файлов, 140 тестов; `tests/unit/services/
test_etrn*` — 5 файлов, 116 тестов).

## 3. Полная карта (115 единиц)

Ниже — каждая единица с текущими номерами строк, длиной, сложностью и
покрытием. «Строка» — начало метода в `ui/etrn_dialog.py` на 15.12.2026.

### 1. Каркас окна и общие данные (10)

| Метод | Строка | Строк | cx | Покр. | Назначение |
|---|---:|---:|---:|---:|---|
| `EtrnDialog.__init__` | 413 | 69 | 6 | 96 % | — |
| `EtrnDialog._ensure_builtin_specs` | 484 | 15 | 2 | 67 % | Приводит справочник моделей к проверенным данным. |
| `EtrnDialog._build_ui` | 504 | 40 | 0 | 100 % | — |
| `EtrnDialog._group` | 545 | 6 | 0 | 100 % | Группа полей с заголовком; возвращает форму для строк. |
| `EtrnDialog._build_document_block` | 552 | 40 | 1 | 100 % | — |
| `EtrnDialog._fill_from_data` | 2435 | 22 | 8 | 62 % | Дополняет поля значениями из заявки (после построения). |
| `EtrnDialog.showEvent` | 2652 | 17 | 3 | 100 % | Первый показ окна: профиль организации и ИНН салона. |
| `EtrnDialog.collect_extra` | 2731 | 60 | 4 | 100 % | Дополнительные данные, которых нет в заявке. |
| `EtrnDialog.collect_data` | 2812 | 27 | 4 | 100 % | Собирает словарь титула из формы и профиля. |
| `EtrnDialog.get_data` | 3502 | 3 | 0 | 50 % | Синоним ``collect_data`` для тестов и внешних вызовов. |

### 2. Профиль своей организации (13)

| Метод | Строка | Строк | cx | Покр. | Назначение |
|---|---:|---:|---:|---:|---|
| `OrganizationProfileDialog.__init__` | 205 | 110 | 8 | 99 % | — |
| `OrganizationProfileDialog._on_search_changed` | 316 | 22 | 8 | 94 % | Фильтрует справочник по ИНН или названию (до 50 строк). |
| `OrganizationProfileDialog._on_pick_organization` | 339 | 27 | 3 | 95 % | Заполняет поля из выбранной карточки справочника. |
| `OrganizationProfileDialog._on_save` | 367 | 8 | 2 | 50 % | — |
| `OrganizationProfileDialog.get_profile` | 376 | 24 | 0 | 100 % | Профиль в виде, который понимает services/etrn. |
| `EtrnDialog._build_organization_block` | 845 | 52 | 0 | 100 % | — |
| `EtrnDialog._update_organization_hint` | 898 | 9 | 1 | 100 % | Подсказка, пока не добавлено ни одной своей организации. |
| `EtrnDialog._fill_organization_combo` | 912 | 14 | 3 | 100 % | Заполняет список нашими организациями (сохранённые профили). |
| `EtrnDialog._organization_summary` | 2428 | 6 | 2 | 100 % | — |
| `EtrnDialog._select_saved_organization` | 2458 | 11 | 6 | 100 % | Выбирает в списке ту организацию, что сохранена в профиле. |
| `EtrnDialog._on_organization_selected` | 2470 | 27 | 4 | 92 % | Выбор нашей организации из сохранённых профилей. |
| `EtrnDialog._on_edit_profile` | 2498 | 28 | 4 | 100 % | Реквизиты организации: поиск по справочнику и сохранение профиля. |
| `EtrnDialog._on_save_phone` | 2618 | 33 | 4 | 88 % | Кнопка «💾»: сохраняет телефон в профиль организации сразу. |

### 3. Участники (стороны договора) (10)

| Метод | Строка | Строк | cx | Покр. | Назначение |
|---|---:|---:|---:|---:|---|
| `EtrnDialog._build_parties_block` | 927 | 142 | 27 | 100 % | — |
| `EtrnDialog._apply_selected_customer` | 908 | 3 | 0 | 100 % | Переносит выбранного заказчика в поля (после их создания). |
| `EtrnDialog._fill_customer_combo` | 1590 | 59 | 15 | 76 % | Заполняет список заказчиков из справочника. |
| `EtrnDialog._customer_record_at` | 1650 | 5 | 2 | 100 % | Запись справочника по индексу списка (0 — ручной ввод). |
| `EtrnDialog._on_customer_record_changed` | 1656 | 3 | 0 | 100 % | Выбор заказчика в списке: реквизиты переносятся в поля. |
| `EtrnDialog._apply_customer_record` | 1660 | 13 | 6 | 100 % | Заполняет поля заказчика выбранной записью справочника. |
| `EtrnDialog._on_save_carrier_phone` | 2527 | 3 | 0 | 50 % | Кнопка «💾» у перевозчика: телефон в карточку организации. |
| `EtrnDialog._on_save_customer_phone` | 2531 | 6 | 0 | 100 % | Кнопка «💾» у заказчика: телефон (и ИНН, если ввели) в карточку. |
| `EtrnDialog._on_find_customer_inn` | 2538 | 34 | 5 | 83 % | Кнопка «🔎»: ищет ИНН заказчика в DaData по наименованию. |
| `EtrnDialog._save_party_phone` | 2573 | 44 | 10 | 79 % | Сохраняет телефон (и наименование/ИНН, если переданы) в карточку. |

### 4. Груз, ТС и модели (30)

| Метод | Строка | Строк | cx | Покр. | Назначение |
|---|---:|---:|---:|---:|---|
| `EtrnDialog._build_vehicle_block` | 1674 | 73 | 4 | 100 % | — |
| `EtrnDialog._normalize_plate` | 1753 | 3 | 1 | 100 % | Госномер без пробелов и в верхнем регистре. |
| `EtrnDialog._truck_plate` | 1757 | 2 | 1 | 100 % | — |
| `EtrnDialog._trailer_plate` | 1760 | 2 | 1 | 100 % | — |
| `EtrnDialog._apply_known_tech` | 1763 | 52 | 20 | 88 % | Подставляет запомненные грузоподъёмность и вместимость ТС. |
| `EtrnDialog._tech_spec` | 1816 | 9 | 3 | 100 % | Параметры ТС из справочника моделей в терминах окна. |
| `EtrnDialog._on_save_truck_models` | 1826 | 29 | 10 | 88 % | Кнопка «💾» в блоке транспорта: модель ТС → грузоподъёмность/вместимость. |
| `EtrnDialog._save_known_tech` | 1856 | 18 | 4 | 78 % | Запоминает параметры ТС по госномерам для следующих рейсов. |
| `EtrnDialog._ownership_document_widgets` | 1875 | 7 | 1 | 100 % | Поля документа-основания для тягача или прицепа. |
| `EtrnDialog._set_document_enabled` | 1883 | 3 | 1 | 100 % | — |
| `EtrnDialog._on_ownership_changed` | 1887 | 8 | 1 | 100 % | Документ-основание нужен только при аренде, лизинге и безвозмездном |
| `EtrnDialog._on_trailer_ownership_changed` | 1896 | 3 | 1 | 100 % | — |
| `EtrnDialog._lease_payload` | 1900 | 15 | 4 | 100 % | Документ-основание в виде, который понимает сервис. |
| `EtrnDialog._build_cargo_block` | 1972 | 40 | 0 | 100 % | — |
| `EtrnDialog._fill_cargo_table` | 2013 | 47 | 15 | 86 % | Заполняет таблицу груза по ``self.vehicles``. |
| `EtrnDialog._update_watchers_label` | 2061 | 12 | 2 | 100 % | Показывает, что в файл добавятся наблюдатели Jetour/Votour. |
| `EtrnDialog._fit_cargo_table` | 2074 | 21 | 2 | 83 % | Высота таблицы груза — по числу машин. |
| `EtrnDialog._set_cargo_loading_combo` | 2096 | 31 | 14 | 86 % | Выбор места погрузки для машины (колонка «Погрузка»). |
| `EtrnDialog._on_cargo_loading_changed` | 2128 | 15 | 7 | 8 % | Выбор места погрузки в таблице груза: запоминаем в машине. |
| `EtrnDialog._refresh_cargo_loading_combos` | 2144 | 14 | 6 | 9 % | Перестраивает списки «Погрузка» в таблице груза. |
| `EtrnDialog._set_cargo_unloading_combo` | 2159 | 31 | 12 | 90 % | Выбор места выгрузки для машины (колонка «Выгрузка»). |
| `EtrnDialog._refresh_cargo_unloading_combos` | 2191 | 24 | 6 | 82 % | Обновляет списки «Выгрузка» в таблице груза после добавления салона. |
| `EtrnDialog._on_cargo_unloading_changed` | 2216 | 15 | 7 | 8 % | Выбор салона в таблице груза: запоминаем в машине. |
| `EtrnDialog._model_spec` | 2232 | 10 | 5 | 56 % | Запись справочника моделей или пустой словарь (окно не падает). |
| `EtrnDialog._on_save_cargo_models` | 2243 | 34 | 11 | 95 % | Кнопка «💾» под таблицей груза: запоминает модель → масса/габариты. |
| `EtrnDialog._cargo_vehicles` | 2702 | 28 | 11 | 83 % | Машины с полями из таблицы: масса, габариты и объём правятся тут. |
| `EtrnDialog._on_open_model_specs` | 2844 | 14 | 1 | 100 % | Открывает справочник моделей и обновляет поля после закрытия. |
| `EtrnDialog._on_suggest_specs` | 2859 | 116 | 32 | 92 % | Кнопка «🤖 Подсказать»: заполняет пустые характеристики по моделям. |
| `EtrnDialog._mark_draft` | 2977 | 9 | 0 | 100 % | Помечает значение, подставленное из GigaChat. |
| `EtrnDialog._refresh_cargo_from_specs` | 2987 | 17 | 6 | 90 % | Подставляет в таблицу груза значения из справочника моделей. |

### 5. Маршрут, точки и салоны (30)

| Метод | Строка | Строк | cx | Покр. | Назначение |
|---|---:|---:|---:|---:|---|
| `EtrnDialog._build_loading_block` | 2278 | 76 | 13 | 98 % | — |
| `EtrnDialog._record` | 2359 | 9 | 5 | 50 % | Запись справочника по адресу точки (или пустая). |
| `EtrnDialog._point_record` | 2369 | 25 | 7 | 87 % | Запись справочника для точки маршрута. |
| `EtrnDialog._search_point_record` | 2395 | 32 | 14 | 74 % | Ищет запись справочника по первым частям адреса. |
| `EtrnDialog._fill_points_combo` | 1168 | 11 | 7 | 11 % | Заполняет список точек: «Выгрузка 1 — адрес», data = номер с 1. |
| `EtrnDialog._point_by_combo` | 1180 | 13 | 4 | 64 % | Точка заявки, выбранная в списке (по умолчанию — первая). |
| `EtrnDialog._all_unloadings` | 1194 | 45 | 17 | 83 % | Все места выгрузки: точки заявки + добавленные вручную + те, что |
| `EtrnDialog._record_by_id` | 1241 | 9 | 3 | 57 % | Запись справочника адресов по id (или пустая). |
| `EtrnDialog._loading_point` | 1251 | 4 | 0 | 100 % | — |
| `EtrnDialog._unloading_point` | 1256 | 7 | 4 | 67 % | Точка первого места выгрузки (для города и адреса). |
| `EtrnDialog._on_loading_point_changed` | 1320 | 9 | 2 | 12 % | Смена места погрузки: адрес, дата, время и терминал — из точки. |
| `EtrnDialog._on_unloading_point_changed` | 1330 | 10 | 1 | 14 % | Смена места выгрузки: грузополучатель из записи справочника. |
| `EtrnDialog._unloading_record` | 1159 | 3 | 0 | 50 % | Запись справочника выбранной точки выгрузки (салон и город). |
| `EtrnDialog._add_unloading_row` | 1070 | 84 | 12 | 100 % | Один блок полей грузополучателя (по одному на место выгрузки). |
| `EtrnDialog._on_add_unloading` | 1264 | 36 | 6 | 94 % | Кнопка «➕ Добавить салон»: появляется ещё один блок полей. |
| `EtrnDialog._row_by_button` | 1301 | 8 | 4 | 80 % | Блок грузополучателя, которому принадлежит нажатая кнопка. |
| `EtrnDialog._row_values` | 1310 | 9 | 0 | 100 % | Значения полей одного блока грузополучателя. |
| `EtrnDialog._point_geo` | 1341 | 30 | 15 | 95 % | Город и улица места выгрузки для поиска салона. |
| `EtrnDialog._on_find_salon_inn` | 1372 | 57 | 9 | 100 % | Ищет ИНН салона в DaData по названию и подставляет реквизиты. |
| `EtrnDialog._salon_by_inn` | 1430 | 59 | 11 | 77 % | Сверяет введённый ИНН с названием через DaData. |
| `EtrnDialog._pick_salon_candidate` | 1490 | 40 | 8 | 100 % | Показывает кандидатов DaData и возвращает выбранного. |
| `EtrnDialog._on_find_salon_phone` | 1531 | 24 | 3 | 100 % | Открывает поиск телефона в браузере. |
| `EtrnDialog._on_save_salon` | 1556 | 33 | 8 | 89 % | Сохраняет реквизиты салона в карточку точки выгрузки. |
| `EtrnDialog._auto_salon_inn` | 2670 | 31 | 10 | 79 % | Тихо подставляет ИНН первого салона, если он не заполнен. |
| `EtrnDialog._load_terminals` | 1920 | 16 | 6 | 80 % | Заполняет список складов из справочника (по частоте и алфавиту). |
| `EtrnDialog._on_terminal_selected` | 1937 | 9 | 5 | 88 % | Выбор склада подставляет его реквизиты в поля. |
| `EtrnDialog._on_save_terminal` | 1947 | 24 | 2 | 82 % | Сохраняет введённый склад в справочник, чтобы не вводить снова. |
| `EtrnDialog._unloading_points_payload` | 2792 | 19 | 3 | 100 % | Места выгрузки для сервиса: точка + реквизиты из её блока. |
| `_clean_point_address` | 162 | 6 | 3 | 100 % | Адрес точки без служебного префикса «Погрузка N — ». |
| `_short_city` | 170 | 12 | 5 | 100 % | Короткая подпись точки: город (или начало адреса) для списка. |

### 6. Генерация, проверка и файлы (15)

| Метод | Строка | Строк | cx | Покр. | Назначение |
|---|---:|---:|---:|---:|---|
| `EtrnDialog._on_check` | 3005 | 13 | 1 | 100 % | — |
| `EtrnDialog._on_generate` | 3019 | 33 | 5 | 95 % | Кнопка «Сформировать XML»: один файл. |
| `EtrnDialog._confirm_participants` | 3053 | 36 | 7 | 57 % | Проверяет идентификаторы участников ЭДО в ``ИдФайл``. |
| `EtrnDialog._generate_one` | 3090 | 113 | 30 | 75 % | Собирает и записывает один XML. |
| `EtrnDialog._check_cargo_distribution` | 3204 | 38 | 14 | 84 % | Проверяет, что у каждой машины указана выгрузка. |
| `EtrnDialog.next_document_number` | 3244 | 18 | 4 | 100 % | Номер накладной для N-го салона. |
| `EtrnDialog._cargo_pairs` | 3263 | 17 | 4 | 100 % | Уникальные пары (погрузка, выгрузка) по машинам. |
| `EtrnDialog._on_generate_all` | 3281 | 72 | 14 | 77 % | Формирует файл на КАЖДУЮ пару «погрузка + выгрузка». |
| `EtrnDialog._show_files_created` | 3354 | 17 | 1 | 9 % | Итоговое окно для нескольких файлов: список и «Открыть папку». |
| `EtrnDialog._problems_hint` | 3373 | 24 | 6 | 88 % | Подсказка, где исправить: оператор не обязан помнить структуру окна. |
| `EtrnDialog._remove_previous_files` | 3398 | 34 | 12 | 70 % | Удаляет прежние XML-накладные этого рейса, кроме новых файлов. |
| `EtrnDialog._show_file_ready` | 3433 | 30 | 3 | 87 % | Окно «Файл готов» с кнопкой «Открыть папку». |
| `EtrnDialog._file_summary` | 3464 | 18 | 7 | 82 % | Что попало в файл: грузополучатель, машин, масса. |
| `EtrnDialog._open_folder` | 3483 | 14 | 3 | 12 % | Открывает папку в проводнике (Windows) или через QDesktopServices. |
| `long_path` | 184 | 16 | 2 | 71 % | Путь для Windows длиннее 260 символов. |

### 7. Импорт входящей накладной (7)

| Метод | Строка | Строк | cx | Покр. | Назначение |
|---|---:|---:|---:|---:|---|
| `EtrnDialog._on_load_incoming` | 597 | 44 | 9 | 68 % | Выбор файла накладной контрагента: разбор и показ данных. |
| `EtrnDialog._incoming_applier` | 642 | 4 | 0 | 100 % | Возвращает функцию переноса: после него файл попадает в журнал. |
| `EtrnDialog._incoming_applied` | 647 | 13 | 3 | 67 % | Переносит данные в форму и записывает файл в журнал. |
| `EtrnDialog._split_datetime` | 662 | 22 | 4 | 100 % | Разбирает дату-время файла: «02.11.2026T12:00:00+03:00». |
| `EtrnDialog._positive_int` | 686 | 7 | 4 | 67 % | Целое положительное из строки («10 000» / «10000»), иначе 0. |
| `EtrnDialog._incoming_vehicles` | 695 | 51 | 20 | 87 % | Позиции груза → перевозимые машины. |
| `EtrnDialog._apply_incoming` | 747 | 97 | 46 | 100 % | Переносит данные накладной контрагента в форму. |

## 4. Что уже вынесено и что осталось в окне

| Модуль | Что уже умеет | Что ещё живёт в окне |
|---|---|---|
| `services/etrn/__init__.py` | `build_title_data`, `party_from`, `address_from`, `split_time_window`, `_vehicles_for_point`, `_cargo_items`, `_sum_mass`, `_vehicle_params` | сборка входа: `collect_data`/`collect_extra`/`_unloading_points_payload`/`_cargo_vehicles`; обратный перенос `_apply_incoming` |
| `services/etrn/profile.py` | `load_profile`, `save_profile`, `all_profiles`, `organizations`, `profile_from_organization`, `merge_profiles`, `load/save_participant_id` | `OrganizationProfileDialog` (поиск по справочнику и ввод), `_on_edit_profile`, `_fill_organization_combo`, `_select_saved_organization`, `_organization_summary` |
| `services/etrn/model_specs.py` | `get_spec`, `save_spec`, `list_specs`, `import_rows`, `load_builtin_specs`, `normalize_model` | `_ensure_builtin_specs`, `_model_spec`, `_on_save_cargo_models`, `_on_save_truck_models`, `_tech_spec`, `_refresh_cargo_from_specs` |
| `services/etrn/model_specs_llm.py` | `ask_model_specs`, `apply_result`, `parse_answer`, `to_cargo_fields`, `build_request` | `_on_suggest_specs` (план + подтверждение + применение + `_mark_draft`) |
| `services/etrn/salon_lookup.py` | `find_salon`, `salon_candidates`, `pick_salon`, `normalize_company_name` | `_on_find_salon_inn`, `_pick_salon_candidate`; **в обход сервиса**: `_salon_by_inn` и `_point_geo` сами создают `DadataClient` |
| `core/etrn/*` | `parse_title`, `build_xml`, `make_id_file`, `validate`, `validate_bytes`, `file_name_for`, `watchers_for_cargo`, `known_participant_id`, `participant_problems`, `id_file_problems`, `file_name_matches`, `sha256_of`, `format_date` | `_on_load_incoming` (чтение файла, проверки, журнал), `_split_datetime` (ISO-дата), `_positive_int`, `_incoming_vehicles` (VIN/масса), `_confirm_participants` (диалог) |
| `db/crud/*` | `terminals`, `vehicle_sizes`, `vehicle_tech`, `etrn_incoming`, `addresses` | `_load_terminals`, `_on_save_terminal`, `_save_known_tech`, `_point_record`/`_search_point_record`, `_auto_salon_inn`, `find/save_incoming` |
| `services/table_import/source_files.py` | `copy_imports_for_document` | вызов в `_generate_one` |

## 5. Дубли и кандидаты на вынос (S1.2–S1.5)

| Что | Где сейчас | Куда | Шаг | Почему |
|---|---|---|---|---|
| `_generate_one` — 113 строк, cx 30: `collect_data` → `save_participant_id` → `validate` → `make_id_file` → `build_xml` → `validate_bytes` → путь → запись → копия импортов → `save_vehicle_sizes` → `_save_known_tech` → `save_profile` → диалоги | `ui/etrn_dialog.py:3090` | `services/etrn/generation.py` + тонкий UI-вызов | S1.2 | самая тяжёлая оркестрация; сервис можно тестировать без Qt |
| `_remove_previous_files`, `next_document_number`, `_cargo_pairs`, `_check_cargo_distribution`, `_confirm_participants` (проверки) | `3398`, `3244`, `3263`, `3204`, `3053` | `services/etrn/generation.py` (проверки и пары — чистыми функциями) | S1.2 | правило «один рейс — один файл» и нумерация — логика, а не UI |
| `_on_load_incoming` (44 строки), `_split_datetime`, `_positive_int`, `_incoming_vehicles` (51 строка, cx 20), `_apply_incoming` (97 строк, cx 46) | `597`, `662`, `686`, `695`, `747` | `services/etrn/incoming.py`: разбор/проверки/журнал + `incoming_form_updates(title)` | S1.3 | разбор чужой накладной — прикладной сценарий; окну останется применить значения |
| `_point_geo`, `_salon_by_inn` — прямой `DadataClient` | `1341`, `1430` | `services/etrn/salon_lookup.py` (`lookup_address_geo`, `party_by_inn`) | S1.3/S1.5 | два пути к DaData в обход одного сервиса — уже расходятся |
| `_on_suggest_specs` — 116 строк, cx 32 (план → вопрос → применение → `_mark_draft`) | `2859` | план — в сервис/презентер; окно — показ и применение | S1.5 | `model_specs_llm` уже умеет ask/apply; в окне смешаны кэш, формат строк и запись |
| `_on_cargo_loading_changed`, `_on_cargo_unloading_changed`, `_refresh_cargo_loading_combos`, `_set/refresh_*_combo` | `2128`, `2216`, `2144`, `2096`, `2159`, `2191` | презентер + тонкие виджеты | S1.5 | связка «таблица груза ↔ маршрут»; покрытие обработчиков 8–9 % — сначала тесты |
| `_apply_known_tech` (52 строки, cx 20), `_tech_spec`, `_save_known_tech` | `1763`, `1816`, `1856` | `services/etrn/tech.py` (или в `model_specs`) | S1.4/S1.5 | память параметров ТС по госномеру — правило, частично дублирует `db.crud.vehicle_tech` и `model_specs` |
| `_on_save_cargo_models`, `_on_save_truck_models`, `_on_save_salon`, `_on_save_terminal`, `_on_edit_profile` | `2243`, `1826`, `1556`, `1947`, `2498` | презентер: «собрать поля → сохранить» | S1.5 | одинаковый сценарий «прочитать поля → `save_*` → обновить окно» |
| `OrganizationProfileDialog` (198 строк), `IncomingTitleDialog` | `ui/etrn_dialog.py:202`, `ui/etrn_incoming_dialog.py` | `ui/etrn/profile_dialog.py`, `ui/etrn/incoming_dialog.py` | S1.4 | отдельные окна, сейчас первое живёт внутри 3,5-тысячного файла |
| Шесть блоков формы `_build_document_block`, `_build_organization_block`, `_build_parties_block`, `_add_unloading_row`, `_build_vehicle_block`, `_build_cargo_block`, `_build_loading_block` | `552`, `845`, `927`, `1070`, `1674`, `1972`, `2278` | `ui/etrn/*_block.py` | S1.4 | сборка виджетов — самая объёмная часть файла; данные и логика уйдут в презентер |

## 6. Находки характеризации

### 6.1. Исправлен дефект: импорт входящей ЭТрН падал на КПП заказчика

`_apply_incoming` при пустом наименовании заказчика и наличии `customer.kpp`
в накладной обращался к `self.customer_kpp` — **такого поля в окне нет**
(КПП заказчика берётся из записи справочника или договора). Итог —
`AttributeError: 'EtrnDialog' object has no attribute 'customer_kpp'`:
импорт входящей накладной с КПП заказчика падал в этом сценарии.
Воспроизведено новым тестом `test_apply_incoming_fills_order_customer_and_trailer`,
исправлено удалением двух мёртвых строк (строки 770–771 до правки).

Что осталось как было: наименование, ИНН и телефон заказчика переносятся;
КПП — нет (его некуда ввести в окне). Тест закрепляет: импорт с КПП в
накладной не падает, поля заполняются. В `tests/ui/test_ui_etrn_dialog.py`
добавлено **+5** тестов: `test_edit_profile_saves_and_applies_new_organization`,
`test_open_model_specs_refreshes_empty_cargo_fields`,
`test_apply_incoming_fills_order_customer_and_trailer`,
`test_point_geo_uses_dadata_when_directory_has_no_street`,
`test_generate_refuses_to_overwrite_when_operator_declines`.

### 6.2. Покрытие до/после

| Замер | Statements | Не покрыто | Покрытие |
|---|---:|---:|---:|
| до S1.1 (UI-прогон 0.1) | 1 899 | 313 | 84 % |
| после S1.1 (143 теста) | 1 897 | 254 | **87 %** |

Методы, которые почти не покрывались и закрыты характеризацией:
`_on_edit_profile` 6 % → 100 %, `_on_open_model_specs` 14 % → 100 %,
`_refresh_cargo_from_specs` 10 % → 90 %, `_point_geo` 33 % → 95 %,
`_apply_incoming` 83 % → 100 %, `_generate_one` 69 % → 75 %.

### 6.3. Методы с покрытием < 50 % — что закрыть до переноса

| Метод | Покрытие | Строк | cx | Назначение |
|---|---:|---:|---:|---|
| `EtrnDialog._on_cargo_loading_changed` | 8 % | 15 | 7 | Выбор места погрузки в таблице груза: запоминаем в машине. |
| `EtrnDialog._refresh_cargo_loading_combos` | 9 % | 14 | 6 | Перестраивает списки «Погрузка» в таблице груза. |
| `EtrnDialog._on_cargo_unloading_changed` | 8 % | 15 | 7 | Выбор салона в таблице груза: запоминаем в машине. |
| `EtrnDialog._fill_points_combo` | 11 % | 11 | 7 | Заполняет список точек: «Выгрузка 1 — адрес», data = номер с 1. |
| `EtrnDialog._on_loading_point_changed` | 12 % | 9 | 2 | Смена места погрузки: адрес, дата, время и терминал — из точки. |
| `EtrnDialog._on_unloading_point_changed` | 14 % | 10 | 1 | Смена места выгрузки: грузополучатель из записи справочника. |
| `EtrnDialog._show_files_created` | 9 % | 17 | 1 | Итоговое окно для нескольких файлов: список и «Открыть папку». |
| `EtrnDialog._open_folder` | 12 % | 14 | 3 | Открывает папку в проводнике (Windows) или через QDesktopServices. |

Все они — UI-обвязка (обработчики смены точек/комбо, окна «файлы созданы»,
открытие папки); логика в них минимальна. Перед переносом в S1.4/S1.5 —
по одному характеризационному тесту на метод. Групп без тестов нет: по
итогам замера у всех 112 методов окна была хотя бы одна исполненная строка,
у каждой из 7 групп — свои UI- и/или unit-тесты.

## 7. Тесты по группам

| Группа | Ключевые UI-тесты (`tests/ui/test_ui_etrn_dialog.py`) | Ядро/сервисы |
|---|---|---|
| 1. Каркас и данные | `test_dialog_builds_title_data`, `test_mass_edit_is_used`, `test_dimensions_from_table_reach_data`, `test_window_is_wide` | `test_etrn_build.py` (41) |
| 2. Профиль | `test_only_our_organizations_are_listed`, `test_organization_picked_from_saved`, `test_switch_between_two_organizations`, `test_switch_updates_signer`, `test_profile_dialog_*`, `test_edit_profile_saves_and_applies_new_organization` | `test_etrn_profile.py` (20), `test_etrn_participants.py` (5) |
| 3. Участники | `test_customer_*`, `test_party_phone*`, `test_find_customer_inn*`, `test_customer_combo_*`, `test_customer_manual_entry_is_sent_as_text` | `test_etrn_requisites.py` (10) |
| 4. Груз, ТС, модели | `test_cargo_spec_*`, `test_truck_spec_*`, `test_suggest_specs_*`, `test_tech_*`, `test_lease_*`, `test_watchers_*`, `test_open_model_specs_refreshes_empty_cargo_fields` | `test_etrn_model_specs.py` (14), `test_etrn_model_specs_llm.py` (18), `test_etrn_watchers.py` (7) |
| 5. Маршрут, точки, салоны | `test_salon_*`, `test_find_salon_*`, `test_terminal_*`, `test_unloading_*`, `test_loading_*`, `test_point_record_*`, `test_point_geo_uses_dadata_when_directory_has_no_street` | `test_etrn_salon_lookup.py` (23), `test_etrn_format.py` (24), `test_etrn_fields_map.py` (6) |
| 6. Генерация | `test_check_*`, `test_generate_*`, `test_file_*`, `test_ready_window_*`, `test_second_generation_*`, `test_document_number_*`, `test_generate_refuses_to_overwrite_when_operator_declines` | `test_etrn_t1.py` (50), `test_etrn_validation.py` (5), `test_etrn_scenarios.py` (5), `test_etrn_schematron.py` (10), `test_etrn_naming.py` (9) |
| 7. Импорт входящей | `test_incoming_*`, `test_apply_incoming_*`, `test_split_datetime_*`, `test_apply_incoming_fills_order_customer_and_trailer` | `test_etrn_parser.py` (9), `test_db_etrn_incoming.py` |

## 8. Риски и стоп-условия этапа 1

- **138 → 143 UI-теста** — опора разбиения; любой шаг S1.2–S1.5 обязан
  оставлять их зелёными без переписывания смысла (допустимы только правки
  импортов/точек monkeypatch при переезде модулей).
- **Golden XML:** в S1.2 сравнить XML до/после на фикстурах
  `test_generate_writes_valid_file` и JCS-комплектах (16, 21, 25 от
  26.11.2026) — побайтово; расхождение — откат.
- **Приватная часть:** окно ЭТрН используется в её сценариях через реэкспорт
  `ui.etrn_dialog`; при переезде оставить фасад до S1.6; прогнать приватные
  тесты (базовый результат — `PLAN_A_BASELINE.md` § 6.5).
- **Низкое покрытие обработчиков комбо (8–9 %):** до переноса в S1.5
  добавить характеризационные тесты, иначе регресс не будет виден.
- **Не трогать в этапе 1:** `core/etrn/*` (кроме вынесения разбора входа в
  сервис), `templates/`, `db/crud` (только вызовы из сервиса), правила
  нумерации и формат `ИдФайл` (контракт с Контуром).

## 9. Следующий шаг

**Этап 1 закрыт 17.12.2026 (S1.6 — фасад и отчёт).** Шаги S1.1–S1.6
закрыты; `ui/etrn_dialog` — публичный фасад, `EtrnDialog` остался в нём,
реэкспорты и адреса monkeypatch сохранены. Точка приёмки этапа — живая
проверка ЭТрН оператором (ещё не проводилась). Дальше по плану — этап 2
«Декларативная карта полей бланка», начиная с S2.1 (зафиксировать
golden-эталон; `make_golden.py` не запускать). S2.1–S2.2 — только по
команде Сергея; этап 2 не начат.

---

**Связанные документы:** [PLAN_A.md](PLAN_A.md), [PLAN_A_BASELINE.md](PLAN_A_BASELINE.md), [STATE.md](STATE.md).
