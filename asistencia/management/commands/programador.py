"""Tareas automáticas: corre en segundo plano dentro del contenedor web y revisa cada minuto."""

import logging
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

log = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Envía el cierre diario de puntos (9 PM) y los avisos del rondín del comedor."

    def add_arguments(self, parser):
        parser.add_argument("--una-vez", action="store_true")

    def handle(self, *args, **opts):
        from asistencia.services import cierre, rondin

        while True:
            close_old_connections()
            try:
                r = cierre.envio_automatico()
                if r:
                    self.stdout.write(f"Cierre automático: {r}")
            except Exception:  # noqa: BLE001
                log.exception("Falló el envío automático del cierre")
            try:
                from asistencia.services import comedor

                for f, n in comedor.cerrar_sin_minimo():
                    self.stdout.write(f"Comedor {f:%d/%m}: solo {n} comidas, no se juntó el mínimo; pedidos cancelados")
            except Exception:  # noqa: BLE001
                log.exception("Falló la revisión del mínimo del comedor")
            try:
                for r in rondin.envio_automatico():
                    self.stdout.write(f"Rondín: {r}")
            except Exception:  # noqa: BLE001
                log.exception("Falló el aviso del rondín")
            try:
                from asistencia.services import ausencias

                r = ausencias.automatico()
                if r:
                    self.stdout.write(r)
            except Exception:  # noqa: BLE001
                log.exception("Falló el marcado de ausencias del día")
            if opts["una_vez"]:
                return
            time.sleep(60)
