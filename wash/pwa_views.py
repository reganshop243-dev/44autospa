from django.http import FileResponse
from django.conf import settings
from pathlib import Path

def service_worker(request):
    path = Path(settings.BASE_DIR) / 'wash' / 'static' / 'wash' / 'sw.js'
    response = FileResponse(open(path, 'rb'), content_type='application/javascript')
    response['Service-Worker-Allowed'] = '/'
    response['Cache-Control'] = 'no-cache'
    return response
