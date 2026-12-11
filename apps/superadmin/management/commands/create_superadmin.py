from django.core.management.base import BaseCommand
from apps.authentication.models import AdminUser
from apps.authentication.hashers import LaravelBcryptPasswordHasher


class Command(BaseCommand):
    help = 'Create or update a Super Admin account'

    def add_arguments(self, parser):
        parser.add_argument('--email', required=True, help='Super Admin email')
        parser.add_argument('--password', required=True, help='Super Admin password')
        parser.add_argument('--name', default='Super Admin', help='Super Admin display name')

    def handle(self, *args, **options):
        hasher = LaravelBcryptPasswordHasher()
        email = options['email'].strip()
        password = options['password'].strip()
        name = options['name'].strip()

        user, created = AdminUser.objects.update_or_create(
            email=email,
            defaults={
                'name': name,
                'password': hasher.encode(password),
                'is_admin': 1,
                'is_super_admin': True,
                'company_id': None,
                'status': 'active',
            },
        )
        action = 'Created' if created else 'Updated'
        self.stdout.write(self.style.SUCCESS(f'{action} Super Admin: {user.email}'))
