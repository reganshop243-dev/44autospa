from decimal import Decimal, InvalidOperation
from datetime import datetime, time

from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.db import transaction
import csv
from datetime import timedelta
from django.db.models import Q, Sum, Count
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from django import forms
from .forms import VisitEditForm, VehicleForm, CustomerForm, VisitForm, PaymentForm, QuickWashForm, CommissionMixin, CommissionPayoutForm, EmployeeForm
from .security import manager_required, client_ip, lockout_seconds
from .models import Vehicle, Customer, WashVisit, Payment, AuditLog, Service, VehicleDetection, Expense, Employee, VisitCommission, CommissionPayout, WashVisitService
from .customer_portal import issue_customer_claim
from .sms import send_visit_notification
from .models import CustomerPickupRequest, CustomerPortalAccount


def audit(request, action, obj, description):
    AuditLog.objects.create(
        user=request.user,
        action=action,
        model_name=obj.__class__.__name__,
        object_id=str(obj.pk),
        description=description,
        ip_address=client_ip(request) or None,
    )


def normalize_plate(value):
    return ' '.join((value or '').upper().split())




PAYABLE_STATUSES = ['COMPLETED', 'PAID', 'RELEASED']   # a car's commission can be paid once the wash is finished


def save_commissions(visit, commissions):
    """commissions = {Employee: amount}. Keeps visit.employees and VisitCommission rows in step.
    A commission that was already paid out is never changed or removed."""
    existing = {c.employee_id: c for c in visit.commissions.all()}
    wanted = {e.pk for e in commissions}
    for emp_id, c in existing.items():
        if not c.is_paid and emp_id not in wanted:
            c.delete()
    for emp, amt in commissions.items():
        c = existing.get(emp.pk)
        if c is None:
            VisitCommission.objects.create(visit=visit, employee=emp, amount=amt)
        elif not c.is_paid and c.amount != amt:
            c.amount = amt
            c.save(update_fields=['amount', 'updated_at'])
    paid_ids = {i for i, c in existing.items() if c.is_paid}
    visit.employees.set(wanted | paid_ids)


def commission_summary(commissions):
    return ', '.join(f'{c.employee.name} {c.amount:,.0f}' for c in commissions) or 'none'


def parse_date_filters(request, default_today=False):
    """Returns (from, to). On first open (no query string) optionally defaults to today."""
    if default_today and 'from' not in request.GET and 'to' not in request.GET:
        t = timezone.localdate().isoformat()
        return t, t
    return request.GET.get('from', '').strip(), request.GET.get('to', '').strip()


@login_required
def dashboard(request):
    today = timezone.localdate()
    visits = WashVisit.objects.filter(created_at__date=today)
    payments = Payment.objects.filter(received_at__date=today)
    revenue = payments.aggregate(s=Sum('amount'))['s'] or Decimal('0')
    expenses = Expense.objects.filter(created_at__date=today).aggregate(s=Sum('amount'))['s'] or Decimal('0')
    comm_paid_today = CommissionPayout.objects.filter(paid_at__date=today).aggregate(s=Sum('amount'))['s'] or Decimal('0')
    comm_earned_today = VisitCommission.objects.filter(visit__created_at__date=today).exclude(visit__status='CANCELLED').aggregate(s=Sum('amount'))['s'] or Decimal('0')
    comm_owed = VisitCommission.objects.filter(payout__isnull=True, visit__status__in=PAYABLE_STATUSES).aggregate(s=Sum('amount'))['s'] or Decimal('0')
    detections = VehicleDetection.objects.filter(detected_at__date=today)
    unmatched = detections.filter(matched_visit__isnull=True).count()
    ctx = {
        'today_visits': visits.count(),
        'waiting': visits.filter(status='WAITING').count(),
        'washing': visits.filter(status='WASHING').count(),
        'completed': visits.filter(status='COMPLETED').count(),
        'paid': visits.filter(status__in=['PAID', 'RELEASED']).count(),
        'released': visits.filter(status='RELEASED').count(),
        'unpaid': visits.exclude(status__in=['PAID', 'RELEASED', 'CANCELLED']).count(),
        'revenue': revenue,
        'expenses': expenses,
        'net': revenue - expenses - comm_paid_today,
        'comm_paid_today': comm_paid_today,
        'comm_earned_today': comm_earned_today,
        'comm_owed': comm_owed,
        'detections': detections.count(),
        'unmatched': unmatched,
        'customer_pickup_requests': CustomerPickupRequest.objects.filter(status='NEW').count(),
        'recent': visits.select_related('vehicle', 'service').order_by('-created_at')[:12],
    }
    return render(request, 'wash/dashboard.html', ctx)


@login_required
def vehicles(request):
    q = request.GET.get('q', '').strip()
    qs = Vehicle.objects.select_related('customer', 'vehicle_type').all().order_by('-last_seen')
    if q:
        p = normalize_plate(q)
        compact = p.replace(' ', '')
        qs = qs.filter(
            Q(plate_number__icontains=p) |
            Q(plate_number__icontains=compact) |
            Q(customer__name__icontains=q) |
            Q(customer__phone__icontains=q)
        )
    return render(request, 'wash/vehicles.html', {'vehicles': qs[:100], 'q': q})


@login_required
def vehicle_create(request):
    if request.method == 'POST':
        f = VehicleForm(request.POST)
        if f.is_valid():
            v = f.save()
            audit(request, 'CREATE', v, f'Created vehicle {v.plate_number}')
            messages.success(request, f'Vehicle {v.plate_number} registered.')
            return redirect('vehicle_detail', v.pk)
    else:
        f = VehicleForm(initial={'plate_number': request.GET.get('plate', '')})
    return render(request, 'wash/form.html', {'form': f, 'title': 'Register Vehicle', 'back_url': 'vehicles'})


@login_required
def customer_create(request):
    if request.method == 'POST':
        f = CustomerForm(request.POST)
        if f.is_valid():
            c = f.save()
            audit(request, 'CREATE', c, f'Created customer {c}')
            messages.success(request, 'Customer saved.')
            return redirect('vehicle_create')
    else:
        f = CustomerForm()
    return render(request, 'wash/form.html', {'form': f, 'title': 'Add Customer', 'back_url': 'vehicles'})


@login_required
def vehicle_detail(request, pk):
    v = get_object_or_404(Vehicle.objects.select_related('customer', 'vehicle_type'), pk=pk)
    visits = v.visits.select_related('service').prefetch_related('payment').order_by('-created_at')[:100]
    total_spent = v.visits.filter(status__in=['PAID', 'RELEASED'], payment__isnull=False).aggregate(s=Sum('payment__amount'))['s'] or 0
    return render(request, 'wash/vehicle_detail.html', {'vehicle': v, 'visits': visits, 'total_spent': total_spent})


@login_required
def visit_create(request):
    initial = {}
    plate = request.GET.get('plate', '').strip()
    if request.method == 'POST':
        f = VisitForm(request.POST)
        if f.is_valid():
            visit = f.save(commit=False)
            visit.created_by = request.user
            visit.price = visit.service.price
            visit.list_price = visit.service.price
            if visit.discount > visit.price and not manager_required(request.user):
                f.add_error('discount', 'Discount cannot exceed the service price.')
            else:
                with transaction.atomic():
                    visit.save()
                    save_commissions(visit, f.cleaned_data['commissions'])
                    issue_customer_claim(request, visit)
                    audit(request, 'CREATE', visit, f'Created wash ticket {visit.ticket_number} for {visit.vehicle.plate_number}; commissions: {commission_summary(visit.commissions.select_related("employee"))}')
                send_visit_notification(request, visit, 'registered')
                messages.success(request, f'Ticket {visit.ticket_number} created.')
                return redirect('visit_detail', visit.pk)
    else:
        if plate:
            v = Vehicle.objects.filter(plate_number=normalize_plate(plate)).first()
            if v:
                initial['vehicle'] = v.pk
        f = VisitForm(initial=initial)
    return render(request, 'wash/form.html', {'form': f, 'title': 'New Wash Ticket', 'back_url': 'queue'})


@login_required
def cashier(request):
    # One vehicle ticket can contain several individually priced services.
    if request.method == 'POST':
        form = QuickWashForm(request.POST)
        selected_ids = request.POST.getlist('service_ids')
        if form.is_valid():
            services = list(form.cleaned_data['service_ids'])
            priced_lines = []
            price_errors = []
            for service in services:
                raw = (request.POST.get(f'service_price_{service.pk}') or '').replace(',', '').strip()
                try:
                    price = Decimal(raw) if raw else service.price
                    if price < 0 or price != price.to_integral_value():
                        raise InvalidOperation
                    priced_lines.append((service, price))
                except (InvalidOperation, ValueError):
                    price_errors.append(f'Enter a valid whole-number price for {service.name}.')
            if price_errors:
                form.add_error(None, ' '.join(price_errors))
            else:
                discount = form.cleaned_data.get('discount') or Decimal('0')
                subtotal = sum((price for _, price in priced_lines), Decimal('0'))
                if discount > subtotal and not manager_required(request.user):
                    form.add_error('discount', 'Discount cannot exceed the combined service price. Manager approval is required.')
                else:
                    with transaction.atomic():
                        plate = form.cleaned_data['plate_number']
                        vehicle = Vehicle.objects.filter(plate_number=plate).first()
                        customer = None
                        cname = form.cleaned_data.get('customer_name', '').strip()
                        phone = form.cleaned_data.get('customer_phone', '').strip()
                        if cname or phone:
                            customer = Customer.objects.filter(phone=phone).first() if phone else None
                            if customer:
                                if cname and not customer.name:
                                    customer.name = cname
                                    customer.save(update_fields=['name'])
                            else:
                                customer = Customer.objects.create(name=cname, phone=phone)
                        if vehicle is None:
                            vehicle = Vehicle.objects.create(plate_number=plate, customer=customer,
                                vehicle_type=form.cleaned_data.get('vehicle_type'),
                                make_model=form.cleaned_data.get('make_model', '').strip(),
                                color=form.cleaned_data.get('color', '').strip())
                        else:
                            changed = []
                            if customer and vehicle.customer_id != customer.id:
                                vehicle.customer = customer; changed.append('customer')
                            if form.cleaned_data.get('vehicle_type') and vehicle.vehicle_type_id != form.cleaned_data['vehicle_type'].id:
                                vehicle.vehicle_type = form.cleaned_data['vehicle_type']; changed.append('vehicle_type')
                            if form.cleaned_data.get('make_model') and not vehicle.make_model:
                                vehicle.make_model = form.cleaned_data['make_model']; changed.append('make_model')
                            if form.cleaned_data.get('color') and not vehicle.color:
                                vehicle.color = form.cleaned_data['color']; changed.append('color')
                            if changed: vehicle.save(update_fields=changed + ['last_seen'])
                        first_service, first_price = priced_lines[0]
                        visit = WashVisit.objects.create(vehicle=vehicle, service=first_service,
                            price=subtotal, list_price=sum((svc.price for svc, _ in priced_lines), Decimal('0')),
                            discount=discount, notes=form.cleaned_data.get('notes', ''), created_by=request.user)
                        WashVisitService.objects.bulk_create([
                            WashVisitService(visit=visit, service=svc, price=price, list_price=svc.price)
                            for svc, price in priced_lines
                        ])
                        save_commissions(visit, form.cleaned_data['commissions'])
                        issue_customer_claim(request, visit)
                        service_summary = ', '.join(f'{svc.name} UGX {price:,.0f}' for svc, price in priced_lines)
                        audit(request, 'CREATE', visit, f'Check-in: {vehicle.plate_number}; {service_summary}; Total UGX {visit.total:,.0f}; commissions: {commission_summary(visit.commissions.select_related("employee"))}')
                    send_visit_notification(request, visit, 'registered')
                    messages.success(request, f'{vehicle.plate_number} checked in with {len(priced_lines)} service(s). Ticket {visit.ticket_number}.')
                    return redirect('visit_detail', visit.pk)
    else:
        form = QuickWashForm(initial={'plate_number': request.GET.get('plate', '')})

    q = request.GET.get('q', '').strip()
    active = WashVisit.objects.filter(status__in=['WAITING', 'WASHING', 'COMPLETED', 'PAID']).select_related('vehicle', 'service').prefetch_related('commissions__employee', 'service_lines__service').order_by('created_at')
    if q:
        p = normalize_plate(q)
        active = active.filter(Q(vehicle__plate_number__icontains=p) | Q(ticket_number__icontains=q.upper()))
    detections = VehicleDetection.objects.select_related('camera').filter(reviewed=False).order_by('-detected_at')[:8]
    return render(request, 'wash/cashier.html', {'visits': active[:100], 'q': q, 'form': form,
        'service_options': Service.objects.filter(active=True).order_by('name'), 'selected_service_ids': request.POST.getlist('service_ids') if request.method == 'POST' else [], 'detections': detections})


@login_required
def visit_detail(request, pk):
    visit = get_object_or_404(WashVisit.objects.select_related('vehicle', 'service', 'created_by', 'cancelled_by'), pk=pk)
    payment_form = PaymentForm(initial={'amount': visit.total})
    if hasattr(visit, 'payment'):
        payment = visit.payment
    else:
        payment = None
    return visit_detail_response(request, visit, payment_form, payment)


EDITABLE_STATUSES = ('WAITING', 'WASHING', 'COMPLETED')   # not yet paid
CASHIER_DELETE_MINUTES = 15


def can_edit_visit(user, visit):
    return visit.status in EDITABLE_STATUSES and not hasattr(visit, 'payment')


def can_delete_visit(user, visit):
    """Managers: any unpaid ticket. Cashiers: only their own ticket, still Waiting, made in the last 15 minutes."""
    if hasattr(visit, 'payment') or visit.commissions.filter(payout__isnull=False).exists():
        return False
    if manager_required(user):
        return visit.status in EDITABLE_STATUSES + ('CANCELLED',)
    return (visit.status == 'WAITING' and visit.created_by_id == user.id
            and timezone.now() - visit.created_at <= timedelta(minutes=CASHIER_DELETE_MINUTES))


def can_edit_commissions(user, visit):
    if visit.status == 'CANCELLED':
        return False
    return visit.status in ('WAITING', 'WASHING') or manager_required(user)


def visit_detail_response(request, visit, payment_form, payment):
    comms = list(visit.commissions.select_related('employee', 'payout'))
    claim_codes = request.session.get('portal_claim_codes', {})
    portal_claim_code = claim_codes.pop(str(visit.pk), None)
    request.session['portal_claim_codes'] = claim_codes
    request.session.modified = True
    return render(request, 'wash/visit_detail.html', {
        'visit': visit, 'payment_form': payment_form, 'payment': payment,
        'portal_claim_code': portal_claim_code,
        'can_issue_portal_claim': bool(
            visit.vehicle.customer_id and visit.vehicle.customer.phone
            and not CustomerPortalAccount.objects.filter(customer_id=visit.vehicle.customer_id, active=True).exists()
        ),
        'commissions': comms, 'commission_total': sum(c.amount for c in comms),
        'can_edit_commissions': can_edit_commissions(request.user, visit),
        'can_edit_visit': can_edit_visit(request.user, visit),
        'can_delete': can_delete_visit(request.user, visit),
        'cashier_delete_minutes': CASHIER_DELETE_MINUTES,
        'can_cancel': manager_required(request.user) and visit.status in ('WAITING', 'WASHING', 'COMPLETED') and not any(c.is_paid for c in comms),
    })


STATUS_TRANSITIONS = {'WASHING': ['WAITING'], 'COMPLETED': ['WASHING'], 'RELEASED': ['PAID']}


def change_status(request, pk, status):
    """Moves a car one step along the workflow. Returns (visit, ok). Safe if two people press at the same time:
    the update only happens if the car is still in the status we read."""
    with transaction.atomic():
        visit = get_object_or_404(WashVisit, pk=pk)
        if status not in STATUS_TRANSITIONS or visit.status not in STATUS_TRANSITIONS[status]:
            return visit, False
        now = timezone.now()
        old = visit.status
        fields = {'status': status}
        if status == 'WASHING': fields['started_at'] = now
        elif status == 'COMPLETED': fields['completed_at'] = now
        elif status == 'RELEASED': fields.update(released_at=now, released_by=request.user)
        if not WashVisit.objects.filter(pk=pk, status=old).update(**fields):
            return visit, False
        visit.refresh_from_db()
        # QuerySet.update above provides the concurrency guard; save the confirmed
        # state through SyncTrackedModel so the Railway customer portal sees it.
        visit.save(update_fields=list(fields.keys()))
        audit(request, 'RELEASE' if status == 'RELEASED' else 'STATUS', visit, f'{old} → {status} for {visit.ticket_number}')
    if status == 'RELEASED':
        # Refresh first-time activation for customers who have not yet created an account.
        issue_customer_claim(request, visit)
        send_visit_notification(request, visit, 'released')
    return visit, True


def _safe_next(request):
    from django.utils.http import url_has_allowed_host_and_scheme
    nxt = request.POST.get('next', '')
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return nxt
    return ''


@login_required
def visit_status(request, pk, status):
    if request.method != 'POST':
        return HttpResponseForbidden('Status changes must be submitted as POST actions.')
    nxt = _safe_next(request)
    visit, ok = change_status(request, pk, status)
    if not ok:
        if nxt:      # e.g. someone else just moved the car: say so and return to the list
            messages.error(request, f'{visit.vehicle.plate_number} could not be moved - it is now {visit.get_status_display()}.')
            return redirect(nxt)
        return HttpResponseForbidden('Invalid status transition.')
    messages.success(request, f'{visit.vehicle.plate_number} moved to {visit.get_status_display()}.')
    return redirect(nxt) if nxt else redirect('visit_detail', pk)


YARD_ACTIONS = {'start': 'WASHING', 'finish': 'COMPLETED', 'release': 'RELEASED'}


@login_required
def yard(request):
    """Online-first yard controller: stage vehicles and assign washers."""
    q = request.GET.get('q', '').strip()
    qs = WashVisit.objects.filter(status__in=['WAITING', 'WASHING', 'COMPLETED', 'PAID']).select_related('vehicle', 'service').prefetch_related('employees', 'service_lines__service').order_by('created_at')
    if q:
        qs = qs.filter(vehicle__plate_number__icontains=normalize_plate(q))
    stages = {'WAITING': [], 'WASHING': [], 'COMPLETED': [], 'PAID': []}
    for visit in qs:
        visit.assigned_ids = {e.pk for e in visit.employees.all()}
        visit.can_assign = visit.status in ('WAITING', 'WASHING') or not visit.assigned_ids
        stages[visit.status].append(visit)
    released_today = WashVisit.objects.filter(status='RELEASED', released_at__date=timezone.localdate()).count()
    columns = [
        {'code': 'WAITING', 'title': 'Waiting', 'hint': 'Registered, not yet in a bay', 'visits': stages['WAITING']},
        {'code': 'WASHING', 'title': 'Being washed', 'hint': 'In a bay now', 'visits': stages['WASHING']},
        {'code': 'COMPLETED', 'title': 'Finished — waiting for payment', 'hint': 'Washed. Cashier must take payment before release', 'visits': stages['COMPLETED']},
        {'code': 'PAID', 'title': 'Paid — ready to release', 'hint': 'Customer has paid. Hand the car over', 'visits': stages['PAID']},
    ]
    return render(request, 'wash/yard.html', {'columns': columns, 'q': q, 'released_today': released_today,
                                              'workers': Employee.objects.filter(active=True).order_by('name')})


@login_required
def yard_assign(request, pk):
    """Yard controller picks the washers for a car. No money is shown or entered here: each new washer gets their
    usual commission (set on the Workers page), and amounts already entered by the cashier are kept."""
    if request.method != 'POST':
        return HttpResponseForbidden('Assigning washers must be submitted as POST.')
    visit = get_object_or_404(WashVisit.objects.select_related('vehicle'), pk=pk)
    if visit.status not in ('WAITING', 'WASHING', 'COMPLETED', 'PAID'):
        messages.error(request, f'{visit.vehicle.plate_number} is {visit.get_status_display()}: washers can no longer be changed.')
        return redirect('yard')
    chosen = list(Employee.objects.filter(active=True, pk__in=request.POST.getlist('employees')))
    if not chosen:
        messages.error(request, 'Tick at least one washer.')
        return redirect('yard')
    existing = list(visit.commissions.select_related('employee'))
    if existing and visit.status in ('COMPLETED', 'PAID'):
        messages.error(request, f'{visit.vehicle.plate_number}: washers were already assigned. Ask the cashier to change them now that the wash is finished.')
        return redirect('yard')
    kept = {c.employee_id: c.amount for c in existing}
    with transaction.atomic():
        before = commission_summary(existing)
        save_commissions(visit, {e: kept.get(e.pk, e.default_commission) for e in chosen})
        after = ', '.join(e.name for e in chosen)
        audit(request, 'UPDATE', visit, f'Yard: washers on {visit.ticket_number} ({visit.vehicle.plate_number}) set to {after} (before: {before})')
    messages.success(request, f'{visit.vehicle.plate_number}: washers set to {after}.')
    return redirect('yard')


@login_required
def yard_action(request, pk, action):
    if request.method != 'POST':
        return HttpResponseForbidden('Yard actions must be submitted as POST.')
    status = YARD_ACTIONS.get(action)
    if not status:
        return HttpResponseForbidden('Unknown action.')
    if action == 'start':
        visit_to_start = get_object_or_404(WashVisit, pk=pk)
        if not visit_to_start.employees.exists():
            messages.error(request, f'Assign at least one washer to {visit_to_start.vehicle.plate_number} before starting the wash.')
            return redirect('yard')
    visit, ok = change_status(request, pk, status)
    plate = visit.vehicle.plate_number
    if ok:
        messages.success(request, f'{plate}: {visit.get_status_display()}.')
    else:
        messages.error(request, f'{plate} could not be moved — someone else may have just changed it (now: {visit.get_status_display()}).')
    return redirect('yard')


@login_required
def payment_create(request, pk):
    visit = get_object_or_404(WashVisit.objects.select_related('vehicle', 'service', 'created_by'), pk=pk)
    if visit.status != 'COMPLETED':
        return HttpResponseForbidden('Only completed washes can be paid.')
    if request.method != 'POST':
        return redirect('visit_detail', pk)
    if hasattr(visit, 'payment'):
        return HttpResponseForbidden('This visit is already paid.')
    f = PaymentForm(request.POST)
    if f.is_valid():
        amount = Decimal(f.cleaned_data['amount'])
        if amount != visit.total:
            f.add_error('amount', f'Payment must equal UGX {visit.total:,.0f}.')
        else:
            with transaction.atomic():
                p = f.save(commit=False)
                p.visit = visit
                p.received_by = request.user
                p.save()
                visit.status = 'PAID'
                visit.paid_at = timezone.now()
                visit.save(update_fields=['status', 'paid_at'])
                audit(request, 'PAY', visit, f'Payment of UGX {p.amount:,.0f} received via {p.get_method_display()}')
            messages.success(request, 'Payment recorded. Vehicle can now be released.')
            return redirect('receipt', pk)
    return visit_detail_response(request, visit, f, None)


@login_required
def receipt(request, pk):
    visit = get_object_or_404(WashVisit.objects.select_related('vehicle', 'service'), pk=pk)
    payment = getattr(visit, 'payment', None)
    if not payment:
        return HttpResponseForbidden('Receipt is available after payment.')
    return render(request, 'wash/receipt.html', {'visit': visit, 'payment': payment})


@login_required
def release_from_receipt(request, pk):
    if request.method != 'POST':
        return HttpResponseForbidden('Vehicle release must be submitted as POST.')
    visit = get_object_or_404(WashVisit.objects.select_related('vehicle'), pk=pk)
    if not getattr(visit, 'payment', None):
        return HttpResponseForbidden('Record payment before releasing this vehicle.')
    if visit.status == 'RELEASED':
        return redirect('release_receipt', pk)
    if visit.status != 'PAID':
        return HttpResponseForbidden('Only paid vehicles can be released.')
    released_visit, ok = change_status(request, pk, 'RELEASED')
    if not ok:
        return HttpResponseForbidden('Vehicle status changed. Refresh and try again.')
    messages.success(request, f'{released_visit.vehicle.plate_number} released successfully.')
    return redirect('release_receipt', pk)


@login_required
def release_receipt(request, pk):
    visit = get_object_or_404(WashVisit.objects.select_related('vehicle', 'service', 'created_by', 'released_by').prefetch_related('employees'), pk=pk)
    payment = getattr(visit, 'payment', None)
    if visit.status != 'RELEASED' or not payment:
        return HttpResponseForbidden('Release receipt is available only after payment and vehicle release.')
    return render(request, 'wash/release_receipt.html', {'visit': visit, 'payment': payment})


QUEUE_ACTIVE = ['WAITING', 'WASHING', 'COMPLETED', 'PAID']


@login_required
def queue(request):
    """Wash queue. Opens on today's cars; filter by date, stage, plate/ticket and worker."""
    from urllib.parse import urlencode
    today = timezone.localdate()
    first_open = 'from' not in request.GET and 'to' not in request.GET
    date_from = today.isoformat() if first_open else request.GET.get('from', '').strip()
    date_to = today.isoformat() if first_open else request.GET.get('to', '').strip()
    status = request.GET.get('status', 'active').strip() or 'active'
    q = request.GET.get('q', '').strip()
    worker = request.GET.get('worker', '').strip()

    base = WashVisit.objects.select_related('vehicle', 'service').prefetch_related('commissions__employee', 'service_lines__service')
    if date_from: base = base.filter(created_at__date__gte=date_from)
    if date_to: base = base.filter(created_at__date__lte=date_to)
    if q:
        base = base.filter(Q(vehicle__plate_number__icontains=normalize_plate(q)) | Q(ticket_number__icontains=q.upper()))
    if worker: base = base.filter(commissions__employee_id=worker)
    base = base.distinct()

    counts = {r['status']: r['n'] for r in base.order_by().values('status').annotate(n=Count('pk', distinct=True))}
    if status == 'active': visits = base.filter(status__in=QUEUE_ACTIVE)
    elif status == 'all': visits = base
    else: visits = base.filter(status=status)
    visits = visits.order_by('created_at')

    def link(**over):
        params = {'from': date_from, 'to': date_to, 'q': q, 'worker': worker, 'status': status}
        params.update(over)
        return '?' + urlencode(params)

    chips = [('active', 'All active', sum(counts.get(s, 0) for s in QUEUE_ACTIVE))] + \
            [(code, label, counts.get(code, 0)) for code, label in WashVisit.STATUS_CHOICES if code != 'CANCELLED'] + \
            [('all', 'Everything', sum(counts.values()))]
    chips = [{'code': c, 'label': l, 'n': n, 'url': link(status=c), 'on': status == c} for c, l, n in chips]
    older = 0
    if date_from:
        older = WashVisit.objects.filter(status__in=QUEUE_ACTIVE, created_at__date__lt=date_from).count()
    filters_on = sum(bool(x) for x in (q, worker, status not in ('active',))) + (0 if (date_from == today.isoformat() and date_to == today.isoformat()) else 1)
    return render(request, 'wash/queue.html', {
        'visits': visits[:400], 'chips': chips, 'status': status, 'q': q, 'worker': worker, 'date_from': date_from,
        'date_to': date_to, 'workers': Employee.objects.order_by('name'), 'older_unfinished': older,
        'is_today': date_from == today.isoformat() and date_to == today.isoformat(), 'filters_on': filters_on,
        'here': request.get_full_path(), 'total': visits.count(),
    })


@login_required
@user_passes_test(manager_required)
def services(request):
    items = Service.objects.all().order_by('name')
    return render(request, 'wash/services.html', {'services': items})


@login_required
@user_passes_test(manager_required)
def service_create(request):
    from django.forms import ModelForm
    class ServiceForm(ModelForm):
        class Meta:
            model = Service
            fields = ['name', 'description', 'price', 'active']
    instance = Service()
    f = ServiceForm(request.POST or None, instance=instance)
    if f.is_valid():
        obj = f.save()
        audit(request, 'CREATE', obj, f'Created service {obj.name} at UGX {obj.price:,.0f}')
        messages.success(request, 'Service saved.')
        return redirect('services')
    return render(request, 'wash/form.html', {'form': f, 'title': 'Add Service', 'back_url': 'services'})


@login_required
@user_passes_test(manager_required)
def service_edit(request, pk):
    from django.forms import ModelForm
    class ServiceForm(ModelForm):
        class Meta:
            model = Service
            fields = ['name', 'description', 'price', 'active']
    obj = get_object_or_404(Service, pk=pk)
    old_price = obj.price
    f = ServiceForm(request.POST or None, instance=obj)
    if f.is_valid():
        obj = f.save()
        audit(request, 'UPDATE', obj, f'Updated service {obj.name}; price {old_price:,.0f} → {obj.price:,.0f}')
        messages.success(request, 'Service updated.')
        return redirect('services')
    return render(request, 'wash/form.html', {'form': f, 'title': f'Edit Service — {obj.name}', 'back_url': 'services'})


@login_required
@user_passes_test(manager_required)
def expenses(request):
    items = Expense.objects.select_related('paid_by').order_by('-created_at')
    date_from=request.GET.get('from','').strip(); date_to=request.GET.get('to','').strip()
    category=request.GET.get('category','').strip(); paid_by=request.GET.get('paid_by','').strip()
    if date_from: items=items.filter(created_at__date__gte=date_from)
    if date_to: items=items.filter(created_at__date__lte=date_to)
    if category: items=items.filter(category__icontains=category)
    if paid_by: items=items.filter(paid_by_id=paid_by)
    total=items.aggregate(s=Sum('amount'))['s'] or 0
    from datetime import timedelta
    from urllib.parse import urlencode
    today=timezone.localdate(); week=today-timedelta(days=today.weekday()); month=today.replace(day=1)
    def rng(label,a,b):
        params={'from':a,'to':b,'category':category,'paid_by':paid_by}
        return {'label':label,'url':'?'+urlencode(params),'on':(date_from==a and date_to==b)}
    ranges=[rng('Today',today.isoformat(),today.isoformat()),rng('This week',week.isoformat(),today.isoformat()),rng('This month',month.isoformat(),today.isoformat()),rng('All time','','')]
    return render(request,'wash/expenses.html',{'ranges':ranges,'expenses':items[:500],'total':total,'date_from':date_from,'date_to':date_to,'category':category,'paid_by':paid_by,'users':__import__('django.contrib.auth',fromlist=['get_user_model']).get_user_model().objects.filter(expense__isnull=False).distinct()})

@login_required
@user_passes_test(manager_required)
def expense_create(request):
    from django.forms import ModelForm
    class ExpenseForm(ModelForm):
        class Meta:
            model=Expense
            fields=['category','amount','description']
            widgets={'amount':__import__('django.forms',fromlist=['NumberInput']).NumberInput(attrs={'inputmode':'numeric','min':'0','step':'1','placeholder':'UGX'}),
                     'category':__import__('django.forms',fromlist=['TextInput']).TextInput(attrs={'placeholder':'e.g. Soap, Fuel, Water'}),
                     'description':__import__('django.forms',fromlist=['Textarea']).Textarea(attrs={'rows':2})}
    f=ExpenseForm(request.POST or None)
    if f.is_valid():
        obj=f.save(commit=False); obj.paid_by=request.user; obj.save()
        audit(request,'CREATE',obj,f'Expense UGX {obj.amount:,.0f}: {obj.category}')
        messages.success(request,'Expense recorded.'); return redirect('expenses')
    return render(request,'wash/form.html',{'form':f,'title':'Record Expense','back_url':'expenses'})

@login_required
@user_passes_test(manager_required)
def reports(request):
    visits=WashVisit.objects.select_related('vehicle','vehicle__customer','service','created_by').prefetch_related('payment','employees','commissions__employee').order_by('-created_at')
    customer=request.GET.get('customer','').strip()
    plate=request.GET.get('plate','').strip(); status=request.GET.get('status','').strip()
    date_from=request.GET.get('from','').strip(); date_to=request.GET.get('to','').strip()
    service=request.GET.get('service','').strip(); employee=request.GET.get('employee','').strip()
    if plate: visits=visits.filter(vehicle__plate_number__icontains=normalize_plate(plate))
    if customer: visits=visits.filter(Q(vehicle__customer__name__icontains=customer)|Q(vehicle__customer__phone__icontains=customer.replace(' ','')))
    if status: visits=visits.filter(status=status)
    if date_from: visits=visits.filter(created_at__date__gte=date_from)
    if date_to: visits=visits.filter(created_at__date__lte=date_to)
    if service: visits=visits.filter(Q(service_id=service) | Q(service_lines__service_id=service))
    if employee: visits=visits.filter(employees__id=employee)
    visits=visits.distinct()
    visit_ids=list(visits.values_list('pk',flat=True))
    pay_qs=Payment.objects.filter(visit_id__in=visit_ids)
    paid=pay_qs.aggregate(s=Sum('amount'))['s'] or 0
    by_method=[{'method':dict(Payment.METHOD_CHOICES).get(r['method'],r['method']),'total':r['t'],'count':r['c']} for r in pay_qs.values('method').annotate(t=Sum('amount'),c=Count('id')).order_by('-t')]
    expenses_qs=Expense.objects.all()
    if date_from: expenses_qs=expenses_qs.filter(created_at__date__gte=date_from)
    if date_to: expenses_qs=expenses_qs.filter(created_at__date__lte=date_to)
    exp_total=expenses_qs.aggregate(s=Sum('amount'))['s'] or 0

    # ---- worker commission: what was earned on the cars in this report, what was paid out in this period
    comm_qs=VisitCommission.objects.filter(visit_id__in=visit_ids).exclude(visit__status='CANCELLED')
    if employee: comm_qs=comm_qs.filter(employee_id=employee)
    comm_earned=comm_qs.aggregate(s=Sum('amount'))['s'] or 0
    comm_unpaid=comm_qs.filter(payout__isnull=True).aggregate(s=Sum('amount'))['s'] or 0
    payouts_qs=CommissionPayout.objects.all()
    if date_from: payouts_qs=payouts_qs.filter(paid_at__date__gte=date_from)
    if date_to: payouts_qs=payouts_qs.filter(paid_at__date__lte=date_to)
    if employee: payouts_qs=payouts_qs.filter(employee_id=employee)
    comm_paid_out=payouts_qs.aggregate(s=Sum('amount'))['s'] or 0
    workers=comm_qs.values('employee__name').annotate(
        cars=Count('visit',distinct=True), earned=Sum('amount'),
        paid=Sum('amount',filter=Q(payout__isnull=False))).order_by('employee__name')
    worker_rows=[{'name':w['employee__name'],'cars':w['cars'],'earned':w['earned'] or 0,'paid':w['paid'] or 0,'owed':(w['earned'] or 0)-(w['paid'] or 0)} for w in workers]
    net=paid-exp_total-comm_paid_out
    reductions=sum(((max(0,(lp if lp is not None else p)-p)+d) for lp,p,d in WashVisit.objects.filter(pk__in=visit_ids).exclude(status='CANCELLED').values_list('list_price','price','discount')),0)

    if request.GET.get('export')=='csv':
        resp=HttpResponse(content_type='text/csv'); resp['Content-Disposition']='attachment; filename="44-auto-spa-report.csv"'
        w=csv.writer(resp); w.writerow(['Ticket','Date','Plate','Customer','Phone','Service','Workers and commission (UGX)','Commission total','Discount / price reduction','Reason','Total','Status','Payment method','Paid','Cashier'])
        for v in visits[:5000]:
            comms=list(v.commissions.all())
            w.writerow([v.ticket_number,v.created_at.astimezone().strftime('%Y-%m-%d %H:%M'),v.vehicle.plate_number,(v.vehicle.customer.name if v.vehicle.customer else ''),(v.vehicle.customer.phone if v.vehicle.customer else ''),v.service_names,'; '.join(f'{c.employee.name}: {c.amount:.0f}' for c in comms),sum(c.amount for c in comms),v.reduction,v.adjust_reason,v.total,v.get_status_display(),v.payment.get_method_display() if hasattr(v,'payment') else '',v.payment.amount if hasattr(v,'payment') else '',v.created_by])
        return resp
    return render(request,'wash/reports.html',{'visits':visits[:500],'paid_total':paid,'expense_total':exp_total,'net_total':net,'by_method':by_method,
        'reductions':reductions,'comm_earned':comm_earned,'comm_unpaid':comm_unpaid,'comm_paid_out':comm_paid_out,'worker_rows':worker_rows,
        'plate':plate,'customer':customer,'status':status,'date_from':date_from,'date_to':date_to,'service_id':service,'employee_id':employee,'services':Service.objects.all().order_by('name'),'employees':Employee.objects.all().order_by('name'),'statuses':WashVisit.STATUS_CHOICES})

@login_required
@user_passes_test(manager_required)
def employee_list(request):
    if request.method=='POST':
        form=EmployeeForm(request.POST)
        if form.is_valid():
            obj=form.save(); audit(request,'CREATE',obj,f'Employee record saved: {obj.name}')
            messages.success(request,'Employee saved.'); return redirect('employees')
    else: form=EmployeeForm()
    employees=Employee.objects.all().order_by('name').annotate(
        owed=Sum('commissions__amount',filter=Q(commissions__payout__isnull=True,commissions__visit__status__in=PAYABLE_STATUSES)))
    return render(request,'wash/employees.html',{'employees':employees,'form':form})

@login_required
@user_passes_test(manager_required)
def employee_edit(request,pk):
    obj=get_object_or_404(Employee,pk=pk)
    form=EmployeeForm(request.POST or None,instance=obj)
    if form.is_valid():
        obj=form.save(); audit(request,'UPDATE',obj,f'Employee updated: {obj.name}; active={obj.active}; default commission {obj.default_commission:,.0f}')
        messages.success(request,'Employee updated.'); return redirect('employees')
    return render(request,'wash/form.html',{'form':form,'title':f'Edit worker — {obj.name}','back_url':'employees'})

@login_required
@user_passes_test(manager_required)
def completed_released(request):
    visits=WashVisit.objects.filter(status__in=['COMPLETED','RELEASED']).select_related('vehicle','service','created_by','released_by').prefetch_related('employees','payment').order_by('-completed_at','-released_at')
    plate=request.GET.get('plate','').strip(); status=request.GET.get('status','').strip()
    date_from=request.GET.get('from','').strip(); date_to=request.GET.get('to','').strip()
    employee=request.GET.get('employee','').strip()
    if plate: visits=visits.filter(vehicle__plate_number__icontains=normalize_plate(plate))
    if status in ['COMPLETED','RELEASED']: visits=visits.filter(status=status)
    if date_from: visits=visits.filter(Q(completed_at__date__gte=date_from) | Q(released_at__date__gte=date_from))
    if date_to: visits=visits.filter(Q(completed_at__date__lte=date_to) | Q(released_at__date__lte=date_to))
    if employee: visits=visits.filter(employees__id=employee)
    return render(request,'wash/completed_released.html',{'visits':visits.distinct()[:500],'plate':plate,'status':status,'date_from':date_from,'date_to':date_to,'employee_id':employee,'employees':Employee.objects.filter(active=True).order_by('name')})

@login_required
@user_passes_test(manager_required)
def audit_logs(request):
    logs = AuditLog.objects.select_related('user').all()[:300]
    from .models import LoginAttempt
    return render(request, 'wash/audit.html', {'logs': logs, 'attempts': LoginAttempt.objects.all()[:100]})


# --------------------------------------------------------------------------------------
# Commissions: per-car entry, evening payout, receipts, cancellation
# --------------------------------------------------------------------------------------
class CommissionEditForm(CommissionMixin, forms.Form):
    employees = forms.ModelMultipleChoiceField(queryset=Employee.objects.none(), required=False, label='Workers')


@login_required
def visit_commissions(request, pk):
    """Change who washed the car and each worker's commission. Paid-out lines are locked."""
    visit = get_object_or_404(WashVisit.objects.select_related('vehicle', 'service'), pk=pk)
    if not can_edit_commissions(request.user, visit):
        return HttpResponseForbidden('Workers and commissions on this ticket can only be changed by a manager.')
    existing = list(visit.commissions.select_related('employee'))
    locked = [c for c in existing if c.is_paid]
    open_lines = [c for c in existing if not c.is_paid]
    locked_ids = [c.employee_id for c in locked]
    qs = Employee.objects.filter(Q(active=True) | Q(pk__in=[c.employee_id for c in open_lines])).exclude(pk__in=locked_ids).order_by('name')
    initial = {'employees': [c.employee_id for c in open_lines], 'commissions': {c.employee_id: int(c.amount) for c in open_lines}}
    form = CommissionEditForm(request.POST or None, initial=initial)
    form.fields['employees'].queryset = qs
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            before = commission_summary(existing)
            save_commissions(visit, form.cleaned_data['commissions'])
            after = commission_summary(visit.commissions.select_related('employee'))
            audit(request, 'UPDATE', visit, f'Commissions changed on {visit.ticket_number}: [{before}] -> [{after}]')
        messages.success(request, 'Workers and commissions updated.')
        return redirect('visit_detail', visit.pk)
    return render(request, 'wash/visit_commissions.html', {'visit': visit, 'form': form, 'locked': locked})


@login_required
@user_passes_test(manager_required)
def visit_cancel(request, pk):
    visit = get_object_or_404(WashVisit, pk=pk)
    if request.method != 'POST':
        return HttpResponseForbidden('Cancellation must be submitted as a POST action.')
    reason = request.POST.get('reason', '').strip()
    if visit.status not in ('WAITING', 'WASHING', 'COMPLETED') or hasattr(visit, 'payment'):
        return HttpResponseForbidden('Only unpaid tickets that are not yet released can be cancelled.')
    if visit.commissions.filter(payout__isnull=False).exists():
        return HttpResponseForbidden('Commission was already paid on this ticket, so it cannot be cancelled.')
    if not reason:
        messages.error(request, 'Please give a reason for cancelling the ticket.')
        return redirect('visit_detail', pk)
    old = visit.status
    visit.status = 'CANCELLED'; visit.cancelled_at = timezone.now(); visit.cancel_reason = reason[:255]; visit.cancelled_by = request.user
    visit.save(update_fields=['status', 'cancelled_at', 'cancel_reason', 'cancelled_by'])
    audit(request, 'CANCEL', visit, f'{visit.ticket_number} cancelled (was {old}). Reason: {reason}')
    messages.success(request, f'{visit.ticket_number} cancelled. Its commissions are no longer payable.')
    return redirect('visit_detail', pk)


def _commission_filters(request, default_today):
    f = {
        'date_from': None, 'date_to': None,
        'employee': request.GET.get('employee', '').strip(),
        'status': request.GET.get('status', 'unpaid').strip() or 'unpaid',
        'plate': request.GET.get('plate', '').strip(),
        'customer': request.GET.get('customer', '').strip(),
    }
    f['date_from'], f['date_to'] = parse_date_filters(request, default_today)
    return f


def _commission_queryset(f, payable_only=False):
    qs = VisitCommission.objects.select_related('visit', 'visit__vehicle', 'visit__service', 'employee', 'payout').exclude(visit__status='CANCELLED')
    if f['date_from']: qs = qs.filter(visit__created_at__date__gte=f['date_from'])
    if f['date_to']: qs = qs.filter(visit__created_at__date__lte=f['date_to'])
    if f['employee']: qs = qs.filter(employee_id=f['employee'])
    if f['plate']: qs = qs.filter(visit__vehicle__plate_number__icontains=normalize_plate(f['plate']))
    if f['customer'] == 'paid': qs = qs.filter(visit__payment__isnull=False)
    elif f['customer'] == 'unpaid': qs = qs.filter(visit__payment__isnull=True)
    if payable_only: qs = qs.filter(visit__status__in=PAYABLE_STATUSES)
    return qs


@login_required
@user_passes_test(manager_required)
def commissions(request):
    """Evening page: what each worker earned, what is still owed, and who has been paid."""
    f = _commission_filters(request, default_today=True)
    base = _commission_queryset(f)
    finished = base.filter(visit__status__in=PAYABLE_STATUSES)
    in_progress = base.filter(visit__status__in=['WAITING', 'WASHING'])
    shown = finished
    if f['status'] == 'unpaid': shown = finished.filter(payout__isnull=True)
    elif f['status'] == 'paid': shown = finished.filter(payout__isnull=False)
    shown = shown.order_by('employee__name', '-visit__created_at')

    per_worker = finished.values('employee_id', 'employee__name').annotate(
        cars=Count('visit', distinct=True), earned=Sum('amount'),
        paid=Sum('amount', filter=Q(payout__isnull=False))).order_by('employee__name')
    rows = []
    for w in per_worker:
        earned = w['earned'] or 0; paid = w['paid'] or 0
        rows.append({'id': w['employee_id'], 'name': w['employee__name'], 'cars': w['cars'], 'earned': earned, 'paid': paid, 'owed': earned - paid})
    total_earned = sum(r['earned'] for r in rows); total_paid = sum(r['paid'] for r in rows)

    payouts = CommissionPayout.objects.select_related('employee', 'paid_by')
    if f['date_from']: payouts = payouts.filter(paid_at__date__gte=f['date_from'])
    if f['date_to']: payouts = payouts.filter(paid_at__date__lte=f['date_to'])
    if f['employee']: payouts = payouts.filter(employee_id=f['employee'])

    if request.GET.get('export') == 'csv':
        resp = HttpResponse(content_type='text/csv'); resp['Content-Disposition'] = 'attachment; filename="44-auto-spa-commissions.csv"'
        w = csv.writer(resp); w.writerow(['Worker', 'Ticket', 'Date', 'Plate', 'Service', 'Vehicle status', 'Commission (UGX)', 'Paid out', 'Paid on'])
        for c in shown[:5000]:
            w.writerow([c.employee.name, c.visit.ticket_number, c.visit.created_at.astimezone().strftime('%Y-%m-%d %H:%M'), c.visit.vehicle.plate_number, c.visit.service.name, c.visit.get_status_display(), f'{c.amount:.0f}', 'Yes' if c.payout_id else 'No', c.payout.paid_at.astimezone().strftime('%Y-%m-%d %H:%M') if c.payout_id else ''])
        return resp

    query = request.GET.copy(); query.pop('export', None)
    qs_for_pay = {k: v for k, v in (('from', f['date_from']), ('to', f['date_to']), ('plate', f['plate']), ('customer', f['customer'])) if v}
    from urllib.parse import urlencode
    ctx = {
        'f': f, 'lines': shown[:1000], 'rows': rows, 'total_earned': total_earned, 'total_paid': total_paid, 'total_owed': total_earned - total_paid,
        'in_progress_count': in_progress.values('visit').distinct().count(), 'in_progress_amount': in_progress.aggregate(s=Sum('amount'))['s'] or 0,
        'payouts': payouts[:200], 'payouts_total': payouts.aggregate(s=Sum('amount'))['s'] or 0,
        'employees': Employee.objects.order_by('name'), 'pay_query': urlencode(qs_for_pay),
        'export_query': request.GET.urlencode() if request.GET else urlencode({'from': f['date_from'], 'to': f['date_to']}),
    }
    return render(request, 'wash/commissions.html', ctx)


@login_required
@user_passes_test(manager_required)
def commission_pay(request, employee_id):
    """Select the cars to settle for one worker and record the payment."""
    emp = get_object_or_404(Employee, pk=employee_id)
    f = _commission_filters(request, default_today=False)
    f['employee'] = str(emp.pk)
    items = _commission_queryset(f, payable_only=True).filter(payout__isnull=True).order_by('visit__created_at')
    form = CommissionPayoutForm(request.POST or None)
    if request.method == 'POST':
        ids = request.POST.getlist('item')
        if form.is_valid() and ids:
            with transaction.atomic():
                chosen = list(VisitCommission.objects.select_for_update().filter(pk__in=ids, employee=emp, payout__isnull=True, visit__status__in=PAYABLE_STATUSES))
                if len(chosen) != len(set(ids)) or not chosen:
                    messages.error(request, 'Some selected lines were already paid or are no longer payable. Please review the list and try again.')
                    return redirect(request.get_full_path())
                total = sum(c.amount for c in chosen)
                payout = CommissionPayout.objects.create(employee=emp, amount=total, method=form.cleaned_data['method'], reference=form.cleaned_data['reference'], note=form.cleaned_data['note'], paid_by=request.user)
                VisitCommission.objects.filter(pk__in=[c.pk for c in chosen]).update(payout=payout)
                audit(request, 'PAY', payout, f'Commission paid to {emp.name}: UGX {total:,.0f} for {len(chosen)} car(s) via {payout.get_method_display()}')
            messages.success(request, f'Paid UGX {total:,.0f} to {emp.name} for {len(chosen)} car(s).')
            return redirect('commission_receipt', payout.pk)
        if not ids:
            messages.error(request, 'Tick at least one car to pay.')
    return render(request, 'wash/commission_pay.html', {'emp': emp, 'items': items, 'form': form, 'total': sum(i.amount for i in items)})


@login_required
@user_passes_test(manager_required)
def commission_receipt(request, pk):
    payout = get_object_or_404(CommissionPayout.objects.select_related('employee', 'paid_by'), pk=pk)
    items = payout.items.select_related('visit', 'visit__vehicle', 'visit__service').order_by('visit__created_at')
    return render(request, 'wash/commission_receipt.html', {'payout': payout, 'items': items})


# --------------------------------------------------------------------------------------
# Correct or remove a ticket after registration
# --------------------------------------------------------------------------------------
@login_required
def visit_edit(request, pk):
    visit = get_object_or_404(WashVisit.objects.select_related('vehicle', 'service'), pk=pk)
    if not can_edit_visit(request.user, visit):
        return HttpResponseForbidden('A ticket can only be changed before it is paid.')
    form = VisitEditForm(request.POST or None, instance=visit, is_manager=manager_required(request.user))
    if request.method == 'POST' and form.is_valid():
        c = form.cleaned_data
        with transaction.atomic():
            fresh = WashVisit.objects.select_related('vehicle', 'service').get(pk=pk)
            if not can_edit_visit(request.user, fresh):     # paid a moment ago on another screen
                return HttpResponseForbidden('This ticket was just paid and can no longer be changed.')
            changes = []
            vehicle = fresh.vehicle
            new_plate = c['plate_number']
            if new_plate != vehicle.plate_number:
                existing = Vehicle.objects.filter(plate_number=new_plate).first()
                if existing:
                    vehicle = existing
                elif vehicle.visits.count() == 1:           # typo on a plate used only here: correct the plate itself
                    vehicle.plate_number = new_plate
                    vehicle.save(update_fields=['plate_number'])
                else:                                       # plate belongs to a different car: new vehicle record
                    vehicle = Vehicle.objects.create(plate_number=new_plate, customer=vehicle.customer, vehicle_type=vehicle.vehicle_type, make_model=vehicle.make_model, color=vehicle.color)
                changes.append(f'plate {fresh.vehicle.plate_number} → {new_plate}')
            if c['service'].pk != fresh.service_id: changes.append(f'service {fresh.service.name} → {c["service"].name}')
            if c['price'] != fresh.price: changes.append(f'price {fresh.price:,.0f} → {c["price"]:,.0f}')
            if c['discount'] != fresh.discount: changes.append(f'discount {fresh.discount:,.0f} → {c["discount"]:,.0f}')
            if c['notes'] != fresh.notes: changes.append('notes changed')
            money = any(x.startswith(('price', 'discount', 'service')) for x in changes)
            updated = WashVisit.objects.filter(pk=pk, status=fresh.status, payment__isnull=True).update(
                vehicle=vehicle, service=c['service'], price=c['price'], discount=c['discount'],
                adjust_reason=c['adjust_reason'], notes=c['notes'],
                list_price=fresh.list_price if fresh.list_price is not None else fresh.service.price)
            if not updated:
                return HttpResponseForbidden('This ticket changed while you were editing. Please open it again.')
            # Keep the itemized service lines synchronized when an older ticket is edited.
            WashVisitService.objects.filter(visit=fresh).delete()
            WashVisitService.objects.create(visit=fresh, service=c['service'], price=c['price'],
                list_price=fresh.list_price if fresh.list_price is not None else fresh.service.price)
            if changes:
                visit.refresh_from_db()
                reason = f' Reason: {c["adjust_reason"]}' if c['adjust_reason'] else ''
                audit(request, 'DISCOUNT' if money else 'UPDATE', visit, f'{visit.ticket_number} edited: ' + '; '.join(changes) + f'. New total UGX {visit.total:,.0f}.' + reason)
        messages.success(request, 'Ticket updated.' if changes else 'No changes made.')
        return redirect('visit_detail', pk)
    prices = {str(s.pk): int(s.price) for s in form.fields['service'].queryset}
    return render(request, 'wash/visit_edit.html', {'visit': visit, 'form': form, 'prices': prices})


@login_required
def visit_delete(request, pk):
    visit = get_object_or_404(WashVisit.objects.select_related('vehicle', 'service', 'created_by'), pk=pk)
    if request.method != 'POST':
        return HttpResponseForbidden('Deleting must be submitted as a POST action.')
    if not can_delete_visit(request.user, visit):
        return HttpResponseForbidden('You cannot delete this ticket. Paid tickets are never deleted; managers can cancel or delete unpaid ones.')
    reason = request.POST.get('reason', '').strip()
    if not reason:
        messages.error(request, 'Please give a reason for deleting the ticket.')
        return redirect('visit_detail', pk)
    with transaction.atomic():
        comms = commission_summary(visit.commissions.select_related('employee'))
        snapshot = (f'{visit.ticket_number} DELETED. Plate {visit.vehicle.plate_number}; {visit.service.name}; price {visit.price:,.0f}; '
                    f'discount {visit.discount:,.0f}; status {visit.get_status_display()}; registered {visit.created_at:%Y-%m-%d %H:%M} by {visit.created_by}; '
                    f'commissions: {comms}. Reason: {reason}')
        audit(request, 'DELETE', visit, snapshot)
        number = visit.ticket_number
        visit.delete()
    messages.success(request, f'Ticket {number} deleted.')
    return redirect('cashier')


# --------------------------------------------------------------------------------------
# Staff logins (managers). Logins are per server: the yard phone that uses the ONLINE server needs its login created there.
# --------------------------------------------------------------------------------------
STAFF_ROLES = [('Owner', 'Owner'), ('Manager', 'Manager'), ('Cashier', 'Cashier'), ('Yard', 'Yard controller (yard screen only)')]


@login_required
@user_passes_test(manager_required)
def staff_users(request):
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Group
    from django.contrib.auth.password_validation import validate_password
    from django.core.exceptions import ValidationError
    User = get_user_model()
    if request.method == 'POST':
        action = request.POST.get('action', '')
        if action == 'create':
            username = request.POST.get('username', '').strip()
            password = request.POST.get('password', '')
            role = request.POST.get('role', '')
            if not username or role not in dict(STAFF_ROLES):
                messages.error(request, 'Enter a username and choose a role.')
            elif User.objects.filter(username__iexact=username).exists():
                messages.error(request, f'The username "{username}" is already used.')
            else:
                try:
                    validate_password(password)
                except ValidationError as e:
                    messages.error(request, ' '.join(e.messages))
                else:
                    user = User.objects.create_user(username, password=password)
                    user.groups.add(Group.objects.get_or_create(name=role)[0])
                    audit(request, 'CREATE', user, f'Login created: {username} ({role})')
                    messages.success(request, f'Login created for {username} ({role}).')
        elif action in ('toggle', 'reset'):
            user = User.objects.filter(pk=request.POST.get('user_id')).first()
            if user is None or user.is_superuser:
                messages.error(request, 'That login cannot be changed here.')
            elif action == 'toggle':
                if user.pk == request.user.pk:
                    messages.error(request, 'You cannot switch off your own login.')
                else:
                    user.is_active = not user.is_active
                    user.save(update_fields=['is_active'])
                    audit(request, 'UPDATE', user, f'Login {"enabled" if user.is_active else "disabled"}: {user.username}')
                    messages.success(request, f'{user.username} is now {"active" if user.is_active else "switched off"}.')
            else:
                password = request.POST.get('password', '')
                try:
                    validate_password(password, user)
                except ValidationError as e:
                    messages.error(request, ' '.join(e.messages))
                else:
                    user.set_password(password)
                    user.save(update_fields=['password'])
                    audit(request, 'UPDATE', user, f'Password reset for {user.username}')
                    messages.success(request, f'New password set for {user.username}.')
        return redirect('staff_users')
    rows = []
    for u in User.objects.order_by('username').prefetch_related('groups'):
        rows.append({'u': u, 'roles': ', '.join(g.name for g in u.groups.all()) or ('Superuser' if u.is_superuser else 'Cashier (no group)')})
    return render(request, 'wash/staff_users.html', {'rows': rows, 'roles': STAFF_ROLES})
