"""Reglas de negocio: qué horario le toca a cada quien y cómo se evalúa cada día."""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from django.db.models import prefetch_related_objects
from django.utils import timezone

from ..models import AsignacionSemanal, Configuracion, DiaLibre, Empleado, Horario, Marcaje, lunes_de

# Una checada del lector facial cuenta como salida solo si ocurre al menos
# este tiempo después de la entrada (evita tomar como salida una doble checada al llegar).
MIN_SEPARACION_SALIDA = timedelta(minutes=60)

# Códigos manuales que hacen el día laborable / no laborable (para faltas, retardos y bonos)
CODIGOS_LABORABLES = {"LAB", "A", "AB", "ABC", "AUS"}
CODIGOS_NO_LABORABLES = {"R", "RW", "V", "I", "ABP", "ABPP", "OH", "OHW", "TD", "FL", "SUSP"}

PAUSAS = [
    ("desc1", "Descanso 1", Marcaje.DESC1_INI, Marcaje.DESC1_FIN),
    ("comida", "Comida", Marcaje.COMIDA_INI, Marcaje.COMIDA_FIN),
    ("desc2", "Descanso 2", Marcaje.DESC2_INI, Marcaje.DESC2_FIN),
]


# --------------------------------------------------------------------------------------
# Horario del día
# --------------------------------------------------------------------------------------

def horario_automatico(empleado: Empleado, fecha: date, cfg: Configuracion) -> Horario | None:
    """Horario según el tipo de empleado, sin tomar en cuenta asignaciones manuales."""
    if empleado.tipo_horario == Empleado.FIJO:
        return empleado.horario_fijo
    if empleado.tipo_horario == Empleado.REMOTO:
        return empleado.horario_fijo or cfg.turno_rotacion_a
    # Rotativo
    a, b = cfg.turno_rotacion_a, cfg.turno_rotacion_b
    if not a or not b or not cfg.semana_referencia:
        return a or b
    semanas = (lunes_de(fecha) - lunes_de(cfg.semana_referencia)).days // 7
    toca_a = (semanas % 2 == 0) == (empleado.grupo_rotacion == 1)
    return a if toca_a else b


class ResolutorHorarios:
    """Resuelve horarios de muchos empleados/días con pocas consultas."""

    def __init__(self, empleados, desde: date, hasta: date, cfg: Configuracion | None = None):
        self.cfg = cfg or Configuracion.get()
        empleados = list(empleados)
        prefetch_related_objects(empleados, "horario_fijo")  # una consulta para todos, no una por persona
        ids = [e.id for e in empleados]
        self.asignaciones = {
            (a.empleado_id, a.semana): a
            for a in AsignacionSemanal.objects.filter(
                empleado_id__in=ids, semana__gte=lunes_de(desde), semana__lte=hasta
            ).select_related("horario")
        }
        self.libres = {
            (d.empleado_id, d.fecha): d
            for d in DiaLibre.objects.filter(empleado_id__in=ids, fecha__gte=desde, fecha__lte=hasta)
        }
        from ..models import CodigoDia

        self.manuales = {
            (c.empleado_id, c.fecha): c
            for c in CodigoDia.objects.filter(empleado_id__in=ids, fecha__gte=desde, fecha__lte=hasta)
        }
        from ..models import PlanDia

        self.planes = {
            (p.empleado_id, p.fecha): p
            for p in PlanDia.objects.filter(empleado_id__in=ids, fecha__gte=desde, fecha__lte=hasta).select_related("horario")
        }
        from ..models import CambioHorario

        self.cambios = {
            (c.empleado_id, c.fecha): c
            for c in CambioHorario.objects.filter(empleado_id__in=ids, fecha__gte=desde, fecha__lte=hasta)
            .select_related("horario", "con")
        }

    def cambio(self, empleado, fecha):
        """Cambio de horario de ese día (intercambio con otra persona), si lo hay."""
        return self.cambios.get((empleado.id, fecha))

    def manual(self, empleado, fecha):
        return self.manuales.get((empleado.id, fecha))

    def plan(self, empleado, fecha):
        return self.planes.get((empleado.id, fecha))

    def codigo_plan(self, empleado, fecha) -> str:
        """Código no laborable que viene de la planeación (R, V, SUSP, OH…), o '' si trabaja / no hay plan."""
        p = self.plan(empleado, fecha)
        return p.codigo if p and p.codigo and p.codigo != "AUS" else ""

    def asignacion(self, empleado, fecha):
        return self.asignaciones.get((empleado.id, lunes_de(fecha)))

    def horario(self, empleado, fecha, sin_cambio=False) -> Horario | None:
        c = None if sin_cambio else self.cambio(empleado, fecha)
        if c:
            return c.horario
        p = self.plan(empleado, fecha)
        if p and p.horario_id and (empleado.tipo_horario != Empleado.FIJO
                                   or (p.horario.corto_de_id and p.horario.corto_de_id == empleado.horario_fijo_id)):
            return p.horario
        a = self.asignacion(empleado, fecha)
        if a:
            return a.horario
        return horario_automatico(empleado, fecha, self.cfg)

    def dia_libre(self, empleado, fecha):
        return self.libres.get((empleado.id, fecha))

    def festivo_ley(self, empleado, fecha) -> str | None:
        """Nombre del descanso obligatorio (art. 74 LFT) si nadie le asignó otra cosa ese día. Sirve sobre todo para
        quien no aparece en la planeación. Los «otros días sin comedor ni rondín» no cuentan: esos sí se trabajan."""
        from .festivos import ley

        nombre = ley(fecha.year).get(fecha)
        if not nombre or self.manual(empleado, fecha) or self.cambio(empleado, fecha):
            return None
        p = self.plan(empleado, fecha)
        if p and not (p.aus_automatico and p.creado_por_aus):
            return None  # la planeación decide (turno, OH, R…); un AUS creado por el sistema no es planeación
        return nombre

    def es_laborable(self, empleado, fecha) -> bool:
        if not empleado.activo_en(fecha):
            return False
        m = self.manual(empleado, fecha)
        if m:
            if m.codigo in CODIGOS_LABORABLES:
                return True
            if m.codigo in CODIGOS_NO_LABORABLES:
                return False
        if self.cambio(empleado, fecha):
            return True  # intercambió horario con alguien: ese día trabaja
        if self.festivo_ley(empleado, fecha):
            return False
        p = self.plan(empleado, fecha)
        if p:
            # La planeación del mes decide: con turno (o AUS) trabaja; descanso, VAC, SUSP, festivo… no
            return bool(p.horario_id) or p.codigo == "AUS"
        wd = fecha.weekday()
        if wd == 6:
            return False
        if wd == 5 and not self.cfg.trabaja_sabado:
            return False
        return True


def horario_de(empleado: Empleado, fecha: date) -> Horario | None:
    return ResolutorHorarios([empleado], fecha, fecha).horario(empleado, fecha)


# --------------------------------------------------------------------------------------
# Evaluación del día
# --------------------------------------------------------------------------------------

@dataclass
class Pausa:
    clave: str
    nombre: str
    permitido_min: int
    inicio: datetime | None = None
    fin: datetime | None = None
    programada: datetime | None = None
    duracion_min: int | None = None
    exceso_min: int = 0
    en_curso: bool = False
    sin_regreso: bool = False
    ventana: tuple | None = None  # (desde, hasta) para empezar la comida en sábado, domingo y festivos
    fuera_de_rango: bool = False

    @property
    def tomada(self):
        return self.inicio is not None


@dataclass
class Jornada:
    empleado: Empleado
    fecha: date
    horario: Horario | None
    laborable: bool
    dia_libre: DiaLibre | None = None
    entrada: datetime | None = None
    entrada_origen: str = ""
    salida: datetime | None = None
    salida_origen: str = ""
    entrada_programada: datetime | None = None
    salida_programada: datetime | None = None
    minutos_tarde: int = 0
    salida_antes_min: int = 0  # minutos que salió antes de su hora de salida
    salida_despues_min: int = 0  # minutos que se quedó después de su hora de salida
    salida_anticipada: bool = False
    salida_tardia: bool = False
    retardo: bool = False
    retardo_grave: bool = False
    falta: bool = False
    pendiente: bool = False  # hoy, todavía no marca entrada
    codigo_admin: object = None  # CodigoDia puesto a mano por el administrador (manda sobre lo calculado)
    cambio: object = None  # CambioHorario del día (intercambio con otra persona)
    retardo_de: object = None  # Empleado cuyo retardo se comparte por el cambio de turno
    retardo_comparte_con: object = None  # a quién le pasó su retardo (su compañero del cambio de turno)
    de_vacaciones: bool = False
    tarde_justificado_min: int = 0  # minutos tarde registrados pero cubiertos por una «A» del administrador
    festivo_ley: str | None = None  # descanso obligatorio por ley sin turno asignado ese día
    dia_especial: bool = False  # sábado, domingo o festivo (entrada a hora fija)
    pausas: dict = field(default_factory=dict)
    minutos_pausa: int = 0
    minutos_trabajados: int | None = None
    marcajes: list = field(default_factory=list)
    marcajes_ignorados: list = field(default_factory=list)  # checadas de un día de vacaciones: no cuentan
    banos: list = field(default_factory=list)  # pausas: [(inicio, fin o None, minutos, motivo)]
    bano_min: int = 0  # minutos en pausa (con regreso, y la que está en curso)
    bano_en_curso: bool = False
    incidencias: list = field(default_factory=list)

    @property
    def desc1(self):
        return self.pausas["desc1"]

    @property
    def comida(self):
        return self.pausas["comida"]

    @property
    def desc2(self):
        return self.pausas["desc2"]

    @property
    def excesos(self):
        return [p for p in self.pausas.values() if p.exceso_min > 0]

    @property
    def asistencia_por_admin(self):
        """Sin registro de entrada, pero el administrador le puso asistencia (p. ej. remoto)."""
        return bool(not self.entrada and self.codigo_admin and self.codigo_admin.codigo in ("A", "AB", "ABC"))

    @property
    def estado(self):
        """Estado actual, pensado para el tablero de hoy."""
        if self.de_vacaciones:
            return "vacaciones"
        if self.dia_libre:
            return "libre"
        if not self.laborable:
            return "no_laborable"
        if self.falta:
            return "falta"
        if not self.entrada:
            if self.asistencia_por_admin:
                return "trabajando"
            return "sin_entrada"
        if self.salida and self.salida_origen != Marcaje.DAHUA:
            return "salio"
        for p in self.pausas.values():
            if p.en_curso:
                return "pausa_" + p.clave
        if self.salida:
            return "salio"
        return "trabajando"


def _aware(fecha: date, t: time) -> datetime:
    return timezone.make_aware(datetime.combine(fecha, t))


def _minutos(td: timedelta) -> int:
    return math.floor(td.total_seconds() / 60)


def evaluar_jornada(
    empleado: Empleado,
    fecha: date,
    marcajes: list[Marcaje],
    resolutor: ResolutorHorarios,
    ahora: datetime | None = None,
) -> Jornada:
    cfg = resolutor.cfg
    ahora = ahora or timezone.now()
    hoy = timezone.localdate(ahora)
    horario = resolutor.horario(empleado, fecha)
    libre = resolutor.dia_libre(empleado, fecha)
    manual = resolutor.manual(empleado, fecha)
    if not manual and resolutor.codigo_plan(empleado, fecha):
        manual = resolutor.plan(empleado, fecha)  # el código de la planeación funciona como código del día
    if manual and manual.codigo in CODIGOS_LABORABLES:
        libre = None  # el código manual manda sobre el día libre
    laborable = resolutor.es_laborable(empleado, fecha) and not libre and empleado.checa_asistencia

    marcajes = sorted((m for m in marcajes if not m.anulado), key=lambda m: m.fecha_hora)
    horario = _con_horario_alterno(empleado, fecha, horario, marcajes, resolutor)
    j = Jornada(empleado=empleado, fecha=fecha, horario=horario, laborable=laborable, dia_libre=libre, marcajes=marcajes)
    # De vacaciones: no registra entrada, descansos, comida ni salida, y no se le piden
    j.de_vacaciones = bool(
        (manual is not None and manual.codigo == "V")
        or (manual is None and libre is not None and libre.tipo == DiaLibre.VACACIONES)
    )
    if j.de_vacaciones and marcajes:
        # Si checó (p. ej. en el Dahua) estando de vacaciones, no cuenta: el administrador decide quitar el día
        j.marcajes_ignorados, marcajes, j.marcajes = marcajes, [], []

    # Sábado, domingo y festivos oficiales: la entrada es a una hora fija (10:00) para todos
    festivo = (libre is not None and libre.tipo == DiaLibre.FESTIVO) or (manual is not None and manual.codigo in ("OH", "OHW"))
    j.festivo_ley = resolutor.festivo_ley(empleado, fecha)
    j.dia_especial = fecha.weekday() >= 5 or festivo or bool(j.festivo_ley)
    if horario:
        j.entrada_programada = _aware(fecha, horario.entrada)
        j.salida_programada = _aware(fecha, horario.salida)
    plan = resolutor.plan(empleado, fecha)
    j.cambio = resolutor.cambio(empleado, fecha)
    turno_planeado = (plan is not None and plan.horario_id and empleado.tipo_horario != Empleado.FIJO) or bool(
        resolutor.cambio(empleado, fecha)
    )
    if j.dia_especial and not turno_planeado:
        # Sábado, domingo y festivo: 10:00–19:00, salvo que la planeación le dé otro turno ese día
        j.entrada_programada = _aware(fecha, cfg.hora_entrada_especial)
        j.salida_programada = _aware(fecha, cfg.hora_salida_especial)

    # ---- Entrada: el primer registro de entrada (computadora/manual) o primera checada del lector
    cand_entrada = [m for m in marcajes if m.tipo in (Marcaje.ENTRADA, Marcaje.CHECADA)]
    if cand_entrada:
        m = cand_entrada[0]
        j.entrada, j.entrada_origen = m.fecha_hora, m.origen

    # ---- Salida: el último registro de salida o la última checada del lector (si está lejos de la entrada)
    if j.entrada:
        cand_salida = [
            m for m in marcajes
            if (m.tipo == Marcaje.SALIDA and m.fecha_hora >= j.entrada)
            or (m.tipo == Marcaje.CHECADA and m.fecha_hora - j.entrada >= MIN_SEPARACION_SALIDA)
        ]
        if (cand_salida and fecha == hoy and cand_salida[-1].tipo == Marcaje.CHECADA and j.salida_programada
                and cand_salida[-1].fecha_hora < j.salida_programada - timedelta(hours=2)):
            cand_salida = []  # hoy: esa checada del lector es de la comida, aún no la salida
        if cand_salida:
            m = cand_salida[-1]
            j.salida, j.salida_origen = m.fecha_hora, m.origen

    # ---- Retardos (días laborables, y también si vino en sábado, domingo o festivo)
    cuenta_retardo = laborable or (
        j.dia_especial and empleado.activo_en(fecha)
        and (libre is None or libre.tipo in (DiaLibre.FESTIVO, DiaLibre.SABADO))
        and not (manual and manual.codigo in CODIGOS_NO_LABORABLES - {"R", "RW", "OH", "OHW"})
    )
    if j.entrada and j.entrada_programada and cuenta_retardo:
        j.minutos_tarde = max(0, _minutos(j.entrada - j.entrada_programada))
        j.retardo = j.minutos_tarde > cfg.tolerancia_min
        j.retardo_grave = j.retardo and j.minutos_tarde > cfg.retardo_grave_min
        if j.retardo:
            j.incidencias.append(f"Retardo de {j.minutos_tarde} min")

    # ---- Salida antes / después de su hora (sábado, domingo y festivo: salida fija, 19:00)
    salida_cerrada = j.salida and (fecha < hoy or j.salida_origen != Marcaje.DAHUA)
    if salida_cerrada and j.salida_programada and cuenta_retardo:
        dif = _minutos(j.salida - j.salida_programada)
        if dif < 0:
            j.salida_antes_min = -dif
            j.salida_anticipada = j.salida_antes_min > cfg.tolerancia_salida_min
            if j.salida_anticipada:
                j.incidencias.append(f"Salió {j.salida_antes_min} min antes")
        else:
            j.salida_despues_min = dif
            j.salida_tardia = dif > cfg.aviso_salida_tarde_min
            if j.salida_tardia:
                j.incidencias.append(f"Salió {dif} min después de su hora")

    # ---- Código puesto por el administrador en Asistencia: «A» = asistencia normal (sin retardo ni salida antes)
    j.codigo_admin = resolutor.manual(empleado, fecha)
    if j.codigo_admin and j.codigo_admin.codigo == "A":
        j.tarde_justificado_min = j.minutos_tarde
        j.minutos_tarde, j.retardo, j.retardo_grave = 0, False, False
        j.salida_antes_min, j.salida_anticipada = 0, False
        j.incidencias = [i for i in j.incidencias if not i.startswith(("Retardo", "Salió"))]

    # ---- Faltas
    if laborable and not j.entrada and not (manual and manual.codigo in {"A", "AB", "ABC"}):
        if fecha < hoy:
            j.falta = True
            j.incidencias.append("Falta")
        elif fecha == hoy:
            j.pendiente = True

    # ---- Pausas: descanso 1, comida, descanso 2 (no aplica a quien solo registra entrada y salida)
    for clave, nombre, t_ini, t_fin in PAUSAS:
        permitido = cfg.comida_min if clave == "comida" else cfg.descanso_min
        p = Pausa(clave=clave, nombre=nombre, permitido_min=permitido)
        if empleado.solo_entrada_salida:
            j.pausas[clave] = p  # vacía: no se le piden ni se le cuentan pausas
            continue
        if clave == "comida" and j.dia_especial:
            p.ventana = (_aware(fecha, cfg.comida_especial_desde), _aware(fecha, cfg.comida_especial_hasta))
        elif clave == "comida" and horario:
            p.programada = _aware(fecha, horario.comida_inicio)
        inicios = [m for m in marcajes if m.tipo == t_ini]
        if clave == "comida" and not inicios and j.entrada:
            # Comida en el lector facial: las checadas entre la entrada y la salida (salida y regreso de comer)
            medio = [m for m in marcajes if m.tipo == Marcaje.CHECADA and m.fecha_hora > j.entrada
                     and (not j.salida or m.fecha_hora < j.salida)]
            if medio:
                inicios = medio[:1]
                marcajes = marcajes + [_ComoTipo(medio[1], t_fin)] if len(medio) > 1 else marcajes
        if inicios:
            p.inicio = inicios[0].fecha_hora
            # Comida fija: se sale a partir de su hora y antes de que termine esa hora (nunca antes)
            if p.programada and not (p.programada <= p.inicio < p.programada + timedelta(minutes=permitido)):
                p.fuera_de_rango = True
                cuando = "antes de su hora" if p.inicio < p.programada else "después de su hora"
                j.incidencias.append(
                    f"{nombre}: salió a las {timezone.localtime(p.inicio):%H:%M}, {cuando} "
                    f"({timezone.localtime(p.programada):%H:%M})"
                )
            if p.ventana and not (p.ventana[0] <= p.inicio <= p.ventana[1]):
                p.fuera_de_rango = True
                j.incidencias.append(
                    f"{nombre}: salió a las {timezone.localtime(p.inicio):%H:%M}, fuera del rango "
                    f"{timezone.localtime(p.ventana[0]):%H:%M}–{timezone.localtime(p.ventana[1]):%H:%M}"
                )
            fines = [m for m in marcajes if m.tipo == t_fin and m.fecha_hora >= p.inicio]
            if fines:
                p.fin = fines[0].fecha_hora
                p.duracion_min = _minutos(p.fin - p.inicio)
            elif fecha == hoy and not (j.salida and j.salida > p.inicio):
                p.en_curso = True
                p.duracion_min = _minutos(ahora - p.inicio)
            else:
                p.sin_regreso = True
                j.incidencias.append(f"{nombre}: sin registro de regreso")
            if p.duracion_min is not None:
                # Descansos: se excede desde el minuto 1; la comida conserva su tolerancia
                tolerancia = cfg.tolerancia_pausa_min if clave == "comida" else 0
                p.exceso_min = max(0, p.duracion_min - permitido - tolerancia)
                if p.exceso_min and not p.en_curso:
                    j.incidencias.append(f"{nombre}: excedió {p.exceso_min} min")
                if p.fin:
                    j.minutos_pausa += p.duracion_min
        j.pausas[clave] = p

    # ---- Pausas (WC, llamada personal, otro): sin límite de tiempo; se acumulan para consulta de Dirección
    abierta, motivo = None, ""
    for m in marcajes:
        if m.tipo == Marcaje.BANO_INI:
            abierta, motivo = m.fecha_hora, m.nota or "WC"
        elif m.tipo == Marcaje.BANO_FIN and abierta:
            mins = _minutos(m.fecha_hora - abierta)
            j.banos.append((abierta, m.fecha_hora, mins, motivo))
            j.bano_min += mins
            abierta = None
    if abierta:
        if fecha == hoy:
            j.bano_en_curso = True
            mins = _minutos(ahora - abierta)
            j.banos.append((abierta, None, mins, motivo))
            j.bano_min += mins
        else:
            j.banos.append((abierta, None, None, motivo))

    if j.entrada and j.salida:
        j.minutos_trabajados = max(0, _minutos(j.salida - j.entrada) - j.minutos_pausa)
    elif j.entrada and fecha < hoy:
        j.incidencias.append("Sin registro de salida")

    return j


class _ComoTipo:
    """Una checada del lector vista como otro tipo de registro (p. ej. regreso de comer)."""

    def __init__(self, m, tipo):
        self.m, self.tipo, self.fecha_hora, self.origen = m, tipo, m.fecha_hora, m.origen

    def __getattr__(self, k):
        return getattr(self.m, k)


def marcajes_por_dia(empleados, desde: date, hasta: date):
    """{(empleado_id, fecha): [marcajes]} usando la fecha local."""
    ini = timezone.make_aware(datetime.combine(desde, time.min))
    fin = timezone.make_aware(datetime.combine(hasta + timedelta(days=1), time.min))
    res = defaultdict(list)
    qs = Marcaje.objects.filter(
        empleado__in=empleados, fecha_hora__gte=ini, fecha_hora__lt=fin, anulado=False
    ).order_by("fecha_hora")
    for m in qs:
        res[(m.empleado_id, timezone.localtime(m.fecha_hora).date())].append(m)
    return res


def rango_fechas(desde: date, hasta: date):
    d = desde
    while d <= hasta:
        yield d
        d += timedelta(days=1)


def _con_horario_alterno(empleado, fecha, horario, marcajes, resolutor):
    """Si tiene horario alterno (p. ej. 8:30 o 9:00), el día se evalúa con el que corresponde a su llegada: el que le
    deja menos minutos tarde (si empata, el de siempre). No aplica en días con cambio de turno."""
    alt = getattr(empleado, "horario_alterno", None)
    if not alt or not horario or alt.pk == horario.pk or resolutor.cambio(empleado, fecha):
        return horario
    llegada = next((m.fecha_hora for m in marcajes if m.tipo in (Marcaje.ENTRADA, Marcaje.CHECADA)), None)
    if not llegada:
        return horario
    hora = timezone.localtime(llegada)

    tolerancia = resolutor.cfg.tolerancia_min * 60

    def tarde(h):  # segundos tarde contando la tolerancia: dentro de ella se queda con su horario de siempre
        return max(0, (hora - _aware(fecha, h.entrada)).total_seconds() - tolerancia)

    return alt if tarde(alt) < tarde(horario) else horario


def jornadas(empleados, desde: date, hasta: date, ahora=None):
    """Lista de Jornada para cada empleado y día del rango."""
    from ..models import CambioHorario

    empleados = list(empleados)
    ids = {e.id for e in empleados}
    # Quienes cambiaron turno con alguno de ellos: se evalúan también para el retardo compartido
    socios = set(CambioHorario.objects.filter(empleado_id__in=ids, fecha__gte=desde, fecha__lte=hasta,
                                              con__isnull=False).values_list("con_id", flat=True)) - ids
    todos = empleados + list(Empleado.objects.filter(id__in=socios))
    res = ResolutorHorarios(todos, desde, hasta)
    mpd = marcajes_por_dia(todos, desde, hasta)
    por_clave = {}
    for e in todos:
        for d in rango_fechas(desde, hasta):
            por_clave[(e.id, d)] = evaluar_jornada(e, d, mpd.get((e.id, d), []), res, ahora)
    _retardo_compartido(por_clave)
    return [por_clave[(e.id, d)] for e in empleados for d in rango_fechas(desde, hasta)]


def _retardo_compartido(por_clave):
    """Cambio de turno entre dos personas: si una llega tarde, las dos tienen retardo ese día.

    Se comparte el retardo propio de la otra persona (no uno ya compartido), solo si esta sí vino, y no si el
    administrador le puso «A» (asistencia normal) a quien lo recibiría.
    """
    propios = {k: (j.retardo, j.retardo_grave, j.minutos_tarde) for k, j in por_clave.items()}
    for (emp_id, fecha), j in por_clave.items():
        con_id = getattr(j.cambio, "con_id", None)
        socio = por_clave.get((con_id, fecha)) if con_id else None
        if socio is None or j.retardo or not j.entrada:
            continue
        ret, grave, minutos = propios[(con_id, fecha)]
        if not ret or (j.codigo_admin and j.codigo_admin.codigo == "A"):
            continue
        j.retardo, j.retardo_grave, j.minutos_tarde = True, grave, minutos
        j.retardo_de = socio.empleado
        socio.retardo_comparte_con = j.empleado
        j.incidencias.append(
            f"Retardo compartido: cambió turno con {socio.empleado.nombre}, que llegó {minutos} min tarde")


def jornada_hoy(empleado: Empleado, ahora=None) -> Jornada:
    hoy = timezone.localdate(ahora)
    return jornadas([empleado], hoy, hoy, ahora)[0]


@dataclass
class PlanDelDia:
    """Horas del día para el agente: comida, ventanas de descanso y salida."""

    entrada: datetime | None = None
    salida: datetime | None = None
    comida_ini: datetime | None = None
    comida_fin: datetime | None = None
    comida_flexible: tuple | None = None  # (desde, hasta) en sábado, domingo y festivo
    comida_programada: datetime | None = None  # hora fija de comida según su horario
    comida_min: int = 60
    desc1: tuple | None = None  # (desde, hasta)
    desc2: tuple | None = None

    def ventana(self, clave):
        return {"desc1": self.desc1, "desc2": self.desc2}.get(clave)

    def ventana_comida(self):
        """(desde, antes_de) para salir a comer: flexible en fin de semana; fija = su hora y antes de que termine."""
        if self.comida_flexible:
            return self.comida_flexible[0], self.comida_flexible[1] + timedelta(minutes=1)
        if self.comida_programada:
            return self.comida_programada, self.comida_programada + timedelta(minutes=self.comida_min)
        return None

    def texto(self) -> str:
        h = lambda d: timezone.localtime(d).strftime("%H:%M")  # noqa: E731
        partes = []
        if self.desc1:
            partes.append(f"descanso 1 de {h(self.desc1[0])} a {h(self.desc1[1])}")
        if self.comida_flexible:
            partes.append(f"comida de 1 hora, entre {h(self.comida_flexible[0])} y {h(self.comida_flexible[1])}")
        elif self.comida_programada and self.comida_ini == self.comida_programada:
            fin = self.comida_programada + timedelta(minutes=self.comida_min)
            partes.append(f"comida a partir de las {h(self.comida_programada)} (sal antes de las {h(fin)}, nunca antes de tu hora)")
        elif self.comida_ini:
            partes.append(f"comida de {h(self.comida_ini)} a {h(self.comida_fin)}")
        if self.desc2:
            partes.append(f"descanso 2 de {h(self.desc2[0])} a {h(self.desc2[1])}")
        if self.salida:
            partes.append(f"salida a las {h(self.salida)}")
        return ", ".join(partes)


def plan_del_dia(j: Jornada, cfg: Configuracion | None = None) -> PlanDelDia:
    """Calcula cuándo puede tomar cada descanso según su horario del día.

    Descanso 1: desde N min después de su hora de entrada y hasta M min antes de su comida.
    Descanso 2: desde N min después de regresar de comer (o de su hora de regreso) y hasta M min antes de su salida.
    Si una ventana no cabe en su horario (p. ej. jornadas cortas), no se restringe.
    """
    cfg = cfg or Configuracion.get()
    pd = PlanDelDia(entrada=j.entrada_programada, salida=j.salida_programada, comida_min=cfg.comida_min)
    if not j.entrada_programada or not j.salida_programada or j.empleado.solo_entrada_salida:
        return pd
    comida = j.comida
    if comida.ventana:
        pd.comida_flexible = comida.ventana
        pd.comida_ini = comida.inicio or comida.ventana[0]
    elif comida.programada:
        pd.comida_programada = comida.programada
        pd.comida_ini = comida.programada
    if pd.comida_ini:
        pd.comida_fin = pd.comida_ini + timedelta(minutes=cfg.comida_min)
        # Comida flexible (fin de semana) aún no tomada: el descanso 1 se cierra antes de la última hora para comer
        limite_comida = comida.inicio or (comida.ventana[1] if comida.ventana else pd.comida_ini)
        d1 = (j.entrada_programada + timedelta(minutes=cfg.desc1_min_despues_entrada),
              limite_comida - timedelta(minutes=cfg.desc1_min_antes_comida))
        if d1[0] < d1[1]:
            pd.desc1 = d1
        regreso = comida.fin or pd.comida_fin
        d2 = (regreso + timedelta(minutes=cfg.desc2_min_despues_comida),
              j.salida_programada - timedelta(minutes=cfg.desc2_min_antes_salida))
        if d2[0] < d2[1]:
            pd.desc2 = d2
    # Horarios de descanso fijos por turno (Horarios y planning → Horarios de descanso): mandan sobre la regla general
    fija = ventana_fija(j)
    if fija:
        pd.desc1 = fija[0]
        pd.desc2 = fija[1] if fija[1] else pd.desc2
        if pd.desc2 and pd.desc2[1] > j.salida_programada:  # jueves o viernes con una hora menos
            pd.desc2 = (min(pd.desc2[0], j.salida_programada), j.salida_programada)
    return pd


def ventana_fija(j: Jornada):
    """((desde, hasta) del descanso 1, (desde, hasta) del descanso 2 o None) según el turno del día, o None."""
    from ..models import DiaLibre, VentanaDescanso

    if not j.entrada_programada:
        return None
    festivo = bool(j.dia_libre and getattr(j.dia_libre, "tipo", None) == DiaLibre.FESTIVO)
    hora = timezone.localtime(j.entrada_programada).time().replace(second=0, microsecond=0)
    v = VentanaDescanso.objects.filter(dias=VentanaDescanso.grupo(j.fecha, festivo), hora_entrada=hora).first()
    if not v:
        return None
    d1 = (_aware(j.fecha, v.desc1_desde), _aware(j.fecha, v.desc1_hasta))
    d2 = (_aware(j.fecha, v.desc2_desde), _aware(j.fecha, v.desc2_hasta)) if v.desc2_desde and v.desc2_hasta else None
    return d1, d2


# --------------------------------------------------------------------------------------
# Bonos
# --------------------------------------------------------------------------------------

@dataclass
class ResumenBonos:
    empleado: Empleado
    dias_laborables: int = 0
    asistencias: int = 0
    faltas: int = 0
    retardos: int = 0
    retardos_graves: int = 0
    max_minutos_tarde: int = 0
    minutos_tarde_total: int = 0
    excesos_comida: int = 0
    excesos_descanso: int = 0
    minutos_exceso: int = 0
    dias_libres: int = 0
    pierde_puntualidad: bool = False
    pierde_despensa: bool = False
    motivos_puntualidad: list = field(default_factory=list)
    motivos_despensa: list = field(default_factory=list)
    detalle_retardos: list = field(default_factory=list)


def resumen_bonos(empleados, desde: date, hasta: date, ahora=None):
    cfg = Configuracion.get()
    por_emp = {}
    for j in jornadas(empleados, desde, hasta, ahora):
        r = por_emp.setdefault(j.empleado.id, ResumenBonos(empleado=j.empleado))
        if j.dia_libre:
            r.dias_libres += 1
        if not j.laborable:
            continue
        r.dias_laborables += 1
        if j.entrada:
            r.asistencias += 1
        if j.falta:
            r.faltas += 1
        if j.retardo:
            r.retardos += 1
            r.minutos_tarde_total += j.minutos_tarde
            r.max_minutos_tarde = max(r.max_minutos_tarde, j.minutos_tarde)
            r.detalle_retardos.append((j.fecha, j.minutos_tarde))
        if j.retardo_grave:
            r.retardos_graves += 1
        for p in j.pausas.values():
            if p.exceso_min and not p.en_curso:
                r.minutos_exceso += p.exceso_min
                if p.clave == "comida":
                    r.excesos_comida += 1
                else:
                    r.excesos_descanso += 1

    # Los retardos, faltas y bonos salen de los códigos finales (respetan los cambios manuales de RH)
    from .asistencia_mensual import matriz

    finales = {f.empleado.id: f.resumen for f in matriz(desde, hasta, [e for e in empleados if e.id in por_emp], ahora)}
    for eid, r in por_emp.items():
        m = finales.get(eid)
        if not m:
            continue
        r.retardos, r.retardos_graves, r.faltas = m.total_ret, m.ret_graves, m.faltas
        r.pierde_puntualidad, r.pierde_despensa = m.pierde_puntualidad, m.pierde_despensa
        r.motivos_puntualidad, r.motivos_despensa = [], []
        if m.total_ret > cfg.max_retardos_puntualidad:
            r.motivos_puntualidad.append(f"{m.total_ret} retardos (máx. {cfg.max_retardos_puntualidad})")
        if m.ret_graves:
            r.motivos_puntualidad.append(f"{m.ret_graves} retardo(s) de más de {cfg.retardo_grave_min} min")
        if m.faltas and cfg.falta_quita_puntualidad:
            r.motivos_puntualidad.append(f"{m.faltas} falta(s)")
        if m.total_ret > cfg.max_retardos_despensa:
            r.motivos_despensa.append(f"{m.total_ret} retardos (máx. {cfg.max_retardos_despensa})")
        if m.faltas and cfg.falta_quita_despensa:
            r.motivos_despensa.append(f"{m.faltas} falta(s)")
    return [por_emp[e.id] for e in empleados if e.id in por_emp]
