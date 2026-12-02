from decimal import Decimal
from django.conf import settings
from django.db import models
from django.utils import timezone
import uuid
import secrets
from .sync.models import SyncTrackedModel

class Customer(SyncTrackedModel):
    name = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    def __str__(self): return self.name or self.phone or f"Customer #{self.pk}"

class VehicleType(SyncTrackedModel):
    name = models.CharField(max_length=60, unique=True)
    def __str__(self): return self.name

class Vehicle(SyncTrackedModel):
    plate_number = models.CharField(max_length=20, unique=True)
    vehicle_type = models.ForeignKey(VehicleType, on_delete=models.PROTECT, null=True, blank=True)
    customer = models.ForeignKey(Customer, on_delete=models.SET_NULL, null=True, blank=True, related_name='vehicles')
    make_model = models.CharField(max_length=100, blank=True)
    color = models.CharField(max_length=50, blank=True)
    notes = models.TextField(blank=True)
    first_seen = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField(auto_now=True)
    def save(self,*args,**kwargs):
        self.plate_number = ' '.join(self.plate_number.upper().split())
        super().save(*args,**kwargs)
    def __str__(self): return self.plate_number

class Employee(SyncTrackedModel):
    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=30, blank=True)
    role = models.CharField(max_length=80, blank=True, default='Wash Attendant')
    default_commission = models.DecimalField(max_digits=12, decimal_places=0, default=0, help_text='Optional usual commission per car (UGX). Pre-fills the commission box at check-in; the cashier can change it for each car.')
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    def __str__(self): return self.name

class Service(SyncTrackedModel):
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    price = models.DecimalField(max_digits=12, decimal_places=0, default=0)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    def __str__(self): return self.name

class WashVisit(SyncTrackedModel):
    STATUS_CHOICES = [
        ('WAITING','Waiting'), ('WASHING','Washing'), ('COMPLETED','Completed'),
        ('PAID','Paid'), ('RELEASED','Released'), ('CANCELLED','Cancelled')]
    ticket_number = models.CharField(max_length=30, unique=True, blank=True)
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name='visits')
    employees = models.ManyToManyField(Employee, blank=True, related_name='wash_visits')
    service = models.ForeignKey(Service, on_delete=models.PROTECT)
    price = models.DecimalField(max_digits=12, decimal_places=0)
    discount = models.DecimalField(max_digits=12, decimal_places=0, default=0)
    list_price = models.DecimalField(max_digits=12, decimal_places=0, null=True, blank=True, help_text='Service list price when the ticket was made, to measure price reductions.')
    adjust_reason = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default='WAITING')
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='created_visits')
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    released_at = models.DateTimeField(null=True, blank=True)
    released_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='released_wash_visits')
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=255, blank=True)
    cancelled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='cancelled_wash_visits')
    def save(self, *args, **kwargs):
        # New customer-facing tickets are short, numeric and unique.
        if not self.ticket_number:
            for _ in range(100):
                candidate = str(secrets.randbelow(900000) + 100000)
                if not WashVisit.objects.filter(ticket_number=candidate).exists():
                    self.ticket_number = candidate
                    break
            if not self.ticket_number:
                raise RuntimeError('Could not generate a unique six-digit ticket number.')
        super().save(*args, **kwargs)
    @property
    def total(self): return max(Decimal('0'), self.price - self.discount)
    @property
    def service_names(self):
        names = list(self.service_lines.values_list('service__name', flat=True))
        return ', '.join(names) if names else self.service.name
    @property
    def reduction(self):
        """Money given away on this ticket: price set below the list price plus any discount."""
        base = self.list_price if self.list_price is not None else self.price
        return max(Decimal('0'), base - self.price) + self.discount
    @property
    def commission_total(self): return sum((c.amount for c in self.commissions.all()), Decimal('0'))
    def __str__(self): return self.ticket_number


class WashVisitService(SyncTrackedModel):
    """A priced service line belonging to one vehicle ticket."""
    visit = models.ForeignKey(WashVisit, on_delete=models.CASCADE, related_name='service_lines')
    service = models.ForeignKey(Service, on_delete=models.PROTECT)
    price = models.DecimalField(max_digits=12, decimal_places=0)
    list_price = models.DecimalField(max_digits=12, decimal_places=0)

    class Meta:
        ordering = ['id']

    def __str__(self):
        return f'{self.service.name} - UGX {self.price:,.0f}'


class Payment(SyncTrackedModel):
    METHOD_CHOICES=[('CASH','Cash'),('MTN','MTN Mobile Money'),('AIRTEL','Airtel Money'),('CARD','Card'),('OTHER','Other')]
    visit = models.OneToOneField(WashVisit, on_delete=models.PROTECT, related_name='payment')
    amount = models.DecimalField(max_digits=12, decimal_places=0)
    method = models.CharField(max_length=10, choices=METHOD_CHOICES)
    reference = models.CharField(max_length=100, blank=True)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    received_at = models.DateTimeField(auto_now_add=True)
    def __str__(self): return f"{self.visit.ticket_number} - {self.amount}"

class AuditLog(SyncTrackedModel):
    ACTION_CHOICES=[('CREATE','Created'),('UPDATE','Updated'),('PAY','Payment'),('STATUS','Status change'),('CANCEL','Cancelled'),('DISCOUNT','Discount'),('RELEASE','Released'),('LOGIN','Login'),('DELETE','Deleted')]
    user=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True)
    action=models.CharField(max_length=12,choices=ACTION_CHOICES)
    model_name=models.CharField(max_length=80)
    object_id=models.CharField(max_length=50,blank=True)
    description=models.TextField()
    ip_address=models.GenericIPAddressField(null=True,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta: ordering=['-created_at']

class CameraDevice(SyncTrackedModel):
    name=models.CharField(max_length=100)
    location=models.CharField(max_length=120,blank=True)
    ip_address=models.GenericIPAddressField(null=True,blank=True)
    stream_url=models.CharField(max_length=500,blank=True)
    active=models.BooleanField(default=True)
    def __str__(self): return self.name

class VehicleDetection(SyncTrackedModel):
    camera=models.ForeignKey(CameraDevice,on_delete=models.CASCADE)
    plate_number=models.CharField(max_length=20,blank=True)
    confidence=models.DecimalField(max_digits=5,decimal_places=2,null=True,blank=True)
    detected_at=models.DateTimeField(auto_now_add=True)
    matched_visit=models.ForeignKey(WashVisit,on_delete=models.SET_NULL,null=True,blank=True,related_name='detections')
    snapshot=models.ImageField(upload_to='detections/',blank=True,null=True)
    reviewed=models.BooleanField(default=False)
    def save(self,*args,**kwargs):
        self.plate_number=' '.join(self.plate_number.upper().split())
        super().save(*args,**kwargs)

class Expense(SyncTrackedModel):
    category=models.CharField(max_length=100)
    amount=models.DecimalField(max_digits=12,decimal_places=0)
    description=models.TextField(blank=True)
    paid_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    created_at=models.DateTimeField(auto_now_add=True)


class CommissionPayout(SyncTrackedModel):
    """One payment of commission to one worker (may cover many cars)."""
    METHOD_CHOICES=[('CASH','Cash'),('MTN','MTN Mobile Money'),('AIRTEL','Airtel Money'),('OTHER','Other')]
    employee=models.ForeignKey(Employee,on_delete=models.PROTECT,related_name='payouts')
    amount=models.DecimalField(max_digits=12,decimal_places=0)
    method=models.CharField(max_length=10,choices=METHOD_CHOICES,default='CASH')
    reference=models.CharField(max_length=100,blank=True)
    note=models.CharField(max_length=255,blank=True)
    paid_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name='commission_payouts')
    paid_at=models.DateTimeField(auto_now_add=True)
    class Meta: ordering=['-paid_at']
    def __str__(self): return f'{self.employee} - UGX {self.amount:,.0f}'

class VisitCommission(SyncTrackedModel):
    """Commission earned by one worker for one car. payout is empty until the worker is paid."""
    visit=models.ForeignKey(WashVisit,on_delete=models.CASCADE,related_name='commissions')
    employee=models.ForeignKey(Employee,on_delete=models.PROTECT,related_name='commissions')
    amount=models.DecimalField(max_digits=12,decimal_places=0,default=0)
    payout=models.ForeignKey(CommissionPayout,on_delete=models.PROTECT,null=True,blank=True,related_name='items')
    created_at=models.DateTimeField(auto_now_add=True)
    updated_at=models.DateTimeField(auto_now=True)
    class Meta: unique_together=[('visit','employee')]
    @property
    def is_paid(self): return self.payout_id is not None
    def __str__(self): return f'{self.visit.ticket_number} / {self.employee} / {self.amount}'


class LoginAttempt(models.Model):
    """Every sign-in attempt (site and admin). Used for lock-out after repeated failures and for the audit page."""
    username=models.CharField(max_length=150,blank=True,db_index=True)
    ip_address=models.CharField(max_length=45,blank=True,db_index=True)
    success=models.BooleanField(default=False)
    created_at=models.DateTimeField(auto_now_add=True,db_index=True)
    class Meta: ordering=['-created_at']


class SyncPeerState(models.Model):
    peer_url = models.CharField(max_length=500, unique=True)
    last_pulled_at = models.DateTimeField(null=True, blank=True)
    last_pulled_id = models.PositiveBigIntegerField(default=0)
    last_success_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)


class SyncReceipt(models.Model):
    event_id = models.UUIDField(unique=True)
    received_at = models.DateTimeField(auto_now_add=True)


class SyncEvent(models.Model):
    OPERATION_CHOICES = [('UPSERT', 'Upsert'), ('DELETE', 'Delete')]
    event_id = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    model_label = models.CharField(max_length=120, db_index=True)
    object_uuid = models.UUIDField(db_index=True)
    operation = models.CharField(max_length=12, choices=OPERATION_CHOICES)
    payload = models.JSONField(default=dict, blank=True)
    source_node = models.CharField(max_length=64, db_index=True)
    changed_at = models.DateTimeField(default=timezone.now, db_index=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        ordering = ['changed_at', 'id']
        indexes = [models.Index(fields=['acknowledged_at', 'changed_at'], name='wash_syncev_acknowl_076b9f_idx')]


class SyncTombstone(models.Model):
    model_label = models.CharField(max_length=120)
    object_uuid = models.UUIDField()
    changed_at = models.DateTimeField()
    source_node = models.CharField(max_length=64, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=('model_label', 'object_uuid'), name='uniq_sync_tombstone')]


class SyncConflict(models.Model):
    event_id = models.UUIDField(unique=True)
    model_label = models.CharField(max_length=120, blank=True)
    object_uuid = models.UUIDField(null=True, blank=True)
    payload = models.JSONField(default=dict, blank=True)
    error = models.TextField()
    received_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-received_at']


class CustomerPortalClaim(SyncTrackedModel):
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='portal_claims')
    visit = models.OneToOneField(WashVisit, on_delete=models.CASCADE, related_name='portal_claim')
    code_hash = models.CharField(max_length=256)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class CustomerPortalAccount(models.Model):
    customer = models.OneToOneField(Customer, on_delete=models.CASCADE, related_name='portal_account')
    password_hash = models.CharField(max_length=256)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_login = models.DateTimeField(null=True, blank=True)


class CustomerPickupRequest(SyncTrackedModel):
    STATUS_CHOICES = [
        ('NEW', 'New request'), ('CONTACTED', 'Customer contacted'),
        ('COLLECTED', 'Vehicle collected'), ('CANCELLED', 'Cancelled'),
    ]
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name='pickup_requests')
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name='pickup_requests', null=True, blank=True)
    pickup_address = models.TextField()
    contact_phone = models.CharField(max_length=30)
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default='NEW')
    created_at = models.DateTimeField(auto_now_add=True)
    handled_at = models.DateTimeField(null=True, blank=True)
    handled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
