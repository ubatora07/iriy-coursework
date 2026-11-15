@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  py -3.11 -m venv .venv
  if errorlevel 1 goto error
)
if not exist ".venv\iriy-installed" (
  .venv\Scripts\python.exe -m pip install -r requirements.txt
  if errorlevel 1 goto error
  type nul > .venv\iriy-installed
)
.venv\Scripts\python.exe -m app.setup init
if errorlevel 1 goto error
.venv\Scripts\python.exe -m app.launch
if errorlevel 1 goto error
exit /b 0
:error
echo.
echo Если появилась ошибка, прочитайте сообщение выше.
pause
exit /b 1

