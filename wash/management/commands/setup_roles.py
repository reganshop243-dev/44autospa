from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand

ROLES = {
    'Owner': 'Everything, including reports, expenses, commissions and settings.',
    'Manager': 'Same as Owner for daily management.',
    'Cashier': 'Check-in, payments, queue, vehicles.',
    'Yard': 'Yard Control screen only: start washing, finished, release. No money, no reports.',
}


class Command(BaseCommand):
    help = 'Create the staff role groups (Owner, Manager, Cashier, Yard).'

    def handle(self, *args, **options):
        for name, desc in ROLES.items():
            _, created = Group.objects.get_or_create(name=name)
            self.stdout.write(f"{'created' if created else 'exists '}  {name}: {desc}")
