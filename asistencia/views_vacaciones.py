"""Vacaciones: portal del empleado y pantallas de RH."""

import calendar
from datetime import date, timedelta

from django import forms
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import FechaInput
from .models import Configuracion, DiaLibre, Empleado, SolicitudVacaciones
from .services import vacaciones as vac
from .utils import solo_empleado, solo_rh, rh_o_contabilidad, solo_lectura_contabilidad


class SolicitudForm(forms.Form):
    desde = forms.DateField(label="Primer día", widget=FechaInput())
    hasta = forms.DateField(label="Último día", widget=FechaInput())
    comentario = forms.CharField(label="Comentario (opcional)", max_length=300, required=False)


class RegistroRHForm(SolicitudForm):
    empleado = forms.ModelChoiceField(queryset=Empleado.objects.filter(activo=True, checa_asistencia=True))
    adelanto = forms.BooleanField(
        label="Autorizar aunque no tenga días (acuerdo con el administrador)", required=False,
        help_text="El saldo queda en negativo y se descuenta de los días que le toquen después.",
    )
    field_order = ["empleado", "desde", "hasta", "comentario", "adelanto"]


def _resumen(s: vac.Saldo, hoy: date):
    return {"saldo": s, "solicitudes": list(s.empleado.solicitudes_vacaciones.all())}


# ------------------------------------------------------------------ Empleado

@solo_empleado
def mis_vacaciones(request):
    """El agente elige los días en el calendario (clic o arrastrando); se guarda un registro por día."""
    emp = request.empleado
    hoy = timezone.localdate()
    cfg = Configuracion.get()
    error, elegidas, comentario = None, [], ""
    if request.method == "POST":
        comentario = (request.POST.get("comentario") or "").strip()
        try:
            for t in (request.POST.get("fechas") or "").split(","):
                if t.strip():
                    elegidas.append(date.fromisoformat(t.strip()))
            sols = vac.solicitar_dias(emp, elegidas, comentario, request.user)
            messages.success(request, f"Solicitud enviada: {len(sols)} día(s) ({vac.lista_fechas([s.desde for s in sols])}). "
                                      "Quedan en amarillo hasta que RH los apruebe.")
            return redirect("mis_vacaciones")
        except ValueError:
            error = "No se entendieron las fechas elegidas. Vuelve a seleccionarlas."
        except vac.ErrorVacaciones as e:
            error = str(e)
    ctx = _resumen(vac.saldo(emp, hoy, cfg), hoy)
    # Datos del calendario: los próximos 6 meses
    fin = vac.sumar_meses(hoy.replace(day=1), 6) - timedelta(days=1)
    ocupados = {}
    for s in emp.solicitudes_vacaciones.filter(
        estado__in=[SolicitudVacaciones.PENDIENTE, SolicitudVacaciones.APROBADA], hasta__gte=hoy, desde__lte=fin
    ):
        d = s.desde
        while d <= s.hasta:
            ocupados[d.isoformat()] = "aprobada" if s.estado == SolicitudVacaciones.APROBADA else "pendiente"
            d += timedelta(days=1)
    cal = {"hoy": hoy.isoformat(), "inicio": max(hoy, emp.fecha_alta).isoformat(), "fin": fin.isoformat(),
           "laborables": [d.isoformat() for d in vac.dias_laborables(hoy, fin, cfg, emp)], "ocupados": ocupados,
           "maximo": vac.MAX_DIAS_SOLICITUD, "elegidas": [d.isoformat() for d in elegidas]}
    ctx.update(hoy=hoy, cal=cal, error=error, comentario=comentario,
               liberaciones=vac.calendario_liberaciones(emp.fecha_alta, hoy, cfg, extra=2))
    return render(request, "asistencia/portal/mis_vacaciones.html", ctx)


@require_POST
@solo_empleado
def cancelar_mi_solicitud(request, pk):
    sol = get_object_or_404(SolicitudVacaciones, pk=pk, empleado=request.empleado)
    try:
        vac.cancelar(sol, request.user)
        messages.success(request, "Solicitud cancelada.")
    except vac.ErrorVacaciones as e:
        messages.error(request, str(e))
    return redirect("mis_vacaciones")


@solo_empleado
def contar_dias(request):
    """Cuenta días laborables de un rango (para mostrarlo mientras eligen fechas)."""
    try:
        d = date.fromisoformat(request.GET["desde"])
        h = date.fromisoformat(request.GET["hasta"])
    except (KeyError, ValueError):
        return JsonResponse({"dias": None})
    if h < d or (h - d).days > 60:
        return JsonResponse({"dias": None})
    return JsonResponse({"dias": len(vac.dias_laborables(d, h, empleado=request.empleado))})


# ------------------------------------------------------------------ RH

@rh_o_contabilidad
def vacaciones_rh(request):
    hoy = timezone.localdate()
    try:
        mes = date.fromisoformat(request.GET.get("mes", "") + "-01") if request.GET.get("mes") else hoy.replace(day=1)
    except ValueError:
        mes = hoy.replace(day=1)
    form = RegistroRHForm(request.POST or None)
    if request.method == "POST" and solo_lectura_contabilidad(request):
        messages.error(request, "Contabilidad solo puede consultar las vacaciones.")
        return redirect("vacaciones_rh")
    if request.method == "POST" and form.is_valid():
        c = form.cleaned_data
        try:
            sol = vac.registrar_por_rh(
                c["empleado"], c["desde"], c["hasta"], c["comentario"], request.user, adelanto=c["adelanto"]
            )
            messages.success(request, f"Vacaciones registradas y aprobadas: {sol.empleado.nombre}, {sol.dias} días.")
            return redirect("vacaciones_rh")
        except vac.ErrorVacaciones as e:
            form.add_error(None, str(e))

    pendientes = SolicitudVacaciones.objects.filter(estado=SolicitudVacaciones.PENDIENTE).select_related("empleado").order_by("desde")
    cfg = Configuracion.get()
    saldos = vac.saldos(Empleado.objects.filter(activo=True, checa_asistencia=True), hoy, cfg)
    # Agrupa los días pedidos juntos (mismo lote) en una tarjeta, con casillas para aprobar todos o solo algunos
    grupos = {}
    for p in pendientes:
        g = grupos.setdefault(p.lote or f"s{p.pk}", {"empleado": p.empleado, "dias": [], "comentario": p.comentario,
                                                       "creado": p.creado, "total": 0})
        g["dias"].append(p)
        g["total"] += p.dias
    for g in grupos.values():
        s = vac.saldo(g["empleado"], g["dias"][0].desde, cfg, excluir_id=None)
        # sin contar los días de este grupo, que ya están descontados como «en espera»
        g["puede"] = max(0, s.disponibles + g["total"] + s.limite_adelanto)
        g["no_alcanza"] = g["total"] > g["puede"]
        g["disponibles"] = s.disponibles + g["total"]
        g["limite_adelanto"] = s.limite_adelanto

    # Calendario del mes
    _, ndias = calendar.monthrange(mes.year, mes.month)
    fin = mes.replace(day=ndias)
    sols = SolicitudVacaciones.objects.filter(
        estado__in=[SolicitudVacaciones.PENDIENTE, SolicitudVacaciones.APROBADA], desde__lte=fin, hasta__gte=mes
    ).select_related("empleado")
    # Agentes disponibles por día = agentes activos ese día − los que están de vacaciones (aprobadas)
    agentes = list(Empleado.objects.filter(captura_puntos=True, es_supervisora=False, checa_asistencia=True)
                   .filter(fecha_alta__lte=fin).exclude(fecha_baja__lt=mes))
    ids_agentes = {e.id for e in agentes}
    de_vac = {}
    for emp_id, f in DiaLibre.objects.filter(tipo=DiaLibre.VACACIONES, fecha__range=(mes, fin),
                                             empleado_id__in=ids_agentes).values_list("empleado_id", "fecha"):
        de_vac.setdefault(f, set()).add(emp_id)

    def disponibles(d):
        total = sum(1 for e in agentes if e.fecha_alta <= d and (not e.fecha_baja or e.fecha_baja >= d))
        fuera = len(de_vac.get(d, ()))
        return {"total": total, "vac": fuera, "libres": total - fuera}

    inicio_grid = mes - timedelta(days=mes.weekday())
    semanas = []
    d = inicio_grid
    while d <= fin or d.weekday() != 0:
        if d.weekday() == 0:
            semanas.append([])
        semanas[-1].append({
            "fecha": d, "del_mes": d.month == mes.month, "hoy": d == hoy,
            "items": [s for s in sols if s.desde <= d <= s.hasta and d.weekday() != 6],
            "disp": disponibles(d) if d.month == mes.month and d.weekday() != 6 else None,
        })
        d += timedelta(days=1)
    anterior = (mes - timedelta(days=1)).replace(day=1)
    siguiente = fin + timedelta(days=1)
    return render(request, "asistencia/rh/vacaciones.html", {
        "form": form, "grupos": list(grupos.values()), "n_pendientes": len(pendientes), "saldos": saldos,
        "semanas": semanas, "mes": mes, "anterior": anterior, "siguiente": siguiente,
        "historial": SolicitudVacaciones.objects.exclude(estado=SolicitudVacaciones.PENDIENTE)
        .select_related("empleado", "resuelto_por")[:30],
    })


@require_POST
@solo_rh
def resolver_solicitud(request, pk):
    sol = get_object_or_404(SolicitudVacaciones, pk=pk)
    aprobar = request.POST.get("accion") == "aprobar"
    try:
        vac.resolver(sol, aprobar, request.POST.get("respuesta", ""), request.user, adelanto=bool(request.POST.get("adelanto")))
        messages.success(request, f"Solicitud de {sol.empleado.nombre} {'aprobada' if aprobar else 'rechazada'}.")
    except vac.ErrorVacaciones as e:
        messages.error(request, f"No se pudo aprobar: {e}")
    return redirect(request.POST.get("volver") or "vacaciones_rh")


@require_POST
@solo_rh
def resolver_varias(request):
    """Aprueba o rechaza solo los días marcados de una solicitud (los demás siguen en espera)."""
    ids = [int(x) for x in request.POST.getlist("ids") if x.isdigit()]
    sols = list(SolicitudVacaciones.objects.filter(pk__in=ids, estado=SolicitudVacaciones.PENDIENTE)
                .select_related("empleado").order_by("desde"))
    aprobar = request.POST.get("accion") == "aprobar"
    if not sols:
        messages.error(request, "Marca al menos un día.")
        return redirect(request.POST.get("volver") or "vacaciones_rh")
    try:
        hechas = vac.resolver_varias(sols, aprobar, request.POST.get("respuesta", ""), request.user,
                                     adelanto=bool(request.POST.get("adelanto")))
        messages.success(request, f"{sols[0].empleado.nombre}: {len(hechas)} día(s) {'aprobado(s)' if aprobar else 'rechazado(s)'} "
                                  f"({vac.lista_fechas([s.desde for s in hechas])}).")
    except vac.ErrorVacaciones as e:
        messages.error(request, f"No se pudo {'aprobar' if aprobar else 'rechazar'}: {e}")
    return redirect(request.POST.get("volver") or "vacaciones_rh")


@require_POST
@solo_rh
def cancelar_solicitud_rh(request, pk):
    sol = get_object_or_404(SolicitudVacaciones, pk=pk)
    try:
        vac.cancelar(sol, request.user, por_rh=True)
        messages.success(request, "Vacaciones canceladas; los días regresan al saldo.")
    except vac.ErrorVacaciones as e:
        messages.error(request, str(e))
    return redirect(request.POST.get("volver") or "vacaciones_rh")


class AjusteSaldoForm(forms.Form):
    modo = forms.ChoiceField(label="Qué quieres hacer", choices=[
        ("sumar", "Sumar o restar días (usa − para restar)"),
        ("fijar", "Dejarle exactamente estos días"),
    ])
    cantidad = forms.IntegerField(label="Días", min_value=-200, max_value=200)
    motivo = forms.CharField(label="Motivo", max_length=300)


@rh_o_contabilidad
def vacaciones_empleado(request, pk):
    emp = get_object_or_404(Empleado, pk=pk)
    hoy = timezone.localdate()
    puede_ajustar = not solo_lectura_contabilidad(request)
    form = AjusteSaldoForm(request.POST or None) if puede_ajustar else None
    if request.method == "POST" and puede_ajustar and form.is_valid():
        actual = vac.quedan_sin_solicitudes(emp, hoy)
        c = form.cleaned_data
        nuevo = actual + c["cantidad"] if c["modo"] == "sumar" else c["cantidad"]
        try:
            vac.ajustar_saldo(emp, nuevo, c["motivo"], request.user, hoy)
            messages.success(request, f"Saldo de {emp.nombre} ajustado: de {actual} a {nuevo} días.")
            return redirect("vacaciones_empleado", pk=emp.pk)
        except vac.ErrorVacaciones as e:
            messages.error(request, str(e))
    ctx = _resumen(vac.saldo(emp, hoy), hoy)
    ctx.update(emp=emp, hoy=hoy, liberaciones=vac.calendario_liberaciones(emp.fecha_alta, hoy, Configuracion.get(), extra=2),
               form_ajuste=form, ajustes=emp.ajustes_vacaciones.select_related("usuario")[:20],
               quedan_hoy=vac.quedan_sin_solicitudes(emp, hoy))
    return render(request, "asistencia/rh/vacaciones_empleado.html", ctx)
