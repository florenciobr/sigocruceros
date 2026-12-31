"""Ausencias del fin del día: quien debía trabajar y no checó entrada queda como AUS en el planning.

- Solo cuenta a quien checa asistencia y aparece en el planning (no a Florencio, que solo registra entrada y salida).
- No toca días de descanso, vacaciones, días libres, festivos ni a quien el administrador ya le puso asistencia.
- Si después aparece la checada (por ejemplo al importar el Dahua o una checada capturada a mano), el AUS se quita
  solo y el planning regresa a como estaba. Si el administrador cambió la celda a mano, ya no se toca.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

from django.db import transaction
from django.utils import timezone

from ..models import Configuracion, Empleado, PlanDia
from .jornada import jornadas


def _ausente(j) -> bool:
    return (j.laborable and not j.dia_libre and not j.de_vacaciones and not j.entrada
            and not j.asistencia_por_admin)


def marcar(fecha: date) -> list[Empleado]:
    emps = list(Empleado.objects.filter(activo=True, checa_asistencia=True, solo_entrada_salida=False))
    marcados = []
    with transaction.atomic():
        planes = {p.empleado_id: p for p in PlanDia.objects.select_for_update().filter(fecha=fecha)}
        for j in jornadas(emps, fecha, fecha):
            if not _ausente(j):
                continue
            p = planes.get(j.empleado.id)
            if p and p.codigo == "AUS":
                continue
            if p:
                p.codigo_previo, p.codigo, p.aus_automatico, p.creado_por_aus = p.codigo, "AUS", True, False
                p.save(update_fields=["codigo_previo", "codigo", "aus_automatico", "creado_por_aus", "actualizado"])
            else:
                PlanDia.objects.create(empleado=j.empleado, fecha=fecha, codigo="AUS", valor="AUS", origen="AUTO",
                                       aus_automatico=True, creado_por_aus=True)
            marcados.append(j.empleado)
    return marcados


def revisar(desde, hasta) -> int:
    """Quita los AUS automáticos de quien ya tiene checada o asistencia puesta por el administrador, y los que
    cayeron en un descanso obligatorio sin turno planeado."""
    if isinstance(desde, datetime):
        desde = timezone.localtime(desde).date()
    if isinstance(hasta, datetime):
        hasta = timezone.localtime(hasta).date()
    auts = list(PlanDia.objects.filter(aus_automatico=True, codigo="AUS", fecha__range=(desde, hasta))
                .select_related("empleado"))
    quitados = 0
    for p in auts:
        j = jornadas([p.empleado], p.fecha, p.fecha)[0]
        if j.entrada or j.asistencia_por_admin or j.festivo_ley:
            if p.creado_por_aus:
                p.delete()
            else:
                p.codigo, p.aus_automatico, p.codigo_previo = p.codigo_previo, False, ""
                p.save(update_fields=["codigo", "aus_automatico", "codigo_previo", "actualizado"])
            quitados += 1
    return quitados


def revisar_sin_fallar(desde, hasta) -> int:
    """Como `revisar`, para usarse justo después de una checada: si algo falla, la checada no se afecta."""
    try:
        with transaction.atomic():
            return revisar(desde, hasta)
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).exception("No se pudo revisar el AUS del planning")
        return 0


def repaso(ahora=None) -> str | None:
    """Del programador: una vez al día repasa los últimos 31 días, por si quedó algún AUS de quien sí asistió."""
    from .rondin import _reservar

    hoy = timezone.localdate(ahora)
    if not _reservar("ausrepaso", hoy):
        return None
    n = revisar(hoy - timedelta(days=31), hoy)
    return f"Se quitaron {n} AUS del planning de quien sí asistió" if n else None


def automatico(ahora=None) -> str | None:
    """Del programador: una vez al día, a la hora de Configuración. También repasa los últimos 7 días."""
    from .rondin import _reservar

    ahora = timezone.localtime(ahora or timezone.now())
    hoy = ahora.date()
    if ahora.time() < Configuracion.get().ausencias_hora:
        return None
    if not _reservar("ausencias", hoy):
        return None
    quitados = revisar(hoy - timedelta(days=7), hoy - timedelta(days=1))
    marcados = marcar(hoy)
    nombres = ", ".join(e.nombre for e in marcados) or "nadie"
    return f"AUS en el planning del {hoy:%d/%m}: {nombres}" + (f"; se quitaron {quitados} AUS con checada" if quitados else "")
