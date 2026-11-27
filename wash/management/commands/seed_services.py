from django.core.management.base import BaseCommand
from wash.models import Service, VehicleType

SERVICES = [
('Basic Exterior Wash',10000),('Full Wash',15000),('Premium Wash',25000),('SUV / 4x4 Full Wash',20000),('Pickup / Van Wash',20000),
('Underwash / Underbody Wash',10000),('Underbody Degreasing',20000),('Chassis Wash',15000),
('Interior Cleaning',20000),('Interior Deep Cleaning',45000),('Vacuum Cleaning',10000),('Carpet & Mat Cleaning',15000),('Leather Seat Treatment',30000),
('Basic Detailing',50000),('Full Detailing',100000),('Premium Detailing',150000),('Wax & Polish',50000),('Paint Correction',150000),('Ceramic Coating',300000),('Headlight Restoration',40000),
('Engine Bay Cleaning',25000),('Engine Degreasing',30000),('Tyre Shine',10000),('Tyre & Wheel Care',20000),('Wheel / Rim Deep Cleaning',25000),
('Oil Change Labour',20000),('Oil & Filter Change',30000),('Air Filter Service',10000),('AC Cleaning',30000),('Full Spa Package',120000),
]
TYPES=['Saloon','SUV','Pickup','Van','Truck','Motorcycle','Bus','4x4']
class Command(BaseCommand):
    help='Create 44 Auto Spa starter services and vehicle types; existing prices are not overwritten.'
    def handle(self,*args,**options):
        for name,price in SERVICES: Service.objects.get_or_create(name=name,defaults={'price':price,'active':True})
        for name in TYPES: VehicleType.objects.get_or_create(name=name)
        self.stdout.write(self.style.SUCCESS(f'{len(SERVICES)} services and {len(TYPES)} vehicle types are ready. Review prices before trading.'))
