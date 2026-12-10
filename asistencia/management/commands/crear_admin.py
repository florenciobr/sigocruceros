import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Crea el usuario administrador (RH) desde ADMIN_EMAIL / ADMIN_PASSWORD si no existe."

    def handle(self, *args, **opts):
        email = os.environ["ADMIN_EMAIL"].strip().lower()
        User = get_user_model()
        if User.objects.filter(username=email).exists():
            self.stdout.write("Administrador ya existe; no se modifica.")
            return
        User.objects.create_superuser(username=email, email=email, password=os.environ["ADMIN_PASSWORD"],
                                      first_name="Administrador")
        self.stdout.write(self.style.SUCCESS(f"Administrador creado: {email}"))
