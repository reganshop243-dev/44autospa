"""Production-style server for the shop LAN (replaces `manage.py runserver`, which is for development only).

    python serve.py

Environment variables (all optional, see SECURITY.md):
    SPA_PORT=8000              port to listen on
    SPA_BIND=0.0.0.0           address to listen on (0.0.0.0 = whole LAN)
    SPA_BEHIND_PROXY=1         a reverse proxy (Caddy) on this computer provides HTTPS; the app then listens on 127.0.0.1 only
"""
import os

from waitress import serve

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
from config.wsgi import application  # noqa: E402

port = int(os.environ.get('SPA_PORT', '8000'))
host = os.environ.get('SPA_BIND', '0.0.0.0')
if os.environ.get('SPA_BEHIND_PROXY', '0') in ('1', 'true', 'yes'):
    host = '127.0.0.1'   # never reachable except through the proxy, so forwarded addresses can be trusted
print(f'44 Auto Spa serving on http://{host}:{port}  (Ctrl+C to stop)')
serve(application, host=host, port=port, threads=8, max_request_body_size=10 * 1024 * 1024, connection_limit=200)
