from .security import manager_required


def roles(request):
    user = getattr(request, 'user', None)
    from django.conf import settings
    return {'is_manager': bool(user and user.is_authenticated and manager_required(user)), 'admin_url': '/' + settings.SPA_ADMIN_URL,
            'show_admin': settings.SPA_ADMIN_FROM_LAN or not settings.ON_RAILWAY}


_cache = {'t': 0, 'v': None}


def sync_badge(request):
    """Show the event-sync state without relying on the retired sequence-based tables."""
    import time
    from django.conf import settings
    user = getattr(request, 'user', None)
    if not (user and user.is_authenticated):
        return {}
    peer_url = getattr(settings, 'SPA_SYNC_PEER_URL', '')
    token = getattr(settings, 'SPA_SYNC_TOKEN', '')
    enabled = bool(peer_url and token)
    ctx = {'node_name': settings.SPA_NODE_NAME, 'sync_enabled': enabled}
    if not enabled:
        return ctx
    now = time.time()
    if now - _cache['t'] > 3 or _cache['v'] is None:
        from django.utils import timezone
        from .models import SyncEvent, SyncPeerState
        peer = SyncPeerState.objects.filter(peer_url=peer_url).first()
        pending = SyncEvent.objects.filter(acknowledged_at__isnull=True).count()
        fresh = bool(peer and peer.last_success_at and
                     (timezone.now() - peer.last_success_at).total_seconds() < 30)
        if fresh and not pending:
            value = ('ok', 'Synced')
        elif peer and peer.last_error:
            value = ('off', f'Offline - {pending} change(s) waiting to sync' if pending else 'Offline')
        else:
            value = ('wait', f'Syncing - {pending} waiting' if pending else 'Syncing')
        _cache.update(t=now, v=value)
    ctx['sync_state'], ctx['sync_text'] = _cache['v']
    return ctx
