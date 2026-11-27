from django.contrib import admin
from .models import Customer, VehicleType, Vehicle, Service, WashVisit, Payment, AuditLog, CameraDevice, VehicleDetection, Expense

@admin.register(Service)
class ServiceAdmin(admin.ModelAdmin):
    list_display = ('name','price','active','created_at')
    list_editable = ('price','active')
    search_fields = ('name',)

@admin.register(Vehicle)
class VehicleAdmin(admin.ModelAdmin):
    list_display = ('plate_number','vehicle_type','customer','make_model','last_seen')
    search_fields = ('plate_number','customer__name','customer__phone')
    list_filter = ('vehicle_type',)

@admin.register(WashVisit)
class WashVisitAdmin(admin.ModelAdmin):
    list_display = ('ticket_number','vehicle','service','price','discount','status','created_by','created_at')
    search_fields = ('ticket_number','vehicle__plate_number')
    list_filter = ('status','service','created_at')
    readonly_fields = ('ticket_number','price','created_by','created_at','started_at','completed_at','paid_at','released_at','cancelled_at')

@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ('visit','amount','method','received_by','received_at')
    search_fields = ('visit__ticket_number','visit__vehicle__plate_number','reference')
    list_filter = ('method','received_at')
    readonly_fields = ('visit','amount','method','reference','received_by','received_at')

@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ('created_at','user','action','model_name','object_id','description')
    list_filter = ('action','model_name','created_at')
    search_fields = ('description','object_id','user__username')
    readonly_fields = [f.name for f in AuditLog._meta.fields]

admin.site.register(Customer)
admin.site.register(VehicleType)
admin.site.register(CameraDevice)
admin.site.register(VehicleDetection)
admin.site.register(Expense)

from .models import Employee
admin.site.register(Employee)

from .models import CommissionPayout, VisitCommission

@admin.register(VisitCommission)
class VisitCommissionAdmin(admin.ModelAdmin):
    list_display = ('visit', 'employee', 'amount', 'payout', 'updated_at')
    list_filter = ('employee', 'payout')
    search_fields = ('visit__ticket_number', 'visit__vehicle__plate_number', 'employee__name')
    readonly_fields = ('payout',)

@admin.register(CommissionPayout)
class CommissionPayoutAdmin(admin.ModelAdmin):
    list_display = ('employee', 'amount', 'method', 'paid_by', 'paid_at')
    list_filter = ('employee', 'method', 'paid_at')
    readonly_fields = ('employee', 'amount', 'method', 'reference', 'note', 'paid_by', 'paid_at')
    def has_delete_permission(self, request, obj=None): return False

from .models import SyncEvent, SyncPeerState, SyncConflict

@admin.register(SyncPeerState)
class SyncPeerStateAdmin(admin.ModelAdmin):
    list_display = ('peer_url', 'last_success_at', 'last_pulled_at', 'last_pulled_id')
    readonly_fields = ('peer_url', 'last_pulled_at', 'last_pulled_id', 'last_success_at', 'last_error')

@admin.register(SyncConflict)
class SyncConflictAdmin(admin.ModelAdmin):
    list_display = ('received_at', 'model_label', 'object_uuid', 'resolved_at')
    list_filter = ('model_label', 'resolved_at')
    search_fields = ('error', 'model_label', 'object_uuid')
    readonly_fields = ('event_id', 'model_label', 'object_uuid', 'payload', 'error', 'received_at', 'resolved_at')

@admin.register(SyncEvent)
class SyncEventAdmin(admin.ModelAdmin):
    list_display = ('changed_at', 'model_label', 'operation', 'source_node', 'acknowledged_at')
    list_filter = ('model_label', 'operation', 'source_node', 'acknowledged_at')
    readonly_fields = [f.name for f in SyncEvent._meta.fields]
