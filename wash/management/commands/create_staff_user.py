import getpass

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = 'Create a staff login with a role:  python manage.py create_staff_user kato --role yard'

    def add_arguments(self, parser):
        parser.add_argument('username')
        parser.add_argument('--role', required=True, choices=['owner', 'manager', 'cashier', 'yard'])

    def handle(self, *args, **o):
        User = get_user_model()
        if User.objects.filter(username=o['username']).exists():
            raise CommandError('That username already exists.')
        pw = getpass.getpass('Password: ')
        if pw != getpass.getpass('Password (again): '):
            raise CommandError('Passwords do not match.')
        try:
            validate_password(pw)
        except ValidationError as e:
            raise CommandError(' '.join(e.messages))
        user = User.objects.create_user(o['username'], password=pw)
        group, _ = Group.objects.get_or_create(name=o['role'].capitalize())
        user.groups.add(group)
        self.stdout.write(self.style.SUCCESS(f"User {user.username} created with role {group.name}."))
