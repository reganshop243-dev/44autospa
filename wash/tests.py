from django.test import override_settings
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import (CommissionPayout, Employee, Payment, Service, VisitCommission,
                     WashVisit, Vehicle)

User = get_user_model()


class CommissionTests(TestCase):
    def setUp(self):
        self.boss = User.objects.create_superuser('boss', password='x')
        self.cashier = User.objects.create_user('cash', password='x')
        self.svc = Service.objects.create(name='Full Wash', price=15000)
        self.a = Employee.objects.create(name='Aisha', default_commission=2000)
        self.b = Employee.objects.create(name='Brian')
        self.client.force_login(self.cashier)

    def checkin(self, plate='UBD 245K', **extra):
        data = {'plate_number': plate, 'service_ids': [self.svc.pk], 'discount': 0}
        data.update(extra)
        return self.client.post(reverse('cashier'), data)

    def finish_and_pay(self, visit):
        self.client.post(reverse('visit_status', args=[visit.pk, 'WASHING']))
        self.client.post(reverse('visit_status', args=[visit.pk, 'COMPLETED']))

    def test_checkin_saves_commission_per_worker(self):
        r = self.checkin(employees=[self.a.pk, self.b.pk], **{f'commission_{self.a.pk}': '3000', f'commission_{self.b.pk}': '1500'})
        self.assertEqual(r.status_code, 302)
        v = WashVisit.objects.get()
        got = {c.employee.name: c.amount for c in v.commissions.all()}
        self.assertEqual(got, {'Aisha': Decimal('3000'), 'Brian': Decimal('1500')})
        self.assertEqual(set(v.employees.all()), {self.a, self.b})

    def test_blank_box_uses_usual_commission(self):
        self.checkin(employees=[self.a.pk], **{f'commission_{self.a.pk}': ''})
        self.assertEqual(VisitCommission.objects.get().amount, Decimal('2000'))

    def test_invalid_commission_rejected(self):
        r = self.checkin(employees=[self.a.pk], **{f'commission_{self.a.pk}': '-5'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(WashVisit.objects.count(), 0)
        r = self.checkin(employees=[self.a.pk], **{f'commission_{self.a.pk}': 'abc'})
        self.assertEqual(WashVisit.objects.count(), 0)

    def test_cashier_page_renders_commission_boxes(self):
        r = self.client.get(reverse('cashier'))
        self.assertContains(r, f'name="commission_{self.a.pk}"')
        r = self.client.get(reverse('visit_create'))
        self.assertContains(r, f'name="commission_{self.a.pk}"')

    def test_cashier_cannot_open_commission_pages(self):
        self.assertEqual(self.client.get(reverse('commissions')).status_code, 302)
        self.assertEqual(self.client.get(reverse('commission_pay', args=[self.a.pk])).status_code, 302)

    def _visit_with_commission(self, plate='UBD 245K', amt='3000'):
        self.checkin(plate, employees=[self.a.pk], **{f'commission_{self.a.pk}': amt})
        v = WashVisit.objects.get(vehicle__plate_number=plate)
        return v

    def test_payout_flow_and_double_pay_protection(self):
        v1 = self._visit_with_commission('UAA 111A', '3000')
        v2 = self._visit_with_commission('UAB 222B', '2000')
        v3 = self._visit_with_commission('UAC 333C', '1000')   # still washing -> not payable
        self.finish_and_pay(v1); self.finish_and_pay(v2)
        self.client.force_login(self.boss)
        page = self.client.get(reverse('commissions'), {'from': '', 'to': ''})
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.context['total_owed'], Decimal('5000'))
        self.assertEqual(page.context['in_progress_count'], 0 + 1 - 0)  # v3 waiting
        items = list(VisitCommission.objects.filter(visit__in=[v1, v2]))
        r = self.client.post(reverse('commission_pay', args=[self.a.pk]), {'item': [i.pk for i in items], 'method': 'CASH'})
        self.assertEqual(r.status_code, 302)
        payout = CommissionPayout.objects.get()
        self.assertEqual(payout.amount, Decimal('5000'))
        self.assertEqual(VisitCommission.objects.filter(payout=payout).count(), 2)
        # second attempt with same lines is refused, no new payout
        self.client.post(reverse('commission_pay', args=[self.a.pk]), {'item': [i.pk for i in items], 'method': 'CASH'})
        self.assertEqual(CommissionPayout.objects.count(), 1)
        # unfinished car can't be force-paid
        c3 = VisitCommission.objects.get(visit=v3)
        self.client.post(reverse('commission_pay', args=[self.a.pk]), {'item': [c3.pk], 'method': 'CASH'})
        self.assertEqual(CommissionPayout.objects.count(), 1)
        self.assertEqual(self.client.get(reverse('commission_receipt', args=[payout.pk])).status_code, 200)

    def test_paid_commission_is_locked(self):
        v = self._visit_with_commission()
        self.finish_and_pay(v)
        self.client.force_login(self.boss)
        c = VisitCommission.objects.get()
        self.client.post(reverse('commission_pay', args=[self.a.pk]), {'item': [c.pk], 'method': 'MTN', 'reference': 'X1'})
        self.client.post(reverse('visit_commissions', args=[v.pk]), {'employees': [self.b.pk], f'commission_{self.b.pk}': '500'})
        c.refresh_from_db()
        self.assertEqual(c.amount, Decimal('3000'))
        self.assertTrue(c.is_paid)
        self.assertEqual({x.employee for x in v.commissions.all()}, {self.a, self.b})

    def test_cashier_can_edit_before_completion_only(self):
        v = self._visit_with_commission()
        r = self.client.post(reverse('visit_commissions', args=[v.pk]), {'employees': [self.b.pk], f'commission_{self.b.pk}': '700'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual([(c.employee, c.amount) for c in v.commissions.all()], [(self.b, Decimal('700'))])
        self.finish_and_pay(v)
        self.assertEqual(self.client.get(reverse('visit_commissions', args=[v.pk])).status_code, 403)

    def test_cancel_blocks_commission(self):
        v = self._visit_with_commission()
        self.finish_and_pay(v)
        self.assertEqual(self.client.post(reverse('visit_cancel', args=[v.pk]), {'reason': 'x'}).status_code, 302)  # cashier -> login redirect
        v.refresh_from_db(); self.assertEqual(v.status, 'COMPLETED')
        self.client.force_login(self.boss)
        self.client.post(reverse('visit_cancel', args=[v.pk]), {'reason': 'Customer left'})
        v.refresh_from_db(); self.assertEqual(v.status, 'CANCELLED')
        page = self.client.get(reverse('commissions'), {'from': '', 'to': ''})
        self.assertEqual(page.context['total_owed'], 0)

    def test_report_math_and_csv(self):
        v = self._visit_with_commission(amt='3000')
        self.finish_and_pay(v)
        self.client.force_login(self.boss)
        Payment.objects.create(visit=v, amount=v.total, method='CASH', received_by=self.boss)
        self.client.post(reverse('commission_pay', args=[self.a.pk]), {'item': [VisitCommission.objects.get().pk], 'method': 'CASH'})
        r = self.client.get(reverse('reports'))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['paid_total'], Decimal('15000'))
        self.assertEqual(r.context['comm_paid_out'], Decimal('3000'))
        self.assertEqual(r.context['net_total'], Decimal('12000'))
        self.assertEqual(r.context['comm_earned'], Decimal('3000'))
        csv = self.client.get(reverse('reports'), {'export': 'csv'})
        self.assertIn('Aisha: 3000', csv.content.decode())
        csv2 = self.client.get(reverse('commissions'), {'from': '', 'to': '', 'status': 'all', 'export': 'csv'})
        self.assertIn('Aisha', csv2.content.decode())

    def test_other_pages_render(self):
        v = self._visit_with_commission()
        self.client.force_login(self.boss)
        for name, args in [('dashboard', []), ('queue', []), ('employees', []), ('visit_detail', [v.pk]), ('visit_commissions', [v.pk]),
                           ('employee_edit', [self.a.pk]), ('completed_released', []), ('cashier', [])]:
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200, name)


from django.contrib.auth.models import Group
from django.test import override_settings
from .models import LoginAttempt


class YardAndSecurityTests(TestCase):
    def setUp(self):
        self.svc = Service.objects.create(name='Full Wash', price=15000)
        self.cash = User.objects.create_user('cash', password='correct-horse-1')
        self.yard_user = User.objects.create_user('yardman', password='correct-horse-2')
        self.yard_user.groups.add(Group.objects.create(name='Yard'))
        self.boss = User.objects.create_superuser('boss', password='correct-horse-3')
        veh = Vehicle.objects.create(plate_number='UAA 111A')
        self.v = WashVisit.objects.create(vehicle=veh, service=self.svc, price=15000, created_by=self.cash)
        # Starting a wash requires at least one assigned washer.
        self.v.employees.add(Employee.objects.create(name='Washer One'))

    def act(self, action):
        return self.client.post(reverse('yard_action', args=[self.v.pk, action]))

    def test_yard_full_flow_and_release_needs_payment(self):
        self.client.force_login(self.yard_user)
        page = self.client.get(reverse('yard'))
        self.assertContains(page, 'UAA 111A'); self.assertContains(page, 'START WASHING')
        self.assertNotContains(page, '15000'); self.assertNotContains(page, 'UGX')
        self.act('start'); self.act('finish')
        self.v.refresh_from_db(); self.assertEqual(self.v.status, 'COMPLETED')
        self.act('release')                      # not paid -> refused
        self.v.refresh_from_db(); self.assertEqual(self.v.status, 'COMPLETED')
        self.assertContains(self.client.get(reverse('yard')), 'customer has not paid')
        Payment.objects.create(visit=self.v, amount=15000, method='CASH', received_by=self.cash)
        WashVisit.objects.filter(pk=self.v.pk).update(status='PAID')
        self.assertContains(self.client.get(reverse('yard')), 'RELEASE VEHICLE')
        self.act('release')
        self.v.refresh_from_db()
        self.assertEqual(self.v.status, 'RELEASED'); self.assertEqual(self.v.released_by, self.yard_user)

    def test_double_press_is_harmless(self):
        self.client.force_login(self.yard_user)
        self.act('start'); r = self.act('start')
        self.assertEqual(r.status_code, 302)
        self.v.refresh_from_db(); self.assertEqual(self.v.status, 'WASHING')

    def test_yard_user_is_locked_out_of_everything_else(self):
        self.client.force_login(self.yard_user)
        for name, args in [('cashier', []), ('dashboard', []), ('reports', []), ('commissions', []), ('vehicles', []),
                           ('queue', []), ('visit_detail', [self.v.pk]), ('expenses', []), ('receipt', [self.v.pk])]:
            r = self.client.get(reverse(name, args=args))
            self.assertRedirects(r, reverse('yard'), fetch_redirect_response=False, msg_prefix=name)
        r = self.client.post(reverse('payment_create', args=[self.v.pk]), {'amount': 15000, 'method': 'CASH'})
        self.assertEqual(r.status_code, 403)
        r = self.client.post(reverse('visit_status', args=[self.v.pk, 'WASHING']))
        self.assertEqual(r.status_code, 403)
        self.assertFalse(Payment.objects.exists())

    def test_cashier_without_group_unchanged(self):
        self.client.force_login(self.cash)
        self.assertEqual(self.client.get(reverse('cashier')).status_code, 200)
        self.assertEqual(self.client.get(reverse('yard')).status_code, 200)

    def test_yard_page_has_own_manifest_and_no_cashier_menu(self):
        self.client.force_login(self.yard_user)
        page = self.client.get(reverse('yard'))
        self.assertContains(page, 'yard.webmanifest'); self.assertNotContains(page, 'Cashier</a>')

    def test_login_lockout_after_five_failures(self):
        for _ in range(5):
            self.client.post(reverse('login'), {'username': 'cash', 'password': 'wrong'})
        self.assertEqual(LoginAttempt.objects.filter(success=False).count(), 5)
        r = self.client.post(reverse('login'), {'username': 'cash', 'password': 'correct-horse-1'})
        self.assertEqual(r.status_code, 429)
        self.assertNotIn('_auth_user_id', self.client.session)
        # another device (different address) is not blocked
        r = self.client.post(reverse('login'), {'username': 'cash', 'password': 'correct-horse-1'}, REMOTE_ADDR='10.0.0.9')
        self.assertEqual(r.status_code, 302)

    def test_success_resets_and_is_logged(self):
        for _ in range(3):
            self.client.post(reverse('login'), {'username': 'cash', 'password': 'wrong'})
        r = self.client.post(reverse('login'), {'username': 'cash', 'password': 'correct-horse-1'})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(LoginAttempt.objects.filter(username='cash', success=True).exists())
        self.assertTrue(AuditLogLogin())

    def test_security_headers(self):
        self.client.force_login(self.boss)
        r = self.client.get(reverse('dashboard'))
        self.assertIn("frame-ancestors 'none'", r['Content-Security-Policy'])
        self.assertEqual(r['Cache-Control'], 'no-store'); self.assertEqual(r['X-Frame-Options'], 'DENY')

    def test_admin_only_from_server_computer(self):
        self.client.force_login(self.boss)
        self.assertEqual(self.client.get('/admin/', REMOTE_ADDR='192.168.1.77').status_code, 404)
        self.assertEqual(self.client.get('/admin/', REMOTE_ADDR='127.0.0.1').status_code, 200)
        with override_settings(SPA_ADMIN_FROM_LAN=True):
            self.assertEqual(self.client.get('/admin/', REMOTE_ADDR='192.168.1.77').status_code, 200)

    def test_debug_off_and_secret_not_default(self):
        from django.conf import settings
        self.assertFalse(settings.DEBUG)
        self.assertNotIn('django-insecure', settings.SECRET_KEY)

    def test_audit_page_shows_attempts(self):
        self.client.post(reverse('login'), {'username': 'nobody', 'password': 'x'})
        self.client.force_login(self.boss)
        self.assertContains(self.client.get(reverse('audit_logs')), 'FAILED')


def AuditLogLogin():
    from .models import AuditLog
    return AuditLog.objects.filter(action='LOGIN').exists()


class TicketEditDeleteTests(TestCase):
    def setUp(self):
        self.boss = User.objects.create_superuser('boss', password='x')
        self.cash = User.objects.create_user('cash', password='x')
        self.other = User.objects.create_user('other', password='x')
        self.s1 = Service.objects.create(name='Basic', price=10000)
        self.s2 = Service.objects.create(name='Full', price=20000)
        self.client.force_login(self.cash)
        self.client.post(reverse('cashier'), {'plate_number': 'UAA 111A', 'service_ids': [self.s1.pk], 'discount': 0})
        self.v = WashVisit.objects.get()

    def edit(self, **kw):
        data = {'plate_number': 'UAA 111A', 'service': self.s1.pk, 'price': 10000, 'discount': 0, 'adjust_reason': '', 'notes': ''}
        data.update(kw)
        return self.client.post(reverse('visit_edit', args=[self.v.pk]), data)

    def test_list_price_recorded_at_checkin(self):
        self.assertEqual(self.v.list_price, 10000)

    def test_change_price_needs_reason_and_updates_total(self):
        r = self.edit(price=7000)
        self.assertEqual(r.status_code, 200)               # reason missing -> form error
        self.v.refresh_from_db(); self.assertEqual(self.v.price, 10000)
        r = self.edit(price=7000, adjust_reason='regular customer')
        self.assertEqual(r.status_code, 302)
        self.v.refresh_from_db()
        self.assertEqual((self.v.price, self.v.total, self.v.reduction), (7000, 7000, 3000))
        from .models import AuditLog
        self.assertIn('10,000 → 7,000', AuditLog.objects.filter(action='DISCOUNT').latest('pk').description)

    def test_payment_must_match_new_total(self):
        self.edit(price=7000, adjust_reason='owner approved')
        self.client.post(reverse('visit_status', args=[self.v.pk, 'WASHING']))
        self.client.post(reverse('visit_status', args=[self.v.pk, 'COMPLETED']))
        self.client.post(reverse('payment_create', args=[self.v.pk]), {'amount': 10000, 'method': 'CASH'})
        self.assertFalse(Payment.objects.exists())
        self.client.post(reverse('payment_create', args=[self.v.pk]), {'amount': 7000, 'method': 'CASH'})
        self.assertEqual(Payment.objects.get().amount, 7000)

    def test_cannot_edit_or_delete_after_payment(self):
        self.client.post(reverse('visit_status', args=[self.v.pk, 'WASHING']))
        self.client.post(reverse('visit_status', args=[self.v.pk, 'COMPLETED']))
        self.client.post(reverse('payment_create', args=[self.v.pk]), {'amount': 10000, 'method': 'CASH'})
        self.assertEqual(self.client.get(reverse('visit_edit', args=[self.v.pk])).status_code, 403)
        self.client.force_login(self.boss)
        self.assertEqual(self.client.post(reverse('visit_delete', args=[self.v.pk]), {'reason': 'x'}).status_code, 403)
        self.assertTrue(WashVisit.objects.filter(pk=self.v.pk).exists())

    def test_discount_over_price_blocked_for_cashier_allowed_for_manager(self):
        self.assertEqual(self.edit(discount=15000, adjust_reason='x').status_code, 200)
        self.client.force_login(self.boss)
        self.assertEqual(self.edit(discount=15000, adjust_reason='x').status_code, 302)

    def test_service_change_and_plate_correction(self):
        r = self.edit(service=self.s2.pk, price=20000, plate_number='uaa 112a')
        self.assertEqual(r.status_code, 302)
        self.v.refresh_from_db()
        self.assertEqual((self.v.service, self.v.vehicle.plate_number, self.v.total), (self.s2, 'UAA 112A', 20000))
        self.assertEqual(Vehicle.objects.count(), 1)      # typo fixed in place, no duplicate vehicle

    def test_edit_page_renders_with_price_box(self):
        self.assertContains(self.client.get(reverse('visit_edit', args=[self.v.pk])), 'name="price"')
        self.assertContains(self.client.get(reverse('visit_detail', args=[self.v.pk])), 'Edit ticket / price')

    def test_cashier_delete_own_waiting_ticket_only(self):
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(reverse('visit_delete', args=[self.v.pk]), {'reason': 'x'}).status_code, 403)
        self.client.force_login(self.cash)
        self.assertEqual(self.client.post(reverse('visit_delete', args=[self.v.pk]), {'reason': ''}).status_code, 302)
        self.assertTrue(WashVisit.objects.exists())        # no reason -> not deleted
        WashVisit.objects.filter(pk=self.v.pk).update(created_at=timezone.now() - timezone.timedelta(minutes=30))
        self.assertEqual(self.client.post(reverse('visit_delete', args=[self.v.pk]), {'reason': 'dup'}).status_code, 403)
        WashVisit.objects.filter(pk=self.v.pk).update(created_at=timezone.now())
        self.assertEqual(self.client.post(reverse('visit_delete', args=[self.v.pk]), {'reason': 'registered twice'}).status_code, 302)
        self.assertFalse(WashVisit.objects.exists())
        from .models import AuditLog
        self.assertIn('registered twice', AuditLog.objects.filter(action='DELETE').get().description)

    def test_manager_can_delete_washing_ticket_and_commissions_go(self):
        e = Employee.objects.create(name='Aisha')
        self.client.post(reverse('visit_commissions', args=[self.v.pk]), {'employees': [e.pk], f'commission_{e.pk}': '2000'})
        self.client.post(reverse('visit_status', args=[self.v.pk, 'WASHING']))
        self.client.force_login(self.cash)
        self.assertEqual(self.client.post(reverse('visit_delete', args=[self.v.pk]), {'reason': 'x'}).status_code, 403)
        self.client.force_login(self.boss)
        self.client.post(reverse('visit_delete', args=[self.v.pk]), {'reason': 'customer drove off'})
        self.assertFalse(WashVisit.objects.exists()); self.assertFalse(VisitCommission.objects.exists())

    def test_report_shows_reductions(self):
        self.edit(price=7000, adjust_reason='regular')
        self.client.force_login(self.boss)
        r = self.client.get(reverse('reports'))
        self.assertEqual(r.context['reductions'], 3000)
        self.assertIn('regular', self.client.get(reverse('reports'), {'export': 'csv'}).content.decode())


class ReportCustomerFilterTests(TestCase):
    def test_filter_by_customer_name_or_phone(self):
        from .models import Customer
        boss = User.objects.create_superuser('boss', password='x')
        s = Service.objects.create(name='Basic', price=10000)
        moses = Customer.objects.create(name='Moses Okello', phone='0772123456')
        jane = Customer.objects.create(name='Jane', phone='0701999888')
        for plate, cust in [('UAA 111A', moses), ('UAB 222B', jane), ('UAC 333C', None)]:
            WashVisit.objects.create(vehicle=Vehicle.objects.create(plate_number=plate, customer=cust), service=s, price=10000, created_by=boss)
        self.client.force_login(boss)
        r = self.client.get(reverse('reports'), {'customer': 'moses'})
        self.assertEqual([v.vehicle.plate_number for v in r.context['visits']], ['UAA 111A'])
        r = self.client.get(reverse('reports'), {'customer': '0701 999'})
        self.assertEqual([v.vehicle.plate_number for v in r.context['visits']], ['UAB 222B'])
        self.assertEqual(len(self.client.get(reverse('reports')).context['visits']), 3)
        self.assertIn('Moses Okello', self.client.get(reverse('reports'), {'export': 'csv'}).content.decode())


class SmsLengthTests(TestCase):
    def _visit(self, plate='UAB 123X', phone='0772123456'):
        from .models import Customer
        cust = Customer.objects.create(name='Cust', phone=phone)
        veh = Vehicle.objects.create(plate_number=plate, customer=cust)
        svc = Service.objects.create(name='Full', price=15000)
        u = User.objects.create_user('smsuser', password='x-correct-horse-9')
        return WashVisit.objects.create(vehicle=veh, service=svc, price=15000, created_by=u)

    @override_settings(ALLOWED_HOSTS=['*'], SPA_SMS_ASYNC=False)
    def test_registration_and_release_sms_fit_one_segment(self):
        from unittest import mock
        from django.test import RequestFactory
        from .sms import send_visit_notification
        v = self._visit(plate='UAB 123X')
        for host in ('shop.local', 'the-very-long-railway-app-name-production.up.railway.app'):
            req = RequestFactory().get('/', HTTP_HOST=host)
            for event in ('registered', 'released'):
                with mock.patch('wash.sms.send_yoola_sms') as sent:
                    send_visit_notification(req, v, event)
                msg = sent.call_args[0][1]
                self.assertLessEqual(len(msg), 160, msg)
                self.assertIn(v.ticket_number, msg)


class PortalPhoneTests(TestCase):
    def test_phone_variants_cover_common_formats(self):
        from .customer_portal import phone_variants
        for typed in ('0772123456', '+256772123456', '256772123456', '772123456', '0772 123 456'):
            v = phone_variants(typed)
            self.assertIn('0772123456', v, typed)
            self.assertIn('256772123456', v, typed)


class PortalThrottleTests(TestCase):
    def test_phone_is_locked_after_repeated_wrong_attempts(self):
        from .customer_portal import phone_locked, PHONE_FAIL_LIMIT
        from .models import LoginAttempt
        self.assertFalse(phone_locked('0772123456'))
        for _ in range(PHONE_FAIL_LIMIT):
            LoginAttempt.objects.create(username='0772123456', ip_address='1.2.3.4', success=False)
        # same number typed another way, from another device, is locked too
        self.assertTrue(phone_locked('+256772123456'))
        self.assertFalse(phone_locked('0701000000'))
