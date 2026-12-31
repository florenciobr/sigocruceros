"""Tareas automáticas: se revisan cada minuto en un hilo del propio servidor web (ver gunicorn.conf.py).

Todas se pueden repetir sin daño: cada una anota en la base que ya se hizo ese día.
"""

import logging
import threading
import time

from django.db import connection
from django.utils import timezone

log = logging.getLogger(__name__)
CADA_SEGUNDOS = 60


def limpiar_sesiones() -> str | None:
    """Una vez al día borra las sesiones ya vencidas (Django no lo hace solo y la tabla crece sin fin)."""
    from django.contrib.sessions.models import Session

    from .rondin import _reservar

    if not _reservar("sesiones", timezone.localdate()):
        return None
    n = Session.objects.filter(expire_date__lt=timezone.now()).delete()[0]
    return f"Sesiones vencidas borradas: {n}" if n else None


def _tareas():
    from . import ausencias, cierre, comedor, planning_auto, rondin

    return (("cierre", cierre.envio_automatico), ("comedor", comedor.cerrar_sin_minimo),
            ("rondin", rondin.envio_automatico), ("ausencias", ausencias.automatico),
            ("repaso de ausencias", ausencias.repaso),
            ("planning", planning_auto.automatico), ("sesiones", limpiar_sesiones))


def revisar() -> list[str]:
    """Una vuelta. Si una tarea falla, las demás siguen."""
    hechas = []
    for nombre, tarea in _tareas():
        try:
            r = tarea()
            if r:
                hechas.append(f"{nombre}: {r}")
        except Exception:  # noqa: BLE001
            log.exception("Falló la tarea automática «%s»", nombre)
    return hechas


def _ciclo():
    while True:
        try:
            for linea in revisar():
                print(linea, flush=True)
        except Exception:  # noqa: BLE001 — el hilo nunca debe morir
            log.exception("Falló la vuelta de tareas automáticas")
        finally:
            try:
                connection.close()  # no se deja una conexión abierta entre vueltas
            except Exception:  # noqa: BLE001
                log.exception("No se pudo cerrar la conexión de las tareas automáticas")
        time.sleep(CADA_SEGUNDOS)


def iniciar():
    threading.Thread(target=_ciclo, name="tareas-automaticas", daemon=True).start()
