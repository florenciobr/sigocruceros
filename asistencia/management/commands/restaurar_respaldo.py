"""Restaura un respaldo completo (.sql o .sql.gz de pg_dump). Reemplaza TODA la base de esta instancia."""

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Restaura un respaldo completo de la base (pg_dump en texto, .sql o .sql.gz). Reemplaza todos los datos."

    def add_arguments(self, parser):
        parser.add_argument("archivo")
        parser.add_argument("--estado", help="Archivo JSON donde se va reportando el avance (para la pantalla).")
        parser.add_argument("--si", action="store_true", help="No pedir confirmación.")

    def handle(self, archivo, estado=None, si=False, **_):
        from asistencia.services import restaurar as r

        ruta = Path(archivo)
        if not ruta.exists() or not r.es_respaldo_valido(ruta):
            raise CommandError("El archivo no es un respaldo de PostgreSQL en formato texto (.sql o .sql.gz).")
        if not si and input("Se reemplazarán TODOS los datos de esta instancia. Escribe RESTAURAR: ") != "RESTAURAR":
            raise CommandError("Cancelado.")
        est = r.restaurar(ruta, Path(estado) if estado else None)
        if est.fase == "error":
            raise CommandError(est.mensaje)
        self.stdout.write(self.style.SUCCESS(est.mensaje))
        for k, v in est.resumen.items():
            self.stdout.write(f"  {k}: {v}")
        for a in est.avisos:
            self.stdout.write(self.style.WARNING(a))
