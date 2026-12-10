#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
UI-LAYOUT: реестр команд окна (ui/commands.py).

Реестр — это «что вообще можно поставить на панель». Проверки простые:
имена стабильны, места заданы, необязательные кнопки не появляются сами,
команда зеркала разбирается обратно в источник, а метод окна проверяется
по факту наличия.
"""

import pytest

from ui import commands as cmd


def test_known_windows_are_declared():
    assert cmd.WINDOW_PEREVOZKA == "perevozka"
    assert cmd.WINDOW_ARENDA == "arenda_ts"
    assert set(cmd.SPECS) == {cmd.WINDOW_PEREVOZKA, cmd.WINDOW_ARENDA}


def test_every_spec_id_matches_its_key():
    for window, specs in cmd.SPECS.items():
        for key, spec in specs.items():
            assert key == spec.id, f"{window}: ключ {key} не совпал с id {spec.id}"


def test_every_spec_slot_is_known():
    for specs in cmd.SPECS.values():
        for spec in specs.values():
            assert spec.slot in ("header", "actions")


def test_every_spec_has_title_and_handler():
    for specs in cmd.SPECS.values():
        for spec in specs.values():
            assert spec.title.strip()
            assert spec.handler.strip()


def test_kind_is_known():
    for specs in cmd.SPECS.values():
        for spec in specs.values():
            assert spec.kind in (cmd.KIND_ACCENT, cmd.KIND_SECONDARY)


def test_expeditor_commands_are_all_default():
    """Заводской вид экспедиторства — всё, что объявлено, создаётся кодом."""
    for spec in cmd.specs_for(cmd.WINDOW_PEREVOZKA):
        assert spec.created_by_default is True


def test_arenda_commands_are_optional():
    """В аренде дополнительных кнопок по умолчанию нет — иначе менялся бы вид."""
    for spec in cmd.specs_for(cmd.WINDOW_ARENDA):
        assert spec.created_by_default is False


def test_create_contract_is_accent_and_in_header():
    spec = cmd.spec(cmd.WINDOW_PEREVOZKA, "create_contract")
    assert spec is not None
    assert spec.kind == cmd.KIND_ACCENT
    assert spec.slot == "header"


def test_spec_of_unknown_window_or_command_is_none():
    assert cmd.spec("net-takogo", "etrn") is None
    assert cmd.spec(cmd.WINDOW_PEREVOZKA, "net-takoy") is None


def test_specs_for_returns_ordered_list():
    ids = [spec.id for spec in cmd.specs_for(cmd.WINDOW_PEREVOZKA)]
    assert ids[0] == "recognize"
    assert "etrn" in ids
    assert "layout" in ids


def test_is_known():
    assert cmd.is_known(cmd.WINDOW_PEREVOZKA, "etrn")
    assert not cmd.is_known(cmd.WINDOW_ARENDA, "etrn")


def test_mirror_command_roundtrip():
    command_id = cmd.mirror_command_id("perevozka")
    assert command_id == "mirror:perevozka"
    assert cmd.mirror_source_of(command_id) == "perevozka"


def test_mirror_source_of_plain_command_is_empty():
    assert cmd.mirror_source_of("etrn") == ""
    assert cmd.mirror_source_of("") == ""


class _Window:
    """Заглушка окна: только CONTRACT_TYPE и нужные методы."""

    CONTRACT_TYPE = "perevozka"

    def _on_recognize_clicked(self):
        return True


def test_handler_available_by_real_method():
    window = _Window()
    assert cmd.handler_available(window, "recognize") is True
    assert cmd.handler_available(window, "journal") is False


def test_handler_available_for_unknown_command():
    window = _Window()
    assert cmd.handler_available(window, "net-takoy") is False


def test_handler_available_for_other_window():
    class _Arenda:
        CONTRACT_TYPE = "arenda_ts"

    window = _Arenda()
    # Команда экспедиторства в окне аренды недоступна.
    assert cmd.handler_available(window, "recognize") is False


def test_command_property_name_is_stable():
    assert cmd.COMMAND_ID_PROPERTY == "layout_command_id"


@pytest.mark.parametrize("command_id", [spec.id for spec in cmd.specs_for(cmd.WINDOW_PEREVOZKA)])
def test_expeditor_commands_are_documented_with_tooltip(command_id):
    spec = cmd.spec(cmd.WINDOW_PEREVOZKA, command_id)
    assert spec is not None
    assert spec.tooltip.strip(), f"{command_id}: нет подсказки"
