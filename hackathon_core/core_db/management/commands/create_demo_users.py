"""Create the local demo users and their role groups idempotently."""

import secrets
import string

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Create demo_viewer, demo_operator, and demo_approver with role groups."

    def handle(self, *args, **options):
        User = get_user_model()
        passwords = {
            "demo_viewer": self._password("PRAXIS_VIEWER_PASSWORD"),
            "demo_operator": self._password("PRAXIS_OPERATOR_PASSWORD"),
            "demo_approver": self._password("PRAXIS_APPROVER_PASSWORD"),
        }
        for username, password in passwords.items():
            role = username.removeprefix("demo_")
            group, _ = Group.objects.get_or_create(name=role)
            user, created = User.objects.get_or_create(username=username, defaults={"is_active": True})
            user.is_active = True
            user.set_password(password)
            user.save(update_fields=["password", "is_active"])
            user.groups.add(group)
            self.stdout.write(f"{'Created' if created else 'Updated'} {username} ({role})")
            if not self._from_env(username):
                self.stdout.write(f"Generated password for {username}: {password}")

    @staticmethod
    def _from_env(username: str) -> bool:
        import os
        return bool(os.getenv(f"PRAXIS_{username.removeprefix('demo_').upper()}_PASSWORD", "").strip())

    def _password(self, env_name: str) -> str:
        import os
        value = os.getenv(env_name, "").strip()
        if value:
            return value
        alphabet = string.ascii_letters + string.digits + "!@#$%^&*"
        return "".join(secrets.choice(alphabet) for _ in range(20))
