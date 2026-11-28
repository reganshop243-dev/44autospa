from django.conf import settings
from django.core.management.base import BaseCommand
from wash.models import SyncConflict, SyncEvent, SyncPeerState


class Command(BaseCommand):
    help = 'Show the current event-based synchronization queue and peer status.'

    def handle(self, *args, **options):
        peer_url = getattr(settings, 'SPA_SYNC_PEER_URL', '')
        peer = SyncPeerState.objects.filter(peer_url=peer_url).first() if peer_url else None
        self.stdout.write(f"Node: {settings.SPA_NODE_NAME}")
        self.stdout.write(f"Peer: {peer_url or 'not configured'}")
        self.stdout.write(f"Pending events: {SyncEvent.objects.filter(acknowledged_at__isnull=True).count()}")
        self.stdout.write(f"Unresolved conflicts: {SyncConflict.objects.filter(resolved_at__isnull=True).count()}")
        if peer:
            self.stdout.write(f"Last success: {peer.last_success_at or 'never'}")
            self.stdout.write(f"Last error: {peer.last_error or 'none'}")
