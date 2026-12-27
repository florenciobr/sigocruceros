"""Arranque del contenedor en un solo paso: espera la base, aplica migraciones y crea la caché y el administrador."""

import os
import time

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError, connection


class Command(BaseCommand):
    help = "Prepara la base de datos antes de levantar el servidor (lo usa entrypoint.sh)."
    requires_system_checks = []

    def handle(self, *args, **opts):
        for _ in range(60):
            try:
                connection.ensure_connection()
                break
            except OperationalError as e:
                self.stdout.write(f"Esperando la base de datos... {e}")
                time.sleep(2)
        else:
            raise CommandError("La base de datos no respondió")
        call_command("migrate", interactive=False, skip_checks=False)
        call_command("createcachetable")
        if os.environ.get("ADMIN_EMAIL") and os.environ.get("ADMIN_PASSWORD"):
            call_command("crear_admin")
