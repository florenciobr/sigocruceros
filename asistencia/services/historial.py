"""Historial de un empleado en un periodo: día por día y totales.

Lo usan «Registros» del agente y «Historial del empleado» de administración, así los dos ven lo mismo.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from django.utils import timezone

from ..models import Configuracion, Empleado
from .asistencia_mensual import CODIGOS, matriz
from .jornada import jornadas

CODIGOS_ASISTIO = {"A", "AB", "ABC", "RW", "OHW"}


@dataclass
class Totales:
    dias_laborables: int = 0
    asistencias: int = 0
    faltas: int = 0
    dias_libres: dict = field(default_factory=dict)  # {código: días}
    # Llegadas
    tarde_dias: int = 0  # días con retardo (pasando la tolerancia)
    tarde_min: int = 0  # minutos de esos retardos; los de 1 a 10 min (tolerancia) se muestran pero no se suman
    tolerancia_dias: int = 0  # días que llegó tarde dentro de la tolerancia
    retardos: int = 0  # AB (pasando la tolerancia)
    retardos_graves: int = 0  # ABC
    # Pausas: tomadas / no tomadas / con exceso
    desc1_tomados: int = 0
    desc1_no: int = 0
    desc2_tomados: int = 0
    desc2_no: int = 0
    comida_tomada: int = 0
    comida_no: int = 0
    desc_exceso_veces: int = 0
    desc_min: int = 0
    comida_exceso_veces: int = 0
    comida_min: int = 0
    sin_regreso: int = 0
    # Salidas
    extra_dias: int = 0
    extra_min: int = 0
    antes_dias: int = 0
    antes_min: int = 0
    sin_salida: int = 0

    @property
    def libres(self):
        """[(código, descripción, días)] para mostrar."""
        return [(k, (CODIGOS.get(k) or (k,))[0], v) for k, v in sorted(self.dias_libres.items())]

    @property
    def excedidos(self):
        return self.tarde_min + self.desc_min + self.comida_min

    @property
    def retardos_total(self):
        return self.retardos + self.retardos_graves


@dataclass
class Historial:
    empleado: Empleado
    desde: date
    hasta: date
    filas: list = field(default_factory=list)
    t: Totales = field(default_factory=Totales)


def historial(empleado: Empleado, desde: date, hasta: date, hoy: date | None = None) -> Historial:
    """Del `desde` al `hasta` (sin pasar de hoy). Cada fila: jornada, código del día y lo que hay que resaltar."""
    hoy = hoy or timezone.localdate()
    cfg = Configuracion.get()
    h = Historial(empleado=empleado, desde=desde, hasta=hasta)
    fin = min(hasta, hoy)
    if desde > fin:
        return h
    js = jornadas([empleado], desde, fin)
    celdas = {c.fecha: c for c in matriz(desde, fin, [empleado])[0].celdas}
    t = h.t
    for j in js:
        cel = celdas.get(j.fecha)
        codigo = cel.codigo if cel else ""
        if not (j.laborable or j.entrada or codigo):
            continue
        pasado = j.fecha < hoy
        desc_ex = j.desc1.exceso_min + j.desc2.exceso_min
        despues = j.salida_despues_min if j.salida and not j.dia_libre else 0
        antes = j.salida_antes_min if j.salida else 0  # desde el minuto 1
        h.filas.append({
            "j": j, "cel": cel, "info": CODIGOS.get(codigo) if codigo else None,
            "despues": despues, "antes": antes, "avisar": despues > cfg.aviso_salida_agente_min,
            "exceso": (j.minutos_tarde if j.retardo else 0) + desc_ex + j.comida.exceso_min,
        })
        # Días
        if j.laborable:
            t.dias_laborables += 1
        if codigo in CODIGOS_ASISTIO or j.entrada:
            t.asistencias += 1
        elif codigo == "AUS" or j.falta:
            t.faltas += 1
        elif codigo and codigo not in ("", "LAB"):
            t.dias_libres[codigo] = t.dias_libres.get(codigo, 0) + 1
        if codigo == "AB":
            t.retardos += 1
        elif codigo == "ABC":
            t.retardos_graves += 1
        if j.minutos_tarde and j.retardo:
            t.tarde_dias += 1
            t.tarde_min += j.minutos_tarde
        elif j.minutos_tarde:
            t.tolerancia_dias += 1
        # Pausas (solo días con entrada; «no tomado» solo en días ya terminados)
        if j.entrada and not j.empleado.solo_entrada_salida:
            for clave, tom, no in (("desc1", "desc1_tomados", "desc1_no"), ("desc2", "desc2_tomados", "desc2_no"),
                                   ("comida", "comida_tomada", "comida_no")):
                p = j.pausas[clave]
                if p.tomada:
                    setattr(t, tom, getattr(t, tom) + 1)
                elif pasado:
                    setattr(t, no, getattr(t, no) + 1)
                if p.sin_regreso:
                    t.sin_regreso += 1
            for p in (j.desc1, j.desc2):
                if p.exceso_min:
                    t.desc_exceso_veces += 1
                    t.desc_min += p.exceso_min
            if j.comida.exceso_min:
                t.comida_exceso_veces += 1
                t.comida_min += j.comida.exceso_min
            if not j.salida and pasado:
                t.sin_salida += 1
        if despues:
            t.extra_dias += 1
            t.extra_min += despues
        if antes:
            t.antes_dias += 1
            t.antes_min += antes
    return h
