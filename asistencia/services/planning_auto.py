"""Carga predeterminada del planning: continúa la secuencia de turnos que cada quien lleva.

- Semana a semana: quien alterna (1, 2, 1, 2…) sigue alternando; quien siempre tiene el mismo turno, lo conserva.
  La secuencia sale de lo que de verdad hay en el planning (incluidos los cambios a mano), no de un grupo teórico.
- Sábados: todos los agentes trabajan. Los demás (supervisoras, administrativos) siguen su propia secuencia de sábados.
- Domingo descanso; descansos obligatorios de ley en OH.
- Vacaciones autorizadas: el día guarda el turno que tocaría y se ve y cuenta como VAC; si se cancelan, vuelve el turno.
- NUNCA cambia una celda que ya tenga algo: ni lo puesto a mano ni lo del Excel.

El día 20 de cada mes (o en cuanto se pueda después) se carga el mes siguiente, una sola vez.
"""

from __future__ import annotations

import calendar
from collections import Counter
from datetime import date, timedelta

from django.db import transaction
from django.utils import timezone

from ..models import AsignacionSemanal, Configuracion, DiaLibre, Empleado, Horario, PlanDia, SolicitudVacaciones, lunes_de
from .festivos import ley
from .jornada import horario_automatico

DIA_DE_CARGA = 20
ORIGEN = "SECUENCIA"
SEMANAS_ATRAS = 6
MIN_DIAS_SEMANA = 3  # días con turno para que una semana cuente en la secuencia (un cambio de un día no la altera)
DESCANSA = "R"


def fin_de_mes(ini: date) -> date:
    return ini.replace(day=calendar.monthrange(ini.year, ini.month)[1])


def empleados_del_mes(ini: date, fin: date):
    """Quienes aparecen en el planning del mes (los mismos que en la pantalla)."""
    return list(Empleado.objects.filter(activo=True, fecha_alta__lte=fin, checa_asistencia=True, solo_entrada_salida=False)
                .exclude(fecha_baja__lt=ini).exclude(fecha_baja__lte=timezone.localdate()).select_related("horario_fijo"))


def continuar(historia: dict, semana: date, pareja=None):
    """Valor que toca en `semana` según {lunes: valor}: alterna entre los dos últimos distintos o conserva el único.

    pareja(valor): con qué alterna cuando la historia es tan corta que no se ve la alternancia (None = no alterna).
    """
    previas = sorted(s for s in historia if s <= semana)
    if not previas:
        return None
    base = previas[-1]
    valor = historia[base]
    otro = next((historia[s] for s in reversed(previas) if historia[s] != valor), None)
    if otro is None and len(previas) < 3 and pareja:
        otro = pareja(valor)
    if otro is None:
        return valor
    return valor if ((semana - base).days // 7) % 2 == 0 else otro


def _sabado_en_vacaciones(sab: date, vac: set, rangos: list) -> bool:
    """Un sábado dentro de unas vacaciones: el periodo autorizado lo abarca, o faltó viernes y sigue el lunes, o
    estuvo fuera toda la semana. No se le pone a trabajar (sería una falta en medio de sus vacaciones)."""
    if sab in vac or any(a <= sab <= b for a, b in rangos):
        return True
    lunes = lunes_de(sab)
    semana_completa = all(lunes + timedelta(days=i) in vac for i in range(5))
    return semana_completa or (sab - timedelta(days=1) in vac and sab + timedelta(days=2) in vac)


@transaction.atomic
def cargar_mes(ini: date) -> tuple[int, int]:
    """Llena los días vacíos del mes. Devuelve (empleados, días cargados)."""
    ini = ini.replace(day=1)
    fin = fin_de_mes(ini)
    cfg = Configuracion.get()
    turnos = {h.id: h for h in Horario.objects.all()}
    sabatino = next((h for h in turnos.values() if h.clave_plan == "3"), None)
    a, b = cfg.turno_rotacion_a_id, cfg.turno_rotacion_b_id
    pareja = {a: b, b: a}.get if a and b else None
    empleados = empleados_del_mes(ini, fin)

    planes: dict = {}
    for p in PlanDia.objects.filter(empleado__in=empleados, fecha__range=(ini - timedelta(weeks=SEMANAS_ATRAS), fin)):
        planes.setdefault(p.empleado_id, {})[p.fecha] = p
    asignadas = {(x.empleado_id, x.semana): x.horario_id for x in AsignacionSemanal.objects.filter(
        empleado__in=empleados, semana__range=(lunes_de(ini), fin))}
    margen = (ini - timedelta(days=7), fin + timedelta(days=7))
    vacaciones: dict = {}
    for eid, f in DiaLibre.objects.filter(empleado__in=empleados, tipo=DiaLibre.VACACIONES, fecha__range=margen
                                          ).values_list("empleado_id", "fecha"):
        vacaciones.setdefault(eid, set()).add(f)
    rangos: dict = {}
    for s in SolicitudVacaciones.objects.filter(empleado__in=empleados, estado=SolicitudVacaciones.APROBADA,
                                                desde__lte=margen[1], hasta__gte=margen[0]):
        rangos.setdefault(s.empleado_id, []).append((s.desde, s.hasta))

    nuevos, con_carga = [], set()
    for e in empleados:
        suyos = planes.get(e.id, {})
        semana, sabados, turno_sabado = {}, {}, Counter()
        por_semana: dict = {}
        for f, p in suyos.items():
            if f.weekday() < 5 and p.horario_id:
                por_semana.setdefault(lunes_de(f), Counter())[p.horario_id] += 1
            elif f.weekday() == 5 and (p.horario_id or p.codigo == PlanDia.DESCANSO):
                sabados[lunes_de(f)] = "T" if p.horario_id else DESCANSA
                if p.horario_id:
                    turno_sabado[p.horario_id] += 1
        for s, c in por_semana.items():
            if sum(c.values()) >= MIN_DIAS_SEMANA:
                semana[s] = c.most_common(1)[0][0]
        h_sabado = turnos.get(turno_sabado.most_common(1)[0][0]) if turno_sabado else sabatino
        vac = vacaciones.get(e.id, set())

        d = ini - timedelta(days=1)
        while d < fin:
            d += timedelta(days=1)
            if d in suyos or not e.activo_en(d) or (e.fecha_baja and d >= e.fecha_baja):
                continue
            lunes, h, codigo = lunes_de(d), None, ""
            if d in ley(d.year):
                codigo = "OH"
            elif d.weekday() == 6:
                codigo = PlanDia.DESCANSO
            elif d.weekday() == 5:
                trabaja = "T" if e.es_agente else continuar(sabados, lunes)
                if trabaja is None:
                    continue  # sin historia de sábados: horario automático, como hasta ahora
                if trabaja == DESCANSA or _sabado_en_vacaciones(d, vac, rangos.get(e.id, [])):
                    codigo = PlanDia.DESCANSO
                else:
                    h = h_sabado
            elif (e.id, lunes) in asignadas:
                h = turnos.get(asignadas[(e.id, lunes)])  # semana asignada a mano en Horarios
            elif e.tipo_horario == Empleado.FIJO:
                h = e.horario_fijo
            else:
                h = turnos.get(continuar(semana, lunes, pareja)) or horario_automatico(e, d, cfg)
            if h or codigo:
                nuevos.append(PlanDia(empleado=e, fecha=d, horario=h, codigo=codigo, origen=ORIGEN))
                con_carga.add(e.id)
    PlanDia.objects.bulk_create(nuevos, ignore_conflicts=True)
    return len(con_carga), len(nuevos)


def automatico(ahora=None) -> str | None:
    """Del programador: desde el día 20 carga el mes siguiente, una sola vez por mes."""
    from .rondin import _reservar

    hoy = timezone.localtime(ahora or timezone.now()).date()
    if hoy.day < DIA_DE_CARGA:
        return None
    ini = fin_de_mes(hoy) + timedelta(days=1)
    with transaction.atomic():  # si la carga falla, tampoco queda anotada y se reintenta
        reg = _reservar("planning", ini)
        if not reg:
            return None
        n_emp, n_dias = cargar_mes(ini)
        reg.resultado = f"Planning de {ini:%m/%Y} cargado con la secuencia: {n_emp} empleados, {n_dias} días"
        reg.save(update_fields=["resultado"])
    return reg.resultado
