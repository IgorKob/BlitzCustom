@echo off
rem Сборка релиза BlitzCustom: EXE приложения + установщик (это же EXE под другим именем).
cd /d "%~dp0"
setlocal enabledelayedexpansion

rem Версия берётся из utils.py, чтобы не расходилась с манифестом
for /f "tokens=2 delims== " %%v in ('findstr /b "APP_VERSION" utils.py') do set RAW=%%v
set APPVER=%RAW:"=%

echo [1/3] Installing dependencies...
python -m pip install --upgrade pillow PySide6 pyinstaller
if errorlevel 1 goto error

echo [2/3] Building single-file EXE...
python -m PyInstaller --noconfirm --clean --onefile --windowed --uac-admin ^
  --runtime-tmpdir ".blc_runtime" ^
  --name BlitzCustom ^
  --icon assets\icon.ico ^
  --add-data "assets;assets" ^
  --add-data "tools;tools" ^
  main.py
if errorlevel 1 goto error

echo [3/3] Building setup copy...
copy /y "dist\BlitzCustom.exe" "dist\BlitzCustom-Setup-%APPVER%.exe" >nul
if errorlevel 1 goto error
echo.
echo Done:
echo   dist\BlitzCustom.exe
echo   dist\BlitzCustom-Setup-%APPVER%.exe  (то же приложение, режим установки)
pause
exit /b 0

:error
echo.
echo Build failed. Check that Python 3.10+ and pip are available.
pause
exit /b 1
