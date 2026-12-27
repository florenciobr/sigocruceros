"""Corre a mano una vuelta de las tareas automáticas. En producción las revisa el servidor web cada minuto."""

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Revisa ahora mismo el cierre diario, el comedor, el rondín, las ausencias y las sesiones vencidas."

    def add_arguments(self, parser):
        parser.add_argument("--una-vez", action="store_true", help="(se conserva por compatibilidad)")

    def handle(self, *args, **opts):
        from asistencia.services.tareas import revisar

        for linea in revisar():
            self.stdout.write(linea)
