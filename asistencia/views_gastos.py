"""Operación → Gastos: fondo del periodo, registro de gastos con comprobante e informes."""

from datetime import date, timedelta

from django.contrib import messages
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import Gasto, PeriodoGasto
from .services import gastos as gs
from .utils import solo_rh


def _fecha(s, default):
    try:
        return date.fromisoformat(s) if s else default
    except ValueError:
        return default


def _url_periodo(p):
    return reverse("gastos") + f"?periodo={p.pk}"


@solo_rh
def gastos(request):
    hoy = timezone.localdate()
    pk = request.GET.get("periodo")
    periodo = (PeriodoGasto.objects.filter(pk=pk).first() if pk and pk.isdigit() else None) or gs.periodo_actual(hoy)
    lista = list(Gasto.objects.filter(gs.q_periodo(periodo)).defer("comprobante").order_by("-fecha", "-creado"))
    total = sum((g.monto for g in lista), gs.Decimal("0"))
    editar = None
    if request.GET.get("editar", "").isdigit():
        editar = Gasto.objects.filter(pk=request.GET["editar"]).defer("comprobante").first()
    sig_desde = periodo.hasta + timedelta(days=1)
    return render(request, "asistencia/rh/gastos.html", {
        "periodo": periodo, "periodos": PeriodoGasto.objects.all()[:24], "gastos": lista, "total": total,
        "saldo": periodo.asignado - total, "hoy": hoy, "editar": editar,
        "pct": min(100, int(total * 100 / periodo.asignado)) if periodo.asignado else 0,
        "nuevo": {"nombre": gs.nombre_mes(sig_desde), "desde": gs.rango_mes(sig_desde)[0],
                  "hasta": gs.rango_mes(sig_desde)[1], "asignado": periodo.asignado},
        "fecha_min": periodo.desde, "fecha_max": periodo.hasta,
    })


@require_POST
@solo_rh
def gasto_guardar(request):
    pk = request.POST.get("pk")
    g = get_object_or_404(Gasto, pk=pk) if pk else Gasto(creado_por=request.user)
    try:
        concepto = request.POST.get("concepto", "").strip()
        if not concepto:
            raise gs.ErrorGasto("Escribe el concepto del gasto.")
        g.concepto = concepto[:150]
        g.monto = gs.monto(request.POST.get("monto"))
        g.fecha = _fecha(request.POST.get("fecha"), timezone.localdate())
        archivo = request.FILES.get("comprobante")
        if archivo:
            g.comprobante, g.comprobante_tipo = gs.preparar_comprobante(archivo)
            g.comprobante_nombre = archivo.name[:150]
        elif request.POST.get("quitar_comprobante"):
            g.comprobante, g.comprobante_tipo, g.comprobante_nombre = None, "", ""
    except gs.ErrorGasto as e:
        messages.error(request, str(e))
        return redirect(request.POST.get("volver") or "gastos")
    g.save()
    messages.success(request, f"Gasto {'actualizado' if pk else 'guardado'}: {g.concepto} {gs.dinero(g.monto)}.")
    p = gs.periodo_de(g.fecha)
    if p is None:
        messages.warning(request, f"La fecha {g.fecha:%d/%m/%Y} no está dentro de ningún periodo de gastos.")
        return redirect("gastos")
    return redirect(_url_periodo(p))


@require_POST
@solo_rh
def gasto_borrar(request, pk):
    g = get_object_or_404(Gasto, pk=pk)
    p = gs.periodo_de(g.fecha)
    messages.success(request, f"Se borró el gasto {g.concepto} {gs.dinero(g.monto)} del {g.fecha:%d/%m/%Y}.")
    g.delete()
    return redirect(_url_periodo(p) if p else "gastos")


@solo_rh
def gasto_comprobante(request, pk):
    g = get_object_or_404(Gasto, pk=pk)
    if not g.comprobante:
        raise Http404
    r = HttpResponse(bytes(g.comprobante), content_type=g.comprobante_tipo or "application/octet-stream")
    ext = "pdf" if g.comprobante_tipo == "application/pdf" else "jpg"
    r["Content-Disposition"] = f'inline; filename="comprobante_{g.fecha:%Y-%m-%d}_{g.pk}.{ext}"'
    r["Cache-Control"] = "private, no-store"
    return r


@require_POST
@solo_rh
def periodo_guardar(request):
    pk = request.POST.get("pk")
    p = get_object_or_404(PeriodoGasto, pk=pk) if pk else PeriodoGasto()
    try:
        p.asignado = gs.monto(request.POST.get("asignado"))
        p.desde = _fecha(request.POST.get("desde"), None)
        p.hasta = _fecha(request.POST.get("hasta"), None)
        if not p.desde or not p.hasta:
            raise gs.ErrorGasto("Elige las fechas del periodo.")
        if p.hasta < p.desde:
            raise gs.ErrorGasto("La fecha final del periodo es anterior a la inicial.")
        p.nombre = (request.POST.get("nombre", "").strip() or gs.nombre_mes(p.desde))[:80]
        choque = PeriodoGasto.objects.filter(desde__lte=p.hasta, hasta__gte=p.desde).exclude(pk=p.pk).first()
        if choque:
            raise gs.ErrorGasto(f"Esas fechas se cruzan con el periodo «{choque.nombre}».")
    except gs.ErrorGasto as e:
        messages.error(request, str(e))
        return redirect(_url_periodo(p) if p.pk else "gastos")
    p.save()
    messages.success(request, f"Periodo «{p.nombre}» guardado: {gs.dinero(p.asignado)} asignados.")
    return redirect(_url_periodo(p))


@solo_rh
def gastos_informe(request):
    hoy = timezone.localdate()
    d0, d1 = gs.rango_mes(hoy)
    desde, hasta = _fecha(request.GET.get("desde"), d0), _fecha(request.GET.get("hasta"), d1)
    if hasta < desde:
        desde, hasta = hasta, desde
    if (hasta - desde).days > 400:
        hasta = desde + timedelta(days=400)
    inf = gs.informe(desde, hasta, con_comprobantes=request.GET.get("tipo") == "comprobantes")
    tipo, fmt = request.GET.get("tipo", "tabla"), request.GET.get("formato", "pdf")
    nombre = f"gastos_{desde.isoformat()}_al_{hasta.isoformat()}"
    if tipo == "comprobantes":
        datos, ct, nombre = gs.pdf_comprobantes(inf), "application/pdf", "comprobantes_" + nombre + ".pdf"
    elif fmt == "excel":
        datos, ct = gs.excel_informe(inf), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        nombre += ".xlsx"
    else:
        datos, ct, nombre = gs.pdf_informe(inf), "application/pdf", nombre + ".pdf"
    r = HttpResponse(datos, content_type=ct)
    r["Content-Disposition"] = f'attachment; filename="{nombre}"'
    return r
