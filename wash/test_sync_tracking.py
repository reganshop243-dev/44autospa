"""Bulk writes must create sync events (otherwise yard actions done online never reach the shop)."""
import uuid

from django.contrib.auth import get_user_model
from django.test import TestCase

from .models import (Employee, Service, SyncEvent, Vehicle, VisitCommission, WashVisit, WashVisitService)
from .sync import apply_event, event_dict, syncing_disabled


class BulkWritesAreSyncedTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('u', password='x')
        self.svc = Service.objects.create(name='S', price=1000)
        self.visit = WashVisit.objects.create(vehicle=Vehicle.objects.create(plate_number='P 1'), service=self.svc,
                                              price=1000, created_by=self.user)

    def test_queryset_update_creates_an_event_with_the_new_state(self):
        n = SyncEvent.objects.count()
        WashVisit.objects.filter(pk=self.visit.pk).update(status='WASHING')
        self.assertEqual(SyncEvent.objects.count(), n + 1)
        ev = SyncEvent.objects.latest('pk')
        self.assertEqual((ev.model_label, ev.operation, ev.payload['fields']['status']), ('wash.washvisit', 'UPSERT', 'WASHING'))
        self.visit.refresh_from_db()
        self.assertEqual(self.visit.sync_updated_at, WashVisit.objects.get(pk=self.visit.pk).sync_updated_at)

    def test_update_changes_are_newer_than_earlier_events_so_the_peer_accepts_them(self):
        old = event_dict(SyncEvent.objects.filter(object_uuid=self.visit.sync_id).latest('pk'))
        WashVisit.objects.filter(pk=self.visit.pk).update(status='COMPLETED')
        new = event_dict(SyncEvent.objects.filter(object_uuid=self.visit.sync_id).latest('pk'))
        self.assertGreater(new['changed_at'], old['changed_at'])

    def test_bulk_create_creates_events(self):
        n = SyncEvent.objects.count()
        WashVisitService.objects.bulk_create([WashVisitService(visit=self.visit, service=self.svc, price=1000, list_price=1000)])
        self.assertEqual(SyncEvent.objects.count(), n + 1)
        self.assertEqual(SyncEvent.objects.latest('pk').model_label, 'wash.washvisitservice')

    def test_updates_applied_from_the_peer_are_not_logged_again(self):
        WashVisit.objects.filter(pk=self.visit.pk).update(status='WASHING')
        ev = event_dict(SyncEvent.objects.latest('pk'))
        ev['event_id'] = str(uuid.uuid4())
        ev['status_probe'] = True
        n = SyncEvent.objects.count()
        with syncing_disabled():
            WashVisit.objects.filter(pk=self.visit.pk).update(status='WAITING')
        self.assertEqual(SyncEvent.objects.count(), n)          # nothing logged while syncing is switched off
        self.assertEqual(apply_event(ev), 'applied')
        self.assertEqual(SyncEvent.objects.count(), n)          # applying the peer's event does not echo it back
        self.visit.refresh_from_db(); self.assertEqual(self.visit.status, 'WASHING')

    def test_commission_payout_link_is_synced(self):
        e = Employee.objects.create(name='A')
        c = VisitCommission.objects.create(visit=self.visit, employee=e, amount=500)
        n = SyncEvent.objects.count()
        VisitCommission.objects.filter(pk=c.pk).update(amount=700)
        self.assertEqual(SyncEvent.objects.count(), n + 1)
        self.assertEqual(SyncEvent.objects.latest('pk').payload['fields']['amount'], '700')
