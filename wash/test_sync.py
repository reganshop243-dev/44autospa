import uuid

from django.contrib.auth import get_user_model
from django.test import TestCase

from .models import Payment, Service, Vehicle, WashVisit
from .sync import apply_event, serialize_instance, syncing_disabled


class OneToOneSyncTests(TestCase):
    def test_payment_visit_is_serialized_and_restored_as_sync_reference(self):
        user = get_user_model().objects.create_user(username='sync-cashier')
        service = Service.objects.create(name='Sync Test Wash', price=10000)
        vehicle = Vehicle.objects.create(plate_number='SYNC 001')
        visit = WashVisit.objects.create(
            vehicle=vehicle, service=service, price=10000, created_by=user,
        )
        payment = Payment.objects.create(
            visit=visit, amount=10000, method='CASH', received_by=user,
        )

        payload = serialize_instance(payment)
        self.assertEqual(payload['fields']['visit'], {'sync_ref': str(visit.sync_id)})

        event = {
            'event_id': str(uuid.uuid4()),
            'model_label': 'wash.payment',
            'object_uuid': str(payment.sync_id),
            'operation': 'UPSERT',
            'payload': payload,
            'source_node': 'test-shop',
            'changed_at': payment.sync_updated_at.isoformat(),
        }

        with syncing_disabled():
            payment.delete()

        self.assertEqual(apply_event(event), 'applied')
        restored = Payment.objects.get(sync_id=event['object_uuid'])
        self.assertEqual(restored.visit.sync_id, visit.sync_id)
        self.assertEqual(restored.amount, payment.amount)
