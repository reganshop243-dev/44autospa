from django.core.management import call_command
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Run one event-based synchronization cycle with the configured peer.'

    def handle(self, *args, **options):
        call_command('run_sync', once=True)
