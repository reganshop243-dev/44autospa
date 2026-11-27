@echo off
REM Persistent shop-to-Railway synchronization worker. Safe to run while offline; retries automatically.
cd /d %~dp0
if exist server_settings.bat call server_settings.bat
if "%SPA_SYNC_REMOTE_URL%"=="" exit /b 0
if "%SPA_SYNC_SHARED_SECRET%"=="" exit /b 0
if not exist logs mkdir logs
".venv\Scripts\python.exe" manage.py run_sync --interval 8 >> logs\sync.log 2>&1
