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
echo Откройте http://127.0.0.1:4180/
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 4180
:error
echo.
echo Если появилась ошибка, прочитайте сообщение выше.
pause

