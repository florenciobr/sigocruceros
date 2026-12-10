"""Cómo va cada trabajador con sus bonos del mes (puntualidad y despensa), con avisos antes de perderlos."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from ..models import Configuracion
from .asistencia_mensual import matriz
from .jornada import jornadas


@dataclass
class Bono:
    nombre: str
    estado: str  # conserva | riesgo | pierde
    mensaje: str


@dataclass
class EstadoBonos:
    retardos: int = 0
    graves: int = 0
    faltas: int = 0
    puntualidad: Bono | None = None
    despensa: Bono | None = None
    detalle: list = field(default_factory=list)  # (fecha, tipo, hora, minutos)

    @property
    def bonos(self):
        return [self.puntualidad, self.despensa]


def _fechas(lista):
    return ", ".join(f"{d:%d/%m}" for d in lista)


def estado(emp, ini: date, fin: date, hoy: date) -> EstadoBonos:
    cfg = Configuracion.get()
    P, D, G = cfg.max_retardos_puntualidad, cfg.max_retardos_despensa, cfg.retardo_grave_min
    fin = min(fin, hoy)
    e = EstadoBonos()
    if fin < ini:
        e.puntualidad = Bono("Bono de puntualidad", "conserva", "El mes aún no empieza.")
        e.despensa = Bono("Vales de despensa", "conserva", "El mes aún no empieza.")
        return e
    fila = matriz(ini, fin, [emp])[0]
    minutos = {j.fecha: j.minutos_tarde for j in jornadas([emp], ini, fin) if j.retardo}
    graves, faltas = [], []
    for c in fila.celdas:
        if c.codigo in ("AB", "ABC"):
            e.detalle.append((c.fecha, "grave" if c.codigo == "ABC" else "retardo", c.hora, minutos.get(c.fecha)))
            if c.codigo == "ABC":
                graves.append(c.fecha)
        elif c.codigo == "AUS":
            e.detalle.append((c.fecha, "falta", "", None))
            faltas.append(c.fecha)
        if fila.resumen.descanso_cuenta:
            for nombre, mins in c.descansos_excedidos:
                e.detalle.append((c.fecha, "descanso", nombre, mins))
    r = fila.resumen
    e.retardos, e.graves, e.faltas = r.total_ret, r.ret_graves, r.faltas
    n = r.total_ret
    lleva = f"Llevas {n} retardo{'s' if n != 1 else ''}"

    # Puntualidad: más de P retardos, un retardo de más de G minutos (o una falta, si así está configurado)
    if graves:
        p = Bono("Bono de puntualidad", "pierde", f"Lo perdiste: llegaste más de {G} min tarde el {_fechas(graves)}.")
    elif n > P:
        p = Bono("Bono de puntualidad", "pierde", f"Lo perdiste: {lleva.lower()} (se permiten {P}).")
    elif faltas and cfg.falta_quita_puntualidad:
        p = Bono("Bono de puntualidad", "pierde", f"Lo perdiste por la falta del {_fechas(faltas)}.")
    elif n == P:
        p = Bono("Bono de puntualidad", "riesgo", f"{lleva}: estás a punto de perderlo. Un retardo más y se pierde.")
    else:
        p = Bono("Bono de puntualidad", "conserva",
                 f"Lo conservas. {lleva}; con {P + 1} o con uno de más de {G} min se pierde.")
    # Despensa: una falta o más de D retardos
    if faltas and cfg.falta_quita_despensa:
        d = Bono("Vales de despensa", "pierde", f"Los perdiste por la falta del {_fechas(faltas)}.")
    elif n > D:
        d = Bono("Vales de despensa", "pierde", f"Los perdiste: {lleva.lower()} (se permiten {D}).")
    elif n == D:
        d = Bono("Vales de despensa", "riesgo", f"{lleva}: estás a punto de perderlos. Un retardo más y se pierden.")
    else:
        d = Bono("Vales de despensa", "conserva",
                 f"Los conservas. {lleva}; con {D + 1}" + (" o con una falta" if cfg.falta_quita_despensa else "") + " se pierden.")
    e.puntualidad, e.despensa = p, d
    return e
