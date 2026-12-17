import re
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect


def ip_cliente(request):
    """IP real del cliente.

    Detrás de Traefik, el proxy AGREGA la IP real al final de X-Forwarded-For. Los valores de la izquierda los
    puede escribir el propio navegador, así que nunca se usan: se toma el valor que puso el proxy de confianza
    (PROXY_SALTOS = cuántos proxies hay delante; 1 con Dokploy/Traefik).
    """
    if getattr(settings, "TRUST_PROXY", False):
        xff = [p.strip() for p in (request.META.get("HTTP_X_FORWARDED_FOR") or "").split(",") if p.strip()]
        saltos = max(1, getattr(settings, "PROXY_SALTOS", 1))
        if len(xff) >= saltos:
            return xff[-saltos]
    return request.META.get("REMOTE_ADDR")


_CELULAR = re.compile(r"iPhone|iPod|Android.*Mobile|Mobile.*Android|Windows Phone|BlackBerry|Opera Mini|IEMobile|\bMobi", re.I)
MSG_CELULAR = ("Desde el celular no se puede registrar asistencia (entrada, descansos, comida ni salida). "
               "Regístrala desde la computadora de la oficina o en el lector facial.")


def es_celular(request) -> bool:
    """True si la petición viene de un teléfono celular.

    Revisa el navegador (User-Agent y la pista Sec-CH-UA-Mobile) y, si la página la envió, la pista de pantalla
    que calcula el propio navegador (pantalla táctil pequeña). Así también se detecta el «modo escritorio» del
    celular, que se hace pasar por computadora.
    """
    ua = request.META.get("HTTP_USER_AGENT", "")
    if _CELULAR.search(ua):
        return True
    if request.META.get("HTTP_SEC_CH_UA_MOBILE", "").strip() == "?1":
        return True
    return (request.POST.get("disp") or request.GET.get("disp")) == "cel"


def solo_rh(view):
    @login_required
    @wraps(view)
    def _w(request, *a, **kw):
        if not request.user.is_staff:
            messages.error(request, "Esa sección es solo para Recursos Humanos.")
            return redirect("inicio")
        return view(request, *a, **kw)

    return _w


def solo_empleado(view):
    @login_required
    @wraps(view)
    def _w(request, *a, **kw):
        emp = getattr(request.user, "empleado", None)
        if emp is None:
            messages.error(request, "Tu usuario no está ligado a un empleado.")
            return redirect("inicio")
        if not emp.activo:
            messages.error(request, "Tu usuario está dado de baja.")
            return redirect("logout")
        request.empleado = emp
        return view(request, *a, **kw)

    return _w


GRUPO_CONTABILIDAD = "Contabilidad"


def es_contabilidad(user) -> bool:
    """Rol Contabilidad: consulta asistencia, da de alta empleados, administra el comedor, ve vacaciones y puntos."""
    if not user or not user.is_authenticated:
        return False
    if not hasattr(user, "_es_contabilidad"):
        user._es_contabilidad = user.groups.filter(name=GRUPO_CONTABILIDAD).exists()
    return user._es_contabilidad


def rh_o_contabilidad(view):
    """Administración (RH) o Contabilidad. Las vistas deciden qué puede modificar cada quien."""
    @login_required
    @wraps(view)
    def _w(request, *a, **kw):
        if not (request.user.is_staff or es_contabilidad(request.user)):
            messages.error(request, "Esa sección es solo para Recursos Humanos y Contabilidad.")
            return redirect("inicio")
        return view(request, *a, **kw)

    return _w


def solo_lectura_contabilidad(request) -> bool:
    """True si quien consulta es Contabilidad (sin ser administrador): no puede modificar."""
    return not request.user.is_staff and es_contabilidad(request.user)


def entero(valor, defecto=None):
    """int() tolerante: texto vacío o no numérico (p. ej. un formulario alterado) devuelve el defecto."""
    try:
        return int(str(valor).strip())
    except (TypeError, ValueError):
        return defecto


def objeto_o_404(modelo, pk, **filtros):
    """get_object_or_404 que responde 404 (y no error 500) si el id llega vacío o no es número."""
    from django.http import Http404
    from django.shortcuts import get_object_or_404

    pk = entero(pk)
    if pk is None:
        raise Http404
    return get_object_or_404(modelo, pk=pk, **filtros)
