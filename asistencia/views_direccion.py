"""Panel de Dirección (solo administradores con la vista de Dirección; los demás administradores también pueden verlo)."""

from datetime import date

from django.contrib import messages
from django.shortcuts import redirect, render
from django.utils import timezone

from .services import direccion as svc
from .utils import solo_rh


def es_direccion(user) -> bool:
    emp = getattr(user, "empleado", None)
    return bool(user.is_authenticated and user.is_staff and emp and emp.vista_direccion)


@solo_rh
def direccion(request):
    semana = None
    if request.GET.get("semana"):
        try:
            semana = date.fromisoformat(request.GET["semana"])
        except ValueError:
            semana = None
    # El panel cruza 5 semanas de planning, dos meses de checadas y ventas: se guarda 3 minutos
    from django.core.cache import cache

    hoy = timezone.localdate()
    clave = f"direccion:{hoy.isoformat()}:{semana.isoformat() if semana else ''}"
    datos = cache.get(clave)
    if datos is None or request.GET.get("actualizar"):
        datos = svc.panel(hoy, semana)
        cache.set(clave, datos, 180)
    datos = dict(datos)
    datos.update(_hoy(request))
    datos["correos_resumen"] = svc.destinatarios()
    c = datos["cobertura"]
    from datetime import timedelta

    datos["semana_ant"] = c["lunes"] - timedelta(days=7)
    datos["semana_sig"] = c["lunes"] + timedelta(days=7)
    datos["semana_es_actual"] = c["lunes"] == svc.lunes_de(datos["hoy"])
    return render(request, "asistencia/direccion/panel.html", datos)


@solo_rh
def direccion_correo_prueba(request):
    if request.method != "POST":
        return redirect("direccion")
    try:
        r = svc.resumen_semanal(timezone.localdate())
    except Exception as e:  # noqa: BLE001
        messages.error(request, f"No se pudo enviar el resumen: {e}")
    else:
        if r:
            messages.success(request, f"Listo: {r}.")
        else:
            messages.error(request, "Nadie tiene la vista de Dirección con correo; márcala en la ficha del empleado.")
    return redirect("direccion")


def _hoy(request):
    """Lo de arriba del panel: conteos y avisos de hoy (lo mismo que el inicio de RH, sin el detalle)."""
    from .models import Empleado
    from .services.jornada import jornadas
    from .views_rh import _avisos_hoy, _linea_del_dia

    hoy = timezone.localdate()
    ahora = timezone.localtime()
    emps = list(Empleado.objects.filter(activo=True, checa_asistencia=True))
    js = jornadas(emps, hoy, hoy)
    resumen = {
        "presentes": sum(1 for j in js if j.entrada or j.asistencia_por_admin),
        "sin_entrada": sum(1 for j in js if j.laborable and not j.entrada and not j.asistencia_por_admin and not j.dia_libre),
        "retardos": sum(1 for j in js if j.retardo),
        "libres": sum(1 for j in js if j.dia_libre),
        "programados": sum(1 for j in js if j.laborable and not j.dia_libre),
    }
    js.sort(key=lambda j: (j.empleado.solo_entrada_salida, j.empleado.clave_orden))  # orden del planning
    return {"resumen": resumen, "avisos": _avisos_hoy(request, js, emps, hoy, ahora), "ahora": ahora,
            "linea": _linea_del_dia(js, ahora), "jornadas": js, "fecha": hoy}
