from django.conf import settings
from django.http import Http404, HttpResponse
from django.urls import Resolver404, resolve, reverse
from django.shortcuts import redirect

from .security import client_ip, is_yard_only, lockout_seconds

YARD_ALLOWED = {'yard', 'yard_action', 'yard_assign', 'yard_manifest', 'login', 'logout', 'service_worker'}
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "font-src 'self'; connect-src 'self'; manifest-src 'self'; worker-src 'self'; object-src 'none'; "
       "frame-ancestors 'none'; form-action 'self'; base-uri 'self'")


def _admin_prefix():
    return '/' + settings.SPA_ADMIN_URL


class AdminAccessMiddleware:
    """The Django admin is reachable only from the server computer unless SPA_ADMIN_FROM_LAN=1.
    Elsewhere on the network it simply does not exist (404)."""
    def __init__(self, get_response): self.get_response = get_response
    def __call__(self, request):
        if request.path.startswith(_admin_prefix()) and not settings.SPA_ADMIN_FROM_LAN:
            if client_ip(request) not in ('127.0.0.1', '::1'):
                raise Http404()
        return self.get_response(request)


class LoginThrottleMiddleware:
    """Locks a device out of the sign-in forms after repeated wrong passwords."""
    def __init__(self, get_response): self.get_response = get_response
    def __call__(self, request):
        if request.method == 'POST' and request.path in (reverse('login'), _admin_prefix() + 'login/'):
            username = (request.POST.get('username') or '').strip().lower()[:150]
            secs = lockout_seconds(username, client_ip(request))
            if secs:
                mins = max(1, (secs + 59) // 60)
                return HttpResponse(f'<h2>Too many failed sign-in attempts</h2><p>Please wait {mins} minute(s) and try again.</p>', status=429)
        return self.get_response(request)


class RoleAccessMiddleware:
    """Yard controllers may only use the yard screen (and sign in/out). Everything else is closed to them."""
    def __init__(self, get_response): self.get_response = get_response
    def __call__(self, request):
        user = getattr(request, 'user', None)
        if user is not None and is_yard_only(user):
            try:
                name = resolve(request.path_info).url_name
            except Resolver404:
                name = None
            if name not in YARD_ALLOWED:
                if request.method == 'GET':
                    return redirect('yard')
                return HttpResponse('Not allowed for your role.', status=403)
        return self.get_response(request)


class SecurityHeadersMiddleware:
    """Content-Security-Policy and no-store caching so pages with business data are not kept by browsers."""
    def __init__(self, get_response): self.get_response = get_response
    def __call__(self, request):
        response = self.get_response(request)
        response.setdefault('Content-Security-Policy', CSP)
        response.setdefault('Permissions-Policy', 'camera=(), microphone=(), geolocation=(), payment=()')
        if not request.path.startswith('/static/'):
            response.setdefault('Cache-Control', 'no-store')
        return response
