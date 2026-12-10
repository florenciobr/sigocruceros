"""Depurar registros de asistencia hasta una fecha (p. ej. arrancar de cero un mes).

Se borran: checadas (lector y computadora), códigos de asistencia del día (excepto vacaciones «V»),
importaciones del lector Dahua y códigos de verificación por correo.
Se conservan: vacaciones (códigos V, solicitudes y días libres), empleados, planeación, comedor y puntos de venta.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from django.db import transaction
from django.utils import timezone

from ..models import CodigoDia, CodigoVerificacion, Importacion, Marcaje


@dataclass
class Conteo:
    checadas: int
    codigos: int
    vacaciones_que_se_quedan: int
    importaciones: int
    codigos_correo: int

    @property
    def total(self):
        return self.checadas + self.codigos + self.importaciones + self.codigos_correo


def _limite(hasta: date):
    return timezone.make_aware(datetime.combine(hasta + timedelta(days=1), time.min))


def _consultas(hasta: date):
    lim = _limite(hasta)
    return {
        "checadas": Marcaje.objects.filter(fecha_hora__lt=lim),
        "codigos": CodigoDia.objects.filter(fecha__lte=hasta).exclude(codigo="V"),
        "vacaciones": CodigoDia.objects.filter(fecha__lte=hasta, codigo="V"),
        "importaciones": Importacion.objects.filter(tipo=Importacion.DAHUA, creado__lt=lim),
        "codigos_correo": CodigoVerificacion.objects.filter(solicitado_en__lt=lim),
    }


def contar(hasta: date) -> Conteo:
    q = _consultas(hasta)
    return Conteo(q["checadas"].count(), q["codigos"].count(), q["vacaciones"].count(),
                  q["importaciones"].count(), q["codigos_correo"].count())


def respaldo(hasta: date) -> bytes:
    """Excel con todo lo que se va a borrar (para guardarlo antes)."""
    from openpyxl import Workbook

    q = _consultas(hasta)
    wb = Workbook()
    ws = wb.active
    ws.title = "Checadas"
    ws.append(["ID", "Nombre interno", "Nombre real", "Fecha y hora", "Tipo", "Origen", "Nota"])
    for m in q["checadas"].select_related("empleado").order_by("empleado__numero", "fecha_hora"):
        ws.append([m.empleado.numero, m.empleado.nombre, m.empleado.nombre_completo,
                   timezone.localtime(m.fecha_hora).replace(tzinfo=None), m.get_tipo_display(), m.origen,
                   getattr(m, "nota", "")])
    ws2 = wb.create_sheet("Códigos del día")
    ws2.append(["ID", "Nombre interno", "Nombre real", "Fecha", "Código", "Nota"])
    for c in q["codigos"].select_related("empleado").order_by("empleado__numero", "fecha"):
        ws2.append([c.empleado.numero, c.empleado.nombre, c.empleado.nombre_completo, c.fecha, c.codigo, c.nota])
    ws3 = wb.create_sheet("Importaciones Dahua")
    ws3.append(["Archivo", "Subido", "Del", "Al"])
    for i in q["importaciones"]:
        ws3.append([i.nombre_archivo, timezone.localtime(i.creado).replace(tzinfo=None), i.fecha_min, i.fecha_max])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@transaction.atomic
def depurar(hasta: date) -> Conteo:
    antes = contar(hasta)
    q = _consultas(hasta)
    q["checadas"].delete()
    q["codigos"].delete()
    q["importaciones"].delete()
    q["codigos_correo"].delete()
    return antes
