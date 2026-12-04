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

import logging
from typing import Any, Dict, Optional

from PyQt5.QtWidgets import QMessageBox

from core import audit, draft_store
from core.trace import filled_fields_summary

from db import write_access
from db.connection import current_db_path
from db.database import (
    find_organization_id,
    load_organization,
    restore_organization,
    save_contract_with_details,
    save_driver,
    save_driver_vehicle,
    save_organization,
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

    def _draft_payload(self) -> Dict[str, Any]:
        """
        Текущая форма в виде словаря разделов для черновика.

        Точки маршрута кладутся В раздел «contract»: именно оттуда их берёт
        сборка данных (`_collect_data`), и туда же их читает fill_data()
        вкладки «Договор».
        """
        data = self._collect_data()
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
        sections = (
            ("driver", "driver_tab"),
            ("customer", "customer_tab"),
            ("carrier", "carrier_tab"),
            ("contract", "contract_tab"),
        )
        for section, tab_name in sections:
            values = payload.get(section) or {}
            tab = getattr(self, tab_name, None)
            if values and tab is not None:
                tab.fill_data(dict(values))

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

            driver = data.driver
            customer = data.customer
            carrier = data.carrier
            tractor = data.tractor
            trailer = data.trailer

            # Углублённое логирование: по каждому разделу видно, сколько полей
            # заполнено и какие остались пустыми (только имена полей).
            logger.debug(
                f"Сохранение в БД: водитель — {filled_fields_summary(driver)}"
            )
            logger.debug(
                f"Сохранение в БД: заказчик — {filled_fields_summary(customer)}"
            )
            logger.debug(
                f"Сохранение в БД: перевозчик — {filled_fields_summary(carrier)}"
            )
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

            # ── Сохраняем водителя + тягач/прицеп ──
            # Вариант В: ID сохранённых записей сразу попадают в договор
            # (contracts.driver_id / customer_id / carrier_id). Благодаря
            # мягкому удалению ссылка не превратится в «ничто»: даже удалённый
            # из справочника водитель остаётся связанным с историей договоров.
            driver_id = customer_id = carrier_id = None

            if driver.get("full_name"):
                driver_id = save_driver(driver)
                logger.info(f"Водитель сохранён: ID={driver_id}")
                audit.log_event("driver_saved", driver_id=driver_id)

                # ── СОХРАНЯЕМ ТЯГАЧ/ПРИЦЕП ──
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
                    logger.info(
                        f"Тягач/прицеп сохранены для водителя ID={driver_id}"
                    )
                else:
                    logger.info(
                        "Тягач/прицеп НЕ сохранены — пустые поля "
                        "(марка/номер не заполнены)"
                    )
            else:
                logger.info("Водитель не сохранён — ФИО пустое")

            # ── Заказчик ──
            # Автосохранение НЕ создаёт запись в customers: заказчиков в
            # организации всего 2, автосоздание плодит дубли. НО найденная
            # по ИНН/наименованию запись ОБНОВЛЯЕТСЯ данными формы — иначе
            # правки оператора (адрес, банк, руководитель) терялись бы молча.
            # Не нашли — договор сохраняется без ссылки; пользователь
            # добавит заказчика вручную через «База данных», если нужно.
            customer_id = None
            if customer.get("full_name") or customer.get("short_name"):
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
                        "договор сохранится без ссылки. Добавьте заказчика "
                        "через «База данных», если нужно связать."
                    )
            else:
                logger.info("Заказчик в форме пуст — ссылка не записана")

            # ── Перевозчик ──
            # Перевозчик мог быть подставлен из карточки водителя (или
            # загружен из справочника) — тогда договор ссылается на ту же
            # запись, а не на её копию; сама запись при этом обновляется
            # данными формы. Совсем нового перевозчика по-прежнему создаём.
            if carrier.get("full_name") or carrier.get("short_name"):
                carrier_id = self._sync_organization_with_db(
                    carrier, is_carrier=True
                )
            else:
                logger.info("Перевозчик не сохранён — наименование пустое")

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
            contract_id = save_contract_with_details(
                contract, data.loadings, data.unloadings, all_vehicles
            )
            if all_vehicles:
                logger.info(f"Сохранено ТС: {len(all_vehicles)}")
            logger.info(
                f"Договор сохранён: ID={contract_id}, №={contract.get('number')}"
            )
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
