@echo off
REM Starts 44 Auto Spa for the shop network (window stays open so you can see messages).
cd /d %~dp0
if exist server_settings.bat call server_settings.bat
call .venv\Scripts\activate.bat
python manage.py migrate --noinput
start "44 Auto Spa Cloud Sync" /min cmd /c start_sync_background.bat
python serve.py
pause
