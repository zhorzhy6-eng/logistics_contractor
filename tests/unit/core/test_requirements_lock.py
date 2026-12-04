#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Lock-файлы зависимостей: точные версии, хеши и git-пины.

Зачем
-----
`requirements.txt` фиксировал не всё: форк Natasha ставился с GitHub по
коммиту (без хеша), у шести пакетов стояли диапазоны (`Pillow>=10.4,<13`
и другие), хешей не было вовсе. Окружение сборки уже расходилось с файлом
(natasha 1.6.0 + pymorphy2 вместо форка + pymorphy3), и сборка EXE
27.11.2026 падала на этом.

Шаг 04.12.2026 — два файла (почему два: pip и uv не умеют хешировать
VCS-репозитории, и `--require-hashes` на файле с git-строкой отказывается
работать):

* `requirements.lock` — все PyPI-пакеты с версиями и sha256-хешами
  (`uv pip compile … --generate-hashes`), ставится
  `pip install --require-hashes -r requirements.lock`;
* `requirements-git.txt` — natasha и yargy, закреплённые на КОММИТ,
  ставятся `pip install --no-deps -r requirements-git.txt` после lock.

`requirements.txt` остаётся источником истины по СОСТАВУ (что и зачем).

Что проверяется: файлы на месте, у каждого PyPI-пакета есть хеш, git-пины —
40-символьные коммиты, ни один прямой пакет не потерян, команд установки
записаны в шапках, локальных путей нет.
"""

import re
from pathlib import Path

PROJECT_ROOT = next(
    _path for _path in Path(__file__).resolve().parents
    if (_path / "pytest.ini").is_file()
)
REQUIREMENTS = PROJECT_ROOT / "requirements.txt"
LOCK = PROJECT_ROOT / "requirements.lock"
GIT_FILE = PROJECT_ROOT / "requirements-git.txt"

#: Строка пакета в lock: «name==1.2.3 \».
LOCK_PACKAGE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.\-]*)==([^\s\\]+)")

#: Git-зависимость: «name @ git+https://…@<40 hex>».
GIT_PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.\-]*) @ git\+https?://\S+@([0-9a-f]{40})$")

#: Хеш файла.
LOCK_HASH = re.compile(r"--hash=sha256:[0-9a-f]{64}")

#: Прямая зависимость в requirements.txt: «name==1.0», «name>=1,<2».
REQ_PACKAGE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.\-]*)\s*(?:\[[^\]]*\])?\s*(?:[=<>!~]=?|@)")


def normalize(name: str) -> str:
    """Имя пакета без учёта регистра, «-» и «_»: PyQt5 → pyqt5."""
    return name.strip().lower().replace("_", "-")


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def lock_packages() -> dict:
    """Пакеты lock: имя → {version, hashes}."""
    packages = {}
    current = None
    for line in read_text(LOCK).splitlines():
        line = line.strip()
        pinned = LOCK_PACKAGE.match(line)
        if pinned:
            current = normalize(pinned.group(1))
            packages[current] = {"version": pinned.group(2), "hashes": []}
            continue
        if current and LOCK_HASH.search(line):
            packages[current]["hashes"].append(line)
    return packages


def git_packages() -> dict:
    """Git-зависимости: имя → коммит."""
    packages = {}
    for line in read_text(GIT_FILE).splitlines():
        match = GIT_PIN.match(line.strip())
        if match:
            packages[normalize(match.group(1))] = match.group(2)
    return packages


def requirements_names() -> set:
    """Прямые пакеты из requirements.txt."""
    names = set()
    for line in read_text(REQUIREMENTS).splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("-"):
            continue
        match = REQ_PACKAGE.match(line)
        if match:
            names.add(normalize(match.group(1)))
    return names


def test_lock_files_exist():
    """Оба файла на месте."""
    assert LOCK.is_file(), "нет requirements.lock"
    assert GIT_FILE.is_file(), "нет requirements-git.txt"


def test_every_pinned_package_has_hash():
    """У каждого пакета lock — хотя бы один sha256-хеш."""
    without = [
        name for name, data in lock_packages().items() if not data["hashes"]
    ]

    assert without == [], f"без хешей: {without}"


def test_lock_has_no_git_entries():
    """Git-зависимости живут отдельно — иначе --require-hashes не работает."""
    text = read_text(LOCK)

    assert "git+" not in text, "git-строка в requirements.lock ломает --require-hashes"


def test_git_dependencies_are_pinned_to_commits():
    """Natasha и Yargy закреплены на коммит, а не на ветку."""
    pinned = git_packages()

    assert "natasha" in pinned, "форк Natasha потерян"
    assert "yargy" in pinned, "форк Yargy потерян"
    for name, commit in pinned.items():
        assert re.fullmatch(r"[0-9a-f]{40}", commit), name


def test_direct_requirements_are_covered():
    """Каждый прямой пакет requirements.txt есть в lock или в git-файле."""
    covered = set(lock_packages()) | set(git_packages())

    missing = sorted(requirements_names() - covered)

    assert missing == [], f"не покрыты lock-файлами: {missing}"


def test_install_commands_are_documented():
    """В шапках записаны команды установки (иначе файлы никто не применит)."""
    lock_text = read_text(LOCK)
    git_text = read_text(GIT_FILE)

    assert "pip install --require-hashes -r requirements.lock" in lock_text
    assert "pip install --no-deps -r requirements-git.txt" in git_text
    assert "uv pip compile" in lock_text, "нет команды пересоздания lock"
    assert "--no-deps" in git_text
    assert "ветк" in git_text.lower(), "не объяснено, зачем --no-deps"


def test_lock_has_no_local_paths_or_editable_installs():
    """Lock не зависит от файлов машины: без -e и локальных путей."""
    text = read_text(LOCK)

    assert "-e " not in text, "editable-установка в lock делает его неповторяемым"
    assert "file://" not in text
    assert "C:\\" not in text, "в lock попал локальный путь Windows"


def test_ci_installs_from_lock_not_from_requirements():
    """
    CI ставит зависимости ИЗ LOCK — значит, lock проверяется на каждом push.

    Если вернуть `pip install -r requirements.txt`, lock перестанет
    использоваться, и расхождение окружения (natasha 1.6.0 + pymorphy2)
    вернётся незамеченным.
    """
    workflow = PROJECT_ROOT / ".github" / "workflows" / "tests.yml"
    text = read_text(workflow)

    assert "pip install --require-hashes -r requirements.lock" in text
    assert "pip install -r requirements.txt" not in text
    assert "-n auto" in text, "тесты снова в один процесс"
    assert "--dist loadfile" in text, "тесты одного файла столкнутся в общих файлах"
    assert "--cov-report=xml" in text, "покрытие не собирается"
