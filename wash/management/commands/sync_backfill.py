from django.core.management.base import BaseCommand
from django.db import transaction
from wash.models import SyncTrackedModel, SyncEvent
from wash.sync import serialize_instance
from django.apps import apps
from django.conf import settings
from django.utils import timezone
import uuid

class Command(BaseCommand):
    help = 'Queue existing business records for their first synchronization to the other database.'

    def handle(self, *args, **options):
        total = 0
        models = [m for m in apps.get_app_config('wash').get_models() if issubclass(m, SyncTrackedModel)]
        for model in models:
            for obj in model.objects.all().iterator():
                exists = SyncEvent.objects.filter(model_label=model._meta.label_lower, object_uuid=obj.sync_id).exists()
                if not exists:
                    SyncEvent.objects.create(
                        event_id=uuid.uuid4(), model_label=model._meta.label_lower,
                        object_uuid=obj.sync_id, operation='UPSERT',
                        payload=serialize_instance(obj),
                        source_node=getattr(settings, 'SPA_SYNC_NODE_ID', 'local'),
                        changed_at=obj.sync_updated_at or timezone.now(),
                    )
                    total += 1
        self.stdout.write(self.style.SUCCESS(f'Queued {total} existing records for synchronization.'))
