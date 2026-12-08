#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Карточка заказчика: реквизиты выбранной организации в отдельном окне.

Зачем
-----
С 09.12.2026 у заказчика в главном окне нет своей вкладки: заказчиков в
работе два (ООО «ТЕХНОЛОГИСТИКА», ИП Хейгетян), и пятнадцать полей
реквизитов на каждый договор — лишняя работа. Заказчик выбирается селектором
на вкладке «Договор», а правится вот этой карточкой: те же поля, что были на
вкладке, но открываются только по кнопке «Реквизиты…».

Сохранение делает вызывающее окно (`LoadMixin._save_customer_card`): карточка
ничего не пишет в базу сама — так её можно открыть и на просмотр.

Карточка переиспользует `CustomerTab`: одна реализация полей на карточку и на
модель данных, поэтому реквизиты не расходятся между формой и справочником.
"""

import logging
from typing import Any, Dict, Optional

from PyQt5.QtWidgets import (
    QDialog, QDialogButtonBox, QLabel, QVBoxLayout,
)

from ui.tabs.customer_tab import CustomerTab

logger = logging.getLogger("ui.customer_details")


class CustomerDetailsDialog(QDialog):
    """Окно реквизитов заказчика (те же поля, что были на вкладке)."""

    def __init__(self, customer: Optional[Dict[str, Any]] = None, parent=None):
        """
        :param customer: реквизиты для заполнения; пусто — новая организация.
        :param parent: главное окно (владелец диалога).
        """
        super().__init__(parent)
        self.setWindowTitle("Реквизиты заказчика")
        self.setMinimumWidth(760)
        self.setMinimumHeight(620)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        heading = QLabel(
            (customer or {}).get("short_name")
            or (customer or {}).get("full_name")
            or "Новый заказчик"
        )
        heading.setObjectName("appHeading")
        heading.setWordWrap(True)
        layout.addWidget(heading)

        hint = QLabel(
            "Реквизиты уходят в договор, зеркало и ЭТрН. Сохраняются в "
            "справочник заказчиков — он один для всех договоров."
        )
        hint.setWordWrap(True)
        hint.setObjectName("appSubheading")
        layout.addWidget(hint)

        self._tab = CustomerTab()
        # В карточке не нужны панель распознавания и кнопки действий
        # вкладки: распознавание идёт на вкладках окна, а «Создать договор»
        # здесь не к месту.
        self._tab.recognition_panel.setVisible(False)
        actions = getattr(self._tab, "_tab_actions", None)
        if actions is not None:
            actions.setVisible(False)
        self._tab.clear()
        if customer:
            self._tab.fill_data(dict(customer))
        layout.addWidget(self._tab, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Save | QDialogButtonBox.Cancel
        )
        buttons.button(QDialogButtonBox.Save).setText("Сохранить")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        logger.debug(
            "Карточка заказчика открыта: ID=%s",
            (customer or {}).get("id"),
        )

    def customer_data(self) -> Dict[str, Any]:
        """
        Реквизиты из полей карточки.

        Вид лица (ООО/ИП) отдельным полем не спрашивается: он определяется по
        наименованию и ИНН там же, где и раньше — при сохранении в справочник.
        """
        return self._tab.get_data()


__all__ = ["CustomerDetailsDialog"]
