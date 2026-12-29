"""Carga predeterminada del planning: continúa la secuencia de turnos que cada quien lleva.

- Semana a semana: quien alterna (1, 2, 1, 2…) sigue alternando; quien siempre tiene el mismo turno, lo conserva.
  La secuencia sale de lo que de verdad hay en el planning (incluidos los cambios a mano), no de un grupo teórico.
- Sábados: todos los agentes trabajan. Los demás (supervisoras, administrativos) siguen su propia secuencia de sábados.
- Domingo descanso; descansos obligatorios de ley en OH.
- Vacaciones autorizadas: el día guarda el turno que tocaría y se ve y cuenta como VAC; si se cancelan, vuelve el turno.
- Desde 2027 (46 h semanales): quien trabaja el sábado tiene una hora menos el jueves y el viernes de ESA semana
  (9:00–17:00 en vez de 9:00–18:00; 12:00–20:00 en vez de 11:00–20:00). Quien descansa ese sábado, su horario normal.
  Lo aplica `ajustar_semanas` cada vez que cambia un sábado (carga, generador, celda a mano o Excel), solo a días futuros.
- La carga llena días vacíos: no cambia turnos ni códigos que ya estén puestos a mano o por Excel.

El botón «Generar planning» (views_planeacion.planeacion_generar) enseña primero el planning base (todos trabajan los
sábados; es un `borrador` que no se guarda) para revisar la secuencia, y luego pregunta quiénes descansan 2 y 1 sábados, propone cuáles
repartiéndolos y rehace el mes con `generar`, respetando lo cambiado a mano entre semana.

El día 20 de cada mes (o en cuanto se pueda después) se carga el mes siguiente, una sola vez.
"""

from __future__ import annotations

import calendar
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from itertools import combinations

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
GENERADO = "GENERADO"  # sábados elegidos en el generador
INICIO_46H = date(2027, 1, 1)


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

    base = {h.id: h.corto_de_id or h.id for h in turnos.values()}
    nuevos, con_carga = [], set()
    for e in empleados:
        suyos = planes.get(e.id, {})
        semana, sabados, turno_sabado = {}, {}, Counter()
        por_semana: dict = {}
        for f, p in suyos.items():
            if f.weekday() < 5 and p.horario_id:
                por_semana.setdefault(lunes_de(f), Counter())[base[p.horario_id]] += 1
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
    ajustar_semanas(empleados, sabados_de(ini))
    return len(con_carga), len(nuevos)


# ---------------------------------------------------------------- Una hora menos jueves y viernes

def sabados_de(ini: date) -> list[date]:
    d = ini + timedelta(days=(5 - ini.weekday()) % 7)
    fin, res = fin_de_mes(ini), []
    while d <= fin:
        res.append(d)
        d += timedelta(days=7)
    # Jueves y viernes de fin de mes cuyo sábado cae en el mes siguiente
    return res + ([d] if d - timedelta(days=2) <= fin else [])


def ajustar_semanas(empleados, sabados) -> int:
    """Pone el turno corto o el normal en jueves y viernes según si la persona trabaja ese sábado. Días futuros."""
    cortos = {h.corto_de_id: h.id for h in Horario.objects.exclude(corto_de=None)}
    normales = {c: n for n, c in cortos.items()}
    sabados = [s for s in sabados if s > INICIO_46H]
    if not cortos or not sabados:
        return 0
    hoy = timezone.localdate()
    por_id = {e.id: e for e in empleados}
    planes = {(p.empleado_id, p.fecha): p for p in PlanDia.objects.filter(
        empleado__in=por_id, fecha__in=[s - timedelta(days=n) for s in sabados for n in (0, 1, 2)])}
    libres = set(DiaLibre.objects.filter(empleado__in=por_id, fecha__in=sabados).values_list("empleado_id", "fecha"))
    cambiar = []
    for eid, e in por_id.items():
        for s in sabados:
            p = planes.get((eid, s))
            # Sábado aún sin planning (mes siguiente): los agentes lo trabajan por defecto
            trabaja = bool(p.horario_id and not p.codigo) if p else e.es_agente and s not in ley(s.year)
            trabaja = trabaja and (eid, s) not in libres
            for n in (1, 2):
                d = s - timedelta(days=n)
                q = planes.get((eid, d))
                if not q or not q.horario_id or d <= hoy or d < INICIO_46H:
                    continue
                normal = normales.get(q.horario_id, q.horario_id)
                debe = cortos.get(normal, normal) if trabaja else normal
                if debe != q.horario_id:
                    q.horario_id = debe
                    cambiar.append(q)
    PlanDia.objects.bulk_update(cambiar, ["horario"])
    return len(cambiar)


# ---------------------------------------------------------------- Generador con preguntas

@dataclass
class Persona:
    empleado: Empleado
    previos: set = field(default_factory=set)  # sábados en que ya descansa (a mano, Excel o generador anterior)
    sugeridos: set = field(default_factory=set)  # supervisoras y administrativos: los que tocan por su secuencia
    vacaciones: set = field(default_factory=set)
    fijos: set = field(default_factory=set)  # sábados con otro código (incapacidad, suspensión…): no se tocan

    @property
    def cuantos(self) -> int:
        """Respuesta que sale marcada: 0, 1 o 2 sábados."""
        return min(2, len(self.previos | self.sugeridos))


def personas_generador(ini: date) -> tuple[list[Persona], list[Empleado], list[date]]:
    """(a quiénes se pregunta, quiénes nunca trabajan en sábado, sábados del mes que aún se pueden cambiar)."""
    hoy = timezone.localdate()
    fin = fin_de_mes(ini)
    empleados = sorted(empleados_del_mes(ini, fin), key=lambda e: e.clave_orden)
    sabados = [s for s in sabados_de(ini) if hoy < s <= fin and s not in ley(s.year)]
    planes: dict = {}
    for p in PlanDia.objects.filter(empleado__in=empleados, fecha__range=(ini - timedelta(weeks=SEMANAS_ATRAS), fin),
                                    fecha__week_day=7):
        planes.setdefault(p.empleado_id, {})[p.fecha] = p
    margen = (ini - timedelta(days=7), fin + timedelta(days=7))
    vac: dict = {}
    for eid, f in DiaLibre.objects.filter(empleado__in=empleados, tipo=DiaLibre.VACACIONES, fecha__range=margen
                                          ).values_list("empleado_id", "fecha"):
        vac.setdefault(eid, set()).add(f)
    rangos: dict = {}
    for s in SolicitudVacaciones.objects.filter(empleado__in=empleados, estado=SolicitudVacaciones.APROBADA,
                                                desde__lte=margen[1], hasta__gte=margen[0]):
        rangos.setdefault(s.empleado_id, []).append((s.desde, s.hasta))
    personas, nunca = [], []
    for e in empleados:
        suyos = planes.get(e.id, {})
        x = Persona(e)
        x.vacaciones = {s for s in sabados if _sabado_en_vacaciones(s, vac.get(e.id, set()), rangos.get(e.id, []))}
        for s in sabados:
            p = suyos.get(s)
            if s in x.vacaciones or not p:
                continue
            if p.codigo == PlanDia.DESCANSO and p.origen != ORIGEN:
                x.previos.add(s)
            elif p.codigo and p.codigo != PlanDia.DESCANSO:
                x.fijos.add(s)
        if not e.es_agente:
            historia = {lunes_de(f): "T" if p.horario_id else DESCANSA for f, p in suyos.items()
                        if p.origen != ORIGEN and (p.horario_id or p.codigo == PlanDia.DESCANSO)}
            if not historia or set(historia.values()) == {DESCANSA}:
                nunca.append(e)
                continue
            x.sugeridos = {s for s in sabados if s not in x.vacaciones and continuar(historia, lunes_de(s)) == DESCANSA}
        personas.append(x)
    return personas, nunca, sabados


def repartir(personas: list[Persona], sabados: list[date], cuantos: dict) -> dict:
    """Propone qué sábados descansa cada quien: respeta los que ya tenía y empareja los demás entre sábados y equipos."""
    total, equipo, res = Counter(), Counter(), {}
    for paso in ("con", "sin"):  # primero quienes ya tienen sábados puestos o de su secuencia
        for x in personas:
            n = cuantos.get(x.empleado.id, 0)
            fijos = sorted(x.previos | x.sugeridos)[:n]
            if not n or bool(fijos) != (paso == "con"):
                continue
            libres = [s for s in sabados if s not in x.vacaciones and s not in x.fijos and s not in fijos]
            faltan = min(n - len(fijos), len(libres))
            eq = x.empleado.supervisora_id

            def costo(c, eq=eq, fijos=fijos):
                dias = sorted([*c, *fijos])
                seguidos = sum((b - a).days == 7 for a, b in zip(dias, dias[1:]))
                return sum(total[s] for s in c), sum(equipo[eq, s] for s in c), seguidos

            elegidos = set(fijos) | set(min(combinations(libres, faltan), key=costo) if faltan > 0 else ())
            res[x.empleado.id] = elegidos
            for s in elegidos:
                total[s] += 1
                equipo[eq, s] += 1
    return res


def _invertir(ini: date, ids) -> None:
    """Cambia turno 1 ↔ 2 en las semanas del mes a quienes no llevaban bien la secuencia. No toca lo puesto a mano."""
    cfg = Configuracion.get()
    a, b = cfg.turno_rotacion_a_id, cfg.turno_rotacion_b_id
    if not a or not b or not ids:
        return
    normal = {h.id: h.corto_de_id or h.id for h in Horario.objects.all()}
    cambio = {a: b, b: a}
    celdas = [p for p in PlanDia.objects.filter(
        empleado__in=ids, fecha__range=(max(ini, timezone.localdate() + timedelta(days=1)), fin_de_mes(ini)),
        origen__in=(ORIGEN, GENERADO), horario__isnull=False)
        if p.fecha.weekday() < 5 and normal[p.horario_id] in cambio]
    for p in celdas:
        p.horario_id, p.origen = cambio[normal[p.horario_id]], GENERADO  # así se conserva al volver a generar
    PlanDia.objects.bulk_update(celdas, ["horario", "origen"])


def borrador(ini: date, invertir, ver):
    """Planning base: todos trabajan todos los sábados. `ver()` lo dibuja y luego se deshace: no se guarda nada."""
    with transaction.atomic():
        generar(ini, {}, invertir)
        res = ver()
        transaction.set_rollback(True)
    return res


@transaction.atomic
def generar(ini: date, descansos: dict, invertir=()) -> int:
    """Rehace el mes con los sábados elegidos ({empleado_id: {fechas que descansa}}). Solo días futuros.

    Se rehace lo cargado automáticamente; lo cambiado a mano entre semana queda. En sábado manda lo elegido aquí.
    invertir: ids a quienes se les cambia el turno 1 por el 2 (y al revés) en todo el mes.
    """
    hoy = timezone.localdate()
    personas, _nunca, sabados = personas_generador(ini)
    PlanDia.objects.filter(fecha__range=(max(ini, hoy + timedelta(days=1)), fin_de_mes(ini)), origen=ORIGEN).delete()
    cargar_mes(ini)
    _invertir(ini, invertir)
    sabatino = Horario.objects.filter(clave_plan="3").first()
    planes = {(p.empleado_id, p.fecha): p for p in PlanDia.objects.filter(
        empleado__in=[x.empleado for x in personas], fecha__in=sabados)}
    for x in personas:
        for s in sabados:
            p = planes.get((x.empleado.id, s))
            if s in x.vacaciones or s in x.fijos or not x.empleado.activo_en(s):
                continue
            descansa = s in descansos.get(x.empleado.id, ())
            if p and (p.codigo == PlanDia.DESCANSO if descansa else bool(p.horario_id and not p.codigo)):
                if p.origen == ORIGEN:
                    PlanDia.objects.filter(pk=p.pk).update(origen=GENERADO)
                continue
            PlanDia.objects.update_or_create(empleado=x.empleado, fecha=s, defaults={
                "horario": None if descansa else sabatino, "codigo": PlanDia.DESCANSO if descansa else "", "valor": "",
                "origen": GENERADO, "aus_automatico": False, "codigo_previo": "", "creado_por_aus": False})
    ajustar_semanas(empleados_del_mes(ini, fin_de_mes(ini)), sabados_de(ini))
    from .rondin import _reservar

    _reservar("planning", ini)  # ya generado: la carga del día 20 no hace falta
    return len(personas)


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
