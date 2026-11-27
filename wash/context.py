from .security import manager_required
from django.utils import timezone


def roles(request):
    user = getattr(request, 'user', None)
    return {'is_manager': bool(user and user.is_authenticated and manager_required(user))}


def sync_status(request):
    """Small global indicator so staff can see whether the local cloud link is alive."""
    from django.conf import settings
    if not getattr(settings, 'SPA_SYNC_REMOTE_URL', ''):
        return {'cloud_sync_configured': False, 'cloud_sync_label': 'Cloud sync not configured', 'cloud_sync_ok': False}
    try:
        from .models import SyncEvent, SyncPeerState, SyncConflict
        peer = SyncPeerState.objects.filter(peer_url=settings.SPA_SYNC_REMOTE_URL).first()
        pending = SyncEvent.objects.filter(acknowledged_at__isnull=True).count()
        conflicts = SyncConflict.objects.filter(resolved_at__isnull=True).count()
        recent = bool(peer and peer.last_success_at and (timezone.now() - peer.last_success_at).total_seconds() < 45)
        if conflicts:
            label, ok = f'Sync conflicts: {conflicts}', False
        elif recent and not pending:
            label, ok = 'Cloud synced', True
        elif recent:
            label, ok = f'Sync pending: {pending}', False
        else:
            label, ok = 'Cloud sync waiting', False
        return {'cloud_sync_configured': True, 'cloud_sync_label': label, 'cloud_sync_ok': ok}
    except Exception:
        return {'cloud_sync_configured': True, 'cloud_sync_label': 'Cloud sync status unavailable', 'cloud_sync_ok': False}
