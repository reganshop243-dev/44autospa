@echo off
REM Used by the Windows scheduled task (see install_autostart.ps1). No window prompts; output goes to logs\server.log
cd /d %~dp0
if not exist logs mkdir logs
if exist server_settings.bat call server_settings.bat
".venv\Scripts\python.exe" manage.py migrate --noinput > logs\server.log 2>&1
".venv\Scripts\python.exe" serve.py >> logs\server.log 2>&1
