import os
import urllib.request
import urllib.error

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django
django.setup()

from django.conf import settings

request = urllib.request.Request(
    settings.SPA_SYNC_PEER_URL,
    data=b"{",
    headers={
        "Content-Type": "application/json",
        "X-Sync-Token": settings.SPA_SYNC_TOKEN,
    },
    method="POST",
)

try:
    with urllib.request.urlopen(request, timeout=20) as response:
        print("HTTP:", response.status)
        print(response.read().decode())
except urllib.error.HTTPError as error:
    print("HTTP:", error.code)
    print("Response:", error.read().decode())
except Exception as error:
    print("Connection error:", error)