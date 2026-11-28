@echo off
REM Copy this file to  server_settings.bat  and remove the REM from the lines you need.
REM It is read by start_server.bat and start_server_background.bat every time the server starts.

REM --- the address(es) people type to reach the server (comma separated) ---
REM set SPA_ALLOWED_HOSTS=192.168.1.30

REM --- only after HTTPS with Caddy is working (see SECURITY.md) ---
REM set SPA_BEHIND_PROXY=1
REM set SPA_HTTPS=1
REM set SPA_CSRF_TRUSTED_ORIGINS=https://192.168.1.30

REM --- port the app listens on (default 8000) ---
REM set SPA_PORT=8000

REM --- ONLINE COPY (Railway). Both lines are needed; the token must be EXACTLY the same as on Railway (see SYNC.md) ---
REM set SPA_SYNC_PEER_URL=https://your-app.up.railway.app/api/sync/exchange/
REM set SPA_SYNC_TOKEN=paste-the-long-secret-here
