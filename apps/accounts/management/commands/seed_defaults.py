import os

from django.core.management.base import BaseCommand

from apps.accounts.services import ensure_default_admin, seed_defaults


class Command(BaseCommand):
    help = "Seed default roles, permissions, and system settings."

    def add_arguments(self, parser):
        parser.add_argument(
            "--with-admin",
            action="store_true",
            help="Create initial admin user (default username/password from env or admin/admin).",
        )

    def handle(self, *args, **options):
        seed_defaults()
        create_admin = options["with_admin"] or os.environ.get("CREATE_DEFAULT_ADMIN", "").lower() in {"1", "true", "yes"}
        if create_admin:
            username = os.environ.get("INITIAL_ADMIN_USERNAME", "admin")
            password = os.environ.get("INITIAL_ADMIN_PASSWORD", "admin")
            ensure_default_admin(username=username, password=password)
            self.stdout.write(self.style.SUCCESS(f"Seeded defaults and ensured admin user '{username}'."))
        else:
            self.stdout.write(self.style.SUCCESS("Default roles, permissions, and settings seeded."))
