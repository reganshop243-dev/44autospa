"""Bidirectional, event-based synchronization between the shop SQLite DB and Railway."""
from __future__ import annotations

import contextlib
import datetime as dt
import threading
import uuid
from decimal import Decimal

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction, models
from django.db.models.signals import post_delete, post_save, m2m_changed
from django.dispatch import receiver
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from wash.models import SyncTrackedModel, SyncEvent, SyncReceipt, SyncTombstone

_state = threading.local()

@contextlib.contextmanager
def syncing_disabled():
    old = getattr(_state, 'disabled', False)
    _state.disabled = True
    try:
        yield
    finally:
        _state.disabled = old

def _disabled():
    return getattr(_state, 'disabled', False)

def _json_value(value):
    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()
    if isinstance(value, (Decimal, uuid.UUID)):
        return str(value)
    return value

def serialize_instance(obj):
    fields = {}
    for field in obj._meta.concrete_fields:
        if field.primary_key:
            continue
        if _is_foreign_key(field):
            related = getattr(obj, field.name, None)
            if related is None:
                fields[field.name] = None
            elif isinstance(related, SyncTrackedModel):
                fields[field.name] = {'sync_ref': str(related.sync_id)}
            else:
                fields[field.name] = {'user_ref': related.get_username()}
        else:
            value = field.value_from_object(obj)
            if hasattr(field, 'upload_to'):
                value = value.name if value else ''
            fields[field.name] = _json_value(value)
    m2m = {}
    for field in obj._meta.many_to_many:
        related_model = field.remote_field.model
        if issubclass(related_model, SyncTrackedModel):
            m2m[field.name] = [str(x) for x in getattr(obj, field.name).values_list('sync_id', flat=True)]
    return {'fields': fields, 'many_to_many': m2m}

def _record_event(obj, operation='UPSERT', using='default'):
    if _disabled() or not isinstance(obj, SyncTrackedModel):
        return
    payload = serialize_instance(obj) if operation == 'UPSERT' else {}
    SyncEvent.objects.using(using).create(
        event_id=uuid.uuid4(), model_label=obj._meta.label_lower,
        object_uuid=obj.sync_id, operation=operation, payload=payload,
        source_node=getattr(settings, 'SPA_NODE_NAME', 'LOCAL'),
        changed_at=timezone.now(),
    )

@receiver(post_save, dispatch_uid='44spa_sync_post_save')
def track_save(sender, instance, using, **kwargs):
    if issubclass(sender, SyncTrackedModel) and not _disabled():
        _record_event(instance, using=using)

@receiver(post_delete, dispatch_uid='44spa_sync_post_delete')
def track_delete(sender, instance, using, **kwargs):
    if issubclass(sender, SyncTrackedModel) and not _disabled():
        _record_event(instance, operation='DELETE', using=using)

@receiver(m2m_changed, dispatch_uid='44spa_sync_m2m')
def track_m2m(sender, instance, action, reverse, model, pk_set, using, **kwargs):
    if _disabled():
        return
    if reverse and action == 'pre_clear' and isinstance(instance, SyncTrackedModel):
        _state.pending_reverse_clear = getattr(_state, 'pending_reverse_clear', {})
        _state.pending_reverse_clear[(sender, instance.pk)] = list(instance.wash_visits.using(using).values_list('pk', flat=True)) if hasattr(instance, 'wash_visits') else []
        return
    if action not in ('post_add', 'post_remove', 'post_clear'):
        return
    if reverse and issubclass(model, SyncTrackedModel):
        related_ids = pk_set
        if action == 'post_clear':
            related_ids = getattr(_state, 'pending_reverse_clear', {}).pop((sender, instance.pk), [])
        if related_ids:
            for related in model.objects.using(using).filter(pk__in=related_ids):
                related.save(using=using, update_fields=['sync_updated_at', 'sync_origin'])
    elif isinstance(instance, SyncTrackedModel):
        # M2M changes do not call Model.save(); bump the object's version so a later
        # relationship snapshot wins over the earlier pre-M2M save event.
        instance.save(using=using, update_fields=['sync_updated_at', 'sync_origin'])

def _version_key(timestamp, origin):
    return (timestamp or dt.datetime.min.replace(tzinfo=dt.timezone.utc), origin or '')

def _is_foreign_key(field):
    """True for FK and OneToOne fields (Django models these as different relation flags)."""
    return bool(field.is_relation and (field.many_to_one or field.one_to_one))

def _resolve_fk(field, raw):
    if raw is None:
        return None
    related_model = field.remote_field.model
    if isinstance(raw, dict) and 'sync_ref' in raw:
        return related_model.objects.get(sync_id=raw['sync_ref'])
    if isinstance(raw, dict) and 'user_ref' in raw:
        User = get_user_model()
        username = raw['user_ref']
        user, created = User.objects.get_or_create(username=username, defaults={'is_active': False, 'email': ''})
        if created:
            user.set_unusable_password()
            user.save(update_fields=['password'])
        return user
    raise ValueError(f'Invalid foreign-key reference for {field.name}')

def _python_value(field, value):
    if value is None:
        return None
    if isinstance(field, models.DateTimeField):
        return parse_datetime(value) if isinstance(value, str) else value
    if isinstance(field, models.DateField):
        return parse_date(value) if isinstance(value, str) else value
    return field.to_python(value)


def apply_event(event):
    """Apply one remote event idempotently. Returns 'applied', 'stale' or raises."""
    event_id = uuid.UUID(str(event['event_id']))
    if SyncReceipt.objects.filter(event_id=event_id).exists():
        return 'stale'
    label = event['model_label']
    model = apps.get_model(label)
    if not issubclass(model, SyncTrackedModel):
        raise ValueError(f'Unsupported sync model: {label}')
    object_uuid = uuid.UUID(str(event['object_uuid']))
    changed_at = parse_datetime(event['changed_at']) if isinstance(event['changed_at'], str) else event['changed_at']
    origin = str(event.get('source_node') or '')
    tombstone = SyncTombstone.objects.filter(model_label=label, object_uuid=object_uuid).first()
    if tombstone and _version_key(changed_at, origin) <= _version_key(tombstone.changed_at, tombstone.source_node):
        SyncReceipt.objects.create(event_id=event_id)
        return 'stale'
    with syncing_disabled(), transaction.atomic():
        obj = model.objects.filter(sync_id=object_uuid).first()
        if event['operation'] == 'DELETE':
            if obj and _version_key(changed_at, origin) <= _version_key(obj.sync_updated_at, obj.sync_origin):
                SyncReceipt.objects.create(event_id=event_id)
                return 'stale'
            if obj:
                obj.delete()
            SyncTombstone.objects.update_or_create(
                model_label=label, object_uuid=object_uuid,
                defaults={'changed_at': changed_at, 'source_node': origin},
            )
            SyncReceipt.objects.create(event_id=event_id)
            return 'applied'

        data = event.get('payload') or {}
        raw_fields = data.get('fields') or {}
        kwargs = {}
        for field in model._meta.concrete_fields:
            if field.primary_key or field.name == 'sync_id' or field.name not in raw_fields:
                continue
            raw = raw_fields[field.name]
            if _is_foreign_key(field):
                kwargs[field.name] = _resolve_fk(field, raw)
            else:
                kwargs[field.name] = _python_value(field, raw)
        incoming_version = _version_key(changed_at, origin)
        if obj and incoming_version <= _version_key(obj.sync_updated_at, obj.sync_origin):
            SyncReceipt.objects.create(event_id=event_id)
            return 'stale'
        if obj is None:
            obj = model(sync_id=object_uuid, **kwargs)
        else:
            for key, value in kwargs.items():
                setattr(obj, key, value)
        obj.sync_updated_at = changed_at
        obj.sync_origin = origin
        obj.save(sync_preserve_timestamp=True)
        # Preserve auto_now / auto_now_add fields exactly as they were on the source node.
        for field in model._meta.concrete_fields:
            if field.name in raw_fields and (getattr(field, 'auto_now', False) or getattr(field, 'auto_now_add', False)):
                model.objects.filter(pk=obj.pk).update(**{field.name: _python_value(field, raw_fields[field.name])})
        for name, ids in (data.get('many_to_many') or {}).items():
            rel = getattr(obj, name)
            related_model = rel.model
            rel.set(related_model.objects.filter(sync_id__in=ids))
        SyncTombstone.objects.filter(model_label=label, object_uuid=object_uuid).delete()
        SyncReceipt.objects.create(event_id=event_id)
    return 'applied'

def event_dict(row):
    return {
        'event_id': str(row.event_id), 'model_label': row.model_label,
        'object_uuid': str(row.object_uuid), 'operation': row.operation,
        'payload': row.payload, 'source_node': row.source_node,
        'changed_at': row.changed_at.isoformat(), 'row_id': row.pk,
    }
