"""Cierre diario de puntos de venta: captura editable y envío por correo."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from email.utils import parseaddr

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.template.loader import render_to_string
from django.utils import timezone

from ..models import CierreDiario, Configuracion
from . import puntos as pt


class ErrorCierre(Exception):
    pass


def puede(user) -> bool:
    return bool(user and user.is_authenticated and (user.is_staff or pt.gestiona_puntos(user)))


def calcular(fecha) -> dict:
    """Cierre a partir de los puntos capturados y la asistencia del día.

    AGENTS = agentes que trabajaron ese día · BK = contratos + etapa 4 · REPORTS/AD = AD
    POINTS BK = puntos/contrato + puntos E4 · POINTS REPORT/AD = puntos AD · TOTAL = POINTS BK + POINTS REPORT/AD
    (incluye la columna RESA).
    """
    from decimal import Decimal

    from ..models import RegistroPuntos
    from .jornada import jornadas

    from django.db.models import Q

    ags = list(pt.agentes(fecha, fecha))
    regs = RegistroPuntos.objects.filter(Q(empleado__in=ags) | Q(empleado__isnull=True), fecha=fecha)
    s = lambda c: sum((getattr(r, c) for r in regs), start=Decimal("0") if c in RegistroPuntos.DECIMALES else 0)  # noqa: E731
    trabajaron = sum(1 for j in jornadas(ags, fecha, fecha)
                     if not j.de_vacaciones and (j.entrada or j.asistencia_por_admin))
    points_bk = s("puntos_contrato") + s("puntos_e4")
    points_ad = s("puntos_ad")
    return {
        "agents": trabajaron, "bk": s("contratos") + s("etapa4"), "reports_ad": s("ad"),
        "points_bk": points_bk, "points_report_ad": points_ad, "total_points": points_bk + points_ad,
    }


def calculado(fecha) -> CierreDiario:
    """CierreDiario sin guardar con los valores calculados."""
    return CierreDiario(fecha=fecha, **calcular(fecha))


def leer_correos(texto: str) -> list[str]:
    correos = [c.strip() for c in re.split(r"[,;\s]+", texto or "") if c.strip()]
    for c in correos:
        try:
            validate_email(c)
        except ValidationError:
            raise ErrorCierre(f"«{c}» no es un correo válido.") from None
    return list(dict.fromkeys(correos))


def guardar(cierre: CierreDiario, datos, user) -> CierreDiario:
    for campo, etiqueta in CierreDiario.CAMPOS:
        texto = (datos.get(campo) or "").strip().replace(",", ".")
        if campo == "total_points" and texto == "":
            continue
        try:
            v = Decimal(texto or "0")
        except InvalidOperation:
            raise ErrorCierre(f"{etiqueta}: «{texto}» no es un número.") from None
        if v < 0:
            raise ErrorCierre(f"{etiqueta}: no puede ser negativo.")
        if campo in CierreDiario.DECIMALES:
            v = v.quantize(Decimal("0.01"))
        elif v != int(v):
            raise ErrorCierre(f"{etiqueta}: debe ser un número entero.")
        else:
            v = int(v)
        setattr(cierre, campo, v)
    if not (datos.get("total_points") or "").strip():
        cierre.total_points = cierre.points_bk + cierre.points_report_ad  # si lo dejan vacío, se suma solo
    cierre.actualizado_por = user
    cierre.save()
    return cierre


def _remitente(user):
    e = pt.empleado_de(user)
    nombre = (e.nombre_completo or e.nombre).title() if e else (user.get_full_name() or user.username)
    correo = (e.email if e else "") or user.email
    return nombre, correo


def _guardar_envio(cierre, destinatarios, user, tipo, capturado=True):
    from ..models import CierreEnvio

    CierreEnvio.objects.create(
        fecha=cierre.fecha, tipo=tipo, enviado_por=user, destinatarios=", ".join(destinatarios), capturado=capturado,
        **{k: getattr(cierre, k) for k, _ in CierreDiario.CAMPOS},
    )


def _mensaje(cierre, destinatarios, nombre, de, cc=None, reply_to=None):
    ctx = {"c": cierre, "nombre": nombre}
    msg = EmailMultiAlternatives(
        f"Cierre del día {cierre.fecha:%d/%m/%Y} · MX", render_to_string("asistencia/correo/cierre.txt", ctx),
        de, destinatarios, cc=cc, reply_to=reply_to,
    )
    msg.attach_alternative(render_to_string("asistencia/correo/cierre.html", ctx), "text/html")
    return msg


def envio_automatico(ahora=None) -> str | None:
    """Manda el cierre del día a los correos configurados, una vez al día después de la hora indicada."""
    from datetime import datetime

    from django.db import IntegrityError, transaction

    from ..models import EnvioProgramado

    ahora = timezone.localtime(ahora or timezone.now())
    cfg = Configuracion.get()
    destinos = leer_correos(cfg.cierre_auto_correos)
    if not destinos or ahora.time() < cfg.cierre_auto_hora:
        return None
    hoy = ahora.date()
    try:
        with transaction.atomic():
            reg = EnvioProgramado.objects.create(tipo="cierre", fecha=hoy)
    except IntegrityError:
        return None  # ya se envió hoy
    cierre = CierreDiario.objects.filter(fecha=hoy).first()
    nota = ""
    if cierre is None:
        # Nadie lo guardó: se calcula con los puntos capturados y la asistencia del día
        cierre = calculado(hoy)
    _, direccion = parseaddr(settings.DEFAULT_FROM_EMAIL)
    msg = _mensaje(cierre, destinos, "SIGO", f'"SIGO - Cierre del día" <{direccion}>')
    if nota:
        msg.body = nota + "\n\n" + msg.body
        html, tipo = msg.alternatives[0]
        msg.alternatives = [(f'<p style="color:#b00;font-family:Arial">{nota}</p>' + html, tipo)]
    try:
        msg.send(fail_silently=False)
        reg.resultado = f"Enviado a {', '.join(destinos)}"
    except Exception as ex:  # noqa: BLE001
        reg.delete()  # se reintenta en el siguiente ciclo
        raise ex
    reg.save(update_fields=["resultado"])
    _guardar_envio(cierre, destinos, None, "AUTO", capturado=not nota)
    return reg.resultado


def enviar(cierre: CierreDiario, destinatarios: list[str], user) -> None:
    if not destinatarios:
        raise ErrorCierre("Escribe al menos un correo de destino.")
    nombre, correo = _remitente(user)
    _, direccion = parseaddr(settings.DEFAULT_FROM_EMAIL)
    msg = _mensaje(cierre, destinatarios, nombre, f'"{nombre} - Cierre del día" <{direccion}>',
                   cc=[correo] if correo and correo not in destinatarios else None,
                   reply_to=[correo] if correo else None)
    msg.send(fail_silently=False)
    cierre.enviado_en = timezone.now()
    cierre.enviado_por = user
    cierre.enviado_a = ", ".join(destinatarios)
    cierre.save(update_fields=["enviado_en", "enviado_por", "enviado_a"])
    _guardar_envio(cierre, destinatarios, user, "MANUAL")
    cfg = Configuracion.get()
    cfg.cierre_destinatarios = "\n".join(destinatarios)
    cfg.save(update_fields=["cierre_destinatarios"])
