from django.conf import settings
from django.db import models
from django.utils import timezone
import uuid


class SyncTrackedQuerySet(models.QuerySet):
    """Bulk writes (queryset.update / bulk_create) skip Model.save() and its signals, so they used to be
    invisible to the sync: e.g. a car moved to Washing or Released with change_status() never reached the
    other server. These overrides record the same sync events a normal save() would."""

    def update(self, **kwargs):
        from . import events
        if events._disabled():
            return super().update(**kwargs)
        kwargs.setdefault('sync_updated_at', timezone.now())
        kwargs.setdefault('sync_origin', getattr(settings, 'SPA_NODE_NAME', 'LOCAL'))
        pks = list(self.values_list('pk', flat=True))
        count = super().update(**kwargs)
        if count and pks:
            for obj in self.model._base_manager.using(self.db).filter(pk__in=pks):
                events._record_event(obj, using=self.db)
        return count

    def bulk_create(self, objs, *args, **kwargs):
        from . import events
        objs = list(objs)
        if not events._disabled():
            now = timezone.now()
            origin = getattr(settings, 'SPA_NODE_NAME', 'LOCAL')
            for obj in objs:
                obj.sync_updated_at = now
                obj.sync_origin = origin
        created = super().bulk_create(objs, *args, **kwargs)
        if not events._disabled():
            for obj in created:
                if obj.pk is None:      # database could not return the new ids: look the rows up by their sync id
                    obj = self.model._base_manager.using(self.db).get(sync_id=obj.sync_id)
                events._record_event(obj, using=self.db)
        return created


SyncTrackedManager = models.Manager.from_queryset(SyncTrackedQuerySet)


class SyncTrackedModel(models.Model):
    """Abstract base matching the event-sync schema already present in migration 0008."""
    sync_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False, db_index=True)
    sync_origin = models.CharField(max_length=64, blank=True, default='')
    sync_updated_at = models.DateTimeField(default=timezone.now, db_index=True)

    objects = SyncTrackedManager()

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
