from django.urls import path
from . import views

from .pwa_views import service_worker
from .sync_api import exchange

urlpatterns = [
    path('sw.js', service_worker, name='service_worker'),
    path('sync/exchange/', exchange, name='sync_exchange'),
    path('', views.dashboard, name='dashboard'),
    path('cashier/', views.cashier, name='cashier'),
    path('vehicles/', views.vehicles, name='vehicles'),
    path('vehicles/new/', views.vehicle_create, name='vehicle_create'),
    path('customers/new/', views.customer_create, name='customer_create'),
    path('vehicles/<int:pk>/', views.vehicle_detail, name='vehicle_detail'),
    path('visits/new/', views.visit_create, name='visit_create'),
    path('visits/<int:pk>/', views.visit_detail, name='visit_detail'),
    path('visits/<int:pk>/edit/', views.visit_edit, name='visit_edit'),
    path('visits/<int:pk>/delete/', views.visit_delete, name='visit_delete'),
    path('visits/<int:pk>/status/<str:status>/', views.visit_status, name='visit_status'),
    path('visits/<int:pk>/payment/', views.payment_create, name='payment_create'),
    path('visits/<int:pk>/receipt/', views.receipt, name='receipt'),
    path('visits/<int:pk>/release-receipt/', views.release_receipt, name='release_receipt'),
    path('yard/', views.yard, name='yard'),
    path('yard/<int:pk>/<str:action>/', views.yard_action, name='yard_action'),
    path('queue/', views.queue, name='queue'),
    path('services/', views.services, name='services'),
    path('services/new/', views.service_create, name='service_create'),
    path('services/<int:pk>/edit/', views.service_edit, name='service_edit'),
    path('expenses/', views.expenses, name='expenses'),
    path('expenses/new/', views.expense_create, name='expense_create'),
    path('reports/', views.reports, name='reports'),
    path('completed-released/', views.completed_released, name='completed_released'),
    path('employees/', views.employee_list, name='employees'),
    path('employees/<int:pk>/edit/', views.employee_edit, name='employee_edit'),
    path('visits/<int:pk>/commissions/', views.visit_commissions, name='visit_commissions'),
    path('visits/<int:pk>/cancel/', views.visit_cancel, name='visit_cancel'),
    path('commissions/', views.commissions, name='commissions'),
    path('commissions/pay/<int:employee_id>/', views.commission_pay, name='commission_pay'),
    path('commissions/receipt/<int:pk>/', views.commission_receipt, name='commission_receipt'),
    path('audit/', views.audit_logs, name='audit_logs'),
]
