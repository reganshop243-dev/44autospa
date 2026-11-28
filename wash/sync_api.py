
import hmac
import json

from django.conf import settings
from django.db import transaction
from django.http import JsonResponse, HttpResponseForbidden
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import SyncEvent, SyncConflict
from .sync.events import apply_event, event_dict


def _is_repairable_payment_conflict(conflict):
    """Only retry payment events that reference a visit by sync UUID."""
    if conflict.model_label != 'wash.payment':
        return True

    event_payload = conflict.payload or {}
    fields = (event_payload.get('payload') or {}).get('fields') or {}
    visit_ref = fields.get('visit')

    return (
        isinstance(visit_ref, dict)
        and bool(visit_ref.get('sync_ref'))
    )


@csrf_exempt
@require_POST
def exchange(request):
    """Authenticated machine-to-machine sync endpoint."""
    secret = getattr(settings, 'SPA_SYNC_TOKEN', '')
    supplied = request.headers.get('X-Sync-Token', '')

    if not request.is_secure() and not settings.DEBUG:
        return HttpResponseForbidden(
            'Cloud synchronization requires HTTPS.'
        )

    if not secret or not hmac.compare_digest(
        str(supplied), str(secret)
    ):
        return HttpResponseForbidden('Invalid sync credentials.')

    try:
        body = json.loads(request.body or '{}')

        incoming = body.get('events') or []
        if not isinstance(incoming, list) or len(incoming) > 250:
            return JsonResponse({
                'ok': False,
                'error': 'Batch must contain at most 250 events.',
            }, status=400)

        # Retry eligible conflicts only.
        # Numeric Payment.visit references remain unresolved.
        retry_attempts = 0

        for conflict in SyncConflict.objects.filter(
            resolved_at__isnull=True
        ).order_by('received_at').iterator():

            if retry_attempts >= 50:
                break

            if not _is_repairable_payment_conflict(conflict):
                continue

            retry_attempts += 1

            try:
                with transaction.atomic():
                    apply_event(conflict.payload)

                    conflict.resolved_at = timezone.now()
                    conflict.error = ''
                    conflict.save(update_fields=[
                        'resolved_at',
                        'error',
                    ])

            except Exception as retry_exc:
                conflict.error = str(retry_exc)[:4000]
                conflict.save(update_fields=['error'])

        applied = 0
        errors = []
        acknowledged = []

        # Acknowledge incoming events ONLY after successful application.
        for item in incoming:
            try:
                if not isinstance(item, dict):
                    raise ValueError('Invalid event format.')

                event_id = item.get('event_id')
                if not event_id:
                    raise ValueError('Event is missing event_id.')

                with transaction.atomic():
                    apply_event(item)

                acknowledged.append(event_id)
                applied += 1

            except Exception as exc:
                event_id = (
                    item.get('event_id')
                    if isinstance(item, dict)
                    else None
                )

                errors.append({
                    'event_id': event_id,
                    'error': str(exc)[:300],
                })

                if event_id:
                    SyncConflict.objects.update_or_create(
                        event_id=event_id,
                        defaults={
                            'model_label': item.get('model_label', ''),
                            'object_uuid': item.get('object_uuid'),
                            'payload': item,
                            'error': str(exc)[:4000],
                            'resolved_at': None,
                        },
                    )

                # Failed events are deliberately NOT acknowledged.

        since_id = max(0, int(body.get('since_id') or 0))

        page = list(
            SyncEvent.objects.filter(
                pk__gt=since_id
            ).order_by('pk')[:251]
        )

        has_more = len(page) > 250
        page = page[:250]

        outgoing = [
            event_dict(event)
            for event in page
            if event.source_node != body.get('node_id', '')
        ]

        next_cursor = page[-1].pk if page else since_id

        return JsonResponse({
            'ok': True,
            'node_id': getattr(settings, 'SPA_NODE_NAME', 'cloud'),
            'server_time': timezone.now().isoformat(),
            'applied': applied,
            'acknowledged': acknowledged,
            'events': outgoing,
            'errors': errors,
            'next_cursor': next_cursor,
            'has_more': has_more,
        })

    except (ValueError, TypeError) as exc:
        return JsonResponse({
            'ok': False,
            'error': str(exc),
        }, status=400)
