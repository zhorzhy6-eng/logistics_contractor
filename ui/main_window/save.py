# -*- coding: utf-8 -*-
"""
Сохранение данных формы в справочники и в договоры.

Этап 6 (16.10.2026), подэтап 1.E: сюда переехали из прежнего
`ui/main_window.py` методы кнопки «Сохранить в базу». Логика не менялась —
только переезд.

Порядок сохранения (важен, менять нельзя):
  1. водитель (`save_driver`) + тягач/полуприцеп (`save_driver_vehicle`);
  2. заказчик — только ОБНОВЛЕНИЕ найденной записи (`create=False`):
     автосоздание плодило дубли, заказчиков в справочнике всего два;
  3. перевозчик — обновление найденной записи либо создание новой;
  4. ссылки на справочник попадают в договор (`bind_reference_ids`);
  5. сам договор с точками маршрута и таблицей ТС
     (`save_contract_with_details`).
"""

import json
import logging
from typing import Any, Dict, List, Optional

from PyQt5.QtWidgets import QMessageBox

from core import audit, draft_store
from core.data.contract_data import ContractData
from core.trace import filled_fields_summary

from db import write_access
from db.connection import current_db_path
from db.database import (
    find_contract_id,
    find_driver_id,
    find_organization_id,
    load_contract,
    load_organization,
    restore_organization,
    save_contract_with_details,
    save_driver,
    save_driver_vehicle,
    save_organization,
    update_contract_with_details,
    update_organization,
)

# Имя логгера задано ЯВНО (а не __name__): после переезда в пакет
# `ui.main_window.save` прежние записи выпали бы из настройки
# `config/logging_config.py` (APP_LOGGERS = "core", "ui", "db", ...).
logger = logging.getLogger("ui.main_window")


class SaveMixin:
    """
    Сохранение формы в базу: справочники, ссылки и договор.

    Своего `__init__` у миксина нет: вкладки, статус-бар и клиента готовит
    `MainWindow.__init__` вместе с `LayoutMixin` и `SettingsMixin`.
    """

    #: Как часто сохранять черновик формы (шаг «автосохранение», 04.12.2026).
    #: 30 секунд — компромисс: чаще — лишняя запись на диск, реже — теряется
    #: больше ввода при аварийном завершении.
    AUTOSAVE_INTERVAL_MS = 30 * 1000

    # ---------------------------------------------------------
    # Черновик формы (автосохранение)
    # ---------------------------------------------------------
    def _init_autosave(self) -> None:
        """Запускает периодическое сохранение черновика формы."""
        from PyQt5.QtCore import QTimer

        self._autosave_timer = QTimer(self)
        self._autosave_timer.setInterval(self.AUTOSAVE_INTERVAL_MS)
        self._autosave_timer.timeout.connect(self._autosave_draft)
        self._autosave_timer.start()
        logger.debug("Автосохранение черновика включено")

    def _payload_from_data(self, data: ContractData) -> Dict[str, Any]:
        """
        Собранная форма в виде словаря разделов.

        Один и тот же вид у черновика (`_draft_payload`) и у снимка договора
        (`_form_snapshot`): снимок кладётся в журнал, и журнал восстанавливает
        по нему вкладки тем же `_apply_draft`.

        Точки маршрута кладутся В раздел «contract»: именно оттуда их берёт
        сборка данных (`_collect_data`), и туда же их читает fill_data()
        вкладки «Договор».
        """
        contract = dict(data.contract or {})
        contract["loadings"] = [dict(point) for point in (data.loadings or [])]
        contract["unloadings"] = [dict(point) for point in (data.unloadings or [])]
        return {
            "driver": dict(data.driver or {}),
            "customer": dict(data.customer or {}),
            "carrier": dict(data.carrier or {}),
            "vehicles": [dict(vehicle) for vehicle in (data.vehicles or [])],
            "tractor": dict(data.tractor or {}),
            "trailer": dict(data.trailer or {}),
            "contract": contract,
        }

    def _draft_payload(self) -> Dict[str, Any]:
        """Текущая форма в виде словаря разделов для черновика."""
        return self._payload_from_data(self._collect_data())

    def _form_snapshot(self, data: ContractData) -> str:
        """
        JSON-снимок формы для журнала договоров.

        По нему журнал восстанавливает все вкладки: справочники к моменту
        восстановления могли измениться (водителя переименовали, перевозчика
        удалили), а снимок помнит, что было в форме при создании договора.

        В лог снимок не пишется (ПДн, AGENTS.md § 4); в базу — только он.
        """
        try:
            return json.dumps(
                self._payload_from_data(data), ensure_ascii=False, default=str
            )
        except (TypeError, ValueError):
            logger.warning("Снимок формы не собран — журнал восстановит по таблицам")
            return ""

    def _autosave_draft(self) -> None:
        """
        Сохраняет черновик, если форма не пустая и изменилась.

        Пустую форму не пишем: иначе после каждого запуска появлялся бы
        вопрос «восстановить несохранённую форму?» без данных. Не пишем и
        тот случай, когда форма не менялась с момента сохранения в базу или
        создания договора: черновик уже удалён, и возвращать его не нужно.
        """
        try:
            payload = self._draft_payload()
        except Exception:  # noqa: BLE001 — автосохранение не должно мешать работе
            logger.warning("Черновик: данные формы не собраны", exc_info=True)
            return
        if not draft_store.has_meaningful_data(payload):
            return
        if self._draft_signature(payload) == getattr(
            self, "_draft_cleared_signature", ""
        ):
            return
        try:
            draft_store.save_draft(payload)
        except Exception:  # noqa: BLE001 — сбой записи не роняет окно
            logger.warning("Черновик: не удалось сохранить", exc_info=True)

    @staticmethod
    def _draft_signature(payload: Dict[str, Any]) -> str:
        """Отпечаток состояния формы: по нему видно, менялась ли она."""
        import hashlib
        import json

        encoded = json.dumps(
            payload, ensure_ascii=False, sort_keys=True, default=str
        )
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def _apply_draft(self, payload: Dict[str, Any]) -> None:
        """
        Раскладывает черновик по вкладкам формы.

        Используются те же fill_data(), что и при распознавании: пустые
        значения они пропускают, а маршрут и машины пересобираются после
        заполнения (списки точек должны знать про точки маршрута).
        """
        # Заказчик (09.12.2026) — не вкладка, а селектор: его данные
        # ставятся отдельно, ниже.
        sections = (
            ("driver", "driver_tab"),
            ("carrier", "carrier_tab"),
            ("contract", "contract_tab"),
        )
        for section, tab_name in sections:
            values = payload.get(section) or {}
            tab = getattr(self, tab_name, None)
            if values and tab is not None:
                tab.fill_data(dict(values))

        customer = payload.get("customer") or {}
        contract_tab = getattr(self, "contract_tab", None)
        if contract_tab is not None:
            if customer:
                contract_tab.select_customer_record(dict(customer))
            else:
                contract_tab.clear_customer()

        vehicles = payload.get("vehicles") or []
        vehicles_tab = getattr(self, "vehicles_tab", None)
        if vehicles and vehicles_tab is not None:
            vehicles_tab.fill_data([dict(vehicle) for vehicle in vehicles])

        tractor = payload.get("tractor") or {}
        trailer = payload.get("trailer") or {}
        trailer_tab = getattr(self, "trailer_tab", None)
        if (tractor or trailer) and trailer_tab is not None:
            trailer_tab.fill_data(dict(tractor), dict(trailer))

        # Точки маршрута → списки «Погрузка/Выгрузка» в таблице ТС.
        self._sync_loadings_to_vehicles()
        self._sync_unloadings_to_vehicles()

    def _maybe_restore_draft(self) -> bool:
        """
        Спрашивает оператора, восстанавливать ли черновик прошлого запуска.

        Вызывается ОДИН раз при запуске программы (main.py), а не из
        `__init__` окна: в тестах окно строится сотни раз, и модальный
        вопрос там не нужен.

        :return: True, если данные восстановлены.
        """
        document = draft_store.load_draft()
        if document is None:
            return False

        payload = document.get("data") or {}
        if not draft_store.has_meaningful_data(payload):
            draft_store.clear_draft()
            return False

        saved_at = draft_store.describe_saved_at(document)
        answer = QMessageBox.question(
            self,
            "Несохранённая форма",
            "При прошлом запуске форма осталась заполненной.\n"
            f"Данные сохранены {saved_at or 'в прошлый раз'}.\n\n"
            "Восстановить их?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )
        if answer != QMessageBox.Yes:
            draft_store.clear_draft()
            logger.info("Черновик формы: оператор отказался восстанавливать")
            return False

        try:
            self._apply_draft(payload)
        except Exception:  # noqa: BLE001 — черновик не должен мешать запуску
            logger.exception("Черновик формы: не удалось восстановить")
            QMessageBox.warning(
                self, "Несохранённая форма",
                "Не удалось восстановить черновик — форма останется пустой.",
            )
            return False

        draft_store.clear_draft()
        self.statusBar().showMessage("Форма восстановлена из черновика", 5000)
        logger.info("Черновик формы: данные восстановлены")
        return True

    def _clear_draft(self) -> None:
        """
        Удаляет черновик: данные уже сохранены в базу или договор создан.

        Перед удалением запоминается отпечаток ТЕКУЩЕЙ формы: иначе
        автосохранение через 30 секунд вернуло бы черновик обратно, и при
        следующем запуске программа спросила бы про уже сданную работу.
        """
        try:
            self._draft_cleared_signature = self._draft_signature(
                self._draft_payload()
            )
        except Exception:  # noqa: BLE001 — отпечаток не важнее очистки
            self._draft_cleared_signature = ""
        draft_store.clear_draft()

    def _sync_organization_with_db(
        self, org: Dict[str, Any], is_carrier: bool, create: bool = True
    ) -> Optional[int]:
        """
        Приводит запись справочника в соответствие с данными формы.

        Логика одна для перевозчика и заказчика:

          * организация ищется по реквизитам формы (`find_organization_id`:
            ИНН, затем полное наименование);
          * НАЙДЕНА — ОБНОВЛЯЕТСЯ данными формы. Раньше найденная запись
            просто пропускалась, и правки оператора (телефон, КПП, банк)
            терялись: писало «Перевозчик найден в справочнике», а в базе
            оставалось старое значение;
          * НЕ найдена — создаётся новая (`create=True`) либо договор
            сохраняется без ссылки (`create=False`, так ведёт себя заказчик:
            автосоздание плодило дубли — ШАГ «Заказчик без дублей»);
          * мягко удалённая запись возвращается в справочник: иначе «Успех»
            печатался бы про запись, которой в дереве базы не видно (так и
            выглядел баг «перевозчик не сохранился» — запись с тем же ИНН
            лежала удалённой, обновления не было, а в справочнике её нет).

        :return: id записи справочника или None, если её нет и создавать
            не разрешено (либо создать не удалось).
        """
        title = "Перевозчик" if is_carrier else "Заказчик"

        existing_id = find_organization_id(org, is_carrier=is_carrier)
        if not existing_id:
            if not create:
                logger.info(
                    f"{title} не найден в справочнике — запись не создана, "
                    f"договор сохранится без ссылки"
                )
                return None

            record_id = save_organization(org, is_carrier=is_carrier)
            logger.info(f"{title} сохранён: ID={record_id}")
            return record_id

        # Существующая запись: форма — источник правды, поэтому обновляем.
        # Прочитанная ДО обновления запись нужна ради флага is_deleted.
        was_deleted = bool(
            (self._safe_organization_record(existing_id, is_carrier) or {}).get(
                "is_deleted"
            )
        )

        if not update_organization(existing_id, org, is_carrier=is_carrier):
            logger.error(
                f"{title}: не удалось обновить запись ID={existing_id} — "
                f"в справочнике остались прежние данные"
            )
            return existing_id

        logger.info(f"{title} обновлён: ID={existing_id}")
        if was_deleted and restore_organization(existing_id, is_carrier=is_carrier):
            logger.info(f"{title} возвращён в справочник: ID={existing_id}")

        return existing_id

    @staticmethod
    def _safe_organization_record(
        org_id: int, is_carrier: bool
    ) -> Optional[Dict[str, Any]]:
        """Запись справочника по id (включая мягко удалённую) или None."""
        try:
            return load_organization(org_id, is_carrier=is_carrier)
        except Exception as e:  # noqa: BLE001 — чтение не должно мешать записи
            logger.warning(f"Не удалось прочитать организацию ID={org_id}: {e}")
            return None

    def _on_save_to_db(self):
        logger.info("Нажата кнопка «Сохранить в базу»")
        self._log_ui_action("нажата кнопка «Сохранить в базу»")
        try:
            logger.info("Сохранение в базу: сбор данных")
            data = self._collect_data()

            # Перевозчик из карточки водителя: подстановка в пустое поле или
            # предупреждение о расхождении (ШАГ «Привязка водителей»).
            data = self._check_driver_carrier_match(data)
            if data is None:
                self.statusBar().showMessage(
                    "Не сохранено — перевозчики не совпадают", 5000
                )
                return

            contract_id = self._save_contract_to_db(data)
            if contract_id is None:
                return

            self._mark_saved()
            # Данные уже в базе — черновик больше не нужен (в нём ПДн).
            self._clear_draft()
            self._refresh_status_indicators()
            QMessageBox.information(self, "Успех", "Данные сохранены в базу!")
        except Exception as e:
            logger.exception("Ошибка при сохранении в базу")
            audit.log_event("database_save_failed", result="error")
            # «attempt to write a readonly database» и «database is locked»
            # переводятся в объяснение с шагами: вторая копия программы,
            # атрибут «только чтение», антивирус (db/write_access.py).
            QMessageBox.critical(
                self, "Ошибка", write_access.save_error_text(e, current_db_path())
            )

    def _save_contract_to_db(
        self,
        data: ContractData,
        ride_folder: str = "",
        references: str = "full",
    ) -> Optional[int]:
        """
        Записывает собранную форму в справочники и в договор. Без диалогов.

        Одна и та же запись делается из двух мест:

          * кнопка «Сохранить в базу» (`_on_save_to_db`) — со справочниками;
          * создание договора (`ContractMixin._on_create_contract`) — чтобы
            документ и строка журнала появлялись вместе. До 08.12.2026
            «Создать договор» в базу не писал ничего, и в журнале не было
            половины договоров (из 25 созданных документов — 12).

        Один договор — одна строка журнала: сначала пробуем запись, которую
        это окно уже сохраняло (`_existing_contract_id`), затем ищем по номеру,
        дате и типу. Раньше каждое нажатие добавляло новую строку, и в журнале
        оператора висели дубли.

        :param data: собранная форма (ContractData);
        :param ride_folder: настоящая папка рейса готового документа; пусто —
            папка не трогается (кнопка «Сохранить в базу» документа не знает);
        :param references: «full» — справочники обновляются как у кнопки
            «Сохранить в базу»; «find» — только поиск существующих записей
            (генерация документа не должна молча править справочники: у
            заказчика и перевозчика полный UPDATE затирает поля, которых нет
            в форме — банк, адрес, руководителя).
        :return: ID договора.
        """
        driver = data.driver
        customer = data.customer
        carrier = data.carrier
        tractor = data.tractor
        trailer = data.trailer

        # Углублённое логирование: по каждому разделу видно, сколько полей
        # заполнено и какие остались пустыми (только имена полей).
        logger.debug(f"Сохранение в БД: водитель — {filled_fields_summary(driver)}")
        logger.debug(f"Сохранение в БД: заказчик — {filled_fields_summary(customer)}")
        logger.debug(f"Сохранение в БД: перевозчик — {filled_fields_summary(carrier)}")
        logger.debug(
            f"Сохранение в БД: тягач — {filled_fields_summary(tractor)} | "
            f"полуприцеп — {filled_fields_summary(trailer)}"
        )
        logger.debug(
            f"Сохранение в БД: перевозимых ТС — "
            f"{len(data.vehicles) if isinstance(data.vehicles, list) else 0} | "
            f"погрузок — {len(data.loadings)} | "
            f"выгрузок — {len(data.unloadings)}"
        )

        write_books = references == "full"
        driver_id = self._save_driver_reference(
            data, write_vehicle=write_books
        )
        customer_id = self._save_customer_reference(customer, write=write_books)
        carrier_id = self._save_carrier_reference(carrier, write=write_books)

        # ── Ссылки договора на справочник (вариант В) ──
        data.bind_reference_ids(
            driver_id=driver_id,
            customer_id=customer_id,
            carrier_id=carrier_id,
        )

        # ── Перевозимые ТС + тягач/прицеп (для общей таблицы) ──
        all_vehicles = data.to_vehicle_rows()

        # ── Договор ──
        contract = data.to_db_dict()
        # Ключ типа договора (шаг «журнал договоров», 04.12.2026): по нему
        # журнал показывает вид и фильтрует список. В ContractData типа
        # нет — его знает ОКНО (CONTRACT_TYPE), поэтому дописываем здесь.
        contract["contract_type"] = str(self.CONTRACT_TYPE or "")
        # Снимок формы: по нему журнал восстанавливает все вкладки.
        contract["form_data"] = self._form_snapshot(data)
        # Папка рейса — только когда она известна (после генерации).
        if ride_folder:
            contract["ride_folder"] = str(ride_folder)

        existing_id = self._existing_contract_id(contract, ride_folder)
        if existing_id:
            contract_id = update_contract_with_details(
                existing_id, contract, data.loadings, data.unloadings,
                all_vehicles,
            )
            logger.info(
                f"Договор обновлён (запись уже была в журнале): "
                f"ID={contract_id}, №={contract.get('number')}"
            )
        else:
            contract_id = save_contract_with_details(
                contract, data.loadings, data.unloadings, all_vehicles
            )
            logger.info(
                f"Договор сохранён: ID={contract_id}, №={contract.get('number')}"
            )

        self._last_saved_contract_id = contract_id
        if all_vehicles:
            logger.info(f"Сохранено ТС: {len(all_vehicles)}")
        logger.debug(
            f"Сохранение в БД: договор — {filled_fields_summary(contract)} | "
            f"ID={contract_id} | строк ТС={len(all_vehicles)} | "
            f"ссылки: driver_id={data.driver_id}, "
            f"customer_id={data.customer_id}, carrier_id={data.carrier_id}"
        )
        audit.log_event(
            "saved_to_db",
            contract_id=contract_id,
            contract_number=contract.get("number", ""),
            entities="driver,customer,carrier,vehicles,contract",
            count=len(all_vehicles),
        )
        return contract_id

    def _existing_contract_id(
        self, contract: Dict[str, Any], ride_folder: str = ""
    ) -> Optional[int]:
        """
        Строка журнала, которую надо ОБНОВИТЬ вместо вставки новой (или None).

        Два источника:

          1. `_last_saved_contract_id` — запись, которую это окно уже сохраняло
             (кнопкой, генерацией или «Открыть в форме»). Если оператор
             поправил номер или дату, поиск по ключу её бы не нашёл и появился
             бы дубль — поэтому сначала пробуем её;
          2. `find_contract_id` — номер, дата и тип (когда окно перезапускали).

        Защита от ложного склеивания: номер договора — дата + СЛУЧАЙНОЕ число
        (`ui/tabs/contract_tab.py`), поэтому у двух разных договоров одного дня
        номер может совпасть. Если у найденной строки уже есть папка рейса, а
        новый документ лежит в ДРУГОЙ папке — это разные документы, и строку
        перезаписывать нельзя: вставляем новую.

        :return: ID договора для обновления или None.
        """
        number = str(contract.get("number") or "").strip()
        contract_type = str(contract.get("contract_type") or "").strip()

        candidates: List[int] = []
        last_id = getattr(self, "_last_saved_contract_id", None)
        if last_id:
            candidates.append(int(last_id))
        found_id = find_contract_id(
            number, contract.get("date"), contract_type
        )
        if found_id and found_id not in candidates:
            candidates.append(int(found_id))

        for candidate in candidates:
            stored = load_contract(candidate)
            if stored is None:
                continue
            if str(stored.get("contract_number") or "").strip() != number:
                continue
            stored_type = str(stored.get("contract_type") or "").strip()
            if contract_type and stored_type and stored_type != contract_type:
                continue
            stored_folder = str(stored.get("ride_folder") or "").strip()
            new_folder = str(ride_folder or "").strip()
            if stored_folder and new_folder and stored_folder != new_folder:
                # Тот же номер, но документ уже лёг в другую папку — это
                # другой договор, а не повторное сохранение.
                logger.warning(
                    "Журнал: номер договора совпал с другой записью — "
                    "создаётся новая строка"
                )
                continue
            return candidate
        return None

    def _save_driver_reference(
        self, data: ContractData, write_vehicle: bool = True
    ) -> Optional[int]:
        """
        Водитель формы — в справочник (найти существующего или создать).

        До 08.12.2026 здесь всегда вызывался `save_driver`, а он только
        вставляет строку: в базе оператора накопилось 77 водителей при ~59
        сохранениях (Солтаев — 4 записи). Теперь сначала ищется запись с тем
        же ФИО и паспортом (`find_driver_id`), и только если её нет —
        создаётся новая.

        Найденная запись НЕ перезаписывается: форма могла прийти частичной
        (распознавание заполнило не всё), и сохранение стерло бы паспортные
        данные из справочника. Обратная сторона честно: правки карточки
        водителя из формы тоже не применяются — для этого есть «База данных».

        :param write_vehicle: писать ли тягач/полуприцеп водителя. При
            генерации документа — нет: форма могла быть заполнена частично, а
            `save_driver_vehicle` перезаписывает все восемь полей сразу.
        """
        driver = data.driver
        if not driver.get("full_name"):
            logger.info("Водитель не сохранён — ФИО пустое")
            return None

        driver_id = find_driver_id(
            driver.get("full_name"),
            driver.get("passport_number"),
            driver.get("passport_series"),
        )
        if driver_id:
            logger.info(f"Водитель найден в справочнике: ID={driver_id}")
            audit.log_event("driver_found", driver_id=driver_id)
        else:
            driver_id = save_driver(driver)
            logger.info(f"Водитель сохранён: ID={driver_id}")
            audit.log_event("driver_saved", driver_id=driver_id)

        if not write_vehicle:
            return driver_id

        # ── СОХРАНЯЕМ ТЯГАЧ/ПРИЦЕП ──
        tractor = data.tractor
        trailer = data.trailer
        tractor_plate = (tractor.get("plate_number") or "").strip()
        trailer_plate = (trailer.get("plate_number") or "").strip()
        tractor_brand = (tractor.get("brand_model") or "").strip()
        trailer_brand = (trailer.get("brand_model") or "").strip()

        if tractor_plate or trailer_plate or tractor_brand or trailer_brand:
            save_driver_vehicle(driver_id, {
                "tractor_brand": tractor_brand,
                "tractor_plate": tractor_plate,
                "tractor_color": (tractor.get("color") or "").strip(),
                "tractor_year": str(tractor.get("year", "") or ""),
                "trailer_brand": trailer_brand,
                "trailer_plate": trailer_plate,
                "trailer_color": (trailer.get("color") or "").strip(),
                "trailer_year": str(trailer.get("year", "") or ""),
            })
            logger.info(f"Тягач/прицеп сохранены для водителя ID={driver_id}")
        else:
            logger.info(
                "Тягач/прицеп НЕ сохранены — пустые поля "
                "(марка/номер не заполнены)"
            )
        return driver_id

    def _save_customer_reference(
        self, customer: Dict[str, Any], write: bool = True
    ) -> Optional[int]:
        """
        Заказчик формы — в справочник (только обновление найденной записи).

        Автосохранение НЕ создаёт запись в customers: заказчиков в
        организации всего 2, автосоздание плодит дубли. НО найденная
        по ИНН/наименованию запись ОБНОВЛЯЕТСЯ данными формы — иначе
        правки оператора (адрес, банк, руководитель) терялись бы молча.
        Не нашли — договор сохраняется без ссылки; пользователь заведёт
        заказчика кнопкой «Реквизиты…» на вкладке «Договор» (09.12.2026).

        :param write: False — только поиск существующей записи (генерация
            документа не должна править справочник).
        """
        if not (customer.get("full_name") or customer.get("short_name")):
            logger.info("Заказчик в форме пуст — ссылка не записана")
            return None

        if not write:
            customer_id = find_organization_id(customer, is_carrier=False)
            logger.info(
                f"Заказчик: ссылка без правки справочника (ID={customer_id})"
            )
            return customer_id

        customer_id = self._sync_organization_with_db(
            customer, is_carrier=False, create=False
        )
        if customer_id:
            logger.info(
                f"Заказчик в справочнике: ID={customer_id}, "
                f"ссылка записана в договор"
            )
        else:
            logger.info(
                "Заказчик не найден в справочнике — запись не создана, "
                "договор сохранится без ссылки. Заведите его кнопкой "
                "через «База данных», если нужно связать."
            )
        return customer_id

    def _save_carrier_reference(
        self, carrier: Dict[str, Any], write: bool = True
    ) -> Optional[int]:
        """
        Перевозчик формы — в справочник (обновление найденного или создание).

        Перевозчик мог быть подставлен из карточки водителя (или загружен из
        справочника) — тогда договор ссылается на ту же запись, а не на её
        копию; сама запись при этом обновляется данными формы. Совсем нового
        перевозчика по-прежнему создаём.

        :param write: False — только поиск существующей записи.
        """
        if not (carrier.get("full_name") or carrier.get("short_name")):
            logger.info("Перевозчик не сохранён — наименование пустое")
            return None
        if not write:
            carrier_id = find_organization_id(carrier, is_carrier=True)
            logger.info(
                f"Перевозчик: ссылка без правки справочника (ID={carrier_id})"
            )
            return carrier_id
        return self._sync_organization_with_db(carrier, is_carrier=True)

