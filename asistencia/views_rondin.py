"""Rondín del comedor: turnos de limpieza por día."""

from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import Configuracion, Empleado, RondinComedor, lunes_de
from .utils import rh_o_contabilidad, solo_lectura_contabilidad

DIAS_SEMANA = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def instrucciones():
    return [l.strip() for l in (Configuracion.get().rondin_instrucciones or "").splitlines() if l.strip()]


@rh_o_contabilidad
def rondin_semana(request):
    from .views_rh import _parse_fecha

    hoy = timezone.localdate()
    lunes = lunes_de(_parse_fecha(request.GET.get("semana") or request.POST.get("semana"), hoy))
    dias = [lunes + timedelta(days=i) for i in range(6)]
    if request.method == "POST" and request.POST.get("marcar") and request.user.is_staff:
        # El administrador marca (o quita) un rondín como realizado: "pk-1", "pk-2", "quitar-pk-1"…
        partes = request.POST["marcar"].split("-")
        quitar = partes[0] == "quitar"
        pk, cual = (partes[1], partes[2]) if quitar else (partes[0], partes[1])
        r = get_object_or_404(RondinComedor, pk=int(pk))
        campo = "hecho_1" if cual == "1" else "hecho_2"
        setattr(r, campo, None if quitar else timezone.now())
        setattr(r, campo + "_por", None if quitar else request.user)
        r.save(update_fields=[campo, campo + "_por"])
        messages.success(request, f"Rondín de {r.empleado.nombre} del {r.fecha:%d/%m} "
                                  f"{'desmarcado' if quitar else 'marcado como realizado'}.")
        return redirect(f"{reverse('rondin_semana')}?semana={lunes:%Y-%m-%d}")
    if request.method == "POST" and not solo_lectura_contabilidad(request):
        cfg = Configuracion.get()
        if "instrucciones" in request.POST:
            cfg.rondin_instrucciones = request.POST["instrucciones"].strip()
            cfg.save(update_fields=["rondin_instrucciones"])
        if "aviso_correo" in request.POST and request.user.is_staff:
            from datetime import time as _time

            from .services.cierre import leer_correos

            cfg.rondin_aviso_correo = "\n".join(leer_correos(request.POST.get("aviso_correo") or ""))
            try:
                hh, mm = (request.POST.get("aviso_hora") or "12:25").split(":")[:2]
                cfg.rondin_aviso_hora = _time(int(hh), int(mm))
            except ValueError:
                pass
            try:
                hh, mm = (request.POST.get("falta_hora") or "09:00").split(":")[:2]
                cfg.rondin_falta_hora = _time(int(hh), int(mm))
            except ValueError:
                pass
            cfg.save(update_fields=["rondin_aviso_correo", "rondin_aviso_hora", "rondin_falta_hora"])
        from .services.rondin import no_disponibles

        elegidos = {}
        for d in dias:
            eid = request.POST.get(f"d{d:%Y%m%d}")
            if eid is not None:
                elegidos[d] = int(eid) if eid.isdigit() else None
        personas = {e.pk: e for e in Empleado.objects.filter(pk__in=[v for v in elegidos.values() if v])}
        bloqueos = no_disponibles(personas.values(), dias[0], dias[-1])
        rechazados = []
        from .services.festivos import nombre as festivo

        for d, eid in elegidos.items():
            if festivo(d):
                RondinComedor.objects.filter(fecha=d).delete()  # descanso obligatorio: no hay rondín
                continue
            if eid and eid in personas:
                motivo = bloqueos.get((eid, d))
                if motivo:
                    rechazados.append(f"{personas[eid].nombre} {motivo} el {DIAS_SEMANA[d.weekday()]} {d:%d/%m}")
                    continue  # se deja como estaba ese día
                RondinComedor.objects.update_or_create(fecha=d, defaults={"empleado_id": eid})
            elif not eid:
                RondinComedor.objects.filter(fecha=d).delete()
        if rechazados:
            messages.error(request, "No es posible asignar el rondín: " + "; ".join(rechazados)
                           + ". Elige a otra persona para " + ("ese día." if len(rechazados) == 1 else "esos días."))
            messages.info(request, "Los demás días se guardaron.") if len(elegidos) > len(rechazados) else None
        else:
            messages.success(request, "Rondín de la semana guardado.")
        return redirect(f"{reverse('rondin_semana')}?semana={lunes:%Y-%m-%d}")
    from .services.rondin import no_disponibles

    rondines = {r.fecha: r for r in RondinComedor.objects.filter(fecha__range=(dias[0], dias[-1])).select_related("empleado")}
    empleados = list(Empleado.objects.filter(activo=True, checa_asistencia=True))
    bloqueos = no_disponibles(empleados, dias[0], dias[-1])
    from .services.festivos import nombre as festivo

    filas = []
    for d in dias:
        r = rondines.get(d)
        opciones = [(e, bloqueos.get((e.pk, d))) for e in empleados]
        filas.append((d, r, opciones, bloqueos.get((r.empleado_id, d)) if r else None, festivo(d)))
    return render(request, "asistencia/rh/rondin.html", {
        "sec": "rondin", "lunes": lunes, "hoy": hoy,
        "filas": filas,
        "empleados": empleados,
        "instrucciones": Configuracion.get().rondin_instrucciones, "cfg": Configuracion.get(),
        "anterior": lunes - timedelta(days=7), "siguiente": lunes + timedelta(days=7),
    })


@login_required
@require_POST
def rondin_hecho(request, pk):
    r = get_object_or_404(RondinComedor, pk=pk, fecha=timezone.localdate())
    emp = getattr(request.user, "empleado", None)
    if not (emp and emp.id == r.empleado_id):
        messages.error(request, "Ese rondín no es tuyo.")
        return redirect("mi_jornada")
    campo = "hecho_1" if request.POST.get("cual") == "1" else "hecho_2"
    if not getattr(r, campo):
        setattr(r, campo, timezone.now())
        r.save(update_fields=[campo])
        messages.success(request, "¡Gracias! Rondín registrado.")
    return redirect("mi_jornada")
