"""Quién tiene SIGO abierto y desde dónde fue su última conexión.

Se anota al usar cualquier página, como mucho una vez por minuto y por usuario. Mi día se recarga sola cada
5 minutos, así que quien la tiene abierta sigue «en línea» aunque no toque nada.
"""

import ipaddress
import logging
import re
import time
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from django.utils.timesince import timesince

EN_LINEA = timedelta(minutes=6)
CADA_SEG = 60
_anotado = {}  # usuario -> (segundos, ip, dispositivo) de la última anotación de este proceso


def dispositivo(request) -> str:
    from ..utils import _CELULAR

    ua = request.META.get("HTTP_USER_AGENT", "")
    celular = _CELULAR.search(ua) or request.META.get("HTTP_SEC_CH_UA_MOBILE", "").strip() == "?1"
    sistema = next((n for p, n in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows"),
                                   ("CrOS", "ChromeOS"), ("Mac OS X", "Mac"), ("Linux", "Linux")) if p in ua), "")
    navegador = next((n for p, n in ((r"Edg", "Edge"), (r"OPR/|Opera", "Opera"), (r"Firefox|FxiOS", "Firefox"),
                                     (r"Chrome|CriOS", "Chrome"), (r"Safari", "Safari")) if re.search(p, ua)), "")
    tipo = "Celular" if celular else "Tableta" if sistema in ("iPad", "Android") else "Computadora"
    return " · ".join(x for x in (tipo, sistema, navegador) if x)


def anotar(request, usuario, ip):
    """Nunca interrumpe la página: si algo falla, solo queda en el registro del servidor."""
    from ..models import Conexion

    try:
        try:
            ip = str(ipaddress.ip_address(ip or ""))
        except ValueError:
            ip = None
        disp, ahora = dispositivo(request), time.monotonic()
        antes = _anotado.get(usuario.pk)
        if antes and ahora - antes[0] < CADA_SEG and antes[1:] == (ip, disp):
            return
        _anotado[usuario.pk] = (ahora, ip, disp)
        datos = {"ultima": timezone.now(), "ip": ip, "dispositivo": disp, "salio": False}
        with transaction.atomic():
            if not Conexion.objects.filter(pk=usuario.pk).update(**datos):
                Conexion.objects.create(pk=usuario.pk, **datos)
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).exception("No se pudo anotar la conexión")


def al_salir(sender, request, user, **kw):
    from ..models import Conexion

    if user is not None:
        _anotado.pop(user.pk, None)
        Conexion.objects.filter(pk=user.pk).update(salio=True)


def lista():
    """Empleados activos: primero los que están en línea, luego por conexión más reciente y al final quien nunca entró."""
    from ..models import Configuracion, Empleado
    from .codigos import ip_permitida

    cfg, ahora, filas = Configuracion.get(), timezone.now(), []
    con_red = bool((cfg.ips_permitidas or "").strip())
    for e in Empleado.objects.filter(activo=True).select_related("usuario", "usuario__conexion"):
        c = getattr(e.usuario, "conexion", None) if e.usuario else None
        # Antes de que existiera este registro solo se sabía cuándo inició sesión
        ultima = c.ultima if c else (e.usuario.last_login if e.usuario else None)
        en_linea = bool(c and not c.salio and ahora - c.ultima <= EN_LINEA)
        filas.append({
            "empleado": e, "con": c, "ultima": ultima, "en_linea": en_linea,
            "hace": timesince(ultima, ahora, depth=1) if ultima and not en_linea else "",
            "oficina": ip_permitida(c.ip, cfg) if (c and c.ip and con_red) else None,
        })
    filas.sort(key=lambda f: (not f["en_linea"], -f["ultima"].timestamp() if f["ultima"] else 0, f["empleado"].nombre))
    return filas
