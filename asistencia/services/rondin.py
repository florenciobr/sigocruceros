"""Rondín del comedor: recordatorio diario a quien le toca y aviso si faltan personas asignadas."""

from __future__ import annotations

from datetime import date, timedelta
from email.utils import parseaddr

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape

from .festivos import es_obligatorio
from ..models import Configuracion, EnvioProgramado, RondinComedor, SolicitudVacaciones, lunes_de

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def _de():
    _, direccion = parseaddr(settings.DEFAULT_FROM_EMAIL)
    return f'"SIGO - Notificaciones" <{direccion}>'


def _url(ruta):
    return f"https://{settings.DOMINIO}{ruta}"


def _de_vacaciones(empleado, d: date) -> bool:
    return SolicitudVacaciones.objects.filter(
        empleado=empleado, estado=SolicitudVacaciones.APROBADA, desde__lte=d, hasta__gte=d
    ).exists()


MOTIVOS_CODIGO = {
    "R": "descansa", "RW": "descansa", "V": "está de vacaciones", "I": "tiene incapacidad",
    "ABP": "tiene permiso", "ABPP": "tiene permiso", "OH": "tiene día festivo", "OHW": "tiene día festivo",
    "SUSP": "está suspendida(o)", "TD": "no trabaja", "FL": "no trabaja",
}
MOTIVOS_LIBRE = {
    "SABADO": "tiene sábado de descanso", "VACACIONES": "está de vacaciones", "PERMISO": "tiene permiso",
    "INCAPACIDAD": "tiene incapacidad", "FESTIVO": "tiene día festivo",
}


def no_disponibles(empleados, desde: date, hasta: date) -> dict[tuple[int, date], str]:
    """{(empleado_id, fecha): motivo} de quien no puede hacer el rondín ese día: descanso, vacaciones,
    incapacidad, permiso, festivo o suspensión (según planeación, códigos del día, días libres y vacaciones aprobadas)."""
    from .jornada import CODIGOS_LABORABLES, ResolutorHorarios, rango_fechas

    empleados = list(empleados)
    if not empleados:
        return {}
    r = ResolutorHorarios(empleados, desde, hasta)
    vacs = {}
    for s in SolicitudVacaciones.objects.filter(empleado__in=empleados, estado=SolicitudVacaciones.APROBADA,
                                                desde__lte=hasta, hasta__gte=desde):
        vacs.setdefault(s.empleado_id, []).append((s.desde, s.hasta))
    res = {}
    for e in empleados:
        for d in rango_fechas(desde, hasta):
            if not e.activo or not e.activo_en(d):
                res[(e.id, d)] = "no está activa(o) en esa fecha"
                continue
            if any(a <= d <= b for a, b in vacs.get(e.id, [])):
                res[(e.id, d)] = "está de vacaciones"
                continue
            manual = r.manual(e, d)
            codigo = manual.codigo if manual else r.codigo_plan(e, d)
            if codigo in CODIGOS_LABORABLES:
                continue
            if codigo in MOTIVOS_CODIGO:
                res[(e.id, d)] = MOTIVOS_CODIGO[codigo]
                continue
            libre = r.dia_libre(e, d)
            if libre:
                res[(e.id, d)] = MOTIVOS_LIBRE.get(libre.tipo, "tiene día libre")
                continue
            if not r.es_laborable(e, d):
                res[(e.id, d)] = "descansa"
    return res


def _leer_correos(texto):
    from .cierre import leer_correos

    return leer_correos(texto or "")


def faltantes(hoy: date) -> list[tuple[date, str]]:
    """Días de hoy al sábado (el sábado también revisa la semana siguiente) sin persona disponible para el rondín."""
    fin = lunes_de(hoy) + timedelta(days=5)
    if hoy.weekday() == 5:
        fin += timedelta(days=7)
    rondines = {r.fecha: r for r in RondinComedor.objects.filter(fecha__range=(hoy, fin)).select_related("empleado")}
    res, d = [], hoy
    while d <= fin:
        if d.weekday() != 6 and not es_obligatorio(d):
            r = rondines.get(d)
            if not r:
                res.append((d, "sin asignar"))
            elif not r.empleado.activo:
                res.append((d, f"{r.empleado.nombre} ya no está activo"))
            elif _de_vacaciones(r.empleado, d):
                res.append((d, f"{r.empleado.nombre} está de vacaciones"))
        d += timedelta(days=1)
    return res


def _reservar(tipo, hoy) -> EnvioProgramado | None:
    try:
        with transaction.atomic():
            return EnvioProgramado.objects.create(tipo=tipo, fecha=hoy)
    except IntegrityError:
        return None


def _enviar(reg, msg, resultado):
    try:
        msg.send(fail_silently=False)
    except Exception:
        reg.delete()  # se reintenta en el siguiente ciclo
        raise
    reg.resultado = resultado
    reg.save(update_fields=["resultado"])
    return resultado


def recordatorio(hoy: date) -> str | None:
    r = RondinComedor.objects.filter(fecha=hoy).select_related("empleado").first()
    if not r or es_obligatorio(hoy) or not r.empleado.activo or not r.empleado.email or _de_vacaciones(r.empleado, hoy):
        return None
    reg = _reservar("rondin", hoy)
    if not reg:
        return None
    cfg = Configuracion.get()
    h1, h2 = r.horas
    pasos = [l.strip() for l in (cfg.rondin_instrucciones or "").splitlines() if l.strip()]
    nombre = r.empleado.nombre_completo or r.empleado.nombre
    texto = (f"Hola {r.empleado.nombre}:\n\nRecuerda que hoy {DIAS[hoy.weekday()]} {hoy:%d/%m/%Y} te toca hacer el rondín "
             f"del comedor:\n- 1.er rondín: {h1:%H:%M}\n- 2.º rondín: {h2:%H:%M}\n")
    if pasos:
        texto += "\nQué revisar:\n" + "\n".join(f"- {p}" for p in pasos) + "\n"
    texto += f"\nMarca cada rondín en tu Jornada cuando lo hagas: {_url(reverse('mi_jornada'))}\n\nGracias."
    html = (f"<div style='font-family:Arial,sans-serif;font-size:14px'><p>Hola {escape(r.empleado.nombre)}:</p>"
            f"<p>Recuerda que <b>hoy {DIAS[hoy.weekday()]} {hoy:%d/%m/%Y}</b> te toca hacer el <b>rondín del comedor</b>:</p>"
            f"<ul><li>1.er rondín: <b>{h1:%H:%M}</b></li><li>2.º rondín: <b>{h2:%H:%M}</b></li></ul>")
    if pasos:
        html += "<p>Qué revisar:</p><ul>" + "".join(f"<li>{escape(p)}</li>" for p in pasos) + "</ul>"
    html += (f"<p>Marca cada rondín en tu <a href='{_url(reverse('mi_jornada'))}'>Jornada</a> cuando lo hagas.</p>"
             "<p>Gracias.</p></div>")
    msg = EmailMultiAlternatives("Recuerda: hoy te toca el rondín del comedor", texto, _de(), [r.empleado.email])
    msg.attach_alternative(html, "text/html")
    return _enviar(reg, msg, f"Recordatorio a {nombre} ({r.empleado.email})")


def aviso_faltantes(hoy: date) -> str | None:
    destinos = _leer_correos(Configuracion.get().rondin_aviso_correo)
    falta = faltantes(hoy)
    if not destinos or not falta:
        return None
    reg = _reservar("rondin_falta", hoy)
    if not reg:
        return None
    url = _url(reverse("rondin_semana") + f"?semana={lunes_de(falta[0][0]):%Y-%m-%d}")
    lineas = [f"{DIAS[d.weekday()].capitalize()} {d:%d/%m}: {motivo}" for d, motivo in falta]
    texto = ("No hay personas para realizar el rondín del comedor estos días:\n\n" + "\n".join(f"- {l}" for l in lineas)
             + f"\n\nAsígnalas aquí: {url}\n")
    html = ("<div style='font-family:Arial,sans-serif;font-size:14px'><p>No hay personas para realizar el "
            "<b>rondín del comedor</b> estos días:</p><ul>" + "".join(f"<li>{escape(l)}</li>" for l in lineas)
            + f"</ul><p><a href='{url}'>Asignar el rondín</a></p></div>")
    asunto = "Rondín del comedor: faltan personas asignadas"
    if falta[0][0] == hoy:
        asunto = "Rondín del comedor: hoy no hay nadie asignado"
    msg = EmailMultiAlternatives(asunto, texto, _de(), destinos)
    msg.attach_alternative(html, "text/html")
    return _enviar(reg, msg, f"Aviso a {', '.join(destinos)}: " + "; ".join(lineas))


def envio_automatico(ahora=None) -> list[str]:
    ahora = timezone.localtime(ahora or timezone.now())
    hoy = ahora.date()
    if hoy.weekday() == 6:
        return []
    cfg = Configuracion.get()
    res = []
    if ahora.time() >= cfg.rondin_falta_hora:
        res.append(aviso_faltantes(hoy))
    if ahora.time() >= cfg.rondin_aviso_hora:
        res.append(recordatorio(hoy))
    return [x for x in res if x]
