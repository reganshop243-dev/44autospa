"""Network/security helpers: client address, sign-in lock-out, role checks."""
from datetime import timedelta

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

LOGIN_WINDOW = timedelta(minutes=10)
MAX_FAILS_PER_USER_IP = 5      # same username from the same device
MAX_FAILS_PER_IP = 20          # any usernames from the same device


def client_ip(request):
    """Address of the device. Behind our own reverse proxy (SPA_BEHIND_PROXY=1) it comes from X-Forwarded-For."""
    header = getattr(settings, 'SPA_CLIENT_IP_HEADER', '')
    if header and getattr(settings, 'SPA_BEHIND_PROXY', False):
        value = request.META.get('HTTP_' + header.upper().replace('-', '_'), '')
        if value:
            return value.split(',')[0].strip()[:45]
    if getattr(settings, 'SPA_BEHIND_PROXY', False):
        xff = request.META.get('HTTP_X_FORWARDED_FOR', '')
        if xff:
            return xff.split(',')[0].strip()[:45]
    return (request.META.get('REMOTE_ADDR') or '')[:45]


def _unlock_seconds(times, limit):
    """times = failure times, newest first. Seconds until fewer than `limit` remain inside the window (0 = not locked)."""
    if len(times) < limit:
        return 0
    unlock_at = times[limit - 1] + LOGIN_WINDOW
    return max(0, int((unlock_at - timezone.now()).total_seconds()) + 1)


def lockout_seconds(username, ip):
    from .models import LoginAttempt
    since = timezone.now() - LOGIN_WINDOW
    fails = LoginAttempt.objects.filter(success=False, created_at__gte=since)
    last_ok = LoginAttempt.objects.filter(success=True, username=username, ip_address=ip, created_at__gte=since).order_by('-created_at').first()
    mine = fails.filter(username=username, ip_address=ip)
    if last_ok:
        mine = mine.filter(created_at__gt=last_ok.created_at)
    a = _unlock_seconds(list(mine.values_list('created_at', flat=True)[:MAX_FAILS_PER_USER_IP]), MAX_FAILS_PER_USER_IP)
    b = _unlock_seconds(list(fails.filter(ip_address=ip).values_list('created_at', flat=True)[:MAX_FAILS_PER_IP]), MAX_FAILS_PER_IP)
    return max(a, b)


YARD_GROUP = 'Yard'
OTHER_ROLE_GROUPS = ['Cashier', 'Manager', 'Owner']


def manager_required(user):
    """Recognize management groups regardless of capitalization.

    Some existing deployments created role groups as `manager`/`owner`,
    while the setup command creates `Manager`/`Owner`.
    """
    if not user or not user.is_authenticated:
        return False
    return user.is_superuser or user.groups.filter(
        Q(name__iexact='Manager') | Q(name__iexact='Owner')
    ).exists()


def is_yard_only(user):
    """Yard controllers see and move cars only: no cash, no reports, nothing else."""
    if not user.is_authenticated or user.is_superuser:
        return False
    names = set(user.groups.values_list('name', flat=True))
    return YARD_GROUP in names and not (names & set(OTHER_ROLE_GROUPS))
