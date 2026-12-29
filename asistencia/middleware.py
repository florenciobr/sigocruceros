"""Middlewares propios: encabezados de seguridad y usuario actual para la bitácora."""

import threading

from django.conf import settings

_local = threading.local()


def usuario_actual():
    """Usuario de la petición en curso (para la bitácora); None fuera de una petición."""
    return getattr(_local, "usuario", None)


def memoria():
    """Datos que se leen una sola vez por petición; None fuera de una petición (tareas automáticas, comandos)."""
    return getattr(_local, "memoria", None)


def ip_actual():
    return getattr(_local, "ip", None)


class EncabezadosSeguridad:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        r = self.get_response(request)
        if getattr(settings, "CSP", "") and "Content-Security-Policy" not in r:
            r["Content-Security-Policy"] = settings.CSP
        r.setdefault("Permissions-Policy", "geolocation=(), camera=(self), microphone=()")  # cámara: foto del trabajador
        return r


# Rutas que no consultan la sesión ni el usuario (p. ej. el avance de una restauración, mientras la base se reemplaza)
SIN_SESION = ("/restaurar/",)


class UsuarioActual:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from .utils import ip_cliente

        if request.path.startswith(SIN_SESION):
            return self.get_response(request)
        u = getattr(request, "user", None)
        _local.usuario = u if (u is not None and u.is_authenticated) else None
        _local.ip = ip_cliente(request)
        _local.memoria = {}
        if _local.usuario:
            from .services.conexiones import anotar

            anotar(request, u, _local.ip)
        try:
            return self.get_response(request)
        finally:
            _local.usuario = None
            _local.ip = None
            _local.memoria = None


class AceptacionDocumentos:
    """Si está activado, nadie usa SIGO sin aceptar la versión vigente del aviso de privacidad y los términos."""

    LIBRES = ("/aceptar/", "/salir/", "/static/", "/salud/", "/entrar/", "/contrasena/nueva/", "/manifest.webmanifest", "/sw.js", "/sin-conexion/", "/instalar/", "/negocio/logo.png")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith(SIN_SESION):
            return self.get_response(request)
        u = getattr(request, "user", None)
        if u is not None and u.is_authenticated and not request.path.startswith(self.LIBRES):
            from django.shortcuts import redirect

            from .models import AceptacionDocumento, Configuracion

            cfg = Configuracion.get()
            if cfg.pedir_aceptacion and not AceptacionDocumento.objects.filter(
                usuario=u, version=cfg.documentos_version
            ).exists():
                return redirect(f"/aceptar/?next={request.path}")
        return self.get_response(request)


class SesionInactiva:
    """Cierra la sesión de las cuentas con datos sensibles (administradores, RH, Contabilidad, Dirección y
    supervisoras) tras `SESION_INACTIVA_MIN` minutos sin actividad. Los demás conservan su sesión de 12 horas.

    Las recargas automáticas de pantalla (Hoy, Mi día) no cuentan como actividad: mandan la cookie `sigo_auto`.
    """

    CLAVE = "ultima_actividad"

    def __init__(self, get_response):
        self.get_response = get_response

    @staticmethod
    def aplica(user) -> bool:
        from .utils import es_contabilidad

        if user.is_staff or user.is_superuser or es_contabilidad(user):
            return True
        emp = getattr(user, "empleado", None)
        return bool(emp and emp.activo and (emp.es_supervisora or emp.vista_direccion))

    def __call__(self, request):
        import time

        from django.contrib import messages
        from django.contrib.auth import logout
        from django.shortcuts import redirect

        if request.path.startswith(SIN_SESION):
            return self.get_response(request)
        u = getattr(request, "user", None)
        if u is None or not u.is_authenticated or request.path.startswith(AceptacionDocumentos.LIBRES):
            return self.get_response(request)
        if not self.aplica(u):
            return self.get_response(request)
        limite = getattr(settings, "SESION_INACTIVA_MIN", 30) * 60
        ahora = int(time.time())
        ultima = request.session.get(self.CLAVE, ahora)
        if ahora - ultima > limite:
            logout(request)
            messages.info(request, f"Tu sesión se cerró tras {limite // 60} minutos sin actividad. Vuelve a entrar.")
            from urllib.parse import quote

            siguiente = request.get_full_path() if request.method == "GET" else "/"
            return redirect(f"{settings.LOGIN_URL_PATH}?next={quote(siguiente)}")
        automatica = request.COOKIES.get("sigo_auto") == "1"
        # Se guarda como mucho cada 30 s para no escribir la sesión en cada petición
        if self.CLAVE not in request.session or (not automatica and ahora - ultima >= 30):
            request.session[self.CLAVE] = ahora
        r = self.get_response(request)
        if automatica:
            r.delete_cookie("sigo_auto")
        return r
