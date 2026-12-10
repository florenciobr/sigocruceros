"""Incidencias: faltas sin justificar, ausencias justificadas (con su documento) y el conteo del art. 47 LFT.

- Falta sin justificar: día laborable con código final AUS (calculado o puesto a mano).
- Ausencia justificada: I (incapacidad IMSS), ABPP (permiso con goce), ABP (permiso sin goce), FL (defunción).
- Art. 47, fracción X, LFT: más de 3 faltas sin permiso ni causa justificada dentro de 30 días es causal de
  rescisión sin responsabilidad para el patrón. Se cuentan los 30 días que terminan hoy.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date, timedelta

from django.db.models import Min
from django.utils import timezone

from ..models import CodigoDia, DocumentoEmpleado, Marcaje
from . import asistencia_mensual as am

JUSTIFICADAS = {
    "I": "Incapacidad IMSS",
    "ABPP": "Permiso con goce",
    "ABP": "Permiso sin goce",
    "FL": "Defunción",
}
VENTANA_DIAS = 30
LIMITE_FALTAS = 3  # «más de 3» faltas: a partir de la 4.ª


def inicio_datos() -> date | None:
    """Primer día con información en SIGO (checadas o códigos); antes de eso no se cuentan faltas."""
    fechas = []
    m = Marcaje.objects.aggregate(x=Min("fecha_hora"))["x"]
    if m:
        fechas.append(timezone.localtime(m).date())
    c = CodigoDia.objects.aggregate(x=Min("fecha"))["x"]
    if c:
        fechas.append(c)
    return min(fechas) if fechas else None


def periodos(ref: date) -> dict[str, tuple[date, date]]:
    fin_mes = date(ref.year, ref.month, calendar.monthrange(ref.year, ref.month)[1])
    q = (ref.replace(day=1), ref.replace(day=15)) if ref.day <= 15 else (ref.replace(day=16), fin_mes)
    return {"quincena": q, "mes": (ref.replace(day=1), fin_mes), "anio": (date(ref.year, 1, 1), date(ref.year, 12, 31))}


@dataclass
class Conteo:
    faltas: int = 0
    justificadas: int = 0
    por_codigo: dict = field(default_factory=dict)

    @property
    def por_tipo(self):
        return [self.por_codigo.get(c, 0) for c in JUSTIFICADAS]


@dataclass
class Dia:
    fecha: date
    codigo: str
    nota: str
    documentos: list


@dataclass
class FilaIncidencias:
    empleado: object
    quincena: Conteo = field(default_factory=Conteo)
    mes: Conteo = field(default_factory=Conteo)
    anio: Conteo = field(default_factory=Conteo)
    faltas_30: list = field(default_factory=list)  # fechas AUS en los últimos 30 días
    detalle: list = field(default_factory=list)  # días justificados y faltas del periodo elegido
    sin_documento: int = 0  # justificadas del periodo elegido sin justificante

    @property
    def con_incidencias(self):
        return bool(self.anio.faltas or self.anio.justificadas or self.faltas_30)

    @property
    def nivel_47(self):
        n = len(self.faltas_30)
        return "causal" if n > LIMITE_FALTAS else ("riesgo" if n == LIMITE_FALTAS else "")


def calcular(ref: date, ver: str = "mes", hoy: date | None = None):
    hoy = hoy or timezone.localdate()
    per = periodos(ref)
    ver = ver if ver in per else "mes"
    inicio = inicio_datos() or hoy
    v1 = hoy - timedelta(days=VENTANA_DIAS - 1)
    d1 = max(min(per["anio"][0], v1), inicio)
    d2 = max(min(per["anio"][1], hoy), hoy)
    filas_m = am.matriz(d1, d2) if d1 <= d2 else []
    emps = [f.empleado for f in filas_m]
    docs = {}
    for doc in DocumentoEmpleado.objects.filter(
        empleado__in=emps, tipo__in=("INCAPACIDAD", "JUSTIFICANTE"), desde__isnull=False, desde__lte=d2, hasta__gte=d1
    ).defer("archivo"):
        docs.setdefault(doc.empleado_id, []).append(doc)

    def suma(c: Conteo, codigo):
        if codigo == "AUS":
            c.faltas += 1
        else:
            c.justificadas += 1
            c.por_codigo[codigo] = c.por_codigo.get(codigo, 0) + 1

    res = []
    pd1, pd2 = per[ver]
    for f in filas_m:
        fila = FilaIncidencias(f.empleado)
        for c in f.celdas:
            if c.codigo != "AUS" and c.codigo not in JUSTIFICADAS:
                continue
            if c.fecha < inicio:
                continue
            for nombre in ("quincena", "mes", "anio"):
                a, b = per[nombre]
                if a <= c.fecha <= b:
                    suma(getattr(fila, nombre), c.codigo)
            if c.codigo == "AUS" and v1 <= c.fecha <= hoy:
                fila.faltas_30.append(c.fecha)
            if pd1 <= c.fecha <= pd2:
                cubren = [d for d in docs.get(f.empleado.id, []) if d.desde <= c.fecha <= (d.hasta or d.desde)]
                fila.detalle.append(Dia(c.fecha, c.codigo, c.nota, cubren))
                if c.codigo in JUSTIFICADAS and not cubren:
                    fila.sin_documento += 1
        res.append(fila)
    return {
        "filas": res, "periodos": per, "ver": ver, "inicio": inicio, "ventana": (v1, hoy),
        "causal": [x for x in res if x.nivel_47 == "causal"], "riesgo": [x for x in res if x.nivel_47 == "riesgo"],
    }
