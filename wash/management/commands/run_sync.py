
import json
import time
import urllib.request

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections, transaction
from django.utils import timezone

from wash.models import SyncEvent, SyncPeerState, SyncConflict
from wash.sync.events import apply_event, event_dict


def is_repairable_payment_conflict(conflict):
    """
    Only retry Payment events whose visit is referenced by sync UUID.
    Leave malformed numeric visit references unresolved.
    """
    if conflict.model_label != 'wash.payment':
        return True

    event_payload = conflict.payload or {}
    fields = (
        (event_payload.get('payload') or {}).get('fields') or {}
    )
    visit_ref = fields.get('visit')

    return (
        isinstance(visit_ref, dict)
        and bool(visit_ref.get('sync_ref'))
    )


class Command(BaseCommand):
    help = (
        'Continuously synchronize this database with '
        'the configured Railway/peer database.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--interval', type=int, default=8)
        parser.add_argument('--once', action='store_true')
        parser.add_argument('--batch-size', type=int, default=100)

    def handle(self, *args, **opts):
        url = getattr(settings, 'SPA_SYNC_PEER_URL', '')
        secret = getattr(settings, 'SPA_SYNC_TOKEN', '')

        if not url or not secret:
            raise CommandError(
                'Set SPA_SYNC_PEER_URL and SPA_SYNC_TOKEN '
                'before running sync.'
            )

        if (
            not url.startswith('https://')
            and 'localhost' not in url
            and '127.0.0.1' not in url
        ):
            raise CommandError(
                'The remote sync URL must use HTTPS outside localhost.'
            )

        batch_size = opts['batch_size']
        if batch_size < 1 or batch_size > 250:
            raise CommandError('Batch size must be between 1 and 250.')

        peer, _ = SyncPeerState.objects.get_or_create(peer_url=url)

        self.stdout.write(
            self.style.SUCCESS(f'Sync worker started: {url}')
        )

        while True:
            try:
                self.retry_conflicts()
                self.sync_once(url, secret, peer, batch_size)

                peer.last_success_at = timezone.now()
                peer.save(update_fields=['last_success_at'])

            except Exception as exc:
                peer.last_error = str(exc)[:2000]
                peer.save(update_fields=['last_error'])

                self.stderr.write(
                    self.style.ERROR(f'Sync failed: {exc}')
                )

            close_old_connections()

            if opts['once']:
                break

            time.sleep(max(3, opts['interval']))

    def sync_once(self, url, secret, peer, batch_size):
        outgoing_rows = list(
            SyncEvent.objects.filter(
                acknowledged_at__isnull=True
            ).order_by('pk')[:batch_size]
        )

        payload = {
            'node_id': getattr(settings, 'SPA_NODE_NAME', 'LOCAL'),
            'since_id': peer.last_pulled_id,
            'events': [event_dict(row) for row in outgoing_rows],
        }

        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode('utf-8'),
            headers={
                'Content-Type': 'application/json',
                'X-Sync-Token': secret,
            },
            method='POST',
        )

        with urllib.request.urlopen(request, timeout=35) as response:
            result = json.loads(response.read().decode('utf-8'))

        if not result.get('ok') and result.get('error'):
            raise RuntimeError(result['error'])

        ack_ids = result.get('acknowledged') or []

        for failure in result.get('errors') or []:
            row = next(
                (
                    event for event in outgoing_rows
                    if str(event.event_id) == str(
                        failure.get('event_id')
                    )
                ),
                None,
            )

            if row:
                SyncConflict.objects.update_or_create(
                    event_id=row.event_id,
                    defaults={
                        'model_label': row.model_label,
                        'object_uuid': row.object_uuid,
                        'payload': event_dict(row),
                        'error': failure.get(
                            'error', 'Remote sync conflict'
                        ),
                        'resolved_at': None,
                    },
                )

        # Only acknowledge events confirmed successful by the peer.
        if ack_ids:
            SyncEvent.objects.filter(
                event_id__in=ack_ids,
                acknowledged_at__isnull=True,
            ).update(acknowledged_at=timezone.now())

        applied = 0
        pull_errors = []
        events = result.get('events') or []

        # Apply downloaded events individually.
        # Do not advance the cursor past a failed event.
        failed_event = False

        for event in events:
            try:
                with transaction.atomic():
                    apply_event(event)

                applied += 1

            except Exception as exc:
                failed_event = True

                event_id = event.get('event_id')

                pull_errors.append({
                    'event_id': event_id,
                    'error': str(exc)[:300],
                })

                SyncConflict.objects.update_or_create(
                    event_id=event_id,
                    defaults={
                        'model_label': event.get('model_label', ''),
                        'object_uuid': event.get('object_uuid'),
                        'payload': event,
                        'error': str(exc)[:4000],
                        'resolved_at': None,
                    },
                )

                # Stop here: later events must not cause us to
                # skip this failed event permanently.
                break

        if not failed_event:
            peer.last_pulled_id = int(
                result.get('next_cursor') or peer.last_pulled_id
            )

        peer.last_pulled_at = timezone.now()

        errors = (result.get('errors') or []) + pull_errors
        peer.last_error = json.dumps(errors)[:2000] if errors else ''

        peer.save(update_fields=[
            'last_pulled_id',
            'last_pulled_at',
            'last_error',
        ])

        if errors:
            self.stderr.write(
                self.style.WARNING(
                    f"Sync completed with {len(errors)} conflict(s). "
                    "Failed incoming events were not passed over."
                )
            )

        self.stdout.write(
            f"Sync OK: sent {len(outgoing_rows)}, "
            f"received {applied}; cursor {peer.last_pulled_id}"
        )

    def retry_conflicts(self):
        """
        Retry only eligible conflicts. Numeric Payment.visit
        references remain unresolved for manual recovery.
        """
        retry_attempts = 0

        conflicts = SyncConflict.objects.filter(
            resolved_at__isnull=True
        ).order_by('received_at')

        for conflict in conflicts.iterator():
            if retry_attempts >= 50:
                break

            if not is_repairable_payment_conflict(conflict):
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
