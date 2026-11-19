@echo off
setlocal
set "PYTHONUTF8=1"
echo ====================================
echo Сборка приложения «Умный конструктор договоров»
echo ====================================
echo.

REM Проверяем наличие Python
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [ОШИБКА] Python не найден. Установите Python 3.14
    pause
    exit /b 1
)

REM Устанавливаем зависимости
echo [1/4] Установка зависимостей...
python -m pip install -r requirements.txt
if %errorlevel% neq 0 exit /b 1
REM Cloud OCR is remote (GigaChat Vision); legacy DOC still needs LibreOffice.
echo OCR uses GigaChat Vision (or local Tesseract fallback); DOC requires LibreOffice.

REM Собираем приложение
echo [2/4] Сборка приложения...
python -m PyInstaller --noconfirm --clean logistics_contractor.spec

if %errorlevel% neq 0 (
    echo [ОШИБКА] Сборка завершилась с ошибкой
    pause
    exit /b 1
)

echo.
echo [3/4] Сборка успешно завершена!
echo Файл находится в: dist\LogisticsContractor\LogisticsContractor.exe
echo.

REM Создаём установщик (опционально)
echo [4/4] Запуск Inno Setup (опционально)... 
echo Для создания установщика используйте Inno Setup Compiler:
echo iscc installer_script.iss
echo.

echo Готово!
pause
