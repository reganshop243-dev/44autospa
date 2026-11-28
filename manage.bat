@echo off
REM Runs a management command with your server_settings.bat applied. Example:  manage.bat sync_status
cd /d %~dp0
if exist server_settings.bat call server_settings.bat
".venv\Scripts\python.exe" manage.py %*
