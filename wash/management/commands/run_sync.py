import json
import time
import urllib.request

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections
from django.utils import timezone

from wash.models import SyncEvent, SyncPeerState, SyncConflict
from wash.sync import apply_event, event_dict

class Command(BaseCommand):
    help = 'Continuously synchronize this database with the configured Railway/peer database.'

    def add_arguments(self, parser):
        parser.add_argument('--interval', type=int, default=8)
        parser.add_argument('--once', action='store_true')
        parser.add_argument('--batch-size', type=int, default=100)

    def handle(self, *args, **opts):
        url = getattr(settings, 'SPA_SYNC_REMOTE_URL', '')
        secret = getattr(settings, 'SPA_SYNC_SHARED_SECRET', '')
        if not url or not secret:
            raise CommandError('Set SPA_SYNC_REMOTE_URL and SPA_SYNC_SHARED_SECRET before running sync.')
        if not url.startswith('https://') and 'localhost' not in url and '127.0.0.1' not in url:
            raise CommandError('The remote sync URL must use HTTPS outside localhost.')
        peer, _ = SyncPeerState.objects.get_or_create(peer_url=url)
        self.stdout.write(self.style.SUCCESS(f'Sync worker started: {url}'))
        while True:
            try:
                self.retry_conflicts()
                self.sync_once(url, secret, peer, opts['batch_size'])
                peer.last_success_at = timezone.now()
                peer.save(update_fields=['last_success_at'])
            except Exception as exc:
                peer.last_error = str(exc)[:2000]
                peer.save(update_fields=['last_error'])
                self.stderr.write(self.style.ERROR(f'Sync failed: {exc}'))
            close_old_connections()
            if opts['once']:
                break
            time.sleep(max(3, opts['interval']))

    def sync_once(self, url, secret, peer, batch_size):
        outgoing_rows = list(SyncEvent.objects.filter(acknowledged_at__isnull=True).order_by('pk')[:batch_size])
        payload = {
            'node_id': getattr(settings, 'SPA_SYNC_NODE_ID', 'local'),
            'since_id': peer.last_pulled_id,
            'events': [event_dict(row) for row in outgoing_rows],
        }
        request = urllib.request.Request(
            url, data=json.dumps(payload).encode('utf-8'),
            headers={'Content-Type': 'application/json', 'X-Sync-Token': secret}, method='POST')
        with urllib.request.urlopen(request, timeout=35) as response:
            result = json.loads(response.read().decode('utf-8'))
        if not result.get('ok') and result.get('error'):
            raise RuntimeError(result['error'])
        ack_ids = result.get('acknowledged') or []
        for failure in result.get('errors') or []:
            row = next((x for x in outgoing_rows if str(x.event_id) == str(failure.get('event_id'))), None)
            if row:
                SyncConflict.objects.update_or_create(
                    event_id=row.event_id,
                    defaults={'model_label': row.model_label, 'object_uuid': row.object_uuid,
                              'payload': event_dict(row), 'error': failure.get('error', 'Remote sync conflict'), 'resolved_at': None},
                )
        if ack_ids:
            SyncEvent.objects.filter(event_id__in=ack_ids, acknowledged_at__isnull=True).update(acknowledged_at=timezone.now())
        applied, pull_errors = 0, []
        for event in result.get('events') or []:
            try:
                apply_event(event)
                applied += 1
            except Exception as exc:
                pull_errors.append({'event_id': event.get('event_id'), 'error': str(exc)[:300]})
                SyncConflict.objects.update_or_create(
                    event_id=event.get('event_id'),
                    defaults={'model_label': event.get('model_label', ''), 'object_uuid': event.get('object_uuid'),
                              'payload': event, 'error': str(exc)[:4000], 'resolved_at': None},
                )
        peer.last_pulled_id = int(result.get('next_cursor') or peer.last_pulled_id)
        peer.last_pulled_at = timezone.now()
        errors = (result.get('errors') or []) + pull_errors
        peer.last_error = json.dumps(errors)[:2000] if errors else ''
        peer.save(update_fields=['last_pulled_id', 'last_pulled_at', 'last_error'])
        if errors:
            self.stderr.write(self.style.WARNING(f"Sync completed with {len(errors)} conflict(s); inspect Sync Conflicts in admin."))
        self.stdout.write(f"Sync OK: sent {len(outgoing_rows)}, received {applied}; cursor {peer.last_pulled_id}")

    def retry_conflicts(self):
        for conflict in SyncConflict.objects.filter(resolved_at__isnull=True).order_by('received_at')[:100]:
            try:
                apply_event(conflict.payload)
                conflict.resolved_at = timezone.now()
                conflict.error = ''
                conflict.save(update_fields=['resolved_at', 'error'])
            except Exception as exc:
                conflict.error = str(exc)[:4000]
                conflict.save(update_fields=['error'])
