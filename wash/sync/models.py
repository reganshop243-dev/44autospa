from django.conf import settings
from django.db import models
from django.utils import timezone
import uuid


class SyncTrackedModel(models.Model):
    """Abstract base matching the event-sync schema already present in migration 0008."""
    sync_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False, db_index=True)
    sync_origin = models.CharField(max_length=64, blank=True, default='')
    sync_updated_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        preserve = kwargs.pop('sync_preserve_timestamp', False)
        if not preserve:
            self.sync_updated_at = timezone.now()
            self.sync_origin = getattr(settings, 'SPA_NODE_NAME', 'LOCAL')
            update_fields = kwargs.get('update_fields')
            if update_fields is not None:
                kwargs['update_fields'] = set(update_fields) | {'sync_updated_at', 'sync_origin'}
        return super().save(*args, **kwargs)
