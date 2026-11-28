#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Тесты источников зеркала: Экспедиторство + источники из карт (публичное ядро).

ШАГ «Зеркало из Аренды». Движок умеет зеркалить не только из Экспедиторства:
карты приватной части добавляют свои источники (``SOURCE_COLLECTORS`` и
``SOURCE_TITLES``), а целевые типы не меняются — план строится по одним и тем
же разделам.

Проверяется:

  * без карт источник один — Экспедиторство (поведение прежнее);
  * с картами появляется второй источник, у него своя подпись кнопки;
  * `collect_source_for` зовёт публичный сборщик для Экспедиторства и сборщик
    из карт для остальных, а упавший сборщик даёт пустой источник;
  * `mirror_from_source` строит план тем же builder, что и раньше, и отдаёт
    `None` при неизвестном источнике / пустых данных;
  * `mirror_from_expedition` осталась тонкой обёрткой и ходит через
    `find_expedition_window` (совместимость со старыми вызовами и тестами).

Qt не нужен: окна-заглушки — обычные объекты.
"""

from types import SimpleNamespace

import pytest

import core.mirror as mirror_module
from core.mirror import (
    SOURCE_TYPE,
    MirrorPlan,
    collect_source_for,
    mirror_from_expedition,
    mirror_from_source,
    source_labels,
    source_title,
    source_titles,
    supported_sources,
)

#: Окно-источник «демо»: одна машина и один водитель.
DEMO_SOURCE = {
    "driver": {"full_name": "Иванов Иван Иванович"},
    "vehicles": [{"vin": "EC3TEUMB0T0002608", "brand_model": "JETOUR T2"}],
    "loadings": [{"name": "Салон", "address": "г. Мурманск, ул. Портовая, д. 7"}],
    "unloadings": [{"name": "Салон", "address": "г. Пятигорск, шоссе 17"}],
    "tractor": {"brand_model": "Foton", "plate_number": "O844XY196"},
    "trailer": {"brand_model": "YANGMINDA", "plate_number": "71ABF18"},
    "contract": {"number": "01/2026", "date": "2026-11-28", "route": "Мурманск - Пятигорск"},
}


class _TargetTab:
    """Вкладка цели-заглушки."""

    def __init__(self, data):
        self.data = dict(data)

    def get_data(self):
        return dict(self.data)


class _Target:
    """Окно цели: вкладки по ключу (как BaseContractWindow._tab_by_key)."""

    def __init__(self, **tabs):
        self._tabs = tabs

    def _tab_by_key(self, key):
        return self._tabs.get(key)


def _source_window():
    """Окно-источник-заглушка: что угодно, сборщик из карт им не пользуется."""
    return SimpleNamespace(CONTRACT_TYPE="demo_source")


@pytest.fixture
def demo_targets(monkeypatch):
    """
    Карты-заглушки: цель «demo» и источник «demo_source».

    Так проверяется механизм без приватной части: карты подменяются
    объектом с теми же атрибутами, что у core.mirror_targets.
    """
    calls = {"collector": 0, "builder": 0}

    def collector(window):
        calls["collector"] += 1
        return dict(DEMO_SOURCE)

    def builder(source):
        calls["builder"] += 1
        calls["source"] = source
        return MirrorPlan(tabs={
            "cargo_tab": {
                "vehicles": [{"vin": "EC3TEUMB0T0002608"}],
            },
        })

    module = SimpleNamespace(
        SUPPORTED_TARGETS={"demo"},
        TARGET_PROFILES={"demo": {}},
        PLAN_BUILDERS={"demo": builder},
        SOURCE_COLLECTORS={"demo_source": collector},
        SOURCE_TITLES={"demo_source": "Демо-окна"},
    )
    monkeypatch.setattr(mirror_module, "_targets_module", module)
    monkeypatch.setattr(mirror_module, "_targets_error", "")
    return calls


# ─────────────────────────────────────────────────────────────
# Источники: без карт и с картами
# ─────────────────────────────────────────────────────────────

def test_sources_without_maps_is_expedition_only(monkeypatch):
    """Приватной части нет — источник один, Экспедиторство."""
    monkeypatch.setattr(mirror_module, "_targets_module", False)
    monkeypatch.setattr(mirror_module, "_targets_error", "нет карт")

    assert supported_sources() == frozenset({SOURCE_TYPE})
    assert source_titles() == {SOURCE_TYPE: "Экспедиторства"}
    assert source_labels() == {SOURCE_TYPE: "Отзеркалить из Экспедиторства"}


def test_sources_with_maps_add_extra_source(demo_targets):
    """Карты добавляют источник и его название — кнопка получает подпись."""
    assert supported_sources() == frozenset({SOURCE_TYPE, "demo_source"})
    assert source_labels()["demo_source"] == "Отзеркалить из Демо-окна"
    assert source_title("demo_source") == "Демо-окна"


def test_source_without_title_gets_key(demo_targets, monkeypatch):
    """Источник без названия не теряется: подпись строится из ключа."""
    module = SimpleNamespace(
        SUPPORTED_TARGETS={"demo"}, TARGET_PROFILES={}, PLAN_BUILDERS={},
        SOURCE_COLLECTORS={"bezb_okna": lambda window: {}},
    )
    monkeypatch.setattr(mirror_module, "_targets_module", module)

    assert source_labels()["bezb_okna"] == "Отзеркалить из bezb_okna"
    assert source_title("bezb_okna") == "bezb_okna"


# ─────────────────────────────────────────────────────────────
# collect_source_for: кто собирает разделы
# ─────────────────────────────────────────────────────────────

def test_collect_for_expedition_uses_public_collector(monkeypatch):
    """Экспедиторство собирается прежним collect_source (подмена видна)."""
    sentinel = {"driver": {"full_name": "Проверка"}}
    monkeypatch.setattr(mirror_module, "collect_source", lambda window: sentinel)
    monkeypatch.setattr(mirror_module, "_targets_module", False)

    assert collect_source_for(object(), SOURCE_TYPE) is sentinel


def test_collect_for_extra_source_uses_map_collector(demo_targets):
    """Непубличный источник собирается сборщиком из карт и нормализуется."""
    source = collect_source_for(_source_window(), "demo_source")

    assert demo_targets["collector"] == 1
    assert source["vehicles"] == DEMO_SOURCE["vehicles"]
    assert source["contract"]["number"] == "01/2026"


def test_collect_normalizes_incomplete_source(demo_targets, monkeypatch):
    """Неполный словарь источника получает все разделы правильных типов."""
    module = SimpleNamespace(
        SUPPORTED_TARGETS={"demo"}, TARGET_PROFILES={}, PLAN_BUILDERS={},
        SOURCE_COLLECTORS={
            "demo_source": lambda window: {"vehicles": [{"vin": "V"}],
                                           "driver": {"full_name": "X"}},
        },
    )
    monkeypatch.setattr(mirror_module, "_targets_module", module)

    source = collect_source_for(_source_window(), "demo_source")

    assert set(source) == {
        "driver", "vehicles", "loadings", "unloadings",
        "tractor", "trailer", "contract",
    }
    assert source["loadings"] == []
    assert source["contract"] == {}


def test_broken_collector_gives_empty_source(demo_targets, monkeypatch):
    """Сборщик источника упал — пустой источник, а не исключение."""
    def broken(window):
        raise RuntimeError("окно закрылось")

    module = SimpleNamespace(
        SUPPORTED_TARGETS={"demo"}, TARGET_PROFILES={}, PLAN_BUILDERS={},
        SOURCE_COLLECTORS={"demo_source": broken},
    )
    monkeypatch.setattr(mirror_module, "_targets_module", module)

    source = collect_source_for(_source_window(), "demo_source")

    assert source["vehicles"] == []
    assert source["driver"] == {}


def test_unknown_source_gives_empty_source(demo_targets):
    """Неизвестный ключ источника — пустой источник, без исключений."""
    assert collect_source_for(_source_window(), "нет_такого")["vehicles"] == []


# ─────────────────────────────────────────────────────────────
# mirror_from_source: план тем же builder
# ─────────────────────────────────────────────────────────────

def test_mirror_from_extra_source_builds_plan(demo_targets):
    """План из непубличного источника строится тем же builder."""
    target = _Target(cargo_tab=_TargetTab({"vehicles": []}))

    plan = mirror_from_source(
        target, "demo", source_type="demo_source",
        source_window=_source_window(),
    )

    assert isinstance(plan, MirrorPlan)
    assert plan.tabs["cargo_tab"]["vehicles"] == [{"vin": "EC3TEUMB0T0002608"}]
    assert demo_targets["builder"] == 1
    assert demo_targets["source"]["contract"]["number"] == "01/2026"


def test_mirror_from_unknown_source_is_none(demo_targets):
    """Неизвестный источник — переносить не из чего."""
    assert mirror_from_source(
        _Target(), "demo", source_type="нет_такого",
        source_window=_source_window(),
    ) is None


def test_mirror_from_window_without_data_is_none(demo_targets, monkeypatch):
    """Пустой источник (нет VIN и адресов) — переносить нечего."""
    module = SimpleNamespace(
        SUPPORTED_TARGETS={"demo"}, TARGET_PROFILES={}, PLAN_BUILDERS={},
        SOURCE_COLLECTORS={"demo_source": lambda window: {}},
    )
    monkeypatch.setattr(mirror_module, "_targets_module", module)

    assert mirror_from_source(
        _Target(), "demo", source_type="demo_source",
        source_window=_source_window(),
    ) is None


def test_mirror_from_source_unknown_target_is_none(demo_targets):
    """Неизвестная цель — перенос не начинается."""
    assert mirror_from_source(
        _Target(), "чужой_тип", source_type="demo_source",
        source_window=_source_window(),
    ) is None


# ─────────────────────────────────────────────────────────────
# Совместимость: зеркало из Экспедиторства
# ─────────────────────────────────────────────────────────────

class _ExpeditionTab:
    def __init__(self, data):
        self.data = data

    def get_data(self):
        return self.data

    def get_loadings(self):
        return self.data.get("loadings", [])

    def get_unloadings(self):
        return self.data.get("unloadings", [])

    def get_tractor_data(self):
        return self.data.get("tractor", {})

    def get_trailer_data(self):
        return self.data.get("trailer", {})


class _Expedition:
    """Окно «Экспедиторство» для совместимого вызова."""

    CONTRACT_TYPE = SOURCE_TYPE

    def __init__(self):
        self.driver_tab = _ExpeditionTab({})
        self.vehicles_tab = _ExpeditionTab([{"vin": "V1", "brand_model": "B"}])
        self.contract_tab = _ExpeditionTab({"contract": {"number": "1"}})
        self.trailer_tab = _ExpeditionTab({})


def test_mirror_from_expedition_uses_find_expedition_window(demo_targets, monkeypatch):
    """Старый вызов идёт через find_expedition_window — точка подмены жива."""
    import ui.windows.base_window as base_window

    source = _Expedition()
    monkeypatch.setattr(base_window, "find_expedition_window", lambda: source)

    plan = mirror_from_expedition(_Target(), "demo")

    assert plan is not None
    assert plan.tabs["cargo_tab"]["vehicles"] == [{"vin": "EC3TEUMB0T0002608"}]
    # Публичный сборщик увидел данные Экспедиторства (машины с VIN).
    assert demo_targets["source"]["vehicles"][0]["vin"] == "V1"
