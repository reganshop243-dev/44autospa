from django.core.management.base import BaseCommand
from django.conf import settings

from wash.models import Payment, SyncConflict, SyncEvent
from wash.sync import serialize_instance


class Command(BaseCommand):
    help = (
        'Re-queue legacy Payment events whose OneToOne visit reference was serialized '
        'as a local integer instead of a cross-database sync UUID.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Report what would be queued without writing events.')

    def handle(self, *args, **options):
        conflict_ids = set(
            SyncConflict.objects.filter(model_label='wash.payment')
            .values_list('object_uuid', flat=True)
        )
        payments = Payment.objects.filter(sync_id__in=conflict_ids).select_related('visit', 'received_by')
        queued = 0
        skipped = 0
        missing = len(conflict_ids) - payments.count()

        for payment in payments.iterator():
            payload = serialize_instance(payment)
            visit_ref = (payload.get('fields') or {}).get('visit')
            if not isinstance(visit_ref, dict) or 'sync_ref' not in visit_ref:
                self.stderr.write(self.style.ERROR(
                    f'Payment {payment.sync_id}: visit was not serialized as a sync reference; skipped.'
                ))
                skipped += 1
                continue

            # Make the command safe to run more than once: do not create another
            # corrected event if one is already present, even if it was acknowledged.
            existing = SyncEvent.objects.filter(
                model_label='wash.payment', object_uuid=payment.sync_id, operation='UPSERT'
            ).only('payload')
            already_correct = any(
                isinstance(((event.payload or {}).get('fields') or {}).get('visit'), dict)
                and 'sync_ref' in ((event.payload or {}).get('fields') or {}).get('visit', {})
                for event in existing.iterator()
            )
            if already_correct:
                skipped += 1
                continue

            queued += 1
            if not options['dry_run']:
                SyncEvent.objects.create(
                    model_label='wash.payment',
                    object_uuid=payment.sync_id,
                    operation='UPSERT',
                    payload=payload,
                    source_node=getattr(settings, 'SPA_NODE_NAME', 'LOCAL'),
                    changed_at=payment.sync_updated_at,
                )

        prefix = 'Would queue' if options['dry_run'] else 'Queued'
        self.stdout.write(self.style.SUCCESS(
            f'{prefix} {queued} corrected payment event(s); skipped {skipped}; '
            f'{missing} conflict payment record(s) not found locally.'
        ))
