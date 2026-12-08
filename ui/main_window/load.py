# -*- coding: utf-8 -*-
"""
Загрузка записей справочника в форму: водитель, заказчик, перевозчик.

Этап 6 (16.10.2026), подэтап 1.F: сюда переехали из прежнего
`ui/main_window.py` методы менеджера базы. Логика не менялась — только
переезд.

Особенность этого блока: функции базы импортированы в ЭТОТ модуль и
вызываются по короткому имени (`load_organization_by_id(...)`) — так тест
может подменить функцию:
`monkeypatch.setattr(ui.main_window.load, "load_organization_by_id", …)`
(см. `tests/test_ui_main_window_load_driver_carrier.py`).

⚠️ Подменять надо ИМЕННО ЭТОТ модуль. Реэкспорт в `ui/main_window/__init__.py`
(оставлен ради прежнего вида одиночного модуля) вызов НЕ перехватывает:
`monkeypatch.setattr(ui.main_window, "load_organization_by_id", …)` меняет
атрибут пакета, а `_load_driver_from_db` читает своё глобальное имя.
Проверено пробой: после подмены пакета `ui.main_window.load.
load_organization_by_id` остаётся прежней функцией.
"""

import logging
from typing import Any, Dict, List

from PyQt5.QtWidgets import QMessageBox

from core import draft_store
from core.vat import split_carrier_type

from db.database import (
    find_organization_id,
    load_contract_bundle,
    load_driver,
    load_driver_vehicle,
    load_organization_by_id,
    save_organization,
    update_organization,
)

from ui.db_manager_dialog import DbManagerDialog

# Имя логгера задано ЯВНО (а не __name__): после переезда в пакет
# `ui.main_window.load` прежние записи выпали бы из настройки
# `config/logging_config.py` (APP_LOGGERS = "core", "ui", "db", ...).
logger = logging.getLogger("ui.main_window")


class LoadMixin:
    """
    Загрузка записей справочника: водитель, заказчик, перевозчик.

    Своего `__init__` у миксина нет: вкладки и статус-бар готовит
    `MainWindow.__init__` вместе с `LayoutMixin`.
    """

    def _on_open_db_manager(self):
        logger.info("Открытие менеджера базы данных")
        self._log_ui_action("нажата кнопка «База данных»")
        try:
            dialog = DbManagerDialog(
                self,
                on_load_driver=self._load_driver_from_db,
                on_load_customer=self._load_customer_from_db,
                on_load_carrier=self._load_carrier_from_db,
            )
            logger.info(
                f"DbManagerDialog создан: "
                f"on_load_driver={dialog.on_load_driver is not None}, "
                f"on_load_customer={dialog.on_load_customer is not None}, "
                f"on_load_carrier={dialog.on_load_carrier is not None}"
            )
            dialog.exec_()
        except Exception as e:
            logger.exception("Ошибка при открытии менеджера БД")
            QMessageBox.critical(
                self, "Ошибка", f"Не удалось открыть базу:\n{e}"
            )

    def _load_driver_from_db(self, driver: Dict[str, Any]):
        logger.info(
            f"Загрузка водителя из БД: ID={driver.get('id')}"
        )
        self._log_ui_action("загрузка водителя из БД", id=driver.get("id"))

        try:
            # Полное соответствие записи из справочника (см. комментарий
            # в _load_customer_from_db про частичное заполнение).
            self.driver_tab.clear()
            # Справочник перевозчиков мог пополниться, пока окно открыто
            # (перевозчиков заводят в «Менеджере базы» прямо во время
            # работы): без перечитывания привязка водителя не нашлась бы
            # в списке и вкладка показала бы «— не указан —».
            self.driver_tab.fill_carriers()
            self.driver_tab.fill_data(driver)
            self.trailer_tab.clear()

            driver_id = driver.get("id")
            if driver_id:
                try:
                    vehicle = load_driver_vehicle(driver_id)
                    if vehicle:
                        tractor = {
                            "brand_model": vehicle.get("tractor_brand", "") or "",
                            "plate_number": vehicle.get("tractor_plate", "") or "",
                            "color": vehicle.get("tractor_color", "") or "",
                            "year": vehicle.get("tractor_year", 0) or 0,
                        }
                        trailer = {
                            "brand_model": vehicle.get("trailer_brand", "") or "",
                            "plate_number": vehicle.get("trailer_plate", "") or "",
                            "color": vehicle.get("trailer_color", "") or "",
                            "year": vehicle.get("trailer_year", 0) or 0,
                        }
                        self.trailer_tab.fill_data(tractor, trailer)
                        logger.info(
                            f"Тягач/прицеп подгружены для водителя ID={driver_id}"
                        )
                    else:
                        logger.info(
                            f"Для водителя ID={driver_id} нет данных о ТС"
                        )
                except Exception as e:
                    logger.exception(
                        f"Не удалось загрузить ТС водителя ID={driver_id}: {e}"
                    )

            # ── Подтянуть перевозчика водителя (если привязан) ──
            # Раньше грузился только водитель, а перевозчик (даже если он
            # есть в карточке) не подставлялся — приходилось выбирать вручную.
            # Теперь привязка используется автоматически, и мягко удалённый
            # перевозчик тоже (load_organization_by_id читает запись по ID).
            carrier_id = driver.get("default_carrier_id")
            if carrier_id:
                try:
                    carrier = load_organization_by_id(
                        carrier_id, is_carrier=True
                    )
                    if carrier:
                        self.carrier_tab.clear()
                        self.carrier_tab.fill_data(carrier)
                        self._sync_contract_form_type()
                        logger.info(
                            f"Перевозчик подтянут из водителя: ID={carrier_id}"
                        )
                        self._log_ui_action(
                            "перевозчик подтянут из карточки водителя",
                            id=carrier_id,
                        )
                except Exception as e:  # noqa: BLE001 — водителя грузим дальше
                    logger.exception(
                        f"Не удалось подтянуть перевозчика ID={carrier_id}: {e}"
                    )

            self.tabs.setCurrentWidget(self.driver_tab)

            self.statusBar().showMessage(
                f"Загружен водитель: {driver.get('full_name', '')}", 5000
            )
        except Exception as e:
            logger.exception("Ошибка загрузки водителя из БД")
            QMessageBox.critical(
                self, "Ошибка",
                f"Не удалось загрузить водителя:\n{e}"
            )

    def _load_customer_from_db(self, customer: Dict[str, Any]):
        """
        Заказчик из справочника — в форму (09.12.2026).

        Вкладки «Заказчик» больше нет: заказчик выбирается селектором на
        вкладке «Договор», а здесь синхронизируются селектор и модель
        данных (реквизиты уходят в договор).
        """
        logger.info(
            f"Загрузка заказчика из БД: ID={customer.get('id')}"
        )
        self._log_ui_action("загрузка заказчика из БД", id=customer.get("id"))
        try:
            self.contract_tab.select_customer_record(dict(customer or {}))
            self.tabs.setCurrentWidget(self.contract_tab)
            self.statusBar().showMessage(
                f"Загружен заказчик: {customer.get('full_name', '')}", 5000
            )
        except Exception as e:
            logger.exception("Ошибка загрузки заказчика из БД")
            QMessageBox.critical(
                self, "Ошибка",
                f"Не удалось загрузить заказчика:\n{e}"
            )

    # ---------------------------------------------------------
    # Заказчик: выбор селектором и карточка реквизитов (09.12.2026)
    # ---------------------------------------------------------

    def _last_customer_id(self) -> Any:
        """Заказчик, выбранный в прошлый раз (для нового договора)."""
        try:
            saved = self.settings_service.get("ui_customer_id", "")
        except Exception:  # noqa: BLE001 — настройки не важнее запуска
            return ""
        return str(saved or "")

    def _remember_customer_id(self, customer_id: Any) -> None:
        """Запоминает выбор заказчика между запусками программы."""
        try:
            self.settings_service.update({"ui_customer_id": str(customer_id or "")})
        except Exception as error:  # noqa: BLE001
            logger.warning(f"Заказчик: выбор не сохранён в настройках ({error})")

    def _on_customer_selected(self, record: Any) -> None:
        """
        Селектор выбрал заказчика — заполняем модель данных формы.

        `self.customer_tab` больше не показывается, но остаётся моделью:
        из неё берут реквизиты сбор данных, зеркало и инструменты агента.
        """
        values = dict(record or {})
        try:
            self.customer_tab.clear()
            if values:
                self.customer_tab.fill_data(values)
            customer_id = values.get("id")
            if customer_id not in (None, ""):
                self._remember_customer_id(customer_id)
            logger.info(
                "Договор: заказчик %r (ID=%s)",
                values.get("short_name") or values.get("full_name") or "—",
                customer_id,
            )
        except Exception as error:  # noqa: BLE001 — модель не важнее работы
            logger.warning(f"Заказчик: модель данных не заполнена ({error})")

    def _on_customer_details_requested(self, record: Any) -> None:
        """
        Кнопка «Реквизиты…»: карточка заказчика с сохранением в справочник.

        Пустой словарь — завести нового заказчика: запись создаётся только по
        явному нажатию «Сохранить» в карточке.
        """
        from ui.customer_details_dialog import CustomerDetailsDialog

        values = dict(record or {})
        self._log_ui_action("заказчик: карточка реквизитов", id=values.get("id"))
        dialog = CustomerDetailsDialog(values, parent=self)
        if dialog.exec_() != dialog.Accepted:
            return

        data = dialog.customer_data()
        if not (data.get("full_name") or data.get("short_name")):
            QMessageBox.warning(
                self, "Заказчик",
                "Не заполнено наименование заказчика — запись не сохранена.",
            )
            return

        try:
            customer_id = self._save_customer_card(values.get("id"), data)
        except Exception as error:  # noqa: BLE001 — окно не должно падать
            logger.exception("Заказчик: карточка не сохранена")
            QMessageBox.critical(
                self, "Ошибка",
                f"Не удалось сохранить реквизиты заказчика:\n{error}",
            )
            return

        self.contract_tab.load_customers(preferred_id=customer_id)
        self._load_customer_from_db(
            load_organization_by_id(int(customer_id), is_carrier=False) or data
        )
        self.statusBar().showMessage(
            f"Реквизиты заказчика сохранены: {data.get('full_name', '')}", 6000
        )

    def _save_customer_card(self, customer_id: Any, data: Dict[str, Any]) -> int:
        """
        Сохраняет карточку заказчика: существующую обновляет, новую создаёт.

        Поиск до создания — по ИНН/наименованию (`find_organization_id`):
        иначе каждая правка карточки заводила бы дубль в справочнике.
        """
        if customer_id not in (None, ""):
            if not update_organization(int(customer_id), data, is_carrier=False):
                raise RuntimeError("запись не обновлена")
            logger.info(f"Заказчик: карточка обновлена (ID={customer_id})")
            return int(customer_id)

        found = find_organization_id(data, is_carrier=False)
        if found:
            update_organization(int(found), data, is_carrier=False)
            logger.info(f"Заказчик: карточка обновлена по реквизитам (ID={found})")
            return int(found)

        created = save_organization(data, is_carrier=False)
        logger.info(f"Заказчик: заведена новая запись (ID={created})")
        return int(created)

    def _load_carrier_from_db(self, carrier: Dict[str, Any]):
        logger.info(
            f"Загрузка перевозчика из БД: ID={carrier.get('id')}"
        )
        self._log_ui_action("загрузка перевозчика из БД", id=carrier.get("id"))
        try:
            self.carrier_tab.clear()
            self.carrier_tab.fill_data(carrier)
            self._apply_party_type(self.carrier_tab, carrier)
            self._sync_contract_form_type()
            self.tabs.setCurrentWidget(self.carrier_tab)
            self.statusBar().showMessage(
                f"Загружен перевозчик: {carrier.get('full_name', '')}", 5000
            )
        except Exception as e:
            logger.exception("Ошибка загрузки перевозчика из БД")
            QMessageBox.critical(
                self, "Ошибка",
                f"Не удалось загрузить перевозчика:\n{e}"
            )

    def _apply_party_type(self, tab, record: Dict[str, Any]) -> None:
        """
        Вид стороны из справочника — в форму (вкладка «Заказчик» и
        «Перевозчик»).

        У вкладки «Перевозчик» вид лица выбирает бланк и ветвь п. 1.2, а в
        справочнике он теперь хранится (`entity_type`): без этого шага ИП из
        базы печатался как ООО — с КПП, ОГРН и «именуемое». У вкладки
        «Заказчик» своего переключателя нет (вид выводится из
        {{client_legal_form_prefix}} в бланке), поэтому её вид уходит во
        вкладку «Договор»: он больше не сбрасывается при загрузке стороны.

        Записи, заведённые до появления колонки, вида не имеют — тогда
        подставляется он по наименованию, и в лог идёт только вид, без
        наименований и ФИО.
        """
        entity_type = self._party_entity_type(tab, record)
        if not entity_type:
            return

        setter = getattr(tab, "apply_entity_type", None)
        if setter is None:
            logger.debug(
                "У вкладки нет переключателя вида стороны — вид берётся из данных"
            )
            return

        setter(entity_type)
        logger.info(f"Вид стороны из справочника: {entity_type}")

    def _sync_contract_form_type(self) -> None:
        """
        Форма перевозчика с вкладки «Перевозчик» — в поле «Форма» договора.

        Бланк договора выбирается по вкладке «Договор» (поля «Форма» и
        «Ставка НДС»), поэтому её «Форма» должна совпадать с видом
        загруженного перевозчика: у ИП из справочника оператор должен видеть
        ИП, а не оставшееся от прошлой загрузки ООО. Ставка НДС не трогается
        — в справочнике её нет, а угадывать её по виду стороны нельзя.
        """
        entity_type, _rate = split_carrier_type(
            self.carrier_tab.carrier_type.currentText()
        )
        if entity_type:
            self.contract_tab.apply_entity_type(entity_type)

    @staticmethod
    def _party_entity_type(tab, record: Dict[str, Any]) -> str:
        """
        Вид стороны: из записи, а если её вид пуст — по полю «Тип» вкладки.

        У перевозчика переключатель есть на самой вкладке, и `fill_data` уже
        мог его выставить по наименованию; у заказчика переключателя нет, и
        вид берётся из вкладки «Договор» (там же, где выбирается бланк).
        """
        saved = str(record.get("entity_type") or "").strip()
        if saved:
            return saved
        if tab is not None and hasattr(tab, "carrier_type"):
            return tab.carrier_type.currentText()
        return ""

    # ---------------------------------------------------------
    # Договор из журнала: все параметры — обратно в окна
    # ---------------------------------------------------------

    def _open_contract_in_form(self, row: Dict[str, Any]) -> bool:
        """
        Восстанавливает сохранённый договор во ВСЕХ вкладках окна.

        Вызывается журналом договоров (кнопка «Открыть в форме» и двойной
        клик по строке). Просьба оператора 08.12.2026: «чтобы когда я
        нажимал, все параметры, которые были, восстанавливались во всех
        окнах».

        Источники данных:
          * `form_data` — снимок формы, который пишется вместе с договором
            (точное состояние всех вкладок на момент сохранения);
          * если снимка нет (договор сохранён до 08.12.2026) — шапка,
            точки маршрута, машины и записи справочников по ссылкам.

        Перед заполнением вкладки ОЧИЩАЮТСЯ: иначе `fill_data` дополнил бы
        уже открытый договор прошлыми значениями, и получилась бы смесь двух
        рейсов.

        :param row: строка журнала (нужен `id` договора);
        :return: True, если договор открыт.
        """
        try:
            contract_id = int(row.get("id") or 0)
        except (TypeError, ValueError):
            contract_id = 0
        if not contract_id:
            self.statusBar().showMessage("Журнал: в записи нет номера договора", 5000)
            return False

        self._log_ui_action("журнал: открыть договор в форме", id=contract_id)
        try:
            bundle = load_contract_bundle(contract_id)
        except Exception as error:  # noqa: BLE001 — окно не должно падать
            logger.exception("Журнал: договор не прочитан из базы")
            QMessageBox.critical(
                self, "Журнал договоров",
                f"Не удалось прочитать договор из базы:\n{error}",
            )
            return False

        if not bundle:
            self.statusBar().showMessage("Договор не найден в базе", 5000)
            return False

        payload = bundle.get("form_data") or self._payload_from_contract(bundle)
        if not payload:
            self.statusBar().showMessage("В договоре нет данных для формы", 5000)
            return False

        # Текущая форма может быть заполнена и не сохранена: замена без вопроса
        # стоила бы оператору всего ввода. Спрашиваем, если есть что терять.
        if not self._confirm_replace_form():
            self.statusBar().showMessage("Договор не открыт — форма оставлена", 5000)
            return False

        try:
            self._clear_form_tabs()
            self._apply_draft(payload)
        except Exception as error:  # noqa: BLE001 — форма не должна ронять окно
            logger.exception("Журнал: договор не разложен по вкладкам")
            QMessageBox.critical(
                self, "Журнал договоров",
                "Договор прочитан, но не удалось заполнить форму:\n"
                f"{error}",
            )
            return False

        contract = bundle.get("contract") or {}
        self._last_saved_contract_id = contract_id
        self._last_contract_folder = str(contract.get("ride_folder") or "")
        self.tabs.setCurrentWidget(self.contract_tab)

        number = str(contract.get("contract_number") or "").strip()
        self.statusBar().showMessage(
            f"Договор {number or 'без номера'} открыт в форме — все параметры "
            f"восстановлены",
            8000,
        )
        logger.info(f"Журнал: договор открыт в форме, ID={contract_id}")
        # Окно могло быть свёрнуто или закрыто журналом — показываем его.
        try:
            self.show()
            self.raise_()
            self.activateWindow()
        except Exception:  # noqa: BLE001 — показ окна не важнее заполнения
            pass
        return True

    def _confirm_replace_form(self) -> bool:
        """
        Спрашивает, заменять ли заполненную форму данными договора из журнала.

        Пустая форма не спрашивает: подтверждать нечего. Заполненная —
        спрашивает один раз, потому что вкладки перед заливкой очищаются, а
        несохранённый ввод оператора пропал бы молча (черновик автосохранения
        спасёт только то, что успело записаться за 30 секунд).

        :return: True — можно заменять; False — оператор отказался.
        """
        try:
            meaningful = draft_store.has_meaningful_data(self._draft_payload())
        except Exception:  # noqa: BLE001 — проверка не важнее открытия
            logger.warning("Журнал: заполненность формы не проверена", exc_info=True)
            meaningful = True
        if not meaningful:
            return True
        answer = QMessageBox.question(
            self,
            "Заменить форму?",
            "В форме есть заполненные данные.\n\n"
            "Открыть договор из журнала вместо них? Вкладки будут заполнены "
            "заново, несохранённые правки пропадут.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        return answer == QMessageBox.Yes

    def _clear_form_tabs(self) -> None:
        """Очищает все вкладки перед восстановлением договора из журнала."""
        for tab_name in (
            "driver_tab", "customer_tab", "carrier_tab",
            "vehicles_tab", "trailer_tab", "contract_tab",
        ):
            tab = getattr(self, tab_name, None)
            clear = getattr(tab, "clear", None)
            if callable(clear):
                clear()
        # Заказчик — модель данных: после очистки синхронизируем её с
        # выбранной записью селектора, иначе в договор ушёл бы старый заказчик.
        self._on_customer_selected(self.contract_tab.current_customer_record())
        # Список перевозчиков у водителя мог пополниться, пока окно открыто.
        filler = getattr(getattr(self, "driver_tab", None), "fill_carriers", None)
        if callable(filler):
            filler()

    def _payload_from_contract(self, bundle: Dict[str, Any]) -> Dict[str, Any]:
        """
        Собирает данные вкладок из таблиц базы (для договоров без снимка формы).

        Формат тот же, что у черновика и у снимка (`SaveMixin._draft_payload`),
        поэтому раскладывается тем же `_apply_draft`. Машины договора делятся
        на перевозимые авто, тягач и полуприцеп — так их ждут вкладки.
        """
        contract = bundle.get("contract") or {}
        loadings = bundle.get("loadings") or []
        unloadings = bundle.get("unloadings") or []

        cars: List[Dict[str, Any]] = []
        tractor: Dict[str, Any] = {}
        trailer: Dict[str, Any] = {}
        for vehicle in bundle.get("vehicles") or []:
            kind = str(vehicle.get("vehicle_type") or "")
            if kind == "Тягач":
                tractor = {
                    "brand_model": vehicle.get("brand_model", ""),
                    "plate_number": vehicle.get("plate_number", ""),
                    "color": vehicle.get("color", ""),
                    "year": vehicle.get("year", 0),
                }
            elif kind == "Полуприцеп":
                trailer = {
                    "brand_model": vehicle.get("brand_model", ""),
                    "plate_number": vehicle.get("plate_number", ""),
                    "color": vehicle.get("color", ""),
                    "year": vehicle.get("year", 0),
                }
            else:
                cars.append({
                    "vin": vehicle.get("vin", ""),
                    "brand_model": vehicle.get("brand_model", ""),
                    "vehicle_type": vehicle.get("vehicle_type", ""),
                    "mass": vehicle.get("mass", ""),
                    "plate_number": vehicle.get("plate_number", ""),
                    "year": vehicle.get("year", 0),
                    "color": vehicle.get("color", ""),
                    "loading_address": vehicle.get("loading_address", ""),
                    "unloading_address": vehicle.get("unloading_address", ""),
                    "loading_address_id": vehicle.get("loading_address_id"),
                    "unloading_address_id": vehicle.get("unloading_address_id"),
                })

        driver = self._contract_driver_record(contract.get("driver_id"))
        carrier = self._contract_party_record(contract.get("carrier_id"), True)
        customer = self._contract_party_record(contract.get("customer_id"), False)

        header = {
            "number": contract.get("contract_number", ""),
            "date": contract.get("contract_date", ""),
            "route": contract.get("route", ""),
            "loadings": loadings,
            "unloadings": unloadings,
            "special_conditions": contract.get("special_conditions", ""),
            # Стоимость отдаётся ДВУМЯ полями: `price_with_vat` — итог
            # (у договоров после 2025 года), `price_without_vat` — база.
            # У старых записей итог равен 0, а не пуст, поэтому без базы
            # вкладка показала бы 0 и восстановление теряло сумму.
            "price_with_vat": contract.get("price_with_vat", 0),
            "price_without_vat": contract.get("price_without_vat", ""),
            "vat_rate": contract.get("vat_rate", ""),
            "prepayment_amount": contract.get("prepayment_amount", 0),
            "prepayment_percent": contract.get("prepayment_percent", 0),
            # Вид стороны в шапке договора не хранится отдельной колонкой:
            # берём его из справочника перевозчика (там он и появился).
            "entity_type": carrier.get("entity_type", "") if carrier else "",
        }

        return {
            "driver": driver,
            "customer": customer,
            "carrier": carrier,
            "vehicles": cars,
            "tractor": tractor,
            "trailer": trailer,
            "contract": header,
        }

    @staticmethod
    def _contract_driver_record(driver_id: Any) -> Dict[str, Any]:
        """Запись водителя по id или пустой словарь (журнал не падает)."""
        if not driver_id:
            return {}
        try:
            return dict(load_driver(int(driver_id)) or {})
        except Exception as error:  # noqa: BLE001
            logger.warning(f"Журнал: водитель ID={driver_id} не прочитан: {error}")
            return {}

    @staticmethod
    def _contract_party_record(org_id: Any, is_carrier: bool) -> Dict[str, Any]:
        """Запись заказчика/перевозчика по id или пустой словарь."""
        if not org_id:
            return {}
        try:
            return dict(load_organization_by_id(
                int(org_id), is_carrier=is_carrier
            ) or {})
        except Exception as error:  # noqa: BLE001
            logger.warning(
                f"Журнал: сторона ID={org_id} не прочитана: {error}"
            )
            return {}
