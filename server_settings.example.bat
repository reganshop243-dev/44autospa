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

REM --- Offline SQLite <-> Railway PostgreSQL synchronization ---
REM Generate one strong secret and set the SAME value on Railway and this shop PC.
REM set SPA_SYNC_REMOTE_URL=https://YOUR-RAILWAY-DOMAIN/sync/exchange/
REM set SPA_SYNC_SHARED_SECRET=PASTE_THE_SAME_LONG_RANDOM_SECRET_HERE
REM Keep this node ID unique to this shop computer; do not copy it to another shop.
REM set SPA_SYNC_NODE_ID=44-auto-spa-shop-main
