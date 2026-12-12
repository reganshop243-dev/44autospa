"""Queue filters/actions, yard washer assignment (and its sync), expenses filters, staff logins, mobile layout."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Employee, Expense, Payment, Service, SyncEvent, Vehicle, VisitCommission, WashVisit

User = get_user_model()


def car(user, plate, status='WAITING', days_ago=0, svc=None):
    svc = svc or Service.objects.get_or_create(name='Basic', defaults={'price': 10000})[0]
    v = WashVisit.objects.create(vehicle=Vehicle.objects.get_or_create(plate_number=plate)[0], service=svc, price=10000, created_by=user)
    WashVisit.objects.filter(pk=v.pk).update(status=status, created_at=timezone.now() - timedelta(days=days_ago))
    return WashVisit.objects.get(pk=v.pk)


class QueueTests(TestCase):
    def setUp(self):
        self.boss = User.objects.create_superuser('boss', password='x')
        self.client.force_login(self.boss)

    def test_opens_on_today_and_shows_older_unfinished_note(self):
        car(self.boss, 'TODAY 1'); car(self.boss, 'OLD 1', status='WASHING', days_ago=2)
        r = self.client.get(reverse('queue'))
        plates = [v.vehicle.plate_number for v in r.context['visits']]
        self.assertEqual(plates, ['TODAY 1'])
        self.assertEqual(r.context['older_unfinished'], 1)
        self.assertContains(r, 'still not released')
        r = self.client.get(reverse('queue'), {'from': '', 'to': '', 'status': 'active'})
        self.assertEqual({v.vehicle.plate_number for v in r.context['visits']}, {'TODAY 1', 'OLD 1'})

    def test_status_and_search_filters(self):
        car(self.boss, 'AAA 1', 'WAITING'); car(self.boss, 'BBB 2', 'PAID'); car(self.boss, 'CCC 3', 'RELEASED')
        names = lambda **q: sorted(v.vehicle.plate_number for v in self.client.get(reverse('queue'), q).context['visits'])
        self.assertEqual(names(), ['AAA 1', 'BBB 2'])                         # active = not released
        self.assertEqual(names(status='PAID'), ['BBB 2'])
        self.assertEqual(names(status='all'), ['AAA 1', 'BBB 2', 'CCC 3'])
        self.assertEqual(names(q='ccc'), [])                                   # released car hidden under 'active'
        self.assertEqual(names(q='bbb', status='all'), ['BBB 2'])

    def test_each_stage_has_its_action_button(self):
        w = car(self.boss, 'W 1', 'WAITING'); g = car(self.boss, 'G 2', 'WASHING')
        c = car(self.boss, 'C 3', 'COMPLETED'); p = car(self.boss, 'P 4', 'PAID')
        html = self.client.get(reverse('queue')).content.decode()
        self.assertIn(reverse('visit_status', args=[w.pk, 'WASHING']), html)      # Start washing
        self.assertIn('Finish washing', html); self.assertIn(reverse('visit_status', args=[g.pk, 'COMPLETED']), html)
        self.assertIn('Take payment', html)
        self.assertIn(reverse('visit_status', args=[p.pk, 'RELEASED']), html)     # Release only for paid cars
        self.assertNotIn(reverse('visit_status', args=[c.pk, 'RELEASED']), html)

    def test_release_from_queue_returns_to_the_same_filtered_list(self):
        p = car(self.boss, 'P 4', 'PAID')
        r = self.client.post(reverse('visit_status', args=[p.pk, 'RELEASED']), {'next': '/queue/?status=PAID'})
        self.assertRedirects(r, '/queue/?status=PAID', fetch_redirect_response=False)
        p.refresh_from_db(); self.assertEqual(p.status, 'RELEASED')
        # an outside address is never followed
        p2 = car(self.boss, 'P 5', 'PAID')
        r = self.client.post(reverse('visit_status', args=[p2.pk, 'RELEASED']), {'next': 'https://evil.example/'})
        self.assertEqual(r.status_code, 302); self.assertNotIn('evil', r['Location'])

    def test_phone_layout_does_not_hide_tables(self):
        html = self.client.get(reverse('queue')).content.decode()
        self.assertNotIn('.tablewrap{display:none}', html)                    # the old rule that blanked every list on phones
        self.assertIn('table.stack', html)


class YardTests(TestCase):
    def setUp(self):
        self.boss = User.objects.create_superuser('boss', password='x')
        self.yard = User.objects.create_user('yardman', password='x')
        self.yard.groups.add(Group.objects.get_or_create(name='Yard')[0])
        self.a = Employee.objects.create(name='Aisha', default_commission=2000)
        self.b = Employee.objects.create(name='Brian', default_commission=1500)
        self.v = car(self.boss, 'UAA 111A')
        self.client.force_login(self.yard)

    def assign(self, *emps, pk=None):
        return self.client.post(reverse('yard_assign', args=[pk or self.v.pk]), {'employees': [e.pk for e in emps]})

    def test_yard_page_lists_washers_and_no_money(self):
        html = self.client.get(reverse('yard')).content.decode()
        self.assertIn('No washers assigned', html); self.assertIn('Aisha', html); self.assertIn('Brian', html)
        self.assertNotIn('UGX', html); self.assertNotIn('ommission', html)       # no money on the yard screen
        self.assertNotIn('<nav class="mobile-dock"', html)                                  # no cashier menu for the yard phone

    def test_assigning_washers_uses_their_usual_commission_and_keeps_cashier_amounts(self):
        self.assertEqual(self.assign(self.a, self.b).status_code, 302)
        got = {c.employee.name: c.amount for c in self.v.commissions.all()}
        self.assertEqual(got, {'Aisha': 2000, 'Brian': 1500})
        self.assertEqual(set(self.v.employees.all()), {self.a, self.b})
        VisitCommission.objects.filter(visit=self.v, employee=self.a).update(amount=3500)   # cashier adjusts
        self.assign(self.a)                                                      # yard drops Brian, keeps Aisha
        self.assertEqual({c.employee.name: c.amount for c in self.v.commissions.all()}, {'Aisha': 3500})

    def test_must_pick_someone_and_inactive_washers_are_ignored(self):
        self.assertEqual(self.assign().status_code, 302)
        self.assertFalse(self.v.commissions.exists())
        Employee.objects.filter(pk=self.b.pk).update(active=False)
        self.assign(self.b)
        self.assertFalse(self.v.commissions.exists())

    def test_finished_car_with_washers_cannot_be_reassigned_by_yard(self):
        self.assign(self.a)
        WashVisit.objects.filter(pk=self.v.pk).update(status='COMPLETED')
        self.assign(self.b)
        self.assertEqual({c.employee.name for c in self.v.commissions.all()}, {'Aisha'})
        # but a finished car that never got washers can still be assigned
        v2 = car(self.boss, 'UAB 222B', 'COMPLETED')
        self.assign(self.b, pk=v2.pk)
        self.assertEqual({c.employee.name for c in v2.commissions.all()}, {'Brian'})

    def test_assignment_and_status_changes_create_sync_events_for_the_other_server(self):
        n = SyncEvent.objects.count()
        self.assign(self.a)
        labels = set(SyncEvent.objects.filter(pk__gt=SyncEvent.objects.order_by('pk')[n].pk if False else 0).values_list('model_label', flat=True))
        new = list(SyncEvent.objects.order_by('pk')[n:])
        got = {(e.model_label, e.operation) for e in new}
        self.assertIn(('wash.visitcommission', 'UPSERT'), got)
        self.assertIn(('wash.washvisit', 'UPSERT'), got)                       # the visit's worker list changed
        n = SyncEvent.objects.count()
        self.client.post(reverse('yard_action', args=[self.v.pk, 'start']))
        ev = SyncEvent.objects.order_by('pk')[n:]
        self.assertTrue(any(e.model_label == 'wash.washvisit' and e.payload['fields']['status'] == 'WASHING' for e in ev))

    def test_yard_user_still_cannot_reach_other_pages(self):
        for name in ('queue', 'expenses', 'staff_users', 'reports'):
            self.assertRedirects(self.client.get(reverse(name)), reverse('yard'), fetch_redirect_response=False)

    def test_yard_pickup_flow_end_to_end(self):
        self.assign(self.a)
        self.client.post(reverse('yard_action', args=[self.v.pk, 'start']))
        self.client.post(reverse('yard_action', args=[self.v.pk, 'finish']))
        self.v.refresh_from_db(); self.assertEqual(self.v.status, 'COMPLETED')
        self.client.post(reverse('yard_action', args=[self.v.pk, 'release']))
        self.v.refresh_from_db(); self.assertEqual(self.v.status, 'COMPLETED')    # unpaid: refused


class ExpensesAndLoginsTests(TestCase):
    def setUp(self):
        self.boss = User.objects.create_superuser('boss', password='x')
        self.client.force_login(self.boss)

    def test_expense_ranges_filters_and_add_button(self):
        old = Expense.objects.create(category='Soap', amount=5000, paid_by=self.boss)
        Expense.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=40))
        Expense.objects.create(category='Fuel', amount=9000, paid_by=self.boss)
        r = self.client.get(reverse('expenses'), {'from': timezone.localdate().isoformat(), 'to': timezone.localdate().isoformat()})
        self.assertEqual([e.category for e in r.context['expenses']], ['Fuel'])
        self.assertEqual({c['label'] for c in r.context['ranges']}, {'Today', 'This week', 'This month', 'All time'})
        self.assertTrue(next(c for c in r.context['ranges'] if c['label'] == 'Today')['on'])
        self.assertContains(r, 'class="fab"')
        r = self.client.get(reverse('expenses'), {'category': 'soap'})
        self.assertEqual(float(r.context['total']), 5000)
        r = self.client.post(reverse('expense_create'), {'category': 'Water', 'amount': '12000', 'description': 'jerrycans'})
        self.assertEqual(r.status_code, 302); self.assertTrue(Expense.objects.filter(category='Water', paid_by=self.boss).exists())

    def test_manager_creates_a_yard_login_that_can_only_use_the_yard(self):
        r = self.client.post(reverse('staff_users'), {'action': 'create', 'username': 'kato', 'password': 'Strong-pass-12', 'role': 'Yard'})
        self.assertEqual(r.status_code, 302)
        u = User.objects.get(username='kato'); self.assertEqual(list(u.groups.values_list('name', flat=True)), ['Yard'])
        self.client.logout(); self.assertTrue(self.client.login(username='kato', password='Strong-pass-12'))
        self.assertRedirects(self.client.get(reverse('reports')), reverse('yard'), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse('yard')).status_code, 200)

    def test_login_rules(self):
        self.client.post(reverse('staff_users'), {'action': 'create', 'username': 'weak', 'password': '123', 'role': 'Yard'})
        self.assertFalse(User.objects.filter(username='weak').exists())                    # weak password refused
        self.client.post(reverse('staff_users'), {'action': 'create', 'username': 'kato', 'password': 'Strong-pass-12', 'role': 'Superuser'})
        self.assertFalse(User.objects.filter(username='kato').exists())                    # cannot make superusers here
        self.client.post(reverse('staff_users'), {'action': 'create', 'username': 'kato', 'password': 'Strong-pass-12', 'role': 'Cashier'})
        k = User.objects.get(username='kato')
        self.client.post(reverse('staff_users'), {'action': 'toggle', 'user_id': k.pk}); k.refresh_from_db()
        self.assertFalse(k.is_active)
        self.client.post(reverse('staff_users'), {'action': 'toggle', 'user_id': self.boss.pk}); self.boss.refresh_from_db()
        self.assertTrue(self.boss.is_active)                                               # own/superuser login untouched
        self.client.post(reverse('staff_users'), {'action': 'reset', 'user_id': k.pk, 'password': 'Another-pass-34'})
        k.refresh_from_db(); self.assertTrue(k.check_password('Another-pass-34'))

    def test_cashier_cannot_open_staff_page(self):
        c = User.objects.create_user('cash', password='x'); self.client.force_login(c)
        self.assertEqual(self.client.get(reverse('staff_users')).status_code, 302)

    def test_list_pages_render_with_filter_box(self):
        for name in ('reports', 'expenses', 'commissions', 'completed_released', 'queue', 'dashboard', 'sync_status', 'vehicles', 'employees'):
            r = self.client.get(reverse(name)); self.assertEqual(r.status_code, 200, name)
        self.assertContains(self.client.get(reverse('reports')), 'filterbox')
