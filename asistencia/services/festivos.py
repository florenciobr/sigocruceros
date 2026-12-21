"""Días de descanso obligatorio (art. 74 de la Ley Federal del Trabajo) más los que la empresa agregue.

Esos días no hay comedor (no se pide comida ni hay menú) ni rondín (no se pide asignar a nadie).
"""

from datetime import date, timedelta
from functools import lru_cache


def _lunes(anio, mes, n):
    """n-ésimo lunes del mes."""
    d = date(anio, mes, 1)
    d += timedelta(days=(7 - d.weekday()) % 7)
    return d + timedelta(days=7 * (n - 1))


@lru_cache(maxsize=32)
def ley(anio: int) -> dict:
    dias = {
        date(anio, 1, 1): "Año Nuevo",
        _lunes(anio, 2, 1): "Día de la Constitución",
        _lunes(anio, 3, 3): "Natalicio de Benito Juárez",
        date(anio, 5, 1): "Día del Trabajo",
        date(anio, 9, 16): "Día de la Independencia",
        _lunes(anio, 11, 3): "Revolución Mexicana",
        date(anio, 12, 25): "Navidad",
    }
    if anio >= 2030 and (anio - 2024) % 6 == 0:
        dias[date(anio, 10, 1)] = "Transmisión del Poder Ejecutivo Federal"
    return dias


def extra(cfg=None) -> dict:
    """Días que agrega la empresa en Configuración: «dd/mm/aaaa motivo», uno por línea."""
    from ..models import Configuracion

    cfg = cfg or Configuracion.get()
    res = {}
    for linea in (cfg.dias_descanso_extra or "").splitlines():
        partes = linea.strip().split(None, 1)
        if not partes:
            continue
        try:
            d, m, a = (int(x) for x in partes[0].replace("-", "/").split("/"))
            res[date(a, m, d)] = partes[1].strip() if len(partes) > 1 else "Descanso de la empresa"
        except ValueError:
            continue
    return res


def nombre(fecha: date, cfg=None) -> str | None:
    """Nombre del día de descanso obligatorio, o None si no lo es."""
    return ley(fecha.year).get(fecha) or extra(cfg).get(fecha)


def es_obligatorio(fecha: date, cfg=None) -> bool:
    return nombre(fecha, cfg) is not None
