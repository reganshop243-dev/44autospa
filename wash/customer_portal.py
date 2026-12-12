import secrets
from datetime import timedelta
from functools import wraps

from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.decorators.cache import never_cache
from django.contrib import messages
from django.urls import reverse

from .security import client_ip
from .models import (
    Customer, CustomerPortalAccount, CustomerPortalClaim,
    CustomerPickupRequest, LoginAttempt, WashVisit, Vehicle,
)


def _ip(request):
    # Behind Railway's proxy REMOTE_ADDR is the proxy for everybody, so one customer's
    # wrong passwords would lock out all customers. client_ip() reads the real address.
    return client_ip(request)


def phone_variants(value):
    """Every common way the same Ugandan number may be typed or stored."""
    raw = str(value or '').strip()
    digits = ''.join(ch for ch in raw if ch.isdigit())
    variants = {raw}
    if digits:
        local = None
        if digits.startswith('256') and len(digits) == 12:
            local = '0' + digits[3:]
        elif digits.startswith('0') and len(digits) == 10:
            local = digits
        elif len(digits) == 9:
            local = '0' + digits
        if local:
            variants |= {local, '256' + local[1:], '+256' + local[1:]}
        else:
            variants.add(digits)
    return variants


PHONE_FAIL_LIMIT = 5   # wrong attempts per phone number per 15 minutes (any device)


def phone_locked(phone):
    """True when too many wrong attempts were made against this phone number recently.
    The ticket code has only six digits, so guessing must be limited per phone, not just per device."""
    variants = list(phone_variants(phone))
    if not str(phone or '').strip():
        return False
    return LoginAttempt.objects.filter(
        username__in=variants, success=False,
        created_at__gte=timezone.now() - timedelta(minutes=15),
    ).count() >= PHONE_FAIL_LIMIT


def issue_customer_claim(request, visit):
    customer = visit.vehicle.customer
    if not customer or not customer.phone:
        return
    if CustomerPortalAccount.objects.filter(customer=customer, active=True).exists():
        return
    # The six-digit ticket is also the one-time activation code; no second code to enter.
    code = str(visit.ticket_number)
    CustomerPortalClaim.objects.update_or_create(
        visit=visit,
        defaults={
            'customer': customer,
            'code_hash': make_password(code),
            'expires_at': timezone.now() + timedelta(days=7),
            'used_at': None,
        },
    )
    request.session.setdefault('portal_claim_codes', {})[str(visit.pk)] = code
    request.session.modified = True


def customer_session(request):
    account_id = request.session.get('customer_portal_account_id')
    if not account_id:
        return None
    return CustomerPortalAccount.objects.select_related('customer').filter(pk=account_id, active=True).first()


def customer_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        account = customer_session(request)
        if not account:
            request.session.pop('customer_portal_account_id', None)
            return redirect('customer_login')
        request.customer_portal_account = account
        response = view(request, *args, **kwargs)
        response['Cache-Control'] = 'private, no-store, max-age=0'
        response['Pragma'] = 'no-cache'
        return response
    return wrapped


@never_cache
def customer_login(request):
    if request.method == 'POST':
        phone = request.POST.get('phone', '').strip()[:30]
        password = request.POST.get('password', '')
        ip = _ip(request)
        recent_failures = LoginAttempt.objects.filter(
            ip_address=ip, success=False,
            created_at__gte=timezone.now() - timedelta(minutes=15),
        ).count()
        account = None
        matches = CustomerPortalAccount.objects.select_related('customer').filter(
            customer__phone__in=phone_variants(phone), active=True
        ) if phone else CustomerPortalAccount.objects.none()
        if recent_failures < 10 and not phone_locked(phone):
            candidates = list(matches[:2])
            if len(candidates) == 1 and check_password(password, candidates[0].password_hash):
                account = candidates[0]
        LoginAttempt.objects.create(username=phone, ip_address=ip, success=bool(account))
        if account:
            request.session.cycle_key()
            request.session['customer_portal_account_id'] = account.pk
            account.last_login = timezone.now()
            account.save(update_fields=['last_login'])
            return redirect('customer_home')
        messages.error(request, 'Phone number or password is incorrect. Please try again.')
    return render(request, 'wash/customer_login.html')


@never_cache
def customer_claim(request):
    if request.method == 'POST':
        phone = request.POST.get('phone', '').strip()[:30]
        ticket = request.POST.get('ticket', '').strip().upper()
        code = ticket
        password = request.POST.get('password', '')
        confirm = request.POST.get('confirm_password', '')
        ip = _ip(request)
        failures = LoginAttempt.objects.filter(
            ip_address=ip, success=False,
            created_at__gte=timezone.now() - timedelta(minutes=15),
        ).count()
        claim = CustomerPortalClaim.objects.select_related('customer', 'visit__vehicle').filter(
            customer__phone__in=phone_variants(phone), visit__ticket_number__iexact=ticket,
            used_at__isnull=True, expires_at__gt=timezone.now(),
        ).first() if failures < 10 and not phone_locked(phone) else None
        valid = bool(claim and check_password(code, claim.code_hash))
        if valid and len(password) >= 10 and password == confirm:
            with transaction.atomic():
                account, created = CustomerPortalAccount.objects.get_or_create(
                    customer=claim.customer,
                    defaults={'password_hash': make_password(password)},
                )
                if not created:
                    account.password_hash = make_password(password)
                    account.active = True
                    account.save(update_fields=['password_hash', 'active'])
                now = timezone.now()
                claim.used_at = now
                claim.save(update_fields=['used_at'])
                CustomerPortalClaim.objects.filter(
                    customer=claim.customer, used_at__isnull=True
                ).exclude(pk=claim.pk).update(used_at=now)
            LoginAttempt.objects.create(username=phone, ip_address=ip, success=True)
            request.session.cycle_key()
            request.session['customer_portal_account_id'] = account.pk
            return redirect('customer_home')
        LoginAttempt.objects.create(username=phone, ip_address=ip, success=False)
        if valid and (len(password) < 10 or password != confirm):
            messages.error(request, 'Use a password of at least 10 characters and make both passwords match.')
        else:
            messages.error(request, 'The details or access code are invalid or expired. Ask our cashier for a new customer access code.')
    return render(request, 'wash/customer_claim.html')


@require_POST
def customer_logout(request):
    request.session.pop('customer_portal_account_id', None)
    request.session.cycle_key()
    return redirect('customer_login')


@customer_required
def customer_home(request):
    customer = request.customer_portal_account.customer
    vehicles = Vehicle.objects.filter(customer=customer).order_by('plate_number')
    visits = WashVisit.objects.filter(vehicle__customer=customer).select_related(
        'vehicle', 'service', 'payment'
    ).prefetch_related('service_lines__service', 'employees').order_by('-created_at')[:100]
    pickups = CustomerPickupRequest.objects.filter(customer=customer).order_by('-created_at')[:10]
    return render(request, 'wash/customer_home.html', {
        'customer': customer, 'vehicles': vehicles, 'visits': visits, 'pickups': pickups,
    })


@customer_required
def customer_status_api(request):
    customer = request.customer_portal_account.customer
    visits = WashVisit.objects.filter(vehicle__customer=customer).select_related('vehicle').order_by('-created_at')[:50]
    return JsonResponse({'visits': [{
        'id': v.pk, 'plate': v.vehicle.plate_number, 'ticket': v.ticket_number,
        'status': v.get_status_display(), 'status_code': v.status,
        'updated': timezone.localtime(v.sync_updated_at).strftime('%d %b %Y %H:%M'),
    } for v in visits]})


@customer_required
@require_POST
def customer_pickup_request(request):
    customer = request.customer_portal_account.customer
    vehicle_id = request.POST.get('vehicle')
    vehicle = Vehicle.objects.filter(pk=vehicle_id, customer=customer).first() if (vehicle_id or '').isdigit() else None
    address = request.POST.get('pickup_address', '').strip()
    phone = request.POST.get('contact_phone', '').strip()
    notes = request.POST.get('notes', '').strip()
    if not address or not phone:
        messages.error(request, 'Enter the pickup address and contact phone.')
    elif vehicle_id and not vehicle:
        return HttpResponseForbidden('That vehicle does not belong to your account.')
    elif CustomerPickupRequest.objects.filter(
        customer=customer, status='NEW',
        created_at__gte=timezone.now() - timedelta(minutes=15),
    ).exists():
        messages.info(request, 'You already have a recent pickup request. Our team will contact you shortly.')
    else:
        CustomerPickupRequest.objects.create(
            customer=customer, vehicle=vehicle, pickup_address=address,
            contact_phone=phone, notes=notes,
        )
        messages.success(request, 'Pickup request sent. Our team will contact you shortly.')
    return redirect('customer_home')



def customer_manifest(request):
    from django.http import JsonResponse
    return JsonResponse({
        'id': '/customer/', 'name': '44 Auto Spa Customer',
        'short_name': '44 Auto Spa', 'description': 'Track your car and request vehicle pickup.',
        'start_url': '/customer/', 'scope': '/customer/', 'display': 'standalone',
        'background_color': '#f4f5f7', 'theme_color': '#111318',
        'icons': [
            {'src': '/static/wash/icons/icon-192.png', 'sizes': '192x192', 'type': 'image/png'},
            {'src': '/static/wash/icons/icon-512.png', 'sizes': '512x512', 'type': 'image/png'},
        ],
    }, content_type='application/manifest+json')


def customer_service_worker(request):
    from django.conf import settings
    from django.http import FileResponse
    from pathlib import Path
    path = Path(settings.BASE_DIR) / 'wash' / 'static' / 'wash' / 'customer-sw.js'
    response = FileResponse(open(path, 'rb'), content_type='application/javascript')
    response['Service-Worker-Allowed'] = '/customer/'
    response['Cache-Control'] = 'no-cache'
    return response


def customer_install(request):
    return render(request, 'wash/customer_install.html')


def customer_sticker(request):
    from django.contrib.auth.decorators import login_required
    from django.utils.decorators import method_decorator
    url = request.build_absolute_uri(reverse('customer_install'))
    return render(request, 'wash/customer_sticker.html', {'install_url': url})


from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_GET


@login_required
def pickup_requests_staff(request):
    rows = CustomerPickupRequest.objects.select_related('customer', 'vehicle').order_by(
        'status', '-created_at'
    )[:200]
    return render(request, 'wash/pickup_requests.html', {'requests': rows})


@login_required
@require_POST
def pickup_request_update(request, pk):
    item = get_object_or_404(CustomerPickupRequest, pk=pk)
    status = request.POST.get('status')
    if status not in {'CONTACTED', 'COLLECTED', 'CANCELLED'}:
        return HttpResponseForbidden('Invalid pickup request status.')
    item.status = status
    item.handled_at = timezone.now()
    item.handled_by = request.user
    item.save(update_fields=['status', 'handled_at', 'handled_by'])
    messages.success(request, 'Customer pickup request updated.')
    return redirect('pickup_requests_staff')


@login_required
def customer_qr(request):
    from django.http import HttpResponse
    import qrcode
    from io import BytesIO
    url = request.build_absolute_uri(reverse('customer_install'))
    qr = qrcode.QRCode(box_size=10, border=3)
    qr.add_data(url)
    qr.make(fit=True)
    image = qr.make_image(fill_color='black', back_color='white')
    output = BytesIO()
    image.save(output, format='PNG')
    response = HttpResponse(output.getvalue(), content_type='image/png')
    if request.GET.get('download') == '1':
        response['Content-Disposition'] = 'attachment; filename="44-auto-spa-customer-qr.png"'
    return response


@login_required
@require_POST
def regenerate_customer_claim(request, pk):
    visit = get_object_or_404(WashVisit.objects.select_related('vehicle__customer'), pk=pk)
    customer = visit.vehicle.customer
    if not customer or not customer.phone:
        messages.error(request, 'This vehicle has no customer phone number. Update the customer details first.')
    elif CustomerPortalAccount.objects.filter(customer=customer, active=True).exists():
        messages.error(request, 'This customer already has a portal account. They should sign in using their existing password.')
    else:
        issue_customer_claim(request, visit)
        messages.success(request, 'A fresh one-time customer access code has been generated. Give it to the customer.')
    return redirect('visit_detail', visit.pk)
