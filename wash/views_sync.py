
import hmac
import json

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.db import connection, transaction
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import SyncConflict, SyncEvent, SyncPeerState
from .security import manager_required
from .sync.events import apply_event, event_dict


def health(request):
    with connection.cursor() as cursor:
        cursor.execute('SELECT 1')
    return HttpResponse('ok', content_type='text/plain')


def _is_repairable_payment_conflict(conflict):
    """Retry payments only when their visit is identified by sync UUID."""
    if conflict.model_label != 'wash.payment':
        return False

    event_payload = conflict.payload or {}
    fields = (
        (event_payload.get('payload') or {}).get('fields') or {}
    )
    visit_ref = fields.get('visit')

    return (
        isinstance(visit_ref, dict)
        and bool(visit_ref.get('sync_ref'))
    )


@csrf_exempt
@require_POST
def sync_exchange(request):
    secret = getattr(settings, 'SPA_SYNC_TOKEN', '')
    supplied = request.headers.get('X-Sync-Token', '')

    if (
        not request.is_secure()
        and not settings.DEBUG
        and not request.get_host().startswith(('localhost', '127.0.0.1'))
    ):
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

        # Retry only payment conflicts with valid visit UUID references.
        # Malformed numeric visit references remain unresolved.
        retry_attempts = 0

        conflicts = SyncConflict.objects.filter(
            resolved_at__isnull=True
        ).order_by('received_at')

        for conflict in conflicts.iterator():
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

            except Exception as exc:
                conflict.error = str(exc)[:4000]
                conflict.save(update_fields=['error'])

        applied = 0
        errors = []
        acknowledged = []

        # Acknowledge only events that were successfully applied.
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

                # Failed events are NOT acknowledged.

        since_id = max(0, int(body.get('since_id') or 0))

        page = list(
            SyncEvent.objects.filter(
                pk__gt=since_id
            ).order_by('pk')[:251]
        )

        has_more = len(page) > 250
        page = page[:250]

        outgoing = [
            event_dict(row)
            for row in page
            if row.source_node != body.get('node_id', '')
        ]

        next_cursor = page[-1].pk if page else since_id

        return JsonResponse({
            'ok': True,
            'node_id': getattr(settings, 'SPA_NODE_NAME', 'ONLINE'),
            'server_time': timezone.now().isoformat(),
            'applied': applied,
            'acknowledged': acknowledged,
            'events': outgoing,
            'errors': errors,
            'next_cursor': next_cursor,
            'has_more': has_more,
        })

    except (ValueError, TypeError, KeyError) as exc:
        return JsonResponse({
            'ok': False,
            'error': str(exc),
        }, status=400)


@login_required
@user_passes_test(manager_required)
def sync_status(request):
    peer_url = getattr(settings, 'SPA_SYNC_PEER_URL', '')
    peer = (
        SyncPeerState.objects.filter(peer_url=peer_url).first()
        if peer_url else None
    )

    conflicts = SyncConflict.objects.filter(
        resolved_at__isnull=True
    )[:100]

    return render(request, 'wash/sync_status.html', {
        'st': peer,
        'peer': bool(peer_url),
        'peer_url': peer_url,
        'node_name': settings.SPA_NODE_NAME,
        'pending': SyncEvent.objects.filter(
            acknowledged_at__isnull=True
        ).count(),
        'deferred': 0,
        'conflicts': conflicts,
        'reviewed': SyncConflict.objects.filter(
            resolved_at__isnull=False
        )[:20],
        'token_set': bool(
            getattr(settings, 'SPA_SYNC_TOKEN', '')
        ),
    })


@login_required
@user_passes_test(manager_required)
@require_POST
def sync_now(request):
    messages.warning(
        request,
        'The sync worker must be running on this computer '
        'to exchange changes.'
    )
    return redirect('sync_status')


@login_required
@user_passes_test(manager_required)
@require_POST
def sync_review(request):
    SyncConflict.objects.filter(
        resolved_at__isnull=True
    ).update(resolved_at=timezone.now())

    messages.success(
        request,
        'Marked open synchronization conflicts as reviewed.'
    )
    return redirect('sync_status')
