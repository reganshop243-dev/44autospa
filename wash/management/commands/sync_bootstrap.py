from django.core.management import call_command
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Queue existing sync-enabled business records for event-based synchronization.'

    def handle(self, *args, **options):
        call_command('sync_backfill')
