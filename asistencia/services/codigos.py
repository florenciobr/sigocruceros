"""Marcaje desde la computadora con confirmación por código enviado al correo empresarial."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from ..models import CodigoVerificacion, Configuracion, Empleado, Marcaje
from .jornada import PAUSAS, jornada_hoy

log = logging.getLogger(__name__)

ETIQUETAS_BOTON = {
    Marcaje.ENTRADA: "Registrar entrada",
    Marcaje.DESC1_INI: "Salir a descanso 1",
    Marcaje.DESC1_FIN: "Regresé de descanso 1",
    Marcaje.COMIDA_INI: "Salir a comer",
    Marcaje.COMIDA_FIN: "Regresé de comer",
    Marcaje.DESC2_INI: "Salir a descanso 2",
    Marcaje.DESC2_FIN: "Regresé de descanso 2",
    Marcaje.SALIDA: "Registrar salida",
    Marcaje.BANO_INI: "Tomar pausa",
    Marcaje.BANO_FIN: "Regresé de la pausa",
}
SOLO_DAHUA = {Marcaje.ENTRADA, Marcaje.SALIDA, Marcaje.COMIDA_INI, Marcaje.COMIDA_FIN}
MSG_DAHUA = ("La entrada, la salida y la comida se registran por reconocimiento facial en el checador. "
             "Aquí solo registras tus descansos y pausas.")
MOTIVOS_PAUSA = ["WC", "Llamada personal", "Otro"]


def motivo_pausa(opcion: str, texto: str = "") -> str:
    """Motivo de la pausa como se guarda: «WC», «Llamada personal» u «Otro: …» (el texto es obligatorio)."""
    if opcion not in MOTIVOS_PAUSA:
        raise ErrorMarcaje("Elige el motivo de la pausa: WC, llamada personal u otro.")
    if opcion == "Otro":
        texto = " ".join((texto or "").split())[:100]
        if not texto:
            raise ErrorMarcaje("Escribe la razón de la pausa.")
        return f"Otro: {texto}"
    return opcion


def solo_descansos(empleado: Empleado, cfg: Configuracion | None = None) -> bool:
    """En la computadora solo descansos y baño (entrada, salida y comida van en el lector facial)."""
    cfg = cfg or Configuracion.get()
    return bool(cfg.pc_solo_descansos and empleado.tipo_horario != Empleado.REMOTO and not empleado.marca_celular
                and not empleado.marca_jornada_pc)


def red_permitida(empleado: Empleado, ip: str | None, cfg: Configuracion) -> bool:
    """La red de la oficina, salvo para quien registra su jornada en la computadora (remoto)."""
    return bool(empleado.marca_jornada_pc) or ip_permitida(ip, cfg)
REENVIO_MIN_SEG = 45


class ErrorMarcaje(Exception):
    pass


def acciones_disponibles(empleado: Empleado, ahora=None) -> list[str]:
    """Qué botones puede presionar ahora mismo, según lo que ya registró hoy."""
    j = jornada_hoy(empleado, ahora)
    if j.de_vacaciones:
        return []  # de vacaciones no registra nada
    tipos = {m.tipo for m in j.marcajes}
    if solo_descansos(empleado):
        return _acciones_descansos(empleado, j, ahora)
    if not j.entrada:
        return [Marcaje.ENTRADA]
    if j.bano_en_curso:
        return [Marcaje.BANO_FIN]
    if Marcaje.SALIDA in tipos:
        return []
    for p in j.pausas.values():
        if p.en_curso:
            return [dict((c, f) for c, _, _, f in PAUSAS)[p.clave]]
    if empleado.solo_entrada_salida:
        return [Marcaje.SALIDA]
    acciones = []
    if not j.desc1.tomada:
        acciones.append(Marcaje.DESC1_INI)
    if not j.comida.tomada:
        acciones.append(Marcaje.COMIDA_INI)
    if not j.desc2.tomada:
        from .jornada import plan_del_dia

        v1 = plan_del_dia(j).desc1
        ahora_ = ahora or timezone.now()
        if j.desc1.tomada or (v1 and ahora_ > v1[1]) or (j.comida.tomada and not j.comida.en_curso):
            acciones.append(Marcaje.DESC2_INI)
    if en_horario_laboral(j, ahora):
        acciones.append(Marcaje.BANO_INI)
    acciones.append(Marcaje.SALIDA)
    return acciones


def _acciones_descansos(empleado, j, ahora) -> list[str]:
    """Modo «solo descansos»: la entrada y la comida llegan del lector facial (a veces horas después), así que
    los descansos y el baño no dependen de que ya se vea la entrada."""
    if j.salida and j.salida_origen != Marcaje.DAHUA:
        return []
    if j.bano_en_curso:
        return [Marcaje.BANO_FIN]
    for clave in ("desc1", "desc2"):
        p = j.pausas.get(clave)
        if p and p.en_curso:
            return [dict((c, f) for c, _, _, f in PAUSAS)[clave]]
    if empleado.solo_entrada_salida:
        return [Marcaje.BANO_INI] if en_horario_laboral(j, ahora) else []
    acciones = []
    if not j.desc1.tomada:
        acciones.append(Marcaje.DESC1_INI)
    if not j.desc2.tomada:
        from .jornada import plan_del_dia

        v1 = plan_del_dia(j).desc1
        ahora_ = ahora or timezone.now()
        if j.desc1.tomada or (v1 and ahora_ > v1[1]):
            acciones.append(Marcaje.DESC2_INI)
    if en_horario_laboral(j, ahora):
        acciones.append(Marcaje.BANO_INI)
    return acciones


def en_horario_laboral(j, ahora=None) -> bool:
    """Dentro de su horario del día (de su hora de entrada a su hora de salida)."""
    ahora = ahora or timezone.now()
    return bool(j.entrada_programada and j.salida_programada and j.entrada_programada <= ahora < j.salida_programada)


def validar_bano(empleado: Empleado, ahora):
    j = jornada_hoy(empleado, ahora)
    if j.bano_en_curso or j.de_vacaciones:
        return
    if not (j.entrada_programada and j.salida_programada):
        raise ErrorMarcaje("Hoy no tienes horario de trabajo: solo puedes tomar pausa dentro de tu horario laboral.")
    if not en_horario_laboral(j, ahora):
        h = lambda d: timezone.localtime(d).strftime("%H:%M")  # noqa: E731
        cuando = "todavía no empieza tu horario" if ahora < j.entrada_programada else "ya es tu hora de salida"
        raise ErrorMarcaje(f"No puedes tomar pausa: {cuando}. Solo dentro de tu horario laboral "
                           f"({h(j.entrada_programada)} a {h(j.salida_programada)}).")


def validar_horario_descanso(empleado: Empleado, accion: str, ahora, cfg: Configuracion):
    """Los descansos solo se pueden tomar dentro de su ventana del día."""
    from .jornada import plan_del_dia

    j = jornada_hoy(empleado, ahora)
    clave, nombre = ("desc1", "descanso 1") if accion == Marcaje.DESC1_INI else ("desc2", "descanso 2")
    v = plan_del_dia(j, cfg).ventana(clave)
    if v and not (v[0] <= ahora <= v[1]):
        h = lambda d: timezone.localtime(d).strftime("%H:%M")  # noqa: E731
        cuando = "todavía no es tu horario" if ahora < v[0] else "ya pasó tu horario"
        raise ErrorMarcaje(f"No es horario de {nombre}: {cuando}. Puedes tomarlo de {h(v[0])} a {h(v[1])}.")


def validar_horario_comida(empleado: Empleado, ahora, cfg: Configuracion):
    """La comida se toma a partir de su hora (nunca antes) y hasta antes de que termine esa hora."""
    from .jornada import plan_del_dia

    v = plan_del_dia(jornada_hoy(empleado, ahora), cfg).ventana_comida()
    if v and not (v[0] <= ahora < v[1]):
        h = lambda d: timezone.localtime(d).strftime("%H:%M")  # noqa: E731
        cuando = "todavía no es tu hora de comida" if ahora < v[0] else "ya pasó tu horario para salir a comer"
        raise ErrorMarcaje(f"No es horario de comida: {cuando}. Puedes salir a comer de {h(v[0])} a antes de las {h(v[1])}. "
                           "Si necesitas un cambio, pídelo al administrador.")


def ip_permitida(ip: str | None, cfg: Configuracion) -> bool:
    redes = [l.strip() for l in (cfg.ips_permitidas or "").splitlines() if l.strip()]
    if not redes:
        return True
    if not ip:
        return False
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for r in redes:
        try:
            if addr in ipaddress.ip_network(r, strict=False):
                return True
        except ValueError:
            log.warning("Red inválida en configuración: %s", r)
    return False


def _hash(codigo_id_salt: str, codigo: str) -> str:
    msg = f"{codigo_id_salt}:{codigo}".encode()
    return hmac.new(settings.SECRET_KEY.encode(), msg, hashlib.sha256).hexdigest()


def solicitar_codigo(empleado: Empleado, accion: str, ip: str | None, ahora=None, motivo: str = "") -> CodigoVerificacion:
    cfg = Configuracion.get()
    ahora = ahora or timezone.now()
    if not empleado.activo or not empleado.marca_web:
        raise ErrorMarcaje("Tu usuario no tiene permitido marcar desde la computadora.")
    if not red_permitida(empleado, ip, cfg):
        raise ErrorMarcaje("Solo puedes marcar desde la red de la oficina.")
    if accion in SOLO_DAHUA and solo_descansos(empleado, cfg):
        raise ErrorMarcaje(MSG_DAHUA)
    if accion == Marcaje.BANO_INI:
        validar_bano(empleado, ahora)
        if not motivo:
            raise ErrorMarcaje("Elige el motivo de la pausa: WC, llamada personal u otro.")
    if accion not in acciones_disponibles(empleado, ahora):
        if jornada_hoy(empleado, ahora).de_vacaciones:
            raise ErrorMarcaje("Hoy estás de vacaciones: ¡disfrútalas! No registras entrada, descansos, comida ni salida. "
                               "Si es un error, avisa a tu administrador para que quite este día de vacaciones.")
        raise ErrorMarcaje("Esa acción no está disponible en este momento.")
    if accion in (Marcaje.DESC1_INI, Marcaje.DESC2_INI):
        validar_horario_descanso(empleado, accion, ahora, cfg)
    if accion == Marcaje.COMIDA_INI:
        validar_horario_comida(empleado, ahora, cfg)

    with transaction.atomic():
        CodigoVerificacion.objects.filter(empleado=empleado, usado=False, invalidado=False).update(invalidado=True)
        codigo = f"{secrets.randbelow(1_000_000):06d}"
        salt = secrets.token_hex(8)
        cv = CodigoVerificacion.objects.create(
            empleado=empleado,
            accion=accion,
            codigo_hash=f"{salt}${_hash(salt, codigo)}",
            solicitado_en=ahora,
            expira=ahora + timedelta(minutes=cfg.codigo_vigencia_min),
            ip=ip,
            motivo=motivo if accion == Marcaje.BANO_INI else "",
        )
    _enviar(empleado, cv, codigo, cfg)
    return cv


def reenviar_codigo(cv: CodigoVerificacion, ahora=None) -> CodigoVerificacion:
    """Genera un código nuevo para la misma acción conservando la hora en que se presionó el botón."""
    cfg = Configuracion.get()
    ahora = ahora or timezone.now()
    if cv.usado or cv.invalidado or ahora > cv.expira:
        raise ErrorMarcaje("Este código ya no es válido. Presiona el botón de nuevo.")
    if (ahora - cv.solicitado_en).total_seconds() < REENVIO_MIN_SEG and cv.intentos == 0:
        raise ErrorMarcaje("Espera unos segundos antes de pedir otro código.")
    codigo = f"{secrets.randbelow(1_000_000):06d}"
    salt = secrets.token_hex(8)
    cv.codigo_hash = f"{salt}${_hash(salt, codigo)}"
    cv.intentos = 0
    cv.save(update_fields=["codigo_hash", "intentos"])
    _enviar(cv.empleado, cv, codigo, cfg)
    return cv


def _enviar(empleado, cv, codigo, cfg):
    accion = dict(Marcaje.TIPOS)[cv.accion]
    hora = timezone.localtime(cv.solicitado_en).strftime("%H:%M")
    asunto = f"{codigo} es tu código para: {accion}"
    cuerpo = (
        f"Hola {empleado.nombre}:\n\n"
        f"Tu código para confirmar «{accion}» (solicitado a las {hora}) es:\n\n"
        f"    {codigo}\n\n"
        f"Vence en {cfg.codigo_vigencia_min} minutos. Si no fuiste tú, avisa a Recursos Humanos.\n\n"
        f"— {cfg.nombre_empresa}"
    )
    send_mail(asunto, cuerpo, None, [empleado.email], fail_silently=False)


def confirmar_codigo(cv: CodigoVerificacion, codigo: str, ip: str | None, ahora=None) -> Marcaje:
    cfg = Configuracion.get()
    ahora = ahora or timezone.now()
    codigo = (codigo or "").strip().replace(" ", "")
    error = None
    with transaction.atomic():
        m, error = _confirmar_en_transaccion(cv, codigo, ip, cfg, ahora)
    if error:
        raise ErrorMarcaje(error)
    from .ausencias import revisar_sin_fallar

    revisar_sin_fallar(m.fecha_hora, m.fecha_hora)  # si registró su entrada después de la hora del AUS
    return m


def _confirmar_en_transaccion(cv, codigo, ip, cfg, ahora):
    """Devuelve (marcaje, None) o (None, mensaje). No lanza excepciones para que se guarden los intentos."""
    cv = CodigoVerificacion.objects.select_for_update().get(pk=cv.pk)
    if cv.usado:
        return None, "Este código ya se usó."
    if cv.invalidado:
        return None, "Este código fue reemplazado por uno más reciente."
    if ahora > cv.expira:
        return None, "El código venció. Presiona el botón de nuevo."
    if cv.intentos >= cfg.codigo_max_intentos:
        return None, "Demasiados intentos. Presiona el botón de nuevo."
    if not red_permitida(cv.empleado, ip, cfg):
        return None, "Solo puedes marcar desde la red de la oficina."
    salt, h = cv.codigo_hash.split("$", 1)
    if not (codigo.isdigit() and hmac.compare_digest(h, _hash(salt, codigo))):
        cv.intentos += 1
        cv.save(update_fields=["intentos"])
        restantes = cfg.codigo_max_intentos - cv.intentos
        if restantes <= 0:
            return None, "Código incorrecto. Se agotaron los intentos; presiona el botón de nuevo."
        return None, f"Código incorrecto. Te quedan {restantes} intento(s)."
    if cv.accion not in acciones_disponibles(cv.empleado, ahora):
        cv.invalidado = True
        cv.save(update_fields=["invalidado"])
        return None, "Esa acción ya no está disponible (¿ya la registraste?)."
    m = Marcaje.objects.create(
        empleado=cv.empleado,
        fecha_hora=cv.solicitado_en,
        tipo=cv.accion,
        origen=Marcaje.WEB,
        ip=ip,
        creado_por=cv.empleado.usuario,
        nota=cv.motivo,
    )
    cv.usado = True
    cv.marcaje = m
    cv.save(update_fields=["usado", "marcaje"])
    return m, None
