; ─────────────────────────────────────────────────────────────
; Установщик Logistics Contractor (Inno Setup 7)
;
; Собирается ПОСЛЕ PyInstaller:
;   1) pyinstaller --noconfirm --clean logistics_contractor.spec
;   2) "C:\Program Files\Inno Setup 7\ISCC.exe" installer.iss
;
; Результат: installer\LogisticsContractor_Setup_v1.5.0.exe
; Или одной командой: .\rebuild.ps1 (тесты → PyInstaller → Inno Setup).
;
; ⚠️ Нужен именно Inno Setup 7: директивы SetupArchitecture там новая, а
; значение x64 в ArchitecturesInstallIn64BitMode ЗАПРЕЩЕНО (вместо него
; x64compatible). На Inno Setup 6 этот файл не соберётся — там вместо
; SetupArchitecture=x64 ставится ArchitecturesInstallIn64BitMode=x64.
;
; ГДЕ ДАННЫЕ ПОЛЬЗОВАТЕЛЯ (важно для обновления)
; ----------------------------------------------
; База (contracts.db), настройки (config\settings.json) и журналы (logs\)
; с версии 1.4.1 лежат НЕ в {app}, а в %APPDATA%\LogisticsContractor
; (см. core/data_paths.py). Установщик эту папку не создаёт, не копирует и
; не удаляет — ни при установке, ни при удалении программы. Поэтому
; обновление поверх старой версии данные не теряет. Старые данные из {app}
; программа при первом запуске сама копирует в %APPDATA%
; (core/data_paths.py::migrate_old_data).
;
; Готовые договоры и файлы ЭТрН — наоборот, в {app}\output (с 07.12.2026,
; требование оператора: документы должны быть видны рядом с программой,
; см. core/data_paths.py::output_dir). Папку и файлы создаёт сама программа
; при первом запуске и генерации; в [Files] их нет, при обновлении
; установщик их не трогает, при удалении — не перечислены в
; [UninstallDelete], поэтому НЕ удаляются.
;
; БАЗА В УСТАНОВЩИКЕ (сборка для передачи коллеге)
; ------------------------------------------------
; В обычной сборке папки `seed` нет. Если положить в неё снимок рабочей
; базы (`tools/export_seed_db.py` берёт его из
; %APPDATA%\LogisticsContractor\contracts.db), установщик после копирования
; файлов положит снимок в %APPDATA%\LogisticsContractor\contracts.db — и
; коллега сразу работает со справочниками и договорами.
;
; Правила копирования (см. [Code] PrepareSeedDatabase):
;   * только если базы ещё нет — существующая не перезаписывается;
;   * если рядом с программой лежит база старой версии, снимок НЕ
;     копируется: программу при первом запуске перенесёт её сама
;     (core/data_paths.py::migrate_old_data), иначе перенос не сработает;
;   * после проверки снимок из {app}\seed удаляется, чтобы не дублировать
;     персональные данные в папке программы;
;   * ключи API в снимок не входят: они лежат в хранилище Windows.
;
; ⚠️ Снимок содержит персональные данные водителей. Передавать установщик
; с базой можно только доверенному коллеге.
;
; Почему установка ПОЛЬЗОВАТЕЛЬСКАЯ (PrivilegesRequired=lowest)
; ------------------------------------------------------------
; Рядом с .exe остаются изменяемые файлы, которые программа пишет в работе:
; правовая база (db\legal_metadata.db), сертификаты и отчёт самопроверки
; (selftest.txt). В «Program Files» обычный пользователь писать не может,
; поэтому установка идёт в {autopf} режима «только для меня» —
; %LOCALAPPDATA%\Programs\LogisticsContractor. Заодно не нужны права
; администратора: коллега запускает установщик двойным щелчком.
; ─────────────────────────────────────────────────────────────

[Setup]
AppName=Logistics Contractor
AppVersion=1.5.0
AppVerName=Logistics Contractor 1.5.0
AppPublisher=Сергей
AppPublisherURL=https://github.com/zhorzhy6-eng/logistics_contractor
AppSupportURL=https://github.com/zhorzhy6-eng/logistics_contractor
DefaultDirName={autopf}\LogisticsContractor
DefaultGroupName=Logistics Contractor
DisableProgramGroupPage=yes
; per-user: без запроса прав администратора и с правом записи рядом с .exe
PrivilegesRequired=lowest
OutputDir=installer
OutputBaseFilename=LogisticsContractor_Setup_v1.5.0
SetupIconFile=resources\icon.ico
UninstallDisplayIcon={app}\LogisticsContractor.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupArchitecture=x64
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; GroupDescription: "Дополнительные значки:"; Flags: checkedonce

[Files]
; Вся папка сборки: .exe, _internal с библиотеками и ресурсами.
; Базы, настроек и журналов здесь нет: они лежат в %APPDATA%\LogisticsContractor
; и в установку не входят. Исключение — снимок для передачи коллеге:
; dist\LogisticsContractor\seed\contracts.db (если он есть) копируется
; установщиком в папку данных при первом запуске, см. [Code] ниже.
; Папка готовых договоров ({app}\output) создаётся программой при первом
; запуске — сюда она не копируется.
Source: "dist\LogisticsContractor\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Logistics Contractor"; Filename: "{app}\LogisticsContractor.exe"
Name: "{group}\Удалить Logistics Contractor"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Logistics Contractor"; Filename: "{app}\LogisticsContractor.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\LogisticsContractor.exe"; Description: "Запустить программу"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Удаляются только производные файлы, оставшиеся в папке программы.
; Данные пользователя в %APPDATA%\LogisticsContractor не удаляются НИКОГДА:
; этой папки нет в [UninstallDelete], и Inno Setup её не знает вовсе.
; Готовые договоры и файлы ЭТрН в {app}\output тоже НЕ удаляются: их создаёт
; сама программа, а установщик про них не знает (нет записи ниже).
Type: filesandordirs; Name: "{app}\logs"
Type: filesandordirs; Name: "{app}\__pycache__"

[Code]
// ─────────────────────────────────────────────────────────────
// Снимок рабочей базы для передачи коллеге.
//
// Установщик кладёт {app}\seed\contracts.db в
// %APPDATA%\LogisticsContractor\contracts.db, но ТОЛЬКО если базы ещё нет.
// Существующая база не перезаписывается никогда — обновление поверх старой
// версии данные не теряет.
//
// Второе условие — база старой версии рядом с программой ({app}\contracts.db).
// Её переносит сама программа при первом запуске (migrate_old_data); если
// подложить снимок раньше, перенос не сработает, и старые данные потеряются.
//
// После решения снимок из {app}\seed удаляется: в папке программы не должно
// оставаться второй копии базы с персональными данными.
// ─────────────────────────────────────────────────────────────
const
  SeedSubDir = 'seed';
  DataFolder = 'LogisticsContractor';
  DbFileName = 'contracts.db';
  CrLf = #13#10;

procedure PrepareSeedDatabase();
var
  SeedPath: String;
  DataDir: String;
  UserDb: String;
  OldLocalDb: String;
begin
  SeedPath := ExpandConstant('{app}\' + SeedSubDir + '\' + DbFileName);
  if not FileExists(SeedPath) then
    Exit; // обычная сборка — базы в установщике нет

  DataDir := ExpandConstant('{userappdata}\' + DataFolder);
  UserDb := DataDir + '\' + DbFileName;
  OldLocalDb := ExpandConstant('{app}\' + DbFileName);

  // 1. У пользователя уже есть база — не трогаем её.
  if FileExists(UserDb) then
  begin
    Log('Снимок базы не нужен: база уже есть — ' + UserDb);
    DeleteFile(SeedPath);
    RemoveDir(ExpandConstant('{app}\' + SeedSubDir));
    Exit;
  end;

  // 2. Данные старой версии лежат рядом с программой — перенесёт программа.
  if FileExists(OldLocalDb) then
  begin
    Log('Снимок не копируется: найдена база старой версии — ' + OldLocalDb);
    DeleteFile(SeedPath);
    RemoveDir(ExpandConstant('{app}\' + SeedSubDir));
    Exit;
  end;

  // 3. Свежая машина: снимок становится базой пользователя.
  if not ForceDirectories(DataDir) then
  begin
    Log('Не удалось создать папку данных: ' + DataDir);
    if not WizardSilent then
      MsgBox('Не удалось создать папку данных:' + CrLf + DataDir + CrLf + CrLf +
        'Программа запустится с пустой базой.', mbError, MB_OK);
    Exit;
  end;

  if CopyFile(SeedPath, UserDb, False) then
  begin
    Log('Рабочая база из установщика скопирована: ' + UserDb);
    DeleteFile(SeedPath);
    RemoveDir(ExpandConstant('{app}\' + SeedSubDir));
  end
  else
  begin
    Log('Не удалось скопировать базу: ' + SeedPath + ' -> ' + UserDb);
    if not WizardSilent then
      MsgBox('Не удалось скопировать рабочую базу в папку данных.' +
        CrLf + CrLf + 'Программа запустится с пустой базой; снимок остался ' +
        'здесь:' + CrLf + SeedPath, mbError, MB_OK);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    PrepareSeedDatabase();
end;
