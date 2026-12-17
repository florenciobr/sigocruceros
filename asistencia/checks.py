"""Revisiones al arrancar (python manage.py check): avisan de configuración insegura en producción."""

from django.conf import settings
from django.core.checks import Warning, register


@register(deploy=True)
def configuracion_segura(app_configs, **kwargs):
    avisos = []
    if not settings.DEBUG and settings.SECRET_KEY.startswith("dev-insecure"):
        avisos.append(Warning(
            "SECRET_KEY es la de desarrollo.",
            hint="Pon una SECRET_KEY propia en las variables del servidor ANTES de capturar datos: de ella sale la "
                 "llave de cifrado (si no hay CIFRADO_LLAVE) y cambiarla después impide leer RFC/CURP/NSS/CLABE.",
            id="sigo.W001"))
    if not settings.DEBUG and "*" in settings.ALLOWED_HOSTS:
        avisos.append(Warning("ALLOWED_HOSTS acepta cualquier dominio.", id="sigo.W002"))
    return avisos
