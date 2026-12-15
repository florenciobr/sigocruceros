"""Panel de Dirección: ventas, cumplimiento de la jornada (reforma 2027), tendencia, cobertura y vacaciones.

También arma el resumen por correo: solo se envía cuando la persona de Dirección presiona «Enviarme el resumen».
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from ..models import Configuracion, Empleado, Marcaje, RegistroPuntos, SolicitudVacaciones
from .jornada import jornadas

DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
DIAS_CORTOS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]

# Jornada máxima ordinaria semanal (LFT art. 59 y transitorio segundo, DOF 1-may-2026)
TOPES = {2026: 48, 2027: 46, 2028: 44, 2029: 42}


def tope_semanal(fecha: date) -> int:
    """Horas máximas por semana vigentes en esa fecha (40 a partir de 2030; 48 antes de 2027)."""
    if fecha.year >= 2030:
        return 40
    return TOPES.get(fecha.year, 48)


def lunes_de(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _activos():
    return list(Empleado.objects.filter(activo=True, checa_asistencia=True))


def minutos_planeados(j, comida_min: int) -> int:
    """Horas de trabajo planeadas del día (sin la comida, que es libre). 0 si no trabaja."""
    if not j.laborable or j.dia_libre or j.de_vacaciones or not j.entrada_programada or not j.salida_programada:
        return 0
    total = int((j.salida_programada - j.entrada_programada).total_seconds() // 60)
    return max(0, total - comida_min)


def minutos_reales(j) -> int:
    """Tiempo efectivo registrado: de la entrada a la salida, menos la comida (los descansos sí cuentan)."""
    if not j.entrada or not j.salida:
        return 0
    total = int((j.salida - j.entrada).total_seconds() // 60)
    comida = j.pausas.get("comida")
    return max(0, total - ((comida.duracion_min or 0) if comida else 0))


def _h(minutos: int) -> str:
    h, m = divmod(int(minutos), 60)
    return f"{h} h" if not m else f"{h} h {m:02d} min"


# ---------------------------------------------------------------- ventas
@dataclass
class FilaVenta:
    empleado: Empleado
    hoy: Decimal
    mes: Decimal
    meta: Decimal | None
    contratos: Decimal

    @property
    def porcentaje(self):
        return int(min(self.mes / self.meta * 100, 999)) if self.meta else None


def ventas(hoy: date):
    from . import puntos

    ini = hoy.replace(day=1)
    avs = puntos.avance(ini)
    ids = [a.empleado.id for a in avs]
    del_dia = defaultdict(Decimal)
    for r in RegistroPuntos.objects.filter(fecha=hoy, empleado_id__in=ids):
        del_dia[r.empleado_id] += sum(getattr(r, c) for c in puntos.CAMPOS_PUNTOS)
    filas = [FilaVenta(a.empleado, del_dia.get(a.empleado.id, Decimal("0")), a.puntos, a.meta, a.contratos) for a in avs]
    filas.sort(key=lambda f: (-(f.mes), f.empleado.clave_orden))
    glob = puntos.avance_global(ini)
    return {
        "filas": filas,
        "global": glob,
        "hoy_total": sum((f.hoy for f in filas), Decimal("0")),
        "mes_total": sum((f.mes for f in filas), Decimal("0")),
        "contratos_mes": sum(f.contratos for f in filas),
        "con_meta": sum(1 for f in filas if f.meta and f.mes >= f.meta),
        "mes_nombre": MESES[hoy.month - 1],
    }


# ---------------------------------------------------------------- cumplimiento 2027
@dataclass
class SemanaExcedida:
    empleado: Empleado
    lunes: date
    minutos: int
    tope: int
    dias: int

    @property
    def horas(self):
        return _h(self.minutos)

    @property
    def exceso(self):
        return _h(self.minutos - self.tope * 60)


def semanas_excedidas(js, comida_min: int, real=False) -> list[SemanaExcedida]:
    """Semanas (lunes a domingo) en que un empleado pasa el tope del año: planeadas o registradas."""
    por = defaultdict(lambda: [0, 0])
    for j in js:
        m = minutos_reales(j) if real else minutos_planeados(j, comida_min)
        if m:
            k = (j.empleado.id, lunes_de(j.fecha))
            por[k][0] += m
            por[k][1] += 1
    emps = {j.empleado.id: j.empleado for j in js}
    out = []
    for (eid, lunes), (m, dias) in por.items():
        tope = tope_semanal(lunes + timedelta(days=6))
        if m > tope * 60:
            out.append(SemanaExcedida(emps[eid], lunes, m, tope, dias))
    out.sort(key=lambda s: (s.lunes, s.empleado.clave_orden))
    return out


def firmas_pendientes():
    from ..models import AceptacionDocumento

    cfg = Configuracion.get()
    ok = set(AceptacionDocumento.objects.filter(version=cfg.documentos_version).values_list("usuario_id", flat=True))
    emps = Empleado.objects.filter(activo=True, checa_asistencia=True).order_by("orden", "nombre")
    return [e for e in emps if not e.usuario_id or e.usuario_id not in ok], cfg.documentos_version


def correcciones_mes(hoy: date):
    ini = hoy.replace(day=1)
    qs = (Marcaje.objects.filter(origen=Marcaje.MANUAL, fecha_hora__date__range=(ini, hoy))
          .select_related("empleado", "creado_por").order_by("-fecha_hora"))
    por_emp = defaultdict(int)
    for m in qs:
        por_emp[m.empleado] += 1
    return {"total": qs.count(), "por_empleado": sorted(por_emp.items(), key=lambda x: -x[1])[:8]}


# ---------------------------------------------------------------- tendencia
@dataclass
class Periodo:
    titulo: str
    desde: date
    hasta: date
    faltas: int = 0
    retardos: int = 0
    graves: int = 0
    dias_trabajados: int = 0
    minutos: int = 0
    semanas: list = field(default_factory=list)

    @property
    def horas_dia(self):
        return _h(self.minutos / self.dias_trabajados) if self.dias_trabajados else "—"


def _periodo(titulo, desde, hasta, emps, comida_min):
    from .jornada import resumen_bonos

    p = Periodo(titulo, desde, hasta)
    if hasta < desde:
        return p, []
    for r in resumen_bonos(emps, desde, hasta):
        p.faltas += r.faltas
        p.retardos += r.retardos
        p.graves += r.retardos_graves
    js = jornadas(emps, desde, hasta)
    sem = defaultdict(lambda: {"min": 0, "dias": 0, "personas": set()})
    for j in js:
        m = minutos_reales(j)
        if m:
            p.minutos += m
            p.dias_trabajados += 1
            s = sem[lunes_de(j.fecha)]
            s["min"] += m
            s["dias"] += 1
            s["personas"].add(j.empleado.id)
    p.semanas = [
        {"lunes": k, "promedio": _h(v["min"] / len(v["personas"])) if v["personas"] else "—",
         "promedio_min": v["min"] / len(v["personas"]) if v["personas"] else 0, "tope": tope_semanal(k + timedelta(days=6))}
        for k, v in sorted(sem.items())
    ]
    return p, js


def tendencia(hoy: date, emps, comida_min):
    """Mes en curso hasta hoy contra el mismo tramo del mes anterior."""
    ini = hoy.replace(day=1)
    ant_fin_mes = ini - timedelta(days=1)
    ant_ini = ant_fin_mes.replace(day=1)
    ant_hasta = ant_ini.replace(day=min(hoy.day, calendar.monthrange(ant_ini.year, ant_ini.month)[1]))
    actual, js = _periodo(f"{MESES[hoy.month - 1].capitalize()} (al {hoy.day})", ini, hoy, emps, comida_min)
    anterior, _ = _periodo(f"{MESES[ant_ini.month - 1].capitalize()} (al {ant_hasta.day})", ant_ini, ant_hasta, emps, comida_min)
    return {"actual": actual, "anterior": anterior, "jornadas": js}


# ---------------------------------------------------------------- cobertura
def cobertura(lunes: date, js_semana) -> dict:
    """Agentes por hora de entrada cada día de la semana."""
    turnos = set()
    tabla = defaultdict(lambda: defaultdict(int))
    for j in js_semana:
        if not j.empleado.es_agente or not j.laborable or j.dia_libre or j.de_vacaciones or not j.entrada_programada:
            continue
        t = timezone.localtime(j.entrada_programada).strftime("%H:%M")
        turnos.add(t)
        tabla[j.fecha][t] += 1
    turnos = sorted(turnos)
    dias = []
    for i in range(7):
        d = lunes + timedelta(days=i)
        cuenta = [tabla[d].get(t, 0) for t in turnos]
        dias.append({"fecha": d, "dia": DIAS_CORTOS[i], "cuenta": cuenta, "total": sum(cuenta)})
    trabajados = [x["total"] for x in dias if x["total"]]
    return {"lunes": lunes, "turnos": turnos, "dias": dias,
            "minimo": min(trabajados) if trabajados else 0}


# ---------------------------------------------------------------- vacaciones
def vacaciones(hoy: date, js_futuro, emps):
    from .vacaciones import saldo

    por = defaultdict(list)
    for j in js_futuro:
        if j.de_vacaciones or (j.dia_libre and getattr(j.dia_libre, "tipo", "") == "VACACIONES"):
            por[j.empleado].append(j.fecha)
    proximas = []
    for e, fechas in por.items():
        fechas.sort()
        proximas.append({"empleado": e, "desde": fechas[0], "hasta": fechas[-1], "dias": len(fechas)})
    proximas.sort(key=lambda x: (x["desde"], x["empleado"].clave_orden))
    negativos = []
    for e in emps:
        if not e.fecha_alta:
            continue
        try:
            s = saldo(e, hoy)
        except Exception:  # noqa: BLE001 - un saldo raro no debe tumbar el panel
            continue
        if s.disponibles < 0:
            negativos.append({"empleado": e, "dias": s.disponibles})
    negativos.sort(key=lambda x: x["dias"])
    pendientes = SolicitudVacaciones.objects.filter(estado=SolicitudVacaciones.PENDIENTE).count()
    return {"proximas": proximas, "negativos": negativos, "pendientes": pendientes}


# ---------------------------------------------------------------- todo junto
def panel(hoy: date | None = None, semana: date | None = None) -> dict:
    hoy = hoy or timezone.localdate()
    cfg = Configuracion.get()
    emps = _activos()
    lunes = lunes_de(semana or hoy)

    # Futuro: de esta semana a 5 semanas (cumplimiento del planning, cobertura y vacaciones)
    ini_fut = lunes_de(hoy)
    fin_fut = ini_fut + timedelta(days=5 * 7 - 1)
    js_fut = jornadas(emps, ini_fut, fin_fut)
    plan_exc = semanas_excedidas(js_fut, cfg.comida_min)
    js_sem = js_fut if ini_fut <= lunes <= fin_fut else jornadas(emps, lunes, lunes + timedelta(days=6))
    js_sem = [j for j in js_sem if lunes <= j.fecha <= lunes + timedelta(days=6)]

    tend = tendencia(hoy, emps, cfg.comida_min)
    real_exc = semanas_excedidas(tend["jornadas"], cfg.comida_min, real=True)
    firmas, version = firmas_pendientes()
    js_vac = [j for j in js_fut if hoy <= j.fecha <= hoy + timedelta(days=14)]
    return {
        "hoy": hoy,
        "tope_hoy": tope_semanal(hoy),
        "tope_enero": tope_semanal(date(hoy.year + 1, 1, 1)) if hoy.month == 12 else None,
        "ventas": ventas(hoy),
        "plan_excedidas": plan_exc,
        "plan_desde": ini_fut,
        "plan_hasta": fin_fut,
        "real_excedidas": real_exc,
        "firmas": firmas,
        "firmas_version": version,
        "firmas_total": len(emps),
        "correcciones": correcciones_mes(hoy),
        "tendencia": tend,
        "cobertura": cobertura(lunes, js_sem),
        "vacaciones": vacaciones(hoy, js_vac, emps),
    }


# ---------------------------------------------------------------- resumen por correo (solo a petición)
def destinatarios() -> list[str]:
    return [e.email or e.usuario.email for e in
            Empleado.objects.filter(vista_direccion=True, activo=True, usuario__is_staff=True).select_related("usuario")
            if (e.email or (e.usuario and e.usuario.email))]


def resumen_semanal(hoy: date) -> str | None:
    """Envía el resumen del panel a quien tiene la vista de Dirección. Solo cuando lo pide con el botón."""
    from django.core.mail import EmailMultiAlternatives
    from django.template.loader import render_to_string
    from django.urls import reverse

    from .rondin import _de, _url

    destinos = destinatarios()
    if not destinos:
        return None
    datos = panel(hoy)
    datos["url"] = _url(reverse("direccion"))
    from django.conf import settings as dj

    from ..models import Configuracion

    datos["sistema_marca"], datos["empresa"] = dj.SISTEMA_MARCA, Configuracion.get().nombre_empresa
    html = render_to_string("asistencia/correo/direccion_semanal.html", datos)
    v = datos["ventas"]
    texto = (f"Resumen {dj.SISTEMA_MARCA} · {hoy:%d/%m/%Y}\n\n"
             f"Ventas de {v['mes_nombre']}: {v['mes_total']} puntos, {format(Decimal(v['contratos_mes']).normalize(), 'f')} contratos; "
             f"{v['con_meta']} agentes ya cumplieron su meta.\n"
             f"Semanas planeadas sobre el tope: {len(datos['plan_excedidas'])}.\n"
             f"Faltas del mes: {datos['tendencia']['actual'].faltas} · Retardos: {datos['tendencia']['actual'].retardos}.\n"
             f"Vacaciones en los próximos 15 días: {len(datos['vacaciones']['proximas'])}.\n"
             f"Pendientes de aceptar el aviso de privacidad: {len(datos['firmas'])}.\n\n"
             f"Panel completo: {datos['url']}\n")
    msg = EmailMultiAlternatives(f"Resumen SIGO · {hoy:%d/%m/%Y}", texto, _de(), destinos)
    msg.attach_alternative(html, "text/html")
    msg.send(fail_silently=False)
    return f"Resumen enviado a {', '.join(destinos)}"
