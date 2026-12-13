# rebuild.ps1 — пересборка exe и установщика одной командой.
#
# Использование:  .\rebuild.ps1              # установщик вместе с рабочей базой
#                 .\rebuild.ps1 -WithoutBase # установщик без базы
#
# Что делает, по шагам:
#   1/8  тесты unit;
#   2/8  тесты integration;
#   3/8  тесты ui;
#   4/8  тесты раскладки (новые файлы тестов обязаны попасть в стражи
#        раскладки — иначе они молча не собираются);
#   5/8  PyInstaller по logistics_contractor.spec → dist\LogisticsContractor;
#   6/8  снимок рабочей базы (tools/export_seed_db.py) → dist\...\seed —
#        чтобы установщик можно было передать коллеге вместе со справочниками;
#   7/8  Inno Setup по installer.iss → installer\LogisticsContractor_Setup_*.exe;
#   8/8  проверка результата и путь к установщику.
#
# Останавливается на первом сбое: собирать установщик из красных тестов
# нельзя — коллега получит сломанную программу.
#
# Про Inno Setup: в installer.iss нужны директивы Inno Setup 7
# (SetupArchitecture, x64compatible), поэтому скрипт ищет СНАЧАЛА 7, затем 6
# (на 6 этот .iss не соберётся — поиск 6 оставлен на случай, если файл
# когда-нибудь упростят). Свой путь к ISCC.exe можно задать переменной
# окружения ISCC_PATH.
#
# Про данные: база, настройки, журналы и готовые договоры лежат в
# %APPDATA%\LogisticsContractor (core/data_paths.py) — установщик их не
# трогает, обновление поверх старой версии данные не теряет. Снимок базы
# в установщике — исключение для передачи коллеге: он копируется только
# на машину, где базы ещё нет (см. [Code] в installer.iss).

param(
    [switch]$WithoutBase
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$step = 0
function Write-Step([string]$Title) {
    $script:step++
    Write-Host ""
    Write-Host "═══ $($script:step)/8: $Title ═══" -ForegroundColor Cyan
}

# ─────────────────────────────────────────────────────────────
# 0. Проверки перед сборкой
# ─────────────────────────────────────────────────────────────

if (-not (Test-Path "logistics_contractor.spec")) {
    throw "Нет logistics_contractor.spec — запускать из корня проекта"
}
if (-not (Test-Path "installer.iss")) {
    throw "Нет installer.iss — запускать из корня проекта"
}

# Запущенная программа держит logs\app.log и мешает сборке (PermissionError).
$running = @(Get-Process -Name "LogisticsContractor" -ErrorAction SilentlyContinue)
if ($running.Count -gt 0) {
    throw "Программа запущена (pid: $($running.Id -join ', ')) — закройте её и повторите"
}

# Экземпляр из исходников (pythonw main.py) держит журналы в папке данных:
# тесты упадут на занятом файле. Не убиваем — предупреждаем.
$pythonw = @(Get-Process -Name "pythonw" -ErrorAction SilentlyContinue)
if ($pythonw.Count -gt 0) {
    Write-Host "⚠ Запущены процессы pythonw (pid: $($pythonw.Id -join ', '))." `
        -ForegroundColor Yellow
    Write-Host "  Если это ваш main.py — закройте его, иначе тесты упадут" `
        -ForegroundColor Yellow
    Write-Host "  на занятом файле журнала." -ForegroundColor Yellow
}

# ─────────────────────────────────────────────────────────────
# 1/4. Тесты
# ─────────────────────────────────────────────────────────────

$basetemp = "tests/_tmp/_pt_build"

Write-Step "Тесты: unit"
pytest tests/unit/ -o addopts="" -q --basetemp="$basetemp`_unit"
if ($LASTEXITCODE -ne 0) { throw "Тесты unit упали (код $LASTEXITCODE)" }

Write-Step "Тесты: integration"
pytest tests/integration/ -o addopts="" -q --basetemp="$basetemp`_int"
if ($LASTEXITCODE -ne 0) { throw "Тесты integration упали (код $LASTEXITCODE)" }

Write-Step "Тесты: ui"
python tools/run_tests_in_parts.py tests/ui
if ($LASTEXITCODE -ne 0) { throw "Тесты ui упали (код $LASTEXITCODE)" }

Write-Step "Тесты: раскладка"
pytest tests/test_tests_layout.py -o addopts="" -q --basetemp="$basetemp`_layout"
if ($LASTEXITCODE -ne 0) { throw "Тесты раскладки упали (код $LASTEXITCODE)" }

# ─────────────────────────────────────────────────────────────
# 5/8. PyInstaller
# ─────────────────────────────────────────────────────────────

Write-Step "PyInstaller"
pyinstaller --noconfirm --clean logistics_contractor.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller упал (код $LASTEXITCODE)" }

$exe = "dist\LogisticsContractor\LogisticsContractor.exe"
if (-not (Test-Path $exe)) {
    throw "PyInstaller не создал $exe"
}
$exeSize = [math]::Round((Get-Item $exe).Length / 1MB, 1)
Write-Host "exe: $exe ($exeSize МБ)" -ForegroundColor Green

# ─────────────────────────────────────────────────────────────
# 6/8. Снимок рабочей базы для передачи коллеге
# ─────────────────────────────────────────────────────────────

Write-Step "Снимок рабочей базы"

$seedDir = "installer\seed"
$seedFile = Join-Path $seedDir "contracts.db"
$distSeedDir = "dist\LogisticsContractor\seed"
$sourceDb = Join-Path $env:APPDATA "LogisticsContractor\contracts.db"

# Снимок попадает в папку сборки, установщик упакует её целиком.
# Обе папки чистим заранее: старый снимок не должен уехать в новый установщик.
if (Test-Path $distSeedDir) { Remove-Item $distSeedDir -Recurse -Force }

if ($WithoutBase) {
    Write-Host "Ключ -WithoutBase: установщик собирается без базы." -ForegroundColor Yellow
    if (Test-Path $seedDir) { Remove-Item $seedDir -Recurse -Force }
}
elseif (Test-Path $sourceDb) {
    python tools/export_seed_db.py
    if ($LASTEXITCODE -ne 0) { throw "Снимок рабочей базы не создан (код $LASTEXITCODE)" }
    New-Item -ItemType Directory -Force $distSeedDir | Out-Null
    Copy-Item $seedFile (Join-Path $distSeedDir "contracts.db") -Force
    Write-Host "В установщик попадёт база: $seedFile" -ForegroundColor Green
}
else {
    Write-Host "Рабочая база не найдена ($sourceDb) — установщик будет без базы." `
        -ForegroundColor Yellow
    if (Test-Path $seedDir) { Remove-Item $seedDir -Recurse -Force }
}

# ─────────────────────────────────────────────────────────────
# 7/8. Inno Setup
# ─────────────────────────────────────────────────────────────

Write-Host ""
Write-Host "═══ 7/8: Inno Setup ═══" -ForegroundColor Cyan
$iscc = $env:ISCC_PATH
if (-not $iscc) {
    $candidates = @(
        "C:\Program Files\Inno Setup 7\ISCC.exe",
        "C:\Program Files (x86)\Inno Setup 7\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe",
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
    )
    $iscc = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $iscc) {
    throw "Inno Setup не найден (нет ISCC.exe). Установите Inno Setup 7 или задайте ISCC_PATH"
}
Write-Host "ISCC: $iscc"
& $iscc "installer.iss"
if ($LASTEXITCODE -ne 0) { throw "Inno Setup упал (код $LASTEXITCODE)" }

# ─────────────────────────────────────────────────────────────
# 8/8. Результат
# ─────────────────────────────────────────────────────────────

Write-Host ""
Write-Host "═══ 8/8: Готово ═══" -ForegroundColor Green

$installer = Get-ChildItem "installer\LogisticsContractor_Setup_*.exe" -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending |
    Select-Object -First 1
if (-not $installer) {
    throw "Установщик не найден в installer\"
}

$installerSize = [math]::Round($installer.Length / 1MB, 1)
Write-Host "Установщик: $($installer.FullName) ($installerSize МБ)" -ForegroundColor Green
if (Test-Path (Join-Path $distSeedDir "contracts.db")) {
    Write-Host ("В установщике есть снимок рабочей базы — коллега сразу получит " +
        "справочники и договоры.") -ForegroundColor Green
}
else {
    Write-Host "Установщик без базы: база создастся пустой при первом запуске." `
        -ForegroundColor Yellow
}
Write-Host "Данные пользователя остаются в %APPDATA%\LogisticsContractor и при обновлении не теряются." `
    -ForegroundColor Green
