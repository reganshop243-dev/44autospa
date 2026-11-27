import hmac
import json

from django.conf import settings
from django.http import JsonResponse, HttpResponseForbidden
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import SyncEvent, SyncConflict
from .sync import apply_event, event_dict

@csrf_exempt
@require_POST
def exchange(request):
    """Authenticated machine-to-machine sync endpoint. HTTPS is required in production."""
    secret = getattr(settings, 'SPA_SYNC_SHARED_SECRET', '')
    supplied = request.headers.get('X-Sync-Token', '')
    if not request.is_secure() and not settings.DEBUG:
        return HttpResponseForbidden('Cloud synchronization requires HTTPS.')
    if not secret or not hmac.compare_digest(str(supplied), str(secret)):
        return HttpResponseForbidden('Invalid sync credentials.')
    try:
        body = json.loads(request.body or '{}')
        for conflict in SyncConflict.objects.filter(resolved_at__isnull=True).order_by('received_at')[:50]:
            try:
                apply_event(conflict.payload)
                conflict.resolved_at = timezone.now()
                conflict.error = ''
                conflict.save(update_fields=['resolved_at', 'error'])
            except Exception as retry_exc:
                conflict.error = str(retry_exc)[:4000]
                conflict.save(update_fields=['error'])
        incoming = body.get('events') or []
        if not isinstance(incoming, list) or len(incoming) > 250:
            return JsonResponse({'ok': False, 'error': 'Batch must contain at most 250 events.'}, status=400)
        applied, errors, acknowledged = 0, [], []
        for item in incoming:
            try:
                apply_event(item)
                acknowledged.append(item['event_id'])
                applied += 1
            except Exception as exc:
                errors.append({'event_id': item.get('event_id'), 'error': str(exc)[:300]})
                SyncConflict.objects.update_or_create(
                    event_id=item.get('event_id'),
                    defaults={'model_label': item.get('model_label', ''), 'object_uuid': item.get('object_uuid'),
                              'payload': item, 'error': str(exc)[:4000], 'resolved_at': None},
                )
                acknowledged.append(item.get('event_id'))
        since_id = max(0, int(body.get('since_id') or 0))
        page = list(SyncEvent.objects.filter(pk__gt=since_id).order_by('pk')[:251])
        has_more = len(page) > 250
        page = page[:250]
        outgoing = [event_dict(x) for x in page if x.source_node != body.get('node_id', '')]
        next_cursor = page[-1].pk if page else since_id
        return JsonResponse({
            'ok': True, 'node_id': getattr(settings, 'SPA_SYNC_NODE_ID', 'cloud'),
            'server_time': timezone.now().isoformat(), 'applied': applied,
            'acknowledged': acknowledged, 'events': outgoing, 'errors': errors,
            'next_cursor': next_cursor, 'has_more': has_more,
        })
    except (ValueError, TypeError) as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)
