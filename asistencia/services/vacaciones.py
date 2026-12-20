"""Vacaciones: días que corresponden por antigüedad, saldo y solicitudes.

Regla de la empresa (configurable):
- Cada año de antigüedad da los días de la tabla (LFT 2023: 12, 14, 16, 18, 20, luego +2 cada 5 años),
  que se suman completos al cumplir el aniversario.
- Adelanto (configurable): desde los 6 meses de cada año de servicio puede pedir por adelantado hasta la mitad
  de los días que recibirá en su siguiente aniversario (6 de 12, 7 de 14, 8 de 16…). El saldo queda en negativo y
  se descuenta al cumplir el año.
- RH captura los días que ya usó del periodo actual; a partir de esa fecha (corte) el sistema lleva el saldo.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from ..models import Configuracion, DiaLibre, Empleado, SolicitudVacaciones

LFT = "1:12\n2:14\n3:16\n4:18\n5:20\n6-10:22\n11-15:24\n16-20:26\n21-25:28\n26-30:30\n31-35:32"


class ErrorVacaciones(Exception):
    pass


def sumar_meses(d: date, meses: int) -> date:
    m = d.month - 1 + meses
    a, m = d.year + m // 12, m % 12 + 1
    return date(a, m, min(d.day, calendar.monthrange(a, m)[1]))


def parse_tabla(texto: str) -> list[tuple[int, int, int]]:
    rangos = []
    for linea in (texto or "").splitlines():
        m = re.match(r"\s*(\d+)\s*(?:-\s*(\d+))?\s*:\s*(\d+)\s*$", linea)
        if m:
            a = int(m.group(1))
            b = int(m.group(2) or a)
            rangos.append((a, b, int(m.group(3))))
    return rangos or parse_tabla(LFT)


def dias_por_anio(anio: int, tabla) -> int:
    for a, b, d in tabla:
        if a <= anio <= b:
            return d
    return tabla[-1][2] if anio > tabla[-1][1] else 0


@dataclass
class Liberacion:
    fecha: date
    dias: int
    anio: int


def calendario_liberaciones(ingreso: date, hasta: date, cfg: Configuracion, extra: int = 1) -> list[Liberacion]:
    """Fechas en que se liberan días, hasta `hasta` y `extra` liberaciones futuras."""
    tabla = parse_tabla(cfg.vacaciones_tabla)
    res, futuras, n = [], 0, 1
    while n < 60:
        total = dias_por_anio(n, tabla)
        f = sumar_meses(ingreso, 12 * n)
        if f > hasta:
            futuras += 1
            if futuras > extra:
                return res
        res.append(Liberacion(f, total, n))
        n += 1
    return res


def dias_laborables(desde: date, hasta: date, cfg: Configuracion | None = None, empleado: Empleado | None = None) -> list[date]:
    cfg = cfg or Configuracion.get()
    festivos = set()
    if empleado:
        festivos = set(
            DiaLibre.objects.filter(empleado=empleado, fecha__range=(desde, hasta), tipo=DiaLibre.FESTIVO)
            .values_list("fecha", flat=True)
        )
    dias, d = [], desde
    while d <= hasta:
        wd = d.weekday()
        if wd != 6 and (wd != 5 or cfg.trabaja_sabado) and d not in festivos:
            dias.append(d)
        d += timedelta(days=1)
    return dias


def antiguedad(ingreso: date, fecha: date) -> tuple[int, int]:
    meses = (fecha.year - ingreso.year) * 12 + fecha.month - ingreso.month
    if fecha.day < ingreso.day:
        meses -= 1
    meses = max(0, meses)
    return meses // 12, meses % 12


@dataclass
class Periodo:
    anio: int  # año de servicio que da derecho a estos días (1 = primer año)
    inicio: date  # desde cuándo están disponibles
    dias: int  # días liberados de este periodo a la fecha


def periodo_vigente(ingreso: date, fecha: date, cfg: Configuracion) -> Periodo:
    """Días del periodo vacacional vigente en `fecha`."""
    anios, _ = antiguedad(ingreso, fecha)
    if anios == 0:
        return Periodo(1, ingreso, 0)
    return Periodo(anios, sumar_meses(ingreso, 12 * anios), dias_por_anio(anios, parse_tabla(cfg.vacaciones_tabla)))


@dataclass
class Adelanto:
    fecha: date  # desde cuándo puede adelantar
    dias: int  # máximo que puede quedar en negativo
    anio: int  # aniversario del que se adelantan


@dataclass
class Saldo:
    empleado: Empleado
    fecha: date
    corte: date | None = None
    periodo: Periodo | None = None
    base: int = 0  # días del periodo vigente al momento del corte
    usados_corte: int = 0  # capturados por RH
    liberados: int = 0  # liberados después del corte
    ajuste: int = 0
    tomados: int = 0  # aprobados en el sistema
    pendientes: int = 0
    proxima: Liberacion | None = None
    anios: int = 0
    meses: int = 0
    liberaciones: list = field(default_factory=list)
    capturo_quedan: bool = False
    limite_adelanto: int = 0  # cuántos días puede quedar en negativo hoy
    proximo_adelanto: Adelanto | None = None  # si aún no puede adelantar: desde cuándo y cuántos

    @property
    def acumulado(self):
        """Días a favor que lleva la cuenta: base del corte + liberados después + ajuste."""
        return self.base + self.liberados + self.ajuste

    @property
    def disponibles(self):
        return self.acumulado - self.usados_corte - self.tomados - self.pendientes

    @property
    def corresponden(self):
        """Días que le tocan por ley en su periodo vigente, según su fecha de ingreso (+ días extra por acuerdo).

        Menos de 6 meses: 0 · 6 meses: 6 · 1 año: 12 · 2 años: 14 · 3 años: 16 … (tabla configurable).
        """
        return (self.periodo.dias if self.periodo else 0) + self.ajuste

    @property
    def usados(self):
        """Usados de su periodo vigente: lo que le corresponde menos lo que le queda (y lo que está en espera)."""
        return max(0, self.corresponden - self.disponibles - self.pendientes)

    @property
    def adelanto(self):
        """Días que se le adelantaron (saldo negativo); se descuentan de los que se liberen después."""
        return max(0, -self.disponibles)

    @property
    def puede_pedir(self):
        """Días que puede solicitar hoy: lo que le queda más lo que se le permite adelantar."""
        return max(0, self.disponibles + self.limite_adelanto)

    @property
    def adelanto_restante(self):
        """De lo que puede adelantar, cuánto le falta por usar."""
        return min(self.limite_adelanto, self.puede_pedir)

    @property
    def tras_proxima(self):
        """Lo que le quedará cuando se liberen los próximos días (incluye el adelanto en negativo)."""
        return self.disponibles + (self.proxima.dias if self.proxima else 0)

    @property
    def ganados(self):  # compatibilidad
        return self.base + self.liberados


def saldos(empleados, fecha: date | None = None, cfg: Configuracion | None = None) -> list[Saldo]:
    """Saldo de varios empleados con una sola consulta de solicitudes (para tablas)."""
    empleados = list(empleados)
    cfg = cfg or Configuracion.get()
    por_emp = {}
    for sol in SolicitudVacaciones.objects.filter(
        empleado__in=empleados, estado__in=[SolicitudVacaciones.APROBADA, SolicitudVacaciones.PENDIENTE]
    ):
        por_emp.setdefault(sol.empleado_id, []).append(sol)
    return [saldo(e, fecha, cfg, solicitudes=por_emp.get(e.id, [])) for e in empleados]


def saldo(empleado: Empleado, fecha: date | None = None, cfg: Configuracion | None = None, excluir_id=None,
          solicitudes=None) -> Saldo:
    cfg = cfg or Configuracion.get()
    fecha = fecha or timezone.localdate()
    corte = empleado.vac_corte
    libs = calendario_liberaciones(empleado.fecha_alta, fecha, cfg)
    s = Saldo(empleado=empleado, fecha=fecha, corte=corte, ajuste=empleado.ajuste_vacaciones)
    s.anios, s.meses = antiguedad(empleado.fecha_alta, fecha)
    s.periodo = periodo_vigente(empleado.fecha_alta, fecha, cfg)
    if corte and empleado.vac_quedan_corte is not None:
        # RH capturó directamente cuántos días le quedaban a la fecha de corte
        s.base = empleado.vac_quedan_corte
        s.capturo_quedan = True
        s.liberaciones = [l for l in libs if corte < l.fecha <= fecha]
    elif corte:
        s.base = periodo_vigente(empleado.fecha_alta, corte, cfg).dias
        s.usados_corte = empleado.vac_usados_corte
        s.liberaciones = [l for l in libs if corte < l.fecha <= fecha]
    else:
        s.liberaciones = [l for l in libs if l.fecha <= fecha]
    s.liberados = sum(l.dias for l in s.liberaciones)
    s.proxima = next((l for l in libs if l.fecha > fecha), None)
    if cfg.vacaciones_en_dos_partes:
        sig = s.anios + 1
        mitad = dias_por_anio(sig, parse_tabla(cfg.vacaciones_tabla)) // 2
        if s.meses >= 6:
            s.limite_adelanto = mitad
        else:
            s.proximo_adelanto = Adelanto(sumar_meses(empleado.fecha_alta, 12 * s.anios + 6), mitad, sig)
    if solicitudes is None:
        qs = SolicitudVacaciones.objects.filter(
            empleado=empleado, estado__in=[SolicitudVacaciones.APROBADA, SolicitudVacaciones.PENDIENTE]
        )
    else:  # ya consultadas en lote (ver saldos)
        qs = solicitudes
    qs = [sol for sol in qs if (not corte or sol.hasta >= corte) and sol.pk != excluir_id]
    for sol in qs:
        if sol.estado == SolicitudVacaciones.APROBADA:
            s.tomados += sol.dias
        else:
            s.pendientes += sol.dias
    return s


def validar(empleado: Empleado, desde: date, hasta: date, por_rh=False, excluir_id=None, adelanto=False) -> list[date]:
    cfg = Configuracion.get()
    hoy = timezone.localdate()
    if hasta < desde:
        raise ErrorVacaciones("La fecha final es anterior a la inicial.")
    if (hasta - desde).days > 45:
        raise ErrorVacaciones("Una solicitud no puede abarcar más de 45 días naturales.")
    if not por_rh and desde < hoy:
        raise ErrorVacaciones("Solo puedes solicitar días a partir de hoy.")
    if desde < empleado.fecha_alta:
        raise ErrorVacaciones("La fecha es anterior a su ingreso.")
    dias = dias_laborables(desde, hasta, cfg, empleado)
    if not dias:
        raise ErrorVacaciones("El periodo no incluye días laborables.")
    choque = SolicitudVacaciones.objects.filter(
        empleado=empleado, estado__in=[SolicitudVacaciones.PENDIENTE, SolicitudVacaciones.APROBADA],
        desde__lte=hasta, hasta__gte=desde,
    )
    if excluir_id:
        choque = choque.exclude(pk=excluir_id)
    if choque.exists():
        raise ErrorVacaciones("Ya hay una solicitud pendiente o aprobada que se cruza con esas fechas.")
    s = saldo(empleado, fecha=desde, cfg=cfg, excluir_id=excluir_id)
    if len(dias) > s.puede_pedir and not adelanto:
        msg = f"Para el {desde:%d/%m/%Y} podrá pedir {s.puede_pedir} día(s)"
        if s.limite_adelanto:
            msg += f" (contando hasta {s.limite_adelanto} adelantados de su aniversario)"
        msg += f" y la solicitud usa {len(dias)}."
        if s.proximo_adelanto:
            msg += (f" A partir del {s.proximo_adelanto.fecha:%d/%m/%Y} podrá adelantar hasta "
                    f"{s.proximo_adelanto.dias} día(s).")
        elif s.proxima:
            msg += f" Tendrá {s.proxima.dias} día(s) nuevos a partir del {s.proxima.fecha:%d/%m/%Y}."
        if por_rh:
            msg += " Si lo autorizas por acuerdo, marca «Autorizar aunque no tenga días»."
        raise ErrorVacaciones(msg)
    return dias


def _avisar(asunto, cuerpo, destinos):
    destinos = [d for d in destinos if d]
    if destinos:
        try:
            send_mail(asunto, cuerpo, None, destinos, fail_silently=True)
        except Exception:  # noqa: BLE001
            pass


def solicitar(empleado: Empleado, desde: date, hasta: date, comentario: str, usuario) -> SolicitudVacaciones:
    dias = validar(empleado, desde, hasta)
    sol = SolicitudVacaciones.objects.create(
        empleado=empleado, desde=desde, hasta=hasta, dias=len(dias), comentario=comentario[:300], creado_por=usuario,
    )
    from django.contrib.auth import get_user_model

    rh = list(get_user_model().objects.filter(is_staff=True, is_active=True).values_list("email", flat=True))
    _avisar(
        f"Solicitud de vacaciones: {empleado.nombre} ({sol.dias} días)",
        f"{empleado.nombre} ({empleado.nombre_completo}) solicita vacaciones del {desde:%d/%m/%Y} al {hasta:%d/%m/%Y} "
        f"({sol.dias} días laborables).\nComentario: {comentario or '—'}\n\nApruébala o recházala en el sistema de asistencia.",
        rh,
    )
    return sol


MAX_DIAS_SOLICITUD = 30


@transaction.atomic
def solicitar_dias(empleado: Empleado, fechas, comentario: str, usuario) -> list[SolicitudVacaciones]:
    """Solicitud elegida en el calendario: se guarda UN registro por día (todos con el mismo «lote»), para que RH
    pueda aprobar todos o solo algunos."""
    import uuid

    cfg = Configuracion.get()
    hoy = timezone.localdate()
    fechas = sorted(set(fechas))
    if not fechas:
        raise ErrorVacaciones("Elige al menos un día en el calendario.")
    if len(fechas) > MAX_DIAS_SOLICITUD:
        raise ErrorVacaciones(f"Puedes pedir hasta {MAX_DIAS_SOLICITUD} días en una sola solicitud.")
    if fechas[0] < hoy:
        raise ErrorVacaciones("Solo puedes solicitar días a partir de hoy.")
    if fechas[0] < empleado.fecha_alta:
        raise ErrorVacaciones("Hay días anteriores a tu ingreso.")
    if fechas[-1] > hoy + timedelta(days=370):
        raise ErrorVacaciones("Solo puedes pedir días dentro del próximo año.")
    laborables = set(dias_laborables(fechas[0], fechas[-1], cfg, empleado))
    no_lab = [f for f in fechas if f not in laborables]
    if no_lab:
        raise ErrorVacaciones("Estos días no son laborables: " + ", ".join(f"{f:%d/%m}" for f in no_lab) + ".")
    ocupados = set()
    for s in SolicitudVacaciones.objects.filter(
        empleado=empleado, estado__in=[SolicitudVacaciones.PENDIENTE, SolicitudVacaciones.APROBADA],
        desde__lte=fechas[-1], hasta__gte=fechas[0],
    ):
        d = s.desde
        while d <= s.hasta:
            ocupados.add(d)
            d += timedelta(days=1)
    choque = [f for f in fechas if f in ocupados]
    if choque:
        raise ErrorVacaciones("Ya pediste estos días: " + ", ".join(f"{f:%d/%m}" for f in choque) + ".")
    # Saldo día por día: cada día cuenta contra lo que podrá pedir en esa fecha, sumando los anteriores de esta misma solicitud
    for i, f in enumerate(fechas):
        s = saldo(empleado, fecha=f, cfg=cfg)
        if s.puede_pedir - i < 1:
            msg = f"No te alcanzan los días: para el {f:%d/%m/%Y} podrás pedir {s.puede_pedir} en total y esta solicitud ya usa {i}."
            if s.proximo_adelanto:
                msg += f" A partir del {s.proximo_adelanto.fecha:%d/%m/%Y} podrás adelantar hasta {s.proximo_adelanto.dias}."
            raise ErrorVacaciones(msg)
    lote = uuid.uuid4().hex
    sols = [SolicitudVacaciones.objects.create(empleado=empleado, desde=f, hasta=f, dias=1, comentario=comentario[:300],
                                               creado_por=usuario, lote=lote) for f in fechas]
    from django.contrib.auth import get_user_model

    rh = list(get_user_model().objects.filter(is_staff=True, is_active=True).values_list("email", flat=True))
    _avisar(f"Solicitud de vacaciones: {empleado.nombre} ({len(fechas)} días)",
            f"{empleado.nombre} ({empleado.nombre_completo}) solicita {len(fechas)} día(s) de vacaciones: "
            f"{lista_fechas(fechas)}.\nComentario: {comentario or '—'}\n\nAprueba todos o solo algunos en el sistema.", rh)
    return sols


def lista_fechas(fechas) -> str:
    """«21, 22 y 23 dic; 6 ene»: agrupa por mes, en orden."""
    meses = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
    grupos = []
    for f in sorted(fechas):
        if grupos and grupos[-1][0] == (f.year, f.month):
            grupos[-1][1].append(f.day)
        else:
            grupos.append(((f.year, f.month), [f.day]))
    partes = []
    for (_a, m), dias in grupos:
        txt = ", ".join(str(d) for d in dias[:-1]) + (" y " if len(dias) > 1 else "") + str(dias[-1])
        partes.append(f"{txt} {meses[m - 1]}")
    return "; ".join(partes)


@transaction.atomic
def resolver_varias(sols, aprobar: bool, respuesta: str, usuario, adelanto=False) -> list[SolicitudVacaciones]:
    """Aprueba o rechaza varios días a la vez con un solo correo al empleado."""
    hechas = [resolver(s, aprobar, respuesta, usuario, adelanto=adelanto, avisar=False) for s in sols]
    if hechas:
        emp = hechas[0].empleado
        fechas = [d for s in hechas for d in dias_laborables(s.desde, s.hasta, empleado=emp)] or [s.desde for s in hechas]
        _avisar(f"Tus vacaciones fueron {'aprobadas' if aprobar else 'rechazadas'}",
                f"Hola {emp.nombre}:\n\nEstos días fueron {'APROBADOS' if aprobar else 'RECHAZADOS'}: {lista_fechas(fechas)}.\n"
                + (f"Comentario: {respuesta}\n" if respuesta else ""), [emp.email])
    return hechas


def _crear_dias_libres(sol: SolicitudVacaciones, usuario):
    for d in dias_laborables(sol.desde, sol.hasta, empleado=sol.empleado):
        DiaLibre.objects.update_or_create(
            empleado=sol.empleado, fecha=d,
            defaults={"tipo": DiaLibre.VACACIONES, "nota": f"Solicitud #{sol.pk}", "creado_por": usuario},
        )


def _borrar_dias_libres(sol: SolicitudVacaciones):
    DiaLibre.objects.filter(
        empleado=sol.empleado, fecha__range=(sol.desde, sol.hasta), tipo=DiaLibre.VACACIONES, nota=f"Solicitud #{sol.pk}"
    ).delete()


@transaction.atomic
def registrar_por_rh(empleado, desde, hasta, comentario, usuario, adelanto=False) -> SolicitudVacaciones:
    dias = validar(empleado, desde, hasta, por_rh=True, adelanto=adelanto)
    sol = SolicitudVacaciones.objects.create(
        empleado=empleado, desde=desde, hasta=hasta, dias=len(dias), comentario=comentario[:300],
        estado=SolicitudVacaciones.APROBADA, creado_por=usuario, resuelto_por=usuario, resuelto_en=timezone.now(),
        respuesta="Registrada por RH",
    )
    _crear_dias_libres(sol, usuario)
    return sol


@transaction.atomic
def resolver(sol: SolicitudVacaciones, aprobar: bool, respuesta: str, usuario, adelanto=False, avisar=True) -> SolicitudVacaciones:
    sol = SolicitudVacaciones.objects.select_for_update().get(pk=sol.pk)
    if sol.estado != SolicitudVacaciones.PENDIENTE:
        raise ErrorVacaciones("Esta solicitud ya fue resuelta.")
    if aprobar:
        # Revalida por si cambiaron los saldos o hay cruces nuevos
        dias = validar(sol.empleado, sol.desde, sol.hasta, por_rh=True, excluir_id=sol.pk, adelanto=adelanto)
        sol.dias = len(dias)
        sol.estado = SolicitudVacaciones.APROBADA
        _crear_dias_libres(sol, usuario)
    else:
        sol.estado = SolicitudVacaciones.RECHAZADA
    sol.respuesta = respuesta[:300]
    sol.resuelto_por = usuario
    sol.resuelto_en = timezone.now()
    sol.save()
    if not avisar:
        return sol
    _avisar(
        f"Tus vacaciones fueron {'aprobadas' if aprobar else 'rechazadas'}",
        f"Hola {sol.empleado.nombre}:\n\nTu solicitud del {sol.desde:%d/%m/%Y} al {sol.hasta:%d/%m/%Y} ({sol.dias} días) "
        f"fue {'APROBADA' if aprobar else 'RECHAZADA'}.\n" + (f"Comentario: {respuesta}\n" if respuesta else ""),
        [sol.empleado.email],
    )
    return sol


@transaction.atomic
def cancelar(sol: SolicitudVacaciones, usuario, por_rh=False) -> SolicitudVacaciones:
    sol = SolicitudVacaciones.objects.select_for_update().get(pk=sol.pk)
    if sol.estado == SolicitudVacaciones.PENDIENTE:
        pass
    elif sol.estado == SolicitudVacaciones.APROBADA and por_rh:
        _borrar_dias_libres(sol)
        if sol.comentario == MARCA_ASISTENCIA:
            from ..models import CodigoDia

            # Vino de una «V» puesta en Asistencia: se quita también el código
            CodigoDia.objects.filter(empleado=sol.empleado, fecha__range=(sol.desde, sol.hasta), codigo="V").delete()
    else:
        raise ErrorVacaciones("Solo se pueden cancelar solicitudes pendientes. Para cancelar unas ya aprobadas, habla con RH.")
    sol.estado = SolicitudVacaciones.CANCELADA
    sol.resuelto_por = usuario
    sol.resuelto_en = timezone.now()
    sol.save()
    return sol


def quedan_sin_solicitudes(empleado: Empleado, hoy: date | None = None) -> int:
    """Días que le quedan hoy sin restar las solicitudes que van de hoy en adelante.

    Es el número que RH ve y corrige en la ficha: al guardarlo, la fecha de corte pasa a hoy y esas
    solicitudes se vuelven a restar, así que el saldo no cambia si RH no modifica el número.
    """
    hoy = hoy or timezone.localdate()
    s = saldo(empleado, hoy)
    qs = SolicitudVacaciones.objects.filter(
        empleado=empleado, estado__in=[SolicitudVacaciones.APROBADA, SolicitudVacaciones.PENDIENTE], hasta__gte=hoy
    )
    return s.disponibles + sum(x.dias for x in qs)


def ajustar_saldo(empleado: Empleado, quedan: int, motivo: str, usuario=None, hoy: date | None = None):
    """RH fija a mano cuántos días le quedan hoy (puede ser negativo). Queda registrado con su motivo.

    `quedan` es el número sin restar las vacaciones ya registradas de hoy en adelante (igual que en la ficha).
    """
    from ..models import AjusteVacaciones

    hoy = hoy or timezone.localdate()
    motivo = (motivo or "").strip()
    if not motivo:
        raise ErrorVacaciones("Escribe el motivo del ajuste.")
    antes = quedan_sin_solicitudes(empleado, hoy)
    if quedan == antes:
        raise ErrorVacaciones("El saldo ya es ese; no hay nada que ajustar.")
    with transaction.atomic():
        empleado.vac_quedan_corte, empleado.vac_usados_corte, empleado.vac_corte = quedan, 0, hoy
        empleado.save(update_fields=["vac_quedan_corte", "vac_usados_corte", "vac_corte"])
        return AjusteVacaciones.objects.create(
            empleado=empleado, fecha=hoy, antes=antes, despues=quedan, motivo=motivo[:300], usuario=usuario
        )


MARCA_ASISTENCIA = "Registrado en Asistencia"


def sincronizar_codigo_v(empleado: Empleado, fecha: date, es_vacacion: bool, usuario=None):
    """Un «V» puesto a mano en Asistencia cuenta como vacación aprobada de ese día: resta del saldo y sale en el
    calendario. Si se quita la «V», se cancela. No duplica si ya hay vacaciones registradas que cubren el día."""
    vigentes = SolicitudVacaciones.objects.filter(
        empleado=empleado, estado__in=[SolicitudVacaciones.APROBADA, SolicitudVacaciones.PENDIENTE],
        desde__lte=fecha, hasta__gte=fecha,
    )
    if es_vacacion:
        if vigentes.exists():
            return None
        sol = SolicitudVacaciones.objects.create(
            empleado=empleado, desde=fecha, hasta=fecha, dias=1, estado=SolicitudVacaciones.APROBADA,
            comentario=MARCA_ASISTENCIA, respuesta=MARCA_ASISTENCIA, creado_por=usuario, resuelto_por=usuario,
            resuelto_en=timezone.now(),
        )
        DiaLibre.objects.update_or_create(
            empleado=empleado, fecha=fecha,
            defaults={"tipo": DiaLibre.VACACIONES, "nota": f"Solicitud #{sol.pk}", "creado_por": usuario},
        )
        return sol
    for sol in vigentes.filter(comentario=MARCA_ASISTENCIA, desde=fecha, hasta=fecha):
        _borrar_dias_libres(sol)
        sol.estado = SolicitudVacaciones.CANCELADA
        sol.resuelto_por = usuario
        sol.resuelto_en = timezone.now()
        sol.save()
    return None
