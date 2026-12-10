"""Asistencia mensual / quincenal con códigos y colores."""

import calendar
from datetime import date, timedelta

from django.contrib import messages
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .models import CodigoDia, Configuracion, Empleado
from .services import asistencia_mensual as am
from .services.comedor import quincena
from .utils import solo_rh, rh_o_contabilidad, solo_lectura_contabilidad

MESES_LARGO = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
               "noviembre", "diciembre"]


def _fecha(s, default):
    try:
        return date.fromisoformat(s) if s else default
    except ValueError:
        return default


def _rango(tipo, ref):
    if tipo == "quincena":
        return quincena(ref)
    return ref.replace(day=1), ref.replace(day=calendar.monthrange(ref.year, ref.month)[1])


def _guardar_justificante(emp, d1, d2, codigo, nota, archivo, usuario):
    """Guarda en el expediente el documento que justifica la ausencia (incapacidad o justificante)."""
    if not archivo:
        return None
    from .services import expediente as exp

    tipo = "INCAPACIDAD" if codigo == "I" else "JUSTIFICANTE"
    return exp.guardar(emp, tipo, archivo, usuario, nota=nota or f"Justifica {codigo}", desde=d1, hasta=d2)


@rh_o_contabilidad
def asistencia_mensual(request):
    hoy = timezone.localdate()
    tipo = request.GET.get("tipo") or request.POST.get("tipo") or "mes"
    if tipo not in ("mes", "quincena"):
        tipo = "mes"
    ref = _fecha(request.GET.get("fecha") or request.POST.get("ref"), hoy)
    desde, hasta = _rango(tipo, ref)
    volver = f"{request.path}?tipo={tipo}&fecha={ref.isoformat()}"

    if request.method == "POST" and solo_lectura_contabilidad(request):
        messages.error(request, "Contabilidad solo puede consultar la asistencia.")
        return redirect(request.get_full_path())
    if request.method == "POST":
        accion = request.POST.get("accion")
        codigo = request.POST.get("codigo", "")
        nota = request.POST.get("nota", "").strip()
        justificante = request.FILES.get("justificante")
        try:
            if accion == "celda":
                emp = get_object_or_404(Empleado, pk=request.POST.get("empleado"))
                f = date.fromisoformat(request.POST.get("fecha"))
                with transaction.atomic():
                    am.poner_codigo([emp], f, f, codigo, nota, request.user)
                    doc = _guardar_justificante(emp, f, f, codigo, nota, justificante, request.user)
                messages.success(request, f"{emp.nombre} · {f:%d/%m}: " + ("se regresó al cálculo automático." if codigo == "AUTO" else f"código {codigo} guardado.")
                                 + (" Justificante guardado en su expediente." if doc else ""))
            elif accion == "archivo":
                f = request.FILES.get("archivo")
                if not f:
                    raise ValueError("Elige el archivo.")
                r = am.cargar_codigos(f.name, f.read(), ref.year, request.user)
                if r.puestos:
                    messages.success(request, f"Se cargaron {r.puestos} códigos de {r.empleados} empleados.")
                for e in r.errores[:15]:
                    messages.warning(request, e)
                if not r.puestos and not r.errores:
                    messages.info(request, "El archivo no tenía códigos.")
            elif accion == "rango":
                ids = request.POST.getlist("empleados")
                emps = list(Empleado.objects.filter(pk__in=ids)) if ids else []
                d1 = date.fromisoformat(request.POST.get("desde"))
                d2 = date.fromisoformat(request.POST.get("hasta") or request.POST.get("desde"))
                if not emps:
                    raise ValueError("Elige al menos un empleado.")
                if d2 < d1 or (d2 - d1).days > 62:
                    raise ValueError("Revisa el rango de fechas (máximo 2 meses).")
                if justificante and len(emps) != 1:
                    raise ValueError("El justificante es de una sola persona: elige solo a quien corresponde.")
                with transaction.atomic():
                    n = am.poner_codigo(emps, d1, d2, codigo, nota, request.user)
                    doc = _guardar_justificante(emps[0], d1, d2, codigo, nota, justificante, request.user)
                messages.success(request, f"Listo: {n} día(s) actualizados." + (" Justificante guardado en su expediente." if doc else ""))
        except (ValueError, TypeError) as e:
            messages.error(request, str(e) or "Datos no válidos.")
        return redirect(volver)

    # Los dados de baja no se muestran; solo en el periodo en que se fueron (para la nómina de ese periodo)
    filas = [f for f in am.matriz(desde, hasta)
             if f.empleado.activo or (f.empleado.fecha_baja and f.empleado.fecha_baja >= desde)]
    if request.GET.get("excel"):
        titulo = f"{MESES_LARGO[desde.month - 1]} {desde.year}" if tipo == "mes" else f"{desde:%d}-{hasta:%d} {MESES_LARGO[desde.month - 1]}"
        resp = HttpResponse(am.excel(filas, desde, hasta, titulo),
                            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        resp["Content-Disposition"] = f'attachment; filename="asistencia_{desde.isoformat()}_{hasta.isoformat()}.xlsx"'
        return resp
    cols = am.columnas(desde, hasta)
    tabla = []
    for f in filas:
        por_fecha = {c.fecha: c for c in f.celdas}
        celdas = []
        for t, d in cols:
            if t == "dia":
                celdas.append({"tipo": "dia", "c": por_fecha.get(d)})
            else:
                celdas.append({"tipo": "comedor", "monto": {"comedor_q1": f.resumen.comedor_q1, "comedor_q2": f.resumen.comedor_q2}.get(t, f.resumen.comedor)})
        tabla.append({"f": f, "celdas": celdas})
    if tipo == "mes":
        ant = (desde - timedelta(days=1)).replace(day=1)
        sig = hasta + timedelta(days=1)
        etiqueta = f"{MESES_LARGO[desde.month - 1].capitalize()} {desde.year}"
    else:
        ant, sig = desde - timedelta(days=1), hasta + timedelta(days=1)
        etiqueta = f"Quincena del {desde.day} al {hasta.day} de {MESES_LARGO[desde.month - 1]} {desde.year}"
    leyenda = [(c, *am.CODIGOS[c]) for c in am.ORDEN_LEYENDA]
    return render(request, "asistencia/rh/asistencia_mensual.html", {
        "tipo": tipo, "ref": ref, "desde": desde, "hasta": hasta, "cols": cols, "tabla": tabla, "ant": ant, "sig": sig,
        "etiqueta": etiqueta, "leyenda": leyenda, "naranja": am.NARANJA_DOMINGO, "codigos": CodigoDia.CODIGOS,
        "empleados": Empleado.objects.filter(activo=True), "hoy": hoy, "query": request.GET.urlencode(),
        "hora_especial": Configuracion.get().hora_entrada_especial,
        "total_comedor": sum(f.resumen.comedor for f in filas),
        "sin_puntualidad": sum(1 for f in filas if f.resumen.pierde_puntualidad),
        "sin_despensa": sum(1 for f in filas if f.resumen.pierde_despensa),
    })
