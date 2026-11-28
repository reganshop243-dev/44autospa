
"""Production server for 44 Auto Spa."""

import os

from waitress import serve

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

from config.wsgi import application

port = int(os.environ.get("SPA_PORT", "8000"))
host = os.environ.get("SPA_BIND", "0.0.0.0")

if os.environ.get("SPA_BEHIND_PROXY", "0").lower() in ("1", "true", "yes"):
    host = "127.0.0.1"

print(f"44 Auto Spa serving on http://{host}:{port}")
serve(
    application,
    host=host,
    port=port,
    threads=8,
    max_request_body_size=10 * 1024 * 1024,
    connection_limit=200,
)
