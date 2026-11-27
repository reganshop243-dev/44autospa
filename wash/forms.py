from decimal import Decimal, InvalidOperation
from django import forms
from django.db.models import Q
from .models import Vehicle, VehicleType, Customer, Service, WashVisit, Payment, Employee, CommissionPayout


class CommissionMixin:
    """Reads one commission amount per selected worker from POST fields named commission_<employee id>.
    The worker list and boxes are drawn by wash/_workers_commission.html using employee_rows."""
    def clean(self):
        cleaned = super().clean()
        commissions = {}
        for e in cleaned.get('employees') or []:
            raw = (self.data.get(f'commission_{e.pk}') or '').strip().replace(',', '')
            if raw == '':
                amt = e.default_commission
            else:
                try:
                    amt = Decimal(raw)
                except InvalidOperation:
                    self.add_error('employees', f'Commission for {e.name} must be a number.')
                    continue
            if amt < 0 or amt != amt.to_integral_value():
                self.add_error('employees', f'Commission for {e.name} must be a whole number of UGX, zero or more.')
                continue
            commissions[e] = amt
        cleaned['commissions'] = commissions
        return cleaned

    @property
    def employee_rows(self):
        if self.is_bound:
            selected = set(self.data.getlist('employees'))
        else:
            selected = {str(getattr(i, 'pk', i)) for i in (self.initial.get('employees') or [])}
        rows = []
        for e in self.fields['employees'].queryset:
            raw = self.data.get(f'commission_{e.pk}') if self.is_bound else None
            if raw is None:
                init = (self.initial.get('commissions') or {}).get(e.pk)
                raw = init if init is not None else int(e.default_commission)
            rows.append({'emp': e, 'checked': str(e.pk) in selected, 'value': raw})
        return rows

    @property
    def plain_fields(self):
        return [f for f in self if f.name != 'employees']

class VehicleForm(forms.ModelForm):
    class Meta:
        model=Vehicle
        fields=['plate_number','vehicle_type','customer','make_model','color','notes']

class CustomerForm(forms.ModelForm):
    class Meta:
        model=Customer
        fields=['name','phone','notes']

class VisitForm(CommissionMixin, forms.ModelForm):
    class Meta:
        model=WashVisit
        fields=['vehicle','service','employees','discount','notes']
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields['service'].queryset=Service.objects.filter(active=True)
        self.fields['employees'].queryset=Employee.objects.filter(active=True).order_by('name')
        self.fields['employees'].label='Workers assigned to this vehicle'
        self.fields['employees'].required=False
    def clean_discount(self):
        d=self.cleaned_data.get('discount') or 0
        if d<0: raise forms.ValidationError('Discount cannot be negative.')
        return d

class QuickWashForm(CommissionMixin, forms.Form):
    """Fast entrance/check-in form. Plate is the primary identifier."""
    plate_number = forms.CharField(max_length=20, label='Vehicle plate', widget=forms.TextInput(attrs={
        'placeholder':'UBD 245K', 'autocomplete':'off', 'autofocus':True, 'class':'plate-input'}))
    service_ids = forms.ModelMultipleChoiceField(queryset=Service.objects.none(), required=True, label='Services')
    customer_name = forms.CharField(max_length=120, required=False, label='Customer name (optional)')
    customer_phone = forms.CharField(max_length=30, required=False, label='Phone (optional)')
    vehicle_type = forms.ModelChoiceField(queryset=VehicleType.objects.all(), required=False, empty_label='Vehicle type (optional)')
    make_model = forms.CharField(max_length=100, required=False, label='Make / model')
    color = forms.CharField(max_length=50, required=False)
    discount = forms.DecimalField(max_digits=12, decimal_places=0, min_value=0, required=False, initial=0)
    employees = forms.ModelMultipleChoiceField(queryset=Employee.objects.none(), required=False, label='Workers assigned to this vehicle')
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={'rows':2}))

    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields['service_ids'].queryset=Service.objects.filter(active=True).order_by('name')
        self.fields['employees'].queryset=Employee.objects.filter(active=True).order_by('name')

    def clean_plate_number(self):
        return ' '.join(self.cleaned_data['plate_number'].upper().split())

    @property
    def plain_fields(self):
        return [f for f in self if f.name not in ('employees', 'service_ids')]

class PaymentForm(forms.ModelForm):
    class Meta:
        model=Payment
        fields=['method','amount','reference']


class CommissionPayoutForm(forms.Form):
    method = forms.ChoiceField(choices=CommissionPayout.METHOD_CHOICES, initial='CASH')
    reference = forms.CharField(max_length=100, required=False, label='Reference (mobile money ID, optional)')
    note = forms.CharField(max_length=255, required=False)


class EmployeeForm(forms.ModelForm):
    class Meta:
        model = Employee
        fields = ['name', 'phone', 'role', 'default_commission', 'active']


class VisitEditForm(forms.ModelForm):
    """Correct a ticket that has not been paid yet: plate, service, price, discount, notes."""
    plate_number = forms.CharField(max_length=20, label='Vehicle plate', widget=forms.TextInput(attrs={'class': 'plate-input', 'autocomplete': 'off'}))

    class Meta:
        model = WashVisit
        fields = ['service', 'price', 'discount', 'adjust_reason', 'notes']
        labels = {'price': 'Price charged (UGX)', 'discount': 'Extra discount (UGX)', 'adjust_reason': 'Reason for the price / discount'}
        widgets = {'notes': forms.Textarea(attrs={'rows': 2})}
    field_order = ['plate_number', 'service', 'price', 'discount', 'adjust_reason', 'notes']

    def __init__(self, *args, is_manager=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.is_manager = is_manager
        keep = self.instance.service_id
        self.fields['service'].queryset = Service.objects.filter(Q(active=True) | Q(pk=keep)).order_by('name')
        self.fields['plate_number'].initial = self.instance.vehicle.plate_number
        self.fields['adjust_reason'].required = False
        self.fields['price'].min_value = 0
        self.fields['discount'].required = False

    def clean_plate_number(self):
        p = ' '.join(self.cleaned_data['plate_number'].upper().split())
        if not p: raise forms.ValidationError('Enter the plate number.')
        return p

    def clean(self):
        c = super().clean()
        price = c.get('price'); discount = c.get('discount') or 0; service = c.get('service')
        if price is None or service is None:
            return c
        if price < 0: self.add_error('price', 'Price cannot be negative.')
        if discount < 0: self.add_error('discount', 'Discount cannot be negative.')
        if discount > price and not self.is_manager:
            self.add_error('discount', 'Discount cannot exceed the price. Manager approval is required.')
        c['discount'] = discount
        c['adjust_reason'] = (c.get('adjust_reason') or '').strip()
        if (price != service.price or discount > 0) and not c['adjust_reason']:
            self.add_error('adjust_reason', 'Give a reason when the price differs from the service price or a discount is given (e.g. "regular customer", "owner approved").')
        if price == service.price and discount == 0:
            c['adjust_reason'] = ''
        return c
