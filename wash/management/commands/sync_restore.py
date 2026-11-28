from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = 'Legacy sequence-based restore is retired; use the event sync worker to populate a new node.'

    def handle(self, *args, **options):
        raise CommandError(
            'The old sequence-based restore command is incompatible with event-based sync. '
            'Do not use --force or attempt a database reset. Configure the peer and use run_sync instead.'
        )
