from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.dispatch import receiver

from .models import AuditLog, LoginAttempt
from .security import client_ip


@receiver(user_login_failed, dispatch_uid='44spa_login_failed')
def on_login_failed(sender, credentials, request=None, **kwargs):
    LoginAttempt.objects.create(
        username=((credentials or {}).get('username') or '').strip().lower()[:150],
        ip_address=client_ip(request) if request else '', success=False)


@receiver(user_logged_in, dispatch_uid='44spa_login_success')
def on_login(sender, request, user, **kwargs):
    ip = client_ip(request)
    LoginAttempt.objects.create(username=user.get_username().lower()[:150], ip_address=ip, success=True)
    AuditLog.objects.create(user=user, action='LOGIN', model_name='User',
        object_id=str(user.pk), description=f'{user.get_username()} signed in', ip_address=ip or None)


# Register the event-based synchronization signal handlers.
from .sync import events  # noqa: E402,F401
