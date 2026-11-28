from pathlib import Path
from datetime import datetime
from django.core.management.base import BaseCommand
from django.conf import settings
from django.db import connection
import shutil

class Command(BaseCommand):
    help = 'Create a timestamped local database backup.'
    def add_arguments(self, parser):
        parser.add_argument('--destination', default=str(settings.BASE_DIR / 'backups'))
    def handle(self, *args, **opts):
        dest=Path(opts['destination']).expanduser(); dest.mkdir(parents=True,exist_ok=True)
        stamp=datetime.now().strftime('%Y%m%d_%H%M%S')
        if connection.vendor == 'sqlite':
            source=Path(settings.DATABASES['default']['NAME'])
            if not source.exists(): self.stderr.write(self.style.ERROR('Database file not found yet. Run migrate first.')); return
            target=dest/f'44_auto_spa_{stamp}.sqlite3'
            import sqlite3        # SQLite's own backup API gives a complete, consistent copy even while the system is running
            src=sqlite3.connect(str(source)); dst=sqlite3.connect(str(target)); src.backup(dst); dst.close(); src.close()
        else:
            self.stderr.write(self.style.ERROR('This backup command currently supports SQLite only.')); return
        self.stdout.write(self.style.SUCCESS(f'Backup created: {target}'))
